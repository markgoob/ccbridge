# ccbridge 協定 v2（讀寫通道）

2026-09-19 起的讀寫通道。起因是 2026-09-18 的事故：一個請求在 `load()` 途中出現執行期錯誤，`load()` 的檔案 port 要等垃圾回收才關，ccbridge.il v1 當下刪不掉 `req.il`，於是依設計停止輪詢；之後每個請求都逾時，診斷還說成「ccbridge.il 沒有載入」。

v2 的做法可以歸成四點：

- 請求包裝自己帶 `errset`，執行期錯誤不再中斷 `load()`；只改 Python 就對 v1 生效。
- SKILL 先把 `req.il` 改名取得（claim），再 `load()`。刪不掉的檔案已經不叫 `req.il`，不可能被再執行一次，所以清理失敗不再需要停止輪詢。
- client 以原子方式寫入，並用 `client.lock` 互斥。
- 逾時時先撤回自己的請求，再給出四種判定之一，診斷只陳述磁碟與 heartbeat 上的事實。

## 檔案

全部在 IO 目錄 `%USERPROFILE%\.ccbridge\<電腦名>`（2026-12-23 以前是 `C:\SPB_Data\ccbridge`，升級方式見 [deploy.md](deploy.md)）。檔名沿用 v1，新增的都是附加的。

| 檔案 | 寫入者 | 內容 |
|---|---|---|
| `req.il` | client | 等待執行的請求。v2 client 一律先寫 `req-<pid>-<seq>.tmp`，再以 `os.replace` 換上 |
| `run-<session>-<n>.il` | SKILL | 取得後的請求。`<session>` 是 ccbridge.il 第一次載入時的 `stringToTime(getCurrentTime())`，`<n>` 是 session 內的計數，兩者都只有數字 |
| `run-<session>-<n>.out` | SKILL | 這個請求的輸出擷取，取代 v1 共用的 `out.tmp` |
| `resp.txt`、`resp.done` | SKILL | 回應與完成標記，寫入順序不變（先內容，後標記）。`resp.done` 的內容是 seq 加換行 |
| `poller.state` | SKILL | 輪詢器狀態，檔案修改時間就是 heartbeat |
| `owner.lock` | SKILL | 擁有者的憑據，內容是 `<session>-<n>`。擁有者一直開著它，別的 Allegro 刪不掉也換不掉 |
| `own-<session>-<n>\`、`owner-<session>-<n>.tmp` | SKILL | 取得擁有權途中的暫存，正常情況下馬上刪掉 |
| `client.lock` | client | client 之間的互斥鎖，永不刪除 |
| `client.state.json` | client | client 端的註記，目前只有 `v1_stop` |
| `seq.counter` | client | 計數器，只在持有 `client.lock` 時前進 |
| `enable` | 使用者 | 載入時自動武裝的每台開關，與 v1 相同 |

## 請求

```
ccBridgeSeq = "<seq>"
or( errset( setq( ccBridgeRaw progn(
<使用者的程式碼>
)) t) setq( ccBridgeRaw 'ccBridgeReqError))
```

- 第 1 行仍是 seq，使用者程式碼仍從第 3 行開始，所以錯誤訊息裡的第 N 行仍對應使用者的第 N-2 行。
- seq 的格式是 `<counter>-<8 位小寫 hex>`，例如 `160-3fa9c2d1`。後半是隨機數，兩個 client 拿到同一個計數也不會撞號。
- 使用者程式碼出錯時，內層 `errset` 把訊息印到擷取檔，值變成哨兵 `ccBridgeReqError`，`load()` 照常讀到檔尾。client 把 `ok` 加哨兵改成狀態 `error`、結果「see OUTPUT section」。
- `wrap(code, seq, legacy=True)` 產生 v1 的包裝，逐位元組相同，只給相容性測試用。
- 指定了 `design` 時，第 2 行是檢查，而且那一行只有檢查；包裝的開頭移到第 3 行，接著使用者程式碼的第一行。使用者程式碼的行號對應不變，只有第一行出錯時的欄位數字會往右移。檢查比對 `axlGetDrawingName()` 的檔名（`design` 含路徑時比完整路徑），不分大小寫；不同就以 `error()` 中止 `load()`，訊息帶有這次的 seq 與實際開著的設計，client 據此回 `NOT RUN`。檢查必須獨佔一行，因為 17.4 的 `load()` 會先讀完同一行開頭的所有運算式才開始執行：檢查與使用者程式碼的開頭同一行時，程式碼裡的 `#.`（讀取階段就執行的語法）會在檢查之前執行（實測）。也不能改成把使用者程式碼包在條件式裡：讀取器遇到換頁字元會提早結束註解，註解以反斜線結尾時會延續到下一行（都是實測），程式碼可以藉此補上右括號、跑到條件式之外。`design` 只收可列印的 ASCII、不收 `"`，不合格回 `NOT SENT`，`check=False` 也不能略過。檢查之後才執行的工作（`axlShellPost` 排進去的命令）不受保護。

## 回應

```
CCBRIDGE/1
seq: <seq>
status: ok|error
bridge: 2
claim: <session>-<n>
capture: yes|no
---OUTPUT---
...
---RESULT---
...
---END---
```

`bridge`、`claim`、`capture` 三行是 v2 新增的，舊版 `parse_response` 會忽略它們。client 只在三件事都成立時才讀取回應：`resp.done` 的內容正好是自己的完整 seq、`resp.txt` 含 `---END---`、`resp.txt` 的 `seq:` 也正好是自己的 seq。seq 不符的 `resp.done` 會被刪掉；刪不掉就忽略到它變動為止，不會拋出例外。

`capture: no` 表示 Allegro 開不了擷取檔，請求照樣執行，但 OUTPUT 是空的，印出的內容在 Allegro console。

**換行是 CR LF。** SKILL 的 `outfile` 在 Windows 上每行都寫 CR LF（17.4 headless 實測，v1 與 v2 都一樣），`resp.txt`、`resp.done`、`poller.state` 全是如此。client 讀這些檔案時一律先把 CR LF 換成 LF 再解析（`bridge_io.read_skill_text`，`parse_response` 本身也會換）。沒換的話 OUTPUT 與 RESULT 都會解析成空字串，執行期錯誤也會被當成 `ok` 回報。`tests/fixtures/real17_4/` 保存了實機寫出的位元組（探測用的 IO 目錄路徑換成了 `<TEMP>`，其餘原樣保留），`.gitattributes` 標成 `-text`，git 不會改動它們的換行。

OUTPUT 是擷取檔的原樣：SKILL 在擷取內容之後固定補一個換行再寫 `---RESULT---`，所以請求自己印出的最後一個換行會留在 OUTPUT 裡（例如 `printf("line one\nline two\n")` 解析出 `line one\nline two\n`）。

## client 的流程

1. `req_check` 檢查包裝後的程式碼。被擋下時不碰 IO 目錄的任何檔案。
2. 取得 `client.lock`，最多等 `max(timeout, 5)` 秒；等不到回 `NOT SENT`，打不開這個檔也回 `NOT SENT` 並附上 OS 錯誤。
3. 刪掉舊的 `resp.txt`、`resp.done`。殘留的 `req.il` 要在 2 秒內刪掉，刪不掉回 `NOT SENT` 並附上 holder，計數器不前進。
4. 計數器加一，產生 seq，以原子方式寫入 `req.il`。
5. 以 sendcmd 送 `skill ccBridgeExec()`。這一步只是加速，找不到 Allegro 也不中止，只記進診斷。
6. 每 50 ms 看一次 `resp.done`。
7. 逾時就撤回（見下一節），再等 2 秒看有沒有晚到的回應；有的話照常回傳，附一條警告。
8. 撤回放在 `finally` 裡，連 `KeyboardInterrupt` 也涵蓋。這個 `try` 在寫入 `req.il` 之前就進入（SHA-256 事先由要寫的位元組算好），所以寫入完成到開始等待之間的中斷也會撤回；寫入本身失敗（`NOT SENT`）則不撤回。MCP server 結束時也會嘗試撤回還沒完成的請求；被強制終止的行程兩者都跑不到。

## 判定

逾時錯誤的第一行一定以下列之一開頭：

| 判定 | 意思 | 怎麼判斷 |
|---|---|---|
| `NOT SENT:` | 請求沒有放出去 | lock 等不到或打不開、殘留 `req.il` 刪不掉、`req.il` 換不上去、算不出 IO 目錄、`design` 不合格 |
| `NOT RUN:` | 已撤回，不會執行；或開著的設計和 `design` 不符，沒有執行 | `req.il` 的 SHA-256 與自己寫出的完全相同，而且刪除成功；或回應是這次請求的 `design` 檢查中止訊息 |
| `CLAIMED, NO REPLY:` | Allegro 已取得，可能還在跑，也可能跑完但回應寫不出來 | `req.il` 已經不在，而 `run-*.il` 的第 1 行是自己的 seq，或 `poller.state` 的 `last_seq` 是自己的 seq |
| `UNKNOWN:` | 證據不足 | `req.il` 仍是自己的但被佔用（holder 放手後仍可能執行）、`req.il` 讀不到、或已經不見又找不到取得紀錄 |

`req.il` 算不算自己的，比對的是整個檔案的 SHA-256，不只看第 1 行，所以另一個 client 的請求絕不會被當成自己的撤回掉。刪除時檔案剛好不見，一律改走取得檢查，絕不回 `NOT RUN`。

Allegro 端還是 v1 時多一道檢查：v1 把 `req.il` 就地載入，而且在 `load()` 之前先開 `out.tmp`，所以 `out.tmp` 比請求新，就表示 v1 可能已經開始執行。這時 `req.il` 還在就直接判 `CLAIMED, NO REPLY`，不去刪它；刪除成功但 `out.tmp` 較新則判 `UNKNOWN`。兩種情況都不會判 `NOT RUN`，以免鼓勵重送寫入類請求（見 `allegro_eval.withdraw`）。撤回之後的 2 秒等待裡，若收到自己 seq 的回應，以回應為準。

殘留的 `req.il` 被 `allegro.exe` 佔用時，`NOT SENT` 附的說明是：「held by allegro.exe: a v1 bridge may still be executing an earlier request, or v1 leaked its load() handle after an error. If it persists, restart Allegro or deploy ccbridge.il v2.」兩種情況從磁碟分不出來，所以不直接叫人重開 Allegro。

## 逾時診斷

判定之後接著診斷，依序列出：

1. IO 目錄是遠端路徑時，說明本機的 `allegro.exe` 檢查不適用。否則列出 `allegro.exe` 沒在跑、或有好幾個在跑，並列出 `owner.lock` 的 session 與握著它的行程（或說明目前沒有擁有者）。
2. `poller.state`：
   - 「session 早於這次 Allegro 啟動」只在本機恰好一個 `allegro.exe`、IO 目錄在本機時才判斷，容許 5 秒誤差。
   - 若 state 屬於舊 session，而 `client.state.json` 有比這次 Allegro 啟動更新的 v1 停止註記，改列 v1 停止的說明（註記優先）。
   - 其餘情況依下表，第一個符合的為準。
3. 沒有 `poller.state` 時：有較新的 v1 停止註記就列出註記；有 `enable` 標記就說明這個 session 跑的是 v1（或沒有載入），從磁碟分不出 v1 是停了、沒武裝還是被擋住；沒有標記就說明輪詢器沒武裝。
4. v1 的 `out.tmp` 開著而且比請求新：v1 正在執行請求。
5. sendcmd 的說明，以及 timeout 太短的說明。

`client.state.json` 的 `v1_stop.time` 必須是有限的數字，而且 0 < t ≤ 現在 + 1 天。不符就當作沒有註記，診斷與 allegro_status 各多一行「ignored malformed client.state.json」，絕不拋出例外；下一個成功的請求會把這個壞掉的註記清掉。

| `poller.state` | 診斷 |
|---|---|
| `reason: stopped` | 「poller stopped by ccbridgeunwatch at …」；屬於這個 session 時加註 ccbridge.il v2 已載入 |
| `armed: no`，reason 不是 `stopped` | 「poller not armed (never armed, auto-arm failed, or stopped) — type ccbridgewatch in Allegro or restart it」，附 state 的 reason 與時間。沒有 `enable` 標記、只靠 sendcmd 的機器，每次請求寫的 state 都是 `armed: no`，不能說成有人下了 `ccbridgeunwatch` |
| IO 目錄是遠端 | 「remote: heartbeat age not comparable」，只列 state 內容，不判斷新舊 |
| heartbeat 超過 45 秒，session 無法比對 | 「heartbeat is Ns old; cannot tell whether it belongs to the running Allegro (N allegro.exe running)」。無法比對是指本機不是恰好一個 `allegro.exe`、查不到啟動時間、或行程查詢失敗；這時舊檔不能拿來說主視窗卡住 |
| heartbeat 超過 45 秒，屬於這個 session | Allegro 主視窗沒有在處理訊息（長時間 SKILL、阻擋呼叫或當掉），700 ms timer 沒在觸發 |
| `busy: yes` | 正在執行某個 claim，約多久；busy 不會自動清除，卡住時打 `ccbridgereset` |
| `claim_fails` > 0 | 輪詢器活著，但取得 `req.il` 失敗 N 次，附最後的錯誤（未驗證）與目前的 holder |
| `stale_pending: yes` | 載入時發現的過期 `req.il` 被鎖住，會被丟棄，不會執行 |
| `posted_ticks` ≥ 3 | 已經 post 但 Allegro 沒有執行：有互動命令或 modal 對話框 |
| 其他 | 輪詢器活著，請求還沒被撿走 |

診斷從不說 ccbridge.il「沒有載入」。只有即時的 STATUS_PROBE 回答能談載入狀態；它現在多回傳 ccbridge.il 的版本（v1 回 `"1"`）與 graves 數量。

### poller.state 格式

```
CCBRIDGE-STATE/1
bridge: 2
session: <session>
reason: tick|armed|stopped|claimed|done|claim-failed|cleanup-pending|stale-pending|stale-discarded|internal-error
time: <getCurrentTime()>
armed: yes|no
tick: <int>
busy: yes|no
busy_ticks: <int>
busy_since: <busy 開始時的 tick>
posted_ticks: <int>
claim_fails: <int>
graves: <int>
stale_pending: yes|no
last_claim: <session>-<n>
last_seq: <seq>
last_error: <errset.errset，最多 300 字元>
end: ok
```

寫入時機：每 15 tick 一次，取得請求後立刻寫一次（`reason: claimed`、`busy: yes`），以及每次狀態轉換。`done` 與 `internal-error` 在 busy 清除之後才寫；`done`、`claim-failed`、`internal-error` 三種一律寫 `busy: no`，因為它們都代表一個請求已經結束。每次成功取得都會先清空 `last_error`，所以成功請求之後的 state 不會帶著前一個請求的錯誤。client 讀取時要求第一行是 banner、最後一行是 `end: ok`，不符就等 0.1 秒重讀一次。每個值都以固定格式檢查（pid 與計數只收數字、token 只收 `數字-數字`、reason 只收上面列舉的值、長度有上限），不符的欄位直接丟掉。這些檔案可能是別的程式寫的，所以引用內容時一律標明未驗證。

## SKILL 端（ccbridge.il v2）

- **單一擁有者**：碰 `req.il`、清掃、刪除、寫 `poller.state` 之前，都要先持有 `owner.lock`。取得的步驟是：
  1. 用 `createDir("own-<session>-<n>")` 保留一個唯一的代號，目錄已存在就把 `<n>` 加一。`<session>` 只到秒，兩個 Allegro 同一秒載入就會相同（2026-12-23 在 17.4 實測到）。
  2. `owner.lock` 存在就試著刪；刪不掉表示擁有者還活著，放棄。
  3. 把代號寫進暫存檔，用 `renameFile` 換成 `owner.lock`；目標已存在會失敗，表示別人搶先，放棄。
  4. 用 `infile` 開著 `owner.lock` 不放，讀回代號，不符就關掉並放棄。
  5. 刪掉自己保留的目錄與暫存檔。取得途中被強制結束，可能留下空的 `own-*` 資料夾，不影響使用，可以手動刪掉。

  憑據是開著的檔案而不是時間戳記，所以 Allegro 在忙、當掉或電腦睡眠都不會被誤判。17.4 實測：另一個行程開著時，`deleteFile` 與 `renameFile` 都回報 permission denied；行程被砍掉後立刻可以刪。
- **接手時丟棄既有的 `req.il`**：那是送給前一個擁有者的，在另一塊板上執行就錯了。載入與 `ccbridgewatch` 都這樣做；沒建 `enable`、由 sendcmd 觸發而取得擁有權的 session 例外，它取得的理由就是那個請求。
- **被拒的 session 不會自己接手**：載入時被拒後，每 3 秒看一次，最多 60 秒，用來涵蓋重開 Allegro 時舊行程還沒結束的情況；`poller.state` 有更新就立刻停止；擁有者大約每 10 秒更新一次，所以舊行程要在這段時間內結束才接得上。之後只有 `ccbridgewatch` 能再取得，sendcmd 觸發的 `ccBridgeExec` 不行。
- **`ccbridgeunwatch` 放掉擁有權**：正在執行請求時先停計時器，等那個請求回應完、狀態寫完才放掉。
- **先取得再執行**：`errset(renameFile(req.il run-<tok>.il))`。報錯表示檔案被開著，回 nil 表示檔案不見了，兩種情況都不執行、不回應，下一個 tick 再試；錯誤原文記進 `last_error`。改名後 `req.il` 若仍在而且修改時間與長度都相同，表示這次改名不是移動，刪掉複本、不執行。
- **seq 依請求保存**：取得後從 run 檔第 1 行以文字方式讀出 seq，存成區域變數，回應用它；格式不符 `[-0-9A-Za-z]{1,40}` 就寫 `invalid`。檔案裡沒有 seq 行（舊 client）才退回全域的 `ccBridgeSeq`。claim token 與擷取 port 也都是區域變數，只關自己開的 port。
- **絕不自動停止輪詢**：只有 `ccbridgeunwatch` 指令會呼叫 `ccBridgeUnwatch`。刪不掉的檔案先 `gc()` 一次再試（實測 `gc()` 會關掉 `load()` 洩漏的 port），仍刪不掉就放進 graves，上限 200 個，每 15 tick 重試，累積到 100 個時提示重開 Allegro。
- **busy 不自動清除**：timer 在 `axlEnter*` 與阻擋式表單期間仍會觸發，自動清除會變成巢狀執行。卡住時用 `ccbridgereset` 或重開 Allegro。
- **載入時**：只有 `enable` 標記存在而且取得擁有權才做事。先清掉遺留的 `run-*` 與 v1 的 `out.tmp`；過期的 `req.il` 刪得掉就刪，刪不掉就以修改時間隔離（讀不到修改時間就隔離到刪除成功為止），永不執行，但照樣武裝輪詢。
- **重新載入安全**：除了 `ccBridgeDir` 與 `ccBridgeVersion`，所有全域變數都以 `boundp` 保護，v2 重新載入 v2 時，timer、進行中的 seq 與 claim 都不受影響。例外是改過 `ccBridgeDir` 的檔案：擁有權只看 `owner.lock` 是不是還開著，不看它在哪個目錄，所以擁有者在同一個 session 內重新載入、換到新目錄之後，會繼續自認是擁有者，新目錄可能同時有兩個（17.4 實測）。換目錄一定要重開所有 Allegro。
- **timer callback 是 `ccBridgePoll2`**：收到的 timerId 不是 `ccBridgeTimerId` 就移除自己，所以在同一個 session 以 v1 覆蓋 v2 不會留下孤兒 timer。舊名 `ccBridgePoll` 保留為轉接，讓 v1 升級到 v2 時沿用的 v1 timer 也跑 v2 的邏輯。
- `ccBridgeRespond` 保留 v1 的四個參數，因為 session 內升級時仍在執行的 v1 `ccBridgeExec` 會以這個名字呼叫它。
- **區域變數一律以 `ccb2_` 開頭**：SKILL 的 prog/let 區域變數是動態繫結，請求的程式碼在 `ccBridgeRun` 裡面執行，指派 `_run`、`_out` 這類名字就會改到 `ccBridgeRun` 自己的變數。實測：請求把 `_run`、`_out` 設成另一個檔案，結果那個檔案被複製進 OUTPUT、然後被刪掉，真正的 `run-*` 檔反而留在原地。所有函式的區域變數與參數（`ccBridgeRespond`、`ccBridgePoll`、`ccBridgePoll2` 的參數除外，它們的簽名是外部固定的）都改成 `ccb2_` 開頭，靜態測試會檢查。
- **刪除與讀取都先驗路徑**：`ccBridgeBury`、載入時的清掃與 graves 的重試只刪「目錄正好是 `ccBridgeDir`、檔名符合 `^run-[0-9]+-[0-9]+\.(il|out)$`」的檔案，或正好是 `ccBridgePath("out.tmp")`；`ccBridgeCopyInto` 只讀符合 `.out` 規則的檔案。其餘一律拒絕，在 console 印一行固定格式的訊息。請求路徑用 `rexMatchp` 檢查檔名（`ccBridgeClaimedPath`），timer 裡的 graves 重試改用只靠字串函式的 `ccBridgeGravePath`，不動 SKILL 的 regex 狀態。目錄一律以字串相等比對。

## 新舊交叉

| 組合 | 結果 |
|---|---|
| 新 Python、v1 SKILL | 可用。包裝裡的 `errset` 讓執行期錯誤不再使 v1 停止。v1 仍因其他原因（防毒、子行程）停止時，Python 在造成停止的那個回應就偵測到：回應沒有 `bridge: 2`，而 `req.il` 仍是自己寫的內容。這時附上警告與 holder、刪掉殘留檔，並寫入 `client.state.json` 的 `v1_stop`；之後的逾時會說 v1 停止了、ccbridge.il 有載入。不要對 v1 使用 `design`：設計不符時會中止 `load()`，v1 不會回收洩漏的 port，就會停止輪詢 |
| 舊 Python、v2 SKILL | 可用。舊的就地寫入在檔案關閉前握著 `req.il`，改名取得會失敗，所以不會取得寫到一半的檔案。多出的回應標頭會被忽略。舊 client 不取 `client.lock`，與新 client 同時使用仍可能互相覆蓋，這在 v1 就是如此 |
| v2 退回 v1 | v1 忽略 `run-*`、`poller.state`、`client.*`。新 Python 找不到這次 session 的 state，就改用 v1 的診斷 |

## headless 探測

不必開 GUI、也不碰平常用的 IO 目錄，就能在 17.4 上驗證 SKILL 端：

1. 建一個暫存資料夾當使用者資料夾，啟動時只對 Allegro 子行程把 `USERPROFILE` 指過去，`ccbridge.il` 就會用它底下的 `.ccbridge\<電腦名>`，不必改檔案。
2. 在這個 IO 目錄放 `enable`，也可以放一個過期的 `req.il` 與遺留的 `run-*` 檔，驗證載入時的清掃與丟棄。
3. 探測腳本 `load()` 待測的 `skill/ccbridge.il`，然後對每個請求：把請求檔複製成 `req.il`，直接呼叫 `ccBridgeExec()`，把 `resp.txt`、`resp.done`、`poller.state` 搬出來保存，並記下 `ccBridgeBusy`、`ccBridgeGraves`、`ccBridgeLastErr` 與目錄內容。請求檔用 `allegro_eval.wrap()` 產生。不要先呼叫 `ccBridgeUnwatch()`：它會放掉擁有權，之後的請求都不會執行，而且 `-nographic` 下計時器本來就不會觸發，不必先停。
4. 啟動前確認沒有 `allegro.exe` 或 `apd.exe` 在跑，只對子行程把 `HOME`、`USERPROFILE` 指到隔離目錄（見 `docs/headless.md`），以 `allegro.exe -designer -nographic -readonly -s <probe.scr>` 啟動，工作目錄設在探測資料夾，逾時 180 秒。

要涵蓋的請求：成功（`list(...)`）、執行期錯誤（v2 包裝與 legacy 包裝各一）、多行輸出、seq 不合格，以及**動態範圍（scope）**：

- 在 IO 目錄放一個 canary 檔。請求的程式碼把 `_run`、`_out`、`ccb2_run`、`ccb2_out` 全部設成 canary 的路徑，再回傳 `t`。
- 預期：canary 還在、內容沒變；回應的 OUTPUT 不含 canary 的內容；console 印出「refused to copy … into the response」與「refused to delete …」；這個請求自己的 `run-<tok>.il`、`.out` 留在 IO 目錄，等下次載入時的清掃處理。
- 修正前（2026-09-19 實測）：canary 被複製進 OUTPUT 後刪掉，`run-*` 檔留下。

之後用 `parse_response` 解析保存下來的回應，確認 OUTPUT、RESULT 與哨兵對應都正確，`done` 狀態寫的是 `busy: no`，成功請求之後的 `last_error` 是空的。`tests/live_v2.py` 的 L-scope 在實機 session 上做同一件事。

### 單一擁有者與 `design` 的實測（2026-12-23）

環境是 Allegro 17.4-2019 S024，`HOME` 與 `USERPROFILE` 只對 Allegro 子行程指到隔離目錄。

| 情境 | 改版前 | 改版後 |
|---|---|---|
| 兩個 headless 行程共用 IO 目錄 | 20 個請求，一個執行 5 個、另一個 15 個 | 12 個請求全由擁有者執行，另一個一個都沒取得 |
| 兩個 GUI 共用 IO 目錄（`live_v2.py` 的 L15） | 沒有測 | 20 個請求全由擁有者執行 |
| 擁有者被強制結束，留下一個 `req.il` | 沒有測 | 另一個 session 不會自己接手；打 `ccbridgewatch` 後接手，那個 `req.il` 被丟棄、沒有執行 |
| 擁有者正常關閉，超過 60 秒後送請求（L16） | 沒有測 | `NOT RUN`；在另一個打 `ccbridgewatch` 後恢復 |
| 重開 Allegro，新舊短暫並存（L17） | 沒有測 | 新的先被拒，舊的結束後約 1 秒自動接手 |
| `design`：檔名相符；完整路徑相符但大小寫與斜線方向不同 | 不適用 | 各執行一次 |
| `design`：檔名不符；檔名相同但路徑不同 | 不適用 | `NOT RUN`，計數器不變，訊息附上實際開著的設計 |

`tests/live_v2.py --phase l2` 的 14 步在同一個版本上全部通過。25.1 S050 只確認過 headless 能載入、武裝並回應一次請求；17.2 沒有重測。

## 部署與回復

這個 repo 只有 v2。這一節只適用於已經在用 v1 的人；新安裝照 README 的「快速開始」做。

- **部署只用重開 Allegro**：把 SKILL 載入路徑裡的 `ccbridge.il`（例如 `C:\SPB_Data\pcbenv\ccbridge.il`）複製成 `ccbridge.il.v1-20260919` 當備份，換上 v2，再重開 Allegro。不要透過 bridge 在 session 內載入來部署：v1 的程式碼若在升級那個請求裡清理失敗，會呼叫 `ccBridgeUnwatch`，留下沒有武裝的 v2。
- **回復**：還原 `ccbridge.il.v1-20260919`，刪掉 `poller.state`，重開 Allegro。遺留的 `run-*` 與 `client.*` 不影響 v1，可以留著也可以刪。
- **pcbenv 可能被蓋回 v1**：載入路徑上的 ccbridge.il 可能被舊的 v1 副本覆蓋。蓋回之後，新 Python 會以 v1 停止的偵測與警告說明情況，不會誤判成沒有載入。
- Python 端的回復是讓 MCP 用回原來那份 checkout。

## 殘留風險與信任邊界

- **信任邊界是 IO 目錄的寫入權限。** 任何能寫入它的帳號（包括經由網路共用寫入的遠端帳號）都能讓 SKILL 在使用者的 Allegro 裡執行。預設位置在使用者資料夾底下，那裡預設只有本人、SYSTEM 與 Administrators 寫得進去；ccbridge 不會在執行時檢查權限，SKILL 也讀不到 ACL。改放到別處時要自己收緊，做法見 [deploy.md](deploy.md)。
- **`pcbenv` 是另一個入口。** 別的帳號改得了 `ccbridge.il` 或 `allegro.ilinit`，就能在使用者的 Allegro 裡執行程式碼，和 IO 目錄放在哪裡無關。
- **判定與「最多執行一次」只在互相配合的 v2 client 與 v2 輪詢器之間成立**，是可靠性保證，不是安全性質。惡意或舊版的寫入者可以讓判定失真。
- **能寫入 IO 目錄的帳號都能讓通道停擺**：預先建立設了拒絕 ACL 的 `client.lock`、`resp.txt` 或 `req.il`，或一直開著 `owner.lock` 即可。
- **子行程可能繼承 `owner.lock`。** 請求裡啟動的子行程若活得比 Allegro 久，下一個 session 會被拒絕武裝，直到它結束；`allegro_status` 會列出握著的 PID。
- **擁有者消失後約 10 秒內**，client 仍可能讀到舊的 `poller.state`，診斷會說輪詢器還活著。
- **`design` 只在請求開始時檢查一次**，請求自己換了設計，或用 `axlShellPost` 排進之後才跑的命令，都不在檢查範圍內。
- **推出期間同一目錄上若同時有舊版在輪詢**（v1，或 2026-12-23 以前、不認得 `owner.lock` 的 v2），請求仍可能被它取得或重複執行。預設目錄換了位置，舊版看不到新目錄；自訂 IO 目錄的人要把所有副本一起換掉。
- **pcbenv 會退回舊版**，見上一節。
- **讀寫通道的 busy 卡住時沒有自動恢復**，要 `ccbridgereset` 或重開 Allegro。
- 過期檔的隔離比對的是修改時間（秒）。client 在同一秒內覆寫一個被鎖住的過期檔，新請求會被當成過期而丟棄；client 會得到 `UNKNOWN`，不會得到錯誤的「已執行」。
- Restart Manager 可能列不出核心模式的 holder（例如防毒的 minifilter），所以查不到時一律寫 holder unknown，不寫「沒有人握著」。
- 刪除失敗時呼叫的 `gc()` 可能提早回收其他工具沒有被引用的 timer；只在刪除失敗時呼叫，頻率很低。
- seq 檢查用的 `rexMatchp` 會覆寫 SKILL 的「上一個編譯的 pattern」。它只在請求路徑上、使用者程式碼執行之前呼叫，不在 timer 裡。
- 回應 seq 以 `invalid` 取代不合格的 seq，與 v2 client 的格式不衝突；使用自訂 seq 的舊 client 若 seq 含其他字元，會收不到回應。
- **請求仍然可以指派 `ccb2_*`**。`ccb2_` 前綴只是讓意外撞名幾乎不可能，不是隔離。刻意指派 `ccb2_run`、`ccb2_out` 的請求會讓路徑檢查拒絕刪除與讀取，損害只剩自己的 `run-*` 檔留到下次載入；指派 `ccb2_seq`、`ccb2_p` 之類仍可能讓自己的回應失真。請求本來就能在 Allegro 裡執行任意 SKILL，這不是新的權限。
- `ccBridgeCopyInto` 只讀 `run-*.out`。在同一個 session 內從 v1 升級時，仍在執行的 v1 `ccBridgeExec` 會以 v1 的 `out.tmp` 呼叫 `ccBridgeRespond`，那一個回應的 OUTPUT 會是空的（console 有拒絕訊息），回應本身照常寫出。
- 離線測試的路徑防護（`CCBRIDGE_TEST=1` 時）認得 `\\?\`、`\\.\` 前綴與指回本機管理共用的 UNC 路徑（`\\localhost\c$\…`、`\\127.0.0.1\c$\…`、`\\::1\c$\…`、`\\<電腦名稱>\c$\…`），但**不認得指回本機的對應磁碟機代號**；那要靠測試自己的規則：每個 IO 目錄都是 `tempfile.gettempdir()` 底下新建的目錄。
