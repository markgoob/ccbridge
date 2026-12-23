# 疑難排解

逾時錯誤的第一行一定是 `NOT SENT`、`NOT RUN`、`CLAIMED, NO REPLY`、`UNKNOWN` 四種判定之一，後面接著只根據磁碟與 `poller.state` 事實寫成的診斷。協定、檔案與判定的完整說明見 [bridge-v2.md](bridge-v2.md)。

| 症狀 | 處理 |
|---|---|
| `No Allegro found` | v2 不再因此中止請求：輪詢器照樣會撿走 `req.il`，逾時診斷會多一行說明。輪詢器沒武裝時，在 Allegro 命令列打 `ccbridgewatch`，或建 `enable` 標記。sendcmd 版本不符時用 `--sendcmd` 指定路徑 |
| Allegro 印出另一個 session 擁有 IO 目錄、沒有武裝 | 同一台電腦有另一個 Allegro 正在用 ccbridge。`allegro_status` 會列出擁有者的 PID。要換到這一個，先在擁有者打 `ccbridgeunwatch`，再到這裡打 `ccbridgewatch`；擁有者已經關掉的話，直接打 `ccbridgewatch`。握著 `owner.lock` 的若不是 `allegro.exe`，先關掉那個程式 |
| 逾時訊息說舊目錄的 `poller.state` 比請求新 | Allegro 載入的是 2026-12-23 以前的 `ccbridge.il`，還在看 `C:\SPB_Data\ccbridge`。照 [deploy.md](deploy.md) 的「從舊的 IO 目錄升級」換掉再重開 |
| 錯誤以 `NOT SENT:` 開頭 | 請求沒有放出去，`seq.counter` 也沒有前進。`design` 不合格，或 `USERPROFILE` 有問題而算不出 IO 目錄時，訊息會直接說明。其他常見原因有三個：另一個 client 握著 `client.lock`（訊息附上它記錄的 pid，未經驗證）；殘留的 `req.il` 被佔用（附 Restart Manager 查到的 holder，查不到就寫 holder unknown）；`client.lock` 本身打不開（附 OS 錯誤）。holder 是 `allegro.exe` 時，可能是 v1 還在執行前一個請求，也可能是 v1 在錯誤後洩漏了 `load()` 的 handle，從磁碟分不出來；先等一下，一直這樣才重開 Allegro 或部署 ccbridge.il v2 |
| 錯誤以 `NOT RUN:` 開頭 | 請求在任何輪詢器取得之前就撤回了，沒有執行，之後也不會執行，可以直接重送。後面的診斷說明為什麼沒被撿走。訊息若說開著的是另一個設計，表示擁有者開的不是 `design` 指定的那一塊：開對的板子，或換另一個 Allegro 當擁有者 |
| 錯誤以 `CLAIMED, NO REPLY:` 開頭 | Allegro 已經取得請求（`run-<tok>.il`），可能還在跑，也可能跑完了但回應寫不出來。**寫入類請求先別重送**，等 `allegro_status` 顯示 bridge 閒置，或加長 `--timeout` |
| 錯誤以 `UNKNOWN:` 開頭 | 證據不足以判斷：`req.il` 撤不回來（被佔用，holder 放手後仍可能執行），或已經不見卻找不到取得紀錄。先看 `allegro_status`，寫入類請求不要盲目重送 |
| 回應帶警告 `ccbridge.il v1 stops its poller` | 這台 Allegro 仍是 v1，而 v1 刪不掉 `req.il` 時會自己停止輪詢。Python 已經刪掉殘留的 `req.il`，並把這件事記進 `client.state.json`，之後的逾時會說明「v1 stopped its poller after seq …」，不會說成沒有載入。在 Allegro 命令列打 `ccbridgewatch`，或部署 v2 後重開 Allegro |
| 診斷說 `executing claim …` 而且一直不變 | 讀寫通道的 busy 旗標卡住。v2 刻意不自動清除：timer 在 `axlEnter*` 與阻擋式表單期間仍會觸發，自動清除會變成巢狀執行。確認 Allegro 閒置後打 `ccbridgereset` |
| Allegro 印出 `could not delete run-…; will retry, polling continues` | 被取得的檔案被別的行程佔著，常見是請求啟動的子行程或防毒掃描。輪詢照常，檔案每 15 tick 重試刪除，佔用解除後自動清掉；累積到 100 個時 console 會建議重開 Allegro |
| Allegro 印出 `refused to delete …` 或 `refused to copy … into the response` | 某個請求把 ccbridge.il 內部的變數（`ccb2_run`、`ccb2_out` 之類）指派成別的路徑，路徑檢查擋下了刪除或讀取，那個檔案沒被動到。這個請求自己的 `run-*` 檔會留到下次載入 ccbridge.il 時清掉。請求裡不要使用 `ccb2_` 開頭的名字 |
| Allegro 印出 `req.il could not be claimed (attempt N)` | `req.il` 被別的行程開著，改名取得失敗，請求沒有執行。握著的行程放手後會照常執行一次；連續失敗超過 10 次後改成每 10 tick 試一次 |
| Allegro console 沒有輸出了 | 打 `ccbridgereset` |
| 要停用自動載入 | 移除 `allegro.ilinit` 末端的 `load("ccbridge.il")`，或還原 `.pre-ccbridge` 備份 |
