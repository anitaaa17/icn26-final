import importlib.util
import json
import pathlib
import socket
import ssl
import threading
import time

import pytest

import echo_demo
import netproto
from netproto import HEADER, MAX_DEPTH, MAX_MSG, ConnectionClosed, FrameDecoder, ProtocolError

ROOT = pathlib.Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("gen_cert", ROOT / "scripts" / "gen_cert.py")
gen_cert = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gen_cert)


@pytest.fixture
def pair():
    a, b = socket.socketpair()
    a.settimeout(5)
    b.settimeout(5)
    yield a, b
    a.close()
    b.close()


def raw(payload: bytes) -> bytes:
    return HEADER.pack(len(payload)) + payload


# ---------- 基本收發 ----------

def test_roundtrip_keeps_unicode(pair):
    a, b = pair
    msg = {"type": "HELLO", "name": "海戰棋玩家", "version": 1}
    netproto.send_msg(a, msg)
    assert netproto.recv_msg(b) == msg


def test_wire_format_is_length_prefix_plus_utf8_json():
    data = netproto.encode({"type": "PING", "t": 1})
    (n,) = HEADER.unpack(data[:4])
    assert n == len(data) - 4
    assert json.loads(data[4:].decode("utf-8")) == {"type": "PING", "t": 1}


# ---------- 半則訊息 ----------

def test_recv_waits_for_half_message(pair):
    a, b = pair
    data = netproto.encode({"type": "FIRE", "seq": 3, "cell": 24})

    def dribble():  # 一次只送 1 byte，模擬 recv() 只拿到一部分
        for i in range(len(data)):
            a.send(data[i:i + 1])
            time.sleep(0.001)

    t = threading.Thread(target=dribble)
    t.start()
    assert netproto.recv_msg(b) == {"type": "FIRE", "seq": 3, "cell": 24}
    t.join()


def test_decoder_byte_by_byte():
    d = FrameDecoder()
    data = netproto.encode({"type": "A"})
    got = []
    for i in range(len(data)):
        got += d.feed(data[i:i + 1])
        if i < len(data) - 1:
            assert got == []
    assert got == [{"type": "A"}]
    assert d.pending == 0


# ---------- 多則黏在一起 ----------

def test_recv_splits_messages_sent_together(pair):
    a, b = pair
    msgs = [{"type": "A", "i": i} for i in range(3)]
    a.sendall(b"".join(netproto.encode(m) for m in msgs))  # 一次送出三則
    assert [netproto.recv_msg(b) for _ in msgs] == msgs


def test_decoder_multiple_and_trailing_half():
    d = FrameDecoder()
    second = netproto.encode({"type": "B"})
    got = d.feed(netproto.encode({"type": "A"}) + second[:5])
    assert got == [{"type": "A"}]
    assert d.pending == 5
    assert d.feed(second[5:]) == [{"type": "B"}]


# ---------- 超大訊息 ----------

def test_recv_rejects_oversized_length(pair):
    a, b = pair
    a.sendall(HEADER.pack(MAX_MSG + 1))  # 只送長度就該被拒，不用等內容
    with pytest.raises(ProtocolError, match="too large"):
        netproto.recv_msg(b)


def test_decoder_rejects_oversized_length():
    with pytest.raises(ProtocolError, match="too large"):
        FrameDecoder().feed(HEADER.pack(MAX_MSG + 1))


def test_send_rejects_oversized_message():
    with pytest.raises(ProtocolError, match="too large"):
        netproto.encode({"type": "X", "pad": "a" * MAX_MSG})


def test_exactly_max_size_is_allowed(pair):
    a, b = pair
    base = len(json.dumps({"type": "X", "pad": ""}, separators=(",", ":")))
    msg = {"type": "X", "pad": "a" * (MAX_MSG - base)}
    assert len(netproto.encode(msg)) == 4 + MAX_MSG
    t = threading.Thread(target=netproto.send_msg, args=(a, msg))
    t.start()
    assert netproto.recv_msg(b) == msg
    t.join()


# ---------- 格式錯誤 ----------

@pytest.mark.parametrize("payload, why", [
    (b"{not json", "invalid JSON"),
    (b"\xff\xfe", "invalid JSON"),          # 不是 UTF-8
    (b'{"seq": 1}', "no 'type'"),
    (b'{"type": 5}', "no 'type'"),
    (b'{"type": ""}', "no 'type'"),
    (b'["type"]', "JSON object"),
])
def test_recv_rejects_malformed(pair, payload, why):
    a, b = pair
    a.sendall(raw(payload))
    with pytest.raises(ProtocolError, match=why):
        netproto.recv_msg(b)


def test_send_rejects_missing_type():
    with pytest.raises(ProtocolError):
        netproto.encode({"seq": 1})


# ---------- 連線關閉 ----------

def test_close_between_messages(pair):
    a, b = pair
    a.close()
    with pytest.raises(ConnectionClosed) as e:
        netproto.recv_msg(b)
    assert e.value.partial is False


def test_close_in_middle_of_message(pair):
    a, b = pair
    a.sendall(netproto.encode({"type": "A"})[:6])
    a.close()
    with pytest.raises(ConnectionClosed) as e:
        netproto.recv_msg(b)
    assert e.value.partial is True


# ---------- TLS echo ----------

needs_openssl = pytest.mark.skipif(gen_cert.find_openssl() is None, reason="需要 openssl 產生憑證")


@pytest.fixture(scope="module")
def certs(tmp_path_factory):
    return gen_cert.gen_cert(tmp_path_factory.mktemp("certs"))


def run_echo_server(ctx):
    lsock = netproto.listen("127.0.0.1", 0)
    stop = threading.Event()
    t = threading.Thread(target=echo_demo.serve, args=(lsock, ctx, stop), daemon=True)
    t.start()

    def shutdown():
        stop.set()
        lsock.close()

    return lsock.getsockname()[1], shutdown


@needs_openssl
def test_tls_echo_roundtrip(certs):
    cert, key = certs
    port, shutdown = run_echo_server(netproto.server_context(cert, key))
    try:
        with netproto.connect("127.0.0.1", port, cafile=cert) as sock:
            assert isinstance(sock, ssl.SSLSocket)
            for text in ["第一則", "第二則"]:
                netproto.send_msg(sock, {"type": "SAY", "text": text})
                assert netproto.recv_msg(sock) == {
                    "type": "ECHO", "body": {"type": "SAY", "text": text}}
    finally:
        shutdown()


@needs_openssl
def test_client_rejects_server_with_other_cert(certs, tmp_path):
    cert, key = certs
    other_cert, _ = gen_cert.gen_cert(tmp_path / "other")  # 冒充者的憑證
    port, shutdown = run_echo_server(netproto.server_context(cert, key))
    try:
        with pytest.raises(ssl.SSLCertVerificationError):
            netproto.connect("127.0.0.1", port, cafile=other_cert)
    finally:
        shutdown()


@needs_openssl
def test_tls_concurrent_recv_and_send_are_serialized(certs):
    """同一條 TLS 連線：一個 thread 在 recv 等資料時，其他 thread 送訊息不會相撞。"""
    cert, key = certs
    port, shutdown = run_echo_server(netproto.server_context(cert, key))
    try:
        with netproto.connect("127.0.0.1", port, cafile=cert) as sock:
            got = []
            errors = []
            lock = threading.Lock()

            def reader():
                try:
                    for _ in range(60):
                        msg = netproto.recv_msg(sock)
                        with lock:
                            got.append(msg)
                except Exception as exc:   # noqa: BLE001
                    with lock:
                        errors.append(exc)

            def sender(kind: str):
                try:
                    for i in range(30):
                        netproto.send_msg(sock, {"type": kind, "t": i})
                        time.sleep(0.002)
                except Exception as exc:   # noqa: BLE001
                    with lock:
                        errors.append(exc)

            reader_thread = threading.Thread(target=reader, daemon=True)
            reader_thread.start()
            time.sleep(0.05)   # 讓 reader 卡在 recv_msg 等資料
            senders = [threading.Thread(target=sender, args=(kind,), daemon=True)
                       for kind in ("SAY", "PING")]
            for t in senders:
                t.start()
            for t in senders:
                t.join(10)
            reader_thread.join(10)
            assert not errors, errors
            assert len(got) == 60, len(got)
    finally:
        shutdown()



# ---------- 格式錯誤 / 併發 / 逾時邊界 ----------

def test_encode_rejects_lone_surrogate():
    """JSON 轉義可解出孤代理字元，但無法重新編成 UTF-8：要丟 ProtocolError 而不是 UnicodeEncodeError。"""
    with pytest.raises(ProtocolError):
        netproto.encode({"type": "HELLO", "name": "\ud800"})


def test_decode_rejects_deeply_nested_json():
    payload = b'{"type":"X","a":' + b"[" * 2000 + b"]" * 2000 + b"}"
    with pytest.raises(ProtocolError):
        netproto.decode_payload(payload)


def test_encode_rejects_deeply_nested_object():
    nested = []
    for _ in range(MAX_DEPTH + 1):
        nested = [nested]
    with pytest.raises(ProtocolError, match="nested too deeply"):
        netproto.encode({"type": "X", "a": nested})


def test_nesting_check_ignores_brackets_inside_strings():
    msg = {"type": "X", "pad": "[" * 100 + "]" * 100}
    data = netproto.encode(msg)
    assert netproto.decode_payload(data[HEADER.size:]) == msg


@needs_openssl
def test_tls_recv_timeout_is_idle_between_chunks(certs):
    """TLS recv 的 timeout 是每段等待資料的閒置上限，不是整則訊息的 deadline。"""
    cert, key = certs
    data = netproto.encode({"type": "X"})
    lsock = netproto.listen("127.0.0.1", 0)
    server_errors = []
    done = threading.Event()

    def serve_one():
        try:
            conn, _ = lsock.accept()
            tls = netproto.wrap_server(conn, netproto.server_context(cert, key))
            try:
                for i in range(len(data)):
                    tls.sendall(data[i:i + 1])
                    time.sleep(0.05)
                done.wait(3)   # 保持連線開著，讓 client 驗「沒資料會逾時」
            finally:
                netproto.close_socket(tls)
        except Exception as exc:   # noqa: BLE001
            server_errors.append(exc)

    thread = threading.Thread(target=serve_one, daemon=True)
    thread.start()
    try:
        with netproto.connect("127.0.0.1", lsock.getsockname()[1], cafile=cert) as sock:
            sock.settimeout(0.3)
            # 16 bytes * 0.05s ≈ 0.8s > 0.3s，但每次間隔都 < 0.3s → 應收完整則
            assert netproto.recv_msg(sock) == {"type": "X"}
            sock.settimeout(0.15)
            with pytest.raises(TimeoutError):
                netproto.recv_msg(sock)   # 真的沒資料時仍會逾時
    finally:
        done.set()
        lsock.close()
        thread.join(3)
    assert not server_errors, server_errors


@needs_openssl
def test_tls_close_does_not_wait_for_blocked_sender(certs):
    """對面不讀時 send_msg 卡在等可寫；close_socket() 仍要立刻返回，送出端收到例外。"""
    cert, key = certs
    lsock = netproto.listen("127.0.0.1", 0)
    accepted = {}
    ready = threading.Event()
    stop = threading.Event()

    def serve_one():
        try:
            conn, _ = lsock.accept()
            tls = netproto.wrap_server(conn, netproto.server_context(cert, key))
            accepted["sock"] = tls
            ready.set()
            stop.wait(5)   # 不讀任何資料，讓 client 的 send buffer 塞滿
        except Exception as exc:   # noqa: BLE001
            accepted["err"] = exc
        finally:
            ready.set()
            sock_obj = accepted.get("sock")
            if sock_obj is not None:
                netproto.close_socket(sock_obj)

    server_thread = threading.Thread(target=serve_one, daemon=True)
    server_thread.start()
    sock = netproto.connect("127.0.0.1", lsock.getsockname()[1], cafile=cert)
    assert ready.wait(3)
    errors = []

    def flood():
        try:
            for _ in range(200):
                netproto.send_msg(sock, {"type": "SAY", "pad": "x" * 60000})
        except Exception as exc:   # noqa: BLE001
            errors.append(exc)

    sender = threading.Thread(target=flood, daemon=True)
    sender.start()
    try:
        time.sleep(0.3)
        assert sender.is_alive(), "send buffer 沒有塞滿，測試無法驗證阻塞情境"
        started = time.monotonic()
        netproto.close_socket(sock)
        elapsed = time.monotonic() - started
        sender.join(3)
        assert elapsed < 1.0, f"close_socket 被阻塞的 send 卡住 {elapsed:.2f}s"
        assert not sender.is_alive()
        assert errors and isinstance(
            errors[0], (netproto.ConnectionClosed, OSError)), errors
    finally:
        stop.set()
        lsock.close()
        netproto.close_socket(sock)
        server_thread.join(3)


def test_no_tls_echo_roundtrip():
    port, shutdown = run_echo_server(None)
    try:
        with netproto.connect("127.0.0.1", port, tls=False) as sock:
            assert not isinstance(sock, ssl.SSLSocket)
            netproto.send_msg(sock, {"type": "SAY", "text": "明文"})
            assert netproto.recv_msg(sock)["body"]["text"] == "明文"
    finally:
        shutdown()


# ---------- 找 openssl ----------

def fake_which(found):
    return lambda name: found.get(name)


def test_find_openssl_prefers_path():
    which = fake_which({"openssl": "/usr/bin/openssl", "git": None})
    assert gen_cert.find_openssl(which, environ={}, windows=True) == "/usr/bin/openssl"


def test_find_openssl_uses_git_install_on_windows(tmp_path):
    git_root = tmp_path / "Git"
    (git_root / "cmd").mkdir(parents=True)
    (git_root / "cmd" / "git.exe").touch()
    (git_root / "usr" / "bin").mkdir(parents=True)
    (git_root / "usr" / "bin" / "openssl.exe").touch()
    (git_root / "ucrt64" / "bin").mkdir(parents=True)
    (git_root / "ucrt64" / "bin" / "openssl.exe").touch()

    which = fake_which({"git": str(git_root / "cmd" / "git.exe")})  # PATH 上只有 git，沒有 openssl
    found = gen_cert.find_openssl(which, environ={}, windows=True)
    assert pathlib.Path(found) == (git_root / "ucrt64" / "bin" / "openssl.exe").resolve()


def test_find_openssl_uses_program_files(tmp_path):
    (tmp_path / "Git" / "usr" / "bin").mkdir(parents=True)
    (tmp_path / "Git" / "usr" / "bin" / "openssl.exe").touch()
    found = gen_cert.find_openssl(fake_which({}), environ={"ProgramFiles": str(tmp_path)}, windows=True)
    assert pathlib.Path(found) == tmp_path / "Git" / "usr" / "bin" / "openssl.exe"


def test_find_openssl_not_found(tmp_path):
    assert gen_cert.find_openssl(fake_which({}), environ={"ProgramFiles": str(tmp_path)},
                                 windows=True) is None
    assert gen_cert.find_openssl(fake_which({}), environ={}, windows=False) is None
