# 部署與執行期位置

SKILL 端放在哪、IO 目錄有什麼、怎麼讓請求不依賴 sendcmd 也送得到。

## 註冊的 Allegro 命令

| 命令 | 模式 | 用途 |
|---|---|---|
| `ccbridge` | general | 查詢／唯讀，可與其他命令共存 |
| `ccbridgex` | interactive | 修改 database 時用 |
| `ccbridgewatch` | general | 啟動 700 ms timer 輪詢，不依賴 sendcmd 的送達靠的就是它（見下方「傳輸契約」） |
| `ccbridgeunwatch` | general | 停止輪詢 |
| `ccbridgereset` | general | 萬一輸出被卡住，還原 `poport` / `errport` |

## 執行期位置

repo 內的檔案見 [README](../README.md) 文末摺疊的「檔案一覽」（要點開）。下面是部署之後散在機器上的位置，路徑固定，不隨 clone 位置改變：

| 路徑 | 內容 |
|---|---|
| `C:\SPB_Data\pcbenv\ccbridge.il` | SKILL 端的部署位置（由 repo 的 `skill/ccbridge.il` 複製而來） |
| `C:\SPB_Data\ccbridge\` | 執行期 IO 目錄，自動建立 |
| `C:\SPB_Data\ccbridge\enable` | **輪詢器的每台開關**（空檔）。存在時 `ccbridge.il` 載入就自動武裝 700 ms 輪詢。刻意放在 IO 目錄而不是 `pcbenv`。不要放在會同步或複製到其他機器的目錄 —— 見下方「傳輸契約」 |
| `C:\SPB_Data\pcbenv\allegro.ilinit.pre-ccbridge` | 修改前的 byte-exact 備份（若 `pcbenv` 是從別處複製來的副本，見下方說明，這份備份意義不大） |
| `<專案>\.mcp.json` | MCP 註冊（重開 Claude Code 生效） |

IO 目錄裡的其餘檔案（`req.il`、`run-*`、`resp.txt`、`resp.done`、`poller.state`、`client.lock`⋯⋯）由 v2 協定定義，見 [bridge-v2.md](bridge-v2.md) 的「檔案」一節。

## ⚠ `pcbenv` 可能是衍生副本，不是母版

如果 `pcbenv` 裡的 SKILL 檔是從別處複製來的副本，本機那份可能被覆寫；要讓改動存活就改來源，不要改副本。`allegro.ilinit` 若也是複製來的，`load("ccbridge.il")` 這一行要加在來源那份。

- 若載入路徑上的 ccbridge.il 被舊的 v1 副本覆蓋，Python 端會偵測並提示，做法見 [bridge-v2.md](bridge-v2.md) 的「部署與回復」。
- `indexer.py` 掃的是你自己的 SKILL library 資料夾，位置由環境變數 `CCBRIDGE_LIB_APD`、`CCBRIDGE_LIB_PCB` 指定；沒設的那一個會略過，並在 stderr 印一行提示。

## ⚠ 傳輸契約：sendcmd 是盡力而為，送達靠輪詢器

`allegro_sendcmd.exe` 靠視窗標題找 Allegro，**不管 Allegro 有沒有真的處理，它都 exit 0**。整支 exe 只有一句錯誤訊息 `ERROR: No Allegro found.`；沒印出那句，只代表它比對到了某個標題含 `Allegro` 的視窗，不代表訊息被執行。

2026-09-07 在 SPB 17.4 實測到它整個失效：exit 0、沒有錯誤、連 `set` 這種不需要 SKILL 的普通 console 命令都不生效 —— 但同一條命令使用者手打就會動。排除過安裝路徑（`find_sendcmd()` 本來就先問執行中的行程，解析結果與 live `allegro.exe` 相符）、同 PID 內四個標題叫 `allegro` 的隱形 Qt 視窗搶匹配（全部改名重測，沒有變化）、提權與 session 不符、modal 對話框卡住。原因仍未證實：2026-10-12 的後續實測中，同一條命令在 17.2 照常執行，17.4 的 Qt 視窗看來沒有處理 WM_COPYDATA 的接收端，不過這是從「沒有效果」推論的，細節見 `allegro_cookbook(topic="shellpost")`。

**真正負責送達的是 `ccbridge.il` 的 700 ms 輪詢器** —— 它不看 sendcmd 有沒有送到，時間到就撿走 `req.il`。前提是輪詢器已武裝、Allegro 正在處理視窗訊息（見 [limits.md](limits.md) 第 2 條）、busy 沒有卡住，而且 client 逾時前沒有撤回請求（見 [bridge-v2.md](bridge-v2.md) 的「殘留風險與信任邊界」）。武裝之後 sendcmd 失效只是變慢，不是整條橋斷掉；驗收時 `allegro_eval.py --ping`（不加 `--no-send`）在 sendcmd 全死的狀態下照樣回 `("pong" ...)`。

武裝方式二選一：

| 方式 | 效力 | 代價 |
|---|---|---|
| 在 Allegro 命令列打 `ccbridgewatch` | 立即生效，只到這個 session 結束 | 每次開 Allegro 都要重打 |
| 建立空檔 `C:\SPB_Data\ccbridge\enable` | **下次載入**才自動武裝 | 常駐 |

⚠ **標記存在不等於輪詢器正在跑。** 它只在 `ccbridge.il` 載入的那一刻被讀取，所以：載入之後才建的標記什麼都沒武裝、auto-arm 可能失敗（`errset` 那條路）、`ccbridgeunwatch` 會停掉 timer 但不會刪標記。要知道**當下**的真實狀態就跑 `allegro_status` —— 它的 `bridge:` 那行直接從 live session 取 `ccBridgeTimerId`，回 `poller armed` / `poller NOT armed` / `ccbridge.il not loaded`。

⚠ **`enable` 不要放進任何會自動同步到其他機器的目錄**。武裝過的輪詢器會執行任何丟進 `req.il` 的 SKILL，換句話說**能寫入 IO 目錄就等於能在 live session 裡執行程式碼**。它刻意設計成每台各自決定的本機檔案，也刻意放在 IO 目錄而不是 `pcbenv`：不要放在會同步或複製到其他機器的目錄。IO 目錄若沿用寬鬆的繼承權限（例如 `Authenticated Users:(M)`），這台電腦上的每個帳號都能送 SKILL 進來；第一次啟動 Allegro 之前先照 [README](../README.md) 快速開始第 1 步收緊權限。
