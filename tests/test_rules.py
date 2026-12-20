import random

import pytest

import config
import rules
from rules import CheatError, Game, PlacementError, RuleError, to_coord, to_index


def board_from(rows: list[str]) -> list[int]:
    """用文字畫盤面：'.' 是水域，數字是船編號。每列 7 個字元。"""
    return [0 if ch == "." else int(ch) for row in rows for ch in row]


# REQUIREMENTS.md 3.4 的合法擺法
EXAMPLE = board_from([
    "55555.4",
    "......4",
    "333...4",
    "......4",
    "2...1..",
    "2......",
    ".......",
])


# ---------- 設定檔 ----------

def test_config_holds_rule_numbers():
    assert config.BOARD_SIZE == 7
    assert config.FLEET == {1: 1, 2: 2, 3: 3, 4: 4, 5: 5}
    assert sum(config.FLEET.values()) == 15
    assert config.PLACEMENT_TIMEOUT == 120 and config.MOVE_TIMEOUT == 30


# ---------- 座標 ----------

@pytest.mark.parametrize("coord, index", [
    ("A1", 0), ("B1", 1), ("G1", 6), ("A2", 7), ("C5", 30), ("G7", 48),
])
def test_coord_index_roundtrip(coord, index):
    assert to_index(coord) == index
    assert to_coord(index) == coord


def test_every_cell_roundtrips():
    assert [to_index(to_coord(i)) for i in range(49)] == list(range(49))


def test_coord_is_case_and_space_insensitive():
    assert to_index(" c5 ") == 30


@pytest.mark.parametrize("bad", ["", "A", "5C", "H1", "A0", "A8", "AA1", "A-1", "Z9"])
def test_bad_coord(bad):
    with pytest.raises(ValueError):
        to_index(bad)


@pytest.mark.parametrize("bad", [-1, 49])
def test_bad_index(bad):
    with pytest.raises(ValueError):
        to_coord(bad)


def test_neighbors_at_corner_edge_and_middle():
    assert rules.neighbors(to_index("A1")) == [1, 7, 8]                  # 角落 3 格
    assert len(rules.neighbors(to_index("D1"))) == 5                    # 邊上 5 格
    assert len(rules.neighbors(to_index("D4"))) == 8                    # 中間 8 格


def test_ring_around_sunk_submarine():
    # REQUIREMENTS 3.7：E5 擊沉後，D4–F6 一圈是水域
    expected = sorted(to_index(c) for c in ["D4", "E4", "F4", "D5", "F5", "D6", "E6", "F6"])
    assert rules.ring([to_index("E5")]) == expected


# ---------- 擺船 ----------

def build_example():
    b = rules.empty_board()
    b = rules.place_ship(b, 5, to_index("A1"), True)
    b = rules.place_ship(b, 4, to_index("G1"), False)
    b = rules.place_ship(b, 3, to_index("A3"), True)
    b = rules.place_ship(b, 2, to_index("A5"), False)
    b = rules.place_ship(b, 1, to_index("E5"), True)
    return b


def test_place_example_fleet():
    assert build_example() == EXAMPLE


def test_place_does_not_modify_original():
    b = rules.empty_board()
    rules.place_ship(b, 1, 0, True)
    assert b == rules.empty_board()


def test_ship_touching_edges_is_ok():
    b = rules.place_ship(rules.empty_board(), 5, to_index("C7"), True)   # C7–G7，貼著右下邊
    b = rules.place_ship(b, 4, to_index("A1"), False)                    # A1–A4，貼著左上邊
    assert b[to_index("G7")] == 5 and b[to_index("A4")] == 4


@pytest.mark.parametrize("start, horizontal", [
    ("D1", True),    # D1–H1 往右超出
    ("A4", False),   # A4–A8 往下超出
    ("G7", True),
])
def test_place_out_of_bounds(start, horizontal):
    with pytest.raises(PlacementError, match="超出"):
        rules.place_ship(rules.empty_board(), 5, to_index(start), horizontal)


def test_place_overlap():
    b = rules.place_ship(rules.empty_board(), 5, to_index("A1"), True)
    with pytest.raises(PlacementError, match="重疊"):
        rules.place_ship(b, 4, to_index("C1"), False)


@pytest.mark.parametrize("start, horizontal, why", [
    ("A2", True, "上下貼著"),
    ("F1", False, "左右貼著"),
    ("F2", True, "斜角碰到 E1"),   # REQUIREMENTS 3.4 不合法例子的同類
])
def test_place_adjacent_is_rejected(start, horizontal, why):
    b = rules.place_ship(rules.empty_board(), 5, to_index("A1"), True)   # A1–E1
    with pytest.raises(PlacementError, match="相鄰"):
        rules.place_ship(b, 2, to_index(start), horizontal)


def test_requirements_illegal_example():
    # REQUIREMENTS 3.4：A1–B1 和 C2 斜角相碰 ✗
    b = rules.place_ship(rules.empty_board(), 2, to_index("A1"), True)
    with pytest.raises(PlacementError, match="相鄰"):
        rules.place_ship(b, 3, to_index("C2"), True)


def test_place_unknown_or_duplicate_ship():
    with pytest.raises(PlacementError):
        rules.place_ship(rules.empty_board(), 6, 0, True)
    b = rules.place_ship(rules.empty_board(), 1, 0, True)
    with pytest.raises(PlacementError, match="擺過"):
        rules.place_ship(b, 1, 48, True)


# ---------- 隨機擺船 ----------

def test_random_board_is_always_valid():
    rng = random.Random(2026)
    for _ in range(500):
        rules.validate_fleet(rules.random_board(rng))


def test_random_board_varies():
    rng = random.Random(1)
    assert len({tuple(rules.random_board(rng)) for _ in range(20)}) > 1


def test_random_board_retries_when_stuck():
    # 6×6 擺 5/4/3/2/1 大約一半機率會中途卡住，要能整張重來
    rng = random.Random(7)
    for _ in range(50):
        rules.validate_fleet(rules.random_board(rng, size=6), size=6)


def test_random_board_gives_up_when_impossible():
    with pytest.raises(PlacementError, match="擺不下"):
        rules.random_board(random.Random(0), size=4, max_restarts=20)


def test_rules_follow_config_values():
    # N-5：改盤面大小和船隊，引擎照樣運作
    fleet = {1: 3, 2: 2}
    b = rules.random_board(random.Random(3), size=5, fleet=fleet)
    assert len(b) == 25 and sorted(v for v in b if v) == [1, 1, 1, 2, 2]
    rules.validate_fleet(b, size=5, fleet=fleet)
    assert to_coord(24, size=5) == "E5"


# ---------- 整個船隊驗證（S-3） ----------

def test_validate_example():
    rules.validate_fleet(EXAMPLE)


@pytest.mark.parametrize("rows, why", [
    (["55555.4", "......4", "333...4", "......4", "2...1..", "2......", "......1"], "1 的船應該有 1 格"),
    (["5555..4", "......4", "333...4", "......4", "2...1..", "2......", "......."], "5 的船應該有 5 格"),
    (["5555..4", "...5..4", "......4", "333...4", ".......", "2...1..", "2......"], "連續的一直線"),     # L 形
    (["55555.4", "......4", "3.3.3.4", "......4", "2...1..", "2......", "......."], "應該有|連續"),        # 斷開
    (["555554.", ".....4.", "333..4.", ".....4.", "2...1..", "2......", "......."], "相鄰"),               # 5 號和 4 號左右貼著
    (["55555..", ".....4.", "333..4.", ".....4.", "2....4.", "2......", "...1..."], "相鄰"),               # 5 號和 4 號斜角相碰
])
def test_validate_rejects_bad_fleets(rows, why):
    b = board_from(rows)
    try:
        rules.validate_fleet(b)
    except PlacementError as e:
        assert any(w in str(e) for w in why.split("|")), str(e)
    else:
        pytest.fail("不合法的船隊沒有被抓到")


def test_validate_rejects_wrong_length_and_values():
    with pytest.raises(PlacementError, match="49"):
        rules.validate_fleet(EXAMPLE[:-1])
    bad = list(EXAMPLE)
    bad[48] = 9
    with pytest.raises(PlacementError, match="不合法"):
        rules.validate_fleet(bad)
    bad[48] = True
    with pytest.raises(PlacementError, match="不合法"):
        rules.validate_fleet(bad)


# ---------- 對局 ----------

def test_requirements_example_game():
    """照 REQUIREMENTS 3.7 的 8 槍重播一次。A 是 seat 0，盤面是 EXAMPLE；B 是 seat 1。"""
    g = Game()
    A, B = 0, 1
    b_board = {"D4": 0, "B6": 3, "B7": 0}   # B 的盤面在範例裡只公開這三格

    def shoot(shooter, coord):
        cell = to_index(coord)
        value = EXAMPLE[cell] if shooter == B else b_board[coord]
        return g.apply_shot(shooter, cell, value)

    r = shoot(A, "D4"); assert not r.hit and r.next_turn == B            # 1 未命中，換 B
    r = shoot(B, "B1"); assert r.hit and r.value == 5 and r.next_turn == B  # 2 命中，再射
    r = shoot(B, "C1"); assert r.hit and r.next_turn == B                 # 3 命中，再射
    r = shoot(B, "C2"); assert not r.hit and r.next_turn == A             # 4 未命中，換 A
    r = shoot(A, "B6"); assert r.hit and r.value == 3 and r.next_turn == A
    r = shoot(A, "B7"); assert not r.hit and r.next_turn == B
    r = shoot(B, "E5")                                                    # 7 擊沉 1 號
    assert r.sunk == 1 and r.sunk_cells == [to_index("E5")] and r.next_turn == B
    assert [to_coord(c) for c in r.water] == ["D4", "E4", "F4", "D5", "F5", "D6", "E6", "F6"]
    r = shoot(B, "F3"); assert not r.hit and r.next_turn == A             # 8 未命中，換 A

    assert g.hits_on(A) == 3 and g.hits_on(B) == 1                        # 畫面上「我方命中 1 格、對方剩 12 格」
    assert not g.over


def test_full_game_until_win():
    g = Game()
    board = build_example()
    ship_cells = [i for i, v in enumerate(board) if v]
    g.apply_shot(0, 0, 0)   # seat 0 先攻，打空一槍換 seat 1
    for n, cell in enumerate(ship_cells, start=1):
        r = g.apply_shot(1, cell, board[cell])
        if n < 15:
            assert not r.game_over and r.next_turn == 1
    assert r.game_over and r.winner == 1 and r.next_turn is None
    assert g.over and g.turn is None
    with pytest.raises(RuleError, match="結束"):
        g.apply_shot(0, 1, 0)


def test_sinking_carrier_reports_cells_and_unshot_water():
    g = Game()
    g.apply_shot(0, to_index("A2"), 0)                    # A2 已經打過（未命中），換 seat 1
    g.apply_shot(1, 0, 0)                                 # seat 1 也打空，換回 seat 0
    results = [g.apply_shot(0, to_index(c), 5) for c in ["A1", "B1", "C1", "D1", "E1"]]
    assert [r.sunk for r in results] == [None, None, None, None, 5]
    last = results[-1]
    assert [to_coord(c) for c in last.sunk_cells] == ["A1", "B1", "C1", "D1", "E1"]
    water = [to_coord(c) for c in last.water]
    assert water == ["F1", "B2", "C2", "D2", "E2", "F2"]  # A2 打過了，不重複列出


def test_not_your_turn():
    g = Game()
    with pytest.raises(RuleError, match="輪到 seat 0"):
        g.apply_shot(1, 0, 0)


def test_rematch_swaps_first_player():
    g = Game(first=1)
    assert g.turn == 1
    g.apply_shot(1, 0, 0)
    assert g.turn == 0


def test_repeated_cell_is_rejected():
    g = Game()
    g.apply_shot(0, 5, 2)
    with pytest.raises(RuleError, match="打過"):
        g.apply_shot(0, 5, 2)
    assert not g.can_fire(0, 5) and g.can_fire(0, 6)


@pytest.mark.parametrize("cell", [-1, 49, "A1", None])
def test_cell_out_of_range(cell):
    with pytest.raises(RuleError):
        Game().apply_shot(0, cell, 0)


@pytest.mark.parametrize("value", [6, -1, "1", None, True])
def test_invalid_reply_value_is_cheating(value):
    with pytest.raises(CheatError):
        Game().apply_shot(0, 0, value)


def test_too_many_hits_on_one_ship_is_cheating():
    # S-4：1 號船長度 1，第二次回覆「1 號」就是作弊
    g = Game()
    g.apply_shot(0, 0, 1)
    with pytest.raises(CheatError, match="超過"):
        g.apply_shot(0, 20, 1)


def test_error_leaves_state_unchanged():
    g = Game()
    g.apply_shot(0, 0, 1)
    before = (g.turn, {s: dict(b) for s, b in g.revealed.items()})
    for bad in [(1, 1, 0), (0, 0, 0), (0, 20, 1), (0, 99, 0)]:
        with pytest.raises(RuleError):
            g.apply_shot(*bad)
    assert (g.turn, g.revealed) == before


def test_format_board():
    text = rules.format_board(EXAMPLE)
    lines = text.splitlines()
    assert lines[0] == "   A B C D E F G"
    assert lines[1] == "1  5 5 5 5 5 . 4"
    assert lines[5] == "5  2 . . . 1 . ."


def test_shot_result_prints_coordinates():
    r = Game().apply_shot(0, to_index("E5"), 1)
    text = repr(r)
    assert "cell='E5'" in text and "sunk_cells=['E5']" in text
    assert "water=['D4', 'E4', 'F4', 'D5', 'F5', 'D6', 'E6', 'F6']" in text
    assert r.water == [24, 25, 26, 31, 33, 38, 39, 40]   # 程式裡還是索引


# ---------- S13：開火前擋下已知水域（~） ----------

def idx(*coords):
    return [to_index(c) for c in coords]


def test_known_water_is_ring_of_sunk_ship():
    g = Game()
    assert g.known_water(1) == set()
    g.apply_shot(0, to_index("E5"), 1)          # 擊沉 1 號潛艇
    assert g.known_water(1) == set(idx("D4", "E4", "F4", "D5", "F5", "D6", "E6", "F6"))
    assert g.known_water(0) == set()            # 另一邊的盤面不受影響


def test_known_water_excludes_cells_already_fired():
    g = Game()
    g.apply_shot(0, to_index("D4"), 0)          # 先打到水，換 seat 1
    g.apply_shot(1, to_index("A1"), 0)          # seat 1 打水，換回 seat 0
    g.apply_shot(0, to_index("E5"), 1)          # 再擊沉潛艇
    assert to_index("D4") not in g.known_water(1)
    assert len(g.known_water(1)) == 7


def test_hit_but_not_sunk_does_not_block_neighbors():
    g = Game()
    g.apply_shot(0, to_index("A5"), 2)          # 2 號船只打中 1 格，還沒沉
    assert g.known_water(1) == set()
    assert g.fire_problem(0, to_index("A4")) is None
    assert g.fire_problem(0, to_index("B5")) is None


def test_fire_problem_messages():
    g = Game()
    assert g.fire_problem(0, to_index("C3")) is None
    g.apply_shot(0, to_index("E5"), 1)          # 擊沉，seat 0 再射
    assert g.fire_problem(0, to_index("E5")) == "E5 已經打過了，換一格"
    assert g.fire_problem(0, to_index("D4")) == "D4 在擊沉的船旁邊，一定是水域，換一格"
    assert g.fire_problem(0, to_index("C3")) is None
    assert g.fire_problem(1, to_index("C3")) == "還沒輪到你"


@pytest.mark.parametrize("bad", [-1, 49, True, "A1", None])
def test_fire_problem_out_of_range(bad):
    assert Game().fire_problem(0, bad).startswith("格子超出範圍")


def test_fire_problem_after_game_over():
    g = Game()
    board = build_example()                     # 3.4 的範例盤面，seat 0 把 15 格船全部打中
    for cell, v in enumerate(board):
        if v:
            g.apply_shot(0, cell, v)
    assert g.over
    assert g.fire_problem(0, 0) == "對局已經結束"


def test_opponent_firing_at_known_water_is_still_legal():
    # 協定上打 ~ 的格子仍是合法的一槍：apply_shot 照常記錄、換人，不判違規
    g = Game()
    g.apply_shot(0, to_index("E5"), 1)
    d4 = to_index("D4")
    assert g.fire_problem(0, d4) is not None    # 我方輸入會被擋
    assert g.can_fire(0, d4)                    # 但協定上合法
    r = g.apply_shot(0, d4, 0)
    assert (r.hit, r.next_turn) == (False, 1)
    assert d4 not in g.known_water(1)
    assert g.fire_problem(1, d4) is None        # seat 1 打的是 seat 0 的盤面，互不影響
