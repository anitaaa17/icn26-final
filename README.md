# 計算機網路概論 期末專題

Introduction to Computer Networks（2026 秋），socket programming 期末專題。

> 題目與分工確定後更新這一段。

## 怎麼跑

> MVP 完成後補上：安裝、啟動 server、啟動 client 的指令。

需要 Python 3.10 以上，以及 `openssl` 指令（產生憑證用；Windows 裝 Git for Windows 就有）。

第一次先產生 server 的自簽憑證（`certs/` 不會被 commit）：

```
python scripts/gen_cert.py
```

確認 TLS 連線正常（兩個終端機）：

```
python src/echo_demo.py server
python src/echo_demo.py client 你好
```

client 用 `certs/server.crt` 驗證 server。在不同電腦上 demo 時，把 `server.crt`（不是 `.key`）複製到 client 那台。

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
| `scripts/board.py` | 團隊看板：誰在做哪張 story、認領多久（`python scripts/board.py`） |
| `docs/PROCESS.md` | 團隊流程 |
| `docs/PROTOCOL.md` | 應用層協定規格 |
