# 知識來源與查證順序

## 查證順序

1. **`allegro_doc`** — 官方原文，最權威；取自 `cadence.py` 偵測到的安裝（設了 `CDSROOT` 就用它，否則用 `C:\Cadence` 底下名稱排序最後的那一個），不一定是執行中 session 的版本，輸出標頭會標出來源安裝
2. **`allegro_api`** — 存在性 + 執行中 session 的真實簽名
3. **`allegro_lib`** — 有沒有現成 helper 可用
4. **`allegro_cookbook`** — 經驗與陷阱（非權威）

## 配方庫的主題

`allegro_cookbook` 有 `basics`，加 44 個主題：`syntax`、`line`、`cline`、`shape`、`shape-edit`、`via`、`select`、`delete`、`units`、`report`、`batch`、`cmgr`、`drc`、`net`、`register`、`perf`、`symbol`、`padstack`、`print`、`dbid`、`rollback`、`place`、`geometry`、`layer`、`highlight`、`text`、`form`、`shellpost`、`gui`、`launch`、`ilinit`、`env`、`process`、`techfile`、`artwork`、`downrev`、`test`、`specctra`、`dfm`、`impedance`、`pdn`、`si`、`jog`、`silk`。

`symbol` 與 `padstack` 兩個主題是在 17.2-2016 S083 上以 headless 方式實測（2026-10-29），不是在 23.1 上探測的；這兩個條目帶自己的 `release`，標頭顯示 17.2，不是全域的 SPB 23.1。

`shape`、`shape-edit`、`via`、`select`、`units`、`report`、`batch`、`cmgr`、`drc`、`perf` 十個主題的 `verified` 在 2026-12-21 於 Cadence 範例板上以 25.1 S050 headless 重測過，這十個主題的 `release` 也一併標出 25.1 S050 的重測。

`print` 到 `test` 的 19 個主題，以及前面各主題後段新增的條目，整理自 2026-09～11 在 17.2、17.4、23.1、24.1、25.1 上的實測紀錄，GUI 與 headless 都有。每一條結尾都有自己的證據標記：日期、實測程度（實測、實測一次、官方文件、推論），以及紀錄有記載時的版本與 GUI 或 headless。只由這類條目組成的主題，`release` 寫「各條標註」並列出標記提到的所有版本；既有主題的標頭仍是原本配方的版本，`render()` 會多印一行，說明帶標記的條目以標記為準。判斷一條能不能信，看它自己的標記。

`specctra`、`dfm`、`impedance` 三個主題，以及 2026-12 加在 `layer`、`cmgr`、`place`、`padstack`、`symbol`、`cline`、`via`、`shape`、`batch`、`artwork`、`jog` 後段的 17.2 條目，整理自 README 的 ESP32-PICO-D4 範例板（2 層 FR-4）在 17.2 S083 上全程 headless 的建板過程（2026-12-02～03）：從 netlist 建板、擺件、手拉關鍵線、SPECCTRA 自動佈線、鋪銅到出 Gerber 與鑽孔檔。`impedance` 全部與 `dfm` 前段沒有證據標記：內容是嘉立創（JLCPCB）的製程規則、阻抗計算器的設定，以及這塊板據此選的值。嘉立創的數字是 2026-12-02 查到的，下次用前要再查一次。

`pdn` 主題整理自同一塊板用 17.2 附帶的 Sigrity PowerDC 批次跑靜態 IR drop 的過程（2026-12-03）：Tcl 指令、VRM 與 sink 的寫法、Tcl 建的串聯 0R 不通時怎麼在零件處拆段、結果 XML 怎麼讀，以及會把斷路判成 Pass 之類的坑。後段幾條講網路多時取消選取很慢、改成只轉帶 VOLTAGE 的網路、`spdif_option` 會改到使用者登錄檔，以及 Excel 結果與報告圖。再後面補的條目（2026-12-03～07）有幾條來自同一塊 2 層板（改用 `pdcReport` 出圖、報告的 IE 對話方塊、文字匯出漏掉細走線、UI 自動化需要 PowerDC 視窗可見），其餘是批次操作 PowerDC 時記下的：出圖耗時、求解進度與檔案大小、同帳號同時跑時共用的登錄檔設定、路徑與網路名的特殊字元、改名後撞名、17.2 附的 PowerDC 只確認過能讀 17.2 格式的板（直接開 17.4 格式的板沒有試，所以先降版）、短路、sink 與逐顆球的電壓差、理想 VRM 看不出部分斷路，以及幾個 VRM 共用地時的參考點。每一條坑都帶證據標記。

`si` 主題整理自同一塊板用 17.2 附帶的 SPEED2000（SPDLinks 加 SPDGEN）批次跑 ERC Trace Check、算 RF 與 USB 走線阻抗的過程（2026-12-03）：轉檔與 Tcl 指令、差動對與網路群組、九種結果 CSV 與報告疊圖怎麼拿，以及開檔會跳對話框、畫疊圖的指令壞掉、Allegro 的 SKILL 阻抗函式在兩層板上不認底層地之類的坑。結果和 Allegro 場解算器、微帶線公式交叉核對過。每一條坑都帶證據標記。

`jog` 與 `silk` 兩個主題整理自同一塊板出圖前的兩次修改（2026-12-03），Allegro 的步驟都在 17.2 S083 上以 `-nograph` 執行（除錯時開過一次 GUI）。`jog` 是清理走線多餘的折角：偵測規則、用 SKILL 整條重建 cline、每處一個交易並以 DRC 守門，以及 `axlDeleteObject` 給線段會刪掉整條 path、改過之後 `net->branches` 不會更新等坑。`silk` 是照嘉立創絲印到露銅至少 0.15 mm 的規則，剪零件的絲印框、搬極性記號、改字型與轉正標號，以及出 Gerber 後量絲印到露銅距離時光柵會漏掉的地方。同一批修改另在 `launch` 補了兩條（`-s` 給相對路徑會閒置到逾時、逾時後沒停會用舊板出檔），`cline` 有一條加了指向 `jog` 的說明。每一條坑都帶證據標記。

## 知識來源

| 來源 | 內容 |
|---|---|
| `api_index.json` | 執行中 session 裡全部的 `axl*` 符號，由 `python indexer.py --api-index` 透過 bridge 從你自己的 Allegro 產生（不入庫） |
| `usage_index.json` | 你自己的 SKILL library 與 Cadence 官方範例裡的 API 呼叫點與 helper，由 `python indexer.py` 產生（不入庫） |
| `<安裝根目錄>\share\pcb\examples\skill\DOC\FUNCS` | 官方逐函式參考，**份數隨版本而異**（17.4 為 833、23.1 為 858） |
| 同上 `DOC\QIR\CHANGE` · `NEW` | 增量版本（QIR）累積的變更 47 個 · 新增 46 個 API（歷次累積，不是這一版才有） |
| `CCBRIDGE_GUIDE_DIR`（預設 `docs/local/`）裡的手冊 | 選用。你自己準備的 Cadence 手冊，`allegro_guide` 從這裡讀；`batchdoc.py` 也把本機安裝的批次程式說明整理成參考檔放在這裡。這個資料夾不入庫；改用別的位置時請放在 repo 以外。這些手冊的文字會經 MCP 交給 AI 模型，使用前先確認 Cadence 的授權條款與所屬單位的 AI／資料政策 |

`<安裝根目錄>` 由 `cadence.py` 在執行時偵測，不寫死版本 —— 那個目錄名是安裝時決定的，不一定是 `SPB_<版號>` 這種寫法，所以不能只找 `SPB_23.1` 或 `SPB_*`。`cadence.py` 掃 `C:\Cadence\` 底下的資料夾、跳過升級留下的 `_old`、取名稱較新的一個；裝在別處則設 `CDSROOT`。

三個版本（17.2／17.4／23.1）的 121 個 .il 範例內容幾乎一致 — 17.4 與 23.1 位元組完全相同，17.2 僅 2 檔不同。所以只索引本機安裝的那一份。差異在 DOC 文字量（956／973／989）。

重建索引：

```bash
python indexer.py --stats                   # usage_index.json（掃 CCBRIDGE_LIB_APD、CCBRIDGE_LIB_PCB 與官方範例）
python indexer.py --api-index [--iodir <dir>]   # api_index.json（Allegro 要開著，bridge 要通）
```

## 為什麼要 `allegro_api` 而不是只查舊版文件

實測 SPB 23.1，舊版官方文件列出的 `axlDBCreateBoundingShape` 已不存在；而 `axlDBDelete`、`axlReport`、`axlDBGetDRC`、`axlPolyToDB`、`axlPolyAnd/Or/Sub`、`axlAddSelectNet`、`axlDBMoveObject`、`axlExportSubDrawing` 這些看似合理的名字**從來就不存在**。正確的是 `axlDeleteObject`、`axlReportGenerate`、`axlDRCItem`、`axlPolyOperation`、`axlTransformObject`。

`arglist(getd('fn))` 對 builtin 會給出**真實參數名**（例如 `axlDBCreateLine` → `(points @optional width layer netName parent font)`），比文件可靠。`api_index.json` 是 `indexer.py --api-index` 透過 bridge 在執行中的 session 跑 `listFunctions("^axl")` 得到的 `axl*` 符號清單，只對產生它的那個 Allegro 版本有效，換版本要重新產生；檔案不存在時，`allegro_api` 會提示怎麼產生。
