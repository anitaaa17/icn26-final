"""server.py 的測試：真實 socket 在本機隨機 port 上跑（S02）。

每個測試自己起一個 GameServer（daemon thread），結束時關掉；
idle timeout 調短（0.3 秒）讓逾時測試秒回。
"""

import importlib.util
import json
import pathlib
import socket
import threading
import time

import netproto
import server as server_mod
import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("gen_cert", ROOT / "scripts" / "gen_cert.py")
gen_cert = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gen_cert)
needs_openssl = pytest.mark.skipif(gen_cert.find_openssl() is None,
                                   reason="需要 openssl 產生憑證")


@pytest.fixture(scope="module")
def certs(tmp_path_factory):
    return gen_cert.gen_cert(tmp_path_factory.mktemp("certs"))


class Client:
    """測試用的小 client：包住 socket，收送訊息帶逾時。"""

    def __init__(self, port: int):
        self.sock = netproto.connect("127.0.0.1", port, tls=False)
        self.welcome: dict | None = None

    def send(self, obj: dict) -> None:
        netproto.send_msg(self.sock, obj)

    def recv(self, timeout: float = 2.0) -> dict:
        self.sock.settimeout(timeout)
        return netproto.recv_msg(self.sock)

    def close(self) -> None:
        try:
            self.sock.close()
        except OSError:
            pass


class Harness:
    """起一個本機 GameServer + 開假 client 的小工具。"""

    def __init__(self, idle_timeout: float = 2.0):
        self.game = server_mod.GameServer(idle_timeout=idle_timeout)
        self.lsock = netproto.listen("127.0.0.1", 0)
        self.port = self.lsock.getsockname()[1]
        self.clients: list[Client] = []   # 收尾時統一關掉,避免 ResourceWarning
        threading.Thread(target=self.game.serve_forever, args=(self.lsock,),
                         daemon=True).start()

    def client(self, name: str = "阿明", version: int = 1) -> Client:
        c = Client(self.port)
        self.clients.append(c)
        c.send({"type": "HELLO", "name": name, "version": version})
        reply = c.recv()
        if reply["type"] == "WELCOME":
            c.welcome = reply
        return c

    def pair(self, name_a: str = "小明", name_b: str = "阿花") -> tuple[Client, Client]:
        """兩個 client 配成一對，回 (a, b)，雙方已收 WELCOME + MATCHED。"""
        a = self.client(name_a)
        b = self.client(name_b)
        ma = a.recv()
        mb = b.recv()
        assert ma["type"] == "MATCHED" and mb["type"] == "MATCHED"
        return a, b

    def stop(self) -> None:
        for client in self.clients:
            client.close()
        self.game.shutdown()
        try:
            self.lsock.close()
        except OSError:
            pass


@pytest.fixture()
def srv():
    harness = Harness(idle_timeout=2.0)
    yield harness
    harness.stop()


# ---------- HELLO / WELCOME（L-2） ----------

def test_hello_welcome(srv):
    c = srv.client("阿明")
    assert c.welcome["type"] == "WELCOME"
    assert isinstance(c.welcome["player_id"], str) and c.welcome["player_id"]


def test_hello_version_mismatch_gets_error(srv):
    c = Client(srv.port)   # 不用 helper，HELLO 自己送，避免被 helper 先收掉 ERROR
    try:
        c.send({"type": "HELLO", "name": "x", "version": 999})
        reply = c.recv()
        assert reply["type"] == "ERROR"
        assert reply["code"] == "version_mismatch"
        # 版本不符會被關連線
        with pytest.raises((netproto.ConnectionClosed, OSError, TimeoutError)):
            netproto.recv_msg(c.sock)
    finally:
        c.close()


@pytest.mark.parametrize("version", ["1", True, 1.0, None, [1], {"v": 1}])
def test_hello_version_must_be_integer_one(srv, version):
    """PROTOCOL.md：version 是 JSON 整數 1，型別或數值不對都回 ERROR（版本不符）。"""
    c = Client(srv.port)
    try:
        c.send({"type": "HELLO", "name": "x", "version": version})
        reply = c.recv()
        assert reply["type"] == "ERROR"
        assert reply["code"] == "version_mismatch"
        with pytest.raises((netproto.ConnectionClosed, OSError, TimeoutError)):
            netproto.recv_msg(c.sock)
    finally:
        c.close()


def test_hello_missing_version_gets_error(srv):
    """完全沒帶 version 欄位也算版本不符。"""
    c = Client(srv.port)
    try:
        c.send({"type": "HELLO", "name": "x"})
        reply = c.recv()
        assert reply["type"] == "ERROR"
        assert reply["code"] == "version_mismatch"
        with pytest.raises((netproto.ConnectionClosed, OSError, TimeoutError)):
            netproto.recv_msg(c.sock)
    finally:
        c.close()


# ---------- 配對（L-3） ----------

def test_pair_in_order_sends_matched(srv):
    a = srv.client("小明")
    b = srv.client("阿花")
    ma = a.recv()
    mb = b.recv()
    assert ma["type"] == "MATCHED" and mb["type"] == "MATCHED"
    assert ma["match_id"] == mb["match_id"]
    assert {ma["seat"], mb["seat"]} == {0, 1}
    assert ma["opponent"] == "阿花" and mb["opponent"] == "小明"
    assert ma["rematch"] is False


# ---------- RELAY 轉發（L-4） ----------

def test_relay_forwarded_untouched(srv):
    a, b = srv.pair()
    body = {"type": "FIRE", "cell": 30}
    a.send({"type": "RELAY", "body": body})
    got = b.recv()
    assert got["type"] == "RELAY"
    assert got["body"] == body


def test_relay_before_match_gets_error(srv):
    a = srv.client("孤鳥")
    a.send({"type": "RELAY", "body": {"type": "FIRE", "cell": 0}})
    reply = a.recv()
    assert reply["type"] == "ERROR" and reply["code"] == "not_matched"


# ---------- 斷線（L-6） ----------

def test_opponent_left_on_disconnect(srv):
    a, b = srv.pair()
    a.close()
    assert b.recv() == {"type": "OPPONENT_LEFT", "reason": "disconnect"}


# ---------- 逾時（L-7） ----------

def test_idle_timeout_closes():
    harness = Harness(idle_timeout=0.3)
    try:
        a, b = harness.pair()
        # a 什麼都不送：0.3 秒後被 server 關掉
        with pytest.raises((netproto.ConnectionClosed, TimeoutError)):
            for _ in range(10):
                a.recv()
    finally:
        harness.stop()


# ---------- PING / PONG ----------

def test_ping_pong(srv):
    a, b = srv.pair()
    a.send({"type": "PING", "t": 12345})
    pong = a.recv()
    assert pong["type"] == "PONG" and pong["t"] == 12345


# ---------- 格式錯誤不掛 server（E-5） ----------

def test_bad_format_drops_connection_but_server_survives(srv):
    a, b = srv.pair()
    a.sock.sendall(b"\x00\x00\x00\x14" + b"x" * 20)  # 合法長度 + 亂碼（不是 JSON）
    with pytest.raises((netproto.ConnectionClosed, netproto.ProtocolError,
                        ConnectionError, OSError)):
        netproto.recv_msg(a.sock)
    # server 還活著：新的兩個 client 還是能配對
    c, d = srv.pair()
    assert c.welcome["player_id"] and d.welcome["player_id"]


def test_oversized_message_dropped_but_server_survives(srv):
    a, b = srv.pair()
    # 假長度 70000 > 64 KB 上限 → server 中斷這個連線，自己不掛
    a.sock.sendall((70000).to_bytes(4, "big") + b"y" * 100)
    with pytest.raises((netproto.ConnectionClosed, netproto.ProtocolError,
                        ConnectionError, OSError)):
        netproto.recv_msg(a.sock)
    c, d = srv.pair()
    assert c.welcome["player_id"] and d.welcome["player_id"]


def test_three_matches_concurrent(srv):
    """同時 3 局互不影響（L-5）：三對各自 relay 互不干擾。"""
    pairs = []
    match_ids = set()
    for i in range(3):
        a = srv.client(f"甲{i}")
        b = srv.client(f"乙{i}")
        ma = a.recv()
        mb = b.recv()
        assert ma["type"] == "MATCHED" and mb["type"] == "MATCHED"
        assert ma["match_id"] == mb["match_id"]
        match_ids.add(ma["match_id"])
        pairs.append((a, b))
    assert len(match_ids) == 3   # 三局的 match_id 各自不同
    for i, (a, b) in enumerate(pairs):
        body = {"type": "FIRE", "cell": i}
        a.send({"type": "RELAY", "body": body})
        got = b.recv()
        assert got["type"] == "RELAY" and got["body"] == body


# ---------- 競態/壞連線的重現測試(同學 review 回報,2026-12-19) ----------


class FakePlayer:
    """只有 Lobby 會用到的欄位,send 直接記下來。"""

    def __init__(self, name: str, *, fail_send: bool = False, on_send=None):
        self.name = name
        self.alive = True
        self.seat = -1
        self.match_id = ""
        self.opponent = None
        self.got: list[dict] = []
        self.fail_send = fail_send
        self.on_send = on_send

    def send(self, obj):
        if not self.alive:
            return
        if self.fail_send:
            raise ConnectionResetError("對方連線已經壞掉")
        self.got.append(obj)
        if self.on_send is not None:
            self.on_send(obj)


def test_pairing_send_failure_does_not_drop_other():
    """配對時先到的玩家 socket 已壞：後到的玩家不能被例外斷線，要收到 OPPONENT_LEFT。"""
    lobby = server_mod.Lobby()
    first = FakePlayer("先到", fail_send=True)
    second = FakePlayer("後到")
    lobby.wait_or_match(first)
    lobby.wait_or_match(second)   # 不該把 ConnectionResetError 丟進後到玩家的 thread
    assert second.got == [{"type": "OPPONENT_LEFT", "reason": "disconnect"}]
    assert second.opponent is None


def test_pairing_skips_matched_if_opponent_left_meanwhile():
    """送 MATCHED 途中對手剛好斷線：另一邊只收 OPPONENT_LEFT，不會再收到 MATCHED。"""
    lobby = server_mod.Lobby()
    first = FakePlayer("先到")
    second = FakePlayer("後到")

    def first_leaves_during_send(_msg):
        first.alive = False
        lobby.leave(first)

    first.on_send = first_leaves_during_send
    lobby.wait_or_match(first)
    lobby.wait_or_match(second)
    assert second.got == [{"type": "OPPONENT_LEFT", "reason": "disconnect"}]
    assert second.opponent is None


def test_waiting_player_leaves_while_being_matched(monkeypatch):
    """先到的玩家剛好在「配對中」斷線:後到的玩家不能被配給一個已經斷線、又沒有通知的人。

    做法:wait_or_match 產生 match_id(secrets.token_hex)時,模擬先到的玩家的 thread
    正好在這時候斷線、呼叫 leave()。斷線放在另一條 thread 跑,所以就算修好後
    token_hex 是在鎖裡面呼叫,也不會卡死。
    """
    lobby = server_mod.Lobby()
    first, second = FakePlayer("先到"), FakePlayer("後到")
    lobby.wait_or_match(first)                 # first 進佇列等待

    real_token_hex = server_mod.secrets.token_hex
    leaver = None

    def token_hex_then_first_disconnects(n):
        nonlocal leaver
        first.alive = False                    # Player._close:先標記斷線 …
        leaver = threading.Thread(target=lobby.leave, args=(first,))
        leaver.start()                         # … 再呼叫 leave()
        leaver.join(0.2)                       # 拿得到鎖就會在這裡跑完
        return real_token_hex(n)

    monkeypatch.setattr(server_mod.secrets, "token_hex", token_hex_then_first_disconnects)
    lobby.wait_or_match(second)
    leaver.join(2)

    stuck = second.opponent is first and not any(
        m.get("type") == "OPPONENT_LEFT" for m in second.got)
    assert not stuck, (
        "後到的玩家被配給一個已經斷線的人,卻沒有收到 OPPONENT_LEFT,會卡在這局出不來。"
        f"後到的玩家收到的訊息:{second.got}")


class FakeSock:
    """記下所有送出的位元組;broken=True 時模擬對方連線已經壞掉。"""

    def __init__(self, broken: bool = False):
        self.broken = broken
        self.sent = bytearray()

    def sendall(self, data):
        if self.broken:
            raise ConnectionResetError("對方連線已經壞掉")
        self.sent += data

    def settimeout(self, _):
        pass

    def close(self):
        pass

    def messages(self) -> list[dict]:
        return netproto.FrameDecoder().feed(bytes(self.sent))


def make_pair():
    game = server_mod.GameServer()
    a = server_mod.Player(game, FakeSock(), ("127.0.0.1", 1))
    b = server_mod.Player(game, FakeSock(broken=True), ("127.0.0.1", 2))
    a.name, b.name = "A", "B"
    a.opponent, b.opponent = b, a
    return a, b


def test_relay_to_broken_opponent_does_not_drop_sender():
    """B 的連線壞了,A 送 RELAY:不該丟例外(run() 會把 A 關掉),A 應該收到 OPPONENT_LEFT。"""
    a, b = make_pair()
    try:
        a._relay({"type": "RELAY", "body": {"type": "FIRE", "seq": 2, "cell": 19}})
    except OSError as err:
        raise AssertionError(
            f"轉發給對手失敗的例外({err!r})丟回了送訊息方的 thread,run() 會因此把沒做錯事的 A 斷線") from err
    assert a.alive, "A 被斷線了"
    assert {"type": "OPPONENT_LEFT", "reason": "disconnect"} in a.sock.messages(), (
        f"A 沒有收到 OPPONENT_LEFT,A 收到的訊息:{a.sock.messages()}")


def test_leave_with_broken_opponent_does_not_raise():
    """A 斷線時通知 B,但 B 的連線也壞了:leave() 不該把例外往外丟。"""
    a, b = make_pair()
    a.alive = False
    try:
        a.server.lobby.leave(a)
    except OSError as err:
        raise AssertionError(f"leave() 送 OPPONENT_LEFT 給對手失敗時把例外丟出來:{err!r}") from err


# ---------- 連線／交握／關閉的邊界 ----------

def test_handshake_rejects_lone_surrogate_name(srv):
    """HELLO.name 用 JSON 轉義藏孤代理字元：回 bad_name，不讓 worker 因 UnicodeEncodeError 崩掉。"""
    c = Client(srv.port)
    try:
        payload = b'{"type":"HELLO","name":"\\ud800","version":1}'
        c.sock.sendall(netproto.HEADER.pack(len(payload)) + payload)
        reply = c.recv()
        assert reply["type"] == "ERROR" and reply["code"] == "bad_name"
    finally:
        c.close()


@needs_openssl
def test_silent_tls_peer_does_not_block_new_connections(certs):
    """一個只開 TCP、不送 ClientHello 的連線不該卡住 accept 迴圈或其他玩家。"""
    cert, key = certs
    game = server_mod.GameServer(idle_timeout=2.0,
                                 tls_ctx=netproto.server_context(cert, key))
    lsock = netproto.listen("127.0.0.1", 0)
    port = lsock.getsockname()[1]
    server_thread = threading.Thread(target=game.serve_forever, args=(lsock,),
                                     daemon=True)
    server_thread.start()
    silent = socket.create_connection(("127.0.0.1", port), timeout=3)
    legit = None
    try:
        time.sleep(0.2)   # 讓 silent 連線進到 worker 的交握
        started = time.monotonic()
        legit = netproto.connect("127.0.0.1", port, cafile=cert, timeout=3)
        legit.settimeout(3)
        netproto.send_msg(legit, {"type": "HELLO", "name": "正常玩家", "version": 1})
        reply = netproto.recv_msg(legit)
        elapsed = time.monotonic() - started
        assert reply["type"] == "WELCOME"
        assert elapsed < 2.0, f"新連線被 silent 交握卡住 {elapsed:.2f}s"
    finally:
        if legit is not None:
            netproto.close_socket(legit)
        silent.close()
        started = time.monotonic()
        game.shutdown()
        game.join_workers(2)
        server_thread.join(2)
        assert not server_thread.is_alive(), "shutdown 後 accept thread 仍活著"
        assert time.monotonic() - started < 3.0, "shutdown 被 silent 交握卡住"
        try:
            lsock.close()
        except OSError:
            pass


def test_shutdown_closes_listener_and_stops_accept_loop():
    game = server_mod.GameServer(idle_timeout=1.0)
    lsock = netproto.listen("127.0.0.1", 0)
    port = lsock.getsockname()[1]
    server_thread = threading.Thread(target=game.serve_forever, args=(lsock,),
                                     daemon=True)
    server_thread.start()
    deadline = time.monotonic() + 2
    while game._lsock is not lsock and time.monotonic() < deadline:
        time.sleep(0.01)
    game.shutdown()
    server_thread.join(2)
    assert not server_thread.is_alive()
    game.join_workers(1)
    with pytest.raises(OSError):
        socket.create_connection(("127.0.0.1", port), timeout=0.5).close()


def test_closing_listener_without_shutdown_ends_accept_loop():
    """直接關 listener（沒先 shutdown）也要退出 accept 迴圈，不能空轉洗 log。"""
    game = server_mod.GameServer(idle_timeout=1.0)
    lsock = netproto.listen("127.0.0.1", 0)
    server_thread = threading.Thread(target=game.serve_forever, args=(lsock,),
                                     daemon=True)
    server_thread.start()
    deadline = time.monotonic() + 2
    while game._lsock is not lsock and time.monotonic() < deadline:
        time.sleep(0.01)
    lsock.close()
    server_thread.join(2)
    assert not server_thread.is_alive()
    game.shutdown()
