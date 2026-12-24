import rules
import ui_terminal as ui


# ---------- 座標（U-3：輸入錯誤不送出訊息，由畫面這層擋） ----------

def test_parse_coord_valid():
    assert ui.parse_coord("C5") == 30      # C 欄（2）＋第 5 列
    assert ui.parse_coord("a1") == 0       # 小寫也可以
    assert ui.parse_coord(" G7 ") == 48


def test_parse_coord_invalid():
    for bad in ("", "5", "H1", "A8", "C0", "C10", "CC", "1A"):
        assert ui.parse_coord(bad) is None, bad


def test_to_and_from_coord_roundtrip():
    for coord in ("A1", "C5", "G7"):
        assert ui.to_coord(ui.parse_coord(coord)) == coord


# ---------- 船格計算（橫放/直放、超出盤面） ----------

def test_ship_cells_horizontal_and_vertical():
    # B3 H = 從 B3（索引 15）橫放 3 格：B3 C3 D3
    assert ui.ship_cells(ui.parse_coord("B3"), 3, True) == [15, 16, 17]
    assert ui.ship_cells(ui.parse_coord("B3"), 3, False) == [15, 22, 29]


def test_ship_cells_out_of_board():
    # G3 橫放 2 格會超出右邊界；G5 直放 3 格會超出下邊界
    assert ui.ship_cells(ui.parse_coord("G1"), 2, True) == []
    assert ui.ship_cells(ui.parse_coord("G5"), 5, False) == []


# ---------- 擺船輸入（U-1、U-3） ----------

def test_ask_placement_valid_sequence():
    # 一組合法擺法：5 號 A1 橫、4 號 G1 直、3 號 A3 橫、2 號 A5 直、1 號 E5
    inputs = iter(["A1 H", "G1 V", "A3 H", "A5 V", "E5 V"])
    result = ui.ask_placement([5, 4, 3, 2, 1], input_fn=lambda _p: next(inputs),
                              output_fn=lambda _m: None)
    assert result == [
        (5, ui.parse_coord("A1"), True),
        (4, ui.parse_coord("G1"), False),
        (3, ui.parse_coord("A3"), True),
        (2, ui.parse_coord("A5"), False),
        (1, ui.parse_coord("E5"), False),
    ]


def test_ask_placement_rejects_adjacent_and_reasks():
    # 先擺 A1–E1（橫），再把 1 號擺在 F1（相鄰）→ 應該擋下並重問
    inputs = iter(["A1 H", "F1 H", "G7 V"])
    outputs = []
    result = ui.ask_placement([5, 1], input_fn=lambda _p: next(inputs),
                              output_fn=outputs.append)
    assert result == [(5, 0, True), (1, ui.parse_coord("G7"), False)]
    assert any("相鄰" in m for m in outputs)


def test_ask_placement_random_shortcut():
    inputs = iter(["R"])
    assert ui.ask_placement([5, 4, 3, 2, 1], input_fn=lambda _p: next(inputs),
                            output_fn=lambda _m: None) is None


def test_placement_error_basic_checks():
    # 重疊
    assert ui._placement_error([0, 1], {0}, 7) == "船疊在一起了"
    # 相鄰（含斜角）
    assert "相鄰" in ui._placement_error([8], {0}, 7)


def test_ask_placement_out_of_board():
    # 4 號從 G1 橫放會超出右邊界 → 提示重新輸入
    inputs = iter(["A1 H", "G1 H", "G1 V"])
    outputs = []
    result = ui.ask_placement([5, 4], input_fn=lambda _p: next(inputs),
                              output_fn=outputs.append)
    assert len(result) == 2
    assert any("超出" in m or "看不懂" in m for m in outputs)


def test_ask_placement_validate_with_rules_place_ship():
    """validate 介面和 S03 對上：直接傳 rules.place_ship(board, ship, start, horizontal)。"""
    inputs = iter(["A1 H", "F1 H", "G7 V"])
    outputs = []
    result = ui.ask_placement([5, 1], input_fn=lambda _p: next(inputs),
                              output_fn=outputs.append, validate=ui.rules.place_ship)
    assert result == [(5, 0, True), (1, ui.parse_coord("G7"), False)]
    assert any("相鄰" in m for m in outputs)
    # 超界也由 rules.place_ship 擋下並附原因
    inputs = iter(["G1 H", "G1 V"])
    outputs = []
    result = ui.ask_placement([4], input_fn=lambda _p: next(inputs),
                              output_fn=outputs.append, validate=ui.rules.place_ship)
    assert result == [(4, ui.parse_coord("G1"), False)]
    assert any("超出" in m for m in outputs)


# ---------- 開火輸入（U-3） ----------

def test_ask_fire_reprompts_on_bad_format():
    inputs = iter(["88", "C5"])
    outputs = []
    assert ui.ask_fire(set(), input_fn=lambda _p: next(inputs),
                       output_fn=outputs.append) == 30
    assert len(outputs) == 1 and "看不懂" in outputs[0]


def test_ask_fire_reprompts_on_already_fired():
    inputs = iter(["C5", "D4"])
    outputs = []
    cell = ui.ask_fire({ui.parse_coord("C5")}, input_fn=lambda _p: next(inputs),
                       output_fn=outputs.append)
    assert cell == 24
    assert any("已經打過" in m for m in outputs)


def test_ask_fire_uses_problem_fn_message():
    """problem_fn 有傳就以它為準：顯示它回傳的原因並重新問，回 None 才接受。"""
    known_water = ui.parse_coord("C5")
    calls = []

    def problem_fn(cell):
        calls.append(cell)
        if cell == known_water:
            return "C5 在擊沉的船旁邊，一定是水域，換一格"
        return None

    inputs = iter(["C5", "D4"])
    outputs = []
    cell = ui.ask_fire(set(), input_fn=lambda _p: next(inputs),
                       output_fn=outputs.append, problem_fn=problem_fn)
    assert cell == 24
    assert calls == [known_water, 24]
    assert outputs == ["C5 在擊沉的船旁邊，一定是水域，換一格"]


def test_ask_fire_problem_fn_overrides_fired_set():
    """有 problem_fn 時 fired 不再用來判斷（由 rules.Game.fire_problem 統一負責）。"""
    cell = ui.parse_coord("C5")
    outputs = []
    got = ui.ask_fire({cell}, input_fn=lambda _p: "C5",
                      output_fn=outputs.append, problem_fn=lambda c: None)
    assert got == cell
    assert outputs == []


def test_ask_fire_problem_fn_rejects_even_if_not_in_fired():
    inputs = iter(["C5", "D4"])
    outputs = []
    got = ui.ask_fire(set(), input_fn=lambda _p: next(inputs),
                      output_fn=outputs.append,
                      problem_fn=lambda c: "已經打過了" if c == 30 else None)
    assert got == 24
    assert outputs == ["已經打過了"]


def test_ask_fire_problem_fn_with_real_rules_game():
    """接真的 rules.Game.fire_problem（用 lambda 綁 seat）：重複格與已知水域提示不同。"""
    game = rules.Game(first=0)
    e5 = ui.parse_coord("E5")
    d4 = ui.parse_coord("D4")
    game.apply_shot(0, e5, 1)   # 打中 1 號艦並擊沉 → E5 周圍一圈（含 D4）是已知水域
    assert game.fire_problem(0, e5) == "E5 已經打過了，換一格"
    assert game.fire_problem(0, d4) == "D4 在擊沉的船旁邊，一定是水域，換一格"
    inputs = iter(["E5", "D4", "A1"])
    outputs = []
    got = ui.ask_fire(set(), input_fn=lambda _p: next(inputs), output_fn=outputs.append,
                      problem_fn=lambda c: game.fire_problem(0, c))
    assert got == ui.parse_coord("A1")
    assert outputs == ["E5 已經打過了，換一格",
                       "D4 在擊沉的船旁邊，一定是水域，換一格"]


def test_ask_fire_bad_format_hint_uses_size():
    """自訂 size 時提示的欄位範圍也要跟著變（不是寫死 A–G）。"""
    inputs = iter(["I1", "H1"])
    outputs = []
    got = ui.ask_fire(set(), size=8, input_fn=lambda _p: next(inputs),
                      output_fn=outputs.append)
    assert got == 7   # H1
    assert "A–H" in outputs[0] and "A–G" not in outputs[0]


def test_ask_fire_bad_format_still_checked_before_problem_fn():
    """格式錯（parse_coord 失敗）先提示「看不懂」，不會把 None 丟給 problem_fn。"""
    seen = []
    inputs = iter(["88", "C5"])

    def problem_fn(cell):
        seen.append(cell)
        return None

    outputs = []
    got = ui.ask_fire(set(), input_fn=lambda _p: next(inputs),
                      output_fn=outputs.append, problem_fn=problem_fn)
    assert got == 30
    assert seen == [30]
    assert len(outputs) == 1 and "看不懂" in outputs[0]


# ---------- 畫面（U-1/U-1a/U-1b/U-2） ----------

def example_board() -> list[int]:
    """REQUIREMENTS 3.4 的合法擺法：5 號 A1–E1、4 號 G1–G4、3 號 A3–C3、2 號 A5–A6、1 號 E5。"""
    return ui._board_from_placements([
        (5, ui.parse_coord("A1"), True),
        (4, ui.parse_coord("G1"), False),
        (3, ui.parse_coord("A3"), True),
        (2, ui.parse_coord("A5"), True),
        (1, ui.parse_coord("E5"), True),
    ])


def test_render_placement_initial_frame_fits_80_columns():
    """五艘船全列時的擺船畫面（含標題）不超過 80 顯示欄。"""
    text = ui.render_placement(ui.rules.empty_board() if hasattr(ui, "rules") else [0] * 49,
                               [5, 4, 3, 2, 1])
    assert max(ui._display_width(line) for line in text.splitlines()) <= 80


def test_render_placement_shows_ships_and_water():
    text = ui.render_placement(example_board(), [4, 3])
    assert "□" in text and "~" in text
    assert "5" in text and "4" in text          # 剩餘艦隊清單
    assert "A" in text and "G" in text and "7" in text


def test_own_glyphs_hit_miss_sunk():
    board = example_board()
    # 對手打我們：B1（5 號艦的一格）、D4（水域）；3 號艦 A3–C3 已被擊沉
    shots = {ui.parse_coord("B1"): 5, ui.parse_coord("D4"): 0,
             ui.parse_coord("A3"): 3, ui.parse_coord("B3"): 3, ui.parse_coord("C3"): 3}
    glyphs = ui.own_glyphs(board, shots, {1: 1, 2: 2, 3: 3, 4: 4, 5: 5})
    assert glyphs[1] == "✕"   # B1：5 號艦被打中一格（還沒擊沉）
    assert glyphs[ui.parse_coord("D4")] == "○"
    # 3 號艦 A3–C3 全中 → 擊沉 █
    for coord in ("A3", "B3", "C3"):
        assert glyphs[ui.parse_coord(coord)] == "█"


def test_render_battle_layout_and_marks():
    board = example_board()
    own = {ui.parse_coord("B1"): 5, ui.parse_coord("D4"): 0}
    sea = {ui.parse_coord("C4"): "hit", ui.parse_coord("C5"): "sunk",
           ui.parse_coord("B3"): "water", ui.parse_coord("D3"): "miss"}
    text = ui.render_battle("輪到你│上一槍 C4 命中", board, own, sea)
    assert "【戰況】" in text
    assert "【對方海域】" in text
    assert "○" in text and "✕" in text and "▄" in text and "~" in text


def test_render_battle_splits_status_and_aligns_cjk():
    """戰況拆成一行一項；左右兩欄用顯示寬度對齊（中文不會把右欄擠歪）。"""
    board = example_board()
    status = "輪到你│上一槍：C5 擊沉 2 號艦│你：擊沉 1/5 艘，剩 14 格│對手：擊沉 1/5 艘，剩 13 格"
    text = ui.render_battle(status, board, {}, {})
    top = [ln for ln in text.split("【對方海域】")[0].splitlines() if ln.strip()]
    # 每一項都在自己的一行開頭
    for part in ("【戰況】", "輪到你", "上一槍：C5 擊沉 2 號艦",
                 "你：擊沉 1/5 艘，剩 14 格", "對手：擊沉 1/5 艘，剩 13 格"):
        assert any(ln.startswith(part) for ln in top), part
    # 每行（左欄補空白＋右欄盤面）的顯示寬度一致 → 右欄對齊
    widths = {ui._display_width(ln.rstrip()) for ln in top}
    assert len(widths) == 1, widths


def test_render_battle_splits_fullwidth_bar_and_keeps_board_column():
    """S06 client 傳的是全形「｜」；每行右欄盤面要從同一欄開始。"""
    board = example_board()
    status = "輪到你｜上一槍：C5 擊沉 2 號艦｜你：1/5｜對手：0/5"
    text = ui.render_battle(status, board, {}, {})
    top = [ln for ln in text.split("【對方海域】")[0].splitlines() if ln.strip()]
    for part in ("輪到你", "上一槍：C5 擊沉 2 號艦", "你：1/5", "對手：0/5"):
        assert any(ln.startswith(part) for ln in top), part
    # 每一行右欄都是同一份自己盤面（同一欄開始、同樣寬度）→ 右欄沒有被中文擠歪
    own_lines = ui._grid(ui.own_glyphs(board, {}))
    assert len(top) == len(own_lines)
    for ln, right in zip(top, own_lines):
        assert ln.endswith(right), (ln, right)
    assert len({ui._display_width(ln) for ln in top}) == 1


def test_render_battle_wraps_overlong_status_item():
    """超過 60 格的戰況項目會折行，整行寬度不超過 80 欄。"""
    board = example_board()
    text = ui.render_battle("長" * 80, board, {}, {})
    top = [ln for ln in text.split("【對方海域】")[0].splitlines() if ln.strip()]
    assert sum(1 for ln in top if "長" in ln) == 3   # 60 格一行 → 160 格折成 3 行
    assert max(ui._display_width(ln) for ln in top) <= 80


def test_render_battle_splits_status_and_aligns_cjk():
    """戰況拆成一行一項；左右兩欄用顯示寬度對齊（中文不會把右欄擠歪）。"""
    board = example_board()
    status = "輪到你│上一槍：C5 擊沉 2 號艦│你：擊沉 1/5 艘，剩 14 格│對手：擊沉 1/5 艘，剩 13 格"
    text = ui.render_battle(status, board, {}, {})
    top = [ln for ln in text.split("【對方海域】")[0].splitlines() if ln.strip()]
    # 每一項都在自己的一行開頭
    for part in ("【戰況】", "輪到你", "上一槍：C5 擊沉 2 號艦",
                 "你：擊沉 1/5 艘，剩 14 格", "對手：擊沉 1/5 艘，剩 13 格"):
        assert any(ln.startswith(part) for ln in top), part
    # 每行（左欄補空白＋右欄盤面）的顯示寬度一致 → 右欄對齊
    widths = {ui._display_width(ln.rstrip()) for ln in top}
    assert len(widths) == 1, widths


def test_render_battle_splits_fullwidth_bar_and_keeps_board_column():
    """S06 client 傳的是全形「｜」；每行右欄盤面要從同一欄開始。"""
    board = example_board()
    status = "輪到你｜上一槍：C5 擊沉 2 號艦｜你：1/5｜對手：0/5"
    text = ui.render_battle(status, board, {}, {})
    top = [ln for ln in text.split("【對方海域】")[0].splitlines() if ln.strip()]
    for part in ("輪到你", "上一槍：C5 擊沉 2 號艦", "你：1/5", "對手：0/5"):
        assert any(ln.startswith(part) for ln in top), part
    # 每一行右欄都是同一份自己盤面（同一欄開始、同樣寬度）→ 右欄沒有被中文擠歪
    own_lines = ui._grid(ui.own_glyphs(board, {}))
    assert len(top) == len(own_lines)
    for ln, right in zip(top, own_lines):
        assert ln.endswith(right), (ln, right)
    assert len({ui._display_width(ln) for ln in top}) == 1


def test_render_battle_wraps_overlong_status_item():
    """超過 60 格的戰況項目會折行，整行寬度不超過 80 欄。"""
    board = example_board()
    text = ui.render_battle("長" * 80, board, {}, {})
    top = [ln for ln in text.split("【對方海域】")[0].splitlines() if ln.strip()]
    assert sum(1 for ln in top if "長" in ln) == 3   # 60 格一行 → 160 格折成 3 行
    assert max(ui._display_width(ln) for ln in top) <= 80


def test_render_game_over():
    assert "遊戲結束" in ui.render_game_over("你贏了！")


# ---------- 全螢幕自動刷新（加強版；非 tty 退回逐行 print） ----------

def test_init_screen_falls_back_when_not_tty():
    # pytest 捕捉輸出 → 不是 tty → 必須回 False 且不開全螢幕
    assert ui.init_screen() is False
    assert ui._screen is False


def test_refresh_prefixes_when_screen_mode(monkeypatch):
    monkeypatch.setattr(ui, "_screen", True)
    assert ui._refresh("board").startswith("\033[2J\033[H")
    assert "board" in ui._refresh("board")


def test_refresh_passes_through_by_default():
    # 非全螢幕模式：前面補一個換行跟上一個輸入隔開
    assert ui._refresh("plain text") == "\nplain text"


def test_horizontal_sunk_ship_is_drawn_as_one_bar():
    # 橫放的 5 號艦 A1–E1 擊沉：格子之間不留空格，後面的欄位位置不變
    sea = {i: "sunk" for i in range(5)}
    sea[5], sea[6] = "water", "hit"
    row = ui.render_battle("", [0] * 49, {}, sea).split("【對方海域】")[1].splitlines()[2]
    assert row == "1  ▄▄▄▄▄▄▄▄▄ ~ ✕"


def test_unsunk_hits_and_vertical_ship_keep_spaces():
    # 還沒擊沉的 ✕ 不能連起來；直放的船不會影響左右的格子
    sea = {0: "hit", 1: "hit", 6: "sunk", 13: "sunk"}
    lines = ui.render_battle("", [0] * 49, {}, sea).split("【對方海域】")[1].splitlines()
    assert lines[2] == "1  ✕ ✕ · · · · █"
    assert lines[3] == "2  · · · · · · █"


def test_single_cell_sunk_ship_uses_flat_block():
    row = ui.render_battle("", [0] * 49, {}, {30: "sunk"}).split("【對方海域】")[1].splitlines()[6]
    assert row == "5  · · ▄ · · · ·"
