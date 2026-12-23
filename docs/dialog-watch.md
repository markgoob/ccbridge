# allegro_dialog_watch.ps1：自動處理 Allegro 啟動對話框

用腳本啟動 Allegro GUI 之後，開板前可能跳出對話框擋住流程，這時沒有人在螢幕前可以按。`tools/allegro_dialog_watch.ps1` 在 `allegro.exe` 啟動後立刻執行，監看這個行程的視窗。答案已經確定的三種對話框由它代按，其他的只回報、不動，直到主視窗標題出現板名。

它只處理 GUI 啟動。`-nographic` 的批次執行沒有視窗可看，見 [headless.md](headless.md)。

---

## 用法

```powershell
$p = Start-Process -FilePath <安裝根目錄>\tools\bin\allegro.exe -ArgumentList '-designer', <板子.brd> -PassThru
powershell -NoProfile -ExecutionPolicy Bypass -File tools\allegro_dialog_watch.ps1 `
    -AllegroPid $p.Id -DesignPath <板子.brd> -DesignName <板名> -TimeoutSec 240
```

| 參數 | 說明 |
|---|---|
| `-AllegroPid` | 要監看的 `allegro.exe` 行程 |
| `-DesignPath` | 開啟的板子路徑。鎖檔規則要讀旁邊的 `<板子>.lck`；**沒給就一律不覆寫鎖** |
| `-DesignName` | 主視窗標題出現這個字串就算開好，逐字比對、不分大小寫，板名裡的 `[`、`]`、`*`、`?` 不當萬用字元；省略時，標題含 `: ` 即視為開好 |
| `-TimeoutSec` | 最長等待秒數，預設 240 |
| `-LockDecisionOnly` | 測試用：不看視窗、不做 OCR，只印出鎖檔判定結果。加上 `-AllegroPid` 時，判定和實際監看完全相同；沒加就不檢查有沒有別的 Allegro 在跑 |
| `-TitleReadyOnly -Title <標題>` | 測試用：只印出這個標題配上 `-DesignName` 算不算開好（`True`／`False`） |
| `-RuleMatchOnly -OcrText <OCR 文字>` | 測試用：不看視窗、不做 OCR，只印出這段對話框文字會對到哪條規則（規則名稱，沒對到就印 `NONE`）；文字以空白切成字，當作 OCR 讀到的字 |
| `-RuleMatchOnly -OcrText <OCR 文字> -OcrWindowClass <class>` | 測試用：同上，但當作從這個 class 的視窗用 OCR 讀到的文字判斷。class 是 `#32770` 時一律印 `NONE`，因為改用 OCR 讀的 `#32770` 只回報（見下方「`#32770` 對話框只套用 SPMHDB-212」）。主迴圈用的是同一個判斷（`Find-OcrRule`）。不能和 `-NativeButtons`、`-NativeControls` 一起用 |
| `-RuleMatchOnly -OcrText <對話框文字> -NativeButtons <按鈕>` | 測試用：同上，但當作 `#32770` 對話框判斷。`<按鈕>` 以 `\|` 分隔，每個寫成 `種類:文字`，種類有 `push`、`push-disabled`、`check`、`radio`、`group`，例如 `push:OK\|check:Do not show` |
| `... -NativeButtons <按鈕> -NativeControls <控制項>` | 測試用：再加上按鈕以外、看得見的控制項。`<控制項>` 以 `\|` 分隔，每個寫成 class 名稱，有 `ES_READONLY` 樣式的加上 `:readonly`，例如 `Static\|Static\|Edit:readonly` |

### Exit code

| 值 | 意義 |
|---|---|
| 0 | 主視窗標題出現板名，而且這個行程沒有其他可見的頂層視窗；`-LockDecisionOnly`、`-TitleReadyOnly`、`-RuleMatchOnly` 時代表已印出判定 |
| 1 | Allegro 行程結束了 |
| 2 | 逾時 |
| 3 | 逾時，而且有沒處理的對話框：印過 `DIALOG`、之後沒有被腳本按掉的（後來視窗關掉了也算），或按過卻還開著的（不論有沒有印成 `STUCK`）。只印過 `READ ERROR` 的視窗不算 |
| 4 | 這台機器沒有任何 Windows OCR 辨識器 |
| 5 | 參數錯誤 |

輸出每行一個事件：`HANDLED <規則> -> <按鈕>: <OCR 文字>`、`DIALOG '<標題>' [<判定>]: <OCR 文字>`、`READY '<標題>'`。`#32770` 對話框的文字直接取自控制項，按鈕文字以 `[ ]` 附在最後，事件寫成 `HANDLED <規則> -> <按鈕> (#32770 button id <id>): <文字>` 與 `DIALOG '<標題>' #32770: <文字>`。同一個對話框按過之後還在，會再按一次，`HANDLED` 後面加上 `[press 2/3]`、`[press 3/3]`；按了 3 次還在，就印一次 `STUCK <規則>: '<標題>' still open after 3 presses: <文字>`（`#32770` 是 `STUCK <規則>: '<標題>' #32770 still open after 3 presses: <文字>`），不再按（見「怎麼按」）。

以其他 exit code 結束時，最後一行分別是 `EXITED pid=<pid>`（exit 1）、`TIMEOUT`（exit 2）、`TIMEOUT with unhandled dialog(s)`（exit 3）、`NO OCR ENGINE: install a Windows OCR language (Settings > Language)`（exit 4）、`BAD ARGUMENTS: ...`（exit 5）。讀某個視窗出錯時印 `READ ERROR '<標題>': <錯誤訊息>`，同一個視窗只印一次，印完繼續監看。`DIALOG` 行的 `[<判定>]` 只出現在判定不是 `OVERRIDE` 的鎖檔對話框，其他只回報的 Qt 對話框寫成 `DIALOG '<標題>': <OCR 文字>`。

![dialog-watch 每一輪的流程：#32770 讀控制項、其他視窗用 OCR，對到規則而且按鈕條件符合才按，同一個對話框最多按 3 次，之後印 STUCK；逾時時還有沒處理的對話框是 exit 3，否則 exit 2](img/dialog-watch.svg)

---

## 規則

### 鎖檔：只覆寫本機的殘留鎖

對話框文字：`File "<板子>" is being edited by user "<使用者>" on date "<時間>" on system "<電腦名>". Would you like to override the lock?`

Allegro 開板時會在板子旁寫 `<板子>.lck`。以下是實際被結束的 Allegro 留下的內容，已去識別化，換行為 CRLF：

```
# Allegro advisory lock file
DATE=<Www Mmm dd hh:mm:ss yyyy>
USER=<登入名>
HOST=<電腦名>
PROGRAM=allegro
PID=<十進位 PID>
```

腳本的 `Get-LockDecision` 逐行解析 `KEY=VALUE`。只有同時符合以下三點才回傳 `OVERRIDE` 並按 Yes：

1. `HOST` 等於本機電腦名（不分大小寫）。
2. 確定上鎖的程式已經不在：系統明確回答沒有這個 PID，或這個 PID 已經被 Allegro 家族以外的程式重用。Allegro 家族指 `allegro`、`apd`、`cdnsip` 與 `sip` 開頭的名稱，比對時去掉結尾的 `.exe`、不分大小寫。
3. 除了 `-AllegroPid` 指定的那一個，這台電腦沒有別的 Allegro 家族行程在跑。

其他情況一律只回報，對話框保持原狀：

| 判定 | 情況 |
|---|---|
| `REPORT:no-design-path` | 沒給 `-DesignPath` |
| `REPORT:no-lock-file` | 找不到 `.lck` |
| `REPORT:lock-unreadable` | `.lck` 存在但讀不到，例如被別的程式獨占開著 |
| `REPORT:incomplete-lock` | 沒有 `HOST` 或 `PID`，或 `PID` 不是大於 0 的十進位整數（`-1`、`+5`、`0`、超出 int 範圍都算） |
| `REPORT:other-host` | 鎖在別台機器 |
| `REPORT:lock-check-failed` | 查這個 PID 時出錯，而且錯誤不是「查無行程」 |
| `REPORT:lock-owner-alive` | 這個 PID 有行程在跑，而且無法確定它和鎖無關：行程屬於 Allegro 家族，或鎖檔沒有 `PROGRAM`、`PROGRAM` 不是 Allegro 家族的名稱 |
| `REPORT:other-allegro-running` | 還有別的 Allegro 家族行程在跑，或查不出來有沒有 |

這樣設計是因為「一律 Yes」分不出兩種情況：一種是被砍掉的 Allegro 留下的鎖，另一種是別人正在編輯同一片板子。後者按 Yes 就會變成兩邊同時修改。

**為什麼整個家族一起比。** APD 實際上是 `allegro.exe -apd` 在跑，headless 實測它寫的鎖檔是 `PROGRAM=apd`（GUI 推論相同），和行程名稱 `allegro` 對不上。2026-12-23 以前的版本要求兩個名稱相同，上鎖的 APD 還開著也會被判成殘留。SiP 這類產品的行程名稱與 `PROGRAM` 沒有實測過，所以寧可多回報。

**為什麼別的 Allegro 在跑時不覆寫。** 透過對話框覆寫鎖之後，`.lck` 的內容不會改寫成新的 PID（下方 L4、L6）。這時正在編輯的 Allegro 握著的是一份看起來過期的鎖，從鎖檔看不出板子還開著。代價是同時開著別的 Allegro 時，鎖檔對話框一律留給人按。

**對話框上的檔名沒有核對。** 判定讀的是 `-DesignPath` 旁邊的 `.lck`，不會拿對話框上的檔名來比，因為 OCR 會讀錯字，正常情況也可能對不上。`-DesignPath` 要給實際開啟的那塊板子。

**Allegro 17.4 什麼時候會跳這個對話框，實測結果並不一致：**

| 日期 | 鎖檔狀態 | 結果 |
|---|---|---|
| 2026-09-16 | HOST 是本機；PID 屬於一個剛被 Stop-Process 結束的 Allegro | **有**跳對話框（當時沒有查這個 PID 是否已被別的行程重用） |
| 2026-09-17（下方 L3） | HOST 是本機；PID 屬於一個 Stop-Process 結束的 Allegro；啟動前確認沒有任何 Allegro 在跑（同樣沒有查這個 PID 是否被別的行程使用） | **沒有**跳對話框，Allegro 直接把鎖改寫成自己的 PID |
| 2026-09-17（下方 L4） | HOST 是本機；PID 指向一個活著的 PowerShell 行程 | 有跳對話框 |
| 2026-09-17（下方 L5） | HOST 是本機；PID 屬於 L4 用的 PowerShell，約 3 小時前已結束（啟動時沒有查這個 PID） | **沒有**跳對話框，Allegro 直接把鎖改寫成自己的 PID |
| 2026-09-17（下方 L6） | HOST 是本機；PID 屬於 L5 那個被 Stop-Process 結束的 Allegro，約 2 分鐘前結束；啟動後約 1 分鐘查這個 PID，沒有任何行程 | **有**跳對話框 |

原因沒有查明。原本推測「Allegro 只在 PID 對應的行程還存在時才詢問」，但 L6 在 PID 已查無行程時仍然跳了對話框，這個推測站不住；由另一個正在執行的 Allegro 持有鎖的情況也沒有測。所以腳本不假設 Allegro 的行為，兩種殘留鎖（PID 不存在、PID 被 Allegro 家族以外的程式重用）都判定為可以覆寫。

### 舊版板子升級：按 Yes

對話框說明以舊版（例如 17.2）建立的設計會升級成與目前軟體相容的格式，存檔後只能用目前或更新的版本開啟，並請使用者按 Yes 繼續。腳本比對的是開頭的 `The design created using release '17.2' will be updated`（規則只要求 `design created using release` 之後出現 `updated`）。

按 Yes 只影響記憶體中的設計，**但之後只要存檔，舊版 Allegro 就再也打不開那片板子**。要保留舊版相容時，先複製一份再開，或不要存檔。

### 產品等級提示（SPMHDB-212）：按 OK

用比板子設計需求低的產品（例如 `-designer`）開啟需要較高等級功能的板子時出現，只有一個鈕。兩個版本的長相不同：

| 版本 | 對話框 | 文字 | 按鈕 |
|---|---|---|---|
| 17.4-2019 S024 | Qt（`Qt5QWindowIcon`） | `WARNING(SPMHDB-212): Design features are disabled ...`，後面列出板子需要、但目前產品沒有的功能，並建議在 Product Choices 選對產品，或在 File Properties 用 Update to Tier 讓提示不再出現 | `OK` |
| 17.2-2016 S083 | Win32 MessageBox（`#32770`） | `WARNING(SPMHDB-212): Design feature(s) are disabled because selected product and option(s) do not match design capability required: ...`，其餘同上 | 依 Windows 介面語言，中文版是 `確定` |

按 OK 只是確認這則提示：那些功能在這次工作階段維持停用，磁碟上什麼都不會改。文字必須同時有代碼 `SPMHDB-212`（代碼與 `212` 之間允許 0 到 2 個非英數字元，容納 OCR 把連字號讀成破折號、多讀一個空白或漏掉；`212` 後面不能再接數字，`SPMHDB-2120` 是別的提示）和 `design features ... disabled` 或 `design feature(s) ... disabled`。按鈕的條件依對話框種類而定：

- **Qt 對話框**：OCR 讀到的字裡剛好只有一個 `OK`、沒有其他按鈕字（Cancel、Yes、No、Retry、Ignore、Abort、Close）才按；有 OK／Cancel 兩個鈕、或訊息本文也出現 OK 時只回報。
- **`#32770` 對話框**：對話框裡可見的 Button 控制項剛好一個，而且是啟用中的一般按鈕（push button），文字是 `OK` 或 `確定`（去掉 `&` 與結尾 `(O)` 這類快速鍵標記後比對）才按。多一個按鈕、或有核取方塊、選項按鈕、群組方塊（這些在 Win32 都是 Button 類別）都只回報。其餘看得見的控制項也只能是 `Static` 或唯讀的 `Edit`（樣式有 `ES_READONLY`）；多一個下拉選單（`ComboBox`）、清單（`ListBox`）、可編輯的 `Edit`、`RichEdit` 或其他任何控制項，都只回報。這些控制項代表對話框在等使用者選擇或輸入，不是規則要處理的單純提示。

其他 SPMHDB 代碼的提示照舊只回報、不動。

加入這條規則之前，碰到這個提示時腳本會在 240 秒後以 exit 3 結束，每次都要人去按。2026-10-12 用腳本在 17.2 開板時碰到 `#32770` 版本，舊規則對不上（OCR 讀成 `disa ㄖ ed`，按鈕又是 `確定`），逾時 exit 3，最後由人手動按掉，因此補上 `#32770` 的讀法。

### `#32770` 對話框只套用 SPMHDB-212

鎖檔與舊版升級兩條規則只在 Qt 對話框上驗證過。同樣的問句如果以 `#32770` 出現，腳本只回報、不按，就算鎖檔判定是 `OVERRIDE` 也一樣（測試 N4）。實機上還沒看過這兩種問句以 `#32770` 出現。

`#32770` 的控制項裡既沒有文字、也沒有任何 Button 控制項時，腳本才改用 OCR 讀。這種對話框同樣只回報，事件寫成 `DIALOG '<標題>' #32770 (OCR): <OCR 文字>`，連 SPMHDB-212 也不按（測試 T11a–T11c；判斷寫在 `Find-OcrRule`，主迴圈和測試共用）。只要有一個 Button 控制項，就算所有控制項都讀不出文字，也不會改用 OCR：事件寫成 `DIALOG '<標題>' #32770: []`（按鈕文字是空的），一樣只回報。

### 其他對話框

印出一次文字後保持原狀。同一個 Qt 對話框的 OCR 結果在圖示附近會跳動，比對時只看英數字，避免重複回報；`#32770` 的控制項文字不會跳動，整段比對。

---

## 運作方式

- **為什麼用 OCR。** Allegro 17.4 的對話框是它自己的 Qt 畫的：class 是 `Qt5QWindowIcon`，標題就是 `Allegro PCB Designer`。用 EnumWindows 找 `#32770` 對話框一個都找不到；UI Automation 抓得到視窗，但子元素是 0 個，讀不到任何文字。
- **哪些不用 OCR。** Allegro 17.2 的主視窗也是 Qt（class `QWidget`，標題 `Allegro PCB Designer 17.2 (S083)`），但 SPMHDB-212 提示是標準的 Win32 MessageBox：class `#32770`，子視窗是一個 `Button`（`確定`）、一個放圖示的 `Static`、一個放訊息的 `Static`。這種對話框直接讀控制項，比 OCR 準。
- **怎麼讀。** 列出這個行程所有可見的頂層視窗，面積最大的當主視窗，其餘逐一處理。class 是 `#32770` 的：
  1. 用 `EnumChildWindows` 列出所有子控制項，只看可見的。
  2. `Static`、`Edit`、`RichEdit*` 用 `WM_GETTEXT`（`SendMessageTimeout`，逾時 1 秒）讀文字。`GetWindowText` 讀不到別的行程的控制項文字，所以不用它。
  3. `Button` 記下文字、樣式（`BS_TYPEMASK` 分出一般按鈕與核取方塊等）、是否啟用、control id。
  4. 除了 `Static`、唯讀的 `Edit`（`GWL_STYLE` 有 `ES_READONLY`）和 `Button` 以外，其他控制項都記下 class 名稱，可編輯的 `Edit` 與 `RichEdit*` 也算（它們的文字照樣讀進回報內容）。只要有一個，就只回報、不按。

  其他 class 的視窗照舊走 OCR；控制項裡既沒有文字也沒有按鈕的 `#32770` 也用 OCR 讀，但只回報：
  1. 用 `PrintWindow` 擷取畫面。
  2. 反轉顏色（Allegro 是深底淺字，OCR 讀不好），放大 2 倍。
  3. 交給 `Windows.Media.Ocr` 辨識。
  4. 暫存 PNG 用完即刪。
- **怎麼按。** Qt 對話框：以 OCR 得到的按鈕文字位置換算成視窗座標，用 `PostMessage` 送出 `WM_LBUTTONDOWN`／`WM_LBUTTONUP`，不會移動使用者的滑鼠。`#32770` 對話框：對按鈕的父視窗 `PostMessage` 一個 `WM_COMMAND`（`BN_CLICKED`，帶該按鈕自己的 control id 與 handle）。id 是讀出來的，不假設：只有一個 OK 鈕的 MessageBox（`MB_OK`），那顆鈕的 id 是 2（`IDCANCEL`），不是 1。2026-10-12 測試 N1、N7 的輸出與 17.2 實機（L11）都讀到 2；OK／Cancel 兩個鈕時 OK 的 id 是 1（變異測試時觀察到）。測試只檢查有讀出 id，不檢查是哪個值。
- **按了沒有反應怎麼辦。** 兩種按法都不會回報成敗，只能靠下一輪輪詢看對話框還在不在。還在就再按，同一個視窗、同一條規則最多按 3 次；第 3 次之後仍開著就印一次 `STUCK`，不再按。次數只看視窗 handle 與規則名稱、不看文字，因為 Qt 對話框的 OCR 文字每次讀都可能有些微差異；某一輪輪詢看到視窗不見了，它的次數與 `STUCK` 記號就一起清掉，之後就算有新的對話框拿到同一個 handle，也從第 1 次算起；但若對話框關掉、新的同規則對話框又拿到同一個 handle，而兩件事都發生在兩輪輪詢之間（約 1 到 2.5 秒），腳本看不出差別，新的對話框會接續舊的次數，可能少按幾次就 `STUCK`。逾時時再列一次視窗，只為了確認按過的對話框還在不在：還開著就算成沒處理的對話框（exit 3），不論有沒有到 `STUCK`，所以最後一次按鍵剛好落在逾時前也一樣。這一步不會讀取或處理新出現的對話框，逾時前一刻才出現、還沒被輪詢看到的對話框仍可能得到 exit 2，和以前一樣。以前沒有這些處理：被忽略的按鍵會一直重按，逾時時那個對話框又不算「沒處理」，結果是 exit 2，看起來像單純逾時。

## 限制

- Qt 對話框（OCR）只在 Allegro 17.4-2019 S024、顯示縮放 100%、對話框為深底淺字的外觀下驗證過。其他縮放比例下座標可能偏移；若對話框是淺底深字，反轉後文字會變成淺色，可能讀不出來。
- `#32770` 對話框（讀控制項）在測試的替身 MessageBox（N1–N13）與 Allegro 17.2-2016 S083 上驗證過（見下方實機紀錄 L11、L13、L15），只處理 SPMHDB-212。按鈕文字只認 `OK` 與繁體中文 Windows 的 `確定`；其他語言介面的 MessageBox 按鈕文字不同，只會回報。
- 只在 zh-Hant-TW OCR 辨識器上測過（測試環境只裝了這一個）。腳本會先試 en-US，再用使用者語言的辨識器；兩者都沒有時以 exit 4 結束。`#32770` 的讀法不需要 OCR，但沒有辨識器時腳本仍在啟動時就以 exit 4 結束。
- 只看 `-AllegroPid` 這個行程的視窗。其他行程跳出的對話框看不到，例如同一個 session 帶出的其他程式視窗。
- OCR 文字會原樣印到輸出，其中包含鎖檔對話框上的使用者名稱與電腦名。

---

## 驗證紀錄

環境：Allegro 17.4-2019 S024，Cadence 內建範例 `Cadence_Demo.brd`（17.2 版，暫存複本），Windows 11，顯示縮放 100%。

### 離線：`tools/test_allegro_dialog_watch.ps1`

T1–T7 在暫存資料夾寫假的 `.lck`，以 `-LockDecisionOnly` 呼叫腳本；T8 以 `-TitleReadyOnly` 檢查標題比對；T9 以 `-RuleMatchOnly -OcrText` 檢查對話框文字會對到哪條規則（印出規則名稱，沒有對到就印 `NONE`）；T10 再加上 `-NativeButtons`，當作 `#32770` 對話框判斷，T10m–T10r 另外用 `-NativeControls` 列出按鈕以外的控制項；T11 以 `-OcrWindowClass` 指定文字是從哪種 class 的視窗用 OCR 讀到的。T12、T13 同樣測鎖檔判定，但用同名函式遮蔽 `Get-Process`，假造指定 PID 與名稱的行程或查詢錯誤，不必真的啟動 Allegro 或 APD。只想跑一部分時加 `-Only <regex>`，例如 `-Only '^T1[23]'`，只跑代號符合的案例。N1–N4 不用 Allegro，而是讓整支監看腳本對著一個替身行程跑：替身是另開的 `powershell.exe`，先開一個標題為 `Allegro PCB Designer` 的大視窗，再開一個屬於它的真正 Win32 MessageBox（`#32770`）；`-AllegroPid` 給替身的 pid。MessageBox 關掉後替身把標題改成含 `standin.brd`，監看腳本就以 `READY` 結束。N5–N10 在 MessageBox 開著時由替身自己改動它：N5–N7 改按鈕（停用、改成核取方塊樣式、加一顆隱藏的按鈕），N8–N10 加一個看得見的控制項（下拉選單、唯讀 `Edit`、可編輯 `Edit`），確認改動生效後才讓監看腳本開始，用來測監看腳本自己讀樣式、啟用狀態、可見性與其他控制項的那段程式。N11–N13 讓替身攔下 MessageBox 收到的 `WM_COMMAND`，按了也不會關：N11 一直開著，N12 的逾時只夠按 1 到 2 次，N13 在第 2 次按鍵時把 MessageBox 藏起來 3 秒再顯示（同一個 handle）。N1–N13 會在螢幕上跳出 MessageBox 並搶走鍵盤焦點，N13 約 30 秒（等到逾時），其他每個最多約 15 秒，執行期間別按 Enter 或空白鍵（N11–N13 不受影響，按鍵送出的 `WM_COMMAND` 一樣被攔下）。

| 案例 | 鎖檔內容 | 結果 |
|---|---|---|
| T1 | 本機；PID 為測試本身的 PowerShell；PROGRAM 為其行程名 | `REPORT:lock-owner-alive` |
| T2 | 本機；PID 為測試本身的 PowerShell；PROGRAM=allegro | `OVERRIDE` |
| T3 | 本機；PID 不存在 | `OVERRIDE` |
| T4 | 沒給 `-DesignPath` | `REPORT:no-design-path` |
| T5 | 沒有 `.lck` | `REPORT:no-lock-file` |
| T6a | 缺 `HOST` | `REPORT:incomplete-lock` |
| T6b | 缺 `PID` | `REPORT:incomplete-lock` |
| T7 | HOST=OTHERPC | `REPORT:other-host` |
| T8a | 標題含 `rev[1].brd`，`-DesignName rev[1].brd` | `True` |
| T8b | 標題含 `rev1.brd`，`-DesignName rev[1].brd` | `False` |
| T8c | 標題含 `BOARD_A.BRD`，`-DesignName board_a` | `True` |
| T8d | 標題含 `x.brd`，`-DesignName x*.brd` | `False` |
| T8e | 標題含 `: `，沒給 `-DesignName` | `True` |
| T8f | 標題只有 `Allegro PCB Designer`，沒給 `-DesignName` | `False` |
| T9a | 2026-10-01 實機讀到的 SPMHDB-212 OCR 文字（含 `WARNlNG` 等辨識錯字；非 ASCII 雜訊換成 ASCII） | `product tier notice` |
| T9b | 同上，代碼讀成 `SPMHDB- 212` | `product tier notice` |
| T9c | 同樣的提示文字，但代碼是 `SPMHDB-213` | `NONE` |
| T9d | 代碼是 `SPMHDB-212`，但內容是其他錯誤訊息 | `NONE` |
| T9h | 同樣的提示文字，但代碼是 `SPMHDB-2120`（審查時指出） | `NONE` |
| T9i | 同樣的提示，但多了 `Cancel` 按鈕字 | `NONE` |
| T9j | 同樣的提示，但訊息本文也有 `OK`（兩個 OK） | `NONE` |
| T9k | 代碼的連字號讀成 en dash（`SPMHDB–212`） | `product tier notice` |
| T9l | 只有提示文字、沒有 SPMHDB 代碼 | `NONE` |
| T9e | 舊版板子升級提示 | `release update` |
| T9f | 鎖檔提示 | `design lock` |
| T9g | 存檔詢問（Yes／No／Cancel） | `NONE` |
| T9m | 17.2 的 SPMHDB-212 文字（`Design feature(s)`）＋一個 `OK` | `product tier notice` |

T10 的文字除了另外註明的，都是 17.2 的 SPMHDB-212 文字。

| 案例 | 按鈕（`-NativeButtons`） | 結果 |
|---|---|---|
| T10a | `push:確定` | `product tier notice` |
| T10b | `push:OK`，文字是 17.4 的版本 | `product tier notice` |
| T10c | `push:&OK` | `product tier notice` |
| T10d | `push:確定(&O)` | `product tier notice` |
| T10e | `push:確定` 加 `push:取消` | `NONE` |
| T10f | `push-disabled:確定`（停用中） | `NONE` |
| T10g | `push:確定` 加一個核取方塊 | `NONE` |
| T10h | `radio:OK` | `NONE` |
| T10i | `push:Close` | `NONE` |
| T10j | `push:確定`，代碼改成 `SPMHDB-213` | `NONE` |
| T10k | `push:Yes`，文字是鎖檔提示 | `NONE` |
| T10l | `push:Yes`，文字是舊版升級提示 | `NONE` |
| T10m | `push:確定`，`-NativeControls Static\|Static`（真正的 MessageBox：圖示與訊息各一個 `Static`） | `product tier notice` |
| T10n | 同 T10m，控制項多一個 `ComboBox` | `NONE` |
| T10o | 同 T10m，控制項多一個 `ListBox` | `NONE` |
| T10p | 同 T10m，控制項多一個可編輯的 `Edit` | `NONE` |
| T10q | 同 T10m，控制項多一個唯讀的 `Edit`（`Edit:readonly`） | `product tier notice` |
| T10r | 同 T10m，控制項多一個唯讀的 `RichEdit20W` | `NONE` |

T12、T13 的假行程：41001 是上鎖的程式，41005 是監看中的 Allegro（以 `-AllegroPid` 給），41009、41010 是其他行程。沒列出 `PROGRAM` 的都是 `allegro`，`HOST` 都是本機。「不存在」是查無行程的 PID。

| 案例 | 鎖檔與行程 | 結果 |
|---|---|---|
| T12a | `PROGRAM=apd`，PID 是活著的 `allegro` | `REPORT:lock-owner-alive` |
| T12b | `PROGRAM=allegro.exe`，PID 是活著的 `allegro` | `REPORT:lock-owner-alive` |
| T12c | `PROGRAM=Allegro.EXE`，PID 是活著的 `ALLEGRO` | `REPORT:lock-owner-alive` |
| T12d | `PID=-1` | `REPORT:incomplete-lock` |
| T12e | `PID=0` | `REPORT:incomplete-lock` |
| T12f | `PID=+<不存在的 PID>` | `REPORT:incomplete-lock` |
| T12g | `PID=99999999999`（超出 int） | `REPORT:incomplete-lock` |
| T12h | PID 是活著的 `apd` | `REPORT:lock-owner-alive` |
| T12i | `PROGRAM=sip`，PID 是活著的 `cdnsip` | `REPORT:lock-owner-alive` |
| T12j | `PROGRAM=allegro.exe`，PID 是活著的 `explorer` | `OVERRIDE` |
| T12k | 沒有 `PROGRAM`，PID 是活著的 `explorer` | `REPORT:lock-owner-alive` |
| T13a | 查 PID 時回傳存取被拒 | `REPORT:lock-check-failed` |
| T13b | PID 不存在，但 `.lck` 被獨占開著 | `REPORT:lock-unreadable` |
| T13c | `PROGRAM=viewer`，PID 是活著的 `explorer` | `REPORT:lock-owner-alive` |
| T13d | PID 不存在；`-AllegroPid` 以外還有一個 `allegro` | `REPORT:other-allegro-running` |
| T13e | PID 不存在；列出行程時出錯 | `REPORT:other-allegro-running` |
| T13f | PID 不存在；除了 `-AllegroPid` 只有 `explorer` | `OVERRIDE` |
| T13g | PID 是活著的 `explorer`；另外還有一個 `apd` | `REPORT:other-allegro-running` |
| T13h | PID 不存在、有別的 `allegro`，但沒給 `-AllegroPid` | `OVERRIDE` |
| T13i | PID 是活著的行程，但讀不到它的名稱 | `REPORT:lock-owner-alive` |

T11 的文字跟 T9 的三案相同，只是當作從指定 class 的視窗用 OCR 讀到。不給 `-OcrWindowClass` 的結果就是 T9f、T9e、T9m 那三列。

| 案例 | 文字 | `-OcrWindowClass` | 結果 |
|---|---|---|---|
| T11a | 鎖檔提示（T9f） | `#32770` | `NONE` |
| T11b | 舊版升級提示（T9e） | `#32770` | `NONE` |
| T11c | 17.2 的 SPMHDB-212 文字＋一個 `OK`（T9m） | `#32770` | `NONE` |
| T11d | 同 T11a | `Qt5QWindowIcon` | `design lock` |
| T11e | 同 T11b | `Qt5QWindowIcon` | `release update` |
| T11f | 同 T11c | `Qt5QWindowIcon` | `product tier notice` |

| 案例 | 替身 MessageBox | 預期 | 結果 |
|---|---|---|---|
| N1 | 17.2 的 SPMHDB-212 文字，`MB_OK`（`確定`） | 按掉 | `HANDLED product tier notice -> OK (#32770 button id 2)`，MessageBox 回傳 `OK`，接著 `READY`，exit 0 |
| N2 | 同上，`MB_OKCANCEL`（`確定`、`取消`） | 只回報 | `DIALOG 'Allegro PCB Designer' #32770: ... [確定] [取消]`，exit 3，MessageBox 仍開著 |
| N3 | 代碼改成 `SPMHDB-213`，`MB_OK` | 只回報 | `DIALOG ...`，exit 3，MessageBox 仍開著 |
| N4 | 鎖檔提示，`MB_YESNO`（`是(&Y)`、`否(&N)`）；`-DesignPath` 指向 T3 那種殘留鎖（判定 `OVERRIDE`） | 只回報 | `DIALOG ... [是(&Y)] [否(&N)]`，exit 3，MessageBox 仍開著 |
| N5 | 同 N1，但唯一的按鈕被停用 | 只回報 | `DIALOG ... [確定]`，exit 3，MessageBox 仍開著 |
| N6 | 同 N1，但唯一的按鈕改成核取方塊樣式（`BS_AUTOCHECKBOX`） | 只回報 | `DIALOG ... [確定]`，exit 3，MessageBox 仍開著 |
| N7 | 同 N1，另加一顆隱藏（沒有 `WS_VISIBLE`）的按鈕 | 按掉 | `HANDLED product tier notice -> OK (#32770 button id 2)`，接著 `READY`，exit 0 |
| N8 | 同 N1，另加一個看得見的下拉選單（`ComboBox`，`CBS_DROPDOWNLIST`） | 只回報 | `DIALOG ... [確定]`，exit 3，MessageBox 仍開著 |
| N9 | 同 N1，另加一個看得見的唯讀 `Edit`（`ES_READONLY`，文字 `details`） | 按掉 | `HANDLED product tier notice -> OK (#32770 button id 2): ... details [確定]`，MessageBox 回傳 `OK`，接著 `READY`，exit 0 |
| N10 | 同 N1，另加一個看得見的可編輯 `Edit`（文字 `details`） | 只回報 | `DIALOG ... details [確定]`，exit 3，MessageBox 仍開著 |
| N11 | 同 N1，但替身攔下對話框的 `WM_COMMAND`，按了也不會關 | 按 3 次後放棄 | 一般的 `HANDLED` 一次、`[press 2/3]`、`[press 3/3]` 各一次，接著 `STUCK product tier notice: ...`，逾時 exit 3（不是 2），MessageBox 仍開著 |
| N12 | 同 N11，但 `-TimeoutSec 3`，逾時前只來得及按 1 到 2 次 | 逾時算沒處理 | `HANDLED` 1 到 2 次、沒有 `STUCK`，exit 3（逾時前再列一次視窗，看到按過的對話框還在），MessageBox 仍開著 |
| N13 | 同 N11，但第 2 次按鍵時替身把 MessageBox 藏起來 3 秒，再顯示同一個視窗 | 重新計數 | 先按 2 次；藏起來時次數清掉，重新出現後又按 3 次（共 5 次 `HANDLED`，其中 3 次帶 `[press n/3]`），接著 `STUCK`，exit 3 |

N8–N10 替身加上的控制項 id 是 1000。第一次用 4（`IDRETRY`）時，`Edit` 一建立，MessageBox 自己就隱藏了（失去 `WS_VISIBLE`），替身的檢查發現控制項不可見，N9、N10 在監看腳本開始前就失敗；`ComboBox` 用 4 沒有這個現象。

46／46 通過（2026-10-12）。T1–T9 的 26 案 2026-10-01 起即通過，T9m、T10、N1–N7 是這次新增的。另外做了變異測試，把腳本改壞後重跑，以下每一種都至少有一案失敗：拿掉「只有一顆按鈕」的檢查（T10e、T10g、N2）、讓非 Native 規則也能在 `#32770` 作答（T10k、T10l）、把核取方塊算成一般按鈕（N6）、不看啟用狀態（N5）、不看可見性（N7）。T8a、T8b、T8d 是審查時指出的問題：舊版用 `-like "*$DesignName*"`，會把方括號與星號當成萬用字元，這三案的結果都會相反。

61／61 通過（2026-10-13，86 秒）。T10m–T10r、T11、N8–N10 是這次新增的。變異測試的做法同上，以下每一種都至少有一案失敗：刪掉 `Find-OcrRule` 裡的 `#32770` 防線（T11a–T11c；之前刪掉這條，46 案照樣全過）、`Get-NativeButton` 不看其他控制項（T10n、T10o、T10p、T10r、N8、N10）、`Read-NativeDialog` 不記錄其他控制項（N8、N10，只有替身測得到）、唯讀判斷忽略 `ES_READONLY`（T10p、N10）、唯讀的 `Edit` 也不放行（T10q、N9）。主迴圈改回直接呼叫 `Find-Rule`、不經 `Find-OcrRule` 時，沒有任何一案失敗：T11 測的是判斷本身，主迴圈有沒有呼叫它，沒有測試涵蓋。

64／64 通過（2026-10-13）。N11–N13 是這次新增的。加上按鍵次數上限之前的版本，N11、N12 會以 exit 2 結束、也沒有 `STUCK`，因此會失敗。變異測試：拿掉逾時前再列一次視窗的檢查（N11–N13 失敗，都變成 exit 2）、視窗消失時不清掉次數（N13 失敗，只按 3 次就 `STUCK`）。按鍵次數的計算與 `STUCK` 在 Qt 路徑上另有一份程式，離線測試做不到 OCR，所以那一份沒有測試涵蓋，N11–N13 只測到 `#32770` 那一份。

84／84 通過（2026-12-23）。T12、T13 是這次新增的，舊版腳本跑這 20 案時有 15 案失敗，其中 14 案把還不能確定的鎖判成 `OVERRIDE`。變異測試：拿掉行程名稱或 `PROGRAM` 的家族比對、PID 的數字與 0 檢查、`.exe` 的處理、「查無行程」以外的錯誤判斷、別的 Allegro 的檢查與它的錯誤處理，每一種都至少有一案失敗。主迴圈和 `-LockDecisionOnly` 呼叫同一個 `Get-LockDecision`，實機結果見下方 L17–L19。

### 實機（2026-09-17）

| 次序 | 做法 | 結果 |
|---|---|---|
| L1 | 全新暫存板，沒有鎖檔 | `HANDLED release update -> Yes`，接著 `READY`。之後用 Stop-Process 結束 Allegro，留下上方那份真實鎖檔，HOST 即本機電腦名 |
| L2 | 把真實鎖檔的 HOST 改成 `OTHERPC` | `DIALOG 'Allegro PCB Designer' [REPORT:other-host]`，沒有按任何按鈕，40 秒後 exit 3。對話框開著時探測：這個行程可見的頂層視窗只有兩個，都是 `Qt5QWindowIcon`，找不到 `#32770`；UI Automation 在對話框下找到 0 個子元素。結束 Allegro 後，鎖檔仍是 `OTHERPC` 那一份 |
| L3 | 還原 L1 的真實鎖檔（HOST 本機；PID 所屬的 Allegro 已結束，沒有查這個 PID 是否被別的行程重用） | **沒有**跳出鎖檔對話框，只處理了升級提示，然後 `READY`；鎖檔已被 Allegro 改寫成它自己的 PID |
| L4 | 鎖檔 HOST 本機、PID 指向一個活著的 PowerShell | 跳出鎖檔對話框；判定 `OVERRIDE`，`HANDLED design lock -> Yes`，接著 `READY`。透過對話框覆寫後，鎖檔內容沒有被改寫 |
| L5 | L4 結束後留下的鎖檔（PID 指向已結束的 PowerShell） | 沒有跳鎖檔對話框，`READY`；鎖檔被改寫成 L5 的 PID。這次啟動時另有一個與測試無關的 Allegro 在跑，所以只記錄偵測腳本的結果，沒有做其他測試，隨即結束這個 Allegro |
| L6 | L5 被結束後留下的鎖檔 | 跳出鎖檔對話框；判定 `OVERRIDE`，`HANDLED design lock -> Yes`，接著 `READY`。以 `axlOSExit(0)` 結束後，鎖檔仍是 L5 的內容 |

L1–L4 與 L6 結束後，`%TEMP%` 都沒有殘留的 `allegro_dialog_*.png`（L5 沒有查）。

### 實機（2026-09-18，改成逐字比對之後）

| 次序 | 做法 | 結果 |
|---|---|---|
| L7 | 同一塊暫存板，沒有鎖檔，`-DesignName Cadence_Demo.brd` | 腳本沒有看到任何對話框，啟動約 56 秒後 `READY`。結束後沒有殘留的 `allegro_dialog_*.png` |

### 實機（2026-10-01，SPMHDB-212 規則）

環境同上，但板子是一份設計檔的複本（17.2 版，下表以 `<board>.brd` 代稱），以 `allegro.exe -designer` 開啟。

| 次序 | 做法 | 結果 |
|---|---|---|
| L8 | 加規則前的版本 | `HANDLED release update -> Yes`，接著回報 `DIALOG 'Allegro PCB Designer': ... WARNlNG(SPMHDB-212): Design features are disabled ... OK`，240 秒後 exit 3（同一天兩次） |
| L9 | 對話框仍開著時，改用加了規則的版本監看同一個 Allegro | `HANDLED product tier notice -> OK`，接著 `READY 'Allegro PCB Designer: <board>.brd ...'`，exit 0。結束 Allegro 後，板子的 SHA-256 與開啟前相同，`allegro.jrl` 仍是 0 行；`%TEMP%` 沒有殘留的 `allegro_dialog_*.png` |
| L10 | 加上「唯一按鈕」防呆後的版本，重新從啟動開始監看同一塊板子複本 | `HANDLED release update -> Yes`、`HANDLED product tier notice -> OK`，68 秒後 `READY`、exit 0。板子 SHA-256 不變，`%TEMP%` 沒有殘留的 `allegro_dialog_*.png` |

### 實機（2026-10-12，`#32770` 讀法）

同一塊 `<board>.brd`（17.2 版）的新複本，每次啟動前重新複製，以 `allegro.exe -designer` 開啟。`HOME` 指向隔離的資料夾，裡面的 `allegro.ilinit` 什麼都不載入（沒有 ccbridge，也沒有其他設定）。本節依監看腳本的版本分成三組：L11、L12 用第一版腳本（加上 `#32770` 讀法），L13、L14 用第二版腳本（再加上「控制項裡既沒有文字也沒有 Button、改用 OCR 讀的 `#32770` 只回報」），L15、L16 用第三版腳本（再加上按鍵次數上限、`STUCK` 與逾時前的檢查）。L11 到 L14 都沒有走到那條只回報的路徑。看到 `READY` 後以 Stop-Process 結束 Allegro。

| 次序 | 做法 | 結果 |
|---|---|---|
| L11 | Allegro 17.2-2016 S083 | `HANDLED product tier notice -> OK (#32770 button id 2): WARNING(SPMHDB-212): Design feature(s) are disabled ... [確定]`，8 秒後 `READY 'Allegro PCB Designer: <board>.brd ...'`、exit 0。板子 SHA-256 不變，`allegro.jrl` 是 0 位元組，`%TEMP%` 沒有 `allegro_dialog_*.png` |
| L12 | Allegro 17.4-2019 S024（Qt 路徑的回歸測試） | `HANDLED release update -> Yes`、`HANDLED product tier notice -> OK`（OCR 文字仍是 `Design features`），11 秒後 `READY`、exit 0。板子 SHA-256 不變，`%TEMP%` 沒有 `allegro_dialog_*.png` |
| L13 | 2026-10-13，監看腳本換成第二版腳本，17.2 重跑 | 與 L11 相同：`HANDLED ... (#32770 button id 2)`，8 秒後 `READY`、exit 0，板子 SHA-256 不變 |
| L14 | 同上，17.4 重跑 | 與 L12 相同：`HANDLED release update -> Yes`、`HANDLED product tier notice -> OK`，11 秒後 `READY`、exit 0，板子 SHA-256 不變 |
| L15 | 2026-10-13，監看腳本換成第三版腳本，17.2 | 與 L11 相同：`HANDLED ... (#32770 button id 2)` 只按一次（沒有 `[press n/3]`），8 秒後 `READY`、exit 0，板子 SHA-256 不變 |
| L16 | 同上，17.4 | 與 L12 相同：`HANDLED release update -> Yes`、`HANDLED product tier notice -> OK` 各按一次，11 秒後 `READY`、exit 0，板子 SHA-256 不變 |

### 實機（2026-12-23，鎖檔判定改版之後）

Allegro 17.4-2019 S024，板子是 17.4 存的暫存複本，以 `-designer` 開啟，`HOME` 與 `USERPROFILE` 都指向隔離的資料夾。鎖檔是手寫的，`HOST` 是本機。

| 次序 | 做法 | 結果 |
|---|---|---|
| L17 | `PROGRAM=allegro`，PID 指向一個活著的 PowerShell；另有一個 Allegro 開著別的板子 | `DIALOG 'Allegro PCB Designer' [REPORT:other-allegro-running]`，沒有按任何按鈕，對話框仍開著 |
| L18 | `PROGRAM=apd`，PID 指向那個活著的 `allegro.exe`（模擬 APD 的鎖檔，不是真的 APD） | `DIALOG 'Allegro PCB Designer' [REPORT:lock-owner-alive]`，沒有按任何按鈕 |
| L19 | 鎖檔同 L17，但沒有別的 Allegro 在跑 | `HANDLED design lock -> Yes`，接著 `READY` |

三次結束後，`%TEMP%` 都沒有殘留的 `allegro_dialog_*.png`。
