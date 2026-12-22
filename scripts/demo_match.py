"""手動配對+對戰 demo(S02 驗收用):一個人開兩個視窗,配對後真的開打。

注意:這支只是 S02 的展示用簡易 client(沒有每格承諾),正式 client 在 S06
(src/client.py)。

跑法(開兩個視窗,名字取不同):

    python scripts/demo_match.py --name 小明
    python scripts/demo_match.py --name 阿花

流程:
- 第一個連上的停在「等待配對中」(每 10 秒 PING 保活);第二個一連上,兩邊
  同時跳出 MATCHED(先到的 seat 0 先攻)。
- 配對後等 2 秒進入擺船(有 ui_terminal 就手動擺,沒有就隨機),擺完送 READY,
  兩邊都 ready 就開打。
- 開火走 RELAY 的 FIRE/REPLY(原封轉發):輪到的人打座標,對方查自己的盤面回
  該格內容;兩邊各自用 rules.Game(S03/S04)重算同一份棋局——打中再開一槍、
  擊沉周圍標水、15 格全中獲勝,跟正式規則一致。
- 對手關視窗 → 收 OPPONENT_LEFT;對局中按 Ctrl+C 或關掉視窗離開。

第一個連上的視窗會順便在本機 5560 起 server(等同 server.py --no-tls);
有裝 ui_terminal(S05)就走全螢幕刷新介面,沒有就逐行 print。
"""

from __future__ import annotations

import argparse
import itertools
import pathlib
import queue
import random
import sys
import threading
import time

sys_path = str(pathlib.Path(__file__).resolve().parents[1] / "src")
if sys_path not in sys.path:
    sys.path.insert(0, sys_path)

import config as config_mod  # noqa: E402
import netproto  # noqa: E402
import rules as rules_mod  # noqa: E402
import server as server_mod  # noqa: E402

try:
    import ui_terminal as ui  # S05 的全螢幕介面;沒有就退回逐行 print
    _HAS_UI = ui.init_screen()
except ImportError:
    ui = None
    _HAS_UI = False

PORT = 5560   # demo 固定 port;兩個視窗都連這裡
_local_server = None   # 本視窗順便起的 server (game, lsock, thread)，收尾時關乾淨


def ensure_server(port: int):
    """先試連;連不上就自己在這個 port 起 server(第一個視窗當 host)再連一次。"""
    global _local_server
    deadline = time.monotonic() + 8.0
    while True:
        try:
            return netproto.connect("127.0.0.1", port, tls=False)
        except OSError:
            pass
        try:
            lsock = netproto.listen("127.0.0.1", port)
        except OSError:
            # 搶 port 輸了:別的視窗已經起了 server,退避後重連
            if time.monotonic() > deadline:
                raise
            time.sleep(0.3)
            continue
        game = server_mod.GameServer(idle_timeout=120.0)   # demo 拉長閒置上限
        server_thread = threading.Thread(target=game.serve_forever, args=(lsock,),
                                         daemon=True)
        server_thread.start()
        _local_server = (game, lsock, server_thread)
        print(f"(本視窗順便起了 server:127.0.0.1:{port},等同 server.py --no-tls)")
        return netproto.connect("127.0.0.1", port, tls=False)


def _pump(sock, q: "queue.Queue[dict]") -> None:
    """背景收訊:每則訊息丟進佇列;斷線丟一個 __closed__ 哨兵。"""
    while True:
        try:
            q.put(netproto.recv_msg(sock))
        except (netproto.ConnectionClosed, TimeoutError, OSError):
            q.put({"type": "__closed__"})
            return


def demo(name: str, port: int) -> None:
    sock = ensure_server(port)
    q: "queue.Queue[dict]" = queue.Queue()
    stop = threading.Event()
    pump_thread = threading.Thread(target=_pump, args=(sock, q), daemon=True)
    pump_thread.start()
    netproto.send_msg(sock, {"type": "HELLO", "name": name, "version": 1})

    my_seat = -1
    opponent = ""
    note = ""
    last = ""

    def show(text: str) -> None:
        if _HAS_UI:
            print(ui._refresh(text), end="")
        else:
            print(text)

    # ---------- 等配對(L-3):WELCOME 之後停在這,直到 MATCHED ----------
    last_ping = time.monotonic()
    dots = itertools.count()
    while True:
        try:
            msg = q.get(timeout=1.0)
        except queue.Empty:
            if time.monotonic() - last_ping >= 10:
                netproto.send_msg(sock, {"type": "PING", "t": int(time.time())})
                last_ping = time.monotonic()
            if _HAS_UI:
                show(f"=== S02 配對 demo:{name} ===\n\n等待配對中{'.' * (next(dots) % 4)}\n"
                     "(開第二個視窗跑同一支,--name 取不同名字)")
            continue
        kind = msg.get("type")
        if kind == "MATCHED":
            my_seat, opponent = msg["seat"], msg["opponent"]
            break
        if kind == "__closed__":
            print("(連線結束:server 沒起來或逾時)")
            sock.close()
            return
        if kind == "ERROR":
            print(f"server ERROR {msg.get('code')}: {msg.get('message', '')}")
            sock.close()
            return

    show(f"已配對!對手 {opponent}│你是 seat {my_seat}"
         f"({'先攻' if my_seat == 0 else '後攻'})│match_id={msg['match_id']}"
         "\n2 秒後進入擺船…")
    time.sleep(2.0)   # 需求:配對上後等 2 秒進入遊戲

    # ---------- 擺船(U-1):有 ui_terminal 就手動擺,沒有就隨機 ----------
    rng = random.Random()
    if _HAS_UI:
        placements = ui.ask_placement(sorted(config_mod.FLEET, reverse=True))
        board = ui._board_from_placements(placements) if placements else rules_mod.random_board(rng)
    else:
        board = rules_mod.random_board(rng)
        print("(已隨機擺船)")

    game = rules_mod.Game(first=0)
    fired: set[int] = set()
    water_cells: set[int] = set()   # 擊沉周圍標過水的格子
    q_reply: "queue.Queue[dict]" = queue.Queue()
    opp_ready = False
    last = ""

    def status_now(extra: str = "") -> str:
        mine = game.hits_on(1 - my_seat)
        theirs = game.hits_on(my_seat)
        turn = "輪到你開火" if game.turn == my_seat else f"等 {opponent} 開火"
        base = f"{turn}│你已命中 {mine}/15 格│{opponent} {theirs}/15 格"
        return base + (f"│{extra}" if extra else "")

    def _shots_on_me() -> dict[int, int]:
        merged = dict(game.revealed[my_seat])
        for c in water_cells:
            merged.setdefault(c, 0)
        return merged

    def _opp_marks() -> dict[int, str]:
        hits: dict[int, int] = {}
        for v in game.revealed[1 - my_seat].values():
            if v:
                hits[v] = hits.get(v, 0) + 1
        marks: dict[int, str] = {}
        for c, v in game.revealed[1 - my_seat].items():
            if v == 0:
                marks[c] = "miss"
            elif hits[v] == config_mod.FLEET[v]:
                marks[c] = "sunk"
            else:
                marks[c] = "hit"
        for c in water_cells:
            marks.setdefault(c, "water")
        return marks

    def redraw(status: str) -> None:
        if _HAS_UI:
            print(ui._refresh(ui.render_battle(status, board, _shots_on_me(), _opp_marks())),
                  end="")
        else:
            print(f"[{status}]" + (f" {note}" if note else ""))

    def reader() -> None:
        """對戰中的收訊:對方的 FIRE 查盤面回 REPLY;REPLY 丟給主 thread。"""
        nonlocal note, last, opp_ready
        while not stop.is_set():
            try:
                msg = q.get(timeout=0.2)
            except queue.Empty:
                continue
            kind = msg.get("type")
            if kind == "RELAY":
                body = msg.get("body", {})
                k = body.get("type")
                if k == "READY":
                    opp_ready = True
                elif k == "REPLY":
                    q_reply.put(body)   # 對方回我的開火結果,交給主 thread 驗算
                elif k == "FIRE":
                    cell = body.get("cell", -1)
                    value = board[cell] if isinstance(cell, int) and 0 <= cell < len(board) else 0
                    try:
                        res = game.apply_shot(1 - my_seat, cell, value)
                    except rules_mod.RuleError:
                        res = None
                    netproto.send_msg(sock, {"type": "RELAY",
                                             "body": {"type": "REPLY", "cell": cell, "value": value}})
                    if res is not None:
                        water_cells.update(res.water)
                        outcome = "擊沉!" if res.sunk else ("命中" if res.hit else "水域")
                        last = f"{opponent} 打 {rules_mod.to_coord(cell, game.size)} → {outcome}"
                        redraw(status_now(last))
                        if res.game_over:
                            note = f"※ {opponent} 把你的船全打沉了,你輸了——Ctrl+C 離開"
                            redraw(status_now())
                            return
            elif kind == "OPPONENT_LEFT":
                note = f"※ 對手離開了({msg.get('reason', '?')})——Ctrl+C 離開"
                redraw("對手離開了")
                return
            elif kind == "__closed__":
                note = "※ 連線結束(server 逾時或關閉)——Ctrl+C 離開"
                redraw("連線結束")
                return

    reader_thread = threading.Thread(target=reader, daemon=True)
    reader_thread.start()

    # ---------- 擺完等對手 ----------
    netproto.send_msg(sock, {"type": "RELAY", "body": {"type": "READY"}})
    if _HAS_UI:
        show("擺好了,等對手擺船…")
    while not opp_ready and not note:
        time.sleep(0.15)

    # ---------- 對戰迴圈:rules.Game 管回合,輪到自己才開火 ----------
    try:
        while not game.over and not note:
            if game.turn != my_seat:
                if _HAS_UI:
                    redraw(status_now("等對手開火…"))
                time.sleep(0.15)
                continue
            if _HAS_UI:
                cell = ui.ask_fire(
                    fired, frame_fn=lambda: ui.render_battle(
                        status_now(last), board, _shots_on_me(), _opp_marks()),
                    problem_fn=lambda c: game.fire_problem(my_seat, c))
            else:
                text = input(f"開火座標(如 C4,{status_now(last)})> ").strip()
                try:
                    cell = rules_mod.to_index(text, game.size)
                except ValueError:
                    print(f"看不懂 {text!r},輸入座標例:C4")
                    continue
                problem = game.fire_problem(my_seat, cell)
                if problem is not None:
                    print(problem)
                    continue
            fired.add(cell)
            netproto.send_msg(sock, {"type": "RELAY", "body": {"type": "FIRE", "cell": cell}})
            reply = None
            while reply is None and not note:
                try:
                    reply = q_reply.get(timeout=1.0)
                except queue.Empty:
                    continue
            if note:
                break
            res = game.apply_shot(my_seat, cell, reply.get("value", 0))
            water_cells.update(res.water)
            outcome = "擊沉!" if res.sunk else ("命中!" if res.hit else "水域")
            last = f"你打 {rules_mod.to_coord(cell, game.size)} → {outcome}"
            redraw(status_now(last))
        if game.over:
            won = game.winner == my_seat
            if _HAS_UI:
                show(ui.render_game_over("你贏了!" if won else "你輸了…"))
            else:
                print("遊戲結束:" + ("你贏了!" if won else "你輸了…"))
    except (EOFError, KeyboardInterrupt):
        pass
    finally:
        stop.set()
        netproto.close_socket(sock)
        pump_thread.join(1)
        reader_thread.join(1)


def main() -> None:
    parser = argparse.ArgumentParser(description="S02 手動配對+對戰 demo:一個人開兩個視窗")
    parser.add_argument("--name", default="玩家", help="顯示在 MATCHED.opponent 的名字")
    parser.add_argument("--port", type=int, default=PORT)
    args = parser.parse_args()
    try:
        demo(args.name, args.port)
    finally:
        if _local_server is not None:
            game, lsock, server_thread = _local_server
            game.shutdown()
            try:
                lsock.close()
            except OSError:
                pass
            server_thread.join(2)
            game.join_workers(2)
        if _HAS_UI:
            ui.exit_screen()
    print("(demo 結束)")


if __name__ == "__main__":
    main()
