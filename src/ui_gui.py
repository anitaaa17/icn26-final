"""tkinter 視窗版盤面(S11 選做):點格子擺船、點格子開火,圖塊拼地圖。

對應需求:U-5(見 docs/REQUIREMENTS.md)、issue #13。原則(使用者裁示):
- **原 ui_terminal.py 一個字都不動**——本模組是原 UI「之外」另掛的一層鏡子。
- **進階掛了不影響原 UI**:tkinter 沒裝、缺 Pillow、圖塊缺檔、視窗被關,
  一律退回;本檔缺圖也照樣能玩(內建色塊),不用圖也照常能玩。
- **網路與規則完全重用**:本檔只管顯示與輸入,不碰 socket、不算勝負——
  棋局照舊由 S03 `rules.Game` 管,網路由 S06 client 餵狀態進來(跟 terminal 同一份)。

圖塊資產(生圖 AI 產的 PNG)放 `assets/gui/`:
  tile_water.png / ship_1.png~ship_5.png(橫向指向右)/ fx_hit.png / fx_sunk.png
  (fx_miss.png 目前沒有這張圖,打水改成文字記號)
缺哪張就自動退回色塊或文字記號,原型期資產還沒生好也能跑。
"""

from __future__ import annotations

import pathlib
import tkinter as tk

try:
    from config import BOARD_SIZE, FLEET, SHIP_NAMES
except ImportError:  # pragma: no cover - S03 merge 前的 fallback
    BOARD_SIZE = 7
    FLEET = {1: 1, 2: 2, 3: 3, 4: 4, 5: 5}
    SHIP_NAMES = {1: "潛艇", 2: "驅逐艦", 3: "巡洋艦", 4: "戰艦", 5: "航空母艦"}

ASSETS_DIR = pathlib.Path(__file__).resolve().parents[1] / "assets" / "gui"

# 內建色塊(缺圖時的樣子)
COLOR_WATER = "#2b6f9e"
COLOR_WATER_DARK = "#245f88"
COLOR_SHIP = "#c9ccd1"
COLOR_SHIP_TEXT = "#333a44"
COLOR_GRID = "#0f2c42"
BG = "#122b40"
FG = "#dfe9f2"
MARK_MISS = "○"
MARK_HIT = "✕"
MARK_SUNK = "█"
MARK_WATER = "~"
COLOR_MISS = "#7fd4ff"
COLOR_HIT = "#ffb066"
COLOR_SUNK = "#ff5c5c"

CELL = 64          # 每格像素(生圖 512 來源縮到這個大小)
MARGIN = 30        # 座標標籤留白
GAP = 48           # 兩盤間距
BOARD_PX = CELL * BOARD_SIZE


def _pil_image(path: pathlib.Path, w: int, h: int, rotate: bool):
    """有 Pillow:開檔→(旋轉)→精確縮放→tk.PhotoImage。失敗回 None。"""
    try:
        from PIL import Image, ImageTk
        img = Image.open(str(path)).convert("RGBA")
        if rotate:
            img = img.rotate(-90, expand=True)   # 直放船:原圖橫向轉 90°
        img = img.resize((w, h), Image.LANCZOS)
        return ImageTk.PhotoImage(img)
    except Exception:
        return None


def _photo_image(path: pathlib.Path, w: int, h: int, rotate: bool = False):
    """沒 Pillow 的退路:tk 原生讀 PNG 再整數縮放。需旋轉/會溢出格子時回 None(退色塊)。"""
    try:
        ph = tk.PhotoImage(file=str(path))
    except tk.TclError:
        return None
    if rotate:
        return None   # tk 原生不能旋轉:直放船退回色塊,免得橫向 sprite 畫錯格
    ph = ph.subsample(max(1, ph.width() // max(1, w)), max(1, ph.height() // max(1, h)))
    if ph.width() > w or ph.height() > h:
        return None   # 整數縮放溢出格子:退回色塊
    return ph


def _load_image(path: pathlib.Path, w: int, h: int, rotate: bool = False):
    """讀 PNG 縮到 w×h(直放船先轉 90°);有 Pillow 用精確縮放,沒有退 tk 原生,缺檔回 None。"""
    if not path.exists():
        return None
    img = _pil_image(path, w, h, rotate)
    return img if img is not None else _photo_image(path, w, h, rotate)


class BattleWindow:
    """雙盤面視窗:擺船(點自己盤面+面板按鈕)與開火(點對方海域)。

    呼叫端(對戰迴圈)只跟 callback 與 set_* 打交道:
    - on_click_own(cell)      擺船階段點自己盤面
    - on_fire(cell)           對戰中點對方海域(只在輪到時啟用)
    - on_random()/on_clear()  擺船面板按鈕
    狀態由呼叫端餵:set_placement() / set_battle() / flash() / game_over()。
    """

    def __init__(self, size: int = BOARD_SIZE, title: str = "海戰棋 — 視窗版",
                 on_click_own=None, on_fire=None, on_random=None, on_clear=None):
        self.size = size
        self.on_click_own = on_click_own
        self.on_fire = on_fire
        self.on_random = on_random
        self.on_clear = on_clear
        self.cell = CELL
        self.selected: int | None = None
        self.horizontal = True
        self._mode = "placement"
        self._imgs: dict[str, tk.PhotoImage] = {}   # 防 PhotoImage 被 GC

        self.root = tk.Tk()
        self.root.title(title)
        self.root.configure(bg=BG)
        self.root.resizable(False, False)

        board_px = CELL * size
        w = MARGIN + board_px + GAP + MARGIN + board_px + MARGIN
        h = MARGIN + CELL + board_px
        self.canvas = tk.Canvas(self.root, width=w, height=h, bg=BG,
                                highlightthickness=0)
        self.canvas.pack()
        self.status = tk.Label(self.root, text="", font=("Microsoft JhengHei", 12),
                               bg=BG, fg=FG, height=2, justify="left")
        self.status.pack(fill="x")

        # 擺船面板(對戰階段整條收起)
        bar = tk.Frame(self.root, bg=BG)
        self.panel = bar
        self.btns: dict[int, tk.Button] = {}
        for sid in sorted(FLEET):
            b = tk.Button(bar, text=f"{sid} {SHIP_NAMES[sid]}({FLEET[sid]})",
                          font=("Microsoft JhengHei", 10), bd=0, bg="#31485e", fg=FG,
                          command=lambda s=sid: self._pick(s))
            b.pack(side="left", padx=3, pady=4)
            self.btns[sid] = b
        self.hv = tk.Button(bar, text="方向:H 橫", font=("Microsoft JhengHei", 10),
                            bd=0, bg="#31485e", fg=FG, command=self._toggle)
        self.hv.pack(side="left", padx=8)
        self.horizontal = True
        tk.Button(bar, text="🎲 R 隨機", font=("Microsoft JhengHei", 10), bd=0,
                  bg="#31485e", fg=FG, command=self._rand).pack(side="left", padx=3)
        tk.Button(bar, text="清除", font=("Microsoft JhengHei", 10), bd=0,
                  bg="#31485e", fg=FG, command=self._clear).pack(side="left", padx=3)
        bar.pack(fill="x")

        self._origin_x = MARGIN
        self._origin_y = MARGIN + CELL
        self._enemy_x = MARGIN + board_px + GAP
        self._load_assets()
        self.canvas.bind("<Button-1>", self._click)
        self.root.bind("<KeyPress-r>", self._key_random)
        self.root.bind("<KeyPress-R>", self._key_random)

    def _load_assets(self) -> None:
        """讀 assets/gui/ 的圖塊;缺哪張就沒有那個 key,畫的時候退回色塊。"""
        self._imgs["tile_water"] = _load_image(ASSETS_DIR / "tile_water.png", CELL, CELL)
        for sid, length in FLEET.items():
            self._imgs[f"ship_{sid}:h"] = _load_image(
                ASSETS_DIR / f"ship_{sid}.png", FLEET[sid] * CELL, CELL)
            self._imgs[f"ship_{sid}:v"] = _load_image(
                ASSETS_DIR / f"ship_{sid}.png", CELL, FLEET[sid] * CELL, rotate=True)
        for name in ("fx_hit", "fx_miss", "fx_sunk"):
            self._imgs[name] = _load_image(ASSETS_DIR / f"{name}.png", CELL, CELL)

    # ---------- 對外的狀態餵入口 ----------

    def set_placement(self, remaining: list[int], board: list[int], msg: str = "") -> None:
        """擺船階段:剩哪些船、已擺的盤面、提示訊息。"""
        self._mode = "placement"
        self._remaining = list(remaining)
        self._own = list(board)
        self.status.config(
            text=msg or "擺船:選船 → 點自己盤面的起點(H 橫/V 直),或按 R 隨機", fg=FG)
        self._sync_buttons()
        self._draw()

    def set_battle(self, own_board: list[int], own_shots: dict[int, int],
                   opp_sea: dict[int, str], status: str, my_turn: bool) -> None:
        """對戰階段:own_shots=對方打我們的 {格: 0–5};opp_sea=我們打的結果。"""
        self._mode = "battle"
        self._own = list(own_board)
        self._own_shots = dict(own_shots)
        self._opp = dict(opp_sea)
        self.panel.pack_forget()   # 擺船面板收起來
        self.status.config(text=status, fg=FG)
        self._my_turn = my_turn
        self._draw()

    def flash(self, msg: str) -> None:
        """錯誤提示(狀態列紅字一下,原地更新不送出任何東西)。"""
        self.status.config(text=msg, fg="#ff9b9b")
        self.root.after(1500, lambda: self.status.config(fg=FG))

    def game_over(self, won: bool) -> None:
        self.status.config(text="🏆 你贏了!" if won else "💀 你輸了…")

    def run(self) -> None:
        self.root.mainloop()

    def poll(self, ms: int, fn) -> None:
        """在 mainloop 裡排程(對手 AI 輪詢用)。"""
        self.root.after(ms, fn)

    # ---------- 面板 ----------

    def _pick(self, sid: int) -> None:
        self.selected = sid
        self._sync_buttons()

    def _toggle(self) -> None:
        self.horizontal = not self.horizontal
        self.hv.config(text=f"方向:{'H 橫' if self.horizontal else 'V 直'}")

    def _rand(self) -> None:
        if self.on_random:
            self.on_random()

    def _key_random(self, _event=None) -> None:
        """鍵盤 R：只在擺船階段觸發隨機擺整隊（對戰中忽略）。"""
        if self._mode == "placement":
            self._rand()

    def _clear(self) -> None:
        if self.on_clear:
            self.on_clear()

    def _sync_buttons(self) -> None:
        for sid, b in self.btns.items():
            if sid in getattr(self, "_remaining", []):
                b.config(state="normal",
                         bg="#3a7ca5" if sid == self.selected else "#31485e")
            else:
                b.config(state="disabled", bg="#22364a")

    # ---------- 點擊 ----------

    def _click(self, ev) -> None:
        cell = self._cell_at(ev.x, ev.y, self._origin_x)
        if cell is not None and self._mode == "placement" and self.on_click_own:
            self.on_click_own(cell)
            return
        cell = self._cell_at(ev.x, ev.y, self._enemy_x)
        if cell is not None and self._mode == "battle" and self._my_turn and self.on_fire:
            self.on_fire(cell)

    def _cell_at(self, px: int, py: int, ox: int) -> int | None:
        """畫布座標 → 格子索引;盤面外回 None。"""
        col = (px - ox) // self.cell
        row = (py - self._origin_y) // self.cell
        if 0 <= col < self.size and 0 <= row < self.size:
            return int(row) * self.size + int(col)
        return None

    def _cell_rect(self, ox: int, index: int) -> tuple[int, int]:
        """格子左上角的畫布座標。"""
        return ox + (index % self.size) * self.cell, \
               self._origin_y + (index // self.size) * self.cell

    def _coord_labels(self) -> None:
        """A–G / 1–7 座標標籤(兩盤各一份)。"""
        for board_x in (self._origin_x, self._enemy_x):
            for c in range(self.size):
                self.canvas.create_text(
                    board_x + self.cell * c + self.cell // 2, MARGIN // 2 + 4,
                    text=chr(ord("A") + c), fill=FG, font=("Consolas", 11))
        for r in range(self.size):
            self.canvas.create_text(
                MARGIN // 2, self._origin_y + CELL * r + CELL // 2,
                text=str(r + 1), fill=FG, font=("Consolas", 11))

    # ---------- 畫面 ----------

    def _draw(self) -> None:
        self.canvas.delete("all")
        self._coord_labels()
        self._draw_water(self._origin_x)
        self._draw_ships(self._origin_x)
        self._draw_my_marks()
        if self._mode == "battle":
            self._draw_enemy()
        else:
            self._draw_idle()

    def _draw_water(self, ox: int) -> None:
        """水底:有 tile_water.png 用圖,沒有就棋盤色塊;再蓋格線。"""
        tile = self._imgs.get("tile_water")
        for r in range(self.size):
            for c in range(self.size):
                x, y = self._cell_rect(ox, r * self.size + c)
                if tile is not None:
                    self.canvas.create_image(x, y, anchor="nw", image=tile)
                else:
                    fill = "#2b6f9e" if (r + c) % 2 == 0 else "#245f88"
                    self.canvas.create_rectangle(x, y, x + CELL, y + CELL,
                                                 fill=fill, outline=COLOR_GRID)
                self.canvas.create_rectangle(x, y, x + CELL, y + CELL,
                                             outline=COLOR_GRID)

    def _draw_idle(self) -> None:
        """對戰前的右盤:還不能打,蓋提示字。"""
        self.canvas.create_text(self._enemy_x + CELL * self.size / 2,
                                self._origin_y + CELL * self.size / 2,
                                text="擺船中…", fill=FG, font=("Microsoft JhengHei", 16))

    def _draw_ships(self, ox: int) -> None:
        """自己盤面的船:有 sprite 用圖(直放旋轉 90°),沒有就色塊+船編號。"""
        groups: dict[int, list[int]] = {}
        for i, v in enumerate(getattr(self, "_own", [])):
            if v:
                groups.setdefault(v, []).append(i)
        for sid, cells in groups.items():
            cells.sort()
            horizontal = len(cells) == 1 or (cells[-1] - cells[0]) < self.size
            img = self._imgs.get(f"ship_{sid}:v" if not horizontal else f"ship_{sid}:h")
            if img is not None:
                x, y = self._cell_rect(ox, cells[0])
                self.canvas.create_image(x, y, anchor="nw", image=img)
            else:
                for idx in cells:
                    x, y = self._cell_rect(ox, idx)
                    self.canvas.create_rectangle(
                        x + 2, y + 2, x + CELL - 2, y + CELL - 2,
                        fill=COLOR_SHIP, outline="#5a6572")
                    if idx == cells[0]:
                        self.canvas.create_text(
                            x + CELL // 2, y + CELL // 2, text=str(sid),
                            fill="#333a44", font=("Consolas", 14, "bold"))

    def _sunk_ships(self, shots: dict[int, int]) -> set[int]:
        """已擊沉的船編號(同節 hits per ship vs FLEET)。"""
        counts: dict[int, int] = {}
        for v in shots.values():
            if v:
                counts[v] = counts.get(v, 0) + 1
        return {v for v, n in counts.items() if n == FLEET[v]}

    def _draw_my_marks(self) -> None:
        """自己盤面上對方開火的痕跡:打水 ○/命中 ✕/擊沉 █(有 fx 圖用圖)。"""
        sunk = self._sunk_ships(getattr(self, "_own_shots", {}))
        for cell, v in getattr(self, "_own_shots", {}).items():
            x, y = self._cell_rect(self._origin_x, cell)
            if v:
                if v in sunk:
                    img, glyph, color = self._imgs.get("fx_sunk"), MARK_SUNK, COLOR_SUNK
                else:
                    img, glyph, color = self._imgs.get("fx_hit"), MARK_HIT, COLOR_HIT
                if img is not None:
                    self.canvas.create_image(x, y, anchor="nw", image=img)
                else:
                    self.canvas.create_text(x + CELL // 2, y + CELL // 2,
                                            text=glyph, fill=color,
                                            font=("Consolas", 18, "bold"))
            else:
                img = self._imgs.get("fx_miss")
                if img is not None:
                    self.canvas.create_image(x, y, anchor="nw", image=img)
                else:
                    self.canvas.create_text(x + CELL // 2, y + CELL // 2,
                                            text=MARK_MISS, fill=COLOR_MISS,
                                            font=("Consolas", 18, "bold"))

    def _draw_enemy(self) -> None:
        """對方海域:未知格畫水(暗一點),打過的蓋 ○/✕/█/~ 或 fx 圖。"""
        tile = self._imgs.get("tile_water")
        marks = getattr(self, "_opp", {})
        for idx in range(self.size * self.size):
            x, y = self._cell_rect(self._enemy_x, idx)
            mark = marks.get(idx)
            glyph = {"miss": MARK_MISS, "hit": MARK_HIT,
                     "sunk": MARK_SUNK, "water": MARK_WATER}.get(mark)
            color = {"miss": "#7fd4ff", "hit": "#ffb066", "sunk": "#ff5c5c",
                     "water": "#9fc9e8"}.get(mark, "#3a5a78")
            img = {"miss": self._imgs.get("fx_miss"), "hit": self._imgs.get("fx_hit"),
                   "sunk": self._imgs.get("fx_sunk")}.get(mark)
            if img is not None:
                self.canvas.create_image(x, y, anchor="nw", image=img)
            elif glyph:
                self.canvas.create_text(x + CELL // 2, y + CELL // 2,
                                        text=glyph, fill=color, font=("Consolas", 18, "bold"))
            else:
                self.canvas.create_rectangle(x, y, x + CELL, y + CELL,
                                             fill="#1d4e73", outline=COLOR_GRID)
