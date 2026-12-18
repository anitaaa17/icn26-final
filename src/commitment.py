"""S04 每格承諾模組（commitment scheme，和 git commit 無關）。

公式見 docs/PROTOCOL.md 3.1：

    commit_i = SHA256(f"{match_id}|{seat}|{i}|{value_i}|{nonce_i}").hexdigest()

- 防守方：擺好船後用 `make_commits` 產生 49 個承諾值，放進 READY 送出；
  亂數自己留著，被打到哪一格就在 REPLY 公開那一格的 value 與 nonce。
- 攻擊方：用 `OpponentBoard` 記住對手的承諾值，每收到一個 REPLY 就呼叫
  `reveal()` 當場驗證（S-2），順便追蹤每艘船被打中幾次（S-4）、自己判斷
  擊沉（S-5）。勝負已分後，用 `final_check()` 驗證 REVEAL_ALL（S-3 的雜湊部分）。

船隊是否合法（形狀、相鄰）由 S03 的 rules.validate_fleet 負責，這裡只管雜湊。
這個模組只用標準函式庫，不依賴其他 story 的程式碼。
"""
from __future__ import annotations

import hashlib
import hmac
import re
import secrets
from dataclasses import dataclass, field

BOARD_SIZE = 7
NONCE_BYTES = 16
# 船編號 = 船長：1 號船 1 格 … 5 號船 5 格（REQUIREMENTS 3.3）
DEFAULT_FLEET = {k: k for k in range(1, 6)}

_HEX_COMMIT = re.compile(r"[0-9a-f]{64}")
_HEX_NONCE = re.compile(r"[0-9a-f]{%d}" % (NONCE_BYTES * 2))


class CommitError(ValueError):
    """驗證失敗：對手的公開內容和承諾對不上，或違反承諾規則，判對手作弊。"""


def coord(cell: int, size: int = BOARD_SIZE) -> str:
    """格子索引轉座標，例如 0 → A1、48 → G7（只用來寫錯誤訊息）。"""
    return f"{chr(ord('A') + cell % size)}{cell // size + 1}"


def commit_value(match_id: str, seat: int, cell: int, value: int, nonce: str) -> str:
    """算出單一格的承諾值（64 字元小寫 hex）。"""
    text = f"{match_id}|{seat}|{cell}|{value}|{nonce}"
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def new_nonce() -> str:
    """一格用的亂數：16 bytes，以 32 字元 hex 表示。"""
    return secrets.token_hex(NONCE_BYTES)


def make_commits(match_id: str, seat: int, values: list[int],
                 size: int = BOARD_SIZE) -> tuple[list[str], list[str]]:
    """防守方：替整個盤面產生 (commits, nonces)，兩個都是長度 size*size 的 list。

    commits 放進 READY 公開；nonces 自己保存，被打到時才公開對應的那一格。
    """
    if len(values) != size * size:
        raise ValueError(f"盤面要有 {size * size} 格，收到 {len(values)} 格")
    for i, v in enumerate(values):
        if not _is_value(v):
            raise ValueError(f"{coord(i, size)} 的內容 {v!r} 不是 0–5 的整數")
    nonces = [new_nonce() for _ in values]
    commits = [commit_value(match_id, seat, i, v, n)
               for i, (v, n) in enumerate(zip(values, nonces))]
    return commits, nonces


def verify_cell(match_id: str, seat: int, cell: int, value: int, nonce: str,
                commit: str) -> bool:
    """單一格的公開內容和承諾值一致就回傳 True，否則 False（格式不對也算 False）。"""
    if not (_is_value(value) and isinstance(nonce, str) and _HEX_NONCE.fullmatch(nonce)
            and isinstance(commit, str) and _HEX_COMMIT.fullmatch(commit)):
        return False
    expected = commit_value(match_id, seat, cell, value, nonce)
    return hmac.compare_digest(expected, commit)


def check_commits(commits, size: int = BOARD_SIZE) -> None:
    """檢查 READY 裡的 commits 格式：剛好 size*size 個 64 字元小寫 hex。"""
    if not isinstance(commits, list) or len(commits) != size * size:
        raise CommitError(f"承諾值要有 {size * size} 個")
    for i, c in enumerate(commits):
        if not (isinstance(c, str) and _HEX_COMMIT.fullmatch(c)):
            raise CommitError(f"{coord(i, size)} 的承諾值格式不對")


def verify_all(match_id: str, seat: int, values, nonces, commits,
               revealed: dict[int, int] | None = None, size: int = BOARD_SIZE) -> None:
    """驗證 REVEAL_ALL：49 格都對得上承諾，且和先前 REPLY 公開過的格子一致。

    revealed 是 {格子: 先前公開的 value}。全部通過就回傳 None，否則丟 CommitError。
    """
    n = size * size
    if not isinstance(values, list) or len(values) != n:
        raise CommitError(f"REVEAL_ALL 的 values 要有 {n} 個")
    if not isinstance(nonces, list) or len(nonces) != n:
        raise CommitError(f"REVEAL_ALL 的 nonces 要有 {n} 個")
    check_commits(commits, size)
    for i in range(n):
        if not verify_cell(match_id, seat, i, values[i], nonces[i], commits[i]):
            raise CommitError(f"{coord(i, size)} 公開的內容和承諾值對不上")
    for cell, v in (revealed or {}).items():
        if values[cell] != v:
            raise CommitError(
                f"{coord(cell, size)} 先前回覆是 {v}，最後公開卻是 {values[cell]}")


@dataclass
class Reveal:
    """一次 REPLY 驗證通過後的結果。"""
    cell: int
    value: int
    hit: bool
    sunk: bool = False
    sunk_cells: list[int] = field(default_factory=list)  # 擊沉時，這艘船的所有格子


class OpponentBoard:
    """攻擊方眼中的對手盤面：記住承諾值和已公開的格子。"""

    def __init__(self, match_id: str, seat: int, commits: list[str],
                 size: int = BOARD_SIZE, fleet: dict[int, int] = DEFAULT_FLEET):
        check_commits(commits, size)
        self.match_id = match_id
        self.seat = seat          # 對手的 seat（承諾值是對手用他自己的 seat 算的）
        self.commits = list(commits)
        self.size = size
        self.fleet = dict(fleet)  # 船編號 → 船長
        self.revealed: dict[int, int] = {}
        self.hits: dict[int, int] = {k: 0 for k in self.fleet}
        self.sunk: set[int] = set()

    @property
    def hit_cells(self) -> int:
        return sum(self.hits.values())

    @property
    def all_sunk(self) -> bool:
        return self.sunk == set(self.fleet)

    def reveal(self, cell: int, value: int, nonce: str,
               expected_cell: int | None = None) -> Reveal:
        """驗證一個 REPLY（PROTOCOL 3.2），通過就記錄並回傳結果，不通過丟 CommitError。

        expected_cell 給的話，會先檢查對手回覆的是不是自己剛剛開火的格子。
        """
        if not isinstance(cell, int) or isinstance(cell, bool) \
                or not 0 <= cell < self.size * self.size:
            raise CommitError(f"格子索引 {cell!r} 超出範圍")
        where = coord(cell, self.size)
        if expected_cell is not None and cell != expected_cell:
            raise CommitError(
                f"開火的是 {coord(expected_cell, self.size)}，對手卻回覆 {where}")
        if cell in self.revealed:
            raise CommitError(f"{where} 已經公開過了")
        if not verify_cell(self.match_id, self.seat, cell, value, nonce, self.commits[cell]):
            raise CommitError(f"{where} 回覆的內容和承諾值對不上")
        if value != 0 and value not in self.fleet:
            raise CommitError(f"{where} 回覆的船編號 {value} 不存在")
        if value != 0 and self.hits[value] >= self.fleet[value]:
            raise CommitError(
                f"{value} 號船只有 {self.fleet[value]} 格，卻被打中第 {self.hits[value] + 1} 次")

        self.revealed[cell] = value
        if value == 0:
            return Reveal(cell, value, hit=False)
        self.hits[value] += 1
        if self.hits[value] < self.fleet[value]:
            return Reveal(cell, value, hit=True)
        # S-5：打中次數等於船長就是擊沉，由攻擊方自己判斷
        self.sunk.add(value)
        cells = sorted(c for c, v in self.revealed.items() if v == value)
        return Reveal(cell, value, hit=True, sunk=True, sunk_cells=cells)

    def final_check(self, values, nonces) -> None:
        """驗證對手的 REVEAL_ALL（雜湊與一致性），失敗丟 CommitError。"""
        verify_all(self.match_id, self.seat, values, nonces, self.commits,
                   revealed=self.revealed, size=self.size)


def _is_value(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 5


def _demo() -> None:
    """`py src/commitment.py`：用範例盤面示範誠實回覆、擊沉、說謊被抓。"""
    ships = {5: [0, 1, 2, 3, 4], 4: [6, 13, 20, 27], 3: [14, 15, 16], 2: [28, 35], 1: [32]}
    board = [0] * (BOARD_SIZE * BOARD_SIZE)
    for ship, cells in ships.items():
        for c in cells:
            board[c] = ship
    match_id = secrets.token_hex(8)
    commits, nonces = make_commits(match_id, 1, board)
    opp = OpponentBoard(match_id, 1, commits)
    print(f"match_id={match_id}，B 方送出 49 個承諾值，例如 A1：{commits[0][:16]}…")

    for cell in (5, 32, 28, 35):
        r = opp.reveal(cell, board[cell], nonces[cell], expected_cell=cell)
        text = "水域" if not r.hit else f"打中 {r.value} 號船"
        if r.sunk:
            text += "，擊沉！（" + "、".join(coord(c) for c in r.sunk_cells) + "）"
        print(f"開火 {coord(cell)}：驗證通過，{text}")

    print("開火 A1：B 方謊報成水域 …", end=" ")
    try:
        opp.reveal(0, 0, nonces[0], expected_cell=0)
    except CommitError as e:
        print(f"抓到作弊：{e}")


if __name__ == "__main__":
    _demo()
