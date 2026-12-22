"""Server 大廳（S02）：配對與轉發。

對應需求 L-1～L-7、E-5，協定見 docs/PROTOCOL.md 2.1。Server 只負責：

- 收 `HELLO` 驗版本 → 回 `WELCOME`；版本不符回 `ERROR` 並關連線
- 依進入順序兩兩配對 → 雙方收 `MATCHED`（`match_id`、`seat`、`opponent`、`rematch`）
- `RELAY` 原封不動轉給同一局的對手，不解讀 `body`
- 一方斷線 → 另一方收 `OPPONENT_LEFT`，這一局清掉
- `PING` 回 `PONG`；`IDLE_TIMEOUT` 秒沒收到任何訊息就當斷線
- 格式錯或超過 64 KB → 中斷該連線，server 本身不掛

每個連線一條 thread，thread 只動自己的 socket；配對佇列這種跨 thread 的
共用資料一律在鎖內動，同一個 socket 可能被對方的 thread 轉發時用到，發送有鎖。
"""

from __future__ import annotations

import argparse
import secrets
import ssl
import threading

import netproto
from config import IDLE_TIMEOUT

# 協定版本（HELLO.version，JSON 整數），和 PROTOCOL.md 一起改
PROTOCOL_VERSION = 1


class GameServer:
    """大廳與每個連線的 thread 管理。共用資料（等待佇列）全部在 lobby 鎖內動。"""

    def __init__(self, *, idle_timeout: float | None = None,
                 tls_ctx: "ssl.SSLContext | None" = None):
        self.tls_ctx = tls_ctx
        # 30 秒沒收到任何訊息（含 PING）就斷線；demo 可以調短
        self.idle_timeout = IDLE_TIMEOUT if idle_timeout is None else idle_timeout
        self.lobby = Lobby()
        self._stopping = False
        self._lsock = None
        self._accept_thread: threading.Thread | None = None
        self._workers: list[tuple[threading.Thread, "Player"]] = []
        self._workers_lock = threading.Lock()

    def serve_forever(self, lsock) -> None:
        """accept 迴圈：每個連線一條 thread；TLS 交握在 worker 做，不會卡住新連線。"""
        with self._workers_lock:
            self._lsock = lsock
            self._accept_thread = threading.current_thread()
        try:
            try:
                lsock.settimeout(0.5)   # 讓 shutdown() 不必等 accept 卡到有人連線
            except OSError:
                return   # thread 啟動前 listener 已被 shutdown()／close()
            while not self._stopping:
                try:
                    conn, addr = lsock.accept()
                except TimeoutError:
                    continue
                except OSError as err:
                    if self._stopping or lsock.fileno() < 0:
                        break
                    log(f"accept failed: {err!r}")
                    continue
                try:
                    conn.settimeout(None)
                except OSError:
                    conn.close()
                    continue
                player = Player(self, conn, addr)
                thread = threading.Thread(target=player.run, daemon=True)
                with self._workers_lock:
                    self._workers = [(t, p) for t, p in self._workers if t.is_alive()]
                    self._workers.append((thread, player))
                thread.start()
        finally:
            with self._workers_lock:
                if self._lsock is lsock:
                    self._lsock = None

    def shutdown(self) -> None:
        """停止 accept（關 listener），並關掉仍在線的 socket 讓 worker thread 收尾。"""
        self._stopping = True
        with self._workers_lock:
            lsock = self._lsock
            self._lsock = None
            workers = list(self._workers)
        if lsock is not None:
            try:
                lsock.close()
            except OSError:
                pass
        for _, player in workers:
            player.alive = False
            netproto.close_socket(player.sock)

    def join_workers(self, timeout: float = 2.0) -> None:
        """等 accept thread 與目前的連線 thread 結束（最多等 timeout 秒）。"""
        with self._workers_lock:
            accept_thread = self._accept_thread
            workers = list(self._workers)
        threads = [thread for thread, _ in workers]
        if accept_thread is not None and accept_thread is not threading.current_thread():
            threads.append(accept_thread)
        for thread in threads:
            if thread.is_alive():
                thread.join(timeout)


class Lobby:
    """配對佇列：依進入順序兩兩配對。共用資料只在鎖內動（L-3）。"""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._waiting: Player | None = None

    def wait_or_match(self, player: "Player") -> None:
        """把自己排進佇列；有人在等就配成一對，雙方各送 MATCHED。

        先到的人 seat 0（先攻）、後到的 seat 1。rematch 這裡固定 False，
        再來一局的重配（PROTOCOL 2.2）是之後 story 的事。
        """
        with self._lock:
            other = self._waiting
            if other is None or not other.alive:
                self._waiting = player
                return
            self._waiting = None
            # 配對欄位全部在鎖內設好:先到的人若恰好在這個空檔斷線,
            # leave() 一定看得到對手,不會漏送 OPPONENT_LEFT(競態修,L-6)
            match_id = secrets.token_hex(8)
            for seat, a, b in ((0, other, player), (1, player, other)):
                a.seat = seat
                a.match_id = match_id
                a.opponent = b
        self._notify_matched(other, _matched(match_id, 0, player.name))
        self._notify_matched(player, _matched(match_id, 1, other.name))

    def _notify_matched(self, target: "Player", msg: dict) -> None:
        """送 MATCHED；對象已離開（或被 leave 拆局）就不送，送失敗當它離開善後。"""
        with self._lock:
            if target.opponent is None or not target.opponent.alive:
                return
        try:
            target.send(msg)
        except (OSError, TimeoutError) as err:
            # 配對通知失敗不丟回新玩家的 thread，改走 leave 通知另一邊（L-3／L-6）
            log(f"{getattr(target, 'addr', target.name)} matched send failed: {err!r}")
            self.leave(target)

    def leave(self, player: "Player") -> None:
        """連線結束的善後：離開等待佇列；在局內就通知對手並拆掉這一局（L-6）。"""
        with self._lock:
            if self._waiting is player:
                self._waiting = None
            opponent = player.opponent
            player.opponent = None
            if opponent is not None:
                opponent.opponent = None
                opponent.match_id = ""
        if opponent is not None:
            try:
                opponent.send({"type": "OPPONENT_LEFT", "reason": "disconnect"})
            except (OSError, TimeoutError):
                pass   # 對手的 socket 可能也壞了,通知失敗就不再丟例外(L-6)


def _matched(match_id: str, seat: int, opponent: str) -> dict:
    return {"type": "MATCHED", "match_id": match_id, "seat": seat,
            "opponent": opponent, "rematch": False}


def log(text: str) -> None:
    print(f"[server] {text}", flush=True)


class Player:
    """一個連線（S02）。run() 在自己的 thread 裡跑，只動自己的 socket。"""

    def __init__(self, server: GameServer, sock, addr):
        self.server = server
        self.sock = sock
        self.addr = addr
        self.player_id = secrets.token_hex(4)
        self.name = ""
        self.seat = -1
        self.opponent: "Player | None" = None
        self.match_id = ""
        self.alive = True
        self._send_lock = threading.Lock()  # 對方的 thread 會用這個 socket 轉發訊息

    # ---------- 發送（有鎖，兩邊 thread 都可能用同一個 socket 送） ----------

    def send(self, obj: dict) -> None:
        with self._send_lock:
            if self.alive:
                netproto.send_msg(self.sock, obj)

    # ---------- 連線生命週期 ----------

    def run(self) -> None:
        try:
            if self.server.tls_ctx is not None:
                try:
                    tls = netproto.wrap_server(self.sock, self.server.tls_ctx)
                except (OSError, ssl.SSLError, TimeoutError) as err:
                    if not self.server._stopping:
                        log(f"{self.addr} TLS handshake failed: {err!r}")
                    return
                if not self.alive:
                    netproto.close_socket(tls)
                    return
                self.sock = tls
            if self._handshake():
                self.server.lobby.wait_or_match(self)
                self._serve()
        except netproto.ProtocolError as err:
            # 格式錯誤或超過 64 KB：中斷這個連線，server 本身不掛（E-5）
            log(f"{self.addr} protocol error: {err}")
        except (netproto.ConnectionClosed, TimeoutError, OSError) as err:
            # 對方正常關閉或逾時：記一筆就好，善後交給 _close
            # （server.shutdown() 主動關 socket 收尾時不記，demo 輸出才乾淨）
            if not self.server._stopping:
                log(f"{self.addr} connection ended: {err}")
        finally:
            self._close()

    def _handshake(self) -> bool:
        """第一則訊息一定是 HELLO；版本不符回 ERROR 並關連線（L-2）。"""
        self.sock.settimeout(30.0)
        try:
            msg = netproto.recv_msg(self.sock)
        except (netproto.ConnectionClosed, TimeoutError) as err:
            log(f"{self.addr} left before HELLO: {err}")
            return False
        if msg.get("type") != "HELLO":
            self.send({"type": "ERROR", "code": "expected_hello",
                       "message": "first message must be HELLO"})
            return False
        version = msg.get("version")
        # 型別也要檢查：Python 的 "1"、True、1.0 跟 1 比較不相等或會誤判相等
        if type(version) is not int or version != PROTOCOL_VERSION:
            self.send({"type": "ERROR", "code": "version_mismatch",
                       "message": f"server speaks version {PROTOCOL_VERSION}"})
            return False
        name = msg.get("name")
        if not isinstance(name, str) or not 1 <= len(name) <= 16:
            self.send({"type": "ERROR", "code": "bad_name",
                       "message": "name must be 1-16 characters"})
            return False
        try:
            name.encode("utf-8")   # 擋掉 JSON 轉義產生的孤代理字元（無法重新編碼）
        except UnicodeEncodeError:
            self.send({"type": "ERROR", "code": "bad_name",
                       "message": "name must be valid UTF-8"})
            return False
        self.name = name
        self.send({"type": "WELCOME", "player_id": self.player_id})
        log(f"{self.addr} hello name={name!r} id={self.player_id}")
        return True

    def _serve(self) -> None:
        """配對後的訊息迴圈（L-4～L-7）。"""
        while self.alive:
            self.sock.settimeout(self.server.idle_timeout)
            try:
                msg = netproto.recv_msg(self.sock)
            except TimeoutError:
                log(f"{self.addr} idle {self.server.idle_timeout}s, closing")
                return
            kind = msg["type"]
            if kind == "PING":
                self.send({"type": "PONG", "t": msg.get("t", 0)})
            elif kind == "RELAY":
                self._relay(msg)
            else:
                self.send({"type": "ERROR", "code": "unknown_type",
                           "message": f"unknown type {kind!r}"})

    def _relay(self, msg: dict) -> None:
        """RELAY 原封不動轉給同一局的對手（L-4）：不解讀 body 的內容。"""
        body = msg.get("body")
        if not isinstance(body, dict):
            raise netproto.ProtocolError("RELAY has no body object")
        opponent = self.opponent
        if opponent is None or not opponent.alive:
            self.send({"type": "ERROR", "code": "not_matched",
                       "message": "no opponent to relay to"})
            return
        try:
            opponent.send({"type": "RELAY", "body": body})
        except (OSError, TimeoutError) as err:
            # 對手連線已壞:當成對手離開善後,不把例外丟回送訊息方的 thread
            # (丟出去的話 run() 會關掉沒做錯事的送訊息方;競態修,L-4/L-6)
            log(f"{opponent.addr} relay target gone: {err!r}")
            self.server.lobby.leave(opponent)

    def _close(self) -> None:
        self.alive = False
        netproto.close_socket(self.sock)
        self.server.lobby.leave(self)


def main() -> None:
    """python server.py [--host H] [--port N] [--no-tls] [--cert F] [--key F]

    先用 --no-tls 開發；正式跑 TLS 用 scripts/gen_cert.py 產憑證。
    """
    parser = argparse.ArgumentParser(description="海戰棋 server（S02）")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=5555)
    parser.add_argument("--no-tls", action="store_true", help="不用 TLS（demo 對比用）")
    parser.add_argument("--cert", default=netproto.DEFAULT_CERT)
    parser.add_argument("--key", default=netproto.DEFAULT_KEY)
    args = parser.parse_args()

    tls_ctx = None
    if not args.no_tls:
        tls_ctx = netproto.server_context(args.cert, args.key)
    game = GameServer(tls_ctx=tls_ctx)
    lsock = netproto.listen(args.host, args.port)
    mode = "--no-tls" if args.no_tls else "TLS"
    log(f"listening on {args.host}:{lsock.getsockname()[1]} ({mode})")
    try:
        game.serve_forever(lsock)
    except KeyboardInterrupt:
        game.shutdown()


if __name__ == "__main__":
    main()
