"""網路版視窗 client(S11 接 S06):tkinter 視窗 + S06 的 LobbyClient/MatchSession。

跑法(先起 server;正式走 TLS 先 python scripts/gen_cert.py,再 python src/server.py;
用 --no-tls 時 GUI 也要加 --no-tls 才會對上):

    python scripts/gui_net.py --name 小明 [--host H] [--port N] [--no-tls]
    python scripts/gui_net.py --name 小美 [--host H] [--port N] [--no-tls]   # 第二位玩家,或改用 src/client.py

- 大廳、配對、READY 承諾、開火驗證、終局 REVEAL_ALL 全部重用 S06 的
  MatchSession——GUI 只是輸入(點擊)/輸出(畫面)層,規則 100% 共用。
- 對局邏輯在背景 thread 跑(tkinter 不吃跨 thread 呼叫),GUI 跟 worker 之間
  只靠兩個 queue 進出:fire_q(GUI 點擊 → worker)、states(worker 狀態 → poller)。
- 擺船階段沿用 S11 的點擊 UI;擺完自動送 READY,對手 READY 後進對戰。
"""

from __future__ import annotations

import argparse
import pathlib
import queue
import sys
import threading

sys_path = str(pathlib.Path(__file__).resolve().parents[1] / "src")
if sys_path not in sys.path:
    sys.path.insert(0, sys_path)

import commitment  # noqa: E402
import config as config_mod  # noqa: E402
import netproto  # noqa: E402
import rules as rules_mod  # noqa: E402

try:
    import ui_gui
    import demo_gui
    from client import LobbyClient, MatchSession
except Exception as err:  # 進階掛了不影響原 UI:tk 起不來就明說退出
    print(f"(進階視窗 UI 起不來:{err};原 terminal 介面不受影響)")
    raise SystemExit(1)

TOTAL = sum(config_mod.FLEET.values())   # 15 格
SIZE = config_mod.BOARD_SIZE


class NetDemo(demo_gui.Demo):
    """真連線對局:擺船/開火靠點擊,棋局交給 S06 的 MatchSession(背景 thread)。"""

    def __init__(self, name: str, host: str, port: int,
                 *, tls: bool = True, cafile: str | None = None) -> None:
        self.name = name
        self.host = host
        self.port = port
        self.tls = tls
        self.cafile = cafile
        self.states: "queue.Queue[tuple]" = queue.Queue()   # worker → GUI
        self.board_q: "queue.Queue[list[int]]" = queue.Queue()   # GUI → worker(擺好的盤面)
        self.fire_q: "queue.Queue[int]" = queue.Queue()     # GUI 點擊 → worker
        self.session = None
        self.client = None
        self.board_sent = False
        self._click_pending = False   # 已送出、還沒處理完的點擊（防止連點排進舊格）
        self._ended = False           # 對局結束或致命錯誤後，忽略任何後續點擊
        super().__init__()
        self.win.set_placement(self._remaining(), self._board_from(self.placements),
                               "連線中…等待配對")
        self.win.poll(120, self._drain)
        threading.Thread(target=self._net_run, daemon=True).start()

    # ---------- worker:大廳 + 對局(不直接碰 tkinter) ----------

    def _net_run(self) -> None:
        client = None
        try:
            sock = netproto.connect(self.host, self.port, tls=self.tls,
                                    cafile=self.cafile)
            client = LobbyClient(sock)
            self.client = client
            match = client.join_lobby(self.name)
            self.states.put(("flash", f"配對成功：對手 {match['opponent']}，擺好船自動 READY"))
            board = self.board_q.get()          # 等 GUI 擺完船
            session = self.session = MatchSession(client, match)
            session.exchange_ready(board)
            self._game_loop(session)
        except Exception as exc:   # noqa: BLE001 — worker 的任何錯都轉成畫面訊息
            self.states.put(("fatal", f"連線或協定錯誤：{exc}"))
        finally:
            if client is not None:
                client.close()      # 收掉 reader/heartbeat thread 與 socket

    def _game_loop(self, session) -> None:
        while not session.game.over:
            if session.state == "MY_TURN":
                self._post_battle(session, "輪到你開火：點對方海域")
                while True:
                    cell = self.fire_q.get()
                    problem = session.game.fire_problem(session.seat, cell)
                    if problem is None:
                        try:
                            session.fire(cell, output_fn=lambda *a, **k: None)
                        except (commitment.CommitError, rules_mod.CheatError):
                            self._post_battle(session, "對手 REPLY 驗證失敗，你獲勝!")
                            self.states.put(("over", True))
                            return
                        except rules_mod.RuleError as exc:
                            problem = str(exc)
                        else:
                            break
                    # 打過/擊沉船旁已知水域：只閃提示，不重畫盤面（免提示馬上被蓋掉）
                    self.states.put(("flash", problem))
            elif session.state == "THEIR_TURN":
                self._post_battle(session, "等對手開火…")
                session.defend()
            else:
                raise RuntimeError(f"不合法的狀態:{session.state}")
        won = session.final_reveal(output_fn=lambda *a, **k: None) == session.seat
        self._post_battle(session)
        self.states.put(("over", won))

    def _post_battle(self, session, note: str = "") -> None:
        enemy = 1 - session.seat
        status = (f"{session.last_shot}｜我方命中 {session.game.hits_on(enemy)}/{TOTAL} 格，"
                  f"對手命中 {session.game.hits_on(session.seat)}/{TOTAL} 格")
        if note:
            status = f"{status}｜{note}"
        self.states.put(("state", (session.board, dict(session.game.revealed[session.seat]),
                                   dict(session.opp_sea), status,
                                   session.state == "MY_TURN")))

    # ---------- GUI thread:收 worker 狀態、轉點擊成 worker 輸入 ----------

    def _drain(self) -> None:
        while True:
            try:
                kind, payload = self.states.get_nowait()
            except queue.Empty:
                break
            if kind == "state":
                self._click_pending = False
                self.win.set_battle(*payload)
            elif kind == "flash":
                self._click_pending = False
                self.win.flash(payload)
            elif kind == "over":
                self._ended = True
                self.win.game_over(payload)
            elif kind == "fatal":
                self._ended = True
                self.win.game_over(False)
                self.win.flash(payload)   # 最後寫才不會被 game_over 蓋掉
        self.win.poll(120, self._drain)   # 排程下一次:poll 只掛一次,要自我續約

    def _fire(self, cell: int) -> None:
        if (self.session is not None and self.session.state == "MY_TURN"
                and not self._click_pending and not self._ended):
            self._click_pending = True
            self.fire_q.put(cell)

    # ---------- 擺船(沿用 Demo 的決策,擺完改送 worker) ----------

    def _place_at(self, cell: int) -> None:
        if not self._ended:       # 致命錯誤後點盤面不可蓋掉 game_over 畫面
            super()._place_at(cell)

    def _random_fleet(self) -> None:
        if not self._ended:
            super()._random_fleet()

    def _clear(self) -> None:
        if not self._ended:
            super()._clear()

    def _start_battle(self) -> None:
        if self._ended:
            return
        board = self._board_from(self.placements)
        self.board_sent = True
        self.win.set_battle(board, {}, {}, "已送出 READY，等待對手…", my_turn=False)
        self.board_q.put(board)


def main() -> None:
    parser = argparse.ArgumentParser(description="海戰棋 — 網路版視窗 (S11+S06)")
    parser.add_argument("--name", required=True)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=5555)
    netproto.add_tls_args(parser)
    args = parser.parse_args()

    try:
        demo = NetDemo(name=args.name, host=args.host, port=args.port,
                       tls=not args.no_tls, cafile=args.cert)
    except Exception as err:   # 沒顯示器/tk 起不來:明說退出,不吐 traceback
        print(f"(進階視窗 UI 起不來:{err};原 terminal 介面不受影響)")
        raise SystemExit(1)
    try:
        demo.win.run()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
