# 計算機網路概論 期末專題

Introduction to Computer Networks（2026 秋），socket programming 期末專題。

## 我們在做什麼

**兩人連線對戰的海戰棋**。在 7×7 的海面上各自擺 5 艘船，輪流開砲，先把對方的船全部擊沉的人獲勝。

這個專題的重點在網路，不在遊戲本身：

- **連線加密**：連線走 TCP，外層包 TLS。demo 時可以加上 `--no-tls` 關掉加密，用 Wireshark 比較加密前後封包的差別。
- **Server 只負責配對和轉發**：它不看、也不判斷遊戲內容，勝負由雙方的 client 自己算。
- **防作弊**：開局時，雙方先替每一格送出「承諾值」（雜湊），之後每被打一格就公開那一格。這樣對手沒辦法謊報「沒打中」，也沒辦法偷偷移動船。

詳細的玩法、規則和需求在 [`docs/REQUIREMENTS.md`](docs/REQUIREMENTS.md)，訊息格式在 [`docs/PROTOCOL.md`](docs/PROTOCOL.md)。

## 怎麼跑

需要 Python 3.10 以上，以及 `openssl` 指令（產生憑證用；Windows 裝 Git for Windows 就有）。
以下指令都在 repo 根目錄執行；Ubuntu／WSL 若沒有 `python` 指令，請改用 `python3`。

第一次先產生 server 的自簽憑證（`certs/` 不會被 commit，私鑰不可分享）：

```
python scripts/gen_cert.py
```

### 啟動 server 與兩位玩家（三個終端機）

> `src/server.py` 由 S02（PR #25）提供；若這個分支還沒有這個檔案，請先合併 #25 再跑下面步驟。

終端機 1（server）：

```
python src/server.py --host 127.0.0.1 --port 5555
```

終端機 2、3（client）：

```
python src/client.py --name Alice
python src/client.py --name Bob
```

- 配對成功後，雙方依照畫面指示擺船：輸入 `R` 隨機擺船，或輸入起點與方向（例如 `B3 H` 橫放、`G1 V` 直放）。
- 雙方擺船完成並交換 `READY` 承諾後，seat 0 先開火。
- 開火時輸入座標，例如 `C5`。命中後可以繼續開火，未命中則交換回合；打過的格子或擊沉船旁邊的已知水域（`~`）會被擋下並提示換一格。
- 每一槍都會驗證對手回覆的內容與承諾是否一致。
- 擊沉對方全部五艘船後，雙方公開完整盤面（`REVEAL_ALL`），驗證 49 格承諾與船隊合法性，再顯示遊戲結果。

加上 `--verbose` 可以印出收發的協定訊息。

### 不同電腦連線

server 使用：

```
python src/server.py --host 0.0.0.0 --port 5555
```

把 server 的 `certs/server.crt`（只分享憑證，不分享 `.key`）複製到 client 電腦的相同相對路徑，client 再加 `--host <server 的 IP>`：

```
python src/client.py --name Alice --host SERVER_IP --port 5555
```

### 進階視窗介面（S11，選做）

需要 tkinter（Python 內建；Windows／macOS 的 Python 預設就有）。有安裝 Pillow 會用 AI 生圖的圖塊，沒裝也能跑（自動退回色塊）。

```
python scripts/demo_gui.py                          # 本機假想對手，不需 server
python scripts/gui_net.py --name Alice              # 真連線視窗版，走 TLS（需先開 server）
python scripts/gui_net.py --name Bob                # 第二位玩家，再開一個終端機
```

`gui_net.py` 的擺船與開火都是點擊格子；擺完船自動送出 `READY`。第二位玩家也可以用終端機版 `python src/client.py --name Bob` 對打。server 用 `--no-tls` 時，client 與 `gui_net.py` 也要加 `--no-tls`：

```
python src/server.py --no-tls --port 5555
python scripts/gui_net.py --name Alice --no-tls
```

### 確認 TLS 連線（選用）

只想確認 TLS 連線是否正常，可在兩個終端機分別執行：

```
python src/echo_demo.py server
python src/echo_demo.py client 你好
```

client 用 `certs/server.crt` 驗證 server。在不同電腦上 demo 時，把 `server.crt`（不是 `.key`）複製到 client 那台。

### 自動測試

```
python -m pip install pytest
python -m pytest -q
```

## 開始參與

以下是參與這個專案的一種方式，可以照自己習慣調整。流程規則的完整版在 [`docs/PROCESS.md`](docs/PROCESS.md)。

> **有在用 AI agent 的話**（Claude Code、Codex、Cursor 等）：可以把 [`AGENTS.md`](AGENTS.md) 整份餵給它，或叫它先讀這個檔案。裡面整理了專案在做什麼、架構、技術限制，以及 branch／commit／PR 的規則，agent 讀完就能照團隊規則工作。

### 需要的工具

| 工具 | 用途 | 確認方式 |
| --- | --- | --- |
| Python 3.10 以上 | 執行程式與測試 | `python --version` |
| Git | 抓程式碼、commit、push | `git --version` |
| GitHub CLI `gh`（選用） | 看團隊看板 `scripts/board.py` | `gh --version` |

- Windows 上如果輸入 `python` 會跳出 Microsoft Store，可以改用 `py`，例如 `py -m pytest`。
- 產生 TLS 憑證需要 `openssl`。Windows 上 Git for Windows 有附一個，`scripts/gen_cert.py` 會自動找到，在 cmd、PowerShell、Git Bash 都能用。

### 把 repo 抓到自己電腦

在想放專案的地方（例如「文件」資料夾）開終端機：

```
git clone https://github.com/anitaaa17/icn26-final.git
cd icn26-final
```

之後 README 和 `docs/` 裡的指令，都是在這個 `icn26-final` 資料夾裡執行。

第一次可以順便做這兩件事：

```
python -m pip install pytest                 # 安裝測試工具
git config commit.template .gitmessage       # commit 時自動帶出格式提示
```

### 確認環境正常

```
python -m pytest -q
```

最後一行顯示 `passed`，就代表 Python 和程式碼都沒問題。

如果要試試連線，可以照上面「怎麼跑」的步驟，開兩個終端機跑 echo 範例。

### 找可以做的事

- **看有哪些 story**：[還沒人認領的 story](../../issues?q=is%3Aopen+label%3Astory+no%3Aassignee)。每張都有目標、驗收條件和依賴，「需要先完成」寫「無」的可以直接開始。
- **看大家的進度**：
  - [團隊看板](https://github.com/users/anitaaa17/projects/2)：網頁上直接看，每張卡在哪一欄（待辦／進行中／待 review／完成）、誰認領。
  - `python scripts/board.py`：在終端機看每張卡被認領多久、哪張超過 24 小時沒動、哪張還在等前置。
- **認領**：在 issue 右邊的 Assignees 按「Assign yourself」，再到團隊看板把那張卡拖到「進行中」。想放掉的話，按齒輪取消勾選，卡拖回「待辦」。
- **開工到開 PR**：branch 命名、commit 格式和 PR 範本，都寫在 [`docs/PROCESS.md`](docs/PROCESS.md) 的「一張 story 怎麼做完」。

### 幫忙 review

review 不用寫程式，也是很實在的貢獻。每個 PR 都要有作者以外的人 approve 才能 merge。

1. 到 [Pull requests](../../pulls) 挑一個 PR，讀「做了什麼」和「怎麼驗證」。
2. 把那個 branch 抓到自己電腦上跑跑看（branch 名稱在 PR 標題下方）：
   ```
   git fetch
   git switch <branch 名稱>
   python -m pytest -q
   ```
   再照 PR 的「怎麼驗證」操作一次。
3. 回到 PR 的 **Files changed** 分頁，按右上角 **Review changes**：
   - 跑過沒問題：選 **Approve**。
   - 有地方要改：選 **Request changes**，寫清楚改什麼。
   - 只是小建議：留言時開頭加 `nit:`，不會擋住 merge。
4. 看完之後，可以用 `git switch main` 切回主線。

### 有問題的話

- 跟某張 story 有關的問題，可以直接在那張 issue 底下留言，之後回頭找得到。
- 指令跑不起來，可以把終端機的錯誤訊息整段貼到群組。

## 資料夾

| 路徑 | 內容 |
| --- | --- |
| `AGENTS.md` | 給 AI agent 讀的專案說明 |
| `src/` | 程式碼 |
| `tests/` | 自動測試（`python -m pytest`） |
| `scripts/board.py` | 團隊看板：誰在做哪張 story、認領多久（`python scripts/board.py`） |
| `docs/PROCESS.md` | 團隊流程 |
| `docs/PROTOCOL.md` | 應用層協定規格 |
