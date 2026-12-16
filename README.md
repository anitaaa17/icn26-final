# 計算機網路概論 期末專題

Introduction to Computer Networks（2026 秋），socket programming 期末專題。

> 題目與分工確定後更新這一段。

## 怎麼跑

> MVP 完成後補上：安裝、啟動 server、啟動 client 的指令。

需要 Python 3.10 以上。

## 開始參與

以下是參與這個專案的一種方式，可以照自己習慣調整。流程規則的完整版在 [`docs/PROCESS.md`](docs/PROCESS.md)。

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
- **看大家的進度**：執行 `python scripts/board.py`，可以看到誰在做哪張、哪幾張可以拿、哪幾張還在等前置。
- **認領**：在 issue 右邊的 Assignees 按「Assign yourself」。想放掉的話，按齒輪取消勾選就好。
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
| `src/` | 程式碼 |
| `tests/` | 自動測試（`python -m pytest`） |
| `docs/PROCESS.md` | 團隊流程 |
| `docs/PROTOCOL.md` | 應用層協定規格 |
| `docs/report/` | 期末報告與簡報 |
