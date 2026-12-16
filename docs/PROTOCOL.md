# 應用層協定規格

> 初稿 v2（2026/12/16）：7×7 盤面、5 艘船、不可相鄰。需求來源見 [`REQUIREMENTS.md`](REQUIREMENTS.md)。
> 之後任何改到訊息格式的 PR，都要同時更新這份文件。

## 1. 傳輸層

- TCP，外層包 TLS（Python `ssl`）。`--no-tls` 只用於 demo 對比。
- TCP 是位元組串流，沒有訊息邊界，所以每則訊息都加長度前綴：

```
+---------------------------+------------------------------+
| 長度 N（4 bytes，big-endian）| N bytes 的 UTF-8 JSON 物件      |
+---------------------------+------------------------------+
```

- N 上限 65536（64 KB）。超過、JSON 解析失敗、或缺少 `type` 欄位，就中斷連線。
- 一次 `recv()` 可能只收到半則訊息，也可能一次收到好幾則，接收端要累積到收滿 N bytes 才處理。

## 2. 訊息總覽

每則訊息都是 JSON 物件，一定有 `type` 欄位。

### 2.1 Client ↔ Server（大廳）

| 方向 | `type` | 欄位 | 說明 |
| --- | --- | --- | --- |
| C→S | `HELLO` | `name`（1–16 字）, `version`（目前為 `1`） | 連線後第一則訊息 |
| S→C | `WELCOME` | `player_id` | |
| S→C | `MATCHED` | `match_id`, `seat`（0 或 1）, `opponent` | 配對成功；`seat 0` 先攻 |
| C→S | `RELAY` | `body`（遊戲訊息物件） | 請 server 轉給同一局的對手 |
| S→C | `RELAY` | `body` | 對手送來的遊戲訊息，server 不修改 |
| S→C | `OPPONENT_LEFT` | `reason`（`disconnect`） | 對手斷線 |
| 雙向 | `PING` | `t`（送出時間，毫秒） | 每 10 秒一次 |
| 雙向 | `PONG` | `t`（原樣送回） | 收到 PING 後立刻回覆；30 秒沒收到任何訊息就視為斷線 |
| S→C | `ERROR` | `code`, `message` | 例如版本不符、尚未配對就送 RELAY |

### 2.2 Client ↔ Client（遊戲訊息，放在 `RELAY.body` 裡）

每則遊戲訊息都有 `seq`：從 0 開始，**由雙方共用**的遞增序號。下一則訊息（不論誰送）的 `seq` 都是上一則加 1。

| `type` | 誰送 | 欄位 | 說明 |
| --- | --- | --- | --- |
| `READY` | 雙方 | `seq`, `rules`, `commits`（49 個 hex 字串） | 擺船完成，送出每一格的承諾 |
| `FIRE` | 攻擊方 | `seq`, `cell`（0–48） | 開火 |
| `REPLY` | 防守方 | `seq`, `cell`, `value`（0–5）, `nonce`（32 字元 hex） | 公開被打的那一格 |
| `REVEAL_ALL` | 雙方 | `seq`, `values`（49 個整數）, `nonces`（49 個 hex） | 勝負已分後公開整個盤面 |
| `FORFEIT` | 任一方 | `seq`, `reason`（`quit` / `timeout` / `cheat`）, `detail` | 認輸，或宣告對方逾時、作弊 |

- `READY` 的順序不限，雙方都送出後 `seq` 才繼續往下算；兩則 `READY` 固定使用 `seq` 0（seat 0）和 1（seat 1）。
- `rules` 是規則版本字串（目前為 `bs-7x7-v2`），雙方不一致就中止對局。

## 3. 承諾與驗證

這裡的 commit／reveal 是密碼學的 commitment scheme（承諾方案），和 git commit 無關。它要同時做到 hiding（看承諾值猜不出內容）和 binding（送出後不能改口），說明見 `REQUIREMENTS.md` 第 2 節。

### 3.1 產生承諾（擺船後）

對每一格 `i`（0–48，列優先：`A1`=0、`B1`=1 … `G1`=6、`A2`=7 … `G7`=48）：

```
value_i  = 0（水域）或 1–5（船編號）
nonce_i  = 16 bytes 隨機值（secrets.token_bytes），以 hex 表示
commit_i = SHA256( f"{match_id}|{seat}|{i}|{value_i}|{nonce_i}" ).hexdigest()
```

- 每一格都要有**獨立的亂數**。如果不加亂數，每格只有 6 種可能，對手直接窮舉雜湊就知道船在哪。
- 雜湊內容包含 `match_id` 和 `seat`，避免把別局或對方的承諾拿來重用。

### 3.2 每一槍的驗證（攻擊方）

收到 `REPLY` 時，攻擊方依序檢查，任何一項失敗都判防守方作弊：

1. `cell` 等於自己剛剛開火的格子
2. `SHA256(f"{match_id}|{對方 seat}|{cell}|{value}|{nonce}")` 等於對方 `READY` 裡的 `commits[cell]`
3. `value` 在 0–5 之間
4. 同一個船編號被打中的次數不超過該船的長度

### 3.3 結束時的驗證（雙方）

勝負已分（某一方的 15 格都被打中）後，雙方各送一次 `REVEAL_ALL`，接收方檢查：

1. 49 格全部對得上承諾
2. 先前 `REPLY` 公開過的格子，內容與 `REVEAL_ALL` 一致
3. 船隊合法：編號 1–5 各自剛好 5、4、3、2、1 格，排成水平或垂直的一直線、互不重疊，且任兩艘船不相鄰（含斜角）

失敗就把結果改判為違規方輸。

## 4. 狀態機

### 4.1 Client

```
CONNECTING ──WELCOME──▶ WAITING ──MATCHED──▶ PLACING ──送出 READY──▶ WAIT_READY
                                                                        │ 收到對方 READY
                                                                        ▼
                        ┌──────────────── MY_TURN ◀──── REPLY 是船 ─────┤
                        │  送出 FIRE                                     │
                        ▼                                               │
                   WAIT_REPLY ──REPLY 是水域──▶ THEIR_TURN ──收到 FIRE──▶ 送出 REPLY
                        │                          ▲                     │
                        │                          └──── 打到船（對方再射）─┘
                        ▼                                    
             任一方 15 格全中 ──▶ REVEALING ──雙方 REVEAL_ALL 驗證完──▶ GAME_OVER
```

任何狀態收到 `OPPONENT_LEFT`、`FORFEIT`，或驗證失敗、逾時，都直接進入 `GAME_OVER`。

### 4.2 Server（每個連線）

```
WAIT_HELLO ──HELLO──▶ IN_QUEUE ──配對成功──▶ IN_MATCH ──斷線或對局結束──▶ CLOSED
```

## 5. 範例：一槍打中後再射一槍

```
A（seat 0）                      Server                     B（seat 1）
  │ RELAY{FIRE seq=2 cell=19}  ──▶ │ ──▶                          │
  │                         ◀──    │ ◀── RELAY{REPLY seq=3 cell=19 value=2 nonce=…}
  │ 驗證 commit_B[19] ✓，打中 2 號船，A 再射                           │
  │ RELAY{FIRE seq=4 cell=20}  ──▶ │ ──▶                          │
  │                         ◀──    │ ◀── RELAY{REPLY seq=5 cell=20 value=0 nonce=…}
  │ 驗證 ✓，水域，換 B 開火                                           │
```

## 6. 逾時

| 階段 | 時限 | 由誰判定 |
| --- | --- | --- |
| 擺船到收到對方 `READY` | 120 秒 | 等待中的一方 |
| 等待對方 `FIRE` 或 `REPLY` | 30 秒 | 等待中的一方 |
| 沒收到任何訊息（含 PING） | 30 秒 | Server 與 client 都會判斷，視為斷線 |

判定逾時的一方送出 `FORFEIT{reason: "timeout"}`，宣告自己獲勝並結束對局。
