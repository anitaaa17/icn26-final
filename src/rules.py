"""規則引擎（S03）：擺船、開火、擊沉、輪到誰、勝負。

不碰網路的純邏輯，兩邊 client 共用同一份（P-4、N-6）。規則見 docs/REQUIREMENTS.md 第 4 節。

盤面表示法：長度 size×size 的 list，每格是 0（水域）或船編號 1–5（編號等於船的長度）。
格子索引是列優先：A1=0、B1=1 … G1=6、A2=7 … G7=48（PROTOCOL 3.1）。

所有函式都可以傳入 size / fleet，預設值從 config.py 讀，所以改 config 就能改規則（N-5）。
"""

from __future__ import annotations

import random
import secrets
from dataclasses import dataclass, field

import config


class PlacementError(ValueError):
    """擺船不合法：超界、重疊、相鄰，或船隊內容不對。"""


class RuleError(ValueError):
    """開火不合規則：不是你的回合、打重複的格子、對局已結束等（E-4）。"""


class CheatError(RuleError):
    """從回覆的內容就能確定對方作弊，例如某艘船被打中的格數超過長度（S-4）。"""


# ---------- 座標 ----------

def to_index(coord: str, size: int = config.BOARD_SIZE) -> int:
    """'C5' → 30。大小寫不拘，前後空白會忽略；不合法丟 ValueError。"""
    s = coord.strip().upper()
    if len(s) < 2 or not s[0].isalpha() or not s[1:].isdigit():
        raise ValueError(f"座標格式不對：{coord!r}（例如 C5）")
    col = ord(s[0]) - ord("A")
    row = int(s[1:]) - 1
    if not (0 <= col < size and 0 <= row < size):
        last = chr(ord("A") + size - 1)
        raise ValueError(f"座標超出盤面：{coord!r}（範圍 A1–{last}{size}）")
    return row * size + col


def to_coord(index: int, size: int = config.BOARD_SIZE) -> str:
    """30 → 'C5'。"""
    if not 0 <= index < size * size:
        raise ValueError(f"格子索引超出範圍：{index}（0–{size * size - 1}）")
    row, col = divmod(index, size)
    return f"{chr(ord('A') + col)}{row + 1}"


def neighbors(index: int, size: int = config.BOARD_SIZE) -> list[int]:
    """周圍 8 個方向、在盤面內的格子。"""
    row, col = divmod(index, size)
    out = []
    for dr in (-1, 0, 1):
        for dc in (-1, 0, 1):
            r, c = row + dr, col + dc
            if (dr or dc) and 0 <= r < size and 0 <= c < size:
                out.append(r * size + c)
    return out


def ring(cells, size: int = config.BOARD_SIZE) -> list[int]:
    """一群格子周圍一圈（8 個方向）的格子，不含這群格子本身，由小到大排序。

    擺船時用來檢查不相鄰（G-3a）；擊沉後用來把周圍標成水域（U-1b）。
    """
    cells = set(cells)
    return sorted({n for c in cells for n in neighbors(c, size)} - cells)


# ---------- 擺船 ----------

def empty_board(size: int = config.BOARD_SIZE) -> list[int]:
    return [0] * (size * size)


def ship_cells(start: int, length: int, horizontal: bool,
               size: int = config.BOARD_SIZE) -> list[int]:
    """從 start 往右（horizontal）或往下擺一艘長度 length 的船，回傳占用的格子。超界丟 PlacementError。"""
    if not 0 <= start < size * size:
        raise PlacementError(f"起點超出盤面：{start}")
    row, col = divmod(start, size)
    if horizontal and col + length > size:
        raise PlacementError(f"船從 {to_coord(start, size)} 往右擺會超出盤面")
    if not horizontal and row + length > size:
        raise PlacementError(f"船從 {to_coord(start, size)} 往下擺會超出盤面")
    step = 1 if horizontal else size
    return [start + i * step for i in range(length)]


def place_ship(board: list[int], ship_id: int, start: int, horizontal: bool,
               size: int = config.BOARD_SIZE, fleet: dict = config.FLEET) -> list[int]:
    """在 board 上擺一艘船，回傳新的盤面（不修改原本的）。不合法丟 PlacementError。"""
    if ship_id not in fleet:
        raise PlacementError(f"沒有編號 {ship_id} 的船")
    if ship_id in board:
        raise PlacementError(f"編號 {ship_id} 的船已經擺過了")
    cells = ship_cells(start, fleet[ship_id], horizontal, size)
    for c in cells:
        if board[c]:
            raise PlacementError(f"{to_coord(c, size)} 已經有船了（不能重疊）")
    for c in ring(cells, size):
        if board[c]:
            raise PlacementError(f"跟 {to_coord(c, size)} 的船相鄰（斜角也不行）")
    new = list(board)
    for c in cells:
        new[c] = ship_id
    return new


def random_board(rng: random.Random | None = None, size: int = config.BOARD_SIZE,
                 fleet: dict = config.FLEET, max_restarts: int = 1000) -> list[int]:
    """隨機擺好整個船隊，回傳一定合法的盤面。

    從最長的船開始擺；某艘船怎麼擺都放不下時，整張盤面清掉重來，不會卡死。
    7×7 的預設船隊約 99% 第一次就成功。重來 max_restarts 次都失敗（船隊根本放不下）就丟 PlacementError。

    預設用 secrets.SystemRandom：盤面是秘密，不能讓對手猜到亂數。測試可以傳入固定種子的 rng。
    """
    rng = rng or secrets.SystemRandom()
    order = sorted(fleet, key=lambda k: -fleet[k])
    for _ in range(max_restarts):
        board = empty_board(size)
        for ship_id in order:
            options = [(start, horiz) for start in range(size * size) for horiz in (True, False)]
            rng.shuffle(options)
            for start, horiz in options:
                try:
                    board = place_ship(board, ship_id, start, horiz, size, fleet)
                    break
                except PlacementError:
                    continue
            else:
                break  # 這艘船放不下，整張重來
        else:
            return board
    raise PlacementError(f"重來 {max_restarts} 次都擺不下整個船隊，請檢查 config 的盤面大小與船隊")


def validate_fleet(values: list[int], size: int = config.BOARD_SIZE,
                   fleet: dict = config.FLEET) -> None:
    """檢查 49 格內容組成的整個船隊是否合法（S-3 結束驗證用）。不合法丟 PlacementError。

    檢查：格數正確、內容都是 0 或船編號、每艘船格數等於長度、排成一直線且連續（G-3）、
    船與船不相鄰（G-3a）。
    """
    if len(values) != size * size:
        raise PlacementError(f"盤面應該有 {size * size} 格，收到 {len(values)} 格")
    for i, v in enumerate(values):
        if not isinstance(v, int) or isinstance(v, bool) or (v != 0 and v not in fleet):
            raise PlacementError(f"{to_coord(i, size)} 的內容不合法：{v!r}")
    for ship_id, length in fleet.items():
        cells = [i for i, v in enumerate(values) if v == ship_id]
        if len(cells) != length:
            raise PlacementError(f"編號 {ship_id} 的船應該有 {length} 格，實際 {len(cells)} 格")
        horizontal = len({c // size for c in cells}) == 1
        try:
            expected = ship_cells(cells[0], length, horizontal, size)
        except PlacementError:
            expected = None
        if expected != cells:
            raise PlacementError(f"編號 {ship_id} 的船沒有排成連續的一直線")
        for c in ring(cells, size):
            if values[c]:
                raise PlacementError(f"編號 {ship_id} 和編號 {values[c]} 的船相鄰（斜角也不行）")


# ---------- 對局 ----------

@dataclass
class ShotResult:
    cell: int
    value: int                 # 這格的內容：0 水域、1–5 船編號
    hit: bool
    sunk: int | None = None    # 這一槍擊沉的船編號，沒擊沉是 None
    sunk_cells: list[int] = field(default_factory=list)   # 被擊沉那艘船的所有格子
    water: list[int] = field(default_factory=list)        # 擊沉後周圍一圈、可以標成水域的格子（U-1b）
    game_over: bool = False
    winner: int | None = None  # 獲勝的 seat
    next_turn: int | None = None  # 下一槍輪到哪個 seat；對局結束時是 None
    size: int = field(default=config.BOARD_SIZE, repr=False)

    def __repr__(self) -> str:
        # 格子在程式裡是索引，印出來改成座標比較好讀，例如 water=['D4', 'E4', ...]
        coords = lambda cells: [to_coord(c, self.size) for c in cells]
        return (f"ShotResult(cell='{to_coord(self.cell, self.size)}', value={self.value}, "
                f"hit={self.hit}, sunk={self.sunk}, sunk_cells={coords(self.sunk_cells)}, "
                f"water={coords(self.water)}, game_over={self.game_over}, "
                f"winner={self.winner}, next_turn={self.next_turn})")


class Game:
    """一局的回合與勝負狀態。兩邊 client 各自持有一份，餵同樣的開火結果就會得到同樣的狀態。

    用法：輪到的人開火、防守方回覆該格內容後，雙方都呼叫 apply_shot(shooter, cell, value)。
    """

    def __init__(self, first: int = 0, size: int = config.BOARD_SIZE, fleet: dict = config.FLEET):
        self.size = size
        self.fleet = dict(fleet)
        self.turn: int | None = first          # G-4：seat 0 先開火
        self.winner: int | None = None
        # revealed[seat] = 該 seat 的盤面上已經被打過的格子 → 內容
        self.revealed: dict[int, dict[int, int]] = {0: {}, 1: {}}

    @property
    def over(self) -> bool:
        return self.winner is not None

    def hits_on(self, seat: int) -> int:
        """seat 的盤面上被打中的船格數。"""
        return sum(1 for v in self.revealed[seat].values() if v)

    def can_fire(self, shooter: int, cell: int) -> bool:
        """協定上是不是合法的一槍（apply_shot 會不會接受）。打 `~` 的格子在協定上仍然合法。"""
        target = 1 - shooter
        return (not self.over and self.turn == shooter
                and 0 <= cell < self.size * self.size and cell not in self.revealed[target])

    def known_water(self, seat: int) -> set[int]:
        """seat 的盤面上已知是水、但還沒被打過的格子：已擊沉的船周圍一圈（G-3a、U-1b）。

        畫面上就是標成 `~` 的格子。
        """
        board = self.revealed[seat]
        water: set[int] = set()
        for ship, length in self.fleet.items():
            cells = [c for c, v in board.items() if v == ship]
            if len(cells) == length:
                water.update(c for c in ring(cells, self.size) if c not in board)
        return water

    def fire_problem(self, shooter: int, cell: int) -> str | None:
        """開火前的輸入檢查（U-3）：不能開火就回傳原因，可以開火回傳 None。

        比 can_fire 多擋了 `~` 的格子：它一定是水，打下去只會浪費一回合。
        這只是我方輸入時的檢查；對方真的打了 `~` 的格子，apply_shot 照常記錄，不判違規。
        """
        if self.over:
            return "對局已經結束"
        if shooter != self.turn:
            return "還沒輪到你"
        if not isinstance(cell, int) or isinstance(cell, bool) or not 0 <= cell < self.size * self.size:
            return f"格子超出範圍：{cell!r}"
        target = 1 - shooter
        where = to_coord(cell, self.size)
        if cell in self.revealed[target]:
            return f"{where} 已經打過了，換一格"
        if cell in self.known_water(target):
            return f"{where} 在擊沉的船旁邊，一定是水域，換一格"
        return None

    def apply_shot(self, shooter: int, cell: int, value: int) -> ShotResult:
        """記錄一槍：shooter 打對方的 cell，防守方回覆內容 value。

        不合規則丟 RuleError（不是你的回合、重複的格子、超出範圍、對局已結束），
        回覆內容明顯作弊丟 CheatError（S-4）。丟出例外時狀態不會改變。
        """
        if shooter not in (0, 1):
            raise RuleError(f"seat 只能是 0 或 1，收到 {shooter!r}")
        if self.over:
            raise RuleError("對局已經結束")
        if shooter != self.turn:
            raise RuleError(f"現在輪到 seat {self.turn}，不是 seat {shooter}")
        if not isinstance(cell, int) or not 0 <= cell < self.size * self.size:
            raise RuleError(f"格子超出範圍：{cell!r}")
        target = 1 - shooter
        board = self.revealed[target]
        if cell in board:
            raise RuleError(f"{to_coord(cell, self.size)} 已經打過了（G-5）")
        if not isinstance(value, int) or isinstance(value, bool) or (value != 0 and value not in self.fleet):
            raise CheatError(f"{to_coord(cell, self.size)} 的回覆內容不合法：{value!r}")

        if value:
            already = sum(1 for v in board.values() if v == value)
            if already + 1 > self.fleet[value]:
                raise CheatError(f"編號 {value} 的船被打中 {already + 1} 格，超過它的長度 "
                                 f"{self.fleet[value]}（S-4）")

        board[cell] = value
        result = ShotResult(cell=cell, value=value, hit=bool(value), size=self.size)

        if value:
            cells = sorted(c for c, v in board.items() if v == value)
            if len(cells) == self.fleet[value]:  # G-7：所有格子都被打中
                result.sunk = value
                result.sunk_cells = cells
                result.water = [c for c in ring(cells, self.size) if c not in board]
            if self.hits_on(target) == sum(self.fleet.values()):  # G-8
                self.winner = shooter
                self.turn = None
                result.game_over, result.winner = True, shooter
                return result
            # G-6：打中再開一槍，turn 不變
        else:
            self.turn = target  # G-6：打到水域換對方

        result.next_turn = self.turn
        return result


# ---------- 手動試玩 ----------

def format_board(board: list[int], size: int = config.BOARD_SIZE) -> str:
    """把盤面畫成文字：'.' 是水域，數字是船編號。給手動測試和除錯用。"""
    head = "   " + " ".join(chr(ord("A") + c) for c in range(size))
    rows = [f"{r + 1:<2} " + " ".join(str(v) if v else "." for v in board[r * size:(r + 1) * size])
            for r in range(size)]
    return "\n".join([head, *rows])


if __name__ == "__main__":
    b = random_board()
    validate_fleet(b)
    print("隨機擺好的盤面（數字是船編號）：")
    print(format_board(b))
    print("合法 ✓")
