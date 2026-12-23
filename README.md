# ccbridge — 從 Claude Code 操作 Allegro PCB Editor / APD

Claude Code 透過 MCP 呼叫 `allegro_eval`，SKILL 就在你開著的那個 Allegro session、那塊板子上執行，回傳值與 `printf` 輸出原路送回來。角色等同 Claude in Chrome 對 Chrome。

![架構圖：Claude Code 經 MCP 連到 mcp_server.py，透過 IO 目錄裡的檔案與 Allegro 內的 ccbridge.il 交換請求與回應](docs/img/architecture.svg)

- 在 live session 裡執行 SKILL（`allegro_eval`），或送單一 console 命令（`allegro_command`）。
- 寫 SKILL 前先查：官方逐函式說明、執行中 session 的真實參數、現成的 helper、配方與陷阱。
- 逾時不猜。逾時或傳送失敗時，錯誤訊息本體的第一行一定是 `NOT SENT`、`NOT RUN`、`CLAIMED, NO REPLY`、`UNKNOWN` 其中之一（CLI 會在前面加 `ERROR: `，MCP 工具加 `bridge error: `）：請求沒送出、已撤回、已被 Allegro 取得，或證據不足時直接說不知道。被 `req_check` 擋下的請求有自己的訊息，什麼都沒寫入。
- 另附三件配套工具，都不依賴 bridge：不開 GUI 的批次執行、啟動對話框自動處理、Qt 表單。

## 運作方式

圖上的四步，對應到程式是這樣：

1. client 把 SKILL 包成請求，先過 [`req_check`](docs/req-check.md) 檢查，再原子寫入 `req.il`。
2. Allegro 裡的 `ccbridge.il` 每 700 ms 輪詢一次。同一時間只有持有 `owner.lock` 的那個 Allegro 會輪詢，它看到 `req.il` 就改名成 `run-<session>-<n>.il` 取得，然後用 `load()` 執行，外面包一層 `errset`。
3. 結果寫進 `resp.txt`，最後才寫 `resp.done`。
4. client 看到 `resp.done`，而且 seq 完全相符，才收下回應。

整條管道只用官方提供的東西：隨 SPB 出貨的 `allegro_sendcmd.exe`、console 的 SKILL 環境與 `load()`、一般檔案。其中 `allegro_sendcmd.exe` 也會被呼叫，但只用來加速。它不管 Allegro 有沒有處理都 exit 0，所以送達靠的是輪詢器：它不依賴 sendcmd，前提是輪詢器已武裝、Allegro 正在處理視窗訊息、busy 沒有卡住，而且 client 逾時前沒有撤回請求，見 [docs/deploy.md](docs/deploy.md) 的「傳輸契約」。

先改名取得、再執行，是 v2（2026-09-19 起）的核心。請求執行途中出錯或檔案刪不掉，輪詢都不會停。v1 會，所以那時一個出錯的請求就能讓之後所有請求逾時。協定與判定的完整說明見 [docs/bridge-v2.md](docs/bridge-v2.md)。

## 實機輸出

環境是 Allegro 17.4，開著 Cadence 隨附的示範板 `demo.brd` 的複本。命令從 Claude Code 這一側送出，下面是收到的結果。

```
$ python allegro_eval.py --raw "length(axlDBGetDesign()->nets)"
status: ok
53
```

請求裡的 SKILL 出錯時，錯誤訊息會被擷取回來，通道不會卡住，下一個請求照常執行：

```
$ python allegro_eval.py --raw "axlZoomFit()"
status: error
--- output ---
*Error* axlZoomFit: too few arguments (at least 1 expected, 0 given) - nil
--- result ---
see OUTPUT section
```

會讓通道卡死的寫法，在送出前就被 [`req_check`](docs/req-check.md) 擋下，`req.il` 不會寫入（以下省略最後兩行說明）：

```
$ python allegro_eval.py --raw "list(1 (if(t 1 2)))"
ERROR: req_check rejected the request; nothing was written or sent.
  line 3: '(if(' - SKILL calls the inner result as a function
```

## 快速開始

需要 Windows、Python 3（bridge 本身只用標準函式庫；`tests/` 的離線測試要 Python 3.12 以上）和 Allegro PCB Editor／APD。驗證過的版本見「驗證範圍」一節。

**1. 部署 SKILL 端。** 請求與回應都放在 IO 目錄 `%USERPROFILE%\.ccbridge\<電腦名>`，`ccbridge.il` 第一次載入時自動建立。能寫入這個目錄的帳號就能在你的 Allegro 裡執行 SKILL，所以它放在你自己的使用者資料夾底下，那裡預設只有你、SYSTEM 與系統管理員寫得進去。先用執行 Allegro 的那個帳號確認你的電腦也是這樣：

```powershell
icacls $env:USERPROFILE
```

帶有 `(F)`、`(M)` 或 `(W)` 的項目應該只有你自己、`NT AUTHORITY\SYSTEM` 與 `BUILTIN\Administrators`。還有別的帳號或群組的話，先請系統管理員處理，不要往下做。只有 `(RX)` 的項目寫不進去，但讀得到請求與回應的內容。已經在用 2026-12-23 以前的版本（IO 目錄是 `C:\SPB_Data\ccbridge`）的話，照 [docs/deploy.md](docs/deploy.md) 的「從舊的 IO 目錄升級」做。

接著把 `skill/ccbridge.il` 複製到 Allegro 的 SKILL 載入路徑（常見的是 `C:\SPB_Data\pcbenv\`）。`pcbenv` 裡還沒有 `allegro.ilinit` 的話，建一個只有下面這一行的純文字檔就好，不用備份。已經有的話，先把 `allegro.ilinit` 原樣複製成 `allegro.ilinit.pre-ccbridge` 當備份，再在 `allegro.ilinit` 加一行：

```skill
load("ccbridge.il")
```

`allegro.ilinit` 若混有非 ASCII 位元組（例如 Big5 編碼的註解），用 byte-safe 的方式附加，不要讓工具重寫整個檔案。IO 目錄的路徑由 `allegro_eval.py` 的 `IO_DIR` 和 `ccbridge.il` 的 `ccBridgeDir` 各自算出來，兩邊要一致；要放到別的地方，見 [docs/deploy.md](docs/deploy.md) 的「IO 目錄放在別的地方時」。APD 若在 `pcbenv` 裡有自己的 `apd.ilinit`，就只讀它、不讀 `allegro.ilinit`，這時 `load("ccbridge.il")` 要加在 `apd.ilinit`（見 `allegro_cookbook(topic="ilinit")`）。⚠ `pcbenv` 的權限要另外看：`C:\SPB_Data` 常常沿用寬鬆的繼承權限（例如 `Authenticated Users:(M)`，可用 `icacls C:\SPB_Data\pcbenv` 查看），別的帳號改得了 `ccbridge.il` 或 `allegro.ilinit`，一樣能在你的 Allegro 裡執行程式碼，要不要收緊由你決定。

**2. 註冊 MCP。** 專案的 `.mcp.json`：

```json
{
  "mcpServers": {
    "allegro": {
      "command": "python",
      "args": ["<repo>\\mcp_server.py"]
    }
  }
}
```

`<repo>` 換成 clone 的位置。找不到 `python` 時，`command` 改填 `python.exe` 的完整路徑。

**3. 武裝輪詢器。** 在 IO 目錄建一個空檔 `enable`（沒有副檔名），輪詢器就會在每次載入 `ccbridge.il` 時自動武裝：

```powershell
New-Item -ItemType File -Force "$env:USERPROFILE\.ccbridge\$env:COMPUTERNAME\enable"
```

17.4 一定要武裝：`allegro_sendcmd.exe` 在 17.4 上實測沒有效果，沒武裝的話請求會等到逾時。不想建這個檔，就要每次開 Allegro 都在命令列打一次 `ccbridgewatch`。17.2 的 sendcmd 有效，不武裝也能用，但它失效時請求一樣會等到逾時。

> ⚠ `enable` 不要放進任何會自動同步到其他機器的目錄。武裝過的輪詢器會執行任何丟進 `req.il` 的 SKILL，能寫入 IO 目錄就等於能在你的 Allegro 裡執行程式碼，所以不要放寬 IO 目錄的權限。路徑裡有電腦名，是為了讓漫遊的使用者資料夾不會把 `enable` 帶到另一台去武裝。完整說明見 [docs/deploy.md](docs/deploy.md)。

> ⚠ 同一台電腦同時開著兩個以上載入 ccbridge 的 Allegro 時，只有先取得 `owner.lock` 的那個會執行請求，其他的不會武裝，console 會印一行說明；`allegro_status` 會列出擁有者的 PID。你想改的若是另一塊板，請求仍然會在擁有者開著的那塊板上執行，所以寫入類請求最好指定設計：`allegro_eval` 的 `design` 參數，或命令列的 `--design <板名.brd>`。開著的設計不符時不會執行，回 `NOT RUN`。要換成另一個 Allegro 接手，先在擁有者的命令列打 `ccbridgeunwatch`，再到另一個打 `ccbridgewatch`。兩個 Allegro 都開著時不要用 `allegro_command`：`allegro_sendcmd.exe` 只挑第一個標題含 `Allegro` 的視窗，命令可能送進另一個 session。

**4. 驗證。** 重開 Allegro，讓它載入 `ccbridge.il` 並依 `enable` 武裝（不想重開，也可以在 Allegro 命令列打 `skill load("ccbridge.il")`，`enable` 存在時載入就會武裝）。接著重開 Claude Code，跑 `allegro_status`，應該回 `bridge: responding`。也可以直接用命令列：

```bash
python allegro_eval.py --ping
```

**5. （選用）建立本機索引。** 下面兩個索引都由 `indexer.py` 在你的機器上產生，不入庫：

- `api_index.json`：`allegro_api` 靠它判斷 `axl*` 函式存不存在。Allegro 開著、bridge 通了之後跑 `python indexer.py --api-index`，它透過 bridge 在執行中的 session 呼叫 `listFunctions("^axl")`，把結果寫成這個檔；IO 目錄不在預設位置時加 `--iodir <dir>`。檔案不存在時，`allegro_api` 會提示怎麼產生。
- `usage_index.json`：`allegro_lib` 與 `allegro_api` 的呼叫點區段要用，內容是你自己 library 的程式碼片段。先把環境變數 `CCBRIDGE_LIB_APD`、`CCBRIDGE_LIB_PCB` 設成你自己 APD 與 PCB SKILL library 資料夾的路徑（沒設的那一個會略過），再跑 `python indexer.py --stats`；Cadence 官方範例會自動找到。

```bash
python indexer.py --api-index
python indexer.py --stats
```

**6. （選用）提供手冊給 `allegro_guide`。** repo 不附 Cadence 的手冊。把你自己取得的手冊檔放進環境變數 `CCBRIDGE_GUIDE_DIR` 指定的資料夾，沒設時是 repo 裡的 `docs/local/`（不入庫）。自訂 `CCBRIDGE_GUIDE_DIR`，或用 `indexer.py --out`、`batchdoc.py --out` 指定輸出位置時，請放在 repo 以外或 `docs/local/` 底下，免得手冊內容或程式庫片段被提交。`python batchdoc.py` 會從本機安裝的 `share/pcb/batchhelp` 整理出批次程式參考，放進同一個資料夾。`allegro_doc`、`allegro_guide` 會把本機 Cadence 安裝與手冊裡的文字經 MCP 交給 AI 模型，使用前請先確認 Cadence 的授權條款與你所屬單位的 AI／資料政策。資料夾裡沒有手冊時，`allegro_guide` 會說明要放什麼、放在哪裡。

## 操作範例

MCP server 註冊好、Allegro 開著板子之後，直接用自然語言交代工作。下面四個請求都實際跑過，用的是公開的板子或公開的資料手冊，截圖拍的是執行結果，不是對話畫面。拍攝時，Claude Code 是用 `allegro_eval.py` 把 SKILL 送進 Allegro；它和 MCP 工具 `allegro_eval` 用的是同一個 `evaluate()`。每個範例下方的摘要都經過整理。

### 「幫我檢查 DFM 規則是否符合此 xlsx 的規範」

板子是下方 ESP32-PICO-D4 範例板的複本。它是 17.2 的板，用 17.4 開啟時只在記憶體中升版，沒有存檔。xlsx 是照嘉立創雙層板的公開製程能力（[製程能力頁](https://www.jlc.com/portal/vtechnology.html)，2026-12-02 查閱）做的示範檔。Claude 先讀出 Constraint Manager 裡每個 constraint set 在 TOP、BOTTOM 的最小值，再讀出板上每種 via 的鑽孔與焊墊尺寸，逐條對照：

| 項目 | 嘉立創下限 | 板上的值 | 結果 |
|---|---|---|---|
| 最小線寬 | 4 mil | 4 mil（DEFAULT） | 符合 |
| 最小線距 | 4 mil | 8 mil | 符合 |
| via 鑽孔 | 0.20 mm | 0.20 mm（VIA8_18） | 符合，等於下限 |
| via 焊墊 | 0.45 mm | 0.45 mm（VIA8_18） | 符合，等於下限 |
| via 孔邊到孔邊 | 8 mil | 8 mil | 符合（只比規則值） |
| via 到線 | 8 mil | 6 mil（USBC_GAP 間距集） | 不符合：規則允許比下限更近，實際距離沒有量 |
| PTH 到線 | 11 mil | 14 mil | 符合 |
| 焊墊到線 | 4 mil | 6 mil | 符合 |
| 銅到板邊 | 8 mil | — | 未檢查 |
| 絲印到露銅 | 0.15 mm | — | 未檢查（Gerber 的量測見下方 ESP32 段落） |

這塊板當初大致照嘉立創的規則設定，所以多數項目符合。比對也找出一個例外：USBC_GAP 間距集的 via 到線是 6 mil，比下限的 8 mil 近。

![Constraint Manager 的 Physical 工作表：DEFAULT、PWR、PWR10、RF50、USB90 五個 physical constraint set 的最小線寬與頸縮寬度](docs/img/examples/dfm-check.png)

### 「協助建立 EFM32G230F128-QFN64 的 dra 封裝」

資料來源是 Silicon Labs 官網的 [EFM32G Data Sheet](https://www.silabs.com/documents/public/data-sheets/efm32g-datasheet.pdf) Rev. 2.20。Claude 從 QFN64 封裝那一章取本體尺寸、建議焊墊、防焊與鋼板開口的數字，再從 EFM32G230 的腳位圖確認腳序：1 腳在左上角，逆時針編到 64 腳，中央的散熱焊墊是 0 腳（VSS）。接著照 cookbook 的 `padstack`、`symbol` 主題寫 SKILL，在 Allegro 17.4 以 headless 模式建立 padstack 與 package symbol，產出 `.dra`、`.psm` 和兩個 `.pad`。

- 訊號焊墊 0.85 × 0.30 mm，腳距 0.50 mm，相對兩排焊墊的中心距 8.90 mm。
- 散熱焊墊 7.20 mm 見方，鋼板開成 4 個 2.70 mm 見方的開口；`PACKAGE_HEIGHT_MAX` 依手冊設為 0.90 mm。
- 第一次建立時，散熱焊墊寫成長寬相等的 `RECTANGLE`，Allegro 回報 `Illegal figure size`，這個 padstack 和 0 腳都沒有建出來。改用 `SQUARE` 重建之後，存檔時 DRC 為 0。
- 建好後以唯讀模式重開，讀回 65 支腳的座標、方向與各層焊墊尺寸，以及本體外框、鋼板開口和高度屬性，和資料手冊的數字逐項比對，全部一致。
- Place bound 的範圍、絲印標記和 REF 的位置是 Claude 自己定的，不是手冊上的數字。

![新建的 EFM32G230F128 QFN64 封裝：四邊各 16 個焊墊，中央散熱焊墊上有 2 × 2 的鋼板開口，左上角是 1 腳標記；0.50 mm 腳距放不下兩位數腳號，畫面隱藏了腳號](docs/img/examples/qfn64-footprint.png)

### 「使用 PowerDC 模擬下圖電源表」

![電源表：3V3 由 U1 DC-DC 輸出，供給 ESP32-PICO-D4 0.5 A 與 CH340C 20 mA，合計 0.52 A，判定 ±5%](docs/img/examples/power-table.png)

這張表整理的是 ESP32 範例那次 PowerDC 批次執行的輸入條件。Claude 照 cookbook 的 `pdn` 主題，用 17.2 附帶的 Sigrity PowerDC 以 `-b -tcl` 批次跑靜態 IR drop，結果是 PowerDC 自己畫的電壓分布。下圖取自那次執行，這次沒有重跑；完整說明見下方 ESP32 段落的 IR drop。

![VDD33A 上層的電壓分布：R5 到 ESP32 七支電源腳，3.2064 到 3.2639 V](docs/img/esp32/ir-vdd33a.png)

### 「提供 L06 Layer 的佈線建議」

板子是 Cadence 隨附的 `Cadence_Demo.brd` 的複本，共 6 層導體：TOP、GND、INNER1、INNER2、POWER、BOTTOM。這塊板沒有叫 L06 的層，從上往下數第 6 層導體是 BOTTOM，所以實際送出的請求是「提供 BOTTOM 層的佈線建議」。Claude 讀了 BOTTOM 層每段走線的長度與位置，再和其他層的走線量比較，整理出下面幾點。這些建議沒有實際拉線驗證。

- BOTTOM 層有 779 段走線，約 76% 集中在 x 4～62 mm、y 5～120 mm 這一區；同一塊板的 INNER1、INNER2 只有 215、185 段。
- 這一區的長訊號線，例如 `MEMORY.CTRL.RCS3`（在 BOTTOM 上 74.6 mm），可以考慮改走內層，先確認阻抗與參考平面。
- 地網路 `0` 與 `VCC` 在 BOTTOM 上分別走了 364 mm 與 143 mm。這塊板有 GND（第 2 層）與 POWER（第 5 層）兩個平面，電源與地可以多用 via 接到平面。
- 差動對 `STDA_SSRX±` 與 `D±` 走在 BOTTOM，緊鄰的是 POWER 平面。要確認參考平面連續，並在 Constraint Manager 檢查差動對的長度匹配。

## 八個 MCP 工具

| 工具 | 用途 |
|---|---|
| `allegro_eval` | 在 live session 執行 SKILL，回傳值加 `printf` 輸出 |
| `allegro_command` | 送一條 Allegro console 命令。盡力而為：經 `allegro_sendcmd.exe` 送出，不確認有沒有執行，17.4 上實測沒有效果。改用 `allegro_eval` 送 `axlShellPost("<命令>")` 會走輪詢的通道，Allegro 閒置時執行，但仍然只回 t、命令錯誤只進 journal，事後要確認結果 |
| `allegro_status` | Allegro 是否執行中、版本、bridge 是否回應、輪詢器狀態 |
| `allegro_doc` | 官方逐函式參考，取自偵測到的安裝目錄的 `DOC/FUNCS`，不一定是執行中 session 的版本；有 QIR 的 CHANGE、NEW 頁也一併列出，那是增量版本累積的變更紀錄，不代表這一版才新增或變更 |
| `allegro_api` | 依本機產生的 `api_index.json` 查 `axl*` 是否存在，附執行中 session 的真實 arglist，以及你自己 library 裡的呼叫點（需要 `usage_index.json`）；索引不存在時說明怎麼產生 |
| `allegro_lib` | 依本機產生的 `usage_index.json`，搜尋你自己的 SKILL library 與 Cadence 官方範例裡既有的 helper |
| `allegro_cookbook` | `basics` 加 44 個主題的配方與陷阱（非權威） |
| `allegro_guide` | 選用。查你自己放進 `CCBRIDGE_GUIDE_DIR`（預設 `docs/local/`）的 Cadence 手冊，以及 `batchdoc.py` 從本機安裝整理出的批次程式參考；沒有手冊時說明怎麼提供 |

寫任何動到資料庫的 SKILL 之前，先跑 `allegro_cookbook(topic="basics")`。查證的順序是 `allegro_doc`、`allegro_api`、`allegro_lib`、`allegro_cookbook`，來源與理由見 [docs/knowledge.md](docs/knowledge.md)。

不透過 MCP、直接用命令列也可以，以下都從 repo 根目錄執行：

```bash
python allegro_eval.py --raw "list(axlGetDrawingName() axlGetVariable(\"computername\"))"
python allegro_eval.py --file my_edit.il
python sendcmd.py "zoom fit"
```

`--file` 對 database 的寫入會持久化，記得包 transaction。Windows PowerShell 5.1 會吃掉傳給原生 exe 的雙引號，含雙引號的 SKILL 請用 Bash、`--file` 或 stdin。

## 逾時的時候看第一行

![逾時判定流程：先看請求有沒有放出去，再看 req.il 是否還在、是否已被 Allegro 取得，得到四種判定之一](docs/img/timeout-verdicts.svg)

| 第一行 | 意思 | 下一步 |
|---|---|---|
| `NOT SENT:` | 請求沒有放出去 | 依診斷排除原因後重送 |
| `NOT RUN:` | 已撤回，不會執行 | 可以直接重送 |
| `CLAIMED, NO REPLY:` | Allegro 已取得，可能還在跑 | 寫入類請求先別重送，看 `allegro_status` |
| `UNKNOWN:` | 證據不足 | 先看 `allegro_status`，寫入類請求不要盲目重送 |

其他症狀與處理見 [docs/troubleshooting.md](docs/troubleshooting.md)。

## 寫 SKILL 前先知道的五件事

1. **dbid 不跨呼叫存活。** 上一次呼叫回傳的 dbid，下一次會印成 `dbid:removed`，那只表示 handle 失效，不代表物件被刪除，物件在不在要用鍵值重查。要跨呼叫指涉物件，存 net 名稱或座標這類可重查的鍵值。
2. DB 寫入要包 transaction：`axlDBTransactionStart()` 與 `axlDBTransactionCommit(mark)`。
3. 一次一個請求。Allegro 正在執行互動命令時，請求可能等到命令結束才處理，也可能立刻執行（例如 SKILL 停在 `axlEnterPoint` 時）；卡在 `shilite` 這類命令時，寫入可能被拒絕而且不報錯。寫入後要檢查回傳值並讀回確認，見 `allegro_cookbook(topic="shellpost")`。
4. `.il` 檔保持純 ASCII。
5. 請求裡要開子行程（包括 Qt 表單），改送 `axlShellPost`，不要在請求裡直接開。

完整清單與原因見 [docs/limits.md](docs/limits.md)。

## 配套工具

**不開 GUI 的批次執行。** bridge 需要一個開著的 Allegro。要一次對很多塊板子跑 SKILL、螢幕鎖著或 bridge 不通時，改用命令列，完全不經過 ccbridge：

| 設計 | 命令列 |
|---|---|
| PCB（`.brd`） | `allegro.exe -designer -nographic -readonly -s <script.scr> <board.brd>` |
| APD（`.mcm`） | `allegro.exe -apd -product adv_package_designer_expert -nographic -readonly -s <script.scr> <design.mcm>` |

`-nographic` 也可以寫成 `-nograph`，兩種寫法本專案都實測用過。

產品參數都不能省：PCB 少了 `-designer` 會停在「Product Choices」對話框，APD 少了 `-product` 會印 `No licenses available, exiting program.` 就結束。APD 可用的產品名稱與怎麼試，見 [docs/headless.md 的 1.1 節](docs/headless.md#11-apdmcm)。不要經過開始功能表捷徑用的 `apd.exe`，它會拿掉路徑的引號，而且不等 Allegro 結束。

照抄命令列之前先讀 [docs/headless.md](docs/headless.md)。平常用的 `allegro.ilinit` 在 headless 啟動時照樣會跑，它若會載入或同步程式碼（例如載入 ccbridge），批次都會受影響；有 `enable` 標記時，先啟動的 headless 行程還會佔住 `owner.lock`，讓之後開的 GUI 不能武裝。文件說明怎麼用 `HOME` 隔離，並附 PowerShell launcher（`.brd` 與 `.mcm` 都能跑）、SKILL harness 骨架、網路磁碟防護（防護的磁碟機要明確指定）與 extracta 的用法。

**啟動對話框自動處理。** 用腳本開 Allegro GUI 時，開板前可能被殘留的鎖檔、舊版板子升級提示或產品等級提示（SPMHDB-212）擋住。`tools/allegro_dialog_watch.ps1` 在 `allegro.exe` 啟動後立刻執行：鎖檔只在確定是本機殘留鎖、而且沒有別的 Allegro 在跑時才覆寫，升級提示按 Yes，SPMHDB-212 只在讀到的按鈕剛好只有一個 OK 時才按（Qt 對話框靠 OCR 讀到的字判斷，只排除 Cancel、Yes、No 這類已知的按鈕字），其他對話框只回報。按了沒關的對話框最多按 3 次，之後印 `STUCK`、不再按。Allegro 17.4 的對話框是 Qt 畫的，讀不到文字，所以腳本改用 OCR；17.2 的 SPMHDB-212 是 Win32 MessageBox（`#32770`），腳本直接讀控制項。MessageBox 的按鈕文字跟著 Windows 介面語言走，腳本只認 `OK` 與繁體中文 Windows 的 `確定`。規則與限制見 [docs/dialog-watch.md](docs/dialog-watch.md)。

**Qt 表單。** SKILL 程式的表單除了傳統的 `axlForm`，還可以用 `qtform/`，以 Qt Designer 畫 `.ui`，由 SKILL 用 `ipcBeginProcess` 啟動 Python／PySide6 行程顯示，事件照樣回到 SKILL 的 callback。附一個即時過濾 net 的示範（`qtnets`）。這是唯一需要 PySide6 的部分，用法與陷阱見 [docs/qtform.md](docs/qtform.md)。為什麼 `ipc*` 可以這樣用、卻不能當 bridge 的通道，見 [docs/why-not-ipc.md](docs/why-not-ipc.md)。

![Qt 表單示範：Net Browser 視窗，過濾欄是 ADDR*，清單顯示 53 條 net 中的 11 條](docs/img/qt-net-browser.png)

上圖只截了 Net Browser 視窗本身，取自在 Allegro 17.4 上以 Cadence 隨附的示範板 `demo.brd` 複本拍的畫面。當時 Net Browser 由 bridge 送出的請求（`axlShellPost("qtnets")`）開啟，過濾欄設成 `ADDR*`；直接在 Allegro 命令列輸入 `qtnets` 也一樣。

## ESP32-PICO-D4 雙層板範例

這是用這套工具做出的一塊完整板子，從網表一路做到可以交給嘉立創（JLCPCB）生產的製造檔，再跑走線阻抗與 IR drop 模擬。板子是 ESP32-PICO-D4 加 TPS61201 DC-DC、CH340C USB 轉 UART、USB-C 與板上天線（另留 U.FL），雙層 FR-4、1.6 mm、56 × 36 mm。

Allegro 17.2 S083 的步驟都以不開 GUI 的批次方式執行（`-nograph`，做法見 [docs/headless.md](docs/headless.md)），只有除錯時開過一次 GUI。寫 SKILL 之前先用 `allegro_doc`、`allegro_api`、`allegro_cookbook` 查過。過程中的坑寫進了 cookbook 的 `specctra`、`dfm`、`impedance`、`pdn`、`si`、`jog`、`silk` 七個主題，以及 `layer`、`cmgr`、`place`、`cline`、`via`、`shape`、`artwork`、`launch` 等主題裡 2026-12 加上的 17.2 條目。

| 步驟 | 做法 | 結果 |
|---|---|---|
| 建板、擺件 | 讀網表；疊構與嘉立創的線寬、線距、孔距寫進 Constraint Manager；SKILL 依座標擺件 | — |
| 走線、鋪銅 | RF、USB、DC-DC 等關鍵線用 SKILL 手拉，其餘交給 SPECCTRA 批次自動佈線；底層以 GND 鋪銅為主（另有短跳線與三條長線），上層電源鋪銅 | DRC 0，所有 net 都接通 |
| 走線清理 | 找出多餘的折角與台階，每處包一個 transaction，DRC 數不變才 commit；先前手改的 4 處也一併重現 | 改了 78 處，阻抗控制的 net 一段都沒動 |
| 絲印 | 照嘉立創絲印到露銅至少 0.15 mm 的規則剪零件框、搬極性記號；標號重擺、轉正 | 到露銅最近 6.0 mil（0.152 mm）以上，沒有絲印壓到開窗 |
| 製造檔 | Gerber RS274X 9 個檔（銅、防焊、絲印、錫膏各上下兩層，加板框），Excellon 鑽孔檔（槽孔寫成 G85） | 讀回製造檔檢查，0 個問題；另外四組各自寫程式量測，全部通過 |
| 走線阻抗 | Sigrity SPEED2000 Trace Check，`-b -tcl` 批次執行 | 見下方 |
| IR drop | Sigrity PowerDC，`-b -tcl` 批次執行 | 全部 PASS |

**製造檔疊圖。** 由出給嘉立創的 Gerber 與鑽孔檔畫成。紅色是上層銅，藍色是底層銅，紫色是兩層都有銅的地方，白色是上層絲印，黑色是鑽孔，灰綠色是沒有銅的板面。右上角是天線，周圍不鋪銅。

![ESP32-PICO-D4 雙層板的 Gerber 疊圖：上層銅、底層銅、上層絲印與鑽孔，右上角是天線](docs/img/esp32/board.png)

**絲印。** 嘉立創會把離露銅不到 0.15 mm 的絲印挖掉。這塊板用的 footprint，絲印框離銅只有約 0.1 mm，所以出圖前先自己剪。電容、電阻的框幾乎整個拿掉，極性條與 pin 1 點搬到合法的位置，C15、D1、D3 用線畫的 + / − 號拿掉。標號同時重擺、轉正，字高改成 32 mil；這比嘉立創建議的 40 mil 小，是看過取捨後選的（見 cookbook 的 `silk` 主題）。即使是 32 mil，仍有 27 個標號找不到離自己零件最近的位置，只留在組裝層，絲印上印 52 個；排針另外印上腳名。

![絲印改之前與改之後的上層對照：改之前標號重疊、有的倒過來，零件框貼著焊墊；改之後框剪開、標號轉正，印不下的標號拿掉，排針加印腳名](docs/img/esp32/silk-before-after.png)

**走線清理。** 每組左邊的紅線是改之前，右邊的青線是改之後。這六處裡，五處是把中途的小台階拉成共線，一處是進 via 或通孔焊墊的線改成先走一段直線、再轉 45° 進中心。每組上方的小字是偵測程式的紀錄（輪次、編號、net 名稱、規則代碼、偏移量）。

![走線清理前後對照：六處修改，左邊紅線是原本的走法，右邊青線是改過的走法](docs/img/esp32/route-cleanup.png)

**走線阻抗。** RF 的目標是 50 Ω 單端，算出來是 79.8～122.9 Ω，沒有一段接近。原因在走線本身。RF 線寬 10／20 mil，參考地在 56.3 mil（1.43 mm）介質底下的底層，上層旁邊又沒有連續的共面地；上層補共面地的話，20 mil 線配 4～6 mil 間隙約可到 56～62 Ω。RF 線最長約 135 mil，反射係數粗估約 0.24，要靠 π 網路與 VNA 實測調整。

USB 差動對的目標是 90 Ω，耦合段是 100.7 Ω，其他段更高。另有 13 段因為底層的 VBUS、CC2 線與 USB_DN 跳線把地切開，沒有參考面。USB 是 12 Mbps 全速，整對約 0.65 in，遠短於上升時間 4 ns 時約 4.5 in 的臨界長度；依這個粗估，阻抗偏差造成的反射影響很小。沒有參考面的那 13 段，回流路徑與 EMI 沒有另外分析或量測。

只看旁邊沒有共面地的段落，Allegro 的場解算器與 Sigrity 相差 0.4～0.7%。不過 Allegro 要先把底層設成 PLANE 才會當成參考面，原樣算 20 mil 的線會得到 159 Ω（見 cookbook 的 `si` 主題）。

![RF 走線的逐段阻抗：依 Sigrity 結果表畫在上層銅上，數字是 Sigrity 的值，介於 80 與 123 Ω 之間，目標是 50 Ω](docs/img/esp32/si-rf-impedance.png)

上圖由 Sigrity 輸出的逐段結果表畫成，數字都是 Sigrity 的值。下圖是 Sigrity 報告裡的原圖，只有其中一條線上色，顏色代表差動阻抗（藍色 100.7 Ω 是耦合段，紅色 174.7 Ω）；灰色段在報告裡沒有阻抗顏色。

![Sigrity 報告裡 USB 差動對的阻抗疊圖，色階從 100.7 到 174.7 Ω](docs/img/esp32/si-usb-diff.png)

**IR drop。** 3.3 V 供給 ESP32 0.5 A，判定標準 ±5%。最差的電源腳 U3.3 是 3.2064 V，壓降 93.6 mV，上限 165 mV；其中 VDD33A 這段銅（R5 到 ESP32 的七支電源腳）佔 57.5 mV。這個 PASS 只算板上的 IR drop：VRM 當成理想的 3.300 V，via 當實心銅柱、銅以 20 °C 計，電流平均分到七支腳。把 via 電鍍與 60 °C 算進去約 108 mV，0.5 A 全進 U3.3 再加上這兩項約 117 mV，都還在上限內。

兩張圖都是 PowerDC 自己畫的電壓分布（`sigrity::do pdcReport`），上方的標題列是另外加的。地回流那張的 0.52 A 是 3V3 的總負載（ESP32 0.5 A 加 CH340C 20 mA）。底層地上的電壓在 0.89～1.71 mV 之間；整段地回流約 1.8 mV，已經算在上面的 93.6 mV 裡。

![VDD33A 上層的電壓分布：R5 到 ESP32 七支電源腳，3.2064 到 3.2639 V](docs/img/esp32/ir-vdd33a.png)

![底層地的回流電壓分布：ESP32 地腳到 DC-DC（U1）的 PGND，0.89 到 1.71 mV](docs/img/esp32/ir-gnd-return.png)

## 驗證範圍

| 元件 | 驗證過的環境 |
|---|---|
| 讀寫通道 v1 | SPB 23.1／Allegro X APD，SPB 17.4／APD+（live `.mcm` session） |
| 讀寫通道 v2 | SPB 17.4：headless 與 live session，包含 2026-12-23 起的使用者資料夾、單一擁有者與 `design` |
| 讀寫通道 v2，25.1 | 只在 25.1 S050 headless 確認過能載入、武裝並回應一次請求（2026-12-23），沒有做其他驗證 |
| 讀寫通道 v2，17.2 | 2026-12-23 的改版沒有在 17.2 上重測 |
| qtform | SPB 17.4 |
| 啟動對話框偵測 | SPB 17.4-2019 S024（Qt 對話框，用 OCR）；SPB 17.2-2016 S083（`#32770` 對話框，讀控制項，只處理 SPMHDB-212） |
| v2 在 23.1，qtform 在 23.1、25.1 | 未驗證 |

新舊版可以交叉使用：新的 Python 配 v1 SKILL、舊的 Python 配 v2 SKILL 都能運作，細節見 [docs/bridge-v2.md](docs/bridge-v2.md) 的「新舊交叉」。

## 文件

| 文件 | 內容 |
|---|---|
| [docs/bridge-v2.md](docs/bridge-v2.md) | v2 協定：檔案、請求與回應格式、四種判定、逾時診斷、部署與回復、殘留風險 |
| [docs/deploy.md](docs/deploy.md) | 註冊的命令、執行期位置、`pcbenv` 會被覆寫的陷阱、傳輸契約與 `enable` 的安全說明 |
| [docs/limits.md](docs/limits.md) | 使用上的限制、`dbid:removed`、觸發字串的選擇 |
| [docs/troubleshooting.md](docs/troubleshooting.md) | 症狀對照表 |
| [docs/req-check.md](docs/req-check.md) | 送出前的請求守門 `req_check.py` |
| [docs/knowledge.md](docs/knowledge.md) | 知識來源、查證順序、為什麼要 `allegro_api` |
| [docs/why-not-ipc.md](docs/why-not-ipc.md) | 為什麼 bridge 不用 `ipc*` |
| [docs/headless.md](docs/headless.md) | 不開 GUI 批次執行 Allegro／APD |
| [docs/dialog-watch.md](docs/dialog-watch.md) | 啟動對話框自動處理 |
| [docs/qtform.md](docs/qtform.md) | Qt 表單 |

<details>
<summary>檔案一覽</summary>

| 檔案 | 內容 |
|---|---|
| `skill/ccbridge.il` | SKILL 端，註冊 5 個 Allegro 命令 |
| `mcp_server.py` | MCP stdio server（純 Python 標準函式庫，無相依） |
| `allegro_eval.py` | CLI 與核心 transport |
| `bridge_io.py` | client 端的檔案 I/O：原子寫入、`client.lock`、讀 SKILL 寫的檔案 |
| `req_check.py` | 請求檔守門，`allegro_eval` 送出前自動呼叫，也可單獨當 CLI 用 |
| `sendcmd.py` | 送單一 Allegro console 命令 |
| `cadence.py` | 安裝路徑偵測，唯一知道 Cadence 裝在哪的地方；`allegro_eval`、`indexer`、`mcp_server`、`cookbook` 都向它問路 |
| `cookbook.py` | 配方庫（`allegro_cookbook` 工具的內容） |
| `indexer.py` | 索引產生器：掃描你自己的 SKILL library 資料夾與 Cadence 官方範例（唯讀）產生 `usage_index.json`；加 `--api-index` 時透過 bridge 從執行中的 Allegro 產生 `api_index.json`。兩個檔都不入庫 |
| `batchdoc.py` | 從本機安裝的 `share/pcb/batchhelp` 產生批次程式參考，放進 `CCBRIDGE_GUIDE_DIR`（預設 `docs/local/`，不入庫）給 `allegro_guide` 讀 |
| `qtform/` | Qt 表單：SKILL 端、Python host、示範與測試 |
| `tools/allegro_dialog_watch.ps1` | 啟動對話框自動處理，附離線測試 |
| `tests/` | 離線測試與 17.4 真實回應的位元組（`tests/fixtures/real17_4/`；探測用的 IO 目錄路徑換成了 `<TEMP>`，其餘原樣保留） |
| `docs/` | 上表的文件與插圖；`docs/local/` 是放你自己手冊的地方，不入庫 |

`cookbook.py` 與本機產生的 `api_index.json`、`usage_index.json` 是知識資產，`qtform/` 與 `tools/` 是獨立的配套工具，其餘是管道本身。

</details>

## 授權

本專案以 Apache License 2.0 授權，全文見 [LICENSE](LICENSE)，另見 [NOTICE](NOTICE)。

Cadence、Allegro、OrCAD、Sigrity、PowerDC、SPEED2000、Claude、Claude Code、Qt、Silicon Labs、EFM32 是各自所有者的商標或註冊商標，文中提到的其他產品名稱也可能是。本專案與 Cadence、Anthropic 都沒有隸屬關係，也沒有得到它們的贊助或背書。

`docs/img` 裡有些圖顯示 Cadence 軟體的畫面或經它讀出的設計資料，或是用 Cadence 軟體的輸出做成（逐檔清單見 [NOTICE](NOTICE)）；其中屬於 Cadence 的內容只作說明用途，不在 Apache License 2.0 的授權範圍內。測試與文件裡引用的 Cadence 訊息文字也一樣。
