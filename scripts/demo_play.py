"""互動試玩(S05 手動測試):擺船 + 打假的對手(只在本機跑,不連網)。

跑法:python scripts/demo_play.py
擺船照提示輸入(如 `B3 H` = B3 開始橫放;`R` 放棄已擺的、隨機擺完整隊),擺完進入開火測試——
假想對手有一艘 2 號艦藏在 C4–C5:打中 ✕、兩格都中會 █+周圍一圈自動標水
(用 S03 的 rules.ring)、打水 ○。格式錯(88、欄超出 A–G 的 H1)、超界(例如
5 號艦在 F7 H 橫放、4 號艦在 G1 H 橫放)、同一格打兩次(重複)都會原地重新提示,
不送出(U-3)。
"""

import pathlib
import random
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))

import config as config_mod  # noqa: E402
import rules  # noqa: E402
import ui_terminal as ui  # noqa: E402


def random_placements(rng: random.Random) -> list[tuple]:
    """用 S03 的 rules.random_board 隨機擺完整隊(放不下會整張重來，不會卡死)。"""
    board = rules.random_board(rng, ui.BOARD_SIZE, config_mod.FLEET)
    placements: list[tuple] = []
    for sid in sorted(config_mod.FLEET, reverse=True):
        cells = [i for i, v in enumerate(board) if v == sid]
        horizontal = cells[-1] - cells[0] == len(cells) - 1   # 同列相鄰 = 橫放
        placements.append((sid, cells[0], horizontal))
    return placements


def _show(text: str) -> None:
    """畫一幀:全螢幕模式走 ui._refresh(原地重畫),管線/CI 逐行印。"""
    if ui._screen:
        print(ui._refresh(text), end="")
    else:
        print(text)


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
                  "試試:88(格式錯)、同一格打兩次、D4(打水)、C4/C5(命中)")
        _show(ui.render_battle(status, board, own_shots, sea))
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
    # 跳出迴圈前再畫最後一幀，才看得到 C4/C5 整艘 █ 與外圈 ~（U-1b）
    _show(ui.render_battle("輪到你開火(測試局)│擊沉 2 號艦!周圍一圈自動標水",
                           board, own_shots, sea))
    if ui._screen:
        # 全螢幕是備用畫面緩衝區，離開前停一下才看得到最後一幀
        try:
            input("按 Enter 結束…")
        except (EOFError, KeyboardInterrupt):
            pass
    print("\n(測試結束)")


if __name__ == "__main__":
    ui.init_output()
    ui.init_screen()   # tty 才生效;不是 tty 退回逐行 print
    try:
        main()
    finally:
        ui.exit_screen()
