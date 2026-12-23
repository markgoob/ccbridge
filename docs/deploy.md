# 部署與執行期位置

SKILL 端放在哪、IO 目錄有什麼、怎麼讓請求不依賴 sendcmd 也送得到。

## 註冊的 Allegro 命令

| 命令 | 模式 | 用途 |
|---|---|---|
| `ccbridge` | general | 查詢／唯讀，可與其他命令共存 |
| `ccbridgex` | interactive | 修改 database 時用 |
| `ccbridgewatch` | general | 取得 IO 目錄的擁有權，並啟動 700 ms timer 輪詢；不依賴 sendcmd 的送達靠的就是它（見下方「傳輸契約」）。另一個 Allegro 是擁有者時只印一行說明，不會武裝 |
| `ccbridgeunwatch` | general | 停止輪詢並放掉擁有權，讓另一個 Allegro 可以用 `ccbridgewatch` 接手 |
| `ccbridgereset` | general | 萬一輸出被卡住，還原 `poport` / `errport` |

## 執行期位置

repo 內的檔案見 [README](../README.md) 文末摺疊的「檔案一覽」（要點開）。下面是部署之後散在機器上的位置，不隨 clone 位置改變：

| 路徑 | 內容 |
|---|---|
| `C:\SPB_Data\pcbenv\ccbridge.il` | SKILL 端的部署位置（由 repo 的 `skill/ccbridge.il` 複製而來） |
| `%USERPROFILE%\.ccbridge\<電腦名>\` | 執行期 IO 目錄，自動建立，權限繼承自使用者資料夾 |
| `%USERPROFILE%\.ccbridge\<電腦名>\enable` | **輪詢器的每台開關**（空檔）。存在時 `ccbridge.il` 載入就自動武裝 700 ms 輪詢。刻意放在 IO 目錄而不是 `pcbenv`。不要放在會同步或複製到其他機器的目錄 —— 見下方「傳輸契約」 |
| `C:\SPB_Data\pcbenv\allegro.ilinit.pre-ccbridge` | 修改前的 byte-exact 備份（若 `pcbenv` 是從別處複製來的副本，見下方說明，這份備份意義不大） |
| `<專案>\.mcp.json` | MCP 註冊（重開 Claude Code 生效） |

IO 目錄裡的其餘檔案（`req.il`、`run-*`、`resp.txt`、`resp.done`、`poller.state`、`owner.lock`、`client.lock`⋯⋯）由 v2 協定定義，見 [bridge-v2.md](bridge-v2.md) 的「檔案」一節。

## 從舊的 IO 目錄升級

2026-12-23 以前的版本把 IO 目錄寫死在 `C:\SPB_Data\ccbridge`，那裡通常沿用寬鬆的繼承權限，同一台電腦的其他帳號也寫得進去。升級時 Python 端與 `ccbridge.il` 要一起換，只換一邊的話，兩邊看的是不同的目錄，請求會逾時。順序是：

1. 刪掉舊的 `C:\SPB_Data\ccbridge\enable`，舊版就不會再自動武裝。
2. 用新的 `skill/ccbridge.il` 換掉 SKILL 載入路徑裡的那一份，所有副本都要換。
3. 關掉所有 Allegro 再重開，並重開 Claude Code，讓 MCP server 載入新的 Python。
4. 照 [README](../README.md) 快速開始第 1 步確認使用者資料夾的權限，再照第 3 步在新位置建 `enable`。
5. 在 Allegro 命令列打 `ccbridgewatch`（或再重開一次），跑 `allegro_status` 確認有回應。

確認沒有問題之後，舊的 `C:\SPB_Data\ccbridge` 可以刪掉。逾時訊息若說舊目錄的 `poller.state` 比請求還新，表示執行中的 Allegro 載入的仍是舊版 `ccbridge.il`。

## IO 目錄放在別的地方時

預設位置不需要自己設權限。要把 IO 目錄改到別處時，`allegro_eval.py` 的 `IO_DIR` 與 `ccbridge.il` 的 `ccBridgeDir` 都要改成同一個路徑，改完要重開所有 Allegro，而且要自己把權限收緊，上一層資料夾也不能讓別的帳號改名或刪除。先關掉所有 Allegro，用執行 Allegro 的那個帳號，在一般（不是系統管理員）的 PowerShell 依序執行。先收緊、再檢查，這樣檢查之後別人就放不進新的檔案：

```powershell
$io = 'C:\work\ccbridge'   # 換成你的路徑
New-Item -ItemType Directory -Force $io | Out-Null
$me = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
icacls $io /inheritance:r /grant:r "*${me}:(OI)(CI)F" "*S-1-5-18:(OI)(CI)F" "*S-1-5-32-544:(OI)(CI)F"
```

```powershell
icacls $io                # 只剩你自己、SYSTEM、Administrators
(Get-Item $io).LinkType   # 應該是空的
(Get-Acl $io).Owner       # 應該是你自己或 BUILTIN\Administrators
Get-ChildItem -Force $io  # 應該沒有不是你放的檔案
```

`LinkType` 不是空的、擁有者是別的帳號，或裡面有不是你放的檔案時，停下來找系統管理員處理，不要開 Allegro。資料夾裡原本就有的檔案，自己的權限可能還留著別的帳號，所以最好用新建的空資料夾。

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
| 在 IO 目錄建立空檔 `enable` | **下次載入**才自動武裝 | 常駐 |

⚠ **標記存在不等於輪詢器正在跑。** 它只在 `ccbridge.il` 載入的那一刻被讀取，所以：載入之後才建的標記什麼都沒武裝、auto-arm 可能失敗（`errset` 那條路）、`ccbridgeunwatch` 會停掉 timer 但不會刪標記、另一個 Allegro 已經是擁有者時也不會武裝。要知道**當下**的真實狀態就跑 `allegro_status` —— 它的 `bridge:` 那行直接從 live session 取 `ccBridgeTimerId`，回 `poller armed` / `poller NOT armed` / `ccbridge.il not loaded`。

⚠ **`enable` 不要放進任何會自動同步到其他機器的目錄**。武裝過的輪詢器會執行任何丟進 `req.il` 的 SKILL，換句話說**能寫入 IO 目錄就等於能在 live session 裡執行程式碼**。它刻意設計成每台各自決定的本機檔案，也刻意放在 IO 目錄而不是 `pcbenv`：不要放在會同步或複製到其他機器的目錄。IO 目錄的預設位置在使用者資料夾底下，繼承那裡的權限；路徑裡有電腦名，漫遊的使用者資料夾才不會把 `enable` 帶到另一台去武裝。`USERPROFILE` 沒設、不是帶磁碟機代號的路徑，或是磁碟根目錄時，`ccbridge.il` 不武裝也不執行，Python 端回 `NOT SENT`。指向不存在的資料夾時，Python 端同樣回 `NOT SENT`；但 Allegro 啟動時會自己先把那個資料夾建出來（17.4 實測），`ccbridge.il` 看到的是已經存在的資料夾，會照常使用。所以 `USERPROFILE` 設錯時要修正環境變數，不要靠 ccbridge 擋下來。

## 同時開兩個 Allegro

同一台電腦、同一個帳號開著兩個以上載入 ccbridge 的 Allegro 時，它們共用一個 IO 目錄，但只有一個是擁有者。擁有者一直開著 `owner.lock`，行程結束時 Windows 會關掉它，所以不必靠逾時猜它還在不在。

| 情況 | 結果 |
|---|---|
| 載入時已經有擁有者 | 不武裝，印一行說明。接下來最多 60 秒，每 3 秒看一次，擁有者結束了就自動接手；看到 `poller.state` 有更新，就表示擁有者還在用，立刻停止嘗試。擁有者大約每 10 秒更新一次，所以重開 Allegro 時，舊的要在新的載入後大約 10 秒內結束，才會自動接手 |
| 想換到另一個 Allegro | 在擁有者打 `ccbridgeunwatch`，再到另一個打 `ccbridgewatch` |
| 擁有者關掉或當掉 | 另一個不會自己接手（超過上面的 60 秒之後），要打 `ccbridgewatch`。接手時若還有沒被取得的 `req.il`，那是送給前一個擁有者的，會丟棄、不執行，送出它的 client 會得到 `UNKNOWN` |
| 沒建 `enable`、只靠 sendcmd（17.2） | 第一個收到請求的 Allegro 成為擁有者，直到它結束或打 `ccbridgeunwatch` |

擁有者是誰，看 `allegro_status`：它會列出 `owner.lock` 裡的 session 與握著它的行程 PID。握著的若不是 `allegro.exe`，就是請求啟動的子行程繼承了這個檔案，Allegro 結束後它還在跑；關掉那個程式，再打 `ccbridgewatch`。

擁有者開著的不一定是你要改的那塊板。寫入類請求帶上 `design`（命令列是 `--design`），開著的設計不符就不執行，回 `NOT RUN` 並附上實際開著的設計。只給檔名就比檔名，給完整路徑就比完整路徑，不分大小寫。請求用 `axlShellPost` 排進去的命令在檢查之後才執行，不受這個檢查保護。
