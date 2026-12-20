import hashlib
import re

import pytest

from commitment import (
    CommitError, OpponentBoard, commit_value, coord, make_commits, verify_all, verify_cell,
)

MATCH = "a1b2c3d4e5f60718"
SEAT = 1

# REQUIREMENTS 3.4 的範例盤面：5號 A1–E1、4號 G1–G4、3號 A3–C3、2號 A5–A6、1號 E5
SHIPS = {5: [0, 1, 2, 3, 4], 4: [6, 13, 20, 27], 3: [14, 15, 16], 2: [28, 35], 1: [32]}
BOARD = [0] * 49
for _ship, _cells in SHIPS.items():
    for _c in _cells:
        BOARD[_c] = _ship


@pytest.fixture
def setup():
    commits, nonces = make_commits(MATCH, SEAT, BOARD)
    return commits, nonces, OpponentBoard(MATCH, SEAT, commits)


def other(nonce):
    """改掉 nonce 的第一個字元。"""
    return ("1" if nonce[0] != "1" else "2") + nonce[1:]


# ---------- make_commits ----------

def test_make_commits_shape_and_format():
    commits, nonces = make_commits(MATCH, SEAT, BOARD)
    assert len(commits) == len(nonces) == 49
    assert all(re.fullmatch(r"[0-9a-f]{64}", c) for c in commits)
    assert all(re.fullmatch(r"[0-9a-f]{32}", n) for n in nonces)
    assert len(set(nonces)) == 49  # 每格獨立亂數


def test_formula_matches_protocol():
    commits, nonces = make_commits(MATCH, SEAT, BOARD)
    text = f"{MATCH}|{SEAT}|19|{BOARD[19]}|{nonces[19]}"
    assert commits[19] == hashlib.sha256(text.encode()).hexdigest()
    assert commit_value(MATCH, SEAT, 19, BOARD[19], nonces[19]) == commits[19]


def test_same_board_gives_different_commits():
    # hiding：同一個盤面兩次承諾不一樣，看不出內容
    assert make_commits(MATCH, SEAT, BOARD)[0] != make_commits(MATCH, SEAT, BOARD)[0]


@pytest.mark.parametrize("values", [[0] * 48, [0] * 50, [0] * 48 + [6], [0] * 48 + [-1],
                                    [0] * 48 + [True], [0] * 48 + ["1"]])
def test_make_commits_rejects_bad_board(values):
    with pytest.raises(ValueError):
        make_commits(MATCH, SEAT, values)


# ---------- verify_cell ----------

def test_verify_cell_ok(setup):
    commits, nonces, _ = setup
    for i in range(49):
        assert verify_cell(MATCH, SEAT, i, BOARD[i], nonces[i], commits[i])


@pytest.mark.parametrize("field", ["value", "nonce", "cell", "seat", "match_id"])
def test_verify_cell_detects_any_change(setup, field):
    commits, nonces, _ = setup
    args = dict(match_id=MATCH, seat=SEAT, cell=0, value=BOARD[0], nonce=nonces[0])
    if field == "value":
        args["value"] = 0
    elif field == "nonce":
        args["nonce"] = other(nonces[0])
    elif field == "cell":
        args["cell"] = 1
    elif field == "seat":
        args["seat"] = 0
    else:
        args["match_id"] = "ffffffffffffffff"
    assert not verify_cell(commit=commits[0], **args)


@pytest.mark.parametrize("value,nonce", [(6, None), (True, None), ("5", None),
                                         (5, "xyz"), (5, "AB" * 16), (5, 123)])
def test_verify_cell_bad_format_is_false(setup, value, nonce):
    commits, nonces, _ = setup
    assert not verify_cell(MATCH, SEAT, 0, value, nonce or nonces[0], commits[0])


# ---------- verify_all ----------

def test_verify_all_ok(setup):
    commits, nonces, _ = setup
    verify_all(MATCH, SEAT, BOARD, nonces, commits, revealed={0: 5, 5: 0})


def test_verify_all_detects_changed_cell(setup):
    commits, nonces, _ = setup
    values = list(BOARD)
    values[32] = 0  # 偷偷把 1 號船改成水
    with pytest.raises(CommitError, match="E5"):
        verify_all(MATCH, SEAT, values, nonces, commits)


def test_verify_all_detects_changed_nonce(setup):
    commits, nonces, _ = setup
    nonces = list(nonces)
    nonces[48] = other(nonces[48])
    with pytest.raises(CommitError, match="G7"):
        verify_all(MATCH, SEAT, BOARD, nonces, commits)


def test_verify_all_inconsistent_with_earlier_reply(setup):
    commits, nonces, _ = setup
    # 假設先前 REPLY 說 A1 是水，但承諾裡 A1 是 5 號船
    with pytest.raises(CommitError, match="A1 先前回覆是 0"):
        verify_all(MATCH, SEAT, BOARD, nonces, commits, revealed={0: 0})


@pytest.mark.parametrize("cut", ["values", "nonces", "commits"])
def test_verify_all_wrong_length(setup, cut):
    commits, nonces, _ = setup
    args = {"values": list(BOARD), "nonces": list(nonces), "commits": list(commits)}
    args[cut] = args[cut][:-1]
    with pytest.raises(CommitError):
        verify_all(MATCH, SEAT, args["values"], args["nonces"], args["commits"])


# ---------- OpponentBoard ----------

def test_opponent_board_rejects_bad_commits():
    with pytest.raises(CommitError):
        OpponentBoard(MATCH, SEAT, ["0" * 64] * 48)
    with pytest.raises(CommitError):
        OpponentBoard(MATCH, SEAT, ["0" * 63] * 49)


def test_reveal_miss_and_hit(setup):
    _, nonces, opp = setup
    r = opp.reveal(5, 0, nonces[5])
    assert (r.hit, r.sunk) == (False, False)
    r = opp.reveal(0, 5, nonces[0])
    assert (r.hit, r.sunk, r.value) == (True, False, 5)
    assert opp.revealed == {5: 0, 0: 5}
    assert opp.hits[5] == 1


def test_reveal_lie_is_caught(setup):
    # S-2：A1 其實是 5 號船，謊報成水域會被當場抓到
    _, nonces, opp = setup
    with pytest.raises(CommitError, match="A1 回覆的內容和承諾值對不上"):
        opp.reveal(0, 0, nonces[0])
    assert opp.revealed == {}


def test_reveal_wrong_cell_or_repeat(setup):
    _, nonces, opp = setup
    with pytest.raises(CommitError, match="開火的是 B1"):
        opp.reveal(0, 5, nonces[0], expected_cell=1)
    opp.reveal(0, 5, nonces[0], expected_cell=0)
    with pytest.raises(CommitError, match="已經公開過"):
        opp.reveal(0, 5, nonces[0])
    for bad in (-1, 49, True, "0"):
        with pytest.raises(CommitError, match="超出範圍"):
            opp.reveal(bad, 0, nonces[0])


def test_sunk_judged_by_attacker(setup):
    # S-5：打中次數等於船長就算擊沉
    _, nonces, opp = setup
    r = opp.reveal(32, 1, nonces[32])
    assert r.sunk and r.sunk_cells == [32]
    r = opp.reveal(28, 2, nonces[28])
    assert r.hit and not r.sunk
    r = opp.reveal(35, 2, nonces[35])
    assert r.sunk and r.sunk_cells == [28, 35]
    assert opp.sunk == {1, 2}


def test_sink_whole_fleet_then_final_check(setup):
    _, nonces, opp = setup
    for ship, cells in SHIPS.items():
        for c in cells:
            opp.reveal(c, ship, nonces[c])
    assert opp.all_sunk and opp.hit_cells == 15
    opp.final_check(BOARD, nonces)


def _cheater_board():
    """一個本身不合法的盤面：2 號船承諾了 3 格（船隊合法性由 S03 檢查，這裡只管雜湊）。"""
    values = list(BOARD)
    values[42] = 2  # A7 也標成 2 號
    commits, nonces = make_commits(MATCH, SEAT, values)
    return values, nonces, OpponentBoard(MATCH, SEAT, commits)


def test_too_many_hits_is_cheating():
    # S-4：2 號船只有 2 格，第 3 次打中就判作弊
    values, nonces, opp = _cheater_board()
    opp.reveal(28, 2, nonces[28])
    r = opp.reveal(35, 2, nonces[35])
    assert r.sunk
    with pytest.raises(CommitError, match="2 號船只有 2 格，卻被打中第 3 次"):
        opp.reveal(42, 2, nonces[42])


def test_final_check_catches_lie_after_game(setup):
    # 遊戲中 REPLY 都誠實，最後 REVEAL_ALL 想改盤面也會被抓到
    _, nonces, opp = setup
    opp.reveal(5, 0, nonces[5])
    values = list(BOARD)
    values[5], values[4] = 5, 0
    with pytest.raises(CommitError):
        opp.final_check(values, nonces)


def test_commits_from_other_match_or_seat_do_not_verify(setup):
    commits, nonces, _ = setup
    replay = OpponentBoard("0000000000000000", SEAT, commits)
    with pytest.raises(CommitError):
        replay.reveal(0, 5, nonces[0])
    wrong_seat = OpponentBoard(MATCH, 0, commits)
    with pytest.raises(CommitError):
        wrong_seat.reveal(0, 5, nonces[0])


def test_coord():
    assert [coord(0), coord(6), coord(7), coord(48)] == ["A1", "G1", "A2", "G7"]
