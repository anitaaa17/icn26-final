"""畫面展示腳本（S05 驗收最後一條）：用假資料跑過整個畫面流程，不連網。

跑法：python scripts/demo_ui.py
畫面函式只負責顯示和讀輸入（S05），假的遊戲狀態直接造在這裡。
"""

import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))

import rules  # noqa: E402
import ui_terminal as ui  # noqa: E402


def demo_placement() -> None:
    """擺船階段（U-1）：只顯示自己的盤面（放大），邊擺邊更新船位。"""
    print("=" * 46)
    print("畫面 1：擺船階段（假輸入 A1 H 逐艘擺，或 R 隨機）")
    print("=" * 46)
    # 模擬逐艘輸入，每擺一艘就把畫面印一次（U-1：邊擺邊更新）
    answers = iter(["A1 H", "G1 V", "A3 H", "A5 V", "E5 V"])
    screens = []
    placements = ui.ask_placement(
        [5, 4, 3, 2, 1],
        input_fn=lambda _prompt: next(answers),
        output_fn=screens.append,
    )
    # 中間過程挑兩張：剛開始、擺到第 3 艘時，看得到盤面邊擺邊更新（U-1）
    print("--- 剛進入擺船階段（還沒擺）---")
    print(screens[0])
    print("\n--- 擺到第 3 艘時 ---")
    print(screens[2])
    print("\n--- 五艘都擺完 ---")
    print(ui.render_placement(ui._board_from_placements(placements), [], ))


def demo_battle() -> None:
    """攻擊階段（U-1a/U-1b/U-2）：假資料跑出完整畫面。"""
    board = rules.empty_board(ui.BOARD_SIZE)
    for coord in ("A1", "B1", "C1", "D1", "E1"):   # 5 號 A1–E1（橫）
        board[ui.parse_coord(coord)] = 5
    for coord in ("G1", "G2", "G3", "G4"):         # 4 號 G1–G4（直）
        board[ui.parse_coord(coord)] = 4
    for coord in ("A3", "B3", "C3"):               # 3 號 A3–C3（橫）
        board[ui.parse_coord(coord)] = 3
    for coord in ("A5", "A6"):                     # 2 號 A5–A6（直）
        board[ui.parse_coord(coord)] = 2
    board[ui.parse_coord("E5")] = 1                # 1 號 E5

    # 對手打我們：D4 打水；A3/B3/C3 三格全中 3 號艦（已擊沉）
    own_shots = {ui.parse_coord("D4"): 0,
                 ui.parse_coord("A3"): 3, ui.parse_coord("B3"): 3, ui.parse_coord("C3"): 3}
    # 我們打對方：D1 先打水；C4、C5 擊沉 2 號艦 → 整艘 █、
    # 周圍一圈用 S03 的 rules.ring 自動標水（U-1b，含 B4）
    sunk_cells = [ui.parse_coord("C4"), ui.parse_coord("C5")]
    opp_sea = {ui.parse_coord("D1"): "miss"}
    opp_sea.update({c: "sunk" for c in sunk_cells})
    opp_sea.update({c: "water" for c in rules.ring(sunk_cells, ui.BOARD_SIZE)})
    status = ("輪到你│上一槍 C5 擊沉（2 號艦）│"
              "你擊沉 1/5 艘、剩 13 格│對手擊沉 1/5 艘、剩 12 格")
    print(ui.render_battle(status, board, own_shots, opp_sea))


def demo_game_over() -> None:
    print()
    print("=" * 46)
    print("畫面 3：一局結束")
    print("=" * 46)
    print(ui.render_game_over("你贏了！把對方 15 格全部擊沉"))


if __name__ == "__main__":
    ui.init_output()
    demo_placement()
    demo_battle()
    demo_game_over()
