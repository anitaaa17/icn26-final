"""tkinter 視窗版互動 demo(S11 原型):點格子擺船、點對方海域開火。

跑法:

    python scripts/demo_gui.py

- 假想對手(不連網):對手的船隊用 rules.random_board 隨機擺,棋局由 S03
  rules.Game 管(打中再開一槍、擊沉周圍標水、15 格全中獲勝)——跟正式規則一致。
- 擺船:選船按鈕 → 點自己盤面(方向按鈕切 H 橫/V 直),或按 R 隨機擺整隊。
- 開火:輪到你時點【對方海域】的格子;命中 ✕ 會「打中再開一槍」,擊沉 █
  周圍一圈自動標水,跟 terminal 版(U-1b)同一套規則。
- 網路接線(S06)之後再接:現在對手是本機假想 AI,規則 100% 重用 rules.Game。
  真連線的視窗版見 scripts/gui_net.py(擺船/開火一樣是點擊)。

進階 UI 掛了不影響原 UI:tkinter 起不來會直接說明並退出,原 terminal 介面不受影響。
"""

from __future__ import annotations

import pathlib
import random
import sys

sys_path = str(pathlib.Path(__file__).resolve().parents[1] / "src")
if sys_path not in sys.path:
    sys.path.insert(0, sys_path)

import config as config_mod  # noqa: E402
import rules as rules_mod  # noqa: E402

try:
    import ui_gui
except Exception as err:  # 進階掛了不影響原 UI:tkinter 起不來就明說退出
    print(f"(進階視窗 UI 起不來:{err};原 terminal 介面不受影響)")
    raise SystemExit(1)

TOTAL = sum(config_mod.FLEET.values())   # 15 格
SIZE = config_mod.BOARD_SIZE


class Demo:
    """假想對手對局:點擊擺船 + 點擊開火,棋局 100% 走 rules.Game。"""

    def __init__(self) -> None:
        self.rng = random.Random()
        self.enemy_board = rules_mod.random_board(self.rng)   # 假想對手的船
        self.game = rules_mod.Game(first=0)                    # 我們 seat 0 先攻
        self.my_board = [0] * (SIZE * SIZE)
        self.own_shots: dict[int, int] = {}   # 對手打我們的 {格: 0–5}
        self.opp_sea: dict[int, str] = {}     # 我們打的結果
        self.enemy_fired: set[int] = set()
        self.placements: list[tuple[int, int, bool]] = []
        self.note = ""
        self.win = ui_gui.BattleWindow(
            on_click_own=self._place_at, on_fire=self._fire,
            on_random=self._random_fleet, on_clear=self._clear)
        self._show_placement()

    # ---------- 擺船 ----------

    def _remaining(self) -> list[int]:
        done = {sid for sid, _, _ in self.placements}
        return [s for s in sorted(config_mod.FLEET, reverse=True) if s not in done]

    def _board_from(self, placements: list[tuple[int, int, bool]]) -> list[int]:
        board = [0] * (SIZE * SIZE)
        for sid, start, horizontal in placements:
            for cell in rules_mod.ship_cells(start, sid, horizontal):
                board[cell] = sid
        return board

    def _show_placement(self, msg: str = "") -> None:
        self.win.set_placement(self._remaining(), self._board_from(self.placements), msg)

    def _place_at(self, cell: int) -> None:
        """點自己盤面擺船:沒選船先提示;不合規(超界/重疊/相鄰)原地提示。"""
        remaining = self._remaining()
        if not remaining:
            return
        sid = self.win.selected
        if sid is None:
            self.win.flash("先選一艘船(上面按鈕),再點起點")
            return
        if sid not in remaining:   # 防殘留選取重複擺同一艘
            self.win.flash("那艘已經擺好了,選別艘")
            return
        try:
            cells = rules_mod.ship_cells(cell, sid, self.win.horizontal)
        except rules_mod.PlacementError:
            cells = None
        if not cells:
            self.win.flash("船超出盤面,換個起點或方向")
            return
        taken: set[int] = set()
        for sid_done, start_done, horizontal_done in self.placements:
            # placements 存 (船編號, 起點, 橫放)——start=起點格、length=船編號(船長)
            taken.update(rules_mod.ship_cells(start_done, sid_done, horizontal_done))
        if any(c in taken for c in cells):
            self.win.flash("船疊在一起了,換個位置")
            return
        if any(n in taken for n in rules_mod.ring(cells)):
            self.win.flash("跟別艘船相鄰了(連斜角也不行)")
            return
        self.placements.append((sid, cell, self.win.horizontal))
        if self._remaining():
            # 自動選下一艘剩下的(大→小),避免殘留選取重複擺
            self.win.selected = self._remaining()[0]
            self.win._sync_buttons()
            self._show_placement("")
        else:
            self._start_battle()   # 擺完整隊:重繪+進對戰(高severity修)

    def _random_fleet(self) -> None:
        self.placements = []
        board = rules_mod.random_board(self.rng)
        for sid in sorted(config_mod.FLEET, reverse=True):
            cells = [i for i, v in enumerate(board) if v == sid]
            horizontal = cells[-1] - cells[0] == len(cells) - 1   # 同列相鄰 = 橫放
            self.placements.append((sid, cells[0], horizontal))
        self._start_battle()

    def _clear(self) -> None:
        self.placements.clear()
        self._show_placement("清掉了,重新擺")

    # ---------- 對戰 ----------

    def _start_battle(self) -> None:
        self.my_board = self._board_from(self.placements)
        self.note = ""
        self.win.set_battle(self.my_board, self.own_shots, self.opp_sea,
                            "擺好了!輪到你開火", my_turn=True)

    def _status(self, extra: str = "") -> str:
        turn = "輪到你開火" if self.game.turn == 0 else "等對手開火…"
        base = (f"{turn}│你已命中 {self.game.hits_on(1)}/{TOTAL} 格│"
                f"對手 {self.game.hits_on(0)}/{TOTAL} 格")
        return base + (f"│{extra}" if extra else "")

    def _refresh(self) -> None:
        self.win.set_battle(self.my_board, self.own_shots, self.opp_sea,
                            self._status(self.note), my_turn=self.game.turn == 0)

    def _fire(self, cell: int) -> None:
        """點對方海域開火(只會在輪到時被視窗叫)。"""
        if self.game.turn != 0 or self.game.over:
            return
        problem = self.game.fire_problem(0, cell)
        if problem is not None:   # 打過的格子/擊沉船旁的已知水域 → 原地提示原因
            self.win.flash(problem)
            return
        try:
            res = self.game.apply_shot(0, cell, self.enemy_board[cell])
        except rules_mod.RuleError:
            return
        if res.hit:
            if res.sunk:
                for c in res.sunk_cells:   # 擊沉:整艘都標 sunk(不只擊中那格)
                    self.opp_sea[c] = "sunk"
            else:
                self.opp_sea[cell] = "hit"
        else:
            self.opp_sea[cell] = "miss"
        for c in res.water:
            self.opp_sea.setdefault(c, "water")
        outcome = "擊沉!" if res.sunk else ("命中!再開一槍" if res.hit else "水域")
        if res.game_over:
            self.win.set_battle(self.my_board, self.own_shots, self.opp_sea,
                                self._status(f"你打 {rules_mod.to_coord(cell)} → {outcome}"),
                                my_turn=False)
            self.win.game_over(self.game.winner == 0)   # 勝利訊息最後寫,不被 set_battle 蓋掉
            return
        self.win.set_battle(self.my_board, self.own_shots, self.opp_sea,
                            self._status(f"你打 {rules_mod.to_coord(cell)} → {outcome}"),
                            my_turn=self.game.turn == 0)
        if not res.hit:
            self.win.poll(600, self._enemy_turn)

    def _enemy_turn(self) -> None:
        """假想對手:隨機挑一格能打的(打過、擊沉船旁的已知水域都跳過;打中會連續開火)。"""
        if self.game.over:
            self.win.game_over(self.game.winner == 0)
            return
        if self.game.turn != 1:
            return
        while True:
            cell = self.rng.randrange(SIZE * SIZE)
            if cell not in self.enemy_fired and self.game.fire_problem(1, cell) is None:
                break
        try:
            res = self.game.apply_shot(1, cell, self.my_board[cell])
        except rules_mod.RuleError:
            self.win.poll(300, self._enemy_turn)
            return
        self.enemy_fired.add(cell)
        self.own_shots[cell] = self.my_board[cell]
        for c in res.water:
            self.own_shots.setdefault(c, 0)
        outcome = "擊沉" if res.sunk else ("命中" if res.hit else "水域")
        if res.game_over:
            self.win.set_battle(self.my_board, self.own_shots, self.opp_sea,
                                f"對手打 {rules_mod.to_coord(cell)} → {outcome}",
                                my_turn=False)
            self.win.game_over(self.game.winner == 0)
            return
        self.win.set_battle(self.my_board, self.own_shots, self.opp_sea,
                            self._status(f"對手打 {rules_mod.to_coord(cell)} → {outcome}"),
                            my_turn=self.game.turn == 0)
        if res.hit:
            self.win.poll(700, self._enemy_turn)


def main() -> None:
    try:
        demo = Demo()
    except Exception as err:  # 進階掛了不影響原 UI:tk 起不來(無顯示等)就明說退出
        print(f"(進階視窗 UI 起不來:{err};原 terminal 介面不受影響)")
        raise SystemExit(1)
    demo.win.run()


if __name__ == "__main__":
    main()
