"""大廳手動測試 demo（S02 驗收最後一條）：server + 兩個簡易 client，只走本機 loopback（不連外網）。

跑法：python scripts/demo_lobby.py
劇本：兩個 client 連進 server（--no-tls 等同）、配對成功、互相 RELAY、
一邊斷線 → 對方收到 OPPONENT_LEFT。把輸出附在 PR 當手動測試證據。
"""

import pathlib
import sys
import threading

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))

import netproto  # noqa: E402
import server as server_mod  # noqa: E402


def demo() -> None:
    # 起一個 server（--no-tls 等同：tls_ctx=None）在本機隨機 port
    lsock = netproto.listen("127.0.0.1", 0)
    port = lsock.getsockname()[1]
    game = server_mod.GameServer()   # tls_ctx=None：demo 不用 TLS
    server_thread = threading.Thread(target=game.serve_forever, args=(lsock,), daemon=True)
    server_thread.start()
    print(f"(demo server 起在 127.0.0.1:{port}，等同 server.py --no-tls)\n")

    # 兩個簡易 client：連上 → HELLO → 收 WELCOME（L-2）
    a = netproto.connect("127.0.0.1", port, tls=False)
    b = netproto.connect("127.0.0.1", port, tls=False)
    for sock, name, who in ((a, "小明", "client A"), (b, "阿花", "client B")):
        netproto.send_msg(sock, {"type": "HELLO", "name": name, "version": 1})
        print(f"{who} → HELLO name={name!r} version=1")
    for sock, who in ((a, "client A"), (b, "client B")):
        msg = netproto.recv_msg(sock)
        print(f"{who} ←", msg)
    print()

    # 依進入順序兩兩配對：雙方各收 MATCHED（L-3）
    ma = netproto.recv_msg(a)
    mb = netproto.recv_msg(b)
    print("client A ←", ma)
    print("client B ←", mb)
    assert ma["type"] == "MATCHED" and mb["match_id"] == ma["match_id"]
    print(f"（配對成功：match_id 相同、seat {ma['seat']}/{mb['seat']}，seat 0 先攻）\n")

    # RELAY 原封不動轉發（L-4）：A 的 FIRE 轉給 B、B 的 REPLY 轉給 A
    fire = {"type": "FIRE", "seq": 0, "cell": 30}
    netproto.send_msg(a, {"type": "RELAY", "body": fire})
    print("client A → RELAY", fire)
    got = netproto.recv_msg(b)
    print("client B ←", got["type"], got["body"])
    assert got["body"] == fire

    reply = {"type": "REPLY", "seq": 1, "cell": 30, "value": 2, "nonce": "ab" * 16}
    netproto.send_msg(b, {"type": "RELAY", "body": reply})
    print("client B → RELAY", reply)
    got = netproto.recv_msg(a)
    print("client A ←", got["type"], got["body"])
    assert got["body"] == reply
    print("（body 原封不動，server 沒有解讀）\n")

    # A 斷線 → B 收到 OPPONENT_LEFT，這一局清掉（L-6）
    a.close()
    print("client A 斷線")
    left = netproto.recv_msg(b)
    print("client B ←", left)
    assert left == {"type": "OPPONENT_LEFT", "reason": "disconnect"}

    # 收尾：關掉剩下的連線和 server，等每條連線 thread 都收完才離開。
    # 不收尾的話 Python 結束時直接砍 daemon thread，可能撞 stdout 鎖噴
    # _enter_buffered_busy（導到檔案時特別容易撞）。
    b.close()
    game.shutdown()        # 停 accept + 關掉仍在線的 socket，worker 才收得掉
    lsock.close()
    server_thread.join(2)
    game.join_workers(2)   # 等連線 thread 印完 log（不用固定 sleep）
    print("\n（demo 結束）")


if __name__ == "__main__":
    demo()
