# 計算機網路概論 期末專題

Introduction to Computer Networks（2026 秋），socket programming 期末專題。

雙人連線海戰棋：透過 TLS 傳輸及逐格密碼學承諾，讓兩位玩家驗證每一槍的結果。

## 怎麼跑

### 環境需求

- Python 3.10 以上（遊戲本身只使用 Python 標準函式庫）
- OpenSSL（產生 TLS 憑證用）
- Git 或 GitHub Desktop

Windows 可安裝 Git for Windows，或使用 Ubuntu / WSL。
以下指令以專案根目錄為執行位置；Ubuntu / WSL 若沒有 `python` 指令，請改用 `python3`。

### 1. 下載專案

使用 GitHub Desktop 的 File → Clone repository，選擇本專案並下載至本機，
再用 VS Code 開啟專案資料夾。

也可以使用 Git：

```bash
git clone https://github.com/anitaaa17/icn26-final.git
cd icn26-final
```

### 2. 產生 TLS 憑證

第一次執行時，先產生 Server 的自簽憑證：

```bash
python scripts/gen_cert.py
```

憑證為 `certs/server.crt`，私鑰為 `certs/server.key`。
`certs/` 不會被 commit；私鑰不可分享或提交至 GitHub。

### 3. 啟動 Server

在終端機 1 執行：

```bash
python src/server.py --host 127.0.0.1 --port 5555
```

保持 Server 執行，再開啟另外兩個終端機啟動 Client。

> 以下完整遊戲的執行步驟以 S02、S05、S06 整合完成後的專案結構為準。

### 4. 啟動兩位玩家

終端機 2：

```bash
python src/client.py --name Alice
```

終端機 3：

```bash
python src/client.py --name Bob
```

- 配對成功後，雙方依照畫面指示擺船。輸入 R 可隨機擺船，也可使用 A1 H（橫放）、G1 V（直放）等格式手動擺船。
- 雙方擺船完成並交換 READY 承諾後，seat 0 先開火。
- 開火時輸入座標，例如 C5。命中後可以繼續開火，未命中則交換回合。
- 每一槍都會驗證對手回覆的內容與承諾是否一致。
- 擊沉對方全部五艘船後，雙方公開完整盤面（REVEAL_ALL），驗證 49 格承諾與船隊合法性，再顯示遊戲結果。

### 5. 協定除錯模式

加上 `--verbose` 可以印出收發的協定訊息：

```bash
python src/client.py --name Alice --verbose
```

### 6. 不同電腦連線

Server 使用：

```bash
python src/server.py --host 0.0.0.0 --port 5555
```

將 Server 的 `certs/server.crt` 複製到 Client 電腦的相同相對路徑
（只分享憑證，不分享私鑰），並指定 Server 的區域網路 IP：

```bash
python src/client.py --name Alice --host SERVER_IP --port 5555
```

將 SERVER_IP 替換為實際 IP，兩位玩家使用不同名稱。
請確認兩台電腦網路互通，且 Server 的防火牆允許此連線。

### 7. 執行自動測試

安裝測試工具（建議在 Python 虛擬環境中操作）：

```bash
python -m pip install pytest
python -m pytest -v
```

自動測試包含封包與 TLS、規則引擎、承諾以及 Client 對局流程。

### 8. TLS Echo 測試（選用）

若只想確認 TLS 連線是否正常，可在兩個終端機分別執行：

```bash
python src/echo_demo.py server
```

```bash
python src/echo_demo.py client 你好
```

## 開始參與

1. 讀 [`docs/PROCESS.md`](docs/PROCESS.md)：story 怎麼認領、branch 怎麼命名、PR 什麼時候可以 merge。
2. clone 之後設定 commit 範本（只要做一次）：
   ```
   git config commit.template .gitmessage
   ```
3. 到 [Issues](../../issues?q=is%3Aopen+label%3Astory+no%3Aassignee) 拿編號最小、沒人認領的 story。

## 資料夾

| 路徑 | 內容 |
| --- | --- |
| `src/` | 程式碼 |
| `tests/` | 自動測試（`python -m pytest`） |
| `docs/PROCESS.md` | 團隊流程 |
| `docs/PROTOCOL.md` | 應用層協定規格 |
| `docs/report/` | 期末報告與簡報 |

## 作弊示範（S08）

1. 第一次先產生憑證：`python scripts/gen_cert.py`
2. 開三個終端機，依序執行：
   - `python src/server.py`
   - `python src/client.py --name A`
   - `python src/client.py --name B --cheat`
3. 雙方擺船（按 `R` 隨機），輪到 A 時打中 B 任一艘船。
4. A 顯示「第 N 槍 …：回覆與承諾不符，判對手作弊」，對局結束。

![A 抓到 B 作弊](docs/images/s08-cheat.jpg)
