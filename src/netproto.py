"""封包切割與 TLS 連線（S01）。

每則訊息 = 4 bytes big-endian 長度 N + N bytes 的 UTF-8 JSON 物件，
JSON 物件一定要有字串型態的 `type` 欄位。規格見 docs/PROTOCOL.md 第 1 節。

server 和 client 都只用這裡的 send_msg / recv_msg 收發，不要自己呼叫 sock.send。
"""

from __future__ import annotations

import json
import select
import socket
import ssl
import struct
import threading
import time

MAX_MSG = 65536  # N 的上限（64 KB）
MAX_DEPTH = 64   # JSON 巢狀深度上限（本協定訊息最多 3-4 層；不靠 RecursionError，各 Python 版本一致）
HEADER = struct.Struct(">I")  # 4 bytes, big-endian, unsigned

DEFAULT_CERT = "certs/server.crt"
DEFAULT_KEY = "certs/server.key"


class ProtocolError(Exception):
    """對方送來的資料不符合協定：太大、不是 JSON、缺少 type。收到就該中斷連線。"""


class ConnectionClosed(ConnectionError):
    """對方關閉連線。`partial` 為 True 表示關在一則訊息的中間。"""

    def __init__(self, partial: bool = False):
        super().__init__("connection closed in the middle of a message" if partial
                         else "connection closed")
        self.partial = partial


# ---------- 編碼／解碼 ----------

def encode(obj: dict) -> bytes:
    """把訊息物件變成一則完整的封包（長度前綴 + JSON）。"""
    _check_obj(obj)
    try:
        payload = json.dumps(obj, ensure_ascii=False,
                             separators=(",", ":")).encode("utf-8")
    except (UnicodeError, ValueError, RecursionError) as e:
        raise ProtocolError(f"message cannot be encoded: {e}") from None
    _check_nesting(payload)
    if len(payload) > MAX_MSG:
        raise ProtocolError(f"message too large: {len(payload)} bytes > {MAX_MSG}")
    return HEADER.pack(len(payload)) + payload


def decode_payload(payload: bytes) -> dict:
    """把 N bytes 的內容解成訊息物件，格式不對就丟 ProtocolError。"""
    _check_nesting(payload)
    try:
        obj = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as e:
        raise ProtocolError(f"invalid JSON: {e}") from None
    _check_obj(obj)
    return obj


def _check_nesting(payload: bytes, limit: int = MAX_DEPTH) -> None:
    """在 json.loads 之前用位元組掃描擋掉過深的巢狀 JSON。

    Python 3.12 的 json C 解析器可接受數千層巢狀（不丟 RecursionError），
    只靠 RecursionError 在各版本行為不一致；先掃深度，任何版本都穩定拒絕。
    ASCII 的括號/引號不會出現在 UTF-8 多位元組字元裡，所以可直接掃原始 bytes。
    """
    depth = 0
    in_string = False
    escaped = False
    for b in payload:
        if in_string:
            if escaped:
                escaped = False
            elif b == 0x5C:      # backslash
                escaped = True
            elif b == 0x22:      # "
                in_string = False
        elif b == 0x22:          # "
            in_string = True
        elif b in (0x5B, 0x7B):  # [ {
            depth += 1
            if depth > limit:
                raise ProtocolError(f"JSON nested too deeply (> {limit})")
        elif b in (0x5D, 0x7D):  # ] }
            depth -= 1


def _check_obj(obj) -> None:
    if not isinstance(obj, dict):
        raise ProtocolError(f"message must be a JSON object, got {type(obj).__name__}")
    if not isinstance(obj.get("type"), str) or not obj["type"]:
        raise ProtocolError("message has no 'type' field")


def _check_length(n: int) -> None:
    if n > MAX_MSG:
        raise ProtocolError(f"message too large: {n} bytes > {MAX_MSG}")


class FrameDecoder:
    """增量解碼器：把收到的 bytes 一段段餵進來，吐出已經收完整的訊息。

    給之後用 select / 非阻塞 socket 的程式用；一般阻塞式收訊用 recv_msg 就好。
    """

    def __init__(self) -> None:
        self._buf = bytearray()

    def feed(self, data: bytes) -> list[dict]:
        self._buf += data
        out = []
        while len(self._buf) >= HEADER.size:
            (n,) = HEADER.unpack_from(self._buf)
            _check_length(n)
            if len(self._buf) < HEADER.size + n:
                break  # 只收到半則，等下次
            payload = bytes(self._buf[HEADER.size:HEADER.size + n])
            del self._buf[:HEADER.size + n]
            out.append(decode_payload(payload))
        return out

    @property
    def pending(self) -> int:
        """還沒組成完整訊息的 bytes 數。"""
        return len(self._buf)


# ---------- 阻塞式收發 ----------

# TLS 的 SSLSocket 不支援多個 thread 同時 recv／send（OpenSSL 狀態會互相踩到），
# 所以同一條 TLS 連線的讀寫都經過這組鎖：
# - send_lock：一次 send_msg 送完整則訊息，避免兩邊 thread 的訊息交錯。
# - io_lock：只包住真正的非阻塞 send／recv／close 瞬間；等待資料或可寫時放掉，
#   另一個 thread 才能收發，close_socket 也不必等對面慢讀的 send 結束。
# 明文 socket 不需要，維持原本的路徑。
_TLS_POLL = 0.05


class _TLSIO:
    __slots__ = ("send_lock", "io_lock", "closed")

    def __init__(self) -> None:
        self.send_lock = threading.Lock()
        self.io_lock = threading.RLock()
        self.closed = False


def _tls_io(sock) -> _TLSIO:
    state = getattr(sock, "_netproto_io", None)
    if state is None:
        state = _TLSIO()
        sock._netproto_io = state
    return state


def send_msg(sock: socket.socket, obj: dict) -> None:
    data = encode(obj)
    if isinstance(sock, ssl.SSLSocket):
        state = _tls_io(sock)
        with state.send_lock:
            if state.closed:
                raise ConnectionClosed()
            _tls_send_all(sock, state, data)
    else:
        sock.sendall(data)


def _tls_timeout(sock, state: _TLSIO):
    """在 io_lock 內讀 socket timeout，避免讀到另一個 thread 暫時設的 0.0 非阻塞值。"""
    with state.io_lock:
        return sock.gettimeout()


def _tls_send_all(sock, state: _TLSIO, data: bytes) -> None:
    """非阻塞地送完一則訊息；等可寫時放掉 io_lock，逾時沿用 socket timeout（每次有進展重新計）。"""
    view = memoryview(data)
    timeout = _tls_timeout(sock, state)
    deadline = None if timeout is None else time.monotonic() + timeout
    while view:
        if state.closed:
            raise ConnectionClosed()
        wait = _TLS_POLL
        if deadline is not None:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("timed out")
            wait = min(wait, remaining)
        want_read = False
        with state.io_lock:
            if state.closed:
                raise ConnectionClosed()
            old_timeout = sock.gettimeout()
            try:
                sock.settimeout(0.0)
                try:
                    sent = sock.send(view)
                except (BlockingIOError, socket.timeout, ssl.SSLWantWriteError):
                    sent = 0
                except ssl.SSLWantReadError:
                    sent = 0
                    want_read = True
                except (OSError, ValueError):
                    raise ConnectionClosed() from None
            finally:
                try:
                    sock.settimeout(old_timeout)
                except (OSError, ValueError):
                    pass
        if sent:
            view = view[sent:]
            if timeout is not None:
                deadline = time.monotonic() + timeout
            continue
        try:
            if want_read:
                readable, _, _ = select.select([sock], [], [], wait)
                if not readable:
                    continue
            else:
                _, writable, _ = select.select([], [sock], [], wait)
                if not writable:
                    continue
        except (OSError, ValueError):
            if state.closed:
                raise ConnectionClosed() from None
            raise ConnectionClosed() from None


def recv_msg(sock: socket.socket) -> dict:
    """收一則完整的訊息。

    對方正常關閉（剛好在兩則訊息之間）丟 ConnectionClosed(partial=False)，
    關在半則中間丟 ConnectionClosed(partial=True)，格式錯誤丟 ProtocolError。
    逾時照原樣丟 socket.timeout（TimeoutError）。
    """
    if isinstance(sock, ssl.SSLSocket):
        timeout = _tls_timeout(sock, _tls_io(sock))
        header = _tls_recv_exact(sock, HEADER.size, at_boundary=True, timeout=timeout)
        (n,) = HEADER.unpack(header)
        _check_length(n)
        return decode_payload(
            _tls_recv_exact(sock, n, at_boundary=False, timeout=timeout))
    header = _recv_exact(sock, HEADER.size, at_boundary=True)
    (n,) = HEADER.unpack(header)
    _check_length(n)
    return decode_payload(_recv_exact(sock, n, at_boundary=False))


def _tls_recv_exact(sock, n: int, at_boundary: bool, timeout) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        chunk = _tls_recv_some(sock, n - len(buf), timeout)
        if not chunk:
            raise ConnectionClosed(partial=not (at_boundary and not buf))
        buf += chunk
    return bytes(buf)


def _tls_recv_some(sock, n: int, timeout):
    """在鎖內做一次非阻塞 recv；等資料時放掉鎖，讓其他 thread 可以送訊息。

    timeout 是「每次等待資料」的閒置上限（和明文 recv 一致）：收到一段就重新計時，
    不會因為整則訊息傳得比 timeout 久就被切斷。
    """
    state = _tls_io(sock)
    deadline = None if timeout is None else time.monotonic() + timeout
    while True:
        if state.closed:
            return b""
        wait = _TLS_POLL
        if deadline is not None:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("timed out")
            wait = min(wait, remaining)
        with state.io_lock:
            if state.closed:
                return b""
            try:
                has_data = sock.pending() > 0   # TLS 已解密但還沒被 recv 讀走的資料
            except (OSError, ValueError):
                return b""
        if not has_data:
            try:
                readable, _, _ = select.select([sock], [], [], wait)
            except (OSError, ValueError):
                return b""
            if not readable:
                continue
        with state.io_lock:
            if state.closed:
                return b""
            old_timeout = sock.gettimeout()
            try:
                sock.settimeout(0.0)
                try:
                    chunk = sock.recv(n)
                except (BlockingIOError, socket.timeout, ssl.SSLWantReadError,
                        ssl.SSLWantWriteError):
                    chunk = None
            finally:
                try:
                    sock.settimeout(old_timeout)
                except (OSError, ValueError):
                    pass
            if chunk is None:
                continue
            return chunk


def close_socket(sock: socket.socket) -> None:
    """關掉 socket；TLS 連線只跟短暫的 io_lock 同步，不會被慢速 send／recv 卡住。"""
    if isinstance(sock, ssl.SSLSocket):
        state = _tls_io(sock)
        with state.io_lock:
            if state.closed:
                return
            state.closed = True
            _shutdown_close(sock)
    else:
        _shutdown_close(sock)


def _shutdown_close(sock) -> None:
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass
    try:
        sock.close()
    except OSError:
        pass


def _recv_exact(sock: socket.socket, n: int, at_boundary: bool) -> bytes:
    # recv() 一次可能只給一部分，所以要一直收到滿 n bytes。
    # 每次只要求「還差的量」，多出來的下一則訊息會留在 socket 裡，不會被吃掉。
    buf = bytearray()
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise ConnectionClosed(partial=not (at_boundary and not buf))
        buf += chunk
    return bytes(buf)


# ---------- TLS ----------

def server_context(certfile: str = DEFAULT_CERT, keyfile: str = DEFAULT_KEY) -> ssl.SSLContext:
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain(certfile, keyfile)
    return ctx


def client_context(cafile: str = DEFAULT_CERT) -> ssl.SSLContext:
    """只信任這一張 server 憑證（pinning）。

    自簽憑證本身就是唯一的 CA，所以任何別人產生的憑證都會被拒絕。
    不檢查主機名稱：demo 時 server 的 IP 不固定，安全性由「只信這一張憑證」保證。
    """
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_REQUIRED
    ctx.load_verify_locations(cafile=cafile)
    return ctx


def listen(host: str, port: int, backlog: int = 16) -> socket.socket:
    """開一個監聽中的 TCP socket（還沒有 TLS，TLS 在 accept 時才包）。"""
    return socket.create_server((host, port), backlog=backlog)


def wrap_server(conn: socket.socket, ctx: ssl.SSLContext | None,
                handshake_timeout: float | None = 10.0):
    """對已 accept 的連線做 TLS 交握（ctx 為 None 代表 --no-tls）。

    server 可在自己的 worker thread 呼叫，避免一個不送 ClientHello 的連線
    卡住 accept 迴圈；失敗時關掉 conn 並把例外往上丟。
    """
    if ctx is None:
        return conn
    conn.settimeout(handshake_timeout)
    try:
        tls = ctx.wrap_socket(conn, server_side=True)
    except Exception:
        try:
            conn.close()
        except OSError:
            pass
        raise
    tls.settimeout(None)
    return tls


def accept(lsock: socket.socket, ctx: ssl.SSLContext | None,
           handshake_timeout: float | None = 10.0):
    """接受一個連線並完成 TLS 交握。ctx 為 None 代表 --no-tls。

    交握失敗（例如對方不是 TLS）會丟 ssl.SSLError / OSError，呼叫端記 log 後繼續 accept 即可。
    """
    conn, addr = lsock.accept()
    return wrap_server(conn, ctx, handshake_timeout), addr


def connect(host: str, port: int, *, tls: bool = True, cafile: str = DEFAULT_CERT,
            timeout: float | None = 10.0) -> socket.socket:
    """連到 server。tls=False 對應 --no-tls。

    timeout 只用在連線和交握，回傳的 socket 是阻塞模式。
    """
    sock = socket.create_connection((host, port), timeout=timeout)
    if tls:
        try:
            sock = client_context(cafile).wrap_socket(sock)
        except Exception:
            sock.close()
            raise
    sock.settimeout(None)
    return sock


def add_tls_args(parser) -> None:
    """給 server / client 的 argparse 共用：--no-tls、--cert、--key。"""
    parser.add_argument("--no-tls", action="store_true",
                        help="不加密（只用於 Wireshark 對比 demo）")
    parser.add_argument("--cert", default=DEFAULT_CERT, help="server 憑證（client 用來驗證）")
    parser.add_argument("--key", default=DEFAULT_KEY, help="server 私鑰（只有 server 需要）")
