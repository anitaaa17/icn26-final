# 團隊流程

這份是 repo 裡唯一的流程說明。規則有疑問或想改，開 Issue 討論，同意後改這份文件。

## 時程

| 日期 | 事項 |
| --- | --- |
| 12/17（四） | 可以平行開工的 story（S01、S03、S04、S05）各自完成 |
| 12/19（六） | MVP：兩台電腦透過 server 打完一局（S06 merge） |
| 12/20（日） | 逾時、斷線、作弊判輸與作弊示範 |
| 12/21（一） | 功能凍結，只修 bug；全組整合與排練 |
| 12/22（二） | 報告定稿、打 tag `v1.0-final` |
| 12/23（三） | 口頭報告＋繳交期末報告 |

## 工作單位：story

所有工作都拆成 story，一張 story 是**做完就能跑、能 demo 的一小塊**，大小以半天到一天為準。太大就拆。

- 每張 story 是一個 GitHub Issue，用 **Story** 範本開，標題 `S<兩位數編號> <名稱>`，例如 `S03 擺船`。
- **順序看編號**，數字小的先做。要插隊或改順序，在群組說一聲再改標題編號。
- 每張 story 必須有**驗收條件**（勾選清單）。驗收條件寫不出來，就是還沒想清楚，先不要開工。

### Backlog 在 GitHub 上的樣子

| 狀態 | 樣子 |
| --- | --- |
| 可以拿 | open、label `story`、沒有 assignee |
| 進行中 | open、assignee 是你 |
| 待 review | 有對應的 open PR |
| 卡住 | label `blocked`，並在 issue 留言卡在哪 |
| 完成 | closed（PR merge 時由 `Closes #N` 自動關閉） |
| 雜事（不是 story） | label `chore`，例如改設定、整理文件，不用認領 |

### 看板

想知道誰在做哪張、認領多久、哪張可以拿，執行：

```
python scripts/board.py
```

需要先安裝並登入 GitHub CLI（`gh auth login`）。輸出是純文字，可以直接貼到群組。

- **進行中**：認領人、認領多久、最後一次 commit 是多久前、PR 狀態；超過 24 小時沒有新 commit 也沒開 PR 會標 ⚠
- **可以拿**：沒人認領、前置 story 都完成的卡
- **等前置完成**：還在等哪幾張 story
- **每人手上**：同時拿超過 1 張會標 ⚠

## 一張 story 怎麼做完

```mermaid
flowchart LR
  A["認領<br>assign 給自己"] --> B["開 branch<br>feat/&lt;issue&gt;-&lt;name&gt;"] --> C["開發＋自己測過"] --> D["開 PR<br>用 PR 範本"] --> E["另一位組員 review<br>CI 綠燈"] --> F["merge<br>issue 自動關閉"]
  F -- 拿下一張 --> A
```

1. **認領**：在 issue 右側 Assignees 選自己。**同一時間每人最多 1 張**進行中，做完再拿下一張。
2. **開 branch**：從最新的 `main` 開。
   ```
   git switch main
   git pull
   git switch -c feat/12-place-ships
   ```
3. **開發**：每天至少 push 一次，別人才看得到進度。
4. **開 PR**：見下方「PR 規則」。
5. **merge 後**：回到第 1 步拿下一張。

### 做不下去怎麼辦

不要抱著卡不動。在 issue 留言寫原因，把進度 push 上去，再取消 assign，卡就回到「可以拿」，別人可以從你的 branch 接著做。

- 認領後 **24 小時**沒有任何 push，視為停住，任何人都可以在群組問一聲後接手。
- 前置的 story 還沒好：加 `blocked` label，先去拿別張或幫忙 review。

## Branch 命名

```
<type>/<issue 編號>-<英文小寫、用 - 連接>
```

| type | 用途 | 例子 |
| --- | --- | --- |
| `feat/` | 新功能（story） | `feat/5-turn-based-firing` |
| `fix/` | 修 bug | `fix/14-crash-on-disconnect` |
| `docs/` | repo 裡的文件（需求、協定、流程） | `docs/1-battleship-requirements` |
| `chore/` | 設定、雜事 | `chore/2-ci-setup` |
| `test/`、`refactor/` | 補測試、重構 | `test/9-bot-client` |

**不要直接 commit 或 push 到 `main`**。`main` 永遠要是能跑的版本。

## Commit 格式

```
<type>(<scope>): <subject>
```

- type：`feat` `fix` `docs` `refactor` `test` `chore` `build`
- scope（選填）：`server` `client` `protocol` `game` `ui` `report` `repo` 等
- subject：英文祈使句、第一行 72 字元內、句尾不加句號
- 例：`feat(server): pair two waiting clients into a game`
- 有用 AI 協助的 commit，在最後一行加 `Co-Authored-By: <模型> <noreply@anthropic.com>`（其他工具用 `Assisted-by: <工具>`）。

設定 commit 範本（只要做一次）：

```
git config commit.template .gitmessage
```

## PR 規則：什麼時候可以 merge

開 PR 時用 PR 範本（自動帶入），內文第一行寫 `Closes #<story 的 issue 編號>`。

**以下全部滿足才能 merge：**

1. **Story 的驗收條件全部達成**，PR 裡附上證據：終端機輸出或截圖，能說明「怎麼跑、看到什麼」。
2. **至少一位作者以外的組員 Approve**。reviewer 要實際把 branch 拉下來跑過，不是只看 diff。
3. **CI 綠燈**（`process-check`，以及之後有測試時的 `tests`）。紅燈不要 merge。
4. 跟 `main` 沒有衝突。有衝突由作者自己解：`git merge main`，解完 push。
5. 如果改到協定（`docs/PROTOCOL.md` 或訊息格式），PR 必須同時更新 `docs/PROTOCOL.md`。

merge 方式：**Create a merge commit**，不要 squash，保留每個人的 commit 紀錄（評分看成員貢獻）。merge 由**作者**按，merge 完刪掉 branch。

### Review 的規則

- 被指定 review 時，**24 小時內**回覆：Approve、Request changes，或留言說沒空，讓作者找別人。
- 超過 24 小時沒人理，作者在群組 tag 一位組員指定 review。
- Request changes 要寫清楚改什麼、為什麼；只是個人偏好的建議，標 `nit:`，不擋 merge。
- 鼓勵輪流 review：每個人都要能解釋整個系統，老師會現場要求改程式碼。

## 完成的定義（Definition of Done）

一張 story 要全部滿足才算完成：

- [ ] 驗收條件全部打勾
- [ ] 在乾淨環境照 README 的步驟跑得起來
- [ ] 協定有變動的話，`docs/PROTOCOL.md` 已更新
- [ ] 邏輯類（遊戲規則、封包解析）有自動測試；連線類附執行輸出
- [ ] PR 經作者以外的一位組員 Approve，CI 綠燈，已 merge
- [ ] 報告要用到的內容（設計理由、圖、量測數據）已記在 PR 描述，方便最後整理進報告

## 報告與口頭報告

- 報告與簡報**不放在 GitHub**，在 repo 外共同撰寫；量測圖表等素材也放在報告那邊。
- 寫報告的素材從各 PR 的「給報告用」欄位整理，所以開 PR 時請確實填寫。
- 每人負責自己做過的 story 對應的段落，作者自己寫最清楚。
- 每個人都要能解釋整體協定。
- 口頭報告總共 **5 分鐘**，只挑特色講（每格承諾、作弊當場抓到、TLS 前後對比），流程見 `REQUIREMENTS.md` 第 9 節；其他細節放書面報告。
