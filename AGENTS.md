# 給 AI agent 的專案說明

> 這份文件是寫給 AI coding agent（Claude Code、Codex、Cursor、Copilot 等）讀的。
> 組員可以把這份檔案直接餵給自己的 agent，讓它快速理解專案、照團隊規則工作。
> 人類組員請看 [`README.md`](README.md) 和 [`docs/PROCESS.md`](docs/PROCESS.md)。

## 1. 這個專案在做什麼

計算機網路概論（2026 秋）的 socket programming 期末專題：**兩人連線對戰的海戰棋（Battleship）**，有以下特點：

- **連線加密**：用 TCP 加上 TLS（自簽憑證，client 釘選 server 憑證），另外有 `--no-tls` 選項，給 Wireshark 對比 demo 用。
- **Server 只負責配對和轉發**：它不懂遊戲內容，也不判斷勝負。
- **Client 互相驗證**：用每格的 commitment scheme（承諾方案），讓對手沒辦法謊報有沒有打中，也不能偷偷移動船。
  - 這裡的 commit／reveal 是密碼學名詞，跟 git commit 無關。
- **規則**：7×7 盤面；5 艘船，長度分別是 5、4、3、2、1；船不可相鄰，斜角相碰也不行；打中可以再射一次；先把對方 15 格船全部打中的人獲勝。

期限：

| 日期 | 事項 |
| --- | --- |
| 12/21（一） | 功能凍結 |
| 12/22（二） | 打 tag `v1.0-final` |
| 12/23（三） | 口頭報告 |

## 2. 先讀哪些文件

| 文件 | 內容 | 什麼時候讀 |
| --- | --- | --- |
| `docs/REQUIREMENTS.md` | 需求。第 3 節是遊戲玩法，第 4 節是規則（G-x），第 5 節是功能需求（L/P/S/E/U/M-x） | 做任何 story 前 |
| `docs/PROTOCOL.md` | 封包格式、訊息欄位、承諾的計算方式、狀態機、逾時 | 碰到連線或訊息時 |
| `docs/PROCESS.md` | branch、commit、PR、merge 規則 | 開 branch 和 PR 前 |
| GitHub Issues（label `story`） | 每張 story 的目標、驗收條件、建議檔案、依賴 | 開工前讀自己那張 |

story 裡寫的需求編號（例如 `S-2`、`U-1b`），對應的就是 `REQUIREMENTS.md` 裡的條目。

如果 `main` 上還沒有 `docs/REQUIREMENTS.md`，代表需求的 PR 還沒 merge，可以先從那個 branch 讀：

```
git fetch
git show origin/docs/1-battleship-requirements:docs/REQUIREMENTS.md
git show origin/docs/1-battleship-requirements:docs/PROTOCOL.md
```

## 3. 查目前的進度

這份文件不寫進度，因為很快就會過時。請用以下指令查：

```
gh issue list --label story --state open     # 所有還沒完成的 story
gh issue view <編號>                          # 某張 story 的內容
gh pr list                                   # 正在 review 的 PR
python scripts/board.py                      # 團隊看板：誰在做哪張、哪張可以拿、哪張在等前置
```

`scripts/board.py` 需要先安裝並登入 GitHub CLI（`gh auth login`）。

網頁版看板在 https://github.com/users/anitaaa17/projects/2，有四欄：待辦、進行中、待 review、完成。卡片移到「進行中」要人類組員手動拖，其他三欄會自動移。

## 4. 架構與模組

```mermaid
flowchart LR
  A["client A"] <-- "TLS" --> S["server<br>大廳：配對、轉發 RELAY"]
  S <-- "TLS" --> B["client B"]
```

遊戲訊息放在 `RELAY.body` 裡，由 server 原封不動轉給對手。server 不解讀、也不修改訊息內容。

| 檔案 | 負責 | Story |
| --- | --- | --- |
| `src/netproto.py` | 封包切割（4 bytes 長度＋JSON，最多 64 KB）、TLS 連線 | S01 |
| `src/echo_demo.py` | 最小的 TLS echo 範例 | S01 |
| `scripts/gen_cert.py` | 產生自簽憑證到 `certs/` | S01 |
| `src/server.py` | 大廳：HELLO、配對、RELAY 轉發、PING | S02 |
| `src/rules.py`、`src/config.py` | 規則引擎：擺船合法性、開火結果、勝負；規則數值和逾時秒數集中放在 `config.py` | S03 |
| `src/commitment.py` | 每格承諾的產生與驗證 | S04 |
| `src/ui_terminal.py` | 終端機盤面介面 | S05 |
| `src/client.py` | 把上面的模組串起來，連線打完一局（MVP） | S06 |

S07 以後的 story（逾時與斷線、作弊示範、Bot 與壓力測試、tkinter 介面、再來一局）都建立在 S06 之上，細節看各張 issue。

寫程式時的原則：

- **收發訊息一律用** `netproto.send_msg` / `netproto.recv_msg`，不要自己呼叫 `sock.send` / `sock.recv`。
- **Server 不可以解讀遊戲內容**：遊戲邏輯和驗證都在 client。
- **規則和逾時的數字不要寫死**：從 `src/config.py` 讀。
- **協定有任何變動**：都要在同一個 PR 更新 `docs/PROTOCOL.md`。

## 5. 技術限制

- **Python 3.10 以上，只用標準函式庫**：`socket`、`ssl`、`hashlib`、`json`、`threading`、`secrets` 等。不要加第三方套件，例外只有兩個：
  - 測試用的 `pytest`。
  - 選做 GUI（S11）可以**選用** `Pillow` 處理圖片，但沒裝 Pillow 時也必須能正常執行（例如退回色塊）。網路、規則、承諾等核心程式不可以依賴它。
- **測試**：用 `python -m pytest`，測試檔放在 `tests/test_*.py`。`tests/conftest.py` 已經把 `src/` 加進 import 路徑，所以測試裡可以直接 `import netproto`。
- **TLS 測試要有 openssl**：`scripts/gen_cert.py` 會自動找 Git for Windows 附的 openssl。
- **Windows**：如果輸入 `python` 會跳出 Microsoft Store，改用 `py`，例如 `py -m pytest -q`。
- **不要 commit 私鑰或憑證**：`certs/`、`*.key`、`*.pem` 都已經在 `.gitignore` 裡。

常用指令：

```
python -m pytest -q                       # 跑全部測試
python scripts/gen_cert.py                # 產生憑證（第一次）
python src/echo_demo.py server            # TLS echo server
python src/echo_demo.py client 你好        # 另一個終端機
```

## 6. 工作流程（agent 必須遵守）

完整規則在 `docs/PROCESS.md`，以下是重點：

1. **認領**：由人類組員在 issue 上按「Assign yourself」。agent 不要自己認領或取消認領。每人同時最多 1 張。
2. **Branch**：從最新的 `main` 開，命名為 `<type>/<issue 編號>-<英文小寫用-連接>`，例如 `feat/5-rules-engine`。
   - type 可以是 `feat` `fix` `docs` `refactor` `test` `chore` `build`。
   - **不要直接 commit 或 push 到 `main`**，`main` 有 branch protection。
3. **Commit**：格式是 `<type>(<scope>): <英文祈使句 subject>`。commit subject 一律用英文；PR 標題不受這條限制，可以寫中文（見第 7 節）。
   - subject 72 字元內，句尾不加句號。
   - 用 AI 協助的 commit，最後一行加上 `Co-Authored-By: <模型名稱> <noreply@anthropic.com>`（非 Anthropic 的工具用 `Assisted-by: <工具>`）。
   - CI 會用 regex 檢查 commit 格式。
4. **PR**：
   - 用 `.github/pull_request_template.md` 的範本，第一行寫 `Closes #<issue 編號>`。
   - 「怎麼驗證」要附上實際的指令和輸出。
   - 「給報告用」要寫設計理由、遇到的問題、量測數據，沒有就寫「無」。
5. **驗收清單的寫法**：
   - 不適用的項目，在後面寫 `→ 不適用：<一句原因>`，例如 `→ 不適用：沒有改到協定`。
   - 適用的項目不加任何說明。
   - **不要替人類打勾**：先列出測試步驟，讓組員自己跑過、確認後再勾。
6. **Merge**：要有作者以外的一位組員 Approve，CI（`process-check`、`review-check`、`tests`）全綠，跟 `main` 沒有衝突。
   - 用 merge commit，不要 squash，因為評分會看每個人的 commit 紀錄。
   - merge 由作者按，**agent 不要自己 merge**。

## 7. 寫作慣例

- **語言**：文件、issue、PR 描述、程式註解用**繁體中文**。commit subject、程式識別字用**英文**。PR 標題沿用 `<type>(<scope>): ` 開頭，後面可以寫中文，例如 `docs(repo): README 開始使用說明與 AGENTS.md`。
- **檔案格式**：換行是 LF（`.gitattributes` 已設定），編碼是 UTF-8。
- **大改動先問人**：要改遊戲規則、協定格式、或 story 的範圍時，先跟組員確認，不要自己決定。這些是全組共同的約定。
