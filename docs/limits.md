# 限制與注意事項

1. **一次一個請求**。`req.il` / `resp.txt` 是固定檔名，client 之間以 `client.lock` 互斥；seq 比對可擋掉逾時後才抵達的過期回應。
2. **`ccbridgewatch` 的 timer 限制**（Cadence 官方文件的 timer 說明）：callback 內不可開／存 design、不可開關表單、dbid 會 stale，且只在 UI 正在處理 window message 時才觸發。所以 timer 的 callback（v2 是 `ccBridgePoll2`，舊名 `ccBridgePoll` 保留為轉接）只做偵測，真正的工作用 `axlShellPost("ccbridge")` 丟回正常 command context 執行 — 上述限制因此不適用於你的 SKILL 程式碼。
3. **錯誤行號有 2 行位移**：request 檔前面有 2 行 wrapper，`req.il at line N` 對應你的第 `N-2` 行。
4. **dbid 不跨呼叫存活**：要在多次呼叫間指涉物件，存 net 名稱、座標等可重新查詢的鍵值，不要存 dbid。細節與 `dbid:removed` 的誤導見下方專節。
5. **DB 寫入務必包 transaction**：`axlDBTransactionStart()` / `axlDBTransactionCommit(mark)`。
6. **cline 無法自己維持 net**：在沒有 pin/component 的空 design 裡，`axlDBCreateLine` 到 ETCH layer 只會得到 netless `path`。要真正的 net-bound cline，資料庫中必須已有帶該 net 的物件可連（官方文件的 Tip 有明述）。
7. **interactive 命令內不要用 `axlShell`** 呼叫其他 interactive 命令（巢狀不支援，Cadence 官方文件明確警告）。
8. Allegro 正在執行互動命令時，請求可能等到命令結束才處理，也可能立刻執行（例如 SKILL 停在 `axlEnterPoint` 時）；卡在 `shilite` 這類命令時，寫入可能被拒絕而且不報錯。寫入後要檢查回傳值並讀回確認，見 `allegro_cookbook(topic="shellpost")`。
9. `.il` 檔請保持純 ASCII。`allegro.ilinit` 可能混有非 ASCII 位元組，任何工具重寫它都可能損毀 — 修改請用 byte-safe append。
10. **請求裡要開子行程，改送 `axlShellPost`**（`ipcBeginProcess`，包括 `qtfOpen`）。執行請求時 `poport` 導向這次請求的 `run-<session>-<n>.out`，被取得的請求檔 `run-<session>-<n>.il` 也還開著，子行程會繼承這兩個 handle。ccbridge.il v1 在這種情況下刪不掉 `req.il`，於是停止輪詢（2026-09-16 實測）。v2 只會延後子行程自己那兩個 `run-*` 檔的刪除：它們進入重試清單（graves），子行程結束後約 11 秒內清掉，通道照常運作。表單仍然建議送 `axlShellPost("你註冊的指令")`，讓子行程在請求結束後才啟動，輸出也不會混進請求的 OUTPUT。

## ⚠ `dbid:removed` 是 stale handle，不等於物件被刪除

![dbid 不跨呼叫存活：跨呼叫存 dbid 會得到 dbid:removed，改存 net 名稱或座標再重新查詢就沒問題](img/dbid-stale.svg)

**每次 bridge 呼叫是獨立的 SKILL 執行，dbid 不跨呼叫存活。** 上一次呼叫回傳的 dbid，下一次印出來會是 `dbid:removed` — 這代表 **handle 失效**，不能據此判斷物件還在不在（物件真的被刪掉時也會印成這樣），要用鍵值重查。

這個陷阱極容易誤導：看起來像是寫入被復原了。2026-07-31 初次除錯時就因此誤判，實際列舉後發現 8 個物件全都在。

要跨呼叫指涉物件，**用可重查的鍵值（座標、net 名稱、property），或用 selection API 重新抓**：

```skill
axlClearSelSet()
axlSetFindFilter(?enabled list("noall" "clines" "lines") ?onButtons list("noall" "clines" "lines"))
axlAddSelectAll()
sel = axlGetSelSet()
```

> Find filter 是使用者的 UI 狀態，用完請還原（`?enabled list("all")`）。

## 觸發字串的選擇

實測 console trigger（`skill ccBridgeExec()`）、general 註冊命令（`ccbridge`）、interactive 註冊命令（`ccbridgex`）三種 context **都能持久化 DB 寫入**。

預設用 console trigger，因為它是唯一在所有測試組合下都正常的。唯一觀察到沒存活的組合是「interactive 註冊命令 + netless cline」（空 design 無 pin/component 可連），general 模式下同樣的 netless cline 則正常存活。CLI 的 `--via-command` 可切到註冊命令路徑做對照。

`poport` / `errport` 在執行期間被導向暫存檔，所以 `printf` 輸出與 `*Error*` 訊息都會被擷取回傳。
