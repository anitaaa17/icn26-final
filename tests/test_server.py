"""server.py 的測試：真實 socket 在本機隨機 port 上跑（S02）。

每個測試自己起一個 GameServer（daemon thread），結束時關掉；
idle timeout 調短（0.3 秒）讓逾時測試秒回。
"""

import threading

import netproto
import server as server_mod
import pytest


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
        threading.Thread(target=self.game.serve_forever, args=(self.lsock,),
                         daemon=True).start()

    def client(self, name: str = "阿明", version: str = "1") -> Client:
        c = Client(self.port)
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


# ---------- HELLO / WELCOME（L-1） ----------

def test_hello_welcome(srv):
    c = srv.client("阿明")
    assert c.welcome["type"] == "WELCOME"
    assert isinstance(c.welcome["player_id"], str) and c.welcome["player_id"]


def test_hello_version_mismatch_gets_error(srv):
    c = Client(srv.port)   # 不用 helper，HELLO 自己送，避免被 helper 先收掉 ERROR
    try:
        c.send({"type": "HELLO", "name": "x", "version": "999"})
        reply = c.recv()
        assert reply["type"] == "ERROR"
        assert reply["code"] == "version_mismatch"
        # 版本不符會被關連線
        with pytest.raises((netproto.ConnectionClosed, OSError, TimeoutError)):
            netproto.recv_msg(c.sock)
    finally:
        c.close()


# ---------- 配對（L-2） ----------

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


# ---------- RELAY 轉發（L-3） ----------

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


# ---------- 斷線（L-4） ----------

def test_opponent_left_on_disconnect(srv):
    a, b = srv.pair()
    a.close()
    assert b.recv() == {"type": "OPPONENT_LEFT", "reason": "disconnect"}


# ---------- 逾時（L-6） ----------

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


# ---------- 格式錯誤不掛 server（L-5） ----------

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
    """同時 3 局互不影響（L-2/L-3）：三對各自 relay 互不干擾。"""
    pairs = []
    pairs = []
    match_ids = set()
    for i in range(3):
        a = srv.client(f"甲{i}")
        b = srv.client(f"乙{i}")
        ma = a.recv()
        mb = b.recv()
        assert ma["type"] == "MATCHED" and mb["type"] == "MATCHED"
        pairs.append((a, b))
        assert ma["match_id"] == mb["match_id"]
        match_ids.add(ma["match_id"])
        pairs.append((a, b))
    assert len(match_ids) == 3   # 三局的 match_id 各自不同
    for i, (a, b) in enumerate(pairs):
        body = {"type": "FIRE", "cell": i}
        a.send({"type": "RELAY", "body": body})
        got = b.recv()
        assert got["type"] == "RELAY" and got["body"] == body
