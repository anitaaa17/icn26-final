"""互動試玩(S05 手動測試):擺船 + 打假的對手(不連網)。

跑法:python scripts/demo_play.py
擺船照提示輸入(如 `B3 H` = B3 開始橫放;`R` 隨機擺剩下的),擺完進入開火測試——
假想對手有一艘 2 號艦藏在 C4–C5:打中 ✕、兩格都中會 █+周圍一圈自動標水
(用 S03 的 rules.ring)、打水 ○。格式錯(88)、同一格打兩次(重複)、超界(H1)
都會原地重新提示,不送出(U-3)。
"""

import pathlib
import random
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))

import rules  # noqa: E402
import ui_terminal as ui  # noqa: E402


def random_placements(rng: random.Random) -> list[tuple]:
    """簡單貪婪隨機擺放(不用 S03 的 rules,測試獨立)。"""
    placements: list[tuple] = []
    taken: set[int] = set()
    for sid in (5, 4, 3, 2, 1):
        while True:
            start = rng.randrange(ui.BOARD_SIZE ** 2)
            horizontal = rng.random() < 0.5
            cells = ui.ship_cells(start, sid, horizontal)
            if ui._placement_error(cells, taken, ui.BOARD_SIZE) is None:
                placements.append((sid, start, horizontal))
                taken.update(cells)
                break
    return placements


def main() -> None:
    rng = random.Random()
    print("=== S05 互動試玩:擺船(U-1、U-3)===")
    placements = ui.ask_placement([5, 4, 3, 2, 1])
    if placements is None:
        placements = random_placements(rng)
        print("(已隨機擺放)")
    board = ui._board_from_placements(placements)

    print("\n=== 開火測試(U-1a/U-1b/U-3):假想對手的 2 號艦在 C4–C5 ===")
    sea: dict[int, str] = {}
    own_shots: dict[int, int] = {}
    fired: set[int] = set()
    ship = {ui.parse_coord("C4"), ui.parse_coord("C5")}
    while not all(sea.get(c) == "sunk" for c in ship):
        status = ("輪到你開火(測試局)│"
                  "試試:88(格式錯)、同一格打兩次(重複)、D4(打水)、C4/C5(命中)")
        print(ui.render_battle(status, board, own_shots, sea))
        cell = ui.ask_fire(fired, frame_fn=lambda: ui.render_battle(status, board, own_shots, sea))
        if cell in ship:
            sea[cell] = "hit"
            if all(c in sea for c in ship):
                sea[ui.parse_coord("C4")] = sea[ui.parse_coord("C5")] = "sunk"
                for n in rules.ring(ship, ui.BOARD_SIZE):
                    if n not in sea:
                        sea[n] = "water"
                print("擊沉 2 號艦!周圍一圈自動標水(U-1b)")
            else:
                print("命中!再開一槍")
        else:
            sea[cell] = "miss"
        fired.add(cell)
    print("\n(測試結束)")


if __name__ == "__main__":
    ui.init_output()
    ui.init_screen()   # tty 才生效;不是 tty 退回逐行 print
    try:
        main()
    finally:
        ui.exit_screen()
