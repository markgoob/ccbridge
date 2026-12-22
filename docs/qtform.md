# qtform：Allegro SKILL 的進階表單（Qt Form）

Allegro SKILL 程式的表單有兩種：

- **傳統表單**：Allegro 內建的 `axlFormCreate` 一族，版面寫在 `.form` 描述檔裡。
- **Qt 表單（qtform）**：本目錄提供的進階類型，版面用 Qt Designer 畫成 `.ui`，可以使用完整的 Qt Widgets。

兩者可以並存，同一個 SKILL 程式也可以兩種都用。

| | 傳統表單（`axlForm*`） | Qt 表單（qtform） |
|---|---|---|
| 版面 | 手寫 `.form` 描述檔 | Qt Designer 視覺化編輯 `.ui` |
| 元件 | `axlForm` 提供的控制項 | Qt Widgets（清單、下拉、數值、文字區塊……） |
| 執行位置 | Allegro 行程內 | 另一個 Python／PySide6 行程，SKILL 用 `ipcBeginProcess` 啟動 |
| 與 SKILL 溝通 | 直接呼叫 callback | 子行程 stdin／stdout，每行一個訊息；callback 仍在 SKILL 裡執行 |
| 需求 | 無 | Python 3.10 以上、PySide6 |
| 驗證版本 | 隨 Allegro 文件 | Allegro 17.4-2019 S024 |

qtform 的方向是「Allegro → 子行程」，跟 ccbridge 本身的「外部 → Allegro」相反，所以兩者互不取代（見 [why-not-ipc.md](why-not-ipc.md)）。qtform 不依賴 MCP server，MCP server 也不依賴 qtform。

---

## 運作方式

`axlFormCreate` 只吃 Cadence 自己的 `.form` 格式，Allegro X 25.1 的 SKILL 參考文件也沒有 Qt 或 `.ui` 相關的函式，所以 Qt 表單放在另一個行程裡跑。另一條可能的路是 Cadence SKILL 參考文件中 plugin 函式的 `axlDllOpen`：它可以載入 C plugin DLL，理論上能在 DLL 裡建 Qt 視窗，但要自己寫 C/C++，還要配合 Allegro 內建的 Qt 版本，這條路沒有試。

```
allegro.exe ──ipcBeginProcess──> cdsServIpc.exe ──> python qtform_host.py form.ui
     ▲                                                     │
     └──────── stdin/stdout，每行一個 S-expression ──────────┘
```

`qtform_host.py` 載入 `.ui`，把元件的訊號轉成訊息送給 SKILL；SKILL 回送指令改元件內容。行程鏈 `allegro.exe → cdsServIpc.exe → python.exe` 是在 17.4 實際觀察到的。

## 需求

| 項目 | 說明 |
|---|---|
| Allegro | 實測版本 **17.4-2019 S024**。23.1、25.1 沒有測 |
| Python | 3.10 以上 |
| PySide6 | `python -m pip install --user PySide6-Essentials`（6.11.2 實測，約 75 MB） |

PySide6 只有 qtform 需要，MCP server 仍然是純標準庫。

## 試用：即時過濾 net 的示範

在 Allegro 開一片板子，於指令列輸入（路徑一律用正斜線）：

```
skill qtfHome = "<qtform 目錄>"
skill qtfPython = "<Python 路徑>"
skill load(strcat(qtfHome "/qtform.il"))
skill load(strcat(qtfHome "/demo/net_browser.il"))
qtnets
```

`qtfPython` 只有在 Allegro 的 `PATH` 找不到 `python` 時才需要設。

在過濾欄打字，清單會跟著更新。不含 `*` 時比對名稱中任一段；含 `*` 時是頭尾錨定的萬用字元（`GND*` 代表以 GND 開頭），不分大小寫。選取 net 時會用 `axlHighlightObject` 暫時高亮。`qtnetspoll` 開同一個表單，但改用計時器收訊息。

**透過 ccbridge 開表單時**，不要在請求裡直接呼叫 `nbOpen()` 或 `qtfOpen`，改送 `axlShellPost("qtnets")`。原因見下方「已知陷阱」第一條。

## 寫自己的表單

1. 在 Qt Designer 畫 `.ui`，要跟 SKILL 互動的元件都要取好 `objectName`。
2. 寫一個 callback，讀 `form->curEvent`、`form->curField`、`form->curSignal`、`form->curValue`：

```skill
defun( myCallback (form)
    case( form->curEvent
        ("ready"                       ; 視窗已顯示
            qtfSetItems(form "layers" axlSubclasses("ETCH")))
        ("event"
            case( form->curField
                ("layers" form->lastLayer = form->curValue)
                ("apply"  printf("layer = %s\n" form->lastLayer))
                ("close"  qtfClose(form))))
        (("closed" "exited")           ; 使用者關掉視窗／行程結束
            nil)
    )
)

myForm = qtfOpen("<.ui 路徑>" 'myCallback)
```

### SKILL API

| 函式 | 作用 |
|---|---|
| `qtfOpen(t_ui s_callback ?mode ?python ?onTop ?debounceMs ?logFile)` | 啟動表單，回傳 form；`?mode` 為 `'handler`（預設）或 `'poll`；`?logFile` 讓 host 逐行記錄雙向訊息 |
| `qtfSetField(form field value)` | 設定文字、勾選狀態、數值；對 QListWidget 傳字串清單代表選取哪些項目，`nil` 代表全部取消 |
| `qtfSetItems(form field l_strings)` | 換掉 QListWidget／QComboBox 的全部項目 |
| `qtfEnable(form field g_on)`／`qtfShowField(form field g_on)` | 啟用或停用、顯示或隱藏 |
| `qtfSetTitle(form title)`／`qtfRaise(form)` | 改標題、把視窗拉到前面 |
| `qtfClose(form)`／`qtfIsOpen(form)` | 關閉、查詢是否開著 |

由 SKILL 改元件內容時不會觸發事件，不會來回觸發。

### 會送出事件的元件

| 元件 | `curSignal` | `curValue` |
|---|---|---|
| QLineEdit | `textChanged`、`returnPressed` | 字串 |
| QPlainTextEdit | `textChanged` | 字串 |
| QCheckBox、QRadioButton、可勾選的按鈕 | `toggled` | `t`／`nil` |
| QPushButton、QToolButton | `clicked` | `nil` |
| QComboBox | `currentTextChanged` | 字串 |
| QSpinBox、QDoubleSpinBox、QSlider | `valueChanged` | **字串**，要數字請用 `atof` |
| QListWidget | `selectionChanged`、`doubleClicked` | 字串清單、字串 |

數值一律以字串送出：SKILL 讀取器會把 `"x" -5` 當成減法，裸的負數會被悄悄改掉。`textChanged` 與 `valueChanged` 預設合併 80 ms 內的連續變動，可用 `?debounceMs` 調整，設 0 則每次變動都送出。

---

## 已知陷阱

以下都是實測踩過的，程式已經處理或繞開。改程式之前請先看。

### 子行程會繼承 SKILL 開著的檔案

`ipcBeginProcess` 的子行程會繼承 Allegro 當下開著的檔案 handle。在 `outfile` 寫到一半時呼叫 `qtfOpen`，那個檔案在表單關閉之前都刪不掉、也寫不進去。在 ccbridge 請求裡呼叫也會這樣：ccbridge.il v1 執行請求時 `poport` 導向 `out.tmp`，`req.il` 也正被 `load`，結果 Allegro 指令視窗印出 `ccbridge: req.il could not be deleted -- polling stopped`，下一個請求就卡住了（2026-09-16 實測）。v2 被繼承的是這次請求的 `run-<session>-<n>.il` 與 `.out`，它們進入重試清單，子行程結束後清掉，輪詢照常（見 [limits.md](limits.md) 第 10 條）。表單關閉後，handle 隨子行程結束而釋放。

這種情境改用 `axlShellPost("你註冊的指令")`，讓表單在當前流程結束後才開。

### `ipcReadProcess(cid 0)` 沒資料時回傳 `""`，不是 `nil`

子行程還活著但沒有輸出時回傳空字串，子行程結束後才回傳 `nil`。照「讀到 nil 才停」寫迴圈，Allegro 會卡在 100% CPU，而且 GUI 裡沒辦法中斷 SKILL，只能結束行程。`qtfDrain` 因此把 `""` 視同沒有資料，迴圈也加了次數上限。

### Qt 視窗可能被藏起來（推論）

沒有額外處理時，從 `ipcBeginProcess` 啟動的 Qt 視窗不會出現。推論原因是 `cdsServIpc.exe` 以 `STARTF_USESHOWWINDOW`／`SW_HIDE` 啟動子行程，Windows 因此忽略重疊視窗的第一次 `ShowWindow`；`cdsServIpc` 的 STARTUPINFO 沒有實際查過。

已實測的部分：
- 在本機以 `SW_HIDE` 啟動 host 時，不做處理的話視窗看不到，再呼叫一次 `ShowWindow` 就看得到（`qtform/tests/test_host.py` 的子行程測試）。
- 在 17.4 上，host 顯示視窗後再呼叫一次 `ShowWindow`，表單就會正常出現。

Cadence Community 有人遇到相同症狀，加上 `FramelessWindowHint` 後視窗就出現了（無框視窗不算重疊視窗），與這個推論一致：<https://community.cadence.com/cadence_technology_forums/pcb-design/f/allegro-x-scripting-skill/63200/how-to-link-skill-and-gui-c-qt5>

### handler 模式與 poll 模式

Cadence 的 IPC SKILL 參考文件說明，資料處理函式在 SKILL 的 top level 才被呼叫，不會打斷正在執行的求值。Cadence Community 有一則 17.2 的回報，說處理函式要等下一個指令才觸發：<https://community.cadence.com/cadence_technology_forums/pcb-design/f/allegro-x-scripting-skill/57870/ipcbeginprocess-asynchronously-execution-code>。該討論串的回覆在結束處理函式裡呼叫 `drain`，表示問題可能出在輸出緩衝，討論串沒有定論。

在 17.4 上，Allegro 閒置時處理函式照樣觸發，回應在幾毫秒內（見驗證紀錄）。若在其他版本遇到處理函式不觸發，改用 `?mode 'poll`。poll 模式的 callback 在 `axlUIWTimerAdd` 的計時器回呼裡執行，受它的限制：不能開啟或儲存設計，不能開關表單或視窗，dbid 只在回呼內有效（見 Cadence 官方文件中 `axlUIWTimerAdd` 的說明）。這裡的「表單」指 Allegro 的表單；關閉 Qt 表單只是送一行訊息給子行程。

### `ipc*` 函式的出處

- 在 23.1 的執行中 session 用 `getd()` 逐一探測，16 個都有繫結（2026-08-21）。
- Cadence 的 IPC SKILL 參考文件隨 17.4 安裝在安裝目錄的文件資料夾裡。那是 DFII 版本的文件，Allegro X 25.1 的文件集不包含它。

---

## 驗證紀錄

環境：Allegro 17.4-2019 S024，Cadence 內建範例 `Cadence_Demo.brd`（374 條 net，暫存複本），Python 3.13.5，PySide6-Essentials 6.11.2，Windows 11。

### 2026-09-16：原型

| 項目 | 結果 |
|---|---|
| `getd('ipcBeginProcess)`、`getd('ipcReadProcess)`、`getd('ipcWriteProcess)` | 都有值 |
| `linereadstring("(\"event\" \"x\" \"toggled\" t)")` | `(("event" "x" "toggled" t))`，多包一層 list，`qtfHandleLine` 已處理 |
| `qtfEncode(list("set" "count" "a\"b\\c\nd\te" 12 -5 1.5 t nil list("x" "y")))` | 跳脫與數值輸出正確 |
| handler 模式：host 送出 `ready` 到收到 374 條 net | 8 ms；使用者打字過濾、選取、高亮、Reload、Close 全部正常 |
| 在 ccbridge 請求裡直接開表單（ccbridge.il v1） | `req.il`、`out.tmp` 被子行程繼承而無法刪除，ccbridge 停止輪詢；表單關閉後 handle 釋放。v2 改成延後刪除，輪詢照常（[limits.md](limits.md) 第 10 條） |
| 第一版 poll 迴圈 | Allegro 卡在 100% CPU，結束 host 與 `cdsServIpc` 都無法恢復，只能結束 Allegro |
| 修正後的 poll 模式 | host 送出 `ready` 後 31 ms 收到回應；以視窗 X 關閉後 `qtfForms` 為空、計時器已移除 |

`ipcReadProcess` 回傳值：以一支先睡 1 秒、印一行、再逐行回聲的 Python 子行程量測。

| 呼叫 | 結果 |
|---|---|
| `ipcReadProcess(cid 0)`，子行程活著、還沒輸出 | `""` |
| `ipcReadProcess(cid 3)` | `"hello\r\n"`（Python 文字模式輸出，經管道收到的是 CRLF） |
| `ipcReadProcess(cid 0)`，子行程活著、沒有新輸出 | `""` |
| 寫入 `"abc\n"` 後 `ipcReadProcess(cid 3)` | `"echo:abc\r\n"` |
| `ipcKillProcess` 之後 `ipcReadProcess(cid 0)` | `nil` |

### 2026-09-17：本次測試的程式版本

所有 SKILL 與 host 都從 repo 的 `qtform/` 載入，表單透過 ccbridge 以 `axlShellPost` 開啟。

| 項目 | 結果 |
|---|---|
| handler 模式（`qtnets`） | `ready` 後 6 ms 收到 374 條 net；過濾 `memory.rd` 在 1 ms 內回傳 8 條；選取 `MEMORY.RD3` 後 14 ms 回報高亮；按 Close 後 host 結束，`length(qtfForms)` 為 0 |
| poll 模式（`qtnetspoll`） | `ready` 後 52 ms 收到清單；過濾 `a1*` 後 64 ms 回傳 11 條；以視窗 X 關閉送出 `closed`，`qtfTimer` 為 `nil`；之後 3 秒內 Allegro 只用了 0.12 CPU 秒 |
| 表單開著時 `axlSaveDesign(?noConfirm t)` | 回傳 `"Cadence_Demo"`，檔案確實改寫（大小與時間戳都變了）；存檔後表單照常回應過濾，Close 正常 |
| 結束 Allegro（`axlShellPost("skill axlOSExit(0)")`） | 沒有殘留的 host、`cdsServIpc` 或 `.lck` |
| `python -m unittest discover -s qtform/tests -v` | 11 項通過 |
| `req_check.check_file(<file>, protocol=False)` | 有命中，但都是已知誤報：`cond`／`case` 子句以函式呼叫或字串開頭、`let` 的初值寫法。這些程式都在上面的實機測試裡跑過 |

### 2026-09-17：審查後修正的 host

審查 `.py` 的變更後，host 改了四處：
- 寫入 stdout 改到獨立 thread；
- 套用 SKILL 指令期間不轉送任何事件，包括互斥單選鈕這類連帶變化；
- SKILL 的 `set`／`items` 會取消該欄位還在去抖動的事件；
- 清單 `set nil` 改成清除選取。

修正後重跑實機。

| 項目 | 結果 |
|---|---|
| handler 模式（`qtnets`） | `ready` 後 10 ms 收到 374 條 net；過濾 `memory.rd` 在 1 ms 內回傳 8 條；連選兩條 net 後回報高亮；按 Clear highlight 後 SKILL 送出 `("set" "nets" nil)`，清單清除選取，沒有回送 `selectionChanged`；按 Close 後 host 結束，`length(qtfForms)` 為 0 |
| poll 模式（`qtnetspoll`） | `ready` 後 47 ms 收到清單；過濾 `a1*` 後 49 ms、選取 `A10` 後 46 ms 回應；以視窗 X 關閉，`closed` 經由寫入 thread 送出，host 隨即結束；`qtfTimer` 為 `nil`，之後 3 秒內 Allegro 只用了 0.08 CPU 秒 |
| 結束 Allegro（`axlShellPost("skill axlOSExit(0)")`） | 沒有殘留的 host 或 `cdsServIpc` |
| `python -m unittest discover -s qtform/tests -v` | 16 項通過。新增 5 項，其中 4 項（互斥單選鈕、去抖動取消、清單清除、stdout 無人讀取時仍能結束）拿去跑修正前的 host 都會失敗 |

### 2026-09-18：示範換清單時清掉高亮

審查時指出：host 換掉清單項目時封鎖了 widget 的訊號，SKILL 收不到 `selectionChanged`，所以選取消失了，高亮卻還留在板子上。`nbApplyFilter` 現在會在送出新清單前先呼叫 `nbClearHighlight`；改過濾字串與按 Reload nets 都走這個函式。

實機重跑。

| 項目 | 結果 |
|---|---|
| 過濾 `memory.rd`，選取 `MEMORY.RD3`、`MEMORY.RD5` | 回報 `highlighted 2 net(s)`；`nbForm->hl` 為這兩條 net |
| 過濾字串改成 `a1*` | SKILL 先送 `("set" "status" "")`，再送 11 條的新清單；`nbForm->hl` 變成 `nil` |
| 選取 `A10` 後按 Reload nets | 同上，先清高亮再換清單，`nbForm->hl` 為 `nil` |
| 關閉表單、以 `axlOSExit(0)` 結束 Allegro | 沒有殘留的 host 或 `cdsServIpc` |

高亮是否真的從畫面上消失，沒有截圖確認。`axlIsHighlighted` 只回報永久高亮，示範用的是暫時高亮，所以查詢結果高亮前後都是 `nil`，不能拿來判斷。上面的證據是 `nbForm->hl` 與送出的訊息順序：`("set" "status" "")` 只會在 `nbClearHighlight` 對記錄中的 net 呼叫過 `axlDehighlightObject` 之後才送出。

### 2026-09-30：示範板上的截圖與高亮

[README](../README.md) 的截圖是在 Allegro 17.4 上、以 Cadence 隨附的示範板 `demo.brd` 的複本拍的（2026-12 起 README 只保留 Net Browser 視窗那一塊，檔名是 `qt-net-browser.png`）。表單由 bridge 的請求 `axlShellPost("qtnets")` 開啟，過濾 `ADDR*` 得到 11 條 net（共 53 條）。

同一次也重試了高亮。把這 11 條 net 交給 `nbHighlight`，表單回報 `highlighted 11 net(s)`，`nbForm->hl` 也是對的，但畫面上看不出任何差異。改高亮 `GND`，以及用 `axlHighlightObject` 高亮以 `axlSelectByName("REFDES" …)` 選到的零件，畫面同樣沒有變化。原因未查明，所以「高亮真的顯示在畫面上」仍然沒有截圖確認，上一節的判斷依據（`nbForm->hl` 與訊息順序）不變。

---

## 還沒做或沒測

- Allegro 23.1、25.1。
- 非 ASCII 文字（中文 net 名稱、中文標籤）。管道預設 UTF-8，可用 host 的 `--encoding` 改。
- 沒裝 Python 的機器：理論上可以用 PyInstaller 把 host 打包成 exe，再把 `qtfPython` 指過去，沒試過。
- QTableWidget、QTreeWidget 的事件與填值。
- 在表單 callback 裡修改資料庫。handler 模式的 callback 在 SKILL top level 執行，要包 `axlDBTransactionStart`／`axlDBTransactionCommit`；poll 模式則受計時器回呼的限制。
- 顯示縮放不是 100% 的螢幕。
