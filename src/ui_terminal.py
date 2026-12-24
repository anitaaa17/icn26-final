"""終端機盤面介面（S05）：擺船畫面、攻擊畫面、擺船與開火的輸入。

對應需求：U-1、U-1a、U-1b、U-2、U-3、P-1（見 docs/REQUIREMENTS.md）。

畫面函式只負責顯示和讀輸入，不處理網路，也不判遊戲規則——
S06 的 client 把真實狀態餵進 render_*，把 ask_* 的回傳值送去 server。
輸入錯誤（U-3）只在這裡提示重新輸入，不會把錯的東西送出去。

數值和座標、船格計算直接用 S03 的 config/rules（畫面層不重複一套規則）。
"""

import os
import sys
import unicodedata

import rules
from config import BOARD_SIZE, SHIP_NAMES

# 盤面符號（U-1b：○ 未命中、✕ 命中、█／▄ 已擊沉、~ 水域）
GLYPH_WATER = "~"
GLYPH_SHIP = "□"
GLYPH_MISS = "○"
GLYPH_HIT = "✕"
GLYPH_SUNK = "█"
GLYPH_SUNK_FLAT = "▄"  # 橫放或單格的擊沉船，由 _grid 換上
GLYPH_UNKNOWN = "·"   # 對方海域還沒打過的格子（U-1a：一開始全空白）


# ---------- 座標（邏輯在 S03 的 rules，這裡保留畫面層的寬鬆介面） ----------

def parse_coord(text: str, size: int = BOARD_SIZE) -> int | None:
    """把 'C5' 這種輸入轉成格子索引；看不懂回 None（U-3 由呼叫端提示重輸）。"""
    try:
        return rules.to_index(text, size)
    except (ValueError, AttributeError):
        return None


def to_coord(index: int, size: int = BOARD_SIZE) -> str:
    """格子索引轉回座標字串，例如 30 -> 'C5'。"""
    return rules.to_coord(index, size)


def ship_cells(start: int, length: int, horizontal: bool, size: int = BOARD_SIZE) -> list[int]:
    """從 start 往右（橫）或往下（直）取 length 格；超過盤面回傳空清單，由呼叫端擋。"""
    try:
        return rules.ship_cells(start, length, horizontal, size)
    except ValueError:
        return []


# ---------- 畫面 ----------

def _grid(glyphs: list[str], size: int = BOARD_SIZE) -> list[str]:
    """把符號清單畫成帶座標的盤面文字。

    擊沉的船畫成連續的一條：直放用 █（上下本來就相連）；橫放和單格用 ▄，並填滿格子
    之間的空格。終端機的字高約是字寬的兩倍，橫放用半格高，兩個方向才會差不多粗。
    船不可相鄰（G-3a），所以相鄰的擊沉格一定屬於同一艘船。
    """
    def sunk(r: int, c: int) -> bool:
        return 0 <= r < size and 0 <= c < size and glyphs[r * size + c] == GLYPH_SUNK

    lines = ["   " + " ".join(chr(ord("A") + c) for c in range(size))]
    for r in range(size):
        row = f"{r + 1:<2}"
        for c in range(size):
            row += GLYPH_SUNK_FLAT if sunk(r, c - 1) and sunk(r, c) else " "
            vertical = sunk(r - 1, c) or sunk(r + 1, c)
            row += GLYPH_SUNK_FLAT if sunk(r, c) and not vertical else glyphs[r * size + c]
        lines.append(row)
    return lines


def _fleet_text(remaining: list[int]) -> str:
    """把還沒擺的船清單畫成一行，例如 '5 航空母艦(5) 4 戰艦(4)'。"""
    return "、".join(f"{sid} {SHIP_NAMES[sid]}({sid})" for sid in remaining) or "（都擺好了）"


def render_placement(board: list[int], remaining: list[int],
                     size: int = BOARD_SIZE) -> str:
    """擺船畫面：只顯示自己的盤面（放大），□ 是已擺的船（U-1）。"""
    glyphs = [GLYPH_WATER] * (size * size)
    for i, v in enumerate(board):
        if v:
            glyphs[i] = GLYPH_SHIP
    # 標題用「【擺船】」而非「【擺船階段】」，五艘全列時顯示寬度 77 欄（<=80）
    lines = [f"【擺船】還沒擺：{_fleet_text(remaining)}"]
    lines += _grid(glyphs, size)
    lines += ["輸入起點與方向（如 B3 H），或輸入 R 全部重新隨機擺放（已擺的會清掉）"]
    return "\n".join(lines)


def own_glyphs(board: list[int], shots: dict[int, int],
               fleet: dict = None, size: int = BOARD_SIZE) -> list[str]:
    """自己盤面的符號（U-1a）：~ 水、□ 船、✕ 被打中、█ 擊沉、○ 打中水域。"""
    fleet = fleet or {sid: sid for sid in SHIP_NAMES}
    hits_per_ship: dict[int, int] = {}
    for v in shots.values():
        if v:
            hits_per_ship[v] = hits_per_ship.get(v, 0) + 1
    sunk = {v for v, n in hits_per_ship.items() if n == fleet[v]}
    glyphs = []
    for i, v in enumerate(board):
        shot = shots.get(i)
        if shot is None:
            glyphs.append(GLYPH_SHIP if v else GLYPH_WATER)
        elif shot:
            glyphs.append(GLYPH_SUNK if v in sunk else GLYPH_HIT)
        else:
            glyphs.append(GLYPH_MISS)
    return glyphs


def render_battle(status: str, own_board: list[int], own_shots: dict[int, int],
                  opp_sea: dict[int, str], size: int = BOARD_SIZE,
                  fleet: dict = None) -> str:
    """攻擊畫面：左上戰況、右上自己的盤面（縮小），中間對方海域（U-1a、U-2）。

    status：戰況說明（輪到誰、上一槍、擊沉數、剩餘格數，由 client 組好字串）
    own_shots：對方打我們的 {格子: 內容 0–5}
    opp_sea：我們打對方的結果，格子索引 → 'miss' | 'hit' | 'sunk'
    """
    fleet = fleet or {sid: sid for sid in SHIP_NAMES}
    own_lines = _grid(own_glyphs(own_board, own_shots, fleet), size)
    opp_glyphs = []
    for i in range(size * size):
        mark = opp_sea.get(i)
        glyph = {"miss": GLYPH_MISS, "hit": GLYPH_HIT, "sunk": GLYPH_SUNK,
                 "water": GLYPH_WATER}.get(mark, GLYPH_UNKNOWN)
        opp_glyphs.append(glyph)
    opp_lines = _grid(opp_glyphs, size)
    # 戰況用「｜」或「│」分項，每項一行；太長的項目依顯示寬度折行（最多 60 格，
    # 加上右欄盤面 16 格與間距仍不超過 80 欄，終端機才不會折行擠到盤面）
    status_lines = ["【戰況】"]
    for item in status.replace("｜", "│").replace("\n", "│").split("│"):
        status_lines.extend(_wrap_display(item, 60))
    # 左：戰況；右：自己盤面，兩邊併排（用顯示寬度算，中文才不會把右欄擠歪）
    width = max(_display_width(ln) for ln in status_lines) + 4
    top = []
    for i in range(max(len(status_lines), len(own_lines))):
        left = status_lines[i] if i < len(status_lines) else ""
        right = own_lines[i] if i < len(own_lines) else ""
        top.append(left + " " * max(0, width - _display_width(left)) + right)
    top.append("")
    top.append("【對方海域】")
    top += opp_lines
    return "\n".join(top)


def render_game_over(winner: str) -> str:
    """一局結束的畫面。"""
    return f"【遊戲結束】{winner}\n輸入 Y 再來一局（換先攻）、N 結束連線"


# ---------- 輸入（U-3：輸入錯誤就在這裡提示重新輸入，不送出訊息） ----------

def ask_placement(remaining: list[int], size: int = BOARD_SIZE, *, validate=None,
                  input_fn=input, output_fn=print) -> list[tuple] | None:
    """逐艘問擺船，回傳 [(船編號, 起點索引, 是否橫放), ...]；輸入 R 回 None（交給呼叫端隨機擺）。

    validate(board, ship_id, start, horizontal) 是合法性檢查（G-3、G-3a），
    可直接傳 S03 的 rules.place_ship（不合法丟 PlacementError 並附原因）；
    沒傳就用這裡的基本檢查（重疊、相鄰、超出盤面）。
    注意：這裡沿用 UI 的長度約定（船編號＝長度、預設 7×7）；config.FLEET 改成
    編號≠長度或 size 不是 7 時，validate 要自行包一層帶 size/fleet 的 rules.place_ship。
    """
    placements: list[tuple] = []
    taken: set[int] = set()
    todo = list(remaining)
    msg = ""
    while todo:
        sid = todo[0]
        frame = render_placement(_board_from_placements(placements, size), todo, size)
        output_fn(_refresh(frame + (f"\n{msg}" if msg else "")))
        line = input_fn(f"擺 {sid} 號艦（{sid} 格）：起點＋方向 [B3 H／V；R 全部隨機擺放] > ").strip()
        if line.upper() == "R":
            return None
        parts = line.split()
        start = parse_coord(parts[0], size) if parts else None
        direction = parts[1].upper() if len(parts) > 1 else ""
        cells = ship_cells(start, sid, direction == "H", size) if start is not None and direction in ("H", "V") else None
        if cells is None:
            msg = f"看不懂「{line}」，請輸入像 B3 H（起點＋H 橫放/V 直放）"
            continue
        if validate is not None:
            try:
                validate(_board_from_placements(placements, size), sid, start,
                         direction == "H")
            except ValueError as err:
                msg = f"{err}，重新輸入"
                continue
        else:
            bad = _placement_error(cells, taken, size)
            if bad:
                msg = f"{bad}，重新輸入"
                continue
        placements.append((sid, start, direction == "H"))
        taken.update(cells)
        todo.pop(0)
        msg = ""
    return placements


def _placement_error(cells: list[int], taken: set[int], size: int) -> str | None:
    """沒傳 validate 時的基本擺船檢查（G-3、G-3a）：重疊、相鄰、超出盤面。"""
    if not cells:
        return "船超出盤面"
    if taken & set(cells):
        return "船疊在一起了"
    if any(n in taken for n in rules.ring(cells, size)):
        return "跟別艘船相鄰了（連斜角也不行）"
    return None


def _board_from_placements(placements: list[tuple], size: int = BOARD_SIZE) -> list[int]:
    """把 ask_placement 的回傳畫回盤面（船編號佔格），給擺船畫面與 demo 用。"""
    board = [0] * (size * size)
    for sid, start, horizontal in placements:
        for cell in ship_cells(start, sid, horizontal, size):
            board[cell] = sid
    return board


def ask_fire(fired: set[int], size: int = BOARD_SIZE, *, frame_fn=None,
             input_fn=input, output_fn=print, problem_fn=None) -> int:
    """問開火座標（U-3）：格式錯或打過的格子會提示重新輸入，回傳合法的格子索引。

    frame_fn：全螢幕模式下提供目前畫面——每次錯誤重畫一幀＋單行提示，
    同時最多一個提示、不堆串；非全螢幕照舊只印錯誤一行。

    problem_fn(cell)：呼叫端包好的開火前檢查，例如
    problem_fn=lambda c: session.game.fire_problem(session.seat, c)
    （rules.Game 沒有 seat 屬性；shooter 由呼叫端提供，如 session.seat／my_seat）。
    注意 S13 的 rules.Game.fire_problem(shooter, cell) 要兩個參數，不能直接傳 game.fire_problem。
    回傳原因字串就顯示原因並重新輸入，回傳 None 就接受。有傳 problem_fn 時以它為準
    （同時涵蓋「已經打過了」和「在擊沉的船旁邊，一定是水域」兩種提示），
    沒傳才照舊用 fired 擋重複的格子。所有非 None 的原因都會重新問，所以狀態類的
    永久錯誤（對局結束、還沒輪到你）要由呼叫端先擋下。
    """
    last_col = chr(ord("A") + size - 1)
    while True:
        line = input_fn("開火 > ").strip()
        cell = parse_coord(line, size)
        if cell is None:
            msg = f"看不懂「{line}」，請輸入像 C5 這樣（欄 A–{last_col}＋列 1–{size}）"
        elif problem_fn is not None:
            msg = problem_fn(cell)
            if msg is None:
                return cell
        elif cell in fired:
            msg = f"{line.strip().upper()} 已經打過了，換一格"
        else:
            return cell
        if _screen and frame_fn is not None:
            output_fn(_refresh(frame_fn() + f"\n{msg}"))
        else:
            output_fn(msg)


def init_output() -> None:
    """Windows 終端機強制 UTF-8 輸出，不然 ○✕█ 會變亂碼。"""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8")
            except (ValueError, OSError):
                pass


# ---------- 全螢幕自動刷新（加強版；非 tty 自動退回逐行 print） ----------

_screen = False   # 全螢幕模式開關（由 init_screen 設定）


def init_screen() -> bool:
    """進入全螢幕模式（U-1 加強）：備用畫面緩衝區＋原地重畫，畫面不洗版。

    不是 tty（測試/管線重定向）或舊終端不支援 VT 就回 False，
    呼叫端照舊逐行 print，功能完全不受影響。
    """
    global _screen
    if not sys.stdout.isatty():
        return False
    if os.name == "nt":
        import ctypes
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.GetStdHandle(-11)  # STD_OUTPUT_HANDLE
        mode = ctypes.c_uint32()
        if not kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            return False
        if not kernel32.SetConsoleMode(handle, mode.value | 0x0004):  # ENABLE_VIRTUAL_TERMINAL_PROCESSING
            return False
    sys.stdout.write("\033[?1049h")  # 切到備用畫面（離開後原終端內容還在）
    sys.stdout.flush()
    _screen = True
    return True


def exit_screen() -> None:
    """離開全螢幕模式，退回原終端內容、還原游標。"""
    global _screen
    if _screen:
        sys.stdout.write("\033[?25h\033[?1049l")
        sys.stdout.flush()
        _screen = False


def _display_width(text: str) -> int:
    """一行文字的終端機顯示寬度（中文等寬字元算 2 格），補空白時用。"""
    return sum(2 if unicodedata.east_asian_width(ch) in "WF" else 1 for ch in text)


def _wrap_display(text: str, limit: int) -> list[str]:
    """依顯示寬度把一行文字折成多行（中文算 2 格）；空字串回一個空行。"""
    lines: list[str] = []
    cur: list[str] = []
    width = 0
    for ch in text:
        w = _display_width(ch)
        if cur and width + w > limit:
            lines.append("".join(cur))
            cur, width = [], 0
        cur.append(ch)
        width += w
    lines.append("".join(cur))
    return lines


def _refresh(text: str) -> str:
    """全螢幕模式：清屏＋游標歸位、每行補滿寬度、上下補空白填滿一頁（換頁式刷新不洗版）。

    每幀都重新讀視窗大小（os.get_terminal_size）——拉動視窗後的下一幀自動配合新版面。
    非全螢幕模式在前面補一個換行，讓上一個輸入和下一幀的文字不會黏在同一行。
    """
    if _screen:
        try:
            cols, rows = os.get_terminal_size()
        except OSError:
            cols, rows = 80, 24
        lines = ["", *text.splitlines()]                      # 頂部留一列空白
        lines = [ln + " " * max(0, cols - _display_width(ln)) for ln in lines]  # 每行補滿寬度
        lines += [""] * max(0, rows - len(lines) - 1)         # 底部補滿（留一行給輸入）
        return "\033[2J\033[H" + "\n".join(lines)
    return "\n" + text   # 逐行 print：跟上一個輸入的提示隔開
