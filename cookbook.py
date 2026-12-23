"""Curated Allegro SKILL recipes and gotchas, served by the allegro_cookbook MCP tool.

Most SKILL signatures below were probed live with arglist(getd('fn)) against a
running SPB 23.1 session rather than copied from the vendor PDF. Each topic's
"verified" field and each tagged gotcha say where that content comes from
(live probe, Cadence documentation or examples, field notes, or inference);
entries in the non-SKILL topics (PowerDC/SPEED2000 Tcl, SPECCTRA, Win32) also
say when something was not tested. Some older names no longer exist
(axlDBCreateBoundingShape) and several plausible names never did (axlDBDelete,
axlReport, axlDBGetDRC). Confirm anything not listed here with the allegro_api
tool rather than guessing.

To extend: add an entry to RECIPES. Keep "verified" honest -- it is the whole
point of the file. A recipe verified on another release carries its own
"release" key (the symbol and padstack topics were measured on 17.2), and
render() prints that instead of RELEASE.

Gotchas collected from field notes across releases (print, dbid, rollback and
the other topics after padstack, plus the later gotchas of the older topics)
end with their own evidence tag in full-width parentheses: the date, how
strongly the point was established (measured, observed once, vendor docs, or
inferred), and the release and GUI or headless mode where the notes record
them. Topics made only of such gotchas say 各條標註 in their "release" key,
which lists every release their tags mention. In the older topics the header
still describes the original recipe, so render() adds a line saying that the
tagged gotchas go by their own tags. The dfm and impedance topics open with
fab-house reference values (JLC rules and impedance-calculator settings, with
the date they were looked up, plus the values one board chose from them) that
carry no tag; any tagged gotchas follow them.
"""

from __future__ import annotations

import os
import re

import cadence

# Provenance, not a path: the default release for topics without their own
# "release" key, where most signatures were probed against a live 23.1 session
# (each topic's "verified" field gives the actual source). Detecting this from
# the installed tree would make the file claim it was verified on whatever
# release happens to be on the machine reading it.
RELEASE = "SPB 23.1 (Allegro X APD)"

_BASICS = """\
# 每次呼叫前必讀

## 1. dbid 不跨呼叫存活  ★最容易誤判的坑
每次 allegro_eval 是獨立的 SKILL 執行。上次回傳的 dbid,這次印出來是
`dbid:removed` -- 那只表示 **handle 失效**,不代表物件被刪除,物件在不在要用鍵值重查。

不要因為看到 dbid:removed 就以為寫入被復原了。要跨呼叫指涉物件,存
**座標 / net 名 / property** 等可重查的鍵值,或用 selection API 重抓。

要在自己的資料結構之間比對同一筆項目,用 `eq` 比**自己的** record(entry->info),
不要比 dbid。另有第二種失效:同一次呼叫內物件被**重建**(DRC marker、ratsnest、
drcupdate)-- 那才是物件真的沒了,見 drc 主題。
GUI 下還有第三種：計時器回呼（包括 bridge 自己的輪詢器）或互動等待插進來時，
同一次呼叫內先取得的 dbid 也會失效，headless 測不出來，見 dbid 主題。

## 2. DB 寫入包 transaction
    mark = axlDBTransactionStart()
    ... 建立 / 修改 ...
    axlDBTransactionCommit(mark)
axlDBTransactionCommit(x_integer) 只吃 start 回傳的 mark。
出錯要退回用 axlDBTransactionRollback(mark),單步退用 axlDBTransactionOops(mark)。
rollback 撤不回 axlDBChangeDesignUnits 與 axlShellPost 送出的命令，見 rollback 主題。

## 3. 錯誤行號有 2 行位移
回應裡的 `req.il at line N` 對應你送出的第 N-2 行(bridge 前置 2 行 wrapper)。

## 4. Find filter 是使用者的 UI 狀態
用 axlSetFindFilter 縮小範圍後,務必還原:
    axlSetFindFilter(?enabled list("all") ?onButtons list("all"))
要還原成使用者原本的設定、而不是全部開啟，做法見 select 主題。

## 5. readOnly 是紅鯡魚
axlDBGetDesign()->readOnly = t 的意思是「能否用 dbid->x = value 直接改屬性」,
**與檔案唯讀無關**。官方 SKILL 文件有明確定義。

## 6. 探查優先於猜測
    getd('axlSomething)              ; 存在?
    arglist(getd('axlSomething))     ; 真實參數名(builtin 給實名)
    axlDBGetDesign()->??             ; 物件全部屬性

工具順序:allegro_doc(官方原文) → allegro_api(存在性 + 真實簽名)
→ allegro_lib(既有 helper) → 本 cookbook(陷阱)。

## 7. 官方文件就在硬碟上
    @EXAMPLES@\\
        DOC\\FUNCS\\<fn>.txt      @NFUNCS@ 份逐函式參考,取自偵測到的安裝
        DOC\\QIR\\CHANGE\\        增量版本累積**變更**過的 API(47 個)
        DOC\\QIR\\NEW\\           增量版本累積**新增**的 API(46 個)
        FAQ\\faq.txt
        <topic>\\*.il            121 個官方範例
    @BATCHHELP@\\<tool>.txt
                                 32+ 支批次程式的命令列參數(見 batch 主題)
以上路徑在執行時偵測，不是寫死的版本；印出 <未偵測到安裝> 表示沒有找到安裝。
安裝目錄名由安裝程式決定(17.4 落在 Cadence_SPB_17.4-2019),寫死任一拼法
在別台都會落空。裝在 C:\\Cadence 以外則設 CDSROOT。
17.2 / 17.4 / 23.1 三版的 .il 範例內容幾乎一致（17.4 與 23.1 位元組相同），
所以索引偵測到的這一份即可；差異在 DOC 的文字量（FUNCS 頁數 833 / 858 不等）。

## 8. 語言層陷阱(非 axl*)
cond 的 test 必須**剛好一個**自封閉表達式:複合中綴 `((a == b && c) body)`,
已是函式呼叫則不加括號 `(pcreMatchp(p s) body)`。寫錯會得到 `eval: not a function`。
cons / assoc / outfile / fprintf 的坑見 allegro_cookbook(topic="syntax")。
板上文字含 % 時 axlMsgPut、fprintf 會中止，格式字串的坑見 allegro_cookbook(topic="print")。
"""


def _fill(text: str) -> str:
    """Point section 7 at the install this machine actually has.

    Section 7 exists to say "the official docs are already on your disk, go
    read them", which fails the moment the path it prints does not exist. The
    page count is measured for the same reason: it is release-specific, and a
    number that disagrees with the tree undermines the section it appears in.

    Nothing is installed -> the placeholder still shows the expected shape, so
    the reader can tell a missing install from a wrong path.
    """
    absent = os.path.join(cadence.BASE, "<未偵測到安裝>")
    pages = cadence.count(cadence.FUNCS)
    return (text
            .replace("@EXAMPLES@",
                     cadence.find(cadence.EXAMPLES) or os.path.join(absent, cadence.EXAMPLES))
            .replace("@BATCHHELP@",
                     cadence.find(cadence.BATCHHELP) or os.path.join(absent, cadence.BATCHHELP))
            .replace("@NFUNCS@", str(pages) if pages else "?"))


BASICS = _fill(_BASICS)

RECIPES: dict[str, dict] = {
    "line": {
        "title": "畫 line / path(非連通性)",
        "verified": "建立並存活確認 (2026-07-31)",
        "signatures": [
            "axlDBCreateLine(points [width] [layer] [netName|'line] [parent] [font])",
            "  -> ((dbid ...) drcFlag)   drcFlag=t 表示產生了 DRC",
            "axlDBCreateRectangle(bBox [fill] [layer] [netname] [parent])",
            "axlDBCreateCircle(location [width] [layer] [parent])",
        ],
        "code": """\
mark = axlDBTransactionStart()
r = axlDBCreateLine(list(0:0 9000:0) 25 "ETCH/TOP" 'line)
axlDBTransactionCommit(mark)
r""",
        "gotchas": [
            "第 4 引數傳 'line 會強制建立單純 path;不傳則在 ETCH layer 上會嘗試建 cline。",
            "n 個點產生 n-1 段。座標為 user units 絕對值。",
            "ETCH layer 永遠不能有 fonted line。",
            "回傳是 list(dbid列表 drc旗標),不是單一 dbid -- 取物件要 car(car(r))。",
            "用 SKILL 在板上建測試物件時，座標要落在 drawing extents 之內；"
            "建之前先用 alltypes 框選確認那塊區域是空的。範圍不夠時的放大方法見 symbol 主題的 axlDBCh"
            "angeDesignExtents。（17.4 headless 實測一次，筆記日期 2026-11-16）",
        ],
    },
    "cline": {
        "title": "畫 cline(連通性導線)",
        "verified": "行為確認 (2026-07-31):空 design 下退化為 netless path",
        "signatures": [
            "axlDBCreateNet(netName) -> dbid  (已存在則回傳既有的)",
            "axlDBCreateLine(points [width] [layer] [netName] ...)  不傳 'line",
            "axlDBAssignNet(obj net [...])",
        ],
        "code": """\
mark = axlDBTransactionStart()
net = axlDBCreateNet("VDD")
cl  = axlDBCreateLine(list(0:0 9000:0) 25 "ETCH/TOP" "VDD")
axlDBTransactionCommit(mark)
cl""",
        "gotchas": [
            "★ cline 無法自己維持 net。資料庫中必須已經有帶該 net 的物件(pin/pad/via)可連,"
            "否則只會得到 netless path,o->net 為 nil。空 design 做不出真 cline。",
            "多段 cline + via 要**依連通順序**加入:先加接到 pin 的那段。"
            "亂序會讓中間段接錯 net。",
            "netName 只是 tie-breaker,用於 cline 可能連到多個 net 時決定歸屬。",
            "SKILL 建的走線，端點要落在 pin 的點（`pin->xy`）上才算接上。端點在焊"
            "墊範圍內但偏離中心（偏 6 mil，或停在大焊墊裡面），DRC 0，`net->rats"
            "nest` 那條 rat 卻是 `pinsConnected nil`。端點落在同網路另"
            "一條走線的中段（T 接）會接上。檢查連通看每條 rat 的 `->pinsConnect"
            "ed`，不要只看 DRC。（17.2 S083 headless 實測，2026-12-"
            "02）",
            "同一個 session 裡改過某個網路的銅（刪過線段或加過線）之後，再找同網路的線段和 "
            "via 會找不到。找法是走 `net->branches` 底下的 path 與 via"
            "，用端點座標比對（容差 0.01 mil）；要找的東西離剛才改的地方很遠也一樣找不到。逐"
            "段「找到就刪」時，刪掉第一段後，同一條 cline 剩下的段也找不到了（四段只刪到一段，"
            "新線因此長在舊線旁邊）。是 branches 變了還是座標變了，沒有查清。jog 主題後來查到兩件"
            "相關的事：改過之後 branches 不會更新，以及 axlDeleteObject 給線段會刪掉整條 path。"
            "這兩件看來都解釋不了這裡的「舊線還在」與「很遠的也找不到」，原因仍不清楚；但因為整條會被"
            "刪掉，只想改一截時要整條重建，下面的做法只適合整條都要換掉的線。做法：sess"
            "ion 一開始先把每一筆修改要刪的物件都找齊，再逐筆 `axlDeleteObject("
            "list)`、加新線；有一筆找不到就不加那筆的新銅，記錄並停下。（17.2 S083 h"
            "eadless 實測，2026-12-03）",
        ],
    },
    "shape": {
        "title": "畫 Shape ★ 走 polygon,不是直接給點",
        "release": "SPB 23.1；25.1 S050 headless 重測（2026-12-21）",
        "verified": "Cadence 範例板實測（25.1 headless，2026-12-21）：對 etch path 呼叫 axlPolyFromDB 回傳 polygon 列表，"
                    "把 car(poly) 傳給 axlDBCreateShape 建得出 shape；改傳點列表會被拒絕"
                    "（WARNING: Object should be either an r_path or an o_polygon）。"
                    "cadr(poly) 第二區域的情況沒有測到（那次的列表只有一個元素）；"
                    "用頂點算銅面積那條是推論，以合成測試核對（2026-12-15）",
        "signatures": [
            "axlDBCreateShape(o_polygon g_fill t_layer t_netName)   ← 主力,吃 polygon dbid",
            "axlDBCreateOpenShape(l_path g_fill t_layer)            未閉合輪廓",
            "axlDBCreateCloseShape(segs [...])",
            "axlDBCreateRectangle(bBox [fill] [layer] [netname] [parent])",
            "axlPolyFromDB(dbid ?endCapType ...)  -> **polygon 列表**",
            "axlMakeDynamicsPath(l_segs) 由座標組 path",
        ],
        "code": """\
poly = axlPolyFromDB(clineDbid ?endCapType 'ROUND)
if( poly then
    axlDBCreateShape(car(poly) t "BOUNDARY/TOP" netName)
    when( cadr(poly) axlDBCreateShape(cadr(poly) t "BOUNDARY/TOP" netName))
)""",
        "gotchas": [
            "★ axlDBCreateShape 的第一個引數是 **polygon dbid**(來自 axlPolyFromDB / axlPolyOperation),"
            "不是點列表。要由座標建立請先 axlMakeDynamicsPath 再 axlPolyFromDB。",
            "★ axlPolyFromDB 回傳的是**列表**：car 是主輪廓，cadr 可能是第二區域。"
            "有第二區域時兩個都要建，只取 car 會漏掉（第二區域這部分是推論，沒有實際測到）。",
            "axlDBCreateOpenShape 的形式是 (path t \"LAYER/SUBCLASS\"),"
            "例如 \"PACKAGE GEOMETRY/PLACE_BOUND_TOP\"。",
            "axlDBCreateBoundingShape 在 17.4 的官方文件裡有，但 23.1 已**不存在**。",
            "★ `p = axlGetParam(\"shapeDynamic\")` 改了別的欄位再 `axlSetParam(p)`，"
            "thermalWidthUseFixed 會變成 t（設 nil 讀回來仍是 t）；"
            "如果 thermalWidthFixed 是 0.0，重新鋪銅後散熱連接線全變成 0 寬。"
            "Gerber 上被 film 的 undefined line width 蓋掉看不出來，"
            "要用 extracta 看 ETCH 線段的寬度。對策是在同一次明確設定 thermalWidthFixed。"
            "（17.4 S024 headless 實測，2026-11-17）",
            "shapeDynamic 的 areaSuppress 是長度，平方後才是面積門檻（預設 0.635 mm，"
            "約 0.40 mm²）；要清掉較大的孤島就照這個關係換算後調大。"
            "（17.4 S024 headless 實測，2026-11-17）",
            "★ 同一個 session 裡 `axlShapeDynamicUpdate(nil t"
            ")` 之後馬上讀 `net->unconnected`，GND 還是鋪銅前的數字（58）"
            "；存檔、重開再讀才是 3。鋪銅之後的連通數一定要在新開的 session 讀。（17.2"
            " S083 headless 實測，2026-12-02）",
            "動態鋪銅的邊界剛好落在 route keep-in 上，會出 `Shape to Rou"
            "te Keepin Spacing`；往內縮 1 mil 就好。（17.2 S083 h"
            "eadless 實測，2026-12-02）",
            "判斷一片鋪銅是不是孤島：`axlDBGetConnect(shape t)` 回傳的物件"
            "裡，有沒有 objType 是 pin、via、path 的；一個都沒有就是孤島。（17"
            ".2 S083 headless 實測，2026-12-03）",
            "刪鋪銅孤島：`car(axlPolyExpand(car(axlPolyFromDB(i"
            "sland)) 2.0 'NONE))` 取外形並擴 2 mil（兩支都回傳清單，要取 "
            "car），在它所屬的動態形狀上 `axlDBOpenShape(boundary nil"
            ")`、`axlDBCreateVoid(opened poly)`、`axlDBCrea"
            "teCloseShape(opened)`，結果等於 Shape > Delete Is"
            "lands 留下的手動挖空。★ 每個孤島的外形都要在開任何形狀之前讀好：`axlDBOp"
            "enShape` 會拿掉那個動態形狀的填充，之後對孤島呼叫 `axlPolyFromDB"
            "` 只得到 nil（第一次 35 個挖空全部失敗）。挖完重新填充時可能又冒出一小片，要再"
            "跑一輪。（17.2 S083 headless 實測，2026-12-03）",
            "17.2 headless 下 `axlDBGetShapes(\"BOUNDARY\")`"
            "（只給 class）拿不到動態形狀的邊界，要分開叫 `\"BOUNDARY/TOP\"`、`"
            "\"BOUNDARY/BOTTOM\"`；`axlDBGetShapes(\"ETCH\")` "
            "則拿得到。（17.2 S083 headless 實測，2026-12-03）",
            "★ 動態鋪銅參數 `axlGetParam(\"shapeDynamic\")->areaS"
            "uppress`（Suppress shapes less than）不能拿來刪孤島：設"
            "成 80 mil 時，連有接東西的小片也刪了（有接的片數 105 → 24），還斷了兩條"
            " GND。改參數前後各數一次有接的片數，少了就停。（17.2 S083 headless"
            " 實測，2026-12-03）",
            "兩種網路的動態鋪銅重疊時，優先序高的那片留下，另一片自動讓開。`axlShapeRais"
            "ePriority(dyn)` 把一片提到該層最高，已經最高時回 -1。這塊板剛建好的電"
            "源鋪銅 14 片裡 13 片回 -1，重疊處的 GND 鋪銅照樣讓開。電源鋪銅不要把 G"
            "ND 焊墊圍起來，否則那顆焊墊上層會跟地斷開、只剩 via；這塊板是事先把這種片拿掉，沒"
            "有實際做出來看。（17.2 S083 headless 實測回傳值與 GND 讓開；優先"
            "序的作用出自 FUNCS，圍住焊墊的後果是推論，2026-12-03）",
            "★ 把 `axlPolyFromDB` 的多邊形畫成 SVG：`poly->vertices` 每個是 `((x y) r)`，"
            "r 描述「上一個頂點到這個頂點」那條邊，第一個頂點的邊從最後一個頂點出發；r = 0 是直線，"
            "否則是半徑 |r| 的弧。正負號是弧在**圓心的左邊（+）或右邊（−）**（x 方向），"
            "跟走向無關、也不是弦的哪一側；弧都切在象限邊界、不超過 90°，所以兩個候選圓心裡，"
            "弧中點 x 在圓心左／右符合正負號的那個就是。照這個規則選圓形開孔的弧，"
            "選出的圓心全部是真正的圓心。外框與開孔的走向不固定：要用 nonzero 填色，"
            "先把外框轉成逆時針、開孔轉成順時針（反轉頂點時，每個 r 要跟著它的邊走）。"
            "（17.2 S083 headless 實測，2026-12-04）",
            "`axlPolyFromDB(shape ?xhatch t)` 在 17.2 可以用：網格銅皮回傳網格本身，"
            "實心銅皮照常回傳外形與開孔；不認得這個關鍵字的版本可用 `errset` 包起來，"
            "失敗再退回不帶參數的呼叫。（17.2 S083 headless 實測，2026-12-04）",
            "鋪 GND 的同一個 session 裡，不要用 `pinsConnected` 判斷 GND 的飛線：這塊板鋪完銅接著在同一個 session 讀，GND 的 66 條飛線 "
            "`pins` 全是 nil、`pinsConnected` 也全是 nil，什麼都說不出來（訊號網路的飛線照常列出兩端的腳；為什麼是 nil 沒有查清）。"
            "後來重新佈線、手改過的那一版存檔、重新開檔之後讀，GND 飛線兩端都是腳，`pinsConnected` 就能用：66 條裡 3 條是 nil，補上 GND via 之後是 0。"
            "`net->unconnected` 也要重開後讀，同一個 session 裡讀到的是鋪銅前的數字，見上面 `axlShapeDynamicUpdate` 那條。"
            "（17.2 S083 headless 實測，2026-12-02；重開後的部分 2026-12-03）",
            "電源鋪銅的範圍要先定，不是能鋪就鋪。這塊板的做法：只從該網路自己的上層銅往外長，最多 40 mil；離其他網路的銅留鋪銅間距加 1 mil"
            "（10 + 1 = 11 mil），離 GND 的銅與開關節點留 30 mil；連通片裡若有洞包著 GND 的銅就整片不鋪（會讓那顆 GND 焊墊在上層"
            "跟地斷開、只剩 via，這個後果是推論，沒有實際做出來看，見上面優先序那條）。有些區域乾脆不鋪：升壓轉換器的輸出區"
            "（輸出端是脈衝電流，輸出電容的 GND 要在上層短短接回 PGND，電源鋪銅蓋上去會破壞這條回路）、USB 差動對、RF、天線、MCU 本體。"
            "（17.2 S083 headless 實測鋪出的結果，輸出區的取捨是設計分析，圍住焊墊的後果是推論，2026-12-03）",
            "用 `axlPolyFromDB` 的頂點算銅面積時，弧邊要另外加上或減去弓形面積 r²/2·(θ − sin θ)。"
            "只拿頂點做鞋帶公式，四段 90° 弧組成的圓形開孔會被算成 2r²，比 πr² 少 36%，"
            "電源面上幾百個 antipad 加起來差很多。弧的圓心照前面畫 SVG 那條的規則選，"
            "弓形落在弦的哪一側決定加或減。外框面積減掉各開孔的面積才是銅；同一層的銅皮和走線會重疊，"
            "相加只適合拿來比哪一層的銅多，不是精確面積。"
            "（推論，以合成的方形與四段弧圓形開孔核對，誤差 0.1% 以內，2026-12-15）",
        ],
    },
    "shape-edit": {
        "title": "編輯 Shape / void / 布林運算",
        "release": "SPB 23.1；25.1 S050 headless 重測（2026-12-21）",
        "verified": "Cadence 範例板實測（25.1 headless，2026-12-21）：axlPolyOperation 回傳列表，逐一元素建 shape 可行；"
                    "polygon 與自己做 'ANDNOT 回傳 (nil)（裝著一個 nil 的列表，不是 nil）；axlPolyToDB、axlPolyAnd、axlPolyOr、axlPolySub 都沒有定義"
                    "（getd 回傳 nil）",
        "signatures": [
            "axlPolyOperation(polyA polyB s_op) -> **polygon 列表**   op:'AND 'ANDNOT ...",
            "axlPolyOffset(poly l_amount [s_style]) / axlPolyExpand / axlPolyTrim / axlPolyRotate",
            "axlPolyErrorGet()  運算失敗時取錯誤",
            "axlDBCreateVoid(shape voidShape) / axlDBCreateVoidCircle(shape location [width])",
            "axlShapeDeleteVoids(shape) / axlShapeMerge(a b c) / axlShapeAutoVoid(shape [mode])",
            "axlShapeDynamicUpdate / axlShapeChangeDynamicType / axlShapeRaisePriority",
        ],
        "code": """\
poly0 = axlPolyFromDB(myPath)
foreach( n sels
    poly1 = axlPolyFromDB(n)
    poly0 = axlPolyOperation(poly0 poly1 'AND)
)
foreach( p poly0
    axlDBCreateShape(p t "BOUNDARY/TOP" netName)
)""",
        "gotchas": [
            "★★ axlPolyOperation **回傳 polygon 列表,不是單一 polygon**。"
            "接著要 foreach 逐一建 shape,或取 car。",
            "運算符是 symbol：'AND（交集）、'ANDNOT（相減）。",
            "axlPolyToDB / axlPolyAnd / axlPolyOr / axlPolySub **都不存在**。",
            "大量修改 etch 時可以外面包 axlDBCloak：它會把以網路為單位的 DRC 更新與連線更新集中處理，"
            "mode 含 'shape 時也集中處理動態銅皮的更新。函式要用 tick 傳入，"
            "例如 `axlDBCloak('MyFunc(args) 'shape)`。"
            "（官方文件；帶 tick 的寫法會執行函式並回傳它的回傳值、改傳 lambda 只回傳函式物件不會執行，"
            "是 25.1 S050 headless 實測，2026-12-21）",
            "★ `axlPolyOperation(a b 'ANDNOT)` 結果為空時回 (nil)，"
            "不是 nil；用 null() 判斷「a 完全被 b 蓋住」永遠不成立，"
            "檢查會靜靜失效。要看 `car(結果)` 是不是 nil。（17.4 S024 headless 實測，"
            "2026-09-17）",
            "★ headless 在動態銅皮上挖洞：先算好 `pieces = axlPolyOperation(axlPolyFromDB(boundary) cut 'ANDNOT)`，"
            "記下那片的層與網路，再 `axlDeleteObject` 刪掉那片 BOUNDARY（刪掉之後 `axlPolyFromDB` 就讀不到它了），"
            "用 `pieces` 的每一片重建：`shape = car(axlDBCreateShape(p t \"BOUNDARY/<層>\" net))`"
            "（回傳的是清單，`car` 才是 shape），每一片都 `axlShapeDynamicUpdate(shape t)`，最後 `axlSaveDesign`；"
            "刪除與重建包在同一個 transaction 裡。`axlShapeDynamicUpdate` 每片都回傳 0，"
            "官方文件說單片更新成功就是 0，新那片也確實重新填好了（ETCH 面積照切口變小）。"
            "重建出來的是新的 shape，原本那片的優先序、個別的鋪銅設定與屬性不會跟過來"
            "（依官方文件的參數推論，這次沒有比對）。"
            "同層其他網路的動態銅皮也會跟著重流：在電源平面挖槽或挖掉一塊後，"
            "同層的 GND 鋪銅可能補進切掉的地方，其他網路的鋪銅可能只差極小的面積，也可能完全沒變。"
            "是更新那一步還是存檔時重流的，沒有分開查。"
            "要說「只改了目標網路」，改前改後用同一版 Allegro、在新開的 session 把全板 ETCH 與 BOUNDARY 銅皮各讀一次。"
            "網路、層、`axlPolyFromDB` 各片 `area` 的總和只能初篩：一處多一處少時總和不變；"
            "要確定沒變，逐網路逐層把前後的多邊形雙向 `'ANDNOT`，兩邊都是空的才算"
            "（這一句是推論，這次只比了面積、片數與外框）。"
            "（17.4 S024／17.2 S083 headless 實測，2026-12-16）",
            "不改資料庫就能試算切口會不會把銅皮切斷：對每個候選多邊形算 "
            "`axlPolyOperation(axlPolyFromDB(shape) cut 'ANDNOT)`，數非 nil 的片數，1 片就是沒切斷。"
            "一個 session 試數千個候選也很快，連開檔在內只要幾秒（17.2、17.4 都是）。"
            "動態銅皮要在 BOUNDARY 上試算（挖洞也是改它），但 BOUNDARY 只有一片，不代表重鋪後的 ETCH 也是一片："
            "ETCH 還會避開其他網路，可能在別處斷開，重鋪後要再數一次 ETCH。"
            "只剩一片也不代表每個接點都還連著：切口蓋到這條網路自己的 via 或腳，那一顆在這一層就斷了；"
            "同層接到平面的短 cline、焊墊的範圍也一樣。這次的候選只避開 via 與腳的中心點 25 mil 以內"
            "（`net->branches` 每個 branch 的 `children` 裡，`objType` 為 \"via\"、\"pin\" 的 `xy`），"
            "沒有檢查 cline 與焊墊範圍，也沒有實際切到過，所以這一段是推論；改完要在新開的 session 確認連通。"
            "斜向的槽不要用外框矩形（會變成一大塊方形），要給旋轉後的四個頂點，"
            "用 `axlPathStart(list(p1 p2 p3 p4 p1) 0)` 再 `axlPolyFromDB` 組成多邊形。"
            "（17.2 S083／17.4 S024 headless 實測，2026-12-16）",
        ],
    },
    "via": {
        "title": "建立與擺放 Via ★ 先 load padstack",
        "release": "SPB 23.1；25.1 S050 headless 重測（2026-12-21）",
        "verified": "Cadence 範例板實測（25.1 headless，2026-12-21）：axlLoadPadstack 載入得了 padstack，"
                    "->drillDiameter 回傳數字，用載入的 padstack 呼叫 axlDBCreateVia 建得出 via；"
                    "「沒先載入 padstack 時 axlDBCreateVia 會失敗」這一點沒有測",
        "signatures": [
            "axlLoadPadstack(t_name) -> padstack 物件(有 ->drillDiameter 等屬性)",
            "axlDBCreateVia(o_padstack l_xy [t_net] [...])",
            "axlDBCreatePadStack(t_name g g [g]) / axlPadstackToDisk / axlReplacePadstack / axlPurgePadstacks",
            "axlDBViaStack(via) -> stack 資訊",
            "axlDBCreateViaStructure(t_refdes l_anchorPoint [t_netName] [g_mirror] [f_rotation] [g_snap])",
        ],
        "code": """\
ps = axlLoadPadstack("VIA_0508")
when( ps
    mark = axlDBTransactionStart()
    axlDBCreateVia(ps 1000:2000 "GND")
    axlDBTransactionCommit(mark)
)""",
        "gotchas": [
            "★ 建 via 的建議順序是先用 axlLoadPadstack 把 padstack 載入資料庫，再把回傳的物件傳給 axlDBCreateVia；"
            "沒先載入時會不會失敗沒有測。"
            "慣用寫法是 unless(ps ps = axlLoadPadstack(_pad_name))。",
            "axlLoadPadstack 回傳物件可直接取屬性，例如 axlLoadPadstack(name)->drillDiameter（可拿來比孔徑）。",
            "★ microvia 的 per-via startEnd 永遠回報 span=1。要正確的堆疊跨層數,"
            "用 axlDBViaStack 並以 xy 去重(makeTable keyed on sprintf(nil \"%g:%g\" x y))。",
            "via 與 cline 一樣受連通性順序影響,見 cline 主題。",
            "axlDBGetDesign()->vias 是 nil，design 物件沒有 via 清單。"
            "要列出全部 via，用 axlSetFindFilter 只開 vias 再 axlAddSelectAll()，"
            "並照 select 主題先處理可見性。（17.4 APD headless 實測，"
            "筆記日期 2026-11-16）",
            "沒有任何零件的空白 unnamed 設計裡也做得出掛 net 的 via：先 axlDBCreateNet(name)，"
            "再 `axlDBCreateVia(padstack xy name)`；SMD padstack 也能拿來當單層 via。"
            "這和 cline 主題「空 design 做不出真 cline」不同，"
            "可以用來造測試資料。（17.4 GUI 實測，2026-11-16）",
            "同網路的 via 打在 SMD 焊墊裡（盤中孔），這塊板 DRC 0：它的同網路間距模式"
            "與 Design Modes 的 `Via_at_SMD_pad`、`Via_at_SM"
            "D_fit`、`Via_at_SMD_thru` 全部是 off。spif 匯出的規則檔"
            "是 `rule pcb (via_at_smd off)`，看起來是照這組 Via at"
            " SMD 模式翻過去的。要讓自動佈線器打盤中孔，do 檔讀完規則後加 `rule pcb"
            " (via_at_smd on (fit on) (thru on))`；`fit on"
            "` 要求 via 整顆落在焊墊內，細腳自然排除。也可以先在 Constraint Man"
            "ager 打開 Via at SMD 再匯出（沒試過）。盤中孔下單要選塞孔加電鍍蓋帽，見"
            " dfm 主題。（17.2 S083 headless 實測；匯出值與模式的對應是推論，"
            "2026-12-02）",
            "★ 同網路的兩顆 via 鑽孔重疊，DRC 0：自動佈線器讓一條線走「底層 → 上層 4"
            ".2 mil → 底層」，留下兩顆 VIA10_20，中心只差 4.2 mil，10 m"
            "il 的鑽孔互相重疊。`axlCNSSpacingModeSet` 打開的 `hole_"
            "hole` 只查不同網路；同網路另有一組模式（`axlCNSSameNetModeGet"
            "` 讀得到），這塊板全部是 off，沒試過打開後會不會報。出製造檔前要自己量全板每一對鑽"
            "孔的孔邊距離，不分網路。（17.2 S083 headless 實測，2026-12-0"
            "3）",
            "GND 的盤中孔有放置順序：C、R、TP 這類零件的 GND 焊墊，先試把較大的 via 放在焊墊正中，裝不下再試較小的，"
            "兩種都放不進去才放到焊墊外；via 外緣到焊墊邊至少留 2 mil。這塊板大的是 12 mil 孔、24 mil 焊墊，小的是 10／20，"
            "其中一版的結果是 30 顆進了焊墊、12 顆只能留在外面（接頭、開關、IC、二極體的 GND 腳，以及一顆電阻）。好處是 GND via "
            "不再佔焊墊外面的位置。在 do 檔打開 `via_at_smd` 之後，路由器自己很少用到：這塊板試佈線只在兩顆電容上各放了一顆 "
            "VDD33A 的盤中孔。`via_at_smd` 的寫法見上面盤中孔那條。（17.2 S083 headless 實測，2026-12-02）",
            "補 GND via（接通 GND 飛線的 via 與縫合 via）要落在底層的「主平面」上，不是底層任何一塊地。一條還沒接通的 GND 飛線，兩端各打一顆 via，"
            "兩顆卻落在被底層訊號線隔開的兩塊底層地上，這條飛線還是沒接通（怎麼判斷見 shape 主題；反過來，飛線全部接通也不代表底層地是完整的一片）。"
            "做法：照 dfm 主題點陣化底層（非 GND 的銅外擴鋪銅間距，剩下的格子就是地），把地標成連通片，要求 via 的中心與外圈都在最大那一片上。"
            "還有三件事。縫合 via 要避開 footprint 的 ROUTE／VIA KEEPOUT：有一顆放在接頭的上層禁佈裡，出 "
            "`Thru Via to Route Keepout Spacing`；禁佈形狀用 `axlDBGetShapes(\"ROUTE KEEPOUT\")`、"
            "`axlDBGetShapes(\"VIA KEEPOUT\")` 讀出來再比。RF 網路的間距要多留 4 mil（這塊板 RF 的 via 到線是 12 mil）。"
            "小焊墊（這塊板有一個 23.6 mil 寬的）要能用小號的盤中孔（8 mil 孔、18 mil 焊墊）。（17.2 S083 headless 實測，2026-12-03）",
        ],
    },
    "select": {
        "title": "選取與列舉物件",
        "release": "SPB 23.1；25.1 S050 headless 重測（2026-12-21）",
        "verified": "實測通過 (2026-07-31)；Cadence 範例板實測（25.1 headless，2026-12-21）："
                    "全部圖層隱藏時 axlAddSelectAll 什麼都沒選到，只開 ETCH/TOP 時只選到 ETCH/TOP 的物件；"
                    "axlVisibleSet(vis) 還原了 axlVisibleGet() 存下的可見性",
        "signatures": [
            "axlVisibleDesign(g)  全開 / 全關可見性",
            "axlVisibleLayer(t_layer g)  單層可見性",
            "axlSetFindFilter(?enabled l_names ?onButtons l_names)",
            "axlAddSelectAll([g]) / axlAddSelectBox([l_points] [trapEnable])",
            "axlAddSelectName(t_string g [g]) / axlSelectByName(t_type itemNames [wildcard])",
            "axlSelectByProperty(t_prop t_value [t_type] [g])",
            "axlGetSelSet([g]) -> dbid 列表 / axlClearSelSet([g])",
            "axlSingleSelectPoint([l_point] [trapEnable]) -> t/nil  單點重查;會先清空既有選取",
        ],
        "code": """\
vis = axlVisibleGet()
axlVisibleDesign(nil)
axlVisibleLayer("ETCH/TOP" t)
axlClearSelSet()
axlSetFindFilter(?enabled '("noall" "shapes") ?onButtons '("shapes"))
axlAddSelectAll()
sel = axlGetSelSet()
foreach( s sel printf("%-8L %-18L %L\\n" s->objType s->layer s->bBox))
axlClearSelSet()
axlVisibleSet(vis)
axlSetFindFilter(?enabled list("all") ?onButtons list("all"))""",
        "gotchas": [
            "★★ axlAddSelectAll **只選得到可見物件**。實測:全部隱藏→0 個,只開 ETCH/TOP→1 個。"
            "所以要先 axlVisibleDesign(nil) 全關、再 axlVisibleLayer(target t) 開目標層。",
            "★ 順序:**先** axlSetFindFilter **再** axlAddSelectAll。反過來會選到 0 個。",
            "filter 名稱以 \"noall\" 開頭清空,再列出要的類別。"
            "常見寫法裡 ?onButtons 不帶 \"noall\":?enabled '(\"noall\" \"shapes\") ?onButtons '(\"shapes\")。",
            "這是跨呼叫重新取得物件的正規做法(因為 dbid 會 stale)。",
            "★ 還原可見性的正確做法:進場先存 vis = axlVisibleGet(),離場 axlVisibleSet(vis) --"
            "還原使用者**原本的**圖層組合。axlVisibleDesign(t) 是全開,不等於原狀。"
            "filter 一樣要還原成 list(\"all\")。",
            "單點重查用 axlSingleSelectPoint(x:y) 再 axlGetSelSet() 取物件,比全層 axlAddSelectAll 便宜很多。"
            "兩個語意要記:它**自己會先清空**既有選取集;命中範圍是 axlGetTrapBox,**隨 zoom 倍率變動**。"
            "回傳只有 t/nil,不是物件 -- 一定要分成兩句寫。",
            "★ `axlSelectByName(\"REFDES\" list)` 依清單順序處理，"
            "碰到第一個存在但未擺放的元件就停：印 `Can not select unplaced component X.`（同一次呼叫印"
            "兩次），只回傳它前面選到的 symbol，後面的名字全丟，"
            "errset 照樣成功；板上不存在的名字只是被跳過。改用 \"COMPREFDES\" 不會截斷，"
            "但回的是 component 不是 symbol；逐顆判斷狀態見 place 主題的 axlDBFindByName 查法。"
            "（17.4 S024 headless 實測，2026-10-07）",
            "SKILL 的 find filter 要原樣還原，不要一律設回 list(\"all\")：進場先 `en = axlGetFindFilter"
            "(nil)`（enabled）、`on = axlGetFindFilter(t)`（onButtons），"
            "離場 `axlSetFindFilter(?enabled cons(\"noall\" en) ?onButtons cons(\"noall\" on))`。"
            "新 session 的初始值是 (nil nil)；還原後 enabled 會多出 BONDSMART、DYNTHEMALS，"
            "前後比對時要容許。（17.4 S024 APD headless 實測，"
            "2026-10-05）",
            "`axlSingleSelectBox(box [trapEnable])` 以物件外框「相交」選取（官方文件也這樣寫），"
            "並先清空既有選取；高度為 0 的框也選得到。第二個引數 trapEnable 在 17.4 可用，"
            "傳 nil 做精確框選，找不到再放寬。（17.4 S024 headless 實測，"
            "2026-09-17）",
            "find filter 的 \"linesegs\" 選到的 objType 有 \"line\" 也有 \"arc\"，"
            "元件裡的絲印線也會選進來；\"shapes\" 會同時選到 objType \"shape\" 與 \"polygon\"（空心矩形、空"
            "心圓）。只要板面線段或填滿 shape 時，結果要自己再依 objType 過濾。"
            "（17.4 S024 headless 實測，2026-09-17）",
            "數某一層上的物件時，find filter 的 \"alltypes\" 連 net 物件也會選進來（官方文件的 ALLTYPES 包含"
            " NETS），結果要先濾掉 net；文字的關鍵字是 \"TEXT\"，"
            "照 \"shapes\"、\"vias\" 的習慣寫成 \"texts\" 不合法。（17.4 S024 headless 實測，"
            "2026-11-12）",
            "GUI 測試用的 replay 腳本，pick 選不到不可見層上的物件，"
            "也選不到 FIXED 的零件；自動化前先開好相關層，挑沒有 FIXED 的零件。"
            "（17.4 GUI 實測一次，2026-10-17）",
            "replay 腳本的 pick 會蓋掉先前用 axlAddSelectObject 加進選取集的物件；"
            "要選兩個物件時，等第一個真的選到之後再加第二個。（17.4 GUI 實測一次，"
            "2026-10-19）",
            "計時器會讓 dbid 失效，但不會清掉選取集；可是 `axlSelect` 被 `axlFinishEnterFun` 或 `axlC"
            "ancelEnterFun` 結束後，選取集是空的。要在動作回呼裡（還在等待中）讀 `axlGetSelSet()`；"
            "要跨 `axlEnterPoint` 保留物件，先用 `axlSingleSelectObject` 放回選取集，"
            "等完再讀。回呼到 handler 之間仍有很小的競態空檔。"
            "（17.4 S024 GUI 實測，2026-10-17）",
            "只選某一層的物件：照本主題的範例先存 `vis = axlVisibleGet()`、`axlClearSelSet()`，"
            "`axlVisibleDesign(nil)` 之後開 `ETCH/<層>`、`PIN/<層>`、`VIA CLASS/<層>`（PIN 與 VIA CLASS "
            "的子類別名稱就是銅層名稱，內層也一樣），find filter 設 `(\"noall\" \"vias\" \"pins\" \"clinesegs\" "
            "\"shapes\")`，再 `axlAddSelectBox`，就選得到該層與框相交的走線、腳、貫孔與銅皮；用完 `axlVisibleSet(vis)`、"
            "filter 設回 all。（17.2 S083 headless 框選內層實測，2026-12-04）",
            "有佈線的網路，`net->branches` 的每個 branch 是一塊連通的銅（含它上面的腳、貫孔、走線、銅皮），"
            "沒連上的腳各在不同的 branch，可用來判斷哪幾塊銅是斷開的。完全沒佈線的網路 branches 是 nil，"
            "要照 net 主題改走 `net->ratsnest`。（17.2 S083 headless 實測，2026-12-04）",
        ],
    },
    "delete": {
        "title": "刪除與搬移物件",
        "verified": "簽名 live-probed",
        "signatures": [
            "axlDeleteObject(obj [g])",
            "axlDeleteByLayer(layer [g])",
            "axlDeleteByRectangle(g g s_symbol [g] [g])",
            "axlTransformObject(obj s_symbol [...])",
        ],
        "gotchas": [
            "axlDBDelete / axlDBMoveObject **不存在** -- 正確名稱是 axlDeleteObject / axlTransformObject。",
            "刪除同樣要包 transaction,才能被 Allegro 的 undo 涵蓋。",
            "★ 帶 FIXED 屬性的 symbol，axlDeleteObject 回 nil、什麼都不做，"
            "也不丟錯誤，沒檢查回傳值就會以為刪掉了。要刪就 `old = axlDBIgnoreFixed(t)`，"
            "刪完 `axlDBIgnoreFixed(old)` 還原；不帶引數只回報目前狀態，"
            "帶引數時回傳舊值。官方文件另外說明 SKILL 回到 Allegro（含呼叫 axlShell）時會自動恢復 FIXED 檢"
            "查。（17.4 S024／25.1 實測，2026-11-19／20）",
            "axlDeleteObject(symbol) 不會刪掉元件，只是把它變回 unplaced：component 與 pin 的 net 都還"
            "在，之後 `axlDBCreateSymbol(refdes xy mirror rotation)` 就能照原本的位置與角度重建。"
            "（17.4 S024／25.1 實測，2026-11-19／20）",
            "★ 25.1：同一個 session 裡先 `axlDBChangeDesignUnits(\"millimeters\" 4)`，"
            "之後擺成斜 45 度的 symbol 用 axlDeleteObject 刪會回 nil、原封不動，"
            "開了 axlDBIgnoreFixed(t) 也一樣；0、90、180、270 度的照常可刪，"
            "維持 mils 時八個方向都能刪。存成 mm 再重開的板子沒測過。"
            "刪除一定要檢查回傳值，回 nil 就當作零件沒動。（25.1 實測，"
            "2026-11-19／20）",
            "刪掉 FIXED 的 symbol 再用 axlDBCreateSymbol 重建，"
            "新的 symbol 不帶 FIXED；要維持固定就自己補回屬性。"
            "（17.4 S024／25.1 實測，2026-11-19／20）",
        ],
    },
    "units": {
        "title": "單位轉換 ★ 不要硬寫數字",
        "release": "SPB 23.1；25.1 S050 headless 重測（2026-12-21）",
        "verified": "簽名 live-probed；Cadence 範例板實測（25.1 headless，2026-12-21）："
                    "mils 設計裡 axlMKS2UU(\"5 mm\") 回傳 196.85，用 axlMKS2UU 算出的線寬建線成功",
        "signatures": [
            "axlMKS2UU(t_string) -> number     例:axlMKS2UU(\"40 mm\")、axlMKS2UU(\"3000 um\")",
        ],
        "code": """\
w   = axlMKS2UU("25 um")
off = axlMKS2UU("3 mm")
axlDBCreateLine(list(0:0 axlMKS2UU("5 mm"):0) w "ETCH/TOP" 'line)""",
        "gotchas": [
            "★ design 的 user unit 隨檔案而異(mil / um / mm),`axlGetVariable(\"units\")` 回 nil 靠不住。"
            "座標與線寬一律用 axlMKS2UU(\"<數值> <單位>\") 產生,才不會差 1000 倍。",
            "axlUU2MKS 不存在,不要用。",
            "★ `axlDBChangeDesignUnits(\"mils\" 2)` 用在精度更高的設計（例如 mils 3、mils 4）會把每個座"
            "標捨入到新精度，只印一行 `W- (SPMHUT-48)`（Scaled value has been rounded off），"
            "DRC 數也跟著變；單位相同、只是小數位數變少一樣會掉精度，"
            "transaction rollback 也撤不回。讀長度前先改成 (\"mils\" 2) 的程式，"
            "etch_length 因此最多差 0.1 mil。唯讀或報表工具絕不呼叫它，"
            "需要 mil 數字就照設計原單位讀，再用 axlMKSConvert 換算。"
            "（17.4／25.1 實測，2026-11-19；17.4 headless 再見 mils 4 變 mils 2，"
            "2026-11-25～26）",
            "★ 在記憶體裡 axlDBChangeDesignUnits 之後，既有物件的 ->bBox 仍是轉換前的數字，"
            "cline 因此選不到，板框 bBox 也是舊值，依板框位置放文字的程式會一個字都建不出來。"
            "要驗證另一種單位，先在可寫 session 轉換，用 `axlSaveDesign(?design <新檔> ?noConfirm t)`"
            " 另存，再重新開那個檔（-readonly 重開，或 `axlOpenDesignForBatch(<新檔> \"wf\")`）。"
            "（17.4 headless 實測，"
            "2026-09-17；17.4 S024 APD headless 再確認，2026-10-05）",
            "★ axlDBChangeDesignUnits 每呼叫一次就跑一次完整 DRC，"
            "單位與精度本來就相同也照跑，設計越大每次等得越久。在迴圈或每筆查詢裡呼叫它的工具會被拖垮；"
            "大設計只轉一次就存檔重開，暫時關掉 DRC 的做法見 drc 主題。"
            "（17.4 headless 實測，2026-11-26；17.4 S024 APD headless 實測一次，"
            "2026-10-05）",
            "axlDBGetDesignUnits() 回 `(單位 精度 每單位dbu數)`，"
            "例如 (\"mils\" 2 100)、(\"millimeters\" 4 10000)；沒有開 design 時整個回 nil（官方文件有寫），"
            "拿 caddr 當除數就出現 `quotient: can't handle (1.0 / nil)`。"
            "工具列按鈕在沒開板時也點得到，入口先檢查 axlDBGetDesignUnits()，"
            "單位相關的計算也要防 nil；headless 測不到這條路徑，"
            "見 batch 主題。（17.4 GUI 實測一次，2026-09-22；回傳格式與 nil 見官方文件）",
            "在 GUI 裡對有 dynamic shape 的板子改設計單位（例如 SKILL 程式呼叫 axlDBChangeD"
            "esignUnits），會跳出 `Based on the changes, N dynamic shapes require updating… Disable f"
            "ill?` 的 Yes／No 框，答覆前流程停住。自動化 GUI 測試前先把它列為已知對話框，"
            "決定好要按哪個鈕；headless 會不會跳沒有測過。（17.4 S024 GUI 實測，"
            "2026-11-29）",
            "axlMKS2UU 的結果會依資料庫精度四捨五入：mm、精度 2 的設計 `axlMKS2UU(\"1 mil\")` 回 0.03。"
            "拿它推單位換算係數會帶進很大的相對誤差，換算係數要自己查表。"
            "（17.4 S024 headless 實測，2026-09-17）",
            "`axlGetParam(\"paramDesign\")->units` 回的是複數名稱：microns、mils、inches、millimeters、"
            "centimeters；拿 \"mil\"、\"mm\" 這類單數或縮寫去比對永遠不相等。"
            "（17.4 S024 APD headless 實測，2026-10-05）",
        ],
    },
    "syntax": {
        "title": "純 SKILL 語言陷阱(非 axl*):cond / 型別 / 檔案 IO",
        "verified": "17.4 開發實錄(語言層,與版本無關);未在 23.1 重測",
        "signatures": [
            "cond( (TEST BODY ...) (t BODY) )   TEST 必須剛好是一個自封閉表達式",
            "cons(g_element l_list)             第二引數必須是 list,不吃 atom",
            "assoc(g_key ll_alist) -> 整條子串列  取值用 cadr,不是 cdr",
            "outfile(S_fileName [t_mode]) -> p_port | nil",
            "fprintf(p_port t_fmt ...) / close(p_port) / errset(expr [g])",
            "getWorkingDir / isDir / createDir / getDirFiles / deleteFile",
            "正式定義查 Cadence 的 SKILL 語言參考：cond / cons / outfile / fprintf / errset；",
            "  手邊有自備的 Cadence 手冊時，可設定 CCBRIDGE_GUIDE_DIR 後用 allegro_guide 讀取（選用）",
        ],
        "code": """\
filePort = outfile(outPath)
if( filePort then
    fprintf(filePort "...")
    close(filePort)
else
    axlMsgPut("cannot open %s -- skipped" outPath)
)""",
        "gotchas": [
            "★ cond 的 test 必須是「剛好一個」自封閉表達式。複合中綴要用一對括號把**整個** test 包住:"
            "`((a == b && c) body)`。寫成 `((a == b) && c body)` 會把 (a == b) 當 test、求值成 t,"
            "再拿 t 去當 function 呼叫 → `*Error* eval: not a function - ((_c == 'foo) && _bar_value)`。",
            "test 已經是函式呼叫就**不要**再加一層括號:`(pcreMatchp(p s) body)` 正確,`((and(x y)) body)` 不只多餘,"
            "執行到那一條就報錯、整支程式中斷(見本主題最後一條的實測)。"
            "真正需要補括號的是 bare prefix 形式 -- 官方 cond 範例 `((null x) (println ...))` 就是這種。"
            "一句話:**test 只能有一個頂層 form**。",
            "★ 看到 `argument #N should be X (type template = \"gl\")`,template 的第 N 個字母就是第 N 個引數的期望型別"
            "(g=general l=list p=port t=string),**最後一個字母涵蓋其餘可變引數**(fprintf 是 \"ptg\")。就地自診用。",
            "cons 第 2 引數必須是 list,這版做不出 dotted pair:`cons('a 1)` 炸、`cons('a list(1))` OK、`cons('a nil)` OK。"
            "alist 一律 `list(key value)` 建、`cadr(assoc(k tbl))` 讀,不要 cdr。"
            "官方 axlCNSSetSpacing 範例也是 `cons(list(id defaultSpace) values)`。",
            "★ outfile 開檔失敗回 **nil**,直接餵 fprintf 會炸"
            "`*Error* fprintf: argument #1 should be an I/O port (type template = \"ptg\") - nil`。"
            "一律 if(port then ... else 記錄後跳過)。",
            "outfile 回 nil 的三大原因:(1) 目錄不存在 -- 常見於 `createDir(\"./LOG\")` 用相對路徑、"
            "寫入卻用 getWorkingDir() 組絕對路徑,建立與寫入請用**同一個絕對路徑**;"
            "(2) 檔名含 Windows 非法字元 \\ / : * ? \" < > |(從 net 名 / DRC 類型名 / layer 名取檔名必中,要先過濾);"
            "(3) 路徑唯讀或檔案被鎖。infile → fscanf/gets 同理。",
            "非關鍵的寫檔外面包 errset(... nil),不要讓寫檔失敗中斷主流程;"
            "清目錄用 getDirFiles + deleteFile,不要 shell(\"rd ...\")。",
            "axlMsgPut 自己吃 printf 格式:`axlMsgPut(\"cannot open %s -- skipped\" outPath)` 合法,"
            "不必每次都包 sprintf(nil ...)。",
            "★ `prog( (vars) … expr )` 沒有執行到 `return()`、直接走到結尾時回傳 nil，"
            "最後一個運算式的值會被丟掉（`let` 才回傳最後一個值）。"
            "症狀是呼叫端 `f() == 0` 這類判斷永遠不成立。prog 包起來的函式要回傳值就明寫 `return(x)`，"
            "看到 prog 結尾只有裸露的運算式就當成 bug。（headless 實測一次，"
            "2026-11-16；與官方文件一致）",
            "★ `;` 註解的最後一個字元（緊接換行）若是反斜線 `\\`，"
            "下一行也會被併進註解、不執行，也沒有任何錯誤；寫成 `\\\\` 不會互相抵銷，"
            "而且可以一行接一行延續下去。常見於註解結尾放了 Windows 路徑。"
            "註解不要以反斜線結尾，產生程式碼時也要擋掉行尾反斜線。"
            "（17.4 實測，2026-09-19；25.1 S050／17.4 S024 再確認，"
            "2026-11-20）",
            "★ 對 dbid 取不存在的屬性不會報錯，只會靜默回 nil，"
            "例如 `comp->refdes`、`via->padstack` 都是 nil，屬性名拼錯或猜錯時程式照跑、結果全空。"
            "先用 `x->??` 列出實際屬性；元件的 refdes 在 `->name`，"
            "via 的 padstack 在 `->definition`。（17.4 headless 實測，"
            "2026-10-29；2026-11-13 再確認）",
            "★ `pcreSubstitute` 的替換字串引用不存在的擷取群組（例如 pattern 沒有群組卻寫 `\\\\2`）不會"
            "報錯，而是靜默回傳空字串。例如 pattern 拿掉擷取群組、替換字串沒跟著改，"
            "要替換的名稱就會全部變成空白，而且沒有任何錯誤訊息。"
            "改 pattern 時一併核對替換字串引用的群組編號。（17.4 headless 實測，"
            "2026-10-23）",
            "★ `deleteFile`、`renameFile` 遇到唯讀、權限不足或檔案被別的程式開著時不是回 nil，"
            "而是丟 `*Error* deleteFile: permission denied - \"<path>\"`（renameFile 相同），"
            "整個 callback 中斷，`unless(deleteFile(x) …)` 的訊息永遠印不出來。"
            "寫成 `car(errset(deleteFile(x) nil))`；非關鍵的暫存檔清理失敗只警告，"
            "只有殘檔會被誤當成這次結果時才讓它中止。（17.4 S024 APD headless 實測，"
            "2026-10-05；2026-09-24 實測一次）",
            "用 `errset` 包住一大段邏輯時，裡面任何一個錯都讓整段回 nil，"
            "errset 不帶 `t` 時連錯誤訊息都不印。實案是 `cons(name 3)`（第二引數不是 list）在 errset "
            "裡出錯，整個追蹤功能靜默失效，最後靠逐筆比對預期答案才抓到。"
            "包大段程式要把 `errset.errset` 記進 log，並用已知答案驗證輸出（cons 的規則見本主題前面）"
            "。（headless 實測一次，版本未記載，2026-11-16）",
            "`errset(expr t)` 成功時回傳 `(value)`（值外面包一層 list），"
            "出錯回 nil，不是 `(t value)`。取值用 `car(errset(…))`；"
            "expr 本身回 nil 時成功結果是 `(nil)`，所以判斷成敗要看 errset 的回傳是不是 nil，"
            "不要看 car。（17.4 S024／25.1 實測，2026-11-19～20）",
            "`pcreMatchp(pattern nil)` 會報錯中止，不是回 nil。"
            "比對可能是 nil 的值（沒取到的名稱或屬性）之前，先用 `stringp(s)` 擋掉。"
            "（17.4 實測，2026-09-18）",
            "★ `load()` 是邊讀邊執行，一支長時間執行的 .il 在跑的途中被改寫，"
            "Allegro 會接著執行新檔案的後半段，新舊程式碼混在一起。"
            "harness 每次執行前先把 .il 複製成唯讀快照再 load，"
            "不要直接 load 正在編輯的檔案。（17.4 實測，2026-09-18）",
            "SKILL reader 讀到檔尾時會自動補上缺少的 `)`，不報錯。"
            "少一個右括號的 .il 照樣載入成功，缺口之後的 form 全被包進前一個 form 裡，"
            "行為跟預期不同。括號平衡要自己檢查（ccbridge 的 req_check 會查，"
            "見 docs/req-check.md）。（17.4 實測，2026-09-19）",
            "`procedure( foo (x) … )` 在函式名稱和參數的左括號之間多一個空白，"
            "會報 `illegal formal list`，整個檔案載入失敗；同樣的空白寫在 `defun( foo (x) … )` 則沒事"
            "。用 procedure 時名稱要緊貼括號，寫成 `procedure( foo(x) … )`。"
            "（17.4 實測，筆記日期 2026-11-16）",
            "`return()` 只能用在 `prog` 裡，寫在 `let` 或沒有 prog 的 `defun` 本體會直接報錯。"
            "需要提早離開就把本體包成 `prog`。（17.4 headless 實測，"
            "2026-10-29）",
            "出錯也要關 port、還原 find filter 或可見設定時，用 `unwindProtect` 包住（17.4 可用）。"
            "但本體裡呼叫 `return()` 想跳出外層 `prog` 會報錯，"
            "要把結果存進變數、讓本體正常走完，出了 unwindProtect 再 `return`。"
            "（17.4 實測，2026-09-18～19）",
            "`when` 沒有 else 分支，`when( c a else b )` 在 c 為真時會把 `else` 當變數求值而報錯，"
            "c 為假時什麼都不做，所以只有真的那條路徑出事。需要兩個分支就用 `if( c then a else b )`。"
            "（17.4 headless 實測，2026-10-29）",
            "`case` 的比對鍵不求值，`case( x (foo() …) )` 不會呼叫 foo，"
            "鍵被當成字面值去比，永遠比不到算出來的值。要和算出來的值比對，"
            "改用 `cond( ((x == foo()) …) )`。（17.4 headless 實測，"
            "2026-10-29）",
            "`-`、`+` 不是符號字元，帶連字號的 quote 符號會被拆開讀：`'no-form` 讀成 `('no - form)`"
            "（減法），執行時報 `unbound variable - form`。放進 quote 清單更糟，"
            "`'(no-form yes)` 不報錯，讀成 `((no - form) yes)`，`memq` 靜默比不到。"
            "哨兵值改用字串 `\"no-form\"`；真的要符號就寫 `'no\\-form` 或 "
            "`stringToSymbol(\"no-form\")`。反過來，無空白的 `_la-_lb` 就是正常減法。"
            "（17.4 S024、25.1 S050 headless 實測，2026-12-01）",
            "引數清單裡前面有空白、後面緊接名稱的 `-x` 是一元負號，"
            "`n1 = 3` 時 `list(n1 -n1)` 得 `(3 -3)`，不是 `n1 - n1`。"
            "要減法就在 `-` 兩側都留空白。（17.4 headless 實測，"
            "2026-10-29）",
            "把符號 `'unbound` 當值指派會讓變數變成未繫結，`y = 'unbound` 之後 `boundp('y)` 是 nil，"
            "下一次讀 y 就報 `unbound variable`。harness 要記錄「沒有值」時用字串 `\"unbound\"`，"
            "不要用 `'unbound`。（官方文件；17.4 S024 headless 實測一次，"
            "2026-11-29）",
            "`rexMatchp` 這類 rex 函式用的是舊式 regex，群組是 `\\(`…`\\)`（字串字面值寫成 `\\\\(`…`\\\\)`）"
            "，單獨的 `(` 是字面字元。所以 `rexMatchp(\"^defun\\\\(\" line)` 永遠比不到字面的 `defun(`，"
            "要寫 `\"^defun(\"`。pcre 系列函式正好相反（`(` 是群組），"
            "兩套語法不要混用。（官方文件；17.4 S024 headless 實測一次，"
            "2026-11-29）",
            "`sort` 是破壞性的，原清單就地重排，排序後原本的變數不一定還指向串列開頭，"
            "看起來像少了元素。一律接回傳值 `l = sort(l 'lessp)`；"
            "原清單還要用就先 `copy`。（17.4 S024／17.2 S083 headless 實測，"
            "2026-10-27；官方文件也寫明）",
            "`axlStrcmpAlpNum(a b)` 是回 `t` 或 `nil` 的判斷式（a 排在 b 前面回 t），"
            "17.4 FUNCS 頁 Value Returned 寫的「0／正數／nil」是錯的（簽名行的 `t/nil` 才對）。"
            "照 strcmp 習慣寫 `axlStrcmpAlpNum(a b) < 0`，sort 一比較就報錯中止；"
            "直接當 sort 的判斷式用，寫成 `l = sort(l 'axlStrcmpAlpNum)`。"
            "回傳值另見 docs/headless.md 第 12 節。（17.4 headless 實測，"
            "2026-11-27）",
            "`axlStrcmpAlpNum` 只在名稱以數字結尾時拆開比：先拿數字之前的整段當字串比，"
            "相同才比數字。所以 `R9` 排在 `R10` 前面，但數字在前的名稱不是自然排序，"
            "依這個規則 `10R1` < `1R1` < `2R1`，"
            "和「自然排序」的標準答案會對不上。（17.4 headless 實測，"
            "2026-11-28；與官方文件的說明一致）",
            "`append` 的官方簽名是剛好兩個 list，`apply('append lists)` 在 lists 只有一個 list 時會報"
            "錯（三個以上依簽名推論也不行）。要把清單的清單攤平，"
            "改用 `foreach(mapcan x lists copy(x))`，copy 避免 mapcan 破壞原清單。"
            "（17.4 S024／17.2 S083 headless 實測，2026-10-27）",
            "兩個整數相除 `/` 是整數除法，小數直接捨去（`7/2` 得 3）。"
            "要小數結果就讓其中一邊是浮點數，例如 `7/2.0`。審查時看到用 `/` 算分組或索引的程式，"
            "先確認它是不是本來就依賴整數除法，不要誤判成 bug。"
            "（17.4 headless 實測，2026-10-15）",
            "`if( c a b )` 不寫 `then`、`else` 也合法，兩個分支實跑都正常。"
            "靜態檢查工具把它報成語法錯誤是誤判，不要照改。"
            "（17.4 headless 實測，2026-10-15；2026-11-12 再確認）",
            "`substring(s start len)` 的第三個參數是長度，不是結束位置，"
            "位置從 1 起算，例如 `substring(line 1 6)` 取前 6 個字元。"
            "審查時別把它當成差一的 bug。（17.4 實測，2026-10-15）",
            "`a || b` 回傳的是第一個非 nil 運算元的值，不是 `t`。"
            "可以拿來寫預設值，例如 `name = x || \"\"`；但不要拿結果去和 `t` 比較。"
            "（17.4 實測，2026-11-12）",
            "`for( i 1 n … )` 用內部計數器控制圈數，在迴圈本體裡改 `i` 不會跳號，"
            "也不會提早結束。要自己控制索引就改用 `while`。（17.4 實測，"
            "2026-09-18）",
            "`createDir` 不會遞迴建立上層目錄，上層不存在就建不起來（官方文件寫的是丟錯誤）。"
            "多層目錄要從上往下逐層 createDir。（17.4 實測，2026-09-18）",
            "`getDirFiles` 的結果包含 `\".\"` 與 `\"..\"`。拿它清目錄或數檔案之前先濾掉這兩個。"
            "（17.4 GUI 實測一次，2026-10-19；官方文件也寫明）",
            "`shell(\"rd X /s /q\")` 會連唯讀檔一起刪；但檔案被別的行程獨占開著、或被 ACL 擋住而刪不掉時"
            "，shell 照樣回 t（目標是檔案時回 nil），只能事後用 `isDir`、`isFile` 查。"
            "這也是清目錄改用 getDirFiles 加 deleteFile 的原因。"
            "（17.4 S024 APD headless 實測，2026-10-05）",
            "C 語法的 .il 不能寫帶點的 quote 清單，例如 `'((\"l0\" . 0))`，"
            "`load` 會失敗並報 `SYNTAX ERROR … lineread/read`，"
            "整個檔案都沒載入。對照表改用一般清單 `list(list(\"l0\" 0))` 或 `cond`。"
            "（實測一次，版本未記載，筆記日期 2026-11-29）",
            "SKILL reader 逐位元組判斷反斜線，`0x5C` 一律當跳脫字元的開頭，"
            "不會被併進前一個 DBCS 字元。Big5（CP950）有些字的第二個位元組正是 0x5C（例如「許」「功」"
            "），寫進字串字面值就被當成跳脫，路徑因此開不了檔（實例見 env 主題）。"
            "字串裡真的需要這些位元組時，改用 `\\ooo` 八進位跳脫寫出（八進位跳脫可用，"
            "見 docs/headless.md 第 8 節）。（17.4 實測，2026-09-19；"
            "Big5 路徑失敗 17.2／17.4 實測，2026-10-13）",
            "SKILL reader 把換頁字元（0x0C）也當成 `;` 註解的結尾，"
            "同一行 0x0C 後面的文字會被當程式碼執行，只看文字的掃描或審查卻以為它還在註解裡。"
            "載入或轉送外來的 SKILL 之前，先把 CRLF 轉成 LF，再拒絕 TAB、LF 以外的控制字元和行尾反斜線"
            "。（17.4 實測，2026-09-19）",
            "`type(dbid)` 回 `'other`，沒辦法用 type 判斷一個值是不是 dbid。"
            "要判斷就用 `stringp(x->objType)`。（17.4 S024／17.2 S083 headless 實測，"
            "2026-10-27）",
            "17.4／17.2 上 `arglist(getd('fn))` 的最後一個元素是型別範本字串（例如 `\"tgg\"`），"
            "不是參數名；內建函式也不會列出 `?keyword` 參數的名稱，"
            "關鍵字參數仍要查文件。（17.4 S024／17.2 S083 headless 實測，"
            "2026-10-27）",
            "`listFunctions(\"^axl\")` 會列出目前 session 實際有的 axl 函式名稱（17.4 是 983 個、17.2 是"
            " 940 個），比外部整理的清單可靠；換版本要重跑。（17.4 S024／17.2 S083 headless 實測，"
            "2026-10-27）",
            "`renameFile` 的目標已存在時報 `file exists` 錯誤，"
            "不會覆蓋，所以「先改名再處理」可以當原子的取得（claim）；"
            "來源被開著或不存在時的行為見 docs/bridge-v2.md「SKILL 端」。"
            "外面包 errset，改名成功才處理檔案。（17.4 headless 實測，"
            "2026-09-19）",
            "★ cond 的條件寫成 `((or(a b)) body)`，執行到這一條就報錯：`(or(...))` 會被讀成「呼叫 or 的結果」。"
            "錯誤出在 cond 的條件上，不在子句裡包的 errset 內，所以整個 procedure 直接中斷："
            "前面已寫出的資料留在檔案裡，後面的一筆都沒有，port 也沒關，看起來像資料只有一半。"
            "條件寫成中置的 `(a || b)`，例如 `((car(f) == \"N\" || car(f) == \"M\") body)`，或直接 `(or(a b) body)`。"
            "讀檔的一端靠最後一行的結束標記（例如 `END`）判斷有沒有寫完。（17.2 S083 headless 實測，2026-12-04）",
        ],
    },
    "report": {
        "title": "Export report(Excel XML 試算表)",
        "release": "SPB 23.1；25.1 S050 headless 重測（2026-12-21）",
        "verified": "簽名 live-probed；Cadence 範例板實測（25.1 headless，2026-12-21），部分成立："
                    "Init、SetWorksheet、DefineCell、Write、Close 這組流程寫出含工作表與儲存格的 Excel XML；"
                    "axlSpreadsheetOpen 與 axlSpreadsheetSave 沒有定義。"
                    "但範例裡的 axlSpreadsheetSetStyleProp 印出 "
                    "`E- (SPMHII-601): No spreadsheet style is active. Value not set.`，"
                    "照範例寫的樣式設定沒有生效（見坑的最後一條）",
        "signatures": [
            "axlSpreadsheetInit()",
            "axlSpreadsheetSetDocProp(t_key t_value)",
            "axlSpreadsheetSetWorksheet(t_sheetName)      切換 / 建立工作表",
            "axlSpreadsheetSetColumnProp(x_col \"WIDTH\" \"55\")",
            "axlSpreadsheetSetStyleProp(t_group t_prop t_value)",
            "axlSpreadsheetGetRGBColorString(r g b)",
            "axlSpreadsheetSetStyleBorder(t_string g g g)",
            "axlSpreadsheetDefineCell(x_row x_col t_style t_type g_value)",
            "axlSpreadsheetWrite(t_xmlFile)  /  axlSpreadsheetClose()",
            "另有 Read / ReadDelimited / GetCell / SetCell / ToFormGrid / ToFormList",
        ],
        "code": """\
axlSpreadsheetInit()
axlSpreadsheetSetDocProp("COMPANY" "Example Corp")
axlSpreadsheetSetWorksheet("Layer_Info")
axlSpreadsheetSetColumnProp(1 "WIDTH" "190")
axlSpreadsheetSetStyleProp("Fill" "Color" axlSpreadsheetGetRGBColorString(255 200 120))
axlSpreadsheetSetStyleProp("Alignment" "Horizontal" "Center")
axlSpreadsheetDefineCell(1 1 "SS_Cell" "String" "Layer")
axlSpreadsheetWrite("C:/temp/report.xml")
axlSpreadsheetClose()""",
        "gotchas": [
            "★ 這才是產報表的主力 API,不是 axlReportGenerate。",
            "axlReport / axlExportSubDrawing / axlSpreadsheetOpen / axlSpreadsheetSave **都不存在**。"
            "存檔是 axlSpreadsheetWrite,收尾是 axlSpreadsheetClose。",
            "axlReportGenerate / axlReportList 確實存在,但那是 Allegro 內建報表系統,"
            "與 Spreadsheet 家族是兩回事。",
            "cell 的 type 欄位傳字串,例如 \"String\";style 名稱要先用 SetStyleProp 定義過。",
            "★ 疊構資料來源：axlGetXSection() 回傳 list-of-lists（已實測），"
            "nth0=層名 nth1=type(SURFACE/CONDUCTOR/DIELECTRIC/PLANE) nth2=材料 "
            "nth6=Dk nth9=Df；**nth3 厚度是帶單位的字串**（如 \"12 um\"），"
            "要 round(axlMKSConvert(nth(3 x) \"um\")) 轉數字。",
            "回讀已寫的 cell:axlSpreadsheetGetCell(row col)->data -- 交叉表(先寫表頭再回查列位)靠這個。",
            "依 net 自訂色動態上色:rgb = axlColorGet(axlIsCustomColored(netDbid)),有值就"
            "動態 SetStyle 一個 U_r_g_b 命名的 style 再用;nil 表示無自訂色。",
            "長時間輸出掛進度表:axlMeterCreate(title info enableCancel) / "
            "axlMeterUpdate(percent info) / axlMeterDestroy()。",
            "內建的 Dangling Lines, Via and Antenna Report，Lines 段每行格式是 `\"  %-20s %-18s %9s   "
            "  %s%s to %s%s\"`。"
            "不在 net 上的線，Net 欄是 `Not a Net`（中間有空格，"
            "按空白切欄會切錯）；懸空端的星號緊貼在括號前，例如 `*(x y) to  (x y)`。"
            "Summary 段有 `Total dangling lines:`，0 條時也照印。"
            "解析要用固定欄寬或正規式。（17.4 headless 實測，筆記日期 2026-11-16）",
            "同一份 Dangling 報表會把相連的兩條無 net cline 合併成一條列出，"
            "報表條數因此不等於資料庫裡的 path 數。（17.4 headless 實測，"
            "筆記日期 2026-11-16）",
            "報表座標印出的小數位數等於設計精度。拿報表座標回資料庫找物件時，"
            "容許值取該行各座標裡最粗的那一位小數。（17.4 S024 headless 實測，"
            "2026-11-16）",
            "批次產報表：`report.exe -v drc_shorts <brd> <out>`（不同網路的物件碰在一起的 DRC）、"
            "`report.exe -v ucn <brd> <out>`（未連線的腳）。每份只要幾秒，只寫報表檔、不動板子；"
            "HOME 一樣要指到隔離的資料夾。（17.2 S083 headless 實測多塊板，2026-12-04）",
            "★ `drc_shorts` 的格式：報表標題是 `DRC Net Shorts Error Report`，但每列的 Constraint Name 是"
            "間距規則（例如 `Drill Hole to Line Spacing`），實際值是 0，也就是兩個網路碰在一起；不要只收名稱有 short 的列。"
            "表頭 `Constraint Name,DRC Marker Location,Required Value,Actual Value,Constraint Source,"
            "Constraint Source Type,Element 1,Element 2` 之後一筆一列。元素寫成 "
            "`Via \"<padstack>  (x y) (<net>)\"`、`Pin \"<Refdes.Pin> (<net>)\"`、"
            "`Vertical Line Segment \"<net>  Etch/<層>\"`（也有 Horizontal、Odd-angle；名稱和座標或層之間是兩個空格），"
            "只有貫孔帶座標。網路與層名會被改寫：底線、斜線後的字母大寫，其餘小寫（`VDD_CORE` 變 `Vdd_Core`、"
            "`GND` 變 `Gnd`、`ETCH/TOP` 變 `Etch/Top`，連字號後的字母不會大寫），比對一律不分大小寫。"
            "`Not On A Net`、`Dummy Net` 是特殊的網路名，和 Dangling 報表的 `Not a Net` 寫法不同。"
            "摘要的 `Total DRC Errors,N` 等於明細筆數。（17.2 S083 headless 實測多塊板，2026-12-04）",
            "`Drill Hole to Line Spacing` 的 `DRC Marker Location` 落在走線上，不是貫孔中心："
            "同一筆的貫孔元素自己帶的座標和標記差了幾十 mil。要框出問題位置，貫孔用它自己的座標；"
            "腳只有 `Refdes.Pin`，要回板子查座標；走線元素沒有座標，就用標記座標。"
            "（17.2 S083 headless 實測，2026-12-04）",
            "`ucn`（未連線）的格式：`Total Unconnected Pin Pairs: N` 之後，網路名稱自成一行，"
            "接著每對一行 `From: R.P (x y) To: R.P (x y)`。這份報表的網路名稱保留原本的大小寫，"
            "和 drc_shorts 不同；同一對腳可能列兩次，要去重。（17.2 S083 headless 實測多塊板，2026-12-04）",
            "照上面範例呼叫 `axlSpreadsheetSetStyleProp`，25.1 會印 "
            "`E- (SPMHII-601): No spreadsheet style is active. Value not set.`，值沒有設定進去，"
            "範例的樣式那幾行照寫不會生效；怎麼讓樣式生效這次沒有查。（25.1 S050 headless 實測，2026-12-21）",
        ],
    },
    "batch": {
        "title": "呼叫 Allegro 批次程式 axlRunBatchDBProgram",
        "release": "SPB 23.1；25.1 S050 headless 重測（2026-12-21）",
        "verified": "簽名取自 Cadence 官方文件；Cadence 範例板實測（25.1 headless，2026-12-21）："
                    "程式名放在 t_cmdFmt 開頭、帶 ?noLogview ?warnProgram ?noExitMsgs 呼叫 axlRunBatchDBProgram，"
                    "回傳 t，工作目錄出現 ComponentReport.csv",
        "signatures": [
            "axlRunBatchDBProgram(t_prog t_cmdFmt [?logfile t] [?startMsg t] [?reloadDB t/nil]",
            "    [?noUnload t/nil] [?silent t/nil] [?noProgress t/nil] [?warnProgram t/nil]",
            "    [?noLogview t/nil] [?noWarnOnExit t/nil] [?noExitMsgs t/nil])  -> t / x_error",
            "  t_prog   程式名(同時是預設的起始訊息)",
            "  t_cmdFmt 完整命令字串,**design 檔名的位置寫 %s**",
        ],
        "code": """\
; %s 是 design 檔名佔位符,Allegro 會塞入暫存檔名
; 若先用 sprintf 組這個字串,%s 要寫成 %%s
sprintf(cmd "report -v cmp %%s ComponentReport.csv")
res = axlRunBatchDBProgram("Generating ComponentReport ... " cmd
        ?noLogview t ?warnProgram t ?noExitMsgs t)""",
        "gotchas": [
            "★ **spawn 前 Allegro 會把目前的 design 暫存到磁碟**(檔名形如 #T<num>.tmp),"
            "t_cmdFmt 裡的 %s 就是那個暫存檔。所以這不是純唯讀動作：官方文件明講執行時會先存檔，"
            "未使用的 symdef 會在這時被清掉。不想存檔就傳 ?noUnload t。",
            "★ ?reloadDB t 會重載資料庫，官方文件說 dbid 會重新整理 -- 之前拿到的 dbid 全部失效。"
            "報表類程式不改 DB,就不要開 reload。",
            "design 檔名在 t_cmdFmt 裡寫 %s;若先用 sprintf 組字串,要寫成 %%s 才會留下一個 %s。",
            "慣例上 t_prog 傳給人看的訊息字串（它會變成起始訊息），程式名放在 t_cmdFmt 開頭，"
            "例如 axlRunBatchDBProgram(\"Generating XXX ... \" cmd ?noLogview t ?warnProgram t ?noExitMsgs t)。"
            "注意 ?noLogview / ?noWarnOnExit / ?noExitMsgs **不在官方文件的 synopsis 區塊裡**，只出現在引數說明；"
            "實際傳入的結果見本主題最後一條。",
            "批次程式**看不到** axlSetVariable 或 Allegro set 命令改過的變數(例如 PSMPATH)。",
            "註冊 ?undo t 的 interactive 命令內**不可**呼叫帶 reload 的 axlRunBatchDBProgram"
            "(官方 checklist,見 register 主題)。",
            "多數批次程式吃 -$:不對缺少的引數發問。debug 用 axlSetVariable(\"wait_debug\" nil),"
            "會把實際 spawn 的參數印出來。",
            "★ t_cmdFmt 要放什麼，以 `<tool> -help` 為準（netrev 的 `-h` 不印說明，見下方 netrev 那條），"
            "或讀 Cadence 安裝目錄 `share/pcb/batchhelp` 裡的 `<tool>.txt`（實際路徑見 basics 第 7 節），"
            "例如 a2dxf / artwork / dbdoctor / extracta / netin / netrev / pdf_out / report / stream_out。"
            "說明檔本身偶有不一致（例如 a2dxf 的 synopsis 沒列出它自己說明的 -M / -c），有疑慮時實際跑一次確認。"
            "自備 Cadence 手冊並設定 CCBRIDGE_GUIDE_DIR 時，也可以用 allegro_guide 讀（選用）。",
            "官方 SKILL 參考的 axlRunBatchDBProgram 條目附有四個範例（genfeedformat / notepad / netin / idf_out+idf_in），"
            "寫 t_cmdFmt 前先讀；本機的逐函式參考用 allegro_doc(\"axlRunBatchDBProgram\") 查。",
            "★ 沒加 `-readonly` 時，.scr 最後一行 exit 會把改過的設計存回原板檔，"
            "寫入型測試一律只對複本跑。另一種情況是 exit 卡在存檔詢問（17.2 跑板子時見過，"
            "見 symbol 主題）；17.4 APD headless 在 exit 前先 `axlSaveDesign(?design \"<另名複本>\" ?no"
            "Confirm t)` 存一次，exit 就沒有再卡住。（17.4 headless 實測一次，"
            "2026-09-24；17.4 APD headless 實測，筆記日期 2026-11-16）",
            "命令列不給板檔（或給不存在的 .brd）時，Allegro 自己開一張新的 unnamed design，"
            "單位是 (\"mils\" 1 10)，所以 headless 測不到「沒有 design」的分支；"
            "在 `-nographic` 下想用 close 關掉設計則會卡住。無 design 的路徑只能在 GUI 測，"
            "或用替身函式換掉相關呼叫來模擬。（17.4 S024 headless 實測，"
            "2026-09-17；2026-11-17 再確認單位）",
            "★ `spif_batch -i` 的引數是先 session、後設計：`spif_ba"
            "tch -i board.ses board.brd`。照說明檔寫成 `-i board"
            ".brd board.ses`，會把 .ses 當板子開，印 `ERROR(SPMHDB"
            "-238): The design is corrupted`、exit 174 並留下"
            " minidump；只給 `-i board.brd` 則 exit 0、存檔，但一條線"
            "也沒匯入。（17.2 S083 headless 實測，2026-12-02）",
            "`specctra design.dsn -do x.do -nog` 正常佈完、寫出 "
            "session，exit code 仍是 4。成敗看 do 檔 `report stat"
            "us` 寫出的報告與 session 檔有沒有產生；do 檔最後一行要 `quit`。（"
            "17.2 PCB Router headless 實測，2026-12-02）",
            "netrev 要讀得到每一個 footprint：零件庫路徑離線時報 `SPMHNI-1"
            "91 Device/Symbol check error`、整批停下。不要用 `netr"
            "ev -h` 查參數：它不印說明，會一直問 board 檔名，stdin 是 EOF 時"
            "無限重印（30 秒寫出 64 MB）。只改腳位網路時，可以比對 netlist 與板子，"
            "再用 `axlDBAssignNet(pin net nil)` 逐腳改。（17.2 S"
            "083 headless 實測，2026-12-02）",
            "★ headless Allegro 17.4 把板子存成 17.2：`allegro.exe -nograph -product PCB_librarian_expert -s <x.scr> <17.4.brd>`，"
            "x.scr 是 `downrev`、`FORM downrev save2 YES`、`FORM downrev save`、`fillin \"<輸出>.brd\"`、`exit` 五行（表單的 save3～save6 "
            "是 17.4 RTM 與 QIR1～3）。幾秒就存完，存出的檔頭是 0x140502；零件、腳位、網路、座標都和 17.4 原檔相同，PowerDC 轉檔後的 "
            ".spd 和使用者自己 downrev 的 17.2 版只差 PropertyType 欄位的數值。工作目錄會寫 downrev.log，列出為了 17.2 改了什麼。"
            "（Allegro 17.4 S024 -nograph 實測，2026-12-04）",
            "同一塊 17.4 板 downrev 兩次，存出的 17.2 板大小相同，位元組卻不完全一樣：兩次都用 librarian 差 9 個位元組；"
            "librarian 與 `-designer` 各跑一次，同一塊板差 22 個、另一塊較小的板差 11 個，散在檔頭、檔案中段與檔尾；"
            "`downrev.log` 只差 `Date/Time` 那一行。要確認換參數或改版後結果沒變，比對 dump 出來的板子資料"
            "（差 22 個位元組的那一對，兩次 dump 逐位元組相同），不要比 .brd 的雜湊。"
            "上一條的 `-product PCB_librarian_expert` 換成 `-designer` 也能 downrev（見 launch 主題）。"
            "（Allegro 17.4 S024 -nograph 實測，2026-12-07～09）",
            "★ `-nograph` 打不開板子時不會停：印出 `ERROR(SPMHOD-29): Unable to open design. Design was saved under a newer release ...`"
            "（較新 17.4 版本存的檔，或從 X 版降到 17.4 的檔；檔頭 0x141402、0x141405、0x141502 在 17.4 S024 都是這樣）或 `E- (SPMHOD-38): "
            "Design being opened has passed its lock expiration date`（過了鎖定期限的唯讀檔），接著 `Starting new design...`，`-s` 腳本照樣"
            "在一張空白的 unnamed 設計上跑完、exit 0：讀板腳本倒出 0 個零件，downrev 會存出一塊空的 17.2 板。要檢查輸出裡有沒有 SPMHOD 或 "
            "`Starting new design`，或倒出的零件數是不是 0。不支援的功能寫在工作目錄的 `design_compatability.log`（Allegro 的拼法）。"
            "（Allegro 17.4 S024 -nograph 實測，2026-12-04）",
            "只出現在引數說明的 ?noLogview、?noExitMsgs，連同 ?warnProgram 一起傳給 axlRunBatchDBProgram，"
            "呼叫回傳 t（就是本主題開頭記的那次呼叫）；"
            "?noWarnOnExit 沒有測。（25.1 S050 headless 實測，2026-12-21）",
        ],
    },
    "cmgr": {
        "title": "Constraint Manager / cset",
        "release": "SPB 23.1；25.1 S050 headless 重測（2026-12-21）",
        "verified": "Cadence 範例板實測（25.1 headless，2026-12-21），讀值時要給實際的層名："
                    "axlCNSCreate('spacing name nil) 回傳 t，axlCNSSetSpacing 回傳 t；"
                    "axlCNSGetSpacing 給實際的層名讀得回寫入的值；用 \"\" 寫入、用 \"DEFAULT\"（或 \"\"）讀回是同一個值，"
                    "所以 \"\" 與 \"DEFAULT\" 指的是同一組；層給 nil 時 axlCNSGetSpacing(cset nil constraint) 回傳 nil",
        "signatures": [
            "axlCNSCreate(s_type t_name g)  s_type 是 symbol:'physical 或 'spacing",
            "axlCNSSetSpacing(t_csetName t_layer g_constraint g_value) -> t/nil",
            "axlCNSSetPhysical(...) 同形 / axlCNSSetSameNet(...)",
            "axlCNSMapClear()  /  axlCNSMapUpdate()   皆無引數",
            "axlCNSGetSpacing / axlCNSGetPhysical / axlCNSDelete",
            "axlCnsAddVia / axlCnsGetViaList  (注意大小寫是 Cns 不是 CNS)",
            "axlCNSEcsetCreate / axlCNSEcsetValueSet / axlCNSEcsetGet  電氣 cset",
            "axlCNSCsetLock / axlCNSIsCsetLocked",
        ],
        "code": """\
axlCNSCreate('physical _cset_name nil)
axlCNSCreate('spacing  _new_cset_name nil)
axlCNSMapClear()
foreach( _c _constraints
    unless( axlCNSSetSpacing(_new_cset_name _layer _c _value)
        axlMsgPut(sprintf(nil ">> set failed: %s" _c))
    )
)
axlCNSMapUpdate()""",
        "gotchas": [
            "★ axlCNSCreate 第一引數是 **symbol**:'physical / 'spacing / 'sameNet,不是字串。",
            "★ 回傳值要檢查，一律寫成 unless(axlCNSSetSpacing(...) 錯誤處理)。",
            "注意命名不一致:constraint set 主 API 是 axlCNS*,但 via 相關是 axlCns*"
            "(axlCnsAddVia / axlCnsGetViaList / axlCnsList)。拼錯就是 undefined function。",
            "★ 兩段式:Pass 1 在 Map 區塊**外面**先用 axlCNSCreate 建好所有 cset;"
            "Pass 2 才在 axlCNSMapClear/axlCNSMapUpdate 之間寫值。"
            "官方文件對 Map 這組的說明是**效能**包裝（單筆變更不需要包），不是正確性要求；"
            "但把 axlCNSCreate 放進 Map 區塊仍不建議。",
            "DEFAULT cset 的傳法，官方文件說 t_cset 傳**空字串代表 DEFAULT**，傳 nil 代表套用到全部 cset。"
            "直接傳字面 \"DEFAULT\"（那是該 cset 的實際名稱）也可以。"
            "遇到疑問請 allegro_doc(\"axlCNSSetSpacing\") 看原文,不要沿用舊筆記。",
            "★ 批次形式 ll_constraintValues **是官方宣告的第二種簽章**"
            "（17.4 與 25.1 的官方 SKILL 參考都把純量/批次兩種簽章並列在條目最上方，"
            "六年沒改過，沒有 deprecated 或 fallback 字樣），"
            "但**預設請用純量 + foreach**（見上方 code）。決定性理由不是「API 壞掉」，"
            "而是**批次 N 筆只回一個 t/nil，無法指出哪一條被拒**；"
            "官方把「值不合法」列為回 nil 的原因之一，"
            "卻沒定義批次時是遇錯即停、跳過該項、還是回捲。"
            "純覆寫、不需逐條究責時批次沒問題,但寫完務必用 axlCNSGetSpacing 逐筆回讀驗證。",
            "★ 別把「文件沒說它不可靠」當成「文件保證它可靠」-- 官方對批次的**部分失敗語意完全沒有著墨**,"
            "不能拿文件去否證現場觀察到的漏寫。文件本身還自相矛盾:簽章寫四引數(第三傳 pairs、第四傳 nil),"
            "但官方**唯一**的批次範例只傳**三**個（cset 名稱、layer 傳 nil、values 清單），結尾 nil 是省略的；"
            "而且只有 axlCNSSetSpacing 有批次範例,axlCNSSetPhysical / axlCNSSetSameNet / axlCNSSetAssembly 的範例全是純量。",
            "官方 CAUTION:值以**字串**傳入時,小數位數不可超過 db accuracy,否則變更會被拒絕。",
            "官方 CAUTION:這**不會**改掉 override 值 — 使用者在 net 或 constraint area 上做的覆寫仍會生效。",
            "constraint symbol 的合法清單:spacing 用 **axlCNSGetSpacing(nil nil nil)**、"
            "physical 用 axlCNSGetPhysical、sameNet 用 axlCNSGetSameNet。"
            "17.4 與 25.1 的 axlCNSSetSpacing 引數說明都印成 axlCNSGetPhysical,"
            "那是**官方文件的筆誤** -- 同一頁自己的範例 cnsIds = axlCNSGetSpacing(nil nil nil) 才是對的。",
            "大量寫入前後可以先關 DRC，見 perf 主題（速度沒有實測）。",
            "★ net 的 PHYSICAL_CONSTRAINT_SET 屬性掛上不存在的約束集名稱也會成功，"
            "掛得上不能證明 Constraint Manager 認得這個名稱，要另外用 axlCnsList 確認。"
            "（17.4 S024／17.2 S083 APD headless 實測，2026-10-14）",
            "★ 官方文件說鎖住任一 cset 會讓整個 domain 視為鎖定，"
            "但實測鎖住一個只擋它自己，寫 DEFAULT 與其他未鎖的 cset 都回 t。"
            "axlCNSIsLockedDomain 也靠不住，鎖一個時回 t，之後解鎖任何一個 cset 就變回 nil，"
            "即使另一個仍鎖著；要知道有沒有鎖，逐一用 axlCNSIsCsetLocked 查。"
            "（17.4 S024 APD headless 實測，2026-10-15）",
            "axlCNSCreate 會把名稱裡的小寫字母轉成大寫存，名稱已存在時回 nil。"
            "重跑建立步驟時，nil 不一定是失敗；先把名稱轉大寫，"
            "再到 axlCnsList 查有沒有。（17.4 S024／17.2 S083 APD headless 實測，"
            "2026-10-14）",
            "spacing 的 bbvia_gap 不分 layer，只有 TOP 有值，其他層讀到 nil（官方文件也這樣寫）。"
            "判斷兩層欄位相同時要求兩邊都讀到數字，否則 nil 等於 nil 會空洞通過；"
            "bondpad_bondpad 與 physical 的 necklength_max 才是逐層欄位。"
            "（17.4 S024 APD headless 實測，2026-10-15；官方文件亦同）",
            "axlCNSIsCsetLocked 對不存在的名稱回 nil、不報錯，"
            "跟「存在但沒鎖」分不出來，先用 axlCnsList 確認名稱存在。"
            "（17.4 S024 APD headless 實測，2026-10-15）",
            "`axlCNSCreate(domain new src)` 複製約束集時連鎖一起複製，"
            "src 鎖著，new 也鎖著；各層的全部欄位都會帶過去。複製後要寫值，"
            "先用 axlCNSCsetLock 解鎖。（17.4 S024 APD headless 實測，"
            "2026-10-15）",
            "約束集名稱可以帶空格。`axlCNSCreate('physical \"<含空格的名稱>\" nil)` 回 t、名稱出現在 ax"
            "lCnsList，axlCNSSetPhysical／axlCNSSetSpacing 寫 width_min／max、dp_primary_gap、line_li"
            "ne 都回 t，讀回相同。官方文件只說名稱要符合允許的字元集，"
            "官方的限制字元表也沒列約束集；CM GUI 的顯示與 techfile 匯出入未驗。"
            "（17.4 S024／17.2 S083 APD headless 實測，2026-10-14）",
            "axlCNSGetPhysical 的線寬欄位叫 width_min／neckwidth_min，"
            "不是 min_line_width；spacing 的一般 via 欄位是 via_line、via_via、via_shape，"
            "另有 testvia_*、bbvia_*、uvia_*、bondpad_*、hole_* 與 bbvia_gap。"
            "新板的預設值多半是 0.127 mm。（17.4 S024 headless 實測，"
            "2026-11-17）",
            "在 axlCNSMapClear 與 axlCNSMapUpdate 之間，axlCnsList 照常回傳清單，"
            "剛建立的名稱馬上看得到，axlCNSCreate（含複製）也正常；"
            "本主題的兩段式寫法是為了清楚，不是因為在 Map 區塊內建不了。"
            "（17.4 S024 APD headless 實測，2026-10-15）",
            "17.2 空白設計上 `axlCNSSetPhysical(<cset> nil 'vias \"\")` 回 nil，"
            "原因是 DEFAULT 沒有 via 清單，不是名稱有問題。追 nil 的原因時，"
            "先看來源約束集有沒有那份資料。（17.2 S083 APD headless 實測，"
            "2026-10-14）",
            "axlCNSGetPhysical、axlCNSGetSpacing、axlCNSGetSameNet 傳 `(cset layer nil)` 會一次回傳該"
            "層的全部欄位，不必逐欄查。（17.4 S024 APD headless 實測，"
            "2026-10-15）",
            "用 -readonly 開的設計也能在記憶體裡刪除、鎖定、解鎖約束集，"
            "適合拿來探測而不動原檔；鎖住的 cset 刪不掉，官方文件也這樣寫。"
            "（17.4 S024 APD headless 實測，2026-10-15）",
            "約束區域的形狀不能填滿：`axlDBCreateRectangle(bbox t \"CO"
            "NSTRAINT REGION/ALL\")` 回 nil，並印出 `E- (SPMHDB"
            "-185): Filled SHAPE may not exist on layer '"
            "CONSTRAINT REGION/ALL'`。第二個引數給 nil（不填滿），再 `a"
            "xlRegionAdd`。（17.2 S083 headless 實測，2026-12-"
            "02）",
            "只在一小塊放寬間距：`axlCNSCreate('spacing \"NAME\" nil)"
            "`，用 `axlCNSSetSpacing(\"NAME\" nil 'smdpin_via"
            " 5.5)` 寫要放寬的欄位，`axlRegionCreate(\"NAME\")`，建不填"
            "滿的 `CONSTRAINT REGION/ALL` 矩形並 `axlRegionAdd"
            "(region shape)`，最後 `axlDBAddProp(region list"
            "(\"SPACING_CONSTRAINT_SET\" \"NAME\"))`。區域內的 via"
            " 離焊墊 5.9 mil 不報 DRC；spif 匯出成 `rule region NA"
            "ME_1 (clearance 5.50 (type smd_via))`（自動佈線器有"
            "沒有照用沒有量過）。（17.2 S083 headless 實測，2026-12-02）",
            "`axlCNSCreate('spacing \"X\" nil)` 在建立當下複製 DEF"
            "AULT，之後改 DEFAULT 不會跟著變：先建其他間距集、後改 DEFAULT，重開"
            "讀回新集合沒寫的欄位全是 17.2 的預設值 5。先寫好 DEFAULT、`axlCNS"
            "MapUpdate()` 之後再建其他集合，或每個集合把欄位寫齊。（17.2 S083 "
            "headless 實測，2026-12-02）",
            "net class、差動對物件的 `->prop` 是 propList 物件，不是 l"
            "ist：`mapcar(... obj->prop)` 報 `argument #2 s"
            "hould be a list`，後面的讀回整段中斷。要 `((name value) "
            "...)` 就用 `axlDBGetProperties(obj)`。（17.2 S08"
            "3 headless 實測，2026-12-02）",
            "ECSet 的差動對相位容差要用完整名稱 `'Differential_Pair_Pha"
            "se_Tolerance`。用 `rexMatchp(\"[Pp]hase\" ...)` "
            "從 `axlCNSEcsetValueGet(nil)` 的清單找，會先撞到開關 `Di"
            "fferential_Pair_Static_Phase_Control`，`axlCN"
            "SEcsetValueSet` 回 nil。寫 50.0 讀回是 `\"50.000000"
            " MILS\"`。17.2 PCB Designer（`-designer`）就能建 EC"
            "Set、寫差動對容差。（17.2 S083 head"
            "less 實測，2026-12-02）",
            "這塊板子的孔距檢查預設是關的（hole_hole 等模式 off），DRC 0 也不代表"
            "孔距夠。用 `axlCNSSpacingModeSet(list('hole_hole "
            "'hole_line 'hole_via 'hole_thrupin 'hole_sha"
            "pe) 'on)` 打開，`axlCNSSpacingModeGet('hole_hol"
            "e)` 讀回確認。（17.2 S083 headless 實測，2026-12-02）",
            "★ 細腳距的 RF 腳旁邊接著電源腳時，間距規則可能怎麼排都不成立，要先算，再開小區域。例子：兩個腳中心只差 19.69 mil，"
            "一條 10 mil 的 RF 線、一條 6 mil 的電源頸縮線，再加 RF 線到線的規則 12 mil，10/2 + 6/2 + 12 = 20 mil，"
            "超過 19.69，怎麼擺都違規；焊墊本身的間隙也只有 9.84 mil。做法：先用「半線寬加半線寬加規則值」確認真的排不下，"
            "再照上面「只在一小塊放寬間距」那條，開一個只蓋住那幾個焊墊的間距區域，把線到線放寬（這塊板放到 10），不要整塊放寬。"
            "另外兩件事。電源頸縮改用較窄的類別（這塊板另開 PWR10，最小 10、頸縮 6），要在放關鍵線之前就套好，"
            "否則線一放就出一串頸縮 DRC（這塊板 19 個）。內圈的 EPAD 角落放不下 3W 斜邊（中心線離 EPAD 邊 13.3 mil，"
            "3W 斜邊每邊 29.7 mil，斜邊的中心線會切進 EPAD 角約 2.2 mil），要照晶片廠的 layout 指南把 EPAD 焊盤縮小、切角。"
            "（17.2 S083 headless 實測，算式與 EPAD 建議是設計分析，2026-12-02）",
        ],
    },
    "drc": {
        "title": "解析 DRC",
        "release": "SPB 23.1；25.1 S050 headless 重測（2026-12-21）",
        "verified": "Cadence 範例板實測（25.1 headless，2026-12-21）：axlDRCWaive(t drcList reason) 回傳 t，"
                    "axlDRCWaiveGetCount() 增加 1；axlHighlightObject 傳列表回傳 t，傳單一 dbid 回傳 nil",
        "signatures": [
            "axlDRCGetCount()          無引數,未 waive 的 DRC 數",
            "axlDRCWaiveGetCount()     已 waive 的數量",
            "axlDRCUpdate(g)           重跑 / 更新",
            "axlDRCWaive(t o_drc t_reason)  第一引數傳 t",
            "axlDBGetDesign()->drcs / ->drcState",
            "axlDBCreateExternalDRC(...)    自訂外部 DRC 標記",
            "取 DRC 物件:用 select 流程(見 select 主題,filter 用 \"drcs\")",
            "axlHighlightObject(lo_dbid [g_perm])  ★ 第一引數是 **dbid 列表**,不是單一 dbid",
            "axlSingleSelectPoint([l_point] [trapEnable]) -> t/nil   會先清空既有選取",
            "drc->xy 取座標:xCoord(drc->xy) / yCoord(drc->xy)",
        ],
        "code": """\
printf("drc=%d waived=%d\\n" axlDRCGetCount() axlDRCWaiveGetCount())
_stamp = sprintf(nil "%s Waived (%s)" axlGetVariable("computername") YYYYMMDD_HHMM)
_ok = axlDRCWaive(t selDrc _stamp)

; 重查 DRC:平時只存座標,要用時才選
axlSetFindFilter(?enabled '("noall" "drcs" "invisible") ?onButtons '("noall" "drcs"))
axlSingleSelectPoint(_x:_y)
selDrc = axlGetSelSet()
when( selDrc  axlHighlightObject(selDrc nil))
axlSetFindFilter(?enabled list("all") ?onButtons list("all"))""",
        "gotchas": [
            "★ axlDRCItem 雖然存在，但它會實際跑 DRC、不是唯讀查詢（見下方 axlDRCItem 那條）。"
            "要數量就用 axlDRCGetCount / axlDRCWaiveGetCount，DRC 物件則透過 select 流程拿。",
            "axlDRCWaive 第一個引數是 t，第三個是理由字串；"
            "常見做法是把 computername 與時間戳寫進理由，方便追溯。",
            "axlDBGetDRC / axlDeleteExternalDRC **不存在**。",
            "★ DRC 物件是最容易失效的 dbid:online DRC 一次觸發就可能整批重建。"
            "這是與 basics §1 **不同的**第二種失效 -- §1 是 handle 過期、物件不一定被刪;這裡是物件真的沒了。"
            "同一次呼叫內先存 DRC dbid、稍後才用,幾乎必定拿到 "
            "`*WARNING* (axlHighlightObject): Invalid database id argument - dbid:removed`。",
            "正解:只存 xCoord(curDRC->xy) / yCoord(curDRC->xy),要用時才 axlSingleSelectPoint(x:y) 重查"
            "(見上方 code)。★ 是**兩句**:axlSingleSelectPoint 只回 t/nil,"
            "不要寫成 axlGetSelSet(axlSingleSelectPoint(...))。用前 when() 保護,離場把 find filter 還原成 list(\"all\")。",
            "axlHighlightObject 第一引數是**列表**，寫成 when( selDrc axlHighlightObject(selDrc nil))。"
            "第二引數 nil=暫時 highlight、t=永久(支援永久的物件類型比較少)。",
            "跑完 axlDRCUpdate / drcupdate / ratsnest update 後,先前取得的相關 dbid **全部視為失效**,重查再用。",
            "★ 同一個 session 裡 axlDBGetDesign()->drcs 與 ->waived 是舊快照：waive 之後、或 DRC 把標"
            "記清掉之後都沒有變。要數 DRC 改用 axlDRCGetCount()／axlDRCWaiveGetCount()。"
            "（17.4 headless 實測，2026-11-26）",
            "反覆改單位或大量修改時想省掉 DRC，可以先 `axlDBControl('drcEnable nil)`（改單位每次降到約"
            " 2～3 秒），但 axlDRCGetCount() 會掉到 0，只剩外部 DRC；"
            "把 drcEnable 開回來數字也不會回來，要 `axlDRCUpdate(nil)` 才補齊。"
            "axlDRCWaiveGetCount() 與外部 DRC 不受影響。（17.4 headless 實測，"
            "2026-11-26）",
            "`axlDRCItem(g_mode o_dbid/lo_dbid)` 會依目前的 DRC 模式（含總開關）對物件實際跑 DRC，"
            "回傳的數量是這次產生的錯誤數，可能在資料庫留下 DRC 標記，"
            "不是唯讀查詢；官方文件也提醒它不適合拿來跑批次或假設性的檢查。"
            "不要對使用者正在做的設計隨手呼叫，只要數量就用 axlDRCGetCount()。"
            "（官方文件，未實測，筆記日期 2026-10-20）",
            "axlDBChangeDesignUnits 每次都會觸發多執行緒的 DRC 更新，"
            "DRC 物件的列舉順序因此每次執行都不同。比對兩次輸出時不要依賴 DRC 的順序，"
            "先依座標與類型排序再比。（17.4 實測，2026-10-16）",
        ],
    },
    "net": {
        "title": "Net 連接統計(pin / via / cline 數量)",
        "verified": "實測（2026-07-31）：依 net -> branches -> children 的 objType 統計 pin、via、cline 數量",
        "signatures": [
            "axlDBGetDesign()->nets            全部 net dbid",
            "net->name / net->branches / net->xnet / net->unconnected",
            "branch->children                  實體物件 dbid 列表",
            "child->objType                    \"pin\" \"via\" \"path\"(=cline) \"tee\" \"shape\"",
        ],
        "code": """\
hits = setof( n axlDBGetDesign()->nets index(n->name "VDD_CORE"))
foreach( n hits
    tab = makeTable('cnt 0)
    foreach( b n->branches
        foreach( ch b->children
            tab[ch->objType] = tab[ch->objType] + 1
        )
    )
    printf("%-24s pin=%d via=%d cline=%d\\n"
        n->name tab["pin"] tab["via"] tab["path"])
)""",
        "gotchas": [
            "★ net 物件**沒有** ->pins / ->vias 直接屬性(跟直覺不同)。"
            "正確取法:net -> branches -> children,再按 ->objType 分類。",
            "★ 不要對大型 net 印 branch->?? -- 實測 dump 出來的文字量極大。"
            "要統計就用 makeTable 計數,只回傳數字。",
            "cline 的 objType 是 \"path\",不是 \"cline\"。分支點是 \"tee\"。",
            "萬用字元比對:index(name \"子字串\") 做包含比對;== 做精確比對。"
            "包含比對也會撈到名稱相近、帶前後綴的其他 net，要不要納入依需求判斷。",
            "net->unconnected 是未接數,net->xnet 是所屬 extended net。",
            "★ 未佈線的 net **沒有 branches** -- fallback 走鼠線:net->ratsnest~>pins。"
            "常見寫法是 cond：有 branches 走 branches，否則走 ratsnest。",
            "~> 是 mapcar 版屬性運算子:shape_list~>net 一次取整串,省 foreach。",
            "pin 的元件屬性鏈:pin->component->name(refdes)、pin->number(腳位)、"
            "pin->component->symbol->name、pin->component->compdef->prop->VALUE(容值等)。",
            "跨 0Ω 跳線追 net：碰到跳線 symbol "
            "就組另一腳名 strcat(refdes \".2\") → axlSelectByName(\"PIN\" ...) →"
            "->net->name 遞迴。必備防護:深度上限 + visited 清單防環。",
            "`axlSelectByName(\"NET\" \"\")` 會回一個 dbid，不是 nil；"
            "推測就是沒接網路的 pin 所屬、名稱為 \"\" 的虛擬網路（見 docs/headless.md 第 12 節的對照表）"
            "。拿表格或使用者輸入的名稱查 net 前，先自己擋掉空字串。"
            "（headless 實測，2026-10-15）",
            "net 主題說未佈線的 net 沒有 branches、要改走 ratsnest；"
            "但在一塊板的複本上於 transaction 內刪掉某 net 的走線後，"
            "net->branches 仍列出這條 net 全部的 pin，另外掃 ratsnest 也沒有多找到腳。"
            "branches 為 nil 時走 ratsnest 仍然對，但 branches 不是 nil 不代表有走線；"
            "要判斷有沒有走線，看 branch->children 裡有沒有 objType 為 \"path\" 或 \"via\" 的物件。"
            "（headless 實測一次，2026-11-12；用 children 判斷走線為推論，"
            "未實測）",
            "axlRenameNet、axlRenameRefdes 接受含 % 的名稱（例如 `VREF_1%)`、`R1%`），"
            "不會報錯，可以在 `-readonly` 開的複本上於記憶體裡造出這類測試資料，"
            "拿來測吃格式字串的函式（見 print 主題）。改名後的 refresh 見 dbid 主題。"
            "（headless 實測，2026-11-12；2026-11-28 再確認）",
            "axlTransformObject 搬動零件後，axlDBGetConnect 讀到的連線立刻就是新的，"
            "不必另外更新；同一時間先前讀過的 pin ->xy 卻仍是舊值，"
            "要 axlDBRefreshId(pin)（見 docs/headless.md 第 12 節）。"
            "（17.4 S024 headless 實測，2026-09-30）",
        ],
    },
    "register": {
        "title": "註冊自訂命令 axlCmdRegister(+undo)",
        "verified": "官方 QIR/CHANGE 文件 + cline2shape.il 官方範例 + Cadence 官方部落格 (2019-10)",
        "signatures": [
            "axlCmdRegister(t_cmd ts_callback ?cmdType t ?doneCmd ts ?cancelCmd ts ?undo t)",
            "  cmdType: \"interactive\"(改 DB 用,會先 done 掉進行中的互動命令)",
            "           \"general\"(唯讀/非 DB 功能,可與其他命令共存)",
            "axlCmdUnregister(t_cmd) / axlCmdIsRegistered(t_cmd) / axlCmdList()",
        ],
        "code": """\
axlCmdRegister("cline2shape" 'LCB_cline_to_shape ?cmdType "interactive"
    ?doneCmd 'LCB_Done ?cancelCmd 'LCB_Cancel ?undo t)""",
        "gotchas": [
            "★ FUNCS 版文件是**舊的**,沒有 ?undo;QIR/CHANGE 版才有。"
            "查這支 API 一律用 allegro_doc(\"axlCmdRegister\"),它會把 CHANGE 版排在前面。",
            "?undo t 只對 cmdType \"interactive\" 有效,預設不可 undo。"
            "官方 checklist：DB 變更包 axlDBTransaction；不可存/開 DB；"
            "不可 axlRunBatchDBProgram reload；不可用 axlShell"
            "（Cadence 隨附的 txt 版這一句漏了否定詞，原意是禁止使用）；"
            "大量變更的命令**不要**開 undo（undo 記憶體有上限，爆了整個 undo stack 被清）。",
            "undo 涵蓋不到:磁碟檔案、attachment、對外部程式的通訊、active layer 之類的"
            "design state、跨呼叫的自存狀態。",
            "兩種 undo 模型(cline2shape.il 官方示範):"
            "(1) 整個命令一筆 undo -- start 一次,每批 axlDBTransactionMark(mark);"
            "(2) 每步一筆 undo -- 每步 axlDBTransactionStart('undoMark) + Commit,"
            "代價是 Oops 幾乎失效。沒做 DB 操作就不要 start('undoMark),會多出空的 undo 項。",
            "★ CAUTION(實案:Cadence 論壇 thermal flash 失敗案例):interactive 註冊命令內"
            "用 axlShell 呼叫**互動**命令(如 add flash 會開表單)→ E- Can't find window。"
            "巢狀互動命令不支援。官方建議:遇到 axlShell 行為怪異,試著把 cmdType 改成 general。",
            "官方另提醒:general 命令內不要呼叫 axlEnter* / axlSelect(?prompt ...) 這類"
            "**互動取點**API(要使用者操作畫布的);程式化的 axlAddSelect*/axlGetSelSet"
            "實測在 console/general context 正常。",
            "命令名會顯示在 undo 下拉選單,取名要能讓使用者看懂。",
            "★ 註冊命令 / 表單是**長命的**:開著的期間使用者會繼續操作 Allegro。表單初始化時抓的 dbid,"
            "按下 OK 時很可能已經失效 -- 這是 dbid 失效的第三種情境(另兩種見 basics §1 與 drc 主題)。"
            "表單只存座標 / refdes / net 名,callback 觸發當下才重查,用前 when() 保護。",
            "改 DB 但只透過表單(不取畫布點)的命令:提供 dummy event handler 防止"
            "SKILL 返回 Allegro(官方範例 cns-design.il 的 _AcDesignEvent)。",
            "`axlUIMenuRegister` 只登記「Allegro 下次載入選單時」要插入的項目，"
            "當下已經顯示的選單看不到。要立刻出現，登記之後再用 `axlUIMenuFind`＋`axlUIMenuInsert` 自"
            "己插入一次（官方說明它就是這兩支的組合）。（17.4 實測，"
            "2026-09-19）",
        ],
    },
    "perf": {
        "title": "效能:大量操作",
        "release": "SPB 23.1；25.1 S050 headless 重測（2026-12-21）",
        "verified": "Cadence 範例板實測（25.1 headless，2026-12-21）：帶 tick 呼叫 `axlDBCloak('MyFunc() 'shape)` "
                    "會執行函式並回傳它的回傳值，函式建的線都在；透過 Status 表單送 drc_on NO，"
                    "或呼叫 `axlDBControl('drcEnable nil)`，都會關掉 DRC（讀回 `axlDBControl('drcEnable)` 為 nil），"
                    "改回 drc_on YES 或 t 會再打開。用 Status 表單送 fill_disabled YES、fill_wysiwyg YES "
                    "回傳 t 且沒有錯誤訊息，但這次沒有觀察到效果，鋪銅模式的切換仍未確認；速度沒有量測",
        "signatures": [
            "axlDBCloak('MyFunc(args) ['shape]) -> MyFunc 的回傳值   函式要加 tick 傳入",
            "axlDBControl('drcEnable nil) / axlDBControl('drcEnable t)   關／開 DRC；"
            "axlDBControl('drcEnable) 讀回目前狀態",
            "axlShell(\"status; FORM status drc_on NO; FORM status done\")   透過 Status 表單關 DRC，YES 打開",
            "axlShell(\"status; FORM status fill_disabled YES; FORM status done\")   切鋪銅模式（效果未確認）",
            "還原用 fill_wysiwyg YES，**不要**用 fill_disabled NO：fill_wysiwyg、fill_rough、fill_disabled 在 status.form 是同一組選項"
            "（fill 這部分效果未確認）",
        ],
        "gotchas": [
            "axlXSectionGet 結果快取進 makeTable,絕不在迴圈內重複呼叫。",
            "去重用 makeTable 做 O(1),不要用 member/cons 的 O(N) 模式。",
            "組字串用 tconc + buildString,不要反覆 strcat。",
            "axlXSectionGet(nil 'all) 的 virtual/unbound layer 其 position 為 nil,"
            "取用前先 if(numberp(pos) ...) 保護。",
            "大量 axlDBCreateSymbol 的速度參考：成批新擺加搬動元件，"
            "全部成功，平均每顆約 0.06 秒。（17.4 實測，"
            "2026-10-01）",
            "★ axlShell 的回傳值不代表命令有執行：`axlShell(\"drc_on NO\")` 印出 `Command not found`，"
            "仍然回傳 t。drc_on、fill_disabled、fill_wysiwyg 是 Status 表單的欄位名，不是命令。"
            "改完要把狀態讀回來確認，例如 `axlDBControl('drcEnable)`。（25.1 S050 headless 實測，2026-12-21）",
        ],
    },
    "symbol": {
        "title": "從零建 package symbol(.dra/.psm,headless)",
        "release": "Allegro 17.2-2016 S083",
        "verified": "實測 headless（2026-10-29）：建好後 -readonly 重開逐項讀回比對、DRC 0；"
                    "放進新建 4 層板確認可放置。未在 23.1 重測",
        "signatures": [
            "allegro -designer -nographic -s h.scr C:/w/new.dra   檔案不存在 -> 直接開新 package symbol",
            "axlDBChangeDesignUnits(t_units x_accuracy) -> drcCount   例:(\"millimeters\" 4)",
            "axlDBChangeDesignExtents(l_bBox) -> t/nil",
            "axlSetSymbolType(\"package\"|\"mechanical\"|\"format\"|\"shape\"|\"flash\")  只在 symbol editor",
            "axlDBCreatePin(t_padstack l_xy r_pinText [f_rot]) -> (dbid drcFlag)   17.4 起另有 [b_bondpad]",
            "  r_pinText = make_axlPinText(?number \"A101\" ?offset 0:0 ?text make_axlTextOrientation(...))",
            "axlDBCreateVia(t_padstack l_xy [t_net] [g_mirror] [f_rot] [o_parent]) -> (dbid drcFlag)",
            "axlDBCreateShape(r_path t layer) / axlDBCreateRectangle(bBox t layer) / axlDBCreatePath(r_path layer)",
            "axlDBCreateText(t_text l_xy make_axlTextOrientation(?textBlock ?rotation ?mirrored ?justify) layer)",
            "  -> ((dbid) drcFlag)   17.2 實測單行文字也多一層 list(官方 EXAMPLE 寫成 (dbid nil))",
            "axlSaveDesign(?design path ?noConfirm t) -> name",
            "axlCompileSymbol(?silent t ?silentOnOverwrite t) -> 17.2 實測回傳 .psm 完整路徑"
            "(官方文件寫 t_symbolName)   (=create symbol)",
        ],
        "code": """\
; 由 h.scr 載入: skill load("C:/w/build.il") 下一行 exit
; launcher 以 C:/w 為工作目錄啟動 allegro:.pad 與 .psm 都寫到工作目錄
axlDBChangeDesignUnits("millimeters" 4)          ; 先改單位,之後的尺寸都是 mm
axlDBChangeDesignExtents(list(-50.0:-50.0 50.0:50.0))
axlSetSymbolType("package")
axlDBCreatePadStack("my_pin" nil
    list(make_axlPadStackPad(?layer "TOP" ?type 'REGULAR ?figure 'ROUNDED_RECTANGLE
                             ?figureSize 0.9144:0.9144 ?radius 0.127 ?corners "UR-UL-LL-LR")
         make_axlPadStackPad(?layer "SOLDERMASK_TOP" ?type 'REGULAR ?figure 'SQUARE
                             ?figureSize 1.016:1.016))
    t)
ori = make_axlTextOrientation(?textBlock "1" ?rotation 0.0 ?mirrored nil ?justify "right")
axlDBCreatePin("my_pin" 0.0:0.0 make_axlPinText(?number "A101" ?offset 0.0:0.0 ?text ori))
; my_via.pad 要事先放在工作目錄(例如 padstack 主題的 padstack_editor -x 產生)
axlLoadPadstack("my_via")                        ; 先載入(與 via 主題一致)
axlDBCreateVia("my_via" 0.0:0.0)                 ; via-in-pad
axlDBCreateRectangle(list(-0.52:-0.52 0.52:0.52) t "PACKAGE GEOMETRY/PLACE_BOUND_TOP")
axlDBCreateText("REF" 0.0:0.0
    make_axlTextOrientation(?textBlock "1" ?rotation 0.0 ?mirrored nil ?justify "center")
    "REF DES/ASSEMBLY_TOP")
axlPadstackToDisk("my_pin")                      ; 寫出 <工作目錄>/my_pin.pad
axlSaveDesign(?design "C:/w/new.dra" ?noConfirm t)
axlCompileSymbol(?silent t ?silentOnOverwrite t) ; 最後做:會讓所有 dbid 失效""",
        "gotchas": [
            "★ 開新 symbol 的方法:命令列給一個**不存在的** .dra 路徑,stdout 印 Starting new design..., "
            "axlDesignType(t) 就是 \"PACKAGE\",不會跳 Drawing Parameters。"
            "官方文件說 axlOpenDesign 遇到不存在的檔案會跳 Drawing Parameters 表單,headless 不要走那條。",
            "順序:先改單位、放大 extents、設 symbol type,再建 padstack 與物件 -- padstack 的尺寸用的是當下的 design units。",
            "★ axlPadstackToDisk 寫到 allegro 的**工作目錄**(launcher 啟動時給的 WorkingDirectory),"
            "不是 axlSaveDesign 給的資料夾。實測時兩者是同一個資料夾,.pad、.dra、.psm 都在一起;"
            "兩者不同時 .psm 落在哪裡沒有測過 -- 讓工作目錄就是交付資料夾,否則 .pad 會跟 .psm 分家,放板時 SPMHSY-24。",
            "新 symbol 的 grid 預設 2.54 / 0.635(mm),要自己 axlDBGridSet: "
            "g = axlDBGridGet(\"non-etch\") g->name = 'all g->xGrids = 0.1 g->yGrids = 0.1 axlDBGridSet(g)。"
            "text block 1/2 的預設就是 16x25 / 23x31 mil,不用另設。",
            "axlDBCreatePin 只能在 symbol editor(package/mechanical);pin 號文字落在"
            "PACKAGE GEOMETRY/PIN_NUMBER,字型與對齊取自 pinText 的 textOrientation。",
            "REF DES/*、DEVICE TYPE/* 層用 axlDBCreateText 建的文字就是 symbol 的 label; "
            "SILKSCREEN_BOTTOM 上的文字要 ?mirrored t。",
            "大量建立:每個呼叫包 errset,用 makeTable 計成功/失敗數,只記前幾筆失敗。"
            "不要逐筆 log -- 幾千筆時 log 本身比建物件還慢。",
            "存檔名可帶 '-';axlCompileSymbol 產出的 .psm 檔名一律轉小寫。",
            "stdout 結尾的 MPS ERROR ... psGetProducts 不影響產物(.dra/.psm/.pad 都正常)。",
            "★ 驗收不要靠 GUI 目視:-readonly 重開,find filter 全選 pins/vias/shapes/text 傾印成 TSV,"
            "再用程式比對預期座標與數量。",
            "★ 17.2 放 symbol 時 padstack 從 PADPATH 的 .pad 載入,不是用 .psm 內嵌的那份;"
            "找不到報 SPMHSY-24 not found in search path + SPMHA1-161,axlDBCreateSymbol 回傳 nil。"
            ".pad 一定要跟 .psm 一起交付。",
            "放置測試:axlDBCreateSymbol(list(\"name\" \"PACKAGE\") xy t) 可直接放(第三參數 mirror); "
            "list 第三個元素給 refdes 時會去找**既有元件**,找不到就 Refdes not found。",
            "放好的 symbol instance 的 ->children 數不到它帶的 via(實測 0);要數 via 用 find filter 'vias' 全選。",
            "★ headless 跑**板子**時,腳本已存檔,最後的 exit 仍可能跳 save changes? 確認框"
            "(axlSetVariable(\"noconfirm\" t) 也沒擋下)。launcher 要偵測自己行程的可見視窗並直接結束行程,"
            "不要只記錄 -- 否則對話框會停在使用者畫面上等人按。symbol 建完以 axlCompileSymbol 收尾的 run 沒遇到。",
            "新增測試用板:命令列給不存在的 .brd 路徑即開新板; "
            "axlLayerCreateCrossSection(\"BOTTOM\" \"CONDUCTOR\" \"COPPER\" \"GND1\") 在 BOTTOM 之上加內層"
            "(17.2 實測可用;官方文件標為 obsolete、建議 axlXSectionCreate,後者未實測)。",
            "padstack 本身的坑(DEFAULT_INTERNAL 會被丟掉)見 allegro_cookbook(topic=\"padstack\")。",
            "★ APD 的 Edit Parts（`edit parts`，表單 fpbomedit）從 Physical Devices 選 device file 建"
            "元件時，package 取自 device file 的 `PACKAGE` 行，"
            "會蓋掉同一表單選的 Physical Package。device file 改過檔名、PACKAGE 行還是舊名時，"
            "Place Manually 到 PSMPATH 找舊名的 .psm，擺不上也不跳框，"
            "只在 journal 留一行 `\\e Cannot load symbol '<name>'`。"
            "把 PACKAGE 行改對即可。（APD 17.4 S024 GUI 實測，"
            "2026-10-12）",
            ".psm 內部記錄的名稱（以及 .dra 的 quick view 名稱）跟檔名不一致並不影響擺放，"
            "Place Manually 與 axlDBCreateSymbol 都照檔名載入，"
            "不必去改內部名稱。（APD 17.4 S024 實測，2026-10-12）",
            "拿第三方 netlist（netin）重現不了 device file 的 `PACKAGE` 寫錯，"
            "因為 netlist 的 package 欄會蓋過 device file，只印 `WARNING(SPMHNI-82): Package symbol '"
            "X' replaces device file package 'Y'`；要重現得走 Edit Parts。"
            "（APD 17.4 S024 實測，2026-10-12）",
            "devpath／psmpath 依序搜尋、先找到先用。共用庫路徑排在 `.` 前面時，"
            "在工作目錄修好的 device file 會被共用庫那一份蓋過，"
            "要嘛修共用庫那份，要嘛調整順序。（17.4 推論，未實測，"
            "2026-10-12）",
            "一個 padstack 只能有一個鑽孔。L 形的電鍍孔（例如 USB-C 外殼後腳：一條"
            "槽加往內的短腳）用兩支重疊的 pin 做，原理圖符號給兩個腳號、都接 GND。.dra "
            "裡沒有網路，兩支 pin 重疊在 TOP、BOTTOM 各報一個 pin-to-pin "
            "DRC：每個 L 形孔 2 個，這次的 USB-C 有兩個 L 形孔，共 4 個，是預期"
            "值。`nctape` 不輸出槽孔，這些重疊的槽要自己寫進鑽孔檔，見 artwork 主題"
            "。（17.2 S083 headless 實測，2026-12-02；鑽孔檔的部分 20"
            "26-12-03）",
            "形狀焊墊（.ssm 做的 shape pad）的 `axlDBGetPad` bBox，"
            "是以 pin 為中心的符號範圍，不是銅箔的位置：天線饋入腳讀到以饋入點為中心的 315×"
            "320 mil，實際的銅從饋入點往一側長。實際的銅用 `axlPolyFromDB(pi"
            "n ?layer \"ETCH/TOP\")` 讀。（17.2 S083 headless "
            "實測，2026-12-02）",
        ],
    },
    "padstack": {
        "title": "padstack 與 DEFAULT INTERNAL(SKILL 建立 vs padstack_editor XML)",
        "release": "Allegro 17.2-2016 S083",
        "verified": "實測 (2026-10-29):SKILL 建立、padstack_editor -x 產 .pad、"
                    "載入新建的含內層測試板讀回各層 pad。未在 23.1 重測",
        "signatures": [
            "axlDBCreatePadStack(t_name r_drill/nil l_pad [g_nocheck]) -> dbid",
            "  r_drill = make_axlPadStackDrill(?holeType 'CIRCLE_DRILL ?drillDiameter 0.254 ?plating 'PLATED",
            "            ?holeTolerance 0.0508:0.254 ?drillToolSize \"0.3556\" ?figure 'CIRCLE"
            " ?figureSize 0.3556:0.3556 ?drillChar \"+\")",
            "  l_pad 元素 = make_axlPadStackPad(?layer ?type ?figure ?figureSize [?radius ?corners])",
            "  ?layer: \"TOP\" \"BOTTOM\" \"DEFAULT_INTERNAL\" \"SOLDERMASK_TOP\" \"SOLDERMASK_BOTTOM\" ...",
            "axlPadstackToDisk([t_pad [t_outName]]) -> t     寫 <name>.pad 到目前目錄",
            "axlLoadPadstack(t_name) -> dbid                先找 DB,再從磁碟載入(官方文件寫 PADLIB 變數;"
            "17.2 實測在 env 設 padpath = . 時可載入工作目錄的 .pad)",
            "padstack_editor -x <file>.pxml                 非圖形:由 XML 產生 .pad(與 .log)",
            "padstack_editor -xo <file>.pad                 匯出成 XML(17.2 release notes doc/algPN 已記載,未實測)",
        ],
        "code": """\
; 讀回 padstack 各層定義(DB 裡有幾層 etch 就列幾層)
ps = car(setof(p axlDBGetDesign()->padstacks p->name == "MY_VIA"))
foreach( pd setof(x ps->pads x->figureName != "NULL")
    printf("%s %s %s %L\\n" pd->layer pd->type pd->figureName pd->bBox))
list(ps->drillDiameter ps->holeTolerance ps->drillToolSize)""",
        "gotchas": [
            "★ 在**兩層**的 symbol(或任何沒有內層的 DB)裡用 axlDBCreatePadStack 指定 \"DEFAULT_INTERNAL\","
            "定義會被丟掉:pads 只剩 TOP/BOTTOM,axlPadstackToDisk 寫出的 .pad 也一樣。"
            "Padstack Editor 對這種 padstack 的說法是:放進設計後**不會為內層加 pad** -- 電源/GND via 接不到 plane。",
            "DB 有內層時,DEFAULT_INTERNAL 會展開成**具名層**(例如 ETCH/INT1),.pad 存的是 INT1,"
            "不是 DEFAULT INTERNAL;之後刪掉那層,內層 pad 也跟著消失。",
            "SKILL 改不了 pad 層:axlPadstackEdit 只改全域屬性(usage、drill...),文件明寫不支援 pad layer。",
            "★ 要 DEFAULT INTERNAL 就走 XML:寫 .pxml(DTD 在 share/pcb/xml-formats/cdn_padstack.dtd,"
            "範例在 share/pcb/examples/padstack_xml/),layer 寫 DEFAULT_INTERNAL,"
            "跑 padstack_editor -x file.pxml,約 1 秒產出 <padstackname>.pad 與 .log。",
            "XML 的單位寫 MILLIMETER(單數)。MILLIMETERS 會得到 Padstack units ... is invalid,不產 .pad。",
            "★ 內層定義了 ANTIPAD_PAD 就必須同時定義 THERMAL_PAD,否則警告;"
            "**-x 非圖形模式遇到警告仍會跳 Padstack Errors 視窗**等人按(按 Close 後還會問要不要照樣存)。"
            "包裝程式要監看自己行程的可見視窗,出現就結束行程,不要留在使用者畫面上。",
            "★ .pad 檔頭的 quickview 文字(Begin Layer Circle / End Layer Circle ...)**不會列出 DEFAULT INTERNAL**,"
            "用字串判斷有沒有內層定義會誤判。要驗證就載入有內層的 DB:"
            "新板加 axlLayerCreateCrossSection 內層 -> axlLoadPadstack -> 讀 ps->pads 看 ETCH/<內層> 有沒有 REGULAR。",
            "ROUNDED_RECTANGLE 要同時給 ?radius 與 ?corners(\"UR-UL-LL-LR\" 四角都圓),"
            "radius 為 0 或 corners 對不上會變成一般 RECTANGLE(官方文件說明)。",
            "holeTolerance 是 pos:neg,讀回 (0.0508 0.254);drillToolSize 是字串識別,不參與計算。",
            "17.4 的 axlDBCreatePadStack 文件把 drill 結構寫成 make_axlPadStackPad,"
            "實際用的是 make_axlPadStackDrill(17.2 官方範例 dbcreate/pad.il 的寫法)。",
            "放 symbol 時 padstack 從 PADPATH 載入,所以交付的 .pad 才是板子真正用到的定義,見 symbol 主題。",
            "axlPadOnLayer(o layer) 會套用 pad suppression，但該層只要有 regular、anti 或 thermal 任一"
            "種 pad 就回 t（官方文件也這樣定義）。要判斷某層有沒有真正的 regular pad，"
            "同時要求 `axlDBGetPad(o \"ETCH/<layer>\" \"REGULAR\")->figure` 非 nil 與 axlPadOnLayer 回 t。"
            "（17.4 S024 headless 實測，2026-11-16）",
            "17.2 的 `make_axlPadStackDrill(?holeType 'OVA"
            "L_SLOT ?slotSize a:b ...)`，第一個值是 X、第二個是 Y，跟 "
            "FUNCS 的說明（f_width 是 Y 尺寸、f_height 是 X 行程）相反。"
            "寫 `?slotSize 0.6:1.9` 做出沿 Y 的槽（`drillFigureN"
            "ame` 是 `OBLONG_Y`），銅箔卻沿 X，旋轉放上板後孔和焊墊十字交叉。沿 X"
            " 的槽寫 `長:寬`，建完回讀 `drillFigureName`、`drillFigu"
            "reWidth`、`drillFigureHeight`，確認孔軸和銅箔同軸。（17.2"
            " S083 headless 實測，2026-12-02）",
        ],
    },
    "print": {
        "title": "格式字串與訊息輸出（axlMsgPut、fprintf、axlUIWPrint）",
        "release": "Allegro 17.4 S024／25.1 S050（各條標註）",
        "verified": "實測筆記彙整（2026-10～11），多數條目在 17.4 S024 與 25.1 S050 headless 實測，各條標註版本、實測程度與日期",
        "signatures": [
            "axlMsgPut(g_message_format [g_arg1 ...]) -> t   g_message_format 可為 list(t_format x_severity)",
            "axlUIWPrint(r_window/nil t_formatString [g_arg1 ...]) -> t/nil",
            "fprintf(p_port t_formatString [g_arg1 ...]) -> t",
            "printf(t_formatString [g_arg1 ...]) -> t",
            "sprintf({s_Var | nil} t_formatString [g_arg1 ...]) -> t_string",
            "axlMsgContextStart(g_format_string [g_arg1 ...]) -> r_context",
            "axlMsgContextGetString(r_context) -> lt_messages / nil",
            "error([S_message1 [S_message2] ...])   第一個參數可為格式字串",
        ],
        "gotchas": [
            "★ `axlMsgPut` 的第一個參數一律當 printf 格式解讀，"
            "後面沒有其他參數也一樣。把板上文字（net、device、路徑）直接當第一個參數，"
            "例如 `axlMsgPut(strcat(…))` 或 `axlMsgPut(sprintf(nil …))`，"
            "只要文字含 `%`（像 `%)`、`x%y`、結尾的 `100%`）就報 `illegal format spec`，"
            "整個程式中止。一律寫成 `axlMsgPut(\"%s\" msg)`，帶嚴重度時寫 `axlMsgPut(list(\"%s\" sev) msg"
            ")`。（17.4 S024／25.1 S050 headless 實測，2026-11-28）",
            "`fprintf`、`printf`、`axlUIWPrint` 的格式參數也一樣，"
            "把變數（檔名、net 名、報表內容）直接當格式傳入，遇到 `%` 就報 `illegal format spec` 或 `"
            "too many format specs`，呼叫端中止。寫成 `fprintf(port \"%s\" X)`、`printf(\"%s\" X)`、`axlU"
            "IWPrint(w \"%s\" X)`。（17.4 S024／25.1 S050 headless 實測，"
            "2026-11-28）",
            "格式裡的 `%d`、`%s` 比參數多（例如訊息文字本身含 `%s`）會報 `*Error* fprintf/sprintf: to"
            "o many format specs.`。沒包 errset 時呼叫端就此中止；"
            "包了 errset 則 errset 回 nil，這筆輸出沒寫出去，程式從 errset 之後繼續。"
            "兩種情況 Allegro 行程本身都不受影響。（17.4 S024／25.1 S050 headless 實測，"
            "2026-11-28）",
            "★ `sprintf` 是 nlambda（第一個參數不求值），`apply('sprintf cons(nil cons(fmt args)))` 會"
            "把 args 再求值一次。字串、數字、`t` 剛好沒事，一傳清單（例如 `getSkillPath()`）就報 `*Er"
            "ror* eval: not a function - \".\"`，整支 load 中斷。"
            "包裝函式要先 quote 每個參數，寫成 `apply('sprintf cons(nil cons(fmt mapcar(lambda((_a) l"
            "ist('quote _a)) args))))`。靜態審查看不出來，寫完要傳一個清單試跑。"
            "（17.4 S024 APD headless 實測，2026-10-15）",
            "nil 碰到格式輸出會中止呼叫端，不會印成 nil。`fprintf(p nil)`（格式是 nil，"
            "常見於變數沒取到值）報 `argument #2 should be a string`；"
            "`fprintf(p \"%s\" nil)` 報 `format spec. incompatible with data`。"
            "可能是 nil 的值改用 `%L` 印，或先寫 `or(x \"\")`。（17.4 S024／25.1 S050 headless 實測，"
            "2026-11-28）",
            "`axlMsgPut` 與 `axlUIWPrint` 印到 stdout 的內容超過 1023 個字元就被截掉；"
            "`fprintf` 寫檔不受限（實測 5000 個字元完整寫出）。"
            "JSON、清單 dump 這類長內容要寫檔，不要靠訊息輸出。"
            "（17.4 S024／25.1 S050 headless 實測，2026-11-28）",
            "`%L` 印浮點數只有 7 位有效數字，座標或電氣值會被四捨五入，"
            "拿 `%L` 的輸出做新舊版逐筆比對或回寫數值會失真。需要更多位數時改用指定精度的格式，"
            "例如 `%.6f`。（17.4 headless 實測，筆記日期 2026-10-27）",
            "`axlMsgPut` 嚴重度 0、1 和不帶嚴重度的寫法會立刻印到 stdout；"
            "嚴重度 2、3（警告、錯誤）在 `axlMsgContextStart` 開的 context 裡先暫存，"
            "不會馬上出現，要用 `axlMsgContextGetString` 取出。"
            "axl 函式自己印的警告（例如 `axlDBCreateSymbol`）也能用同一組 context 抓回字串，"
            "不必去翻 journal。（17.4 S024／25.1 S050 headless 實測，"
            "2026-11-28；抓 axlDBCreateSymbol 警告為 17.4 GUI 實測，"
            "2026-10-12）",
            "`axlMsgContextGetString` 取回的訊息不帶嚴重度前綴（`W-`、`E-`）；"
            "訊息文字裡的換行會把一則訊息拆成兩個字串，用字串個數算訊息數會多算。"
            "（17.4 S024／25.1 S050 headless 實測，2026-11-28）",
            "`-nographic` 下 `axlUIWPrint(nil …)` 只印到 stdout，"
            "不會寫進 allegro.jrl（`axlMsgPut` 則兩邊都有，見 docs/headless.md 第 7 節），"
            "而且它和 `printf` 各自 flush，printf 印的開始／結束標記夾不住中間的 axlUIWPrint 輸出。"
            "從 journal 撈訊息、或靠標記切 stdout 的 harness 都會漏掉它。"
            "（17.4 S024／25.1 S050 headless 實測，2026-11-28）",
            "格式裡的 `%` 比參數少時不會報錯，多出來的參數被靜默丟掉，"
            "`sprintf(nil \"abc\" 1)` 得 `\"abc\"`。漏寫一個 `%s` 只會讓輸出少一段，"
            "沒有任何提示。（17.4 S024／25.1 S050 headless 實測，"
            "2026-11-28）",
            "`error()` 的第一個參數依官方文件也可以是格式字串，"
            "推論和 axlMsgPut、fprintf 一樣，把含 `%` 的板上文字直接當訊息會先撞上格式錯誤，"
            "印不出原本要報的錯。寫成 `error(\"%s\" msg)`。（官方文件；"
            "推論，未實測，2026-11-28）",
        ],
    },
    "dbid": {
        "title": "dbid 失效與屬性快取（axlDBRefreshId）",
        "release": "Allegro 17.2／17.4 S024／25.1 S050（各條標註）",
        "verified": "實測筆記彙整（2026-09～11），GUI 項目是 17.4 S024 掛計時器實測，各條標註版本、模式、實測程度與日期；部分對照官方參考文件。",
        "signatures": [
            "axlDBRefreshId(o_dbid/nil) ⇒ o_dbid/nil   nil 代表全部 refresh；只更新物件本身，不更新它屬性裡的 dbid",
            "axlIsDBIDType(g_dbid) ⇒ t/nil   只判斷型別，已失效的 dbid 也回 t",
            "axlUIWTimerAdd(o_window x_timeout g_oneshot u_callback) ⇒ o_timerId/nil",
            "axlDBCloak(g_func [s_mode]/[ls_mode]) ⇒ g_return   官方文件：cloak 會讓既有的 dbid 變成 nil",
            "axlMeterCreate(title info enableCancel) / axlMeterUpdate(percent info) / axlMeterIsCancelled / axlMeterDestroy()",
            "axlDBCreateSymbol(refdes xy mirror rotation) ⇒ (dbid drcFlag) / nil",
            "axlShell(\"generaledit\")   實測會讓之前取得的 dbid 全部失效",
            "axlRenameNet / axlRenameRefdes",
            "axlGetSelSet() / axlSingleSelectObject / axlFinishEnterFun / axlCancelEnterFun",
        ],
        "gotchas": [
            "★ GUI 下，只要有 axlUIWTimerAdd 計時器的回呼在你的程式中途跑過一次（就算回呼什麼都不做）"
            "，之前取得的 dbid 就全部失效，`pin->number` 這類屬性讀成 nil，"
            "不報錯、默默漏資料。bridge 的 700 ms 輪詢器就是這種常駐計時器，"
            "所以「先收一串 dbid，再邊處理邊 axlMeterUpdate」的工具在 GUI 只產出約一成紀錄，"
            "headless 沒有事件迴圈，結果完整，測不出來。（17.4 S024 GUI 實測，"
            "2026-10-16）",
            "有進度條的迴圈，開始前先把要用的屬性讀成字串或數字，"
            "迴圈裡不持有任何跨過 axlMeterUpdate 的 dbid；兩次 axlMeterUpdate 之間依名稱重新取得的 db"
            "id 可以安全使用。急用時可先在命令列打 `ccbridgeunwatch` 停掉 bridge 輪詢，"
            "跑完再打 `ccbridgewatch`。（17.4 S024 GUI 實測，2026-10-16）",
            "★ GUI 下 axlSelect、axlEnterPoint、axlUIYesNo 等使用者操作的期間，"
            "計時器照常觸發（模態對話框擋不住），等待前取得的 dbid 全部失效，"
            "接著的刪除一個也沒成功，程式卻照印已刪除。axlUIYesNo 本身不殺 dbid，"
            "沒掛計時器時開著 50 秒，舊 dbid 照樣能刪物件；但無法保證使用者的 session 沒有計時器，"
            "25.1 的 clppaste 腳本裡 Yes/No 之後也全變 `dbid:removed`。"
            "任何互動等待之後一律依名稱或座標重取。（17.4 S024 GUI 實測，"
            "2026-10-17；25.1 S050／17.4 S024 clppaste 內實測，"
            "2026-11-20）",
            "★ `axlShell(\"generaledit\")`（以及內部呼叫它的狀態表單切換）會讓之前取得的所有 dbid 失效："
            "axlDBRefreshId 回 `dbid:removed`，axlDeleteObject、axlDBAddProp、axlDBDeleteProp 只印 `I"
            "nvalid database id argument - dbid:removed`，物件原封不動，"
            "程式卻照印成功。實測不會讓 dbid 失效的有 `axlShell(\"setwindow pcb\")`、axlDBControl、axlD"
            "BIgnoreFixed 與交易 start／commit。跨過 axlShell 的 dbid 一律重新 axlDBFindByName。"
            "（17.4 S024 headless 實測，GUI 亦遇到，2026-10-07）",
            "★ 失效的 dbid 傳給 pad 類函式會讓 Allegro 直接當掉，"
            "不是回 nil：一個 via dbid 在程式以 `axlShell(\"replay …\")` 跑完報表之後，"
            "再依序交給 axlDBGetPad、`pad->figure`、axlPadOnLayer，"
            "行程以 0xC0000005 結束（讀 NULL），"
            "errset 擋不住。官方文件說存取過期 dbid 不會讓程式崩潰，"
            "這是和它相反的實測。報表之後重新找到的同一個 via 就正常。"
            "跨過任何 axlShell 或程式執行的 dbid，一律依座標或名稱重取。"
            "（17.4 S024 headless 實測一次，2026-11-16）",
            "物件被刪掉後，留在全域變數裡的 dbid 印出來是 `dbid:removed`，"
            "`->objType` 回 nil 且不印警告，但 axlIsDBIDType 仍回 t（它只判斷型別），"
            "不能拿來判斷 dbid 是否還活著。把它交給 axl 函式只印 `*WARNING* (<函式>): Invalid databas"
            "e id argument - dbid:removed`，多半回 nil，不算 SKILL 錯誤，"
            "errset 攔不到，迴圈會默默跳過那筆。批次處理前先濾掉 `->objType` 為 nil 的 dbid，"
            "並自己計算成功筆數。（17.4 S024 headless 實測，GUI 亦遇到，"
            "2026-09-17）",
            "被計時器弄死的 dbid，axlDBRefreshId 救不回，回的是 `dbid:removed`，"
            "不是官方文件說的 nil，所以 `if(axlDBRefreshId(id) …)` 會把失效當成功；"
            "判斷失效改看 `->objType` 是不是 nil。只能依名稱、refdes 或座標重新取得，"
            "和 pin 座標快取那種 refresh 就好的情況不同。pin、net、DRC、cline 連 `axlDBGetDesign()` 的"
            " dbid 都會死，只有 axlGetParam 取得的 param dbid 不受影響，"
            "所以拿 `axlDBGetDesign()` 當鍵的快取在 GUI 每跳一次計時器就失效。"
            "（17.4 S024 GUI 實測，2026-10-16）",
            "GUI 下會處理視窗訊息、讓計時器回呼插進來的呼叫：axlMeterCreate、axlMeterUpdate、axlMeter"
            "IsCancelled（4 次裡 2 次）、axlChangeWidth（每次約跳 2 下），"
            "以及 axlSelect、axlEnterPoint、axlUIYesNo 的等待期間與 axlDBCloak 結束的那一刻。"
            "dbid 跨過這些呼叫就當作已失效。（17.4 S024 GUI 實測，"
            "2026-10-16～19）",
            "GUI 下實測不會讓計時器跑的呼叫：axlMsgPut、axlUIWPrint、axlSelectByName、axlFlushDisplay"
            "、`axlShell(\"done\")`、axlUIWRedraw、axlUIViewFileCreate、axlDBGetLength、axlDBFindByName"
            "、axlIsHighlighted、axlHighlightObject、axlDehighlightObject、axlCNSEcsetValueSet／Get、"
            "axlCNSMapClear、axlSingleSelectBox、axlAddSelectAll、axlSpreadsheet*、axlVisible*、`shel"
            "l()`、axlMeterDestroy、axlFormCreate、axlFormBuildPopup、axlFormSetField。"
            "dbid 在這些呼叫之間可以照常使用。（17.4 S024 GUI 實測，"
            "2026-10-16）",
            "官方文件寫明 axlDBCloak 的副作用是把既有的 dbid 都設成 nil，"
            "cloak 之前取得的 dbid 之後不能再用。GUI 下 cloak 結束的那一刻還會處理視窗訊息，"
            "已武裝的計時器就在這裡觸發（10 ms 計時器 22 次全中，"
            "同樣的呼叫不包 cloak 則不會），之後 axlDBRefreshId 救不回，"
            "重選約一成失敗，搬完後選取集也是空的。搬動與讀取都在 cloak 內做完，"
            "之後依座標或名稱重查，並預期偶爾重選不到。（官方文件；"
            "17.4 S024 GUI 實測，2026-10-19）",
            "刪除、建立 symbol 或 axlDBTransactionRollback 之後，"
            "component dbid 的 `->symbol` 與 symbol dbid 的 `->prop`（例如 FIXED）可能還是舊值。"
            "讀之前對 component 與 symbol 各呼叫一次 axlDBRefreshId；"
            "新 symbol 直接取 axlDBCreateSymbol 回傳值 `(dbid drcFlag)` 的 car（`->symbols` 清單跟不上"
            "變動，見 place 主題）。（17.2／17.4 實測，2026-10-01；"
            "17.4 S024／25.1 實測，2026-11-19～20）",
            "axlDeleteObject 刪掉 symbol、再用 axlDBCreateSymbol 原地重建後，"
            "`sym->pins` 與 `comp->pins` 回的仍是舊 pin：`->xy` 是舊位置、`->parent` 是 nil，"
            "要對每隻 pin 各呼叫 axlDBRefreshId 才正確。官方文件也說 axlDBRefreshId 只更新物件本身、不"
            "更新它屬性裡的 dbid，refresh symbol 不會連帶更新 pin。"
            "搬動元件後的 pin 座標快取見 docs/headless.md 第 12 節的對照表。"
            "（17.4 S024／25.1 實測，2026-11-21）",
            "axlRenameNet 之後，手上的 net 與 pin dbid 讀到的仍是舊名稱，"
            "要對 net 與 pin 呼叫 axlDBRefreshId 才看得到新名稱。"
            "axlRenameNet 與 axlRenameRefdes 之後最省事的做法是 `axlDBRefreshId(nil)` 全部 refresh，"
            "再用 axlDBFindByName 依新名稱重找；官方文件提醒全部 refresh 用多了會拖慢效能。"
            "（headless 實測，2026-11-12；headless 再確認，2026-11-28）",
        ],
    },
    "rollback": {
        "title": "transaction 與 rollback 的實際範圍",
        "release": "Allegro 17.4 S024／25.1（各條標註）",
        "verified": "實測筆記彙整（2026-09～11），rollback 範圍為 headless 實測，來路不明程式碼相關各條為設計分析，各條標註版本、實測程度與日期",
        "signatures": [
            "axlDBTransactionStart() -> 整數（巢狀深度，最外層 1）/nil",
            "axlDBTransactionCommit(<start 的回傳值>) -> t/nil",
            "axlDBTransactionRollback(<start 的回傳值>) -> t/nil   已 commit 後再呼叫仍回 t",
            "axlShellPost(t_command) -> t   目前的 SKILL 返回後才執行",
            "axlXSectionSet / axlDBCreateSymbol / axlDeleteObject / axlTransformObject   rollback 實測涵蓋",
        ],
        "gotchas": [
            "★ 已經 axlDBTransactionCommit 過的交易，再拿同一個 start 回傳值呼叫 axlDBTransactionRoll"
            "back 仍回 t，但什麼都沒還原。rollback 的回傳值不能當作已還原的證據，"
            "要讀回狀態比對。（17.4 S024 headless 實測，2026-11-12）",
            "★ axlDBTransactionRollback 撤不回 axlDBChangeDesignUnits，"
            "在交易裡改了單位或精度，rollback 之後設計仍是新單位，"
            "被捨入的座標也回不來。要試別的單位只能在板子複本上做，"
            "見 units 主題。（17.4／25.1 實測，2026-11-19）",
            "axlDBTransactionStart 的回傳值是巢狀深度，最外層是 1，"
            "不是唯一識別碼。所以在自己的交易裡執行來路不明的 SKILL，"
            "rollback 不是安全網，對方可以猜到深度、自己呼叫 axlDBTransactionCommit，"
            "之後外層的 rollback 撤不回那些修改，而且照樣回 t。"
            "要真正隔離只能在板子複本上跑。（深度值 17.4 S024 headless 實測，"
            "2026-11-12；猜值 commit 為設計分析，未實測，2026-09-19）",
            "axlDBTransactionRollback 實測能還原這些改動：axlDBCreateSymbol、axlDeleteObject 後再重建"
            "、axlTransformObject、被刪掉的 FIXED symbol（連同 FIXED 屬性），"
            "以及 axlXSectionSet 改層型別、厚度、材質、DK/DF 與改名（多層疊構全部改名後 rollback，"
            "狀態逐項相同，層上物件都在）。疊構部分只在 headless 驗過。"
            "（symbol 部分 17.4 S024／25.1 實測，2026-11-19～20；"
            "疊構部分 17.4 S024 headless 實測，2026-11-12）",
            "axlShellPost 送出的命令要等目前的 SKILL 返回後才執行，"
            "那時已經不在呼叫端的交易裡，呼叫端的 axlDBTransactionRollback 撤不回它造成的修改。"
            "用 start、執行、rollback 做試跑時，要把 axlShellPost 當成無法復原的動作。"
            "（17.4 設計分析，未實測，2026-09-19）",
            "axlDBTransactionCommit 回 t 或 nil，nil 表示沒有 commit。"
            "不檢查回傳值就印「完成」或寫紀錄的程式，commit 失敗時會誤報成功；"
            "要檢查，nil 就走錯誤路徑並 rollback。（官方文件，"
            "未實測失敗情境，2026-11-25）",
            "印 SKILL 物件會呼叫它的 printself 方法，這段程式碼由被測程式自己定義；"
            "先 rollback 再印回傳值，這段程式就在交易結束後執行，"
            "仍可能改到板子。要把結果轉成字串就在 rollback 之前做，"
            "或只接受基本型別的回傳值。（17.4 程式審查發現，未實測，"
            "2026-09-19）",
        ],
    },
    "place": {
        "title": "擺放元件 axlDBCreateSymbol（unplaced、footprint、外形）",
        "release": "Allegro 17.2／17.4／25.1（各條標註）",
        "verified": "實測筆記彙整（2026-09～11），多數為 17.4 S024 與 25.1 實測，各條標註版本、實測程度與日期",
        "signatures": [
            "axlDBCreateSymbol(t_refdes l_anchorPoint [g_mirror] [f_rotation] [t_embeddedLayer]) -> l_result/nil",
            "axlDBCreateSymbol(l_symbolData l_anchorPoint [g_mirror] [f_rotation] [t_embeddedLayer])   l_symbolData = (t_symbolName [t_symbolType [t_refdes]])",
            "  成功時 l_result = (dbid drcFlag)（實測）",
            "axlDBFindByName(s_type t_name) -> o_dbid/nil   例：axlDBFindByName('refdes \"U1\")->symbol",
            "axlDBRefreshId(o_dbid/nil) -> o_dbid/nil",
            "axlPolyFromDB(o_dbid/r_path ?endCapType ?layer ...) -> lo_polygon",
            "axlDBGetDesign()->symbols   只含已擺放的 symbol instance",
            "allegro -safe   不載入 pcbenv/env、cds_site 與啟動 SKILL（官方說明）",
        ],
        "gotchas": [
            "★ axlDBCreateSymbol 找不到 footprint（drawing 裡沒有、PSMPATH 上也沒有）時回 nil，"
            "console 只印 `E- (SPMHA1-161): Cannot open the design because of database problems`，"
            "看起來像板子壞了；看到這行先查 psmpath 上有沒有那個 footprint（缺 .pad 的情況見 symbol 主"
            "題）。footprint 只在 PSMPATH 的庫裡、drawing 還沒有時會自動載入，"
            "並印 `SPMHUT-48 Scaled value has been rounded off`，"
            "這行警告不代表失敗，成敗看回傳值。（17.4 S024 headless 實測，"
            "2026-10-07；17.4／25.1 再遇到，2026-11-19／20）",
            "★ axlDBGetDesign()->symbols 在同一個 session 裡跟不上變動：axlDeleteObject 刪掉元件後總數"
            "不變，剛用 axlDBCreateSymbol 建的 symbol 也不在裡面。"
            "不要拿總數判斷擺放或刪除有沒有成功，改用 `axlDBFindByName('refdes r)->symbol` 逐顆查，"
            "再對照座標。（17.4 headless 實測，2026-09-16；17.4 S024／25.1 再確認，"
            "2026-11-19／20）",
            "PACKAGE_HEIGHT_MAX 通常掛在 footprint 的 PLACE_BOUND shape 上，"
            "而這個 shape 只有擺好的 symbol 才有；零件一旦變回 unplaced，"
            "從 symbol、它的定義到 component 都讀到 nil。要高度就找同一個 footprint 另一顆已擺放的 sy"
            "mbol 來讀。這個屬性也可能掛在 compdef 上，只讀 shape 的函式會漏掉那一種。"
            "（25.1 實測，2026-11-21；compdef 一點來自審查意見，"
            "推論，未實測，2026-11-22）",
            "headless 加 `-safe` 啟動時不載入 pcbenv/env（官方說明），"
            "psmpath 只剩 \".\" 與 Cadence 範例庫；從沒擺過、footprint 只在自訂零件庫裡的元件在這種 session"
            " 一律放不上（SPMHA1-161、回 nil）。要在 headless 測放置，"
            "先把需要的 footprint 放到 psmpath 找得到的地方。（17.4 S024／25.1 headless 實測，"
            "2026-11-19／20）",
            "unplaced 元件沒有 symbol，不會出現在 axlDBGetDesign()->symbols，"
            "只掃 symbols 的工具完全看不到它們。要逐顆判斷 refdes 就用 `axlDBFindByName('refdes r)`："
            "整個回 nil 表示板上沒有這個元件，->symbol 為 nil 表示未擺放；"
            "這個查法也不會動到 selection set。（17.4 實測，2026-10-01；"
            "17.4 S024 headless 實測，2026-10-07）",
            "axlDBCreateSymbol 對已經擺好的 refdes 回 nil，不會多擺一顆，"
            "也不會搬動它；成功時回 (dbid drcFlag)，要 car 才拿到 dbid。"
            "要搬已擺的零件改用 axlTransformObject。（17.4 S024／25.1 實測，"
            "2026-11-19／20）",
            "`axlDBCreateSymbol(refdes list(x y) t rotation)` 可以直接把 unplaced 元件擺到 BOTTOM（第"
            "三個引數 t 是 mirror），DRC 0。擺完之後，先前取得的 component dbid 要 axlDBRefreshId 才看"
            "得到新的 symbol，見 dbid 主題。（17.2／17.4 實測，"
            "2026-10-01）",
            "斜 45 度零件的 ->bBox 是放大過、與座標軸平行的外框，"
            "會蓋到隔壁零件；用 bBox 判斷碰撞會誤判。"
            "碰撞要用 PLACE_BOUND 的多邊形判斷（凸包加分離軸檢查）。"
            "（25.1 實測，2026-11-21）",
            "擺過又被 axlDeleteObject 刪掉的 symbol，symdef 仍留在板子裡，"
            "axlDBCreateSymbol 不需要 library 就能重建；從沒擺過的元件才需要 footprint 在 psmpath 上。"
            "batch 主題提到 axlRunBatchDBProgram 存檔時會清掉沒用到的 symdef，"
            "中間跑過批次程式就不要指望這一點。（17.4 S024／25.1 實測，"
            "2026-11-19／20；symdef 被清掉一點為推論，未實測）",
            "symbol 底下 PLACE_BOUND shape 的 ->vertices 是 nil。"
            "要外形就 `axlPolyFromDB(shape)`，取 `car(結果)->vertices`，"
            "每個元素是 ((x y) arcRadius)。（25.1 實測，2026-11-21）",
            "pin 的設計座標 = sym->xy + R(sym->rotation) × M × pin->relxy。"
            "pin->relxy 是未旋轉、未鏡像的 symbol 本地座標；sym->isMirrored 為 t 時 M 把 x 取負，"
            "也就是先在 symbol 座標裡鏡像，再逆時針旋轉，最後平移。"
            "（17.4／25.1 實測，2026-11-21）",
            "要從網路找 pin 時，`net->pins` 一律是 nil：17.2 的 NET 物"
            "件沒有 `pins` 屬性（FUNCS 的 NET 屬性表與 `net->?` 都沒有）"
            "，跟有沒有擺件無關。netrev 剛建、還沒擺件的板子，網路上只有 `->unplace"
            "d` 計數。做法：先 `axlDBCreateSymbol` 擺件，再從 `axlDBG"
            "etDesign()->symbols` 的 `->pins` 取 `->net`。（1"
            "7.2 S083 headless 實測；沒有 pins 屬性出自 FUNCS 與擺件後"
            "的 `->?`，2026-12-02）",
            "零件庫路徑離線時（例如路徑所在的位置無法連線），`axlDBCreateSym"
            "bol` 讀不到 footprint，大多數零件都擺不上。要改擺位，就從已經擺好的板"
            "子出發，用 `axlTransformObject(sym ?move list(dx "
            "dy) ?angle da)` 搬：位移與角度都是相對值，先平移，再繞新的原點轉 da "
            "度（逆時針為正），不必讀零件庫。搬完逐顆讀回座標與角度核對。（17.2 S083 hea"
            "dless 實測，2026-12-02）",
        ],
    },
    "geometry": {
        "title": "幾何量測與點在多邊形內（axlAirGap、axlGeoPointInShape）",
        "release": "Allegro 17.4／25.1（各條標註）",
        "verified": "實測筆記彙整（2026-09～11），多數為 17.4 S024 headless 實測，各條標註版本與日期",
        "signatures": [
            "axlAirGap(o_item1 o_item2/l_xy [t_layer]/nil [s_mode]) -> l_airGapData/nil",
            "  s_mode 可為 nil、t、'anyLayer（只回距離 float）、'enhanced",
            "axlGeoPointInShape(l_point o_dbid/o_polygon [g_include_voids]) -> t/nil",
            "axlPolyFromDB(o_dbid/r_path ?endCapType ?layer ...) -> lo_polygon",
            "axlPolyExpand(o_polygon/lo_polygon f_expandValue s_expandType) -> lo_polygon/nil",
            "axlDBGetDesignUnits() -> (t_units x_accuracy x_dbuPerUU)/nil   1 dbu = 1.0/caddr(...)",
        ],
        "gotchas": [
            "★ 判斷點在不在板內不要用板框的 ->bBox：圓形或缺角的板子，"
            "bBox 角落其實在板外，曾有擺件腳本因此把模組擺到板外，也把放在那裡的零件當成已在板上而略過。"
            "改用 `axlPolyFromDB(板框 shape)` 取多邊形，再 `axlGeoPointInShape(point poly)`；"
            "要留邊界帶就先 `axlPolyExpand(poly <距離> 'NONE)`。"
            "（17.4 S024／25.1 實測，2026-11-24）",
            "★ `axlAirGap(a b t_layer 'anyLayer)` 回 float：兩物件重疊或剛好相碰時回 0.0，"
            "不是 nil，線寬也算進去（量邊緣到邊緣）。pad 邊緣不在格點上時，"
            "相碰的兩物件會量出約 0.005 mil 而不是 0.0，所以判斷相碰要用「小於 1 dbu」（1 dbu = `1.0/"
            "caddr(axlDBGetDesignUnits())`），不要用 null() 或 == 0.0。"
            "（17.4 S024 headless 實測，2026-09-17）",
            "空心矩形（axlDBCreateRectangle 的 fill 傳 nil）與空心圓的 objType 是 \"polygon\"。"
            "axlAirGap 對它量的是到邊線的距離，框內的物件也量得到正值，"
            "和官方文件說未填滿的 shape 目前視同填滿的說法相反，"
            "不能拿回 0 判斷「在框內」；對它的子線段呼叫 axlAirGap 則回 nil，"
            "要對 polygon 本身量。（17.4 S024 headless 實測，2026-09-17）",
            "axlGeoPointInShape 收到壞掉的多邊形引數時不丟錯誤，"
            "而是回 `(nil)`，errset 也擋不到。`(nil)` 是非空清單，"
            "在 SKILL 裡算真值，寫成 `if(axlGeoPointInShape(pt poly) …)` 會把每個點都當成在形狀內。"
            "結果要用 `eq(r t)` 判斷，剛好是 t 才算在內；呼叫前也先確認多邊形有效，"
            "無效時明確改走備案（例如退回 bBox）。（實測，2026-11-24；"
            "`(nil)` 會被 if 當成真是依 SKILL 真值規則推得，未實測）",
            "axlAirGap 量 pad 與非 pad 物件時若不給層，用的是 active layer 或 padstack 最上層（官方文件的寫"
            "法），所以底面的 via 會拿 TOP 的 pad 去量，底面間距算錯。"
            "量底面物件要明確傳 \"ETCH/BOTTOM\"。（17.4 S024 headless 實測，"
            "2026-09-17）",
            "axlAirGap 對文字量的是整個文字外框（含基線下方那段空白），"
            "不是筆畫，所以文字與線、pad 的間距會比畫面上看到的小；"
            "檢查文字間距時，容差要把這段空白算進去。（17.4 S024 headless 實測，"
            "2026-09-17）",
        ],
    },
    "layer": {
        "title": "疊構與層 axlXSection*（ETCH／CONDUCTOR）",
        "release": "Allegro／APD 17.4 S024（17.2 四條，各條標註）",
        "verified": "實測筆記彙整（2026-09-24～11-17），多在 17.4 S024 headless 以 -readonly 開板檔複本實測，各條標註版本、實測程度與日期",
        "signatures": [
            "axlXSectionGet(g_stackup/nil g_option) -> g_data/nil   g_option：x_position（0 為最上層空氣）、'all、'count、'top、'bottom、t_etchSubclass",
            "axlXSectionSet(g_option [g_xsectionDefStruct]) -> t/nil   實務寫法 axlXSectionSet(xs axlXSectionModify(?layerType \"CONDUCTOR\"))",
            "axlXSectionModify(<defstruct 屬性與值>) -> g_xsectionDefstruct/nil   例：?layerType ?name ?thickness",
            "axlXSectionCreate(t_stackup/nil g_option [g_xsectionDefStruct]) -> o_xsectionDBID/nil",
            "axlGetParam(\"paramLayerGroup:ETCH\")->groupMembers   只列具名層",
            "axlIsLayer(t_layer) -> t/nil   /   axlMapClassName(\"ETCH\")",
            "axlDBGetShapes(t_layer) -> l_dbid/nil   不受可見性與 find 設定影響",
            "axlMKSConvert(n_input t_inUnits [t_outUnits]) -> f_output/nil",
        ],
        "gotchas": [
            "★ `axlGetParam(\"paramLayerGroup:ETCH\")->groupMembers` 只列有名字的層。"
            "沒有名稱的 CONDUCTOR／PLANE 疊構 entry 不建 subclass，"
            "不會出現在清單裡，`->conductor` 也是 nil。拿它的長度推層數一定會錯，"
            "要數 `axlXSectionGet(nil 'all)` 或 `axlXSectionGet(nil 'count)`，"
            "再逐一看 layerType。（17.4 S024 headless 實測，2026-09-24）",
            "★ axlXSectionSet 的 ?name 撞到既有名稱時靜默失敗，"
            "不回 nil、不印警告，同一次呼叫的其他欄位照樣寫入。"
            "把介電層改成 CONDUCTOR／PLANE 時，就會留下型別改了、名字沒改的無名導體層。"
            "改名後一定要回讀 `->name`，不能只看回傳值。（17.4 S024 headless 實測，"
            "2026-09-24）",
            "★ 插入新層後，xsection dbid 的 `->number`／`->position` 不會更新。"
            "用 `axlXSectionCreate(nil 'bottom ...)` 插層後重抓 `axlXSectionGet(nil 'all)`，"
            "清單順序是對的，但插入點之後的 entry 仍是舊值，會有兩個 entry 自稱同一位置，"
            "`axlXSectionGet(nil 'bottom)->number` 也是舊的。按位置取的 `axlXSectionGet(nil N)` 正確；"
            "要位置就用 'all 清單的索引（單一 stackup 時）。（17.4 S024 headless 實測，"
            "2026-09-24）",
            "axlXSectionSet 帶的 ?name 等於目前名稱也會出事。同時改 ?layerType 時整筆被拒（SPMHDB-160"
            "），型別也沒改到；還原疊構快照時對 TOP、BOTTOM 重寫名稱也被拒（SPMHDB-167／168），"
            "印出像是失敗的錯誤。名稱沒變就不要帶 ?name。（17.4 headless 實測，"
            "2026-09-29；SPMHDB-160 為 17.4 S024，2026-11-12）",
            "`axlXSectionGet(nil N)` 的位置 0 是最上面的空氣層（官方文件有寫），"
            "1 才是 TOP。乾淨的 N 層板共 2N+1 個 entry，奇數位置是導體，"
            "但這只在每兩層導體之間剛好一層介電時成立；實板常見 prepreg＋core 兩層介電，"
            "奇偶從那裡整個位移。不要用位置奇偶推層型別，逐一讀 layerType。"
            "（17.4 S024 headless 實測，2026-09-24）",
            "APD 的導體類別是 CONDUCTOR（見 docs/headless.md 第 1.1 節），"
            "cline 的 `->layer` 與 via 的 `->startEnd` 回的是 `\"CONDUCTOR/<subclass>\"`，"
            "`axlIsLayer(\"ETCH/<subclass>\")` 在 APD 卻照樣回 t。"
            "用 `\"ETCH/...\"` 字串比對 layer 在 APD 會全部落空，"
            "只比 subclass，或先用 axlMapClassName 取得類別名。"
            "（17.4 APD 實測，筆記日期 2026-11-16）",
            "有名字的 DIELECTRIC 疊構層仍保有 ETCH subclass 的 param（type `\"DIELECTRIC\"`、isEtch nil"
            "），也仍是 paramLayerGroup:ETCH 的 groupMembers，"
            "層上甚至可能留著 path。只數 ETCH 成員分不出哪些其實是介電，"
            "要對照 xsection 的 layerType。（17.4 S024 headless 實測，"
            "2026-11-12）",
            "CONDUCTOR／PLANE 改成 DIELECTRIC 時，層上還有物件就被拒，"
            "訊息是 `SPMHDB-57 Cannot delete a subclass until all items on it are deleted`。"
            "空層改得過，結果就是具名介電層，可以拿來造測試板。"
            "（17.4 S024 headless 實測，2026-11-12）",
            "具名介電層改回導體，只要 `axlXSectionSet(xs axlXSectionModify(?layerType \"CONDUCTOR\"))`（"
            "或 `\"PLANE\"`）就會成功，名稱與層上物件都保留，但材質會自動變成 COPPER、厚度變成 1.2，"
            "需要時另外寫回。（17.4 S024 headless 實測，2026-11-12）",
            "對已是 DIELECTRIC 的層再寫一次 `?layerType \"DIELECTRIC\"`，"
            "即使型別沒變，conductivity 也會被改成 `0 mho/cm`。"
            "型別不變就不要帶 ?layerType。（17.4 S024 headless 實測，"
            "2026-11-12）",
            "要知道某個 ETCH subclass 上有沒有物件，又不想動可見性與 find filter，"
            "就走每條 net 的 `->branches`、`->children` 比對 `->layer`，"
            "再加上 `axlDBGetShapes(layer)`。改用 find filter 會踩到 `\"alltypes\"` 連 net 一起選、`\"te"
            "xts\"` 不是合法關鍵字。（17.4 S024 headless 實測一次，"
            "2026-11-12）",
            "命令列給不存在的 .brd 開出的新板（見 symbol 主題），"
            "預設疊構是 1.2 mil 銅、8 mil FR-4 介電；要別的厚度用 `axlXSectionSet(xs axlXSectionModif"
            "y(?thickness v))` 改。（17.4 S024 headless 實測，"
            "2026-11-17）",
            "17.2 APD 在空白 session 新建的設計，單位是 microns，"
            "導體層叫 TOP_COND／BOT_COND。用 SKILL 建合成測試設計時，"
            "座標用 `axlMKSConvert(v \"MICRONS\")` 轉，層名不要寫死 TOP／BOTTOM。"
            "（17.2 APD headless 實測，2026-10-05）",
            "17.2 的 `axlXSectionSet` 第一個引數不能給 nil。FUNCS 的"
            " NEEDS 說第一個引數一律要給 nil，同一"
            "頁的 SYNOPSIS 卻是 `axlXSectionSet(g_option [def"
            "struct])`，g_option 是 xsection dbid、銅層名稱或位置整數"
            "。照 NEEDS 寫成 `axlXSectionSet(nil \"BOTTOM\" def"
            ")` 會報錯（包在 errset 裡得到 nil）、厚度沒變；照 SYNOPSIS 給兩"
            "個引數，第一個給銅層名稱（`\"TOP\"`）或介電層的位置整數都有效（dbid 的寫法這次"
            "沒用到）。（17.2 S083 headless 實測，2026-12-02）",
            "改完疊構後，同一個 session 裡重讀 `axlXSectionGet(nil 'a"
            "ll)`，逐層的值還是舊的；總厚度 `axlXSectionGet(nil 'thick"
            "ness)` 卻已經是新值。同一個 session 裡用總厚度核對，逐層的值存檔、重開後"
            "再讀。（17.2 S083 headless 實測，2026-12-02）",
            "`axlXSectionGet(nil 'all)` 每一層的 `->thickness` 在 17.2 headless（`-nograph -readonly`）讀得到："
            "浮點數，單位是設計單位（實測的兩塊都是 mils 的板，讀到的就是 mil；別的單位沒試）。介電層和最上、最下的空氣層也有這個欄位（空氣層是 0），"
            "只要銅就先看 `->layerType` 是 CONDUCTOR 或 PLANE。用 `fprintf` 的 `%f` 寫出時，"
            "保險起見先過 `float()`：這次讀到的全是浮點數，但萬一哪個值是整數，`%f` 會不會出錯沒有試過。"
            "（17.2 S083 headless 實測讀值，2026-12-15）",
        ],
    },
    "highlight": {
        "title": "高亮與 cross-probe（axlHighlightObject）",
        "release": "Allegro 17.4 S024／25.1 S050（各條標註）",
        "verified": "實測筆記彙整（2026-09～11），cross-probe 各條是 headless 送出端對 17.4／25.1 GUI 接收端的實測，各條標註版本、實測程度與日期。",
        "signatures": [
            "axlHighlightObject([lo_dbid] [g_permHighlight]) ⇒ t/nil   nil = 暫時（預設），t = 永久",
            "axlDehighlightObject(lo_dbid/g_mode [g_permHighlight]) ⇒ t/nil   g_mode 為 'all 或 'nets，'all 時視同 t",
            "axlIsHighlighted(o_dbid) ⇒ x_highlightColor/nil   只回報永久高亮",
            "axlCustomColorObject([lo_dbid] [g_custom_color]) ⇒ t/nil",
            "axlShell(\"xprobe toggle\")   唯一有效的 cross-probe 開關，回傳值恆為 t",
        ],
        "gotchas": [
            "★ 同一台電腦上任何一個 Allegro（包括 `-nograph -safe` 的 headless）呼叫 `axlHighlightObj"
            "ect(sym t)` 或 axlDehighlightObject，都會以 cross-probe 事件廣播給每一個開著的 Allegro G"
            "UI：接收端畫面跳過去、高亮同名 refdes，留下的是永久高亮，"
            "要用 `axlDehighlightObject(sym t)` 清。headless 收不到 cross-probe，"
            "多個會高亮的 headless 可以平行跑；只要有人開著 GUI，"
            "就先暫停這類測試或關掉 cross-probe。（17.4 與 25.1 GUI 接收端實測，"
            "2026-11-21～22）",
            "★ 收到 cross-probe 的 GUI 可能被留在 shilite 命令裡（Display > Highlight，"
            "開著 Assign Pattern 對話框），這段期間從外部送進來的 SKILL 修改（`axlShellPost(\"skill .."
            ".\")`、bridge 請求）會被默默拒絕，例如 axlDeleteObject 回 nil。"
            "暫時高亮 `axlHighlightObject(o nil)` 也會廣播，送出的是不帶動作的 xrefdes，"
            "接收端當成選取，下一個高亮事件進來就卡進 shilite。"
            "關掉 Assign Pattern 對話框即可恢復。（GUI 接收端實測，"
            "2026-11-21；17.4 S024 再現，2026-11-22）",
            "axlDehighlightObject 的第二引數要跟高亮時一致：`axlDehighlightObject(o)` 清不掉永久高亮（"
            "回 nil，高亮還在），`(o t)` 標的要用 `(o t)` 清。"
            "但 `axlDehighlightObject(o t)` 不分是誰標的，使用者自己用 Highlight 命令標的永久高亮也會"
            "一起被清掉。工具要記下自己標過的物件、只清那些；只需要暫時標記時就用暫時高亮，"
            "清的時候不帶 t。（17.4 S024 headless 實測，2026-09-17；"
            "17.4 實測，2026-11-22）",
            "永久高亮會寫進資料庫，存檔後重新開啟仍在；工具標完不清，"
            "使用者一存檔就連高亮一起存進板子。反過來說，`-nograph` headless 下也寫得進去、能用 axlIs"
            "Highlighted 讀回，高亮邏輯可以在 headless 驗收。（17.4 S024 headless 實測，"
            "2026-09-30；17.4 S024／25.1 再確認，2026-11-19～20）",
            "其他會廣播給 GUI 的動作：axlCustomColorObject（送 xhilite，"
            "自訂色一樣不是安全的標記）、axlDBTransactionRollback（送 xdehilite）、刪除已高亮的 symbo"
            "l（只送 pin 層級的 xdehilite，接收端印 `No element found.`，"
            "symbol 的高亮留著沒清）。headless 的 axlSelectByName 與 axlClearSelSet 不送任何事件。"
            "（17.4 S024 GUI 接收端實測，2026-11-22）",
            "cross-probe 只能用 `axlShell(\"xprobe toggle\")` 切換，"
            "`xprobe on`、`xprobe off`、`xprobe status` 都是 Command not found。"
            "狀態讀不到：axlShell 不論切到哪邊都回 t，axlGetVariableList 與 axlUIMenuDump 的輸出也看不"
            "出來。成對 toggle 只能假設原本是開的，使用者若早已關掉，"
            "這段期間反而會被開啟，所以這種暫停要讓使用者自己勾選，"
            "並註明它假設原本是開的。（17.4 實測，2026-11-22）",
            "在送出端 toggle，同一個 SKILL 呼叫之內就停止送出；"
            "在接收端 toggle 則停止接收。每個新開的 session 都從「開」開始，"
            "要隔離測試用的 GUI，就在它啟動時以 `-s` 執行的 .scr 放一行 `xprobe toggle`。"
            "（17.4 實測，2026-11-22～24）",
            "暫時高亮（`axlHighlightObject(o)`，第二引數 nil）的壽命觀察結果不一致：一次在 clppaste 執"
            "行中，命令結束後高亮還留著，直到呼叫 axlDehighlightObject 才消失；"
            "另一份紀錄卻是命令結束就消失。不要指望它自己消失，"
            "用完一律自己 axlDehighlightObject。（25.1 S050 實測留存；"
            "17.4 S024／25.1 另一次實測為消失，2026-11-19～20）",
            "暫時高亮掛在物件上、不掛在 dbid 上：dbid 被計時器弄死之後，"
            "高亮照樣留在畫面上，但拿舊 dbid 呼叫 axlDehighlightObject 只會印 `Invalid database id ar"
            "gument - dbid:removed`，要重新取得物件再清。另外，"
            "一支以 axlAddSelectAll 全選物件的 SKILL 程式跑過一次，"
            "暫時高亮就被清掉。（17.4 S024 GUI 實測，2026-10-16）",
            "shape 不支援永久高亮，只能暫時高亮；官方文件的 axlIsHighlighted 頁也只列 symbol、net、pi"
            "n 與 DRC 可以高亮。axlIsHighlighted 只回報永久高亮，"
            "所以查不出 shape 有沒有被標，要追蹤就自己記清單。"
            "（25.1 S050／17.4 S024 實測，2026-11-20）",
            "axlIsHighlighted 回的是永久高亮的顏色編號，不是 t，"
            "暫時高亮查不到（見 docs/qtform.md）。axlCustomColorObject 上色之後，"
            "axlIsHighlighted 也回那個顏色，所以分不出「永久高亮」與「自訂色」，"
            "要區分就自己記錄標過什麼。（17.4 實測，2026-11-22；"
            "顏色編號另見官方文件）",
            "觀察 cross-probe 要看接收端 GUI 的 Command 視窗（journal 執行中讀不到，"
            "見 launch 主題），每個收到的事件會印 `Symbol \"<ref>\" Selected`、`highlighted.` 或 `dehig"
            "hlighted.`，pin 層級的 xdehilite 印 `No element found.`，"
            "事件延遲最多約 7 秒。（17.4 S024 GUI 實測，2026-11-22）",
        ],
    },
    "text": {
        "title": "文字、text block 與 clppaste 貼子圖",
        "release": "Allegro 17.4／25.1（各條標註）",
        "verified": "實測筆記彙整（2026-09～11），17.4 S024 與 25.1 S050 實測，各條標註實測程度與日期",
        "signatures": [
            "axlGetParam(\"paramTextBlock:<n>\") -> o_paramDbid/nil   屬性 ->width ->height ->charSpace ->lineSpace ->photoWidth",
            "axlSetParam(o_paramDbid) -> o_paramDbid/nil",
            "axlDBGetTextBlockCount() => x_textBlockCount",
            "axlDBTextBlockCreate(x_blockTemplate ?width ?height ?lineSpace ?charSpace ?photoWidth) => x_textBlock/nil   block 用完時回 nil",
            "make_axlTextOrientation(?textBlock ?rotation ?mirrored ?justify)",
            ".scr：clppaste / fillin \"<clp 名稱，不含副檔名>\" / setwindow form.mini / FORM mini assign_preserve_refdes YES / setwindow pcb / pick grid <x> <y>",
            "axlShellPost(t_command) ==> t   等目前的 SKILL 執行結束才執行 t_command",
            "axlShapeDynamicUpdate(o_shapeDbid/nil g_force) -> x_ood/nil",
            "axlSelectByName(t_objectType t_name/lt_name [g_wildcard]) -> lo_dbid/nil",
            "_clpSelectRotOrg   只記名稱，參數未記錄",
        ],
        "gotchas": [
            "★ .clp 寫死 text block 編號時，目標設計沒有那個 block，"
            "clppaste 就印 `Invalid Text Block - \"<N>\"` 並丟掉那筆文字，"
            "shape 照樣貼上；那個 block 存在時，字的大小則跟著目標設計同號 block 走，"
            "同一份 .clp 在不同設計上貼出 50×65 到 189×250 的字。"
            "改成先查 axlDBGetTextBlockCount()，找寬、高、字距、筆寬相符的 block，"
            "沒有就用 axlDBTextBlockCreate 新建。（17.4 實測，"
            "2026-11-12／11-13）",
            "`axlGetParam(\"paramTextBlock:N\")` 在 N 超過設計的 text block 數時仍回非 nil 的物件，"
            "不能拿回傳值判斷 block 存不存在。要看回傳物件的 `->width` 是不是 nil，"
            "或直接和 axlDBGetTextBlockCount() 比。（17.4 實測，"
            "2026-11-12）",
            "text block 的數量每個設計不同。17.4 新建的設計只有 16 個，"
            "既有設計實測從 19 到 64 個都有，17.4 最多 64 個（用完時 axlDBTextBlockCreate 回 nil，"
            "見官方文件）。程式或 .clp 寫死的 block 編號，換一塊設計就可能不存在或尺寸不同，"
            "見本主題 clppaste 那幾條。（17.4 實測，2026-11-12／11-13）",
            "改文字大小可以直接改 `axlGetParam(\"paramTextBlock:<n>\")` 的 height、width、charSpace、li"
            "neSpace、photoWidth，再 axlSetParam。symbol 上的文字用的是板上的 text block 定義，"
            "所以用到這個 block 的字都會跟著變，之後 refresh symbol 也不會變回去。"
            "（17.4 S024 headless 實測，2026-11-17）",
            "文字的 bBox 含筆畫半寬（photoWidth/2），left 對齊的字 minX 比 anchor 小半個筆畫寬；"
            "bBox 下緣還包含基線下方約 0.4 倍字高的空白。用 bBox 推算文字往哪邊長，"
            "或量字和其他物件的間距時，容差要大於半個筆畫寬。（17.4 S024 headless 實測，"
            "2026-11-17）",
            "底面鏡像文字的生長方向相反，left 對齊往 -x 長，right 對齊往 +x 長。"
            "依對齊方式推算文字範圍前，先看它是不是 mirrored。"
            "（17.4 S024 headless 實測，2026-11-17）",
            "★ clppaste 執行 .clp 的過程中，axlShapeDynamicUpdate 一律失敗，"
            "回 1，shape 的 fillOOD 仍是 t。在 .clp 裡改用 `axlShellPost(\"skill myCheck()\")` 排一個後"
            "續命令，它等 clppaste 結束才執行，在那裡更新 dynamic shape 就會成功。"
            "（25.1 S050／17.4 S024 實測，2026-11-20）",
            "★ clppaste 的 preserve refdes 只能指派 logic 裡已經存在的 refdes。"
            "貼一個板上沒有的子電路，所有元件都報 `Refdes not found`，"
            "變成沒有名字的元件。要重貼已經擺好的子電路，先用 `axlSelectByName(\"REFDES\" r)` 加 axlDele"
            "teObject 刪掉那份子電路已擺的元件，再貼。（17.4 S024 headless 實測，"
            "2026-09-16）",
            "clppaste 可以寫進 headless 的 .scr，順序照 GUI journal：`clppaste`、`fillin \"<clp 名稱，"
            "不含副檔名>\"`、`setwindow form.mini`、`FORM mini assign_preserve_refdes YES`、`setwindow"
            " pcb`、`pick grid <x> <y>`。加 `-readonly` 也貼得上。"
            "（17.4 S024 headless 實測，2026-09-16）",
            "clppaste 把 .clp 當成一支自給自足的 SKILL 程式執行，"
            "不需要任何 `_clp*` 前置函式；座標是絕對座標，除非 .clp 裡呼叫了 `_clpSelectRotOrg`。"
            "（25.1 S050／17.4 S024 實測，2026-11-20）",
        ],
    },
    "form": {
        "title": "表單、FORM 腳本與互動等待",
        "release": "Allegro 17.2／17.4／25.1（各條標註）",
        "verified": "實測筆記彙整（2026-09～11），各條標註版本、實測程度與日期；少數條目來自官方文件或推論，已在條末註明",
        "signatures": [
            "axlFormCreate(s_formHandle t_formfile/(t_formName t_contents) [lt_placement] g_formAction g_nonBlock [g_stringOption]) -> r_form/nil",
            "axlFormClose(r_form) -> t/nil   不觸發 callback",
            "axlIsFormType(g_form) -> t/nil   關閉後仍回 t",
            "axlFormGetField(r_form t_field) -> g_value/nil",
            "axlFormGridEvents(r_form t_field s_event/(s_event1 ...)) -> t/nil   '(change) 才有勾選與編輯事件",
            "axlFormGridSetBatch(r_form t_field s_callback g_pvtData) -> t/nil   g_pvtData 會被 eval，傳 nil",
            "setwindow form.<表單檔名>  /  FORM <表單檔名> <欄位> <值>   .scr 或 axlShell 驅動表單",
            "axlDMFileBrowse   -nographic 下直接回 nil",
        ],
        "gotchas": [
            "★ 用 .scr 的 `FORM` 行驅動 SKILL 表單時，callback 裡的 `axlShell(\"done\")` 會被表單接走而"
            "把表單關掉，後面的 FORM 行全部卡到逾時；GUI 下真的按按鈕時，"
            "同一個 `axlShell(\"done\")` 不會關表單。headless 表單測試要避開 callback 裡的 `axlShell(\"d"
            "one\")`，或預期表單已經關了。（17.4 headless 實測，"
            "GUI 人工確認，2026-09-17）",
            "阻擋式的 inline 表單要給 callback，例如 `axlFormCreate(... 'cb nil)`。"
            "沒有 callback 時，Allegro 在 axlFormDisplay 返回前就自動關掉表單（官方文件），"
            "之後讀不到任何欄位值。（25.1 S050／17.4 S024 實測，"
            "2026-11-20）",
            "`axlFormGridSetBatch(form field 'cb pvt)` 會 eval `pvt`，"
            "傳字串清單時第一個字串被當成函式呼叫，報 `*Error* eval: not a function - \"<第一個字串>\"`"
            "，grid 一列都沒有。pvt 傳 nil，callback 自己讀全域狀態。"
            "（17.4 APD headless 實測，2026-10-05）",
            "`axlIsFormType(form)` 在 `axlFormClose` 之後仍回 t，"
            "不能拿來判斷表單還開著。存表單 handle 的全域變數在關閉後、以及每次 `axlFormCreate` 之前都"
            "設成 nil。（17.4 APD headless 實測，2026-10-05；每次建立前重設 nil 於 25.1 S050／17.4 S0"
            "24 實測，2026-11-20）",
            "`axlFormGetField` 讀 enum 欄位時，若目前選的是分隔列，"
            "回傳整數 0 而不是字串。讀值後先檢查型別再當字串用。"
            "（17.4 S024 GUI 實測，2026-11-29）",
            "同一個 group 的 `CHECKLIST \"x\" \"grp\"` 欄位是 radio，"
            "切換時被取消的那一項也會觸發 callback，值是 nil。"
            "callback 先看值，只處理變成 t 的那一項。（17.4 S024 headless 實測，"
            "2026-09-17）",
            "程式呼叫 `axlFormClose` 不會觸發表單的 callback；"
            "靠 callback 收尾（還原可見性、清高亮等）的工具，要在呼叫端自己再做一次。"
            "（17.4 S024 GUI 實測，2026-11-19）",
            "17.4 `-nographic` 下表單的 grid 都能用，但 FORM 腳本的 change 會繞過 `noEdit`，"
            "標成不可編輯的格子照樣被改。不能拿 noEdit 當防呆，"
            "也不能用 FORM 腳本驗證 noEdit。（17.4 APD headless 實測，"
            "2026-10-05）",
            "`axlSelect` 等待中，表單按鈕與熱鍵子命令的回呼就在等待裡執行，"
            "所以動作可以直接寫在回呼裡，不必等 axlSelect 返回再處理，"
            "也就避開兩者之間計時器插隊讓 dbid 失效的空檔。回呼裡再呼叫 `axlEnterPoint`（巢狀等待）也"
            "正常，點空白、點物件、等待中按 Oops／Done 都沒問題。"
            "（17.4 S024 GUI 實測，2026-10-19）",
            "互動命令在 Pick（巢狀 `axlEnterPoint`）等點時送 `cancel`，"
            "只會結束這次等點，外層命令照樣在跑，之後送的動作會落進同一個命令裡。"
            "自動化收拾逾時時，要確認命令真的結束再往下走。（17.2 S083 GUI 實測一次，"
            "2026-10-20）",
            "`-nographic` 下 `axlFormCreate` 的表單照樣會開，.scr 用 `setwindow form.<表單檔名>` 加 `"
            "FORM <表單檔名> <欄位> <值>` 就能點 radio、按按鈕，"
            "可以拿來做 headless 表單測試；內建表單的同樣寫法見 docs/headless.md 第 12 節。"
            "（17.4 headless 實測，2026-09-17）",
            "SKILL 裡呼叫 `axlShell(\"FORM <表單> <欄位> <值>\")` 會同步驅動表單，"
            "不必另寫 .scr。這樣驅動時，callback 結尾經巢狀 replay 再執行 `axlShell(\"done\")` 的按鈕，"
            "沒有把表單關掉。（17.4 APD headless 實測，2026-10-05）",
            "內建表單的名稱就是 `share\\pcb\\text\\forms\\<名稱>.form` 的檔名，"
            "`FORM <名稱> <欄位>` 的欄位名照 .form 裡的 FIELD；"
            "選單檔 `allegro.men` 也能對照，例如 `artwork;FORM film_control general_parameters`。"
            "（17.4 headless 實測，2026-11-17）",
            "grid 的勾選框與文字格要先用 `axlFormGridEvents(form field '(change))` 開啟變更事件才收得"
            "到，預設只有 rowselect；寫法見官方範例 `share/pcb/examples/skill/form/grid/fgrid.il`。"
            "官方也提醒只開真的會處理的事件，開了的事件都會被記進腳本。"
            "（官方文件，未實測，2026-10-05）",
            "表單檔要多行的 `STRFILLIN`，`FSIZE w h` 必須寫在 `STRFILLIN w len` 那一行之後；"
            "照 BNF 把 FSIZE 放在前面只會得到單行欄位。（17.4 S024 GUI 實測，"
            "2026-11-19）",
            "`TAB ... ENDTAB` 裡的 FLOC、TLOC 是相對於分頁區域的座標（y 1 就在分頁標籤正下方），"
            "不是相對整個表單。（17.4 S024 GUI 實測，2026-11-19）",
            "要顯示程式可改寫的多行文字，用 `TEXT \"x\" LABEL` 加 `TLOC` 與 `FSIZE w h`，"
            "之後 `axlFormSetField` 可以更新內容。（17.4 S024 GUI 實測，"
            "2026-11-19）",
            "表單的 FILLIN 類欄位最多放 1024 個字元，其他欄位的顯示文字與 label 上限是 128（官方文件的"
            "表單檔說明，17.4 與 25.1 的 FILLIN 上限同為 1024）。"
            "長字串要拆開或改用別的方式顯示。（官方文件，未實測，"
            "2026-11-19）",
            "開發中重新 load 定義表單全域變數的 .il，頂層的指派會再跑一次，"
            "把那個變數重設，已經開著的表單就不再是程式手上的那一個。"
            "reload 後先關掉表單再重開。（17.4 GUI 實測一次，筆記日期 2026-11-28；"
            "重載會重跑頂層指派另見 17.4 headless 實測，2026-09-22）",
        ],
    },
    "shellpost": {
        "title": "對執行中的 GUI 送命令（axlShellPost／計時器／sendcmd）",
        "release": "Allegro 17.2／17.4／25.1（各條標註）",
        "verified": "實測筆記彙整（2026-09～11），各條標註版本、實測程度與日期；少數條目來自官方文件或推論，已在條末註明",
        "signatures": [
            "axlShellPost(t_command) -> t   一律回 t；SKILL 返回後才執行，命令錯誤只進 journal",
            "axlUIWTimerAdd(o_window x_timeout g_oneshot u_callback) -> o_timerId/nil   只在 UI 等待中觸發",
            "axlOpenDesign(?design t_design ?mode t_mode ?noMru g_noMru) -> t_design/nil   mode 可為 \"w\"、\"wf\"、\"n\"（可加 \"l\"），沒有 \"r\"",
            "allegro_sendcmd.exe   stdin 每行一條命令，以 WM_COPYDATA 送給第一個標題含 Allegro 的頂層視窗（17.4 無接收端）",
            "WM_COPYDATA（17.2）：lpData = ASCII 命令＋換行＋NUL，dwData 640251921，wParam 0，送到 MainWindowHandle",
            "allegro.exe -safe ...   不執行 allegro.ilinit",
            "axlShellPost(\"replay <file.scr>\")   非同步重播 .scr",
        ],
        "gotchas": [
            "★ `allegro_sendcmd.exe` 在 17.4 上送什麼都不會執行，"
            "卻照樣 exit 0、不印錯誤（docs/deploy.md 記為原因未明）。"
            "它用 WM_COPYDATA 把命令送給第一個標題含 `Allegro` 的頂層視窗，"
            "而 17.4 的 Qt 主視窗（`Qt5QWindowIcon`）與同一行程的其他 Qt 視窗都沒有 WM_COPYDATA 接收端"
            "；同一條命令在 17.2 照常執行。17.4 要從外部送命令，"
            "改靠 Allegro 內的計時器輪詢請求檔。（17.4／17.2 GUI 實測，"
            "2026-10-12；17.4 首見於 2026-09-07）",
            "★ SKILL 停在 `axlUIConfirm` 這類強制回應框時，計時器照樣觸發，"
            "但計時器裡 axlShellPost 的命令在 17.4 延到框關掉才執行，"
            "在 17.2 則直接丟掉，不報錯。靠 axlShellPost 的輪詢器在請求還沒被執行前要重送，"
            "並設重送上限。（17.4／17.2 GUI 實測，2026-10-13）",
            "★ `axlShellPost(\"skill ...\")` 的 SKILL 運算式只要帶有雙引號字串引數，"
            "例如 `axlShellPost(\"skill foo(\\\"x\\\")\")`，post 出去就不會執行，"
            "也沒有錯誤。引數改放全域變數或檔案，再 post 不含引號的命令，"
            "例如 `axlShellPost(\"skill myRun()\")` 或註冊過的命令名。"
            "（17.4 實測，2026-09-19）",
            "ccbridge 的 `allegro_command` 只走 `allegro_sendcmd.exe`，"
            "沒有輪詢器備援，在 17.4 上回 `sent` 卻什麼都沒做（狀態列一直是 Idle）。"
            "要像在命令列打字那樣執行註冊命令或開表單，改用 `allegro_eval` 送 `axlShellPost(\"<命令>\")"
            "`，Allegro 閒置時就會執行。（17.4 GUI 實測，2026-11-16；"
            "2026-11-29 再遇）",
            "GUI 停在互動命令裡時（例如收到其他 Allegro 的 cross-probe 事件後卡在 `shilite`，"
            "見 highlight 主題），經 `axlShellPost(\"skill ...\")` 或 bridge 送進來的 SKILL 編輯會被靜默"
            "拒絕，`axlDeleteObject` 回 nil、沒有錯誤。先結束那個命令再送。"
            "（17.4 GUI 實測，2026-11-21）",
            "`allegro_sendcmd.exe` 對每個頂層視窗用同步的 `SendMessageW(WM_GETTEXT)` 讀標題，"
            "沒有逾時；只要有一個視窗沒回應（例如還在載入、Not Responding 的 Allegro），"
            "它就跟著卡住，實測 12～30 秒。ccbridge 的 `allegro_eval`、`allegro_status` 等回應前會先同"
            "步呼叫它（30 秒逾時），每次都慢 30 秒時先找沒回應的視窗或卡在結束中的 allegro.exe，"
            "或加 `--no-send`。（17.4 實測，2026-10-12；2026-11-29 有三個卡住的 headless 行程時再遇一"
            "次）",
            "`allegro_sendcmd.exe` 只挑第一個標題含 `Allegro`（區分大小寫）的頂層視窗，"
            "不看 PID。同時開著幾個 Allegro（例如 17.4 與 25.1）時，"
            "觸發命令可能送進別的 session，標題含 Allegro 的瀏覽器分頁也可能被選中。"
            "多個 Allegro 並存時，`allegro_eval` 一律加 `--no-send`，"
            "只靠擁有者那個 session 的輪詢器。（推論，未實測，2026-10-12；"
            "2026-11-20 疑似誤送一次，未確認）",
            "同一台機器開兩個 GUI、都載入 ccbridge.il 時，只有握著 `owner.lock` 的那個執行請求，"
            "另一個不武裝；`allegro_status` 會列出擁有者的 PID。請求（連 `axlOSExit` 都算）"
            "落在擁有者開著的那塊板上，不一定是你要的那塊，寫入類請求帶 `design` 指定板名，"
            "不符就不執行。換擁有者：舊的打 `ccbridgeunwatch`，新的打 `ccbridgewatch`。"
            "2026-12-23 以前的 ccbridge.il 沒有這個機制，兩個 session 會各拿走一部分請求。"
            "headless 的同類情況見 docs/headless.md 第 2 節。（17.4 實測，"
            "2026-12-23；第二個 GUI 用 `-safe` 啟動就不載入 ccbridge，17.4 實測，"
            "2026-11-22）",
            "計時器裡 axlShellPost 的命令在其他等待狀態下照常立刻執行：SKILL 停在 `axlEnterPoint` 等點"
            "時（17.2、17.4 都是），以及 17.4 上停在 axlFormCreate＋axlUIWBlock 的阻擋式表單或 `axlEn"
            "terString` 提示時。`axlEnterString` 收到的仍只有使用者打的字，"
            "post 的命令不會被當成輸入。（17.2／17.4 GUI 實測，"
            "2026-10-13～14）",
            "`axlUIWTimerAdd(nil ms nil 'cb)` 在 17.2 與 17.4 都能用；"
            "17.4 上 `move` 這類互動命令進行中計時器照常觸發，"
            "回呼裡也讀得到資料庫。所以「外部寫請求檔、Allegro 內的計時器去撿」的拉取式通道兩版都可行"
            "，計時器回呼本身的限制見 docs/limits.md 第 2 條。"
            "（17.2／17.4 GUI 實測，2026-10-12）",
            "要在 GUI 重現使用者的操作，可以把使用者 journal 的 `\\i` 行（命令、`FORM ...`、`pick grid"
            " x y`）抄成 .scr，再 `axlShellPost(\"replay <path>\")`。"
            "它非同步執行，axlShellPost 一律回 t，命令出錯也不會回到送出的 SKILL，"
            "只寫成 journal 的 `\\e` 行，而 journal 要到 Allegro 結束才寫出（見 launch 主題）。"
            "（17.4 GUI 實測，2026-10-12）",
            "replay 腳本裡的 `save` 下一行沒有 `fillin \"<檔名>\"` 時，"
            "GUI 會停在檔名空白的 Save 對話框等人按，headless 不會出現（`-nographic` 下 fillin 的用法"
            "見 docs/headless.md 第 12 節）。要在 GUI 跑的 .scr，"
            "每個 save 都要緊接 fillin。（17.4 GUI 實測，2026-11-16；"
            "拿掉沒有 fillin 的 save 後 17.4／17.2 GUI 都不再跳框）",
            "在執行中的 session 換設計用 `axlOpenDesign(?design <path> ?mode \"wf\" ?noMru t)`，"
            "`\"wf\"` 不問是否存檔，`?noMru t` 不寫進最近開啟清單。"
            ".brd、.dra、.mcm 都換得過去，SKILL 計時器（輪詢器）不會停；"
            "官方文件寫明它會讓所有 dbid 失效並清空選取集。（17.4 PCB／APD GUI 實測，"
            "2026-10-12）",
            "`axlOpenDesign` 沒有唯讀模式，25.1 對 `?mode \"r\"` 直接報 illegal；"
            "17.4 官方文件也寫 r 不支援，可用的只有 `\"w\"`、`\"wf\"`、`\"n\"`（加 `l` 不上鎖）。"
            "25.1 APD GUI 用 `\"w\"` 或 `\"wf\"` 開既有的 .mcm 時跳出 `File Exists. Overwrite?`（回答 No）"
            "，和 17.4 上 `\"wf\"` 直接切換不同；25.1 換設計先用 File > Open 輸入路徑。"
            "（25.1 APD GUI 實測一次，2026-11-27）",
            "從 SKILL 結束 GUI 時，先用 `axlOpenDesign(?design <未修改的設計> ?mode \"wf\")` 切到沒修改"
            "過的設計，再 `axlShellPost(\"exit\")`，就不會卡在存檔詢問，"
            "約 1 秒內結束。（17.4 GUI 實測，2026-10-12）",
            "17.2 可以自己送 WM_COPYDATA 執行 console 命令，對目標 allegro.exe 行程的 `MainWindowHand"
            "le`（class `QWidget`）SendMessage，資料是 ASCII 命令＋換行＋NUL，"
            "dwData 用 sendcmd 的 640251921（接收端不檢查），wParam 0，"
            "約 0.2～0.5 秒執行完。直接指定 PID 的主視窗，比 sendcmd 的標題比對可靠。"
            "（17.2 GUI 實測，2026-10-12）",
            "17.2 的 WM_COPYDATA 命令是在訊息處理裡同步執行的，"
            "會開對話框的命令（例如 `exit` 跳出存檔詢問）會讓 SendMessageTimeout 逾時。"
            "逾時不代表沒執行，別因此重送，改看命令的效果。（17.2 GUI 實測，"
            "2026-10-12）",
            "17.4 執行時另有 `cdsMsgServer -mpssession`，在所有網路介面開 3 個 TCP 埠；"
            "那是 Cadence 私有的跨工具通訊，不能當外部送命令的通道。"
            "（17.4 GUI 實測一次，2026-10-12）",
        ],
    },
    "gui": {
        "title": "外部驅動 Allegro GUI（視窗、對話框、送鍵）",
        "release": "Allegro 17.2／17.4／25.1（各條標註）",
        "verified": "實測筆記彙整（2026-10～11），各條標註版本、實測程度與日期",
        "signatures": [
            "PrintWindow(hwnd, PW_RENDERFULLCONTENT)：不搶焦點擷取視窗",
            "PostMessageW(hwnd, WM_CHAR, …) 逐字送，最後 PostMessageW(hwnd, WM_KEYDOWN, VK_RETURN, …)",
            "ShowWindowAsync(hwnd, 4)：4 = SW_SHOWNOACTIVATE，還原但不搶焦點",
            "(New-Object -ComObject WScript.Shell).AppActivate(<pid>)：PowerShell 依 PID 帶到前景",
            "Process.CloseMainWindow()：.NET，正常關閉 GUI",
            "axlUIWExpose(r_window/nil) ⇒ t/nil",
            "axlWindowBoxSet(l_bBox) ⇒ l_bBox/nil：回傳調整後的框",
            "x <x> <y>：命令列，互動命令中精確點選",
            "showhide text|options|find|vis：命令列開關 dock 面板",
        ],
        "gotchas": [
            "★ Allegro 主視窗最小化時，它擁有的 SKILL 表單與 Qt 對話框也一起藏起來，"
            "外部程式點不到按鈕、UIA 也看不到對話框，看起來像當掉，"
            "其實沒有。操作前先用 `ShowWindowAsync(hwnd, 4)`（SW_SHOWNOACTIVATE，"
            "不搶焦點）把主視窗還原。（17.4 GUI 實測，2026-10-19；"
            "UIA 部分實測一次，2026-11-20）",
            "★ 用開始功能表捷徑想切到已開的 Allegro，其實會再啟動一個新的 Allegro、跳出 Product Choic"
            "es，就算按 Cancel，pcbenv 裡的設定檔也已經被改寫（見 env 主題）。"
            "聚焦自己的 Allegro 改用 PowerShell `(New-Object -ComObject WScript.Shell).AppActivate(<p"
            "id>)`，多開的那個用 `taskkill /PID <pid> /T /F` 連子行程一起結束。"
            "（17.4 S024 GUI 實測，2026-11-18；25.1 APD 實測一次，"
            "2026-11-27）",
            "官方文件說 axlUIWExpose 會把視窗帶到所有視窗最前面（傳 nil 是主視窗），"
            "實測想用它把 Allegro 主視窗拉到前景時，被 Windows 的前景鎖擋下，"
            "視窗上不來。改由外部程式依 PID 呼叫 `AppActivate(<pid>)`。"
            "（17.4 S024 GUI 實測一次，2026-11-29）",
            "★ C# 或 PowerShell 用 DllImport 宣告 PostMessage 卻沒寫 `CharSet = CharSet.Unicode`，"
            "會綁到 PostMessageA，`WM_CHAR` 的每個 UTF-16 字元被截成一個位元組、依系統字碼頁（例如 CP"
            "950）解讀，中文到 Allegro 變亂碼，看起來像命令列不吃非 ASCII。"
            "其實命令列吃 Unicode，貼上含中文路徑的 `skill load(\"…\")` 能載入；"
            "送非 ASCII 用 PostMessageW 或真的 Ctrl+V。（17.2／17.4 GUI 實測，"
            "2026-10-13）",
            "★ 17.4 可以對主視窗或畫布子視窗（最大的可見 `Qt5QWindowOwnDCIcon`）逐字 post `WM_CHAR`、"
            "最後送 `WM_KEYDOWN VK_RETURN`，約 110 ms 內執行、不搶焦點；"
            "同一個字別在 `WM_CHAR` 之外再送 `WM_KEYDOWN`，會出兩次字。"
            "但這不能當靜默的自動通道，命令列上打到一半的字會被接在前面，"
            "互動命令（move、delete）等選取時每個字印兩行 `No element found.`，"
            "查找位置也不是畫面上的游標。（17.4 GUI 實測，2026-10-12）",
            "對 Allegro 主視窗或畫布 PostMessage 滑鼠訊息（點擊、移動）都不生效，"
            "只有鍵盤訊息有用。互動命令進行中要在畫布上點選，改在命令列送 `x <x> <y>`，"
            "會在該座標精確點選。Qt 對話框是例外，對 17.4 對話框 post `WM_LBUTTONDOWN`／`WM_LBUTTONUP"
            "` 按按鈕實測有效（見 docs/dialog-watch.md「怎麼按」）。"
            "（17.4 GUI 實測，2026-10-12；`x <x> <y>` 在 17.2／17.4 GUI 實測，"
            "2026-10-12）",
            "17.4 用 `axlOpenDesign` 換過設計之後，post 到主視窗的字就進不了命令列，"
            "改送畫布子視窗（最大的可見 `Qt5QWindowOwnDCIcon`）才收得到；"
            "送鍵程式一開始就鎖定畫布，換板後比較不會失效。（17.4 GUI 實測，"
            "2026-10-13）",
            "17.4 沒開 Qt accessibility，UI Automation 在主視窗底下只看得到約 27 個空的原生 pane，"
            "沒有 Edit，也沒有 ValuePattern，所以不能用 UIA 讀寫命令列；"
            "啟動對話框同樣是 0 個子元素，見 docs/dialog-watch.md。"
            "（17.4 GUI 實測，2026-10-12）",
            "17.2 的 SKILL 表單（視窗類別 `FormWClass`）底下沒有任何 Win32 子控制項，"
            "外部程式找不到按鈕可按；17.2 上的表單自動化只能靠熱鍵或命令列。"
            "（17.2 S083 GUI 實測，2026-10-20）",
            "17.2 的 `axlUIConfirm` 框有時是原生 `#32770`（繁中 Windows 上按鈕是「確定」），"
            "有時是 Qt `QWidget`；從外部關框的程式兩種都要處理，"
            "`#32770` 直接讀控制項，Qt 版只能截圖辨識（做法見 docs/dialog-watch.md）。"
            "（17.2 GUI 實測，2026-10-13）",
            "關閉 Allegro 時的存檔詢問是 Qt 訊息框。17.2 post `WM_KEYDOWN 'N'`（助記鍵，"
            "不加 Alt）就是「否」；17.4 送 Tab 再 Enter，送 Enter 前先截圖確認焦點已在 No（PrintWindo"
            "w 有時落後一拍）。另有一次用 UIA `AutomationElement.FromHandle(<對話框 hwnd>)` 對 No 呼叫"
            " InvokePattern 關掉，沒記版本，而 17.4 啟動對話框在 UIA 下是 0 個子元素，"
            "用前先確認。（17.2／17.4 GUI 實測，2026-10-12；UIA 做法實測一次、版本未記載，"
            "2026-11-20）",
            "從外部關自己的 Allegro GUI 用 `Process.CloseMainWindow()`，"
            "板子沒改過就直接結束，不跳存檔詢問。journal 要到 Allegro 結束時才整份寫出（見 launch 主題"
            "），要留 journal 就正常關閉，不要砍行程。（17.4 GUI 實測，"
            "2026-10-01）",
            "`axlWindowBoxSet` 會依畫布長寬比調整傳入的框（官方文件只說會調整並回傳調整後的框），"
            "實測是保留左下角、往右加寬，所以目標不會在畫面正中。"
            "要置中就先以目標中心把框擴成畫布的長寬比再傳入。（17.4 GUI 實測，"
            "2026-11-24）",
            "擷取 Allegro 畫面用 `PrintWindow(hwnd, PW_RENDERFULLCONTENT)`，"
            "不搶焦點；PCB 與 APD 的頂層視窗 class 都是 `Qt5QWindowIcon`，"
            "Allegro 忙碌或開著強制回應對話框時也在 15～65 ms 內回傳。"
            "擷取結果有時落後一拍，按鍵後馬上截的可能還是按鍵前的畫面，"
            "拿截圖做判斷前再截一次。（17.4 GUI 實測，2026-10-01；"
            "落後一拍 2026-10-12）",
            "命令列 `showhide text`、`showhide options`、`showhide find`、`showhide vis` 可開關對應的"
            " dock 面板，外部送鍵時不必去點選單。（17.2／17.4 GUI 實測，"
            "2026-10-12）",
        ],
    },
    "launch": {
        "title": "啟動 Allegro（命令列、GUI、headless）",
        "release": "Allegro 17.2／17.4／25.1（各條標註）",
        "verified": "實測筆記彙整（2026-09～12），各條標註版本、實測程度與日期",
        "signatures": [
            "allegro.exe -designer -nographic -readonly -s <script.scr> <board.brd>",
            "allegro.exe -apd -product <產品名> -nographic -readonly -s <script.scr> <design.mcm>",
            "axlOpenDesign(?design <path> ?mode \"wf\" [?noMru t])",
            "axlGetDrawingName()   開檔失敗時回 \"unnamed\"",
            "<board>.brd.lck   advisory lock，KEY=VALUE 行含 HOST=、PROGRAM=、PID=",
            "dbdoctor -check_only",
        ],
        "gotchas": [
            "★ allegro.exe 的命令列超過約 512 字元時，行程在 2 秒內以 0xC0000005 崩潰，"
            "不寫 journal、沒有 WER 事件，最多在設計旁留一個 0 位元組的 `.dmp` 傾印檔，"
            "看起來像產品或檔案壞掉；APD 的 `-apd -product ...` 加上長路徑最容易超過。"
            "改用短路徑，或命令列不帶設計檔、在 SKILL 裡用 `axlOpenDesign(?design <path> ?mode \"wf\")`"
            " 開檔再核對 `axlGetDrawingName()`；launcher 超過 500 字元就拒絕。"
            "（17.2 S083／17.4 S024，PCB 與 APD 實測，2026-10-20）",
            "★ 17.4 S037 以後存的板，17.4 S024 開不了（SPMHOD-29），"
            "同一大版的 ISR 之間也不向下相容。GUI 下只是一個只有 OK 的提示框，"
            "`allegro_dialog_watch.ps1` 只回報、不會按。launcher 看到 SPMHOD-29 就停掉自己的 Allegro，"
            "改用較新的版本（例如 25.1）開；headless 下的表現見 docs/headless.md 第 12 節。"
            "（17.4 S024 實測，2026-10-16）",
            "Allegro 執行中的 journal 讀不到內容。17.4 GUI 的 `allegro.jrl` 結束前一直是 0 位元組，"
            "結束時才整份寫出；headless APD 的 `apd.jrl` 與 stdout 也要到結束才出現。"
            "即時觀察時 GUI 看 Command 視窗，headless 看設計旁的 `.lck`（`PROGRAM=apd`、`PID=`）判斷設"
            "計開好沒有；事後用 journal 起始時間加經過秒數對回各步驟。"
            "（17.4 GUI 實測，2026-10-01、2026-11-22；17.4 S039 headless APD 實測，"
            "2026-11-18）",
            "headless Allegro 逾時被砍之後，板檔旁會留下 `<board>.brd.lck`，"
            "下一次 headless 開同一塊板不跳對話框，直接開成 `unnamed`，"
            "後面的 axl 呼叫都在空白設計上跑。先確認已經沒有 allegro 行程，"
            "再刪掉這個 `.lck` 重跑；harness 一開始就比對 axlGetDrawingName()（見 docs/headless.md 第"
            " 5 節）。（17.4 headless 實測一次，2026-09-17）",
            "headless 開檔時出現的 SPMHDB-450 只是資訊訊息，不算失敗；"
            "真正沒開成的訊號是 `SPMHOD-29`、`SPMHOD-39`、`SPMHOD-41`、`SPMHDB-178`、`SPMHDB-180`，"
            "或 stdout 出現 `Starting new design...`。判斷開檔成敗時別把所有 SPMHDB 代碼都當成錯誤。"
            "（headless 實測整理，版本未分記，2026-11-18）",
            "用會以管線擷取 stdout 的包裝程式啟動 GUI Allegro，"
            "包裝程式要等到 Allegro 結束才返回，因為 Allegro 繼承了那條管線。"
            "GUI 的啟動腳本要放到背景執行。（17.4 S024 GUI 實測一次，"
            "2026-11-29）",
            "從 shell 啟動 17.4 GUI 而沒帶 `-designer` 時，Product Choices 對話框曾完全沒出現在畫面上"
            "，行程看起來就是卡死。改用 `allegro.exe -designer <brd>` 並設好工作目錄，"
            "就不跳產品對話框，journal 與自動存檔也落在那個資料夾。"
            "（17.4 GUI 實測一次，筆記日期 2026-11-28；帶 -designer 的做法實測，"
            "2026-11-22）",
            "Allegro 會記住上次的工作目錄。從開始功能表啟動的 17.4 GUI 以上次的專案資料夾為目前目錄，"
            "相對路徑的報表和 `allegro.jrl` 的輪替檔都落進那個專案；"
            "腳本用真正的 HOME 加 `-WorkingDirectory <暫存資料夾>` 開過 GUI 後，"
            "使用者下次自己開 Allegro 也會預設停在那個暫存資料夾。"
            "腳本啟動 GUI 用隔離的 HOME，跑之前先切到測試資料夾，"
            "或事後把報表搬走。（17.4 S024 GUI 實測一次，2026-11-22；"
            "記住工作目錄另見筆記日期 2026-10-16）",
            "★ 17.2、17.4 的 PCB 想用 Allegro PCB Designer 的授權跑 headless，寫舊式的 `-designer`；"
            "`-product PCB_librarian_expert`（PCB Librarian）也能做同樣的事，兩者擇一，都需要有對應的授權。"
            "`-designer` 是獨立的舊式參數，不是 `-product` 的名稱。"
            "`-designer` 與 `-product PCB_librarian_expert` 的讀板、存檔、17.4 的 `downrev` 都正常。"
            "（17.2 S083／17.4 S024 -nograph 實測，2026-12-09）",
            "APD 實際上是 `allegro.exe -apd` 在跑，`apd.exe` 只是啟動器，"
            "轉交後自己就結束，所以行程名稱與視窗擁有者都是 `allegro.exe`。"
            "用行程名稱分不出 PCB 與 APD，要看命令列有沒有 `-apd`（例如 `Win32_Process` 的 `CommandLi"
            "ne`）。（17.4 實測，2026-10-13；25.1 GUI 再確認，"
            "2026-11-27）",
            "APD 開 `.brd` 時會先跳一個只有 OK 的 Qt 通知 `You are opening a BOARD design in apd. Onl"
            "y a limited set of commands will be available.`。"
            "`allegro_dialog_watch.ps1` 沒有這條規則，只會回報，"
            "要另外按掉。（APD GUI 實測一次，版本未記，2026-10-13）",
            "`dbdoctor -check_only` 遇到資料庫有重複鍵值時會跳崩潰框（標題 `dbdoctor`，"
            "內文 `Program has encountered a problem and must exit...`，"
            "只有一顆「確定」，control id 2），行程停在那裡等人按，"
            "用 `CREATE_NO_WINDOW` 啟動也擋不住。包裝程式要在等待迴圈裡列舉自己行程樹的 `#32770` 視窗"
            "並按掉。（dbdoctor 實測一次，版本未記，2026-10-20）",
            "多個 Allegro 25.1 同時開板時，有些會在 `Opening existing design` 階段崩潰"
            "（留下 `.dmp` 傾印檔，SKILL 還沒載入），同樣的工作逐一重跑就正常。"
            "大量平行啟動要錯開，失敗的改成單獨重跑。（25.1 實測一次，"
            "筆記日期 2026-11-28）",
            "`.scr` 裡 `skill <運算式>` 這種行遇到單引號會被拆壞，"
            "`'sym` 這種引號符號連帶弄亂同一行其他引數。這類行改用字串，"
            "或寫成 `(quote sym)`。（實測一次，版本未記，筆記日期 2026-11-28）",
            "★ 啟動器把 Allegro 的工作資料夾設成輸出資料夾（例如 `out/x`）時，`-s out/x/step.scr` "
            "這種相對路徑會以它為基準解析成 `.../out/x/out/x/step.scr`。`-nograph` 下找不到腳本不會結束、不印任何東西、"
            "journal 0 位元組，就一直閒置到逾時，看起來像 Allegro 整個卡死（只有 `exit` 的腳本也"
            "一樣，因為探測時也用了相對路徑）。查法：不加 `-nograph` 開一次，命令區寫著 `Cannot "
            "open script file`。`-s` 與板檔一律給絕對路徑，環境變數傳進來的路徑也先轉成絕對路徑。"
            "（17.2 S083 headless 實測，2026-12-03）",
            "多步驟的 headless 流程裡，某一步逾時後若沒有停，下一步會拿上一次留下的板子照樣產出"
            "一整包舊的製造檔，回讀檢查也照樣報 0 問題（它查的是舊檔）。每一步開始前先刪掉這一步"
            "的輸出，跑完檢查回傳碼和輸出檔真的存在。這次的線索是：改過的地方在 Gerber 上量到的"
            "數字跟改之前一模一樣。（17.2 S083 headless 實測，2026-12-03）",
        ],
    },
    "ilinit": {
        "title": "allegro.ilinit 啟動檔與啟動時同步",
        "release": "Allegro 17.2／17.4／25.1（各條標註）",
        "verified": "實測筆記彙整（2026-09～11），各條標註版本、實測程度與日期；`-safe` 的停用清單取自官方 safe.txt",
        "signatures": [
            "<HOME>/pcbenv/<programName>.ilinit，沒有才讀 allegro.ilinit",
            "axlVersion('programName)   -> \"allegro\" / \"apd\"",
            "axlVersion('isAPD)   -> t / nil",
            "allegro.exe -designer -nograph -safe -readonly -s t.scr board.brd",
            "system(\"<batch>\")   同步，回來之前 Allegro 不回應",
            "xcopy <src> <dst> /s /i /y /e /Q /c   個別檔案 Access denied 仍回 0",
            "fc /b <src> <dst>   0 相同、1 不同、2 找不到",
            "boundp('symbol)",
        ],
        "gotchas": [
            "★ allegro.ilinit 裡的 `system(\"<batch>\")` 是同步呼叫。"
            "啟動檔若用它呼叫一支執行很久的批次檔，"
            "批次檔結束前 Allegro 不回應。腳本啟動 GUI 要等同步行程結束，"
            "不要用固定延遲，也不要中途砍掉同步。（17.4 GUI 實測，"
            "2026-11-20；25.1 實測一次，2026-11-20）",
            "★ GUI 在任何板子開啟之前就執行 allegro.ilinit。這時 ilinit 裡的資料庫呼叫（`axlDBGetDesi"
            "gnUnits`、`axlDRCGetCount` 等）會出錯，之後 Allegro 再也不執行 `axlShellPost` 送來的命令"
            "（ccbridge 請求全以 NOT RUN 撤回），稍後還崩潰，在 HOME 的 pcbenv 留下 0 位元組的 `.dmp`"
            "。headless 的 `-s` 冒煙測試有 unnamed 設計可用，抓不到這個問題。"
            "GUI 用的 ilinit 只放 `load()`。（17.4 S024 GUI 實測，"
            "2026-11-29）",
            "★ Allegro 還在讀 allegro.ilinit 時，外部用 `copy /y` 原地覆寫成不同內容，"
            "不會報錯，Allegro 從目前的位元組偏移接著讀新檔，新舊程式碼混著執行。"
            "換入口檔一律先寫暫存檔、驗證，再 move 取代。（17.4 S024／17.2 S079 實測，"
            "2026-09-30）",
            "ilinit 不能引用還不存在的檔。若同時新增 .il 又在 ilinit 加它的 `load()`，"
            "更新後第一次啟動可能還照舊載入清單跑，卻已經用到新檔，依賴它的程式報 `undefined function`。"
            "分兩步更新：先放好 ilinit 與它新載入的檔，啟動過一次之後再上依賴它的其餘程式。"
            "（17.4／25.1 實測，2026-11-29；兩步更新為推論）",
            "Allegro 正在載入入口檔時，用 `move /y` 在同一磁碟取代它會被 Windows 拒絕（存取被拒，"
            "移動 0 個檔案），因為 Allegro 開檔沒有給 `FILE_SHARE_DELETE`；"
            "入口檔維持原樣，舊檔完整讀完。所以「暫存、驗證、move」是安全的換法，"
            "被拒就留到下次再換。（17.4 S024／17.2 S079 實測，"
            "2026-09-30、2026-10-01）",
            "批次檔在 cmd.exe 執行中被覆寫時，"
            "cmd.exe 會從新檔的同一個位元組偏移讀下一行。新檔到該偏移為止的位元組必須和舊檔相同（例如"
            "舊檔只有一行、結尾沒有 CRLF，新檔就寫同一行加 CRLF 再接新行），"
            "否則 cmd 從行中間讀起，執行到指令碎片（exit 9009）。"
            "（Windows cmd 實測，2026-09-30、"
            "2026-10-01）",
            "`xcopy <src> <dst> /s /i /y /e /Q /c` 遇到唯讀的目標檔，"
            "會印 `Access denied` 和 `N File(s) copied`，`%errorlevel%` 卻仍是 0，"
            "被擋的檔維持舊內容。SKILL 同步的成敗不能看 xcopy 的結束碼，"
            "事後用 `fc /b <src> <dst>` 比對關鍵檔（0 相同、1 不同、2 找不到，"
            "用 `if errorlevel 1` 判斷）。（Windows xcopy 實測，"
            "2026-09-30）",
            "測試要避開使用者的 allegro.ilinit 時加 `-safe`，例如 `allegro.exe -designer -nograph -safe -"
            "readonly -s t.scr board.brd`。它不載入使用者的 allegro.ilinit（啟動時的同步、輪詢器、bridge "
            "都不會跑），`-s` 腳本照跑，GUI 也適用，需要的 SKILL 改由 `-s` 腳本載入。"
            "官方說明它同時不讀 `<HOME>/pcbenv/env`、cds_site、ini、MRU 與 `.geo`，"
            "依賴 env 設定的測試改用 HOME 隔離（docs/headless.md 第 2 節）。"
            "（17.4 GUI／headless 實測，2026-11-22～25；停用清單為官方文件，"
            "未逐項實測）",
            "每個搜尋位置 Allegro 先找 `<programName>.ilinit`，"
            "有就只讀它，沒有才讀 allegro.ilinit，兩個不會都讀。"
            "APD 的 programName 是 `apd`，所以 PCB 與 APD 共用同一個 `HOME\\pcbenv` 時，"
            "把 APD 專用的入口檔照 programName 命名就能分流，不必在 ilinit 裡寫判斷式；"
            "APD 找不到自己的檔時退回讀 allegro.ilinit。（17.4 S024／17.2 S079 實測，"
            "2026-09-30）",
            "pcbenv 裡只要有 APD 專用的 `<programName>.ilinit`，APD 就一直優先讀它；"
            "不再需要時要手動刪掉那份過時的檔，不然 APD 不會回頭讀 allegro.ilinit。"
            "（推論，未實測，筆記日期 2026-10-01）",
            "SKILL 裡分辨 PCB 與 APD 用 `axlVersion('programName)`（回 `\"allegro\"` 或 `\"apd\"`）或 `ax"
            "lVersion('isAPD)`。`axlVersion('isAllegroDesigner)` 看的是授權等級，"
            "不要拿來分產品。（17.4 S024／17.2 S079 實測，2026-09-30）",
            "在同一個 Allegro 行程裡重新載入 allegro.ilinit（例如自訂選單裡的重新載入功能）或任何 .il"
            "，檔案頂層的指派都會重跑，使用者在命令列改過的設定被打回預設。"
            "預設值要每個行程只套用一次，用 `boundp` 或另設一個「已套用」旗標保護。"
            "（推論，2026-10-19；頂層指派隨 load 重跑實測，2026-09-22）",
        ],
    },
    "env": {
        "title": "執行環境（HOME、環境變數、字碼頁、log 位置）",
        "release": "Allegro 17.2／17.4／25.1（各條標註）",
        "verified": "實測筆記彙整（2026-09～11），各條標註版本、實測程度與日期",
        "signatures": [
            "axlGetVariable(\"ads_sdlog\")",
            "axlSetVariable(\"MISCPATH\" (cons dir oldList))   回 t，但不影響 axlDMOpenFile",
            "axlDMOpenFile(t_id t_name t_mode)   -> p_port / nil",
            "getShellEnvVar(\"HOME\")",
            "GetACP()   Windows API，系統 ANSI 字碼頁",
            "環境變數 HOME、CDSROOT、CDS_SITE、SIGRITY_EDA_DIR、ads_sdlog",
        ],
        "gotchas": [
            "★ SKILL 的檔案 I/O 用系統 ANSI 字碼頁解讀路徑字串。"
            "同一個非 ASCII 路徑，`isDir`、`outfile` 收到 UTF-8 位元組回 nil，"
            "收到 CP950 位元組才回 t。命令列本身吃 Unicode，貼上含中文路徑的 `skill load(\"...\")` 能載"
            "入，但被載入的 .il 裡寫成 UTF-8 的中文路徑就開不了檔。"
            "外部程式產生給 SKILL 讀的 .il，要用 `GetACP()` 的字碼頁寫出，"
            "表示不了的路徑事先拒絕。（17.2／17.4 GUI 實測，2026-10-13）",
            "CP950 第二個位元組是 0x5C 的字（許、功、蓋等）放進 SKILL 字串，"
            "剖析器會把那個 0x5C 當成反斜線跳脫，印 `character found after backslash is not meaningfu"
            "l`，接著 `load` 報 `can't access file`；在命令列貼上 `skill load(\"…許…\")` 就已經失敗。"
            "事先拒絕這類路徑，或改用純 ASCII 路徑（8.3 短路徑，"
            "或執行時用 `getShellEnvVar` 組出路徑）。（17.2／17.4 實測，"
            "2026-10-13）",
            "`ads_sdlog` 的位置在啟動時就固定。執行中 `axlSetVariable(\"ads_sdlog\" ...)` 之後，"
            "`axlGetVariable` 會回新值，log 卻仍寫到舊位置；要換位置只能在啟動前設定。"
            "各個 log 實際落在哪裡見 artwork 主題。（17.4 S024 APD headless 實測，"
            "2026-09-29）",
            "執行中用 `axlSetVariable(\"MISCPATH\" ...)` 把資料夾加到最前面，"
            "回傳 t，`axlGetVariable` 也讀得到新值，但 `axlDMOpenFile(\"ALLEGRO_CNV\" ...)` 寫出的 `.cn"
            "v` 仍落在工作目錄（`\".\"` 那一項）。執行中改搜尋路徑不影響 Allegro 自己定位檔案；"
            "批次程式看不到這類改動，見 batch 主題。（17.4 S024 APD headless 實測，"
            "2026-10-05）",
            "從開始功能表或其捷徑啟動 Allegro，用的是使用者層級的 HOME，"
            "測試替子行程設的隔離 HOME 管不到它；就算在 Product Choices 按取消，"
            "它也已經改寫了 `<HOME>\\pcbenv` 裡的設定與授權快取檔。要讓使用者環境保持原樣，測試就不要經開始功能表啟動。"
            "（17.4 S024 實測一次，2026-11-29）",
            "Allegro X 25.1 的 Sigrity Aurora 要另外安裝 Sigrity 2025.1-Base 以上，"
            "並讓 `SIGRITY_EDA_DIR` 指向它，否則報 `ERROR(SPMHIA-3) Failed to load AMM DLL`。"
            "這個變數若還留著指向舊 SPB 安裝（例如 17.2）的值，"
            "也等於沒裝。檢查時使用者層級與系統層級都要看，使用者層級的值會蓋過系統層級。"
            "（25.1 實測一次，2026-11-30；安裝需求與舊值的影響為推論，"
            "未實測）",
            "17.2 的 dbdoctor 在 HOME 裡只有一個 `pcbenv\\env` 時起不來，"
            "找不到 `allegro_smi_modules.txt`；HOME 指向完全空的資料夾才跑得動。"
            "allegro.exe 用 docs/headless.md 第 2 節那種 pcbenv 裡放 env 的隔離 HOME 沒問題，"
            "dbdoctor 不行。（17.2 dbdoctor 實測，2026-10-22）",
        ],
    },
    "process": {
        "title": "子行程、輔助行程與版本偵測",
        "release": "Allegro 17.2／17.4／25.1（各條標註）",
        "verified": "實測筆記彙整（2026-09～12），各條標註版本、實測程度與日期；ipc 子行程的行為只在 17.4 驗證",
        "signatures": [
            "axlTriggerSet(s_trigger s_function) ⇒ t/nil；'exit 的回呼收 x_status",
            "axlTriggerSet(nil nil)：文件說回傳支援的 trigger 清單（17.4 實測回 nil）",
            "ipcBeginProcess：行程鏈 allegro.exe → cdsServIpc.exe → 子行程",
            "cdsServIpc 給子行程的 job：KILL_ON_JOB_CLOSE + SILENT_BREAKAWAY_OK",
            "DuplicateHandle：把自建 job 的 handle 複製進 allegro.exe",
            "cdsNameServer.exe：headless 自帶時會在 Allegro 結束後殘留",
            "解除安裝項目 DisplayVersion",
        ],
        "gotchas": [
            "★ Allegro GUI 結束時會直接終止 ipcBeginProcess 啟動的整串子行程，"
            "子行程的清理碼（例如 Python 的 finally）不會執行；"
            "headless 沒有重現。清理改在 SKILL 端掛 `axlTriggerSet('exit 'myExit)`，"
            "但 Allegro 當掉或被砍時 `'exit` 不會觸發（官方文件）。"
            "17.4 的 `axlTriggerSet(nil nil)` 回 nil，不是文件說的 trigger 清單，"
            "`'exit` 照樣能用。（17.4 GUI 實測，2026-09-19）",
            "★ 本機沒有其他 Cadence 程式時，headless allegro.exe 會帶起自己的 `cdsNameServer.exe`，"
            "Allegro 結束後它還活著，等整個行程樹的 launcher 會等到逾時；"
            "已有 Allegro 在跑時則共用既有的 name server，所以時有時無。"
            "只在 Allegro 已結束、而 cdsNameServer 的 parent 是自己的 allegro PID 時才停掉它，"
            "免得砍到別人在用的。（17.4 headless 實測，2026-10-05）",
            "ipcBeginProcess 的子行程被 cdsServIpc 放進設有 `KILL_ON_JOB_CLOSE` 與 `SILENT_BREAKAWAY_"
            "OK` 的 job，子行程再開的孫行程會自動脫離這個 job，"
            "不會跟著被收掉。要孫行程隨 Allegro 結束，讓它自建只設 `KILL_ON_JOB_CLOSE` 的 job 並加入自"
            "己，用 DuplicateHandle 把 job handle 複製進 allegro.exe 後關掉自己那份；"
            "Allegro 正常結束或被砍時 job 隨之關閉，孫行程 0.12 秒內被收掉。"
            "（17.4 GUI 實測，2026-10-01）",
            "Allegro 開著強制回應對話框（modal）的期間，ipcBeginProcess 的資料 handler 不會觸發。"
            "靠 handler 計時的邏輯（例如等待核准的逾時）在對話框關掉後，"
            "要自己再檢查一次是否已經到期。（17.4 GUI 實測，2026-09-19）",
            "ipcBeginProcess 收的是一整條命令列，程式路徑含空格時，"
            "依 CreateProcess 不帶 lpApplicationName 的解析規則，"
            "會先嘗試執行空格前那段路徑的 exe（例如 `C:\\Program.exe`），"
            "有被植入程式頂替的風險；加引號能不能避開沒有測過。"
            "給 ipcBeginProcess 啟動的程式放在不含空格的 ASCII 路徑，"
            "子行程再開別的程式時明確傳 lpApplicationName。（17.4，"
            "推論，未實測，2026-10-02）",
            "ipcBeginProcess 的行程鏈是 allegro.exe → cdsServIpc.exe → 子行程（見 docs/qtform.md「運作"
            "方式」），子行程的 parent PID 是 cdsServIpc。子行程要找所屬 Allegro 的 PID，"
            "得沿祖先鏈往上找到 allegro.exe。（17.4 GUI 實測，"
            "2026-09-19）",
            "判斷安裝的 Allegro 版本時，以 allegro.exe 的 Windows 版本資源為準。17.2、17.4、25.1 的 techfile.exe、"
            "allegro_batch_sh64.dll、LicenseManager64.dll 都沒有版本資源；`tools\\bin` 裡的 exe 約三分之一有"
            "（17.2：117／406，17.4：132／442，25.1：132／446），但很多是別的元件自己的版號："
            "第三方的 `7za.exe` 是 `9.20`，Cadence 自己的 Allegro Sigrity PI（`allegrosigritypi.exe`，17.2 的開始功能表捷徑叫 Power Integrity，17.4 的叫 Power Integrity 17.4，捷徑是 2026-12-09 查的）是 `1.0.0.1`，"
            "不能拿來判斷 SPB 版本。其他檔讀不到版本只記錄，"
            "不要當成錯誤擋下。（17.2／17.4／25.1 實測，2026-11-18；三分之一與別的版號是 2026-12-07 補量）",
            "用解除安裝項目判斷裝了哪些 SPB 時，DisplayVersion 在 17.2、24.1、25.1 是 `17.20.083`、`2"
            "4.10.008`、`25.10.050`。別的版本不一定沿用這個格式，解析不了時只記錄，"
            "不要當成錯誤擋下。（實測，2026-10-25；別的版本為推論）",
            "找 17.2 的安裝時，資料夾名稱和資料夾在不在都不能當證據。先確認 `tools\\bin` 裡有要用的 exe，再讀 "
            "FileVersion：17.2 的 `allegro.exe` 是 `17.2-2016`，`PowerDC.exe` 是 `17.2.12.09111.137460   012`"
            "（012 前面是三個空格），兩支的格式不同；`PowerDC.exe` 的版號只代表 PowerDC 本身，SPB 的版本仍以 `allegro.exe` 為準。"
            "17.4、25.1 的 `allegro.exe` 是 `17.4-2019`、`25.1-2025`，兩者的 `tools\\bin` 都沒有 `PowerDC.exe`"
            "（17.4 的在別的資料夾，見 pdn 主題）。（實測，2026-12-07）",
        ],
    },
    "techfile": {
        "title": "techfile／dcfx 約束匯出入（headless 與 CM GUI）",
        "release": "Allegro／APD 17.4 S024（另有 17.2／25.1 對照，各條標註）",
        "verified": "實測筆記彙整（2026-11-17～19），以 APD 17.4 S024 的 techfile headless 執行與 CM GUI 匯入對照為主，各條標註版本、實測程度與日期",
        "signatures": [
            "techfile -w <in_design> <out>.dcfx            匯出設計的約束（dcfx）",
            "techfile -r [-n][-d][-q] <in>.dcfx <in_design> [out_design]   匯入；不給 out_design 就覆寫輸入設計（官方 usage）",
            "  -d 讀完不跑 DRC　-q 遇警告照樣繼續　-n 建新設計（官方 usage）",
            "匯入 log：Update Mode : Merge (no deletions will be done)；讀檔 log 為 <dcfx>_dcfx_read.log",
            "CM GUI：File > Import > Constraints…（Report only／ImportOverwrite／ImportReplace／ImportMerge）",
            "設計檔頭版本值：0x00140500 = 17.2，0x00140902 = 17.4，0x00150000 = 23.1，0x00160100 = 25.1",
        ],
        "gotchas": [
            "★ APD 用 create module 產生的 .mdd 只帶 net 層級的 CSet 參照與屬性，"
            "不帶 NetClass、DiffPair、PinPair；place manual 擺上 module instance 後，"
            "net 與 refdes 還會加上 `<instance>_` 前綴，所以拼出的設計在 Constraint Manager 裡沒有任何"
            " NetClass／DiffPair。補救是從原設計匯出 dcfx，成員改成加前綴的名稱，"
            "併入新設計的 dcfx 後用 techfile -r 或 CM Import 讀回。"
            "（APD 17.4 S024 實測一次，2026-11-17）",
            "★ techfile -r 寫檔前不做任何確認。不給 out_design 就覆寫輸入設計，"
            "即使 APD 正開著它也照寫（techfile 不看 `.lck`，印出 `saved to disk` 後 APD 毫不知情）；"
            "out_design 已存在時同樣 exit 0 直接蓋掉。輸出一律寫到新路徑，"
            "呼叫前自己檢查 `<design>.lck`。（17.4 S024 headless 實測，"
            "2026-11-18）",
            "★ techfile -r 一律以 Merge 匯入，log 印 `Update Mode : Merge (no deletions will be done)"
            "`。從 dcfx 刪掉的 NetClass／DiffPair 不會因此從設計消失；"
            "要刪除得另外處理，CM GUI 的 Import 才有 Overwrite／Replace 模式。"
            "（17.4 S024 headless 實測，2026-11-17）",
            "★ techfile -r 會直接把設計升成執行它的那一版，不會提示。"
            "17.4 讀 17.2 設計（檔頭 0x00140500）寫出 0x00140902；"
            "25.1 讀 17.4 設計寫出 0x00160100，之後 17.4 就開不了。"
            "反過來，17.2 的 techfile 讀 17.4 設計以 SPMHOD-29 失敗（allegro.exe 的同一情況見 docs/he"
            "adless.md 第 12 節）。用存檔那一版的 techfile 處理。"
            "（17.2／17.4／25.1 headless 實測，2026-11-18）",
            "★ techfile -w 與 CM GUI 匯出的 dcfx 內容不同。batch 匯出的表頭 Contents 少了 `Compclass`"
            "，SubClass 物件少了近四成，Part 數也不同（GUI 多出的是重複的空白自閉合 Part，"
            "REUSE_INSTANCE Part 兩邊都有）；NetClass、DiffPair、Net 則逐物件相同。"
            "比對只能 GUI 對 GUI、batch 對 batch，不然就只比 NetClass／DiffPair／Net。"
            "（17.4 S024 實測，2026-11-17～18）",
            "★ CM GUI 做過任何一次 Import（連勾 Report only、報表寫 design updated No 也算），"
            "之後匯出的 dcfx 都會多出空的 `NetClass`／`DiffPair` 段落（`<root .../>`，"
            "0 個物件）。所以「匯入後再匯出等於原匯出」永遠不會逐位元組或逐段成立；"
            "要拿未修改的匯出檔做一次對照匯入，再跟對照組比。（17.4 S024 GUI 實測，"
            "2026-11-18）",
            "★ CM GUI 的 Import 每做一次，就多一個 `PRIMARY:Assembly layers` AssemblyBucket 與一個 `P"
            "RIMARY:Testing layers` DFTestBucket 物件，Overwrite 與 Merge 都一樣（同一 session 匯入 3"
            " 次，匯出檔裡各有 4 個）；匯入 log 對全新設計也列 `AssemblyBuckets 1 / DFTestBuckets 1` "
            "有變更。techfile -r 不會這樣。（17.4 S024 GUI 實測，"
            "2026-11-18）",
            "較新版（22.x～24.x）拼出的 module 設計常仍保有同名 class 與 diffpair，"
            "但 diffpair 上的 DIFFP_PHASE_TOL、TOTAL_ETCH_LENGTH_* 與 CSet 參照常常不見。"
            "檢查這類設計不能只看 class 在不在，要逐物件比屬性。"
            "（以 22.x～24.x 存的設計，實測一次，未逐版重現，"
            "2026-11-17）",
            "CM GUI 的 Import 預設是 Overwrite，會刪掉匯出檔本來就不含的 analysis mode（log 列出 `DFF"
            "_CS_HLTOHL_DFNET/SMNET_VMODE` 為 `OFF Delete`）。"
            "只想補資料就選 Merge，或改用 techfile -r。（17.4 S024 GUI 實測一次，"
            "2026-11-18）",
            "17.4 CM 的 Import 對話框有 Report only 核取方塊（journal 記成 `frame_2 ImportReportOnly "
            "clicked true/false`）與 ImportOverwrite（預設）、ImportReplace、ImportMerge 三個選項（`g"
            "roupBox ImportMerge toggled on`）。同一 session 內會記住上一次的模式與 Report only 勾選，"
            "連續匯入或自動化時每次都要重新設定。（17.4 S024 APD GUI 實測，"
            "2026-11-18）",
            "APD 關著，或 APD（GUI 或 headless）正開著同一個或別的設計時，"
            "techfile -w／-r 都照常執行，不必關掉 APD。但它讀的是磁碟上的檔，"
            "對有未存修改的設計跑 `techfile -w`，匯出的是最後存檔的內容；"
            "要含未存的修改只能從該 session 的 CM GUI 匯出。（17.4 S024／S039 實測，"
            "2026-11-18）",
            "techfile 每次都在 stdout 印 `Error: There were 3 warnings while reading constraint manag"
            "er dictionary`（cmdict.l 的 `Value SubClassRegion is illegal`），"
            "也每次帶 CMFEB-2 `UI customization data has been lost`，"
            "techfile.log 卻沒有 ERROR 行。這是安裝層級的雜訊；"
            "成敗改看 exit code、techfile.log 有無 ERROR 行與輸出檔在不在。"
            "（17.4 S024 headless 實測，2026-11-17）",
            "APD 開 Constraint Manager 會先跳 `There were 3 warnings while reading constraint manager"
            " dictionary`（只有 OK），關 CM 時再跳 Error log 視窗，"
            "列出同樣的 cmdict `SubClassRegion is illegal`，與設計無關。"
            "用腳本或 computer use 操作 CM 時，要預期這兩個視窗並按掉。"
            "（17.4 S024 APD GUI 實測一次，2026-11-18）",
            "`tools\\bin\\techfile.exe` 不必帶 -product 就能 headless 處理 .mcm：`techfile -w <design> "
            "<out>.dcfx` 匯出，`techfile -r -d -q <in>.dcfx <in_design> <out_design>` 匯入，"
            "一般大小的設計各約 1～3 秒。`-d` 的意思是讀完不跑 DRC，"
            "不是覆寫。（17.4 S024 headless 實測，2026-11-17；"
            "S037、S039 再確認，2026-11-18～19）",
            "匯入沒有 AltName 的 DiffPair 時，Allegro 會自動補上 `AltName=\"@lib.<design>(view):\\<name"
            ">\\\"`，其中 `<design>` 取自 techfile -r 的輸出檔名；"
            "從別的設計帶來的 class AltName 則原樣保留。要跟 GUI 匯入的結果一致，"
            "-r 的輸出寫到新資料夾、檔名與原設計相同。（17.4 S024 headless 實測，"
            "2026-11-18）",
            "同一設計連續兩次 `techfile -w` 的輸出逐位元組相同（很大的設計也一樣），"
            "與設計檔放在哪個路徑無關；沒改過的 dcfx 經 techfile 匯入再匯出，"
            "只有 `revisionNumber` 會變。驗證匯入結果可直接比雜湊或排除這個欄位，"
            "前提是在同一個安裝上比（不同 hotfix 的差異見 FormatVersion 那條）。"
            "（17.4 S024 headless 實測，2026-11-17～18）",
            "dcfx 的 FormatVersion 隨 hotfix 改變。同是 17.4，"
            "S039 匯出的是 17.440 並多出 DFF 屬性，與 S024 的匯出不同；"
            "同一專案裡也可能一份 17.440、一份 24.100。跨機器比對或合併時，"
            "不要把 FormatVersion 不同當成內容不同，也不要假設同是 17.4 的輸出就一致。"
            "（17.4 S024／S039 實測，2026-11-17～18）",
            "設計有 export lock 時，`techfile -w` 失敗並印 `SPMHDB-295 Cannot export data, must remov"
            "e design export lock`；要先在 Allegro 解除匯出鎖才能匯出。"
            "（17.4 S024 headless 實測一次，2026-11-18）",
            "techfile -r 把 `<dcfx>_dcfx_read.log` 寫在輸入 dcfx 旁邊，"
            "不是工作目錄。dcfx 若放在共用或唯讀資料夾，先複製到自己的工作資料夾再匯入，"
            "log 也才找得到。（17.4 S024 headless 實測，2026-11-18）",
            "手寫或合併 dcfx 時，最上層 `xml-objects` 要依 Name 屬性做序數（ordinal）排序（例如 DFTes"
            "tBucket 排在 Design 前面），物件內的子節點依 flags、attribute、reference、alias、member "
            "的順序排列，輸出才會跟 Allegro 自己寫的一致。（17.4 S024 實測，"
            "2026-11-17）",
            "dcfx 的 class 名稱可以含空白，"
            "AltName 屬性可有可無。解析時把名稱當成整個屬性值，"
            "不要用空白切開，也不要假設每個物件都有 AltName。（17.4 實測一次，"
            "2026-11-17）",
            "用使用者自己的 HOME 與隔離的 HOME 各跑一次 techfile，"
            "輸出相同，也沒看到任何 ilinit 的 SKILL 被載入；techfile 不必像 allegro.exe 那樣隔離 HOME"
            "（見 docs/headless.md 第 2 節）。（17.4 S024 headless 實測，"
            "2026-11-18）",
            "很大的設計，techfile -w 要數秒、-r 要十幾秒，"
            "每次的工作集是設計檔大小的好幾倍；同時跑好幾個之前先算好記憶體。"
            "（17.4 S024 headless 實測一次，2026-11-18）",
            "CM Import 的報表（HTML，從報表視窗另存）會寫出 `Destination design updated Yes/No` 與 `U"
            "pdate Mode`，可以拿來證明這次是不是 Report only、有沒有真的寫進設計。"
            "（17.4 S024 GUI 實測，2026-11-18）",
            "沒有成員的空 NetClass 經 techfile 匯入、設計存檔後仍會留著，"
            "不會被自動清掉，不要的話得自己刪。（17.4 S024 headless 實測，"
            "2026-11-17）",
        ],
    },
    "artwork": {
        "title": "Gerber、鑽孔、PDF、DXF 出圖",
        "release": "Allegro 17.4（另有 17.2 多條，各條標註）",
        "verified": "實測筆記彙整（2026-09～12），17.4 S024 headless 為主，各條標註實測程度與日期",
        "signatures": [
            "axlFilmCreate(t_filmname ?negative ?undefineLineWidth f_width ?mirrored ?suppressShapeFill ?vectorBasedPad ?layers lt_layers ...) -> t/nil",
            "artwork [-f <film> -f ...] <design>   輸出 <film>.art 與 photoplot.log，需要 art_param.txt",
            "pdf_out <design> [-f <film> ...] [-o <output>] [-p]",
            "nctape [-n <outfile>] <design>   讀 nc_param.txt",
            "ipc356_out -t <title> <brd> <ipc>",
            "a2dxf [-s val] [-p val] [-f 12|14] <cnv> <dxf> <brd>",
            "axlRunBatchDBProgram(t_prog t_cmdFmt ...) -> t / x_error   a2dxf 實測另有 2 與 -1",
            "scr：artwork / setwindow form.film_control / FORM film_control <field> <value> / FORM film_control ok",
            "scr：ncdrill param / setwindow form.nc_parameters / FORM nc_parameters <field> <value> / FORM nc_parameters Done",
            "FORM pdf_out fill_shapes YES / FORM pdf_out pad_filled YES",
        ],
        "gotchas": [
            "batch `artwork` 沒有 art_param.txt 就不跑，本機安裝也找不到範例。"
            "headless 可以讓 Allegro 自己寫，`.scr` 依序 `artwork`、`setwindow form.film_control`、`F"
            "ORM film_control <欄位> <值>`、`FORM film_control ok`；"
            "nc_param.txt 同理，依序 `ncdrill param`、`setwindow form.nc_parameters`、`FORM nc_parame"
            "ters <欄位> <值>`、`FORM nc_parameters Done`。兩個檔都寫在設計檔所在的資料夾。"
            "表單與欄位名的查法見 form 主題。（17.4 S024 headless 實測，"
            "2026-11-17）",
            "★ nc_param.txt 預設 `TOOL-SELECT NO`，nctape 出的 Excellon 沒有 T 碼，"
            "換刀用 M00，孔徑只寫在註解裡。要讓表頭有 `T01C.2` 這類刀具定義，"
            "把那一行改成 `TOOL-SELECT YES`，直接改 nc_param.txt 即可。"
            "（17.4 S024 headless 實測，2026-11-17）",
            "★ `artwork` 有警告（例如 0 寬的線）、`ipc356_out` 有警告（註解欄的名稱被截斷）時，"
            "結束碼都是 1，輸出卻是完整的。批次腳本不能只憑結束碼判定失敗，"
            "要讀 photoplot.log 或 ipc356_out.log。（17.4 S024 headless 實測，"
            "2026-11-17）",
            "★ 經 axlRunBatchDBProgram 跑 a2dxf，.cnv 損壞或裡面有不認得的 class 時照樣回 t；"
            ".cnv 不存在時改用預設轉換、把所有 layer 都匯出，也回 t。"
            "回 t 不代表照你的 .cnv 輸出，先確認 .cnv 存在，再檢查 DXF 內容。"
            "（17.4 S024 APD headless 實測，2026-10-05）",
            "★ 輸出路徑含中文，或目標 PDF 是唯讀檔時，`pdf out` 不報錯，"
            "改存成 `<設計名>.pdf`。匯出後要確認預期的檔名真的存在。"
            "（17.4 實測，筆記日期 2026-10-05）",
            "★ 設了偏好設定 `ads_sdlog` 時，log 不在工作目錄本身。"
            "`a2dxf.log`（經 axlRunBatchDBProgram 執行）與 `pdf_out.log` 寫在寫 log 當下的 `getWorkin"
            "gDir()` 底下：沒設時是 `<wd>/<log>`，相對值 R 是 `<wd>/R/<log>`（資料夾當場建立），"
            "絕對值 A 是 `A/<log>`；只有啟動時就開啟的 `apd.jrl` 固定在 `<設計資料夾>/R`。"
            "SKILL 用 changeWorkingDir 切走之後 log 也跟著走，"
            "要在讀的當下算位置。（17.4 S024 APD headless 實測，"
            "2026-10-01；pdf_out.log 只測過一次匯出）",
            "`pdf_out.log` 每次匯出都覆寫，只含這一次的內容。目標 PDF 被別的程式鎖住（例如還開在檢視器"
            "裡）時，`pdf out` 照樣回報完成，log 有 `pdf_out complete.` 卻沒有 `Output file:` 行，"
            "也沒寫出任何檔案；要以 log 裡有沒有 `Output file:` 判斷是否真的輸出。"
            "（17.4 S024 APD headless 實測，2026-09-29；覆寫行為為筆記日期 2026-10-05）",
            "經 axlRunBatchDBProgram 跑 a2dxf 的其他結果：輸出資料夾不存在或不能寫時回 2，"
            "沒有輸出檔，工作目錄多一份很小的新 a2dxf.log；寫到一半被強制結束時回 -1，"
            "並留下不完整的輸出檔（a2dxf 幾乎跑完才開始寫檔）；"
            "輸出位置已有同名檔時，舊檔被改名成 `,1`，同名資料夾也一樣。"
            "2 與 -1 都要當失敗，並先建好輸出資料夾。（17.4 S024 APD headless 實測，"
            "2026-10-05）",
            "Allegro 寫新 log 前會把舊檔改名成 `,1`，a2dxf.log 最多留 `,1`～`,3` 三份，"
            "a2dxf 失敗時新的 a2dxf.log 只有約 106 bytes；舊 log 是唯讀時既不改名也不覆寫，"
            "新 log 就寫不出來。log 本身沒有時間戳，`fileTimeModified` 只精確到秒，"
            "要判斷 log 是不是這次產生的，得在執行前記下每個候選位置的狀態，"
            "事後逐一比對。（17.4 S024 APD headless 實測，2026-09-29～10-05）",
            "`axlFilmCreate ?mirrored t` 的 film 輸出成 PDF 確實會鏡像，"
            "文字筆畫也反向，但鏡像軸是頁面中心（MediaBox 左右邊界的中點），"
            "不是板框中心。板子不在頁面正中時，鏡像後會整個偏到另一側，"
            "對位要以頁面中心換算。（17.4 APD 實測，2026-10-01；"
            "17.2 不對稱板框再確認，2026-10-09）",
            "`pdf out` 把每段 cline 各自描線，ExtGState 用 `CA 0.4` 加圓頭，"
            "相鄰兩段在接點重疊畫兩次，看起來是一顆顆深色圓點。"
            "實際採用的修法是事後處理 PDF：只描線、CA 小於 1、BM 為 Normal 的 ExtGState，"
            "先把 RG 對白底預混，再改成 `CA 1` 加 `BM /Darken`，"
            "以 incremental update 附加；代價是不同顏色重疊時改成取較深者。"
            "（17.4 實測，2026-09-29）",
            "headless 出單張 film 時，先用 `axlFilmCreate(name ?vectorBasedPad t ?mirrored nil ?undef"
            "ineLineWidth w ?layers ...)` 建 film，再跑 `artwork -f <film> ... <brd>`，"
            "輸出 `<film>.art` 與 photoplot.log。要看 film 的內容就改跑 `pdf_out -f <film>` 出 PDF，"
            "再用 PyMuPDF 或 Ghostscript 轉 PNG。（17.4 S024 headless 實測，"
            "2026-11-17）",
            "nc_param.txt 另外兩個預設也要看：`REPEAT-CODES YES` 讓鑽孔檔出現 `R02` 這類重複碼；"
            "`SEPARATE NO` 把 PTH 與 NPTH 寫在同一個檔。改成 `SEPARATE YES` 後，"
            "兩層板的 `nctape -n <名稱> <brd>` 輸出 `<名稱>-1-2.drl` 與 `<名稱>-1-2-np.drl`。"
            "（17.4 S024 headless 實測，2026-11-17）",
            "PDF 要填色得在 pdf_out 表單設 `FORM pdf_out fill_shapes YES` 加 `FORM pdf_out pad_filled"
            " YES`。axlFilmCreate 的 `?suppressShapeFill` 實測沒有作用，"
            "官方文件說它是負片用的選項。填色物件是 40% 不透明、沒有外框。"
            "（17.4 APD 實測，2026-10-01）",
            "film 刪掉之後 `axlGetParam(\"artwork:<film>\")` 仍回非 nil，"
            "不能拿來判斷 film 還在不在；要看 `axlGetParam(\"artwork\")->groupMembers` 裡有沒有這個名稱"
            "。（17.4 實測，筆記日期 2026-10-05）",
            "pdf_out 表單只有紙張、邊界、縮放比例欄位，沒有開啟時的縮放設定，"
            "輸出的 PDF 也不帶開啟顯示設定，小設計開起來只看到頁面中央一小塊。"
            "要開啟就縮放到板框，只能事後在 PDF 追加 `/OpenAction` 加 `/FitR`。"
            "範圍取 OCG「Board Outline」（`/BoardOutlineOC`）裡的向量，"
            "頁首頁尾在另一個 OCG「Page Header/Footer」，不會混進來。"
            "（17.4 實測，2026-10-08）",
            "a2dxf 帶 `-s 0 -p 0` 時，圓形 pad 變成 HATCH 實體，"
            "填色的矩形變成 SOLID（官方文件說 R14 格式會忽略這兩個值、改用 HATCH 填）。"
            "解析 DXF 的下游程式兩種實體都要處理。（17.4 APD 實測，"
            "2026-10-01）",
            "a2dxf 實測輸出 DXF R14、CRLF 換行、座標 `%.6f`，數值就是設計座標，"
            "不換單位；同一份輸入在不同行程的輸出逐位元組相同，"
            "可以直接當回歸比對的基準。（17.4 APD 實測，2026-10-01；"
            "2026-10-05 再確認）",
            "`ipc356_out -t <title> <brd> <out>` 輸出 IPC-D-356。"
            "公制設計的單位行是 `UNITS CUST 1`，via 的 317 記錄沒有 R（旋轉）欄，"
            "解析時不要假設每筆都有。（17.4 S024 headless 實測，"
            "2026-11-17）",
            "Allegro 輸出的是 tagged PDF，每個 pad 約兩個 PDF 物件，"
            "PDF 可能有好幾萬個物件。後處理程式若逐一解析每個物件會非常慢，"
            "改成只掃需要的運算子，或整批用 regex 處理。（17.4 實測，"
            "2026-10-02）",
            "17.2 headless 跑 `artwork <brd>`、`nctape -n <"
            "name> <brd>` 一樣要工作目錄裡有 art_param.txt、nc_para"
            "m.txt，可以直接自己寫檔（例如 RS274X 英吋 2.5、Excellon 英制 "
            "2.4）；film 用 `axlFilmCreate` 存進板子。（17.2 S083 "
            "headless 實測，2026-12-02）",
            "0 寬的線（絲印文字、板框）要在 `axlFilmCreate` 給 `?undefin"
            "eLineWidth`：沒給的話板框不會畫出來；給了之後 artwork 仍印 0 wi"
            "dth line 的警告，但照這個寬度畫。（17.2 S083 headless 實測，"
            "2026-12-02）",
            "★ `nctape` 只輸出圓孔。槽孔（例如 USB-C 外殼的電鍍槽與非電鍍槽）不會出"
            "現在鑽孔檔裡，ncdrill.log 裡相關的只有兩行：`WARNING(SPMHMF-"
            "365): This design contains <n> slot holes th"
            "at cannot be drilled.` 與 `SPMHMF-366`（可改用 NC"
            " routing），夾在其他警告裡很容易漏看。出完鑽孔檔先在 log 找 SPMHMF-"
            "365。17.2 的官方文件說槽孔由 NC Route 輸出：偵測到的槽寫進 `<d"
            "esign>.rou`，刀具由 ncroutebits.txt 決定（這次沒試）。這次的"
            "做法：用 SKILL 讀每支鑽孔腳的 `->xy`、`->rotation`，以及 pa"
            "dstack 的 `drillFigureWidth`、`drillFigureHeig"
            "ht`、`plating`、`holeType`，把槽寫成 Excellon 的 `X."
            ".Y..G85X..Y..`（槽中心線兩端，刀具等於槽寬），和 nctape 的圓孔合併"
            "。`drillFigureWidth` 是旋轉前沿 X 的長度，方向要用焊墊銅框核對。（"
            "17.2 S083 headless 實測 nctape 與 G85 的做法；NC Ro"
            "ute 出自 17.2 官方文件，2026-12-03）",
            "自己讀 17.2 產生的 RS274X：格式和單位寫在同一個參數區塊 `%FSLAX25"
            "Y25*MOIN*%`；焊墊有 AM 巨集（primitive 4 多邊形）；鋪銅是 G"
            "36／G37 區域加 G75 圓弧，挖空用 `%LPC*%`。（17.2 S083 he"
            "adless 實測，2026-12-03）",
            "出製造檔後自己回讀：把 Gerber 上下層的銅各自標連通片，用 PTH 鑽孔（含槽）把"
            "兩層接起來，再把每個焊墊、via 對到網路，每個網路要是一片、每片只有一個網路。這能抓到"
            "資料庫 DRC 看不到的出圖問題，例如漏掉的槽孔。footprint 刻意相連的兩個網路"
            "（例如 MIFA 天線的饋入與短路臂）要列為例外。（17.2 S083 headless"
            " 實測，2026-12-03）",
            "`ipc356_out` 照原理圖分網路。footprint 裡刻意把兩個網路接在一起的"
            "銅（例如 MIFA 天線的饋入與短路臂，RF 與 GND），在 IPC-D-356 裡仍"
            "是兩個網路，拿它做飛針電測會被判成短路。這種板子不附 IPC 網表，讓板廠從 Gerbe"
            "r 產生電測網表；嘉立創下單只要 Gerber 與鑽孔檔，其他板廠要先問。（17.2 S"
            "083 headless 實測；電測會誤判與板廠的做法是推論，2026-12-03）",
        ],
    },
    "downrev": {
        "title": "降版 downrev 與檔案版本、類型",
        "release": "Allegro 17.2／17.4／22.1／23.1／24.1／25.1（各條標註）",
        "verified": "實測筆記彙整（2026-09～11），各條標註版本、實測程度與日期；17.4 降 17.2 的基本做法已在 docs/headless.md 第 12 節",
        "signatures": [
            "downrev   scr：setwindow form.downrev / FORM downrev save<N> YES / FORM downrev save / fillin \"<輸出完整路徑>\" / setwindow form.downrev / FORM downrev close",
            "share/pcb/text/forms/downrev.form   各版 saveN 欄位的定義",
            "allegro.exe -apd -product adv_package_designer_expert -nographic -s <scr> <design>",
            "axlDesignType(g_option) -> t_type   t：17.2 實測 .sip 回 \"SIP\"、APD 回 \"MCM\"",
            "db_change_type [-dD] <input_db> <output_db>   輸出類型依副檔名 .brd／.mcm／.sip（官方文件）",
            "檔頭 u32@0x08：1 = .brd，5 = .mcm，11 = .sip",
            "檔尾 x3B 紀錄 ALLEGRO_DESIGN_WAS_LAST_SAVED：存檔版本字串與程式名",
        ],
        "gotchas": [
            "★ downrev 表單的 saveN 欄位每一版意思不同。17.4 的 `save2` 是 17.2；"
            "24.1 S008 的 `save7`、`save8`、`save9` 是 17.4（22.1）、22.1 S003、23.1。"
            "同一行 `FORM downrev saveN YES` 換了版本，存成的格式就不同。"
            "換版本先讀該版的 `share/pcb/text/forms/downrev.form`。"
            "（17.4 S024 headless 實測，2026-09-30；24.1 S008 讀表單檔，"
            "2026-10-21）",
            "★ 17.4 APD（`-apd -product adv_package_designer_expert`）跑和 PCB 相同的 downrev `.scr` "
            "降 17.2 時，不理 `fillin` 的路徑，把結果存成 `<設計名>.sip` 放在來源設計旁邊；"
            "17.4 的 PCB `.brd` 照常寫到 `fillin` 的路徑。腳本找降版輸出要依版本與產品分開處理。"
            "（17.4 S024 headless 實測，2026-10-05）",
            "★ 17.4 APD 降版出來的 `.sip` 不要改名成 `.mcm`。17.2 APD 依副檔名判斷，"
            "叫 `.mcm` 會報 `ERROR(SPMHOD-35): Design is not an Allegro Package Designer database (mc"
            "m)`，然後在空白的 unnamed 設計上照樣跑完腳本；保持 `.sip`，"
            "17.2 用 `-apd -product adv_package_designer_expert` 就開得起來。"
            "要換類型用官方的 `db_change_type`，類型由輸出檔副檔名決定（未實測）。"
            "（17.2 S083 headless 實測，2026-10-20；2026-11-16 再確認）",
            "較新的版本不能一步降到 17.2。25.1 的 downrev 只能存成 23.1 或 24.1；"
            "24.1 S008 只能存成 17.4（22.1）、22.1 S003 或 23.1。"
            "要給 17.2 用，得先存成 17.4 格式，再用 17.4 的 downrev 降一次，"
            "這條分段路線是推論，未實測。（24.1 S008 實測，2026-10-20；"
            "25.1 S050 實測，2026-10-21）",
            "降版的 downrev.log 可能出現 `Dynamic shape layer based parameters were deleted`，"
            "接著說所有 dynamic shape 都已設成 OOD。銅皮幾何還在，"
            "但在舊版檔裡全部是 out of date。拿降版結果做和銅皮有關的檢查前先讀 downrev.log，"
            "必要時在目標版本更新 shape（後者為推論，未實測）。"
            "（17.4 APD 降 17.2 headless 實測一次，2026-11-16）",
            "`axlDesignType(t)` 對 SiP 檔（`.sip`）回 `\"SIP\"`，"
            "對 APD 檔回 `\"MCM\"`；官方文件列的回傳值沒有 SIP。用 `axlDesignType(t) == \"MCM\"` 判斷 APD 的程"
            "式，在 17.2 開降版來的 `.sip` 時會走錯分支，要把 `\"SIP\"` 一起算進去。"
            "（17.2 S083 實測，2026-10-29）",
            "同是 17.4，hotfix 等級也決定開不開得了檔。17.4 S039 讀得了格式字 0x1414、0x1415 的檔，"
            "17.4 S024 讀不了。17.4 開不了另一份 17.4 檔時，"
            "先比對兩邊的 hotfix 等級。（17.4 S024／S039 實測，"
            "2026-10-20；S039 版本號於 2026-11-13 更正）",
            "17.2 只支援 64 個 text block。設計裡有文字用到 64 號以後的 block 時降不到 17.2，"
            "Allegro 自己的 downrev 也拒絕；要降版得先把那些文字改用 1～64 號的 block（推論，"
            "未實測）。（降版評估實測一次，2026-10-21）",
            ".brd、APD 的 .mcm、SiP 的 .sip 是同一種資料庫容器，"
            "檔頭只有 offset 0x08 的 u32 依類型不同（1 是 .brd、5 是 .mcm、11 是 .sip）。"
            "副檔名不在檔案裡，實際也有類型 11 卻叫 .mcm 的檔，"
            "用哪個產品授權存檔也不改這個值；檔頭 QuickView 文字的 Type 行同樣不可靠，"
            "17.4 APD 降版寫出的類型 11 檔仍寫著 APD Package。"
            "外部程式要分辨類型就讀 0x08。（檔頭掃描實測，2026-10-29）",
            "設計檔檔頭的版本值看得出是哪一版存的：0x00140500 是 17.2，"
            "0x00140902 是 17.4（S024、S037、S039 相同），0x00150000 是 23.1，"
            "0x00160100 是 25.1。依這個值挑同一版的 techfile 或 allegro 處理。"
            "（17.2／17.4／25.1 實測，2026-11-18；23.1 S008 與 17.4 S037 只讀過檔頭，"
            "實測一次，2026-11-19）",
            "存檔版本的完整字串在檔尾的 x3B 紀錄 `ALLEGRO_DESIGN_WAS_LAST_SAVED`，"
            "同一筆也記存檔的程式名（apd、cdnsip、allegro），但它不一定是最後一筆。"
            "17.4 S037 存成 17.2 的 .brd 後面還接一筆 DBAttachFile，"
            "離檔尾約 4.3 KB，所以要從檔尾往回至少讀 8 KiB 再找。"
            "（實測，2026-10-29）",
            "寫檔的 Allegro 版本不等於檔案格式版本。25.1 可以存成 23.1 格式，"
            "22.1 寫的本來就是 17.4 格式。判斷哪一版開得了要看格式，"
            "不能看存檔程式的版本，兩者要分開記。（25.1 降版實測；"
            "22.1 取自降版表單的 `17.4 (22.1)` 標示，2026-10-29）",
        ],
    },
    "test": {
        "title": "測試 harness（stub、shim、表單驅動、GUI 重現）",
        "release": "Allegro 17.4 S024（部分 17.4 S039 APD、25.1）；各條標註",
        "verified": "實測筆記彙整（2026-09～11），多數為 17.4 S024 headless／GUI 實測，各條標註版本、實測程度與日期",
        "signatures": [
            "allegro.exe -designer -nographic -readonly -s <script.scr> <board.brd>",
            "putd(s_functionName u_functionDef) -> u_functionDef   系統寫入保護的函式名換不掉（axl* 內建）",
            "getd(s_functionName) -> g_definition | nil",
            "axlDMFileBrowse(t_fileType g_writeFlag [?defaultName t] ...) -> t_fileName/nil   -nographic 下直接回 nil",
            "axlUIWTimerAdd(o_window x_timeout g_oneshot u_callback) -> o_timerId/nil",
            "axlShellPost(t_command) -> t   目前的 SKILL 返回後才執行",
            ".scr 行：setwindow form.<form> ／ FORM <form> <field> <value> ／ fillin \"<path>\" ／ pick grid x y",
            "axlRenameRefdes(t_oldName/o_oldCompDbid t_newName/o_newCompDbid) -> t/nil",
            "lineread([p_inputPort]) -> t | nil | l_results   空行回 t、檔尾回 nil",
        ],
        "gotchas": [
            "★ putd 換不掉 axl* 內建函式：有時回 nil、什麼都沒換，"
            "有時直接報 `putd: given function is internal and can not be redefined - <函式名>`，"
            "沒包 errset 時整支 load 就在那一行中止，後面都不跑。"
            "所以替 axlHttp、axlMsgPut、axlDMFileBrowse 做的 stub 都不會生效，"
            "docs/headless.md 第 5 節 hl_stub_interactive 裡的 errset(putd …) 對這些內建函式也不起作用"
            "；要攔截內建呼叫，改受測檔的呼叫點（shim）。（17.4 headless 實測，"
            "2026-09-16；報錯形式 2026-09-22；17.4 GUI 的 axlHttp 同樣報錯，"
            "2026-10-19）",
            "★ GUI 計時器讓 dbid 失效的問題在 headless 測不出來，"
            "因為 -nographic 沒有事件迴圈，計時器根本不跑；沒掛任何計時器的 GUI 也重現不了。"
            "重現與驗證修正都要在 GUI（不帶 -nographic）加一個什麼都不做的 `axlUIWTimerAdd(nil 700 ni"
            "l 'cb)` 再跑受測工具，不能只靠 headless 的結果。（17.4 S024 GUI／headless 實測，"
            "2026-10-16）",
            "-nographic 下 axlDMFileBrowse 不開對話框，直接回 nil，"
            "受測工具只會走「使用者取消」那條路，選檔之後的流程完全沒跑到。"
            "要測後段，用 shim 把呼叫點換成回傳測試檔路徑的函式。"
            "（17.4 headless 實測，2026-09-16）",
            "要攔截內建呼叫，讀受測檔，把指定的呼叫點文字（`axlDMFileBrowse(`、`axlUIYesNo(`、`axlUIC"
            "onfirm(`、`axlUIViewFileCreate(`，或故障注入用的 `axlXSection*(`）改名成 harness 的函式，"
            "另存成 shim 再 load。會用 shell() 寫檔的記錄函式也照這樣換成本機記錄，"
            "測試時就不會寫到受測程式原本的記錄位置。每個樣式記下替換次數，再反向替換，"
            "確認還原成原檔的位元組。（17.4 headless 實測，2026-09-16、2026-09-29；"
            "筆記日期 2026-11-26）",
            "headless harness 不要把 axlShell 換成空函式（例如在 shim 裡改名成什麼都不做的函式）。"
            "`axlShell(\"generaledit\")` 會讓之前取得的 dbid 全部失效，"
            "透過 `axlShell(\"replay …\")` 跑報表之後舊 dbid 也不能再用，"
            "換成空殼就測不到這一整類問題。（17.4 S024 headless 實測，"
            "2026-10-07；replay 一例 2026-11-16）",
            "axlMeterCreate、axlMeterUpdate、axlMeterIsCancelled、axlMeterDestroy 在 -nograph 下照常運"
            "作，不會卡住。docs/headless.md 第 5 節原本建議把進度表換成空函式，"
            "實測沒有必要（該節與疑難排解表已補上更正），而且 putd 本來就換不掉內建函式。"
            "（17.4 S024／25.1 headless 實測，2026-11-19～20）",
            "getd／putd 包一層做呼叫紀錄，只對從 .il 載入的 SKILL 函式有效（先 getd 存原定義，"
            "測完 putd 還原）；axlDBChangeDesignUnits、axlMsgPut 這類內建函式包不起來，"
            "呼叫紀錄裡永遠看不到它們。要證明內建函式有沒有被呼叫，"
            "改看時間差、輸出結果或原始碼。（17.4 headless 實測，"
            "2026-10-29；筆記日期 2026-11-29）",
            "整支 load shim 會覆蓋同名 defun；要還原就再 load 原檔，"
            "但原檔頂層的全域指派也會跟著重跑，值被重設。測試若依賴這些全域狀態，"
            "重載後要重新設定。（17.4 headless 實測，2026-09-22）",
            "replay 腳本的行與行之間、FORM 行觸發的 callback 之間都不會跑計時器，"
            "模擬不出使用者操作之間的空檔。要讓 Allegro 真的閒置，"
            "就讓腳本結束，掛一個單次計時器 `axlUIWTimerAdd(nil 1500 t 'cb)`，"
            "在 cb 裡 `axlShellPost(\"replay <下一段>.scr\")`；實測閒置前取得的 cline dbid 之後全部失效"
            "。（17.4 S024 GUI 實測，2026-10-16）",
            "要模擬使用者按表單按鈕，就從外部點擊真的表單（form callback 不是計時器情境）；"
            "不要在計時器回呼裡直接呼叫動作函式，回呼一進來 dbid 就已經死了，"
            "測到的不是使用者遇到的情境。（17.4 S024 GUI 實測，"
            "2026-10-17）",
            "-readonly 只擋存檔，不擋記憶體內的修改，clppaste、pick、axlRenameRefdes、axlRenameNet 在"
            " -readonly 開的板上都照做。要造合成的 refdes 或貼上情境，"
            "直接在 -readonly 複本上做，不必另存可寫複本（改名後的 dbid 處理見 dbid 主題）。"
            "（17.4 headless 實測，2026-09-16、2026-11-26、2026-11-28）",
            "使用者層級的 HOME 環境變數若已指向 Allegro 的 HOME，"
            "Git Bash 的 HOME 也是它，docs/headless.md 第 2 節只處理了 PowerShell launcher。"
            "從 Bash 啟動、沒自己 export HOME 的測試驅動腳本，"
            "跑起來就是使用者的真實環境。每支驅動腳本都要 export 隔離的 HOME，"
            "並在 HOME 仍指向真實環境時拒絕執行。（headless 實測一次，"
            "2026-11-24）",
            "受測程式碼的正本不要放在任何會被工具覆寫的資料夾裡，那裡未提交的修改可能被蓋回。"
            "正本放在別處，每次執行前複製一份快照、核對雜湊，再 load 那份快照。"
            "（17.4 GUI 實測一次，2026-09-24）",
            "headless 的 stdout 裡，Allegro 自己的訊息（例如 DRC 結果）與 SKILL printf 分開緩衝，"
            "寫出的先後和實際執行順序對不上，不能用前後兩個 printf 標記判斷某行 DRC 訊息是哪段程式造成"
            "的。要歸因就在 SKILL 端記錄前後狀態，不要靠 stdout 的先後。"
            "（17.4 headless 實測一次，2026-11-26）",
            "GUI 下受測工具呼叫 axlHttp 會開出一個檔案總管視窗，"
            "而 axlHttp 是內建函式，stub 不上去。測試跑完要自己關掉那個視窗，"
            "例如用 Shell.Application 依 LocationURL 找到它再關。"
            "（17.4 GUI 實測，2026-10-19）",
            "要找出哪個呼叫會處理視窗訊息（也就是計時器會在哪裡插進來），"
            "先忙等到一個 10 ms 計時器已經到期，再呼叫受測函式，"
            "看計時器有沒有在這個呼叫裡跳；axlMeterCreate、axlMeterUpdate 當正向對照，"
            "它們一定會讓計時器跳。（17.4 S024 GUI 實測，2026-10-19）",
            "測檔案操作的失敗路徑時，三種做法擋的東西不同。`icacls DIR /deny <帳號>:(OI)(CI)(W,AD)` 繼"
            "承到既有檔案後，檔案讀不到、改不了名、資料夾列舉失敗，"
            "但仍刪得掉，SKILL 的 isFile 照樣回 t（cmd 的 `if exist` 卻說不存在）；"
            "`icacls DIR /deny <帳號>:(WD,AD)` 不加繼承，只擋建新檔與改名進來；"
            "唯讀屬性的檔案不能覆寫也不能刪，但可以改名。（Windows 實測，"
            "Allegro 17.4 行為一致，2026-10-05）",
            "Allegro GUI 還在寫某個檔時，外部程式去讀同一個檔會遇到共享違規（sharing violation）。"
            "讀方要等 Allegro 寫完（例如等完成標記檔出現）再讀，"
            "失敗就重試，不要當成格式錯誤。（17.4 GUI 實測一次，"
            "2026-10-19）",
            "axlSetVariable 只改目前的 session；axlSetVariableFile 還會把值寫進使用者本機的 env 檔，"
            "之後每次開 Allegro 都生效。測試與 harness 只用 axlSetVariable。"
            "（17.4 官方文件，未實測，筆記日期 2026-10-12）",
            "`while( x = lineread(port) … )` 可以逐段讀完一支 .il，"
            "每次回傳下一行起的 form 清單，form 沒結束會跨行讀到完整；"
            "空行與只有註解的行回 t，檔尾才回 nil。拿來用 equal 比較兩版程式結構時，"
            "把 t 當成略過，並用一份獨立的清點核對讀到的筆數，"
            "免得讀到一半就停也「比對通過」。（headless 實測，"
            "版本未記載，筆記日期 2026-11-29）",
        ],
    },
    "specctra": {
        "title": "SPECCTRA 自動佈線（spif_batch → specctra → spif_batch）",
        "release": "Allegro 17.2 S083／PCB Router 17.2（各條標註）",
        "verified": "實測筆記彙整（2026-12-02～03），一塊 2 層 FR-4 板全程 headless，各條標註實測程度與日期",
        "signatures": [
            "spif_batch -o <brd> <dsn>   匯出設計，加上 <dsn 檔名>_rules.do（規則）與 <dsn 檔名>_forget.do",
            "specctra <dsn> -do <do> -nog   成功時 exit code 也可能是 4",
            "spif_batch -i <ses> <brd>   先 session、後設計",
            "do：do <rules.do> / select all nets / unselect net <n> / protect all wires / unprotect net <a> <b>",
            "do：read wire <w> / write wires <w> / route <passes> [<start pass>] / clean <n> / delete conflicts",
            "do：miter [<passes>] (pin <setback>) (slant <setback>) (bend <start setback> <final setback>) (style diagonal) / report status <f> / write session <ses> / quit",
            "do：rule pcb (via_at_smd on (fit on) (thru on)) / cost via low / cost layer <L> <cost> (type length)",
            "dsn structure：(wire_keepout (rect <layer> x1 y1 x2 y2))；(layer BOTTOM (type signal) (cost high (type length)))",
        ],
        "gotchas": [
            "★ `unselect net X` 在還沒有任何網路被選取時等於沒做：一開始全部物件都"
            "是未選取，沒有網路被選取時全部網路都可以佈。只寫 `unselect net GND`，"
            "GND 線段從 15 段變成 288 段。先 `select all nets`，再 `"
            "unselect net GND`。（17.2 PCB Router headless "
            "實測，2026-12-02）",
            "Allegro 的頸縮規則（net class 的 `neckwidth_min`）不會"
            "匯出到 SPECCTRA，規則檔裡只有差動對的 `neck_down_width`／`n"
            "eck_down_gap`。20 mil 電源線佈到 0.5 mm 腳距的腳旁，就出 `"
            "Minimum Neck Width`。要接細腳的電源另開一個較窄的 CSet，不要靠頸"
            "縮。（17.2 PCB Router headless 實測，2026-12-02）",
            "只給路由器的禁佈：在 dsn 的 structure 段加 `(wire_keepout"
            " (rect BOTTOM x1 y1 x2 y2))`。它只存在路由器裡，Allegr"
            "o 板子沒有，之後的 GND 鋪銅照樣蓋過去。禁佈區蓋在被保護的線上，會被路由器算成衝突"
            "。層定義加 `(cost high (type length))` 只是提高底層長線的成"
            "本，不是禁佈，擋不住長線，見下一條。（17.2 PCB Router headless "
            "實測，2026-12-02）",
            "★ 沒有「底層只能短跳」的設定。`cost layer BOTTOM forbidden"
            " (type length)` 等於整層禁用；數字成本（forbidden=100、hi"
            "gh=50、low=8）加 `cost via low`，交叉降到 2–10 個，但底層"
            "仍有 400 mil 以上的長線。長度成本調高也一樣：上層一擠，路由器就把電源與 IO "
            "整段放到底層。（17.2 PCB Router headless 實測，2026-12-"
            "02）",
            "估計一組腳位在雙層板上大約要跳幾次：把電源與 GND 都 unselect、底層成本設 "
            "forbidden、只佈 IO，看路由器報的 Crossovers 數。這是路由器這一次"
            "啟發式佈線的結果，不是證明過的下限：同樣條件多跑幾輪、取最小值，當成估計值。這塊板的排針"
            "照 GPIO 編號排、不照 IC 一圈的腳序，跑出來是 45 次。（17.2 PCB R"
            "outer headless 實測，2026-12-02）",
            "「跳線窗」：用 `wire_keepout` 把整層底層蓋滿，只留下幾個小矩形窗，路由器"
            "只能在窗裡用底層。窗開在上一輪上層的交叉點；路由器根本沒試著接的線（被別的銅包住的短連線"
            "）不會有交叉，也就不會開窗，要另外處理。（17.2 PCB Router headles"
            "s 實測，2026-12-02）",
            "★ 跳線窗迭代要接著上一輪的線跑：每輪 `write wires`，下一輪先 `prot"
            "ect all wires`（只保護事先放好的銅），再 `read wire prev."
            "w`，只重佈衝突與未接的連線。每輪從頭佈時，路由器的衝突數是 24、11、18、36，亂"
            "跳；改成接著跑（另一個擺位），衝突數是 43、38、8、8、8，匯入後的 Allegro"
            " DRC 是 46、33、1、1、1。（17.2 PCB Router headless"
            " 實測，2026-12-03）",
            "★ 窗不限大小，就等於開放長底層線：沿長飛線的一串交叉點會被分群連成 400×230 m"
            "il 的大窗，路由器在窗裡拉長線。單窗邊長 150 mil 以內、窗與窗至少隔 40 m"
            "il，兩個跳線之間才一定有地連著。代價是有些跨板的連線怎麼都接不上，那要從擺位或排針腳序"
            "解決。（17.2 PCB Router headless 實測，2026-12-03）",
            "路由器 status 的 `Conflicts=` 會把「被保護的底層銅落在底層禁佈區裡"
            "」也算進去（路由器 8、Allegro DRC 1）。比較哪一輪好，看匯入後的 Alle"
            "gro DRC 與未接連線。（17.2 PCB Router headless 實測，2"
            "026-12-03）",
            "比較兩種擺位時，兩邊的條件與輪數要完全一樣：窗迭代的結果每輪起伏很大，同一個擺位第 2、"
            "3、4 輪可以是 19、22、10。用來決勝的量測工具一改，挑出來的輪次可能跟著變，依座"
            "標寫死的後續修改就對不上；選定的輪次要記下來固定。（17.2 PCB Router he"
            "adless 實測，2026-12-02；固定輪次的做法 2026-12-03）",
            "`delete conflicts` 刪掉的線，如果其他線全部 protect，常常接不"
            "回去。要重佈特定網路，用 `protect all wires` 加 `unprotec"
            "t net A B`。新的連線可以直接加在被保護的網路上，不必為了接線而 unprote"
            "ct：放掉一個佈好大半的電源網路，路由器會把接好的段拆掉重拉，結果反而有段接不上。（17"
            ".2 PCB Router headless 實測，2026-12-03）",
            "★ `protect all wires` 時已經存在的線（包括讀回後再 protect"
            " 的），`write wires` 寫出時都帶 `(type protect)`；之後才"
            "佈的線不帶。整板幾乎都帶的檔，下一輪讀進來跑 `miter`，角幾乎都不切（這次 399"
            " 個直角一個也沒切；miter 跳過 protect／fix 的線）。`unprotec"
            "t net X` 也會連事先放好的銅一起放掉。要放掉某網路的路由器線、又保住事先放好的銅"
            "：在 dsn 的 wiring 段把那些銅改成 `(type fix)`（`unprot"
            "ect` 不動 fixed 的線），讀回 wires 檔前拿掉其中那些銅的紀錄、把其餘紀"
            "錄的 `(type protect)` 去掉。dsn 的 `(net` 會斷行，正規式要"
            "寫 `\\(net\\s+`。（17.2 PCB Router headless 實測，20"
            "26-12-03）",
            "`miter (bend <start setback> <final setback>"
            ")`：命令參考說 setback 是從轉角量到切點的距離，起始 setback 失敗時一"
            "路減半到 final 值，所以寬線的斜邊可能比預期短，佈完要自己量。照字面斜邊 = se"
            "tback×√2，3 倍線寬就給 3W/√2，這個對應沒有量過。實測一輪只切到約四分之三"
            "的直角（378 → 102）：會撞到東西的角直接跳過。剩下的角自己改 wires 檔的路"
            "徑：直角改兩個 45°，斜邊落在角的內側，只要檢查新的那段斜邊。（17.2 PCB Ro"
            "uter headless 實測 378 → 102 與跳過的角；setback 的定義"
            "與減半出自命令參考，斜邊長度的對應是推論，2026-12-03）",
            "spif 匯入時，路由器的線 T 接到被保護的線上，那段被保護的線會在接點被切開：銅一樣"
            "，段數變多。要確認事先放好的銅沒被改，用「同網路、同層、同寬、共線、完全覆蓋」比對，不要"
            "逐段比座標。wires 檔裡的被保護線也一樣會被切段。（17.2 PCB Router "
            "headless 實測，2026-12-03）",
            "session 檔：被保護的線每條 `(wire (path ...))` 後面有 `("
            "net X )` 與 `(type protect)`；路由器新拉的線沒有，要用 `(N"
            "et X` 區塊認網路，沒有任何 `(path` 的區塊就是整條沒佈到的網路。（17.2"
            " PCB Router headless 實測，2026-12-02）",
            "路由器會把訊號線拉進 RF π 網路的並聯件焊墊中間：RF 區上層原本只有底層禁佈，路由器把一條訊號線穿在一顆沒貼件（DNP）的"
            "並聯電容的兩個焊墊之間，那顆電容的 GND 焊墊在上層接不到地，via 也差 1.1 mil 放不下。這次的補救是手改：把那條訊號線的"
            "直線段平移 1.52 mil，離焊墊與 RF 線端都還守得住規則（SMD 6、RF 12 mil），GND 焊墊那邊才放得下 8 mil 孔的 via。"
            "事先的做法沒有實際做過：自動佈線一開始就把 RF 零件周圍設成上層禁佈（可用 `wire_keepout`，見上面那條，注意它蓋在被保護的線上"
            "會被算成衝突），或至少先留好並聯件 GND via 的位置。（17.2 S083 headless 實測手改；事先禁佈的做法是推論，沒有試，2026-12-03）",
        ],
    },
    "dfm": {
        "title": "可製造性（DFM）：嘉立創雙層板規則對照",
        "release": "JLC 雙層板規則（2026-12-02 查閱）＋ Allegro 17.2 S083",
        "verified": "嘉立創製程能力頁面 2026-12-02 版；一塊 2 層 FR-4 1.6 mm 板照此設定並出 Gerber，後段的實作條目各條標註",
        "signatures": [
            "axlCNSSetPhysical(\"DEFAULT\" nil 'width_min 4.0)",
            "axlCNSSetSpacing(\"DEFAULT\" nil 'line_line 8.0)   其他欄位見下方對照",
            "axlCNSSpacingModeSet(list('hole_hole 'hole_line 'hole_via 'hole_thrupin 'hole_shape) 'on)",
            "製程能力：https://www.jlc.com/portal/vtechnology.html",
        ],
        "gotchas": [
            "★ 做板前先問使用者要不要照嘉立創（JLCPCB）的製程能力與阻抗計算器，不要自己假設板"
            "廠；單位照使用者習慣（這次是 mil）。下面的數字是 2026-12-02 查到的，下次"
            "用前再查一次。",
            "線寬／線距（1 oz）：嘉立創下限 4／4 mil。這塊板 DEFAULT 線寬 4、線"
            "距 8。",
            "via：鑽孔 0.2 mm、焊墊 0.45 mm 以上不加價。這塊板用三種：0.30／0"
            ".61 mm（多半是地縫合）、0.25／0.51 mm（多半是訊號），空間最緊處用 0."
            "20／0.45 mm。",
            "孔距：via 孔邊到孔邊 0.2 mm（8 mil）；via 到線 8 mil。頁面沒說"
            "同網路可以例外，這裡當成同網路的孔也要守。",
            "PTH 到線最小 11、建議 14 mil；NPTH 到線 8 mil；銅到板邊（銑邊）"
            "8 mil，這塊板用 12；焊墊到線 4 mil，這塊板用 6。",
            "盤中孔（via 在焊墊上）：選「過孔塞樹脂＋電鍍蓋帽」，孔徑 0.15–0.55 mm；"
            "6 層以上免費，雙層板價格頁面沒寫。不塞的話，焊墊上的孔會把錫吸走。",
            "防焊開窗 0（1:1）、防焊橋 4 mil；絲印線寬 6 mil、字高 40 mil、離"
            "焊墊 6 mil。",
            "這塊板的間距集（mil）：line_line 8、smdpin_line 6、thrup"
            "in_line 14、via_line 8、hole_line 8、smdpin_smd"
            "pin 6、smdpin_via 8、thrupin_smdpin 10、thrupin"
            "_thrupin 10、thrupin_via 10、via_via 8、hole_ho"
            "le 8；RF 網路 line_line 與 via_line 12；鋪銅到線／焊墊 1"
            "0。",
            "雙層板嘉立創不做阻抗控制（只對四層以上做 ±10%），阻抗計算器算出的線寬只是設計目標，"
            "見 impedance 主題。",
            "★ 孔距檢查在這塊板上預設是關的，DRC 0 不代表孔距夠，要用 `axlCNSSpac"
            "ingModeSet` 打開；打開的只查不同網路。同網路另有一組模式，這塊板全關，同網路"
            "的鑽孔重疊照樣 DRC 0，見 via 主題。（17.2 S083 headless 實"
            "測，2026-12-02；同網路的部分 2026-12-03）",
            "槽孔要確定進了鑽孔檔（nctape 不輸出槽，見 artwork 主題）；上傳後在嘉立創"
            "的 Gerber 預覽確認每個槽都在。（17.2 S083 headless 實測，20"
            "26-12-03）",
            "絲印尺寸來自 footprint，出圖前先量：這塊板多數絲印線 0.15 mm、有 25"
            " 條 0.10 mm，元件標號多數 25 mil（0.64 mm）高，都低於上面的建議值"
            "。（17.2 S083 headless 實測，2026-12-03）",
            "底層要當完整地平面時，先量地被切成幾塊、最大的洞多大，再決定接不接受：點陣化非 GND "
            "的底層銅（外擴鋪銅間距），標出 GND 連通片與被包住的空洞。via 要照 padsta"
            "ck 的實際大小畫、圓焊墊要畫圓。全部畫成 24 mil 方塊時，一排跳線 via 的切"
            "口和板邊連在一起、被當成「碰到板邊、不算洞」，報出的最大洞是另一個 529 mil 的；"
            "照實際大小畫之後，最大的是那道 974 mil 的切口。（17.2 S083 headl"
            "ess 實測，2026-12-03）",
        ],
    },
    "impedance": {
        "title": "阻抗：嘉立創阻抗計算器的設定與結果（雙層 1.6 mm）",
        "release": "JLC 阻抗計算器（2026-12-02）",
        "verified": "https://jlcpcb.com/hk/pcb-impedance-calculator，2026-12-02 實際操作",
        "signatures": [
            "計算器：硬板、2 層、板厚 1.6 mm、外層銅 1 oz、單位 mil",
            "疊構 JLC0216A（第一個、建議的那個）：L1 銅 1.18 mil／芯板 56.30 mil／L2 銅 1.18 mil，Dk 4.5",
            "RF 50 Ω：Coplanar Single Ended，L1／參考 L2，線寬 51.84 mil，線到銅 12 mil",
            "USB 90 Ω：Coplanar Differential Pair，L1／參考 L2，線寬 18.21 mil，線距 8 mil，線到銅 8 mil",
        ],
        "gotchas": [
            "做法：先在計算器選板子參數，再選它列出的第一個疊構，類型選 Coplanar（共面，參考"
            "下層地），填目標阻抗與線到銅的間隙，讓它反算線寬。疊構與結果要記下來，Allegro 的"
            " CSet 照它設。",
            "RF 50 Ω 的間隙用天線應用筆記的共面波導值 12 mil（0.3 mm），反算出 "
            "51.84 mil（1.3167 mm）；計算器預設間隙 0.508 mm 會算出 1."
            "7724 mm。間隙不同，線寬差很多，要寫清楚用了哪個間隙。",
            "USB 90 Ω 差動對：線距 8、線到銅 8 mil 時線寬 18.21 mil。計算"
            "器顯示的容差是 ±10%（預設欄位）。",
            "嘉立創雙層板不做阻抗控制，以上是設計目標，工廠不保證。RF 線、差動對底下的底層地要完整"
            "，旁邊的上層地要有，算出來的值才有意義。",
        ],
    },
    "pdn": {
        "title": "PDN：用 Sigrity PowerDC 批次跑靜態 IR drop（Tcl）",
        "release": "Sigrity PowerDC 17.2（隨 Allegro 17.2 S083 安裝；記憶體不夠那一條另在 Sigrity 2019 的 PowerDC 19.0 實測，各條標註）",
        "verified": "一塊 2 層 FR-4 板的 3V3 與輸入側 IR drop（2026-12-03），PowerDC 17.2 以 -b -tcl 執行；各段用只算走線的上限核對，最長的一段另外用自己搭的電阻網路重算（差約 3%）；其餘各條標註實測程度與日期",
        "signatures": [
            "PowerDC.exe -b -tcl \"<script.tcl>\"   只開板約 7 秒、沒有視窗；跑模擬時第 4 秒左右閃一個主視窗，不用點",
            "sigrity::open document {!} / sigrity::open document -attach {<board.brd>} {!}   直接開 .brd",
            "sigrity::update net selected 0 -all {!} / sigrity::update net selected 1 {3V3} {GND} {!}",
            "sigrity::move net {PowerNets} {3V3} {!} / sigrity::move net {GroundNets} {GND} {!}",
            "sigrity::set pdcSimMode -IRDropAnalysis {1} {!}",
            "sigrity::add pdcVRM -manual -name {VRM_U1} -voltage {3.3} -tolerance {0} {!}",
            "sigrity::link pdcElem {VRM_U1} {Positive Pin} {-Circuit {U1} -Node {2}} -LinkCktNode {!}   Node 是腳號",
            "sigrity::link pdcElem {VRM_U1} {Negative Pin} {-Circuit {U1} -Node {4}} -LinkCktNode {!}   負端一定要接地腳",
            "sigrity::add pdcVRM -auto -net {VBAT,GND} -ckt {J1} -voltage {3.0} -tolerance {0} {!}   名稱 VRM_J1_VBAT_GND",
            "sigrity::add pdcSink -auto -net {VDD,GND} -ckt {U3} -model {Equal Current} -voltage {3.3} -current {0.5} -upperTolerance {5,%} -lowerTolerance {5,%} {!}",
            "sigrity::add pdcSink -manual -name {SINK_R5} -model {Equal Current} -voltage {3.3} -current {0.5} -upperTolerance {5,%} -lowerTolerance {5,%} {!}",
            "sigrity::link pdcElem {SINK_R5} {Positive Pin} {-Circuit {R5} -Node {1}} -LinkCktNode {!}",
            "sigrity::link pdcElem {SINK_R5} {Negative Pin} {-Circuit {U3} -Node {49}} -LinkCktNode {!}   兩端可在不同零件",
            "sigrity::update option -AutoSaveSimulationResult {1} -AutoSaveSignOffReport {0} -AutoSavePlotResult {0} {!}",
            "sigrity::save -w {<ws>.pdcx} {!} / sigrity::begin simulation {!} / sigrity::save pdcResults {<ws>.xml} {!} / sigrity::exit -nosave {!}",
            "sigrity::query -net -option {type(power)} / sigrity::query -silent -pdcElem / sigrity::save {<x>.spd} {!}",
            "sigrity::spdif_option PlatingThickness {0.0254} {!}   attach 之前下；單位 mm（這是 1 mil），預設 0 = 實心 via",
            "sigrity::spdif_option MetalLayerAsPlatingThickness {0} {!}   PlatingThicknessFromDrillSize 在批次裡是 unknown option",
            "sigrity::do pdcReport -voltageDistributionPlot -onePlotEachPowerGround -zoomFitObjects -imageResolution {large} -fileName {<x>_report.htm}   模擬後同一個 session；每個網路每層一張、各自的色階",
            "sigrity::update option -CoarseMesh {1} {!}   17.2 接受，但網格由 via、焊墊撐住時沒有作用（見 gotchas）",
        ],
        "gotchas": [
            "★ 17.2 附的 PowerDC 可以批次跑、不用人操作：`PowerDC.exe -"
            "b -tcl \"<script.tcl>\"`。只開板、列網路的腳本 7 秒結束、exit"
            " 0，沒有要人點的對話框（需要對應的 PowerDC 授權）；真的跑模擬的腳本會在第 4 秒左右閃一個主視窗（"
            "`PowerDC - 未命名 - [board.spd Layer View]`），結束"
            "時自己關掉，所以要有互動桌面（沒有在無桌面的服務或 CI 上試過）。`.brd` 直接 "
            "attach，PowerDC 自己轉檔，不必先產生 .spd。工作目錄會多出 `<boa"
            "rd>.spdif.log`（轉檔設定）與 `<board>_<pid>.err`；每一"
            "行 Tcl 和查詢結果記在 `PowerDC_<pid>.log`，沒跑模擬時留在工作目"
            "錄，跑了模擬則移到 `<ws>_Result_Files_*/<ws>.log`。17."
            "2 安裝裡沒有 Sigrity Tcl 參考手冊，`share/library/script/*.tcl` 有範例可參考；"
            "各條的實測程度以各自的標記為準。（PowerDC 17.2 batch"
            " 實測，2026-12-03）",
            "★ 沒接到 VRM 的 sink 會被判 Pass：sink 的 `ActualVolt"
            "age` 與 `Margin` 是 `1.#INF00e+000`，`PassOrFai"
            "l` 卻是 `P`，整份結果也是 `Pass`。自己讀結果 XML，電壓不是有限值就判失"
            "敗。這是 MSVC 的寫法，Python 的 `float()` 讀不了，要先換成 `i"
            "nf`；同一份檔案裡還有 `-1.#IND00e+000`（NaN），要換成 `nan`"
            "。（PowerDC 17.2 batch 實測，2026-12-03）",
            "Tcl 的 helper 不要取名 `try`。PowerDC 內嵌 Tcl 8.6.6"
            "，載入 package 時會用內建的 `try ... on error ... tra"
            "p {POSIX EACCES}`；自己的 `proc try` 蓋掉它之後，每個 si"
            "grity 指令都失敗，log 一直出現 `invalid command name \""
            "on\"`、`invalid command name \"trap\"`。（PowerDC "
            "17.2 batch 實測，2026-12-03）",
            "網路分類：板上沒有 VOLTAGE 屬性時，`sigrity::query -net -"
            "option {type(power)}` 只認得部分電源（這次只有兩個 VDD 開頭的"
            "網路，看起來是靠名字分類），3V3、VIN、VBUS、VBAT 都沒被當成電源，GND "
            "有。用 `sigrity::move net {PowerNets} ...`／`{Gr"
            "oundNets}` 自己指定，並用 `sigrity::update net sele"
            "cted 0 -all` 再 `selected 1 {...}` 只留要分析的網路。（"
            "PowerDC 17.2 batch 實測；靠名字分類是推論，2026-12-03）",
            "★ 用 Tcl 建的串聯 0R 沒有模型，電流穿不過去。兩個電源網路之間的 0R 跳線："
            "`sigrity::add pdcResist -auto` 的 `-net` 是一對「"
            "電源網路，地網路」（給 `-net {3V3,VDD}` 會報 `Can not fin"
            "d component R5 with the net pair`）；`-manual`"
            " 的名稱一定要 `RESI` 開頭，`-resistance` 不支援；兩端用 `{Po"
            "sitive Pin}`／`{Negative Pin}` 接得上（`Pin1`／`Pi"
            "n2` 不行），但元件 `Model=\"Not Set\"`，模擬時仍是斷的。串在路徑上的"
            "二極體、MOSFET 沒有試，這次一開始就在零件處拆段。（PowerDC 17.2 ba"
            "tch 實測，只試過 0R，2026-12-03）",
            "★ 在零件處拆成兩次模擬再相加。A：上游網路＋GND，VRM 在電源，零件上游腳放一個帶"
            "全部負載電流的手動 sink，負端接負載端的地腳，所以上游的銅和負載回電源的地都算在 A"
            "。B：下游網路＋GND，VRM 正端在零件下游腳、負端接同一支地腳，電壓等於 A 量到的"
            "值減零件壓降（I×R、二極體 VF、I×Rds），sink 在負載。B 的參考點和 si"
            "nk 的地是同一點，地的壓降不會算兩次（B 的 GND 會是 0.00000 V）。零件"
            "壓降不是銅，另外列。（PowerDC 17.2 batch 實測，2026-12-03）",
            "★ `-AutoSaveSimulationResult {0}` 時，`sigrity"
            "::save pdcResults {x.xml} {!}` 什麼都不寫：回 rc=0，"
            "log 也寫 `Simulation succeed`，檔案就是不存在。設成 `{1}`"
            " 才寫得出來。每次模擬另外會建 `<ws>_Result_Files_<MMDDYY_h"
            "hmmss>/`，AutoSave 開著時裡面有 `<ws>_SimulationRes"
            "ult.xml`。（PowerDC 17.2 batch 實測，2026-12-03）",
            "VRM／sink 的寫法：手動元件用 `-manual -name` 建，再用 `sig"
            "rity::link pdcElem` 接腳，`-Node` 填腳號（`{2}`、`{A"
            "4}`）。`-auto -net {電源,GND} -ckt {零件}` 會接上該零件在"
            "這兩個網路的所有腳，包含 EPAD；接頭的 USB-C 連外殼腳也一起當作地。名稱自動是"
            " `VRM_<零件>_<電源>_<地>`、`SINK_<零件>_<電源>_<地>`。容差"
            "寫 `{5,%}` 會被接受，結果 XML 寫成 `UpperTolerance_Per"
            "centage=\"5.000000e+000\"`。手動 sink 的正負端可以接在不同零"
            "件上。（PowerDC 17.2 batch 實測，2026-12-03）",
            "讀結果：`<PowerDCSimulationResult>` 裡每個 `<SINK>`"
            " 有 `NominalVoltage`、`ActualVoltage`、`Margin`"
            "、`PassOrFail`。sink 的 `ActualVoltage` 是電源腳減地腳"
            "；`<MapNode ActualVoltage=...>` 是各節點對 VRM 負端的"
            "電位（這只在單一 VRM 的跑法成立，幾個 VRM 共用地網路時見後面「全域參考點」那條），"
            "看單腳電壓要自己減掉地腳。這次多腳的 sink（`PFMode=\"2\"`）`Act"
            "ualVoltage` 等於最差那支腳。`<VRM>` 有 `ActualCurrent"
            "`，可以核對總電流。（PowerDC 17.2 batch 實測，2026-12-03）",
            "`<ws>_OverlappedVia.txt` 列的「via」包含通孔零件腳：用兩支重"
            "疊通孔腳做的 L 形槽孔，會被報成兩組 GND via 在上下層重疊。用 `sigrit"
            "y::save {x.spd} {!}` 存出轉好的檔，查 `ViaNNN::<net>"
            " UpperNode = ... PadStack = ...` 那一行，就知道是哪支腳"
            "。（PowerDC 17.2 batch 實測，2026-12-03）",
            "轉檔器的預設：銅厚取自 .brd 疊構（這次 29.972 µm），銅的導電率是 20 "
            "°C 的 5.959e7 S/m；`.PadStackDef` 只有鑽孔半徑，沒有電鍍厚"
            "度，等於把 via 當成實心銅柱。10 mil 孔、1.49 mm 的銅到銅厚度：實心約"
            " 0.49 mΩ，20 µm 電鍍的空心約 1.70 mΩ。板溫影響：銅電阻每 °C 約"
            " +0.393%，60 °C 時多約 16%。這兩項要自己加在敏感度裡。（PowerDC"
            " 17.2 batch 實測；電阻與溫度的換算是設計分析，2026-12-03）",
            "核對數字的做法：從走線清單只算走線（不含鋪銅，1.18 mil 銅約 0.56 mΩ/s"
            "q，via 另加），得到每段的上限；PowerDC 的值要在上限以下；這塊板輸入側有鋪銅"
            "並聯的各段是上限的 24～64%，只有一條走線、沒有鋪銅的那段接近上限。這塊板另外用走線"
            "清單自己搭電阻網路重算最長的一段，跟 PowerDC 只差約 3%，各腳的好壞排序也一樣"
            "。（PowerDC 17.2 batch 實測，獨立重算是審查，2026-12-03）",
            "負載假設會改變答案：`Equal Current` 把 sink 電流平均分到每支電源腳"
            "；若某幾支腳實際吃大部分電流（例如 RF 功率放大器（PA）的供電腳），另跑一次把電流全"
            "放在最差那支腳，這次多了約 10%。轉換器的輸入電流用 `Iin = Vout × Io"
            "ut / (η × Vin)`，Vin 要用模擬出來的實際值迭代，或直接用轉換器的電感電"
            "流上限當最壞值。（PowerDC 17.2 batch 實測，電流估算是設計分析，202"
            "6-12-03）",
            "這塊 2 層板的結果可當作數量級參考（判定 ±5%）：3.3 V 到主晶片 0.5 A，"
            "最差腳壓降 93.6 mV（2.84%），其中 3V3 的銅與地回流 11 mV、0R "
            "跳線（以 50 mΩ 計）25 mV、主晶片那段 10 mil 單線加 6 顆 via "
            "57.5 mV；輸入側 USB 5 V、電池 3.0／1.5／1.0 V，銅壓降 5.6"
            "～18.8 mV。最緊的是一條 10 mil 單線餵整顆晶片，不是底層地。（PowerD"
            "C 17.2 batch 實測，2026-12-03）",
            "Allegro 內建的 PDN Analysis（Analyze > PDN Analy"
            "sis，選單對到指令 `pdns pi`；範例 journal 裡按 Analyze 記"
            "成 `pdns display voltage -staticirdrop -force"
            " <net>`）要先在 GUI 設 VOLTAGE 屬性、source 與 sink；能"
            "不能 `-nograph` 跑沒試過。要批次、不用人操作、要機器讀得懂的 Pass/Fa"
            "il，用 PowerDC 批次。（17.2 選單檔與範例 journal，推論，2026"
            "-12-03）",
            "★ 網路多的板子，`sigrity::update net selected 0 -all` 本身就要好幾分鐘："
            "17.2 大約每條網路 0.27 秒，網路多時這一步就佔了整次執行的"
            "大半。解法是讓 PowerDC 根本不轉其他網路：先在板子的工作副本上，用 headless Allegro 只給要模擬的"
            "電源與地加 VOLTAGE 屬性（其他網路的 VOLTAGE 拿掉）另存新檔，Tcl 在 attach 之前下 "
            "`sigrity::spdif_option OnlyVoltageNets {1} {!}`。這樣 attach 與取消選取都快很多，"
            "整次執行也明顯縮短；VRM 電流與各腳的電壓和整塊板轉檔完全相同"
            "（差 0 V）。`spdif_option` 的其他選項（`UseVoltageToClassifyNet`、`CropArea` 等）"
            "沒有試。（PowerDC 17.2 batch 實測，2026-12-04）",
            "★ `sigrity::spdif_option` 會寫進使用者的登錄檔，不在 HOME 底下："
            "`HKCU\\Software\\Cadence Design Systems, Inc.\\SpeedXP Suite 17.2\\PowerDC\\"
            "Translator Settings` 的 `Translate only voltage nets`（DWORD）。批次跑完它還是 1，"
            "使用者下次在 GUI 開板就只轉有 VOLTAGE 的網路。批次前把整個機碼的值記下來，PowerDC 結束後"
            "（逾時被砍也一樣）逐一寫回；Tcl 裡也要明寫 `{0}` 或 `{1}`，不寫的話轉檔器沿用使用者上次在 GUI "
            "的選擇。`update option -AutoSave...` 不在登錄檔，寫在工作區旁的 `<ws>_Options.xml`。"
            "（PowerDC 17.2 batch 實測，2026-12-04）",
            "★ PowerDC 17.2 只在轉檔時把轉檔設定寫進前面那條的 `Translator Settings` 機碼。下 `sigrity::spdif_option` 再 attach "
            "板子的那次執行，PowerDC 還在跑時值就寫進去了（每 0.5 秒監看，執行中看到 `Translate only voltage nets` 0→1、"
            "`Plating Thickness` 0→2.54e-005）；只寫一個檔就 `sigrity::exit -nosave` 的試跑"
            "（確認 PowerDC 起得來用的那種），前後一個值都沒動。另一個也有 `Translate only voltage nets` 這個值的 "
            "`Translators\\BRD/MCM/SIP Extractor\\Settings` 機碼，轉檔時沒有被動到。機碼在、裡面卻沒有值時，一次轉檔就寫出全部 "
            "26 個值，型別混合：16 個開關是 DWORD；`Translate power layer to`、`Trace Length Limit`、`Arc Length`、"
            "`Plating Thickness`、`Via Shape Clearance`、`Via Hole`、`Shape Area Limit`、`MinShapeDim`、`Custom Partial Ckt Name`、"
            "`Crop Area` 這 10 個是 REG_SZ，數值也存成字串（例如 `Arc Length` = `0.0002`、`MinShapeDim` = `1e-005`）。"
            "所以快照要連型別一起記（`RegistryKey.GetValueKind`），只記字串的快照還原時會把 DWORD 寫成 REG_SZ；不知道某個值是什麼"
            "型別時，讓 PowerDC 對空機碼轉一次檔，它會自己寫出來。從 MSIX 封裝的桌面程式（例如 Claude 桌面版）啟動時，讀寫的是 HKCU 的私有副本"
            "（直接開的程式看到的是另一份）。"
            "（PowerDC 17.2 batch 實測，2026-12-10；只記字串的快照會把 DWORD 還原成 REG_SZ 是推論）",
            "★ `sigrity::spdif_option PlatingThickness {x} {!}` 的單位是 mm，轉檔紀錄 `<board>.spdif.log` 卻印成 mil："
            "給 `{1}`（本意 1 mil），紀錄寫 `Plating thickness: 39.370079 mil`，正好 1 mm。via 全被當成實心，結果和沒設"
            "完全相同，看數字發現不了；1 mil 要寫 `{0.0254}`。預設是 0，也就是 via 當實心銅柱，這時紀錄沒有 `Plating thickness` "
            "那一行。紀錄的 `Settings :` 區塊另有 `Not Metal Layer As Plating Thickness`、`Not Drill_Slot symbol plating`"
            "，跑完讀這幾行核對（開了的寫法沒看過，推論是少了 `Not`）。這三個設定也在前面那條的登錄檔機碼裡："
            "`Plating Thickness`（REG_SZ）、`Metal layer as plating thickness`、"
            "`Calculate via plating using \"Drill/Slot symbol\" values`（DWORD），批次前記下、結束後要一起寫回；"
            "最後一個在批次裡設不了（見下一條）；改登錄檔能不能代替這個設定，還沒有測試。"
            "比過的結果，1 mil 電鍍的 via 損耗是實心的數倍。"
            "（PowerDC 17.2 batch 實測，2026-12-09；1 mm 算起來和實心一樣，推論是比 via 的半徑還厚）",
            "`sigrity::spdif_option PlatingThicknessFromDrillSize {0} {!}` 在批次裡不能用，回 "
            "`wrong # args: should be \"sigrity::spdif_option PlatingThicknessFromDrillSize unknown option\"`；"
            "同一批的 "
            "`MetalLayerAsPlatingThickness {0}` 正常。要確定沒有依鑽孔符號算電鍍，只能看轉檔紀錄的 "
            "`Not Drill_Slot symbol plating`。（PowerDC 17.2 batch 實測，2026-12-09）",
            "結果 XML 的 `<PowerLoss>` 是銅損（I²R），單位 W（同一次的 `_result.xls` 工作表 `LayoutPowerLossResults` 標 "
            "`PowerLoss(W)`）。`<SystemPowerLoss Name=\"Layout\">` 是這次模擬網路的合計；`<ByStructure>` 分 Via、Trace、Plane、"
            "WireBond、Lead；`<ByLayer>` 的名稱前面帶層的類型（`Signal$TOP`、`Plane$<層名>`）；`<ByNet>` 用 PowerDC 的網路名稱"
            "（`.` 換成 `_`），各網路加起來等於合計。`ByNet` 的順序每次執行都不同，同一塊板跑三次三種順序，要自己排。"
            "結果檔其他地方有 `1.#INF00e+000` 與 `-1.#IND00e+000`（見前面沒接到 VRM 的 sink 那條），讀這一段也照同樣方式換。"
            "（PowerDC 17.2 batch 實測，2026-12-09，兩塊板；`<PowerLoss>` 裡的 INF 沒有實際看到）",
            "`.err` 短路警告的座標單位是 mm，板子是 mils 也一樣，寫成 `(<x>mm, <y>mm)`。換成 mil 後和 Allegro "
            "從同一塊板讀出的那個 via 座標完全相同，原點也一樣。檔名帶 PowerDC 的行程編號（`<board>_<pid>.err`），"
            "同一個資料夾重跑時要挑這次的（行程編號或修改時間）。（PowerDC 17.2 batch 實測，2026-12-09，一塊板、一處比對；"
            "重跑會留下好幾份，這一點是依檔名推的）",
            "給 VOLTAGE 的 SKILL：`axlDBAddProp(net list(\"VOLTAGE\" \"0.95\"))`、"
            "`axlDBDeleteProp(net \"VOLTAGE\")`，再 `axlSaveDesign(?design \"<新檔>\" ?mode "
            "\"nocheck\" ?noConfirm t)`。17.2 的 `allegro.exe -nograph -product "
            "PCB_librarian_expert`（不加 `-readonly`）開 .brd 可以存檔，存出的仍是 17.2 格式"
            "（檔頭 0x00140400）。（Allegro 17.2 -nograph 實測，2026-12-04）",
            "一個 VRM 可以跨好幾個零件：`link pdcElem {VRM} {Positive Pin} {-Circuit {<零件>} "
            "-Node {<腳>}} -LinkCktNode {!}` 一支腳下一次，正端接幾個零件上的數十支腳、負端接上百支地腳，"
            "每一次都 rc=0，結果 `<VRM ActualCurrent>` 等於 sink 電流總和。sense 腳（`Positive "
            "Sense Pin`）沒有接，結果 XML 照樣列出空的 sense 腳，`SenseLineCompensation` 是 "
            "`1.#INF00e+000`（不是錯誤，判定時只看腳的電壓）。（PowerDC 17.2 batch 實測，2026-12-04）",
            "`update option -AutoSaveExcelResult {1}` 會在 `save pdcResults {x.xml}` 旁另寫同名的 `x.xls`（`<ws>_Result_Files_*/` 裡也有一份）：其實是 "
            "SpreadsheetML（XML），不是二進位 xls。工作表有 VRMResults、SINKResults、SINKPinResults"
            "（每顆球的電流、座標、對 VRM 的壓降）、ZeroCurrentViaTrace、LayoutPowerLossResults。"
            "每支腳的電流只有 sink 端；VRM 端只有總電流。`Equal Current` 模型下每顆球電流都一樣，"
            "這張表只在換成別的負載模型時才有資訊。（PowerDC 17.2 batch 實測，2026-12-04）",
            "★ 同一塊板、同一份輸入重跑，`pdc_result.xml` 每次都不一樣，比對兩次結果要比電壓，不要比整份檔案。"
            "同一塊板跑了 10 次（2026-12-07～09，Allegro 用 librarian 與 `-designer` 的都有；標記的網路都相同；"
            "10 份 Tcl 腳本除了路徑都相同，只有一份少了最後產生報告那一行，"
            "那一行排在存 `pdc_result.xml` 之後）："
            "所有 `ActualVoltage`（MapNode 與 SINK）的值與順序 10 次完全相同；"
            "`ZeroCurrentViaTrace` 底下的 `ViaTrace` 卻每次都換一批，筆數每次不同，10 次都有的只占一小部分；"
            "`PowerLoss` 底下 `ByNet` 的名稱與數值相同，順序每次不同；"
            "根元素的 `DateOfCreated` 與檔案大小也不同。所以 `PowerLoss` 要照 `Name` 對，"
            "XML 裡的 `ZeroCurrentViaTrace` 清單不能拿來當判斷依據；xls 裡的同名工作表沒有比過。"
            "電壓逐位相同不是保證，網格也不一定相同：同一塊板改成 1 mil 電鍍之後，用同一個 .brd 又跑了 4 次，"
            "Tcl 腳本、`<ws>_Options.xml` 與轉檔紀錄只差路徑與日期。其中一次的 FEM 節點多 1 個"
            "（結果資料夾 `<ws>_ResourceProfile.log` 各層的 `[FEM Node Count]`），所有電壓值卻和另外兩次逐位相同；"
            "剩下那次網格和那兩次一樣，卻有幾個 `MapNode` 差最後一位（1e-11 V），全是電壓約 6e-5 V 的地節點，"
            "電源節點、sink 的 `ActualVoltage` 與 `ByNet` 都相同。"
            "差別看不出和啟動方式有關，原因沒查到。"
            "比對時地節點也要用絕對門檻（見後面比較兩次模擬結果那條）。"
            "（PowerDC 17.2 batch 實測，2026-12-09 比對 10 份結果；改電鍍後的 4 次是 2026-12-15～16 執行、2026-12-16 比對）",
            "`do pdcReport ... -onePlotEachPowerGround` 對地網路每一層各出一張圖：層數多的板子，光地網路就有很多張，"
            "平面層的圖檔每張都不小，報告這一步要一分鐘左右。關掉 IE 腳本錯誤對話方塊之後，還會短暫出現一個"
            "「儲存網頁」（#32770）對話方塊，它自己會關，PowerDC 照常 exit 0，不用處理。"
            "（PowerDC 17.2 batch 實測，"
            "2026-12-04）",
            "★ 轉檔會改網路名稱：PowerDC 17.2 的轉檔器（BRDExtractor 11.1.4）把名稱裡的每個「.」換成「_」，"
            "`.RAIL_A` 變 `_RAIL_A`、`A.NET_B` 變 `A_NET_B`；`/ [ ] # * + - ( )` 都保留。Tcl 一律要用轉檔後的名稱："
            "`update net selected 1 {.RAIL_A}` 回 rc=0 但什麼都沒選，`move net {PowerNets} {.RAIL_A}` 報 "
            "`The net {.RAIL_A} doesn't exist.`，`add pdcSink -auto -net {.RAIL_A,GND}` 報 `Can not find Net "
            ".RAIL_A`；模擬照跑，最後 `save pdcResults` 報 `Run a simulation firstly.`。"
            "核對方法：`sigrity::save {x.spd} {!}` 存出轉好的檔，讀 `.NetList` 段（實測時"
            "含「.」的網路全都這樣改名，沒有例外；存 .spd 可能要好幾分鐘）。（PowerDC 17.2 batch 實測，2026-12-04）",
            "★ 報告的 IE「指令碼錯誤」對話方塊會讓 `-b` 卡住。開了 `-AutoSaveSignOffReport {1}`，"
            "或腳本裡呼叫 `sigrity::do pdcReport` 的批次，有的跑完模擬就停住，一直等人處理。"
            "PowerDC 用內嵌的 IE 產生報告 HTML，範本 `share/library/template/PowerDC/Cadence_PowerDC.js` 第 6515 行出錯"
            "（「無法取得未定義或 Null 參考的屬性 'length'」），跳出 class 為 `Internet Explorer_TridentDlgFrame` 的對話方塊，"
            "問要不要繼續執行指令碼，等人按。它是行程裡主視窗以外的另一個視窗，只看主視窗標題看不出原因。"
            "批次工具要在自己啟動的行程裡找到這個對話方塊並關掉（等於按「否」，那一頁的指令碼不再執行），"
            "批次就會接著跑，報告與圖照樣寫出；不要碰使用者開的視窗。2026-12-03 只有部分寫報告的執行卡住，2026-12-04 之後每次出圖的執行都遇到。（PowerDC 17.2 batch 實測，2026-12-03；"
            "2026-12-04 之後每次出圖的執行都再遇到）",
            "★ 預設的簽核圖看不出壓降。`-AutoSaveSignOffReport {1}` 的電壓圖色階固定是 0 到 VRM 電壓，"
            "3.3 V 的網路上 58 mV 的壓降是一整片同色；只開 `-AutoSavePlotResult {1} -SaveVoltagePlot {1}`、"
            "不開簽核報告，結果資料夾裡一張圖都沒有。要看得出壓降，在模擬之後、同一個 session 裡下 "
            "`sigrity::do pdcReport -voltageDistributionPlot -onePlotEachPowerGround -zoomFitObjects "
            "-imageResolution {large} -fileName {<x>_report.htm}`：每個電源網路、地網路各出一張、每層一張"
            "（2945×1643 像素），色階是該網路在該層的最低到最高電壓，並縮放到物件。`-voltageDistributionPlot` 還可以帶 "
            "`{-max {v} -min {v} -cutoffMax {v} -cutoffMin {v}}`（沒有試過）；"
            "17.2 的範例 `compare_sense_results.tcl` 只示範不帶選項的 `sigrity::do pdcReport`。這一步也會跳 IE "
            "指令碼錯誤的對話方塊，見上一條。（PowerDC 17.2 batch 實測，2026-12-03）",
            "`-AutoExportDist2Txt {1}` 的文字匯出會漏掉細走線。它寫出 `<tag>_Distribution_Text_Files/Voltage_Signal$<LAYER>.txt`："
            "`Geometry: (nx,ny)`（這次是 313×200）、`Dimension: (x0,y0,x1,y1)`（單位是公尺），接著是 nx×ny 個值，"
            "第一列是板子上緣，沒有銅的格子寫 `NULL`。一格約 7 mil，10 mil 的走線常落在格點之間：一條約 10 mil 寬的長電源線"
            "一個格子都沒有，用這份資料重畫的壓降圖會缺掉最重要的一段。鋪銅的值可以讀，核對過兩支腳位置的值"
            "（3.206414、3.211843 V）對得上 PowerDC 的腳位電壓（3.20640、3.21184 V）；要畫圖用 `pdcReport`，見上面那條。"
            "（PowerDC 17.2 batch 實測，2026-12-03）",
            "★ 出圖時間隨電源條數增加，可以遠超過求解。`pdcReport` 對每條電源網路與地網路的每一層各畫一張圖，"
            "單條電源約 1 分鐘；電源多的板子，出圖時間可以是模擬的好幾倍。"
            "模擬之後看起來卡住的執行，常常只是還在出圖。數圖的張數時，只數檔名以 "
            "`<網路>_<tag>_Voltage` 開頭的圖（`<網路>_<tag>_Voltage__Signal_<層>.png`，地網路是 `GndNet_<tag>_...`）："
            "報告資料夾 `<tag>_report.files` 裡還有網頁自己用的 `logo.PNG`、`open.png`、`close.png`，數所有 `*.png` 會多 3 張。"
            "（PowerDC 17.2 batch 實測，2026-12-04；數圖的修正 2026-12-07）",
            "★ PowerDC 求解時什麼進度都不寫，只有 `<ws>_ResourceProfile.log` 會在每個階段結束時補一段。"
            "求解時間長時，`pdc.log` 一直停在 `sigrity::begin simulation`、跑完才補 `Simulation succeed`，"
            "PowerDC 視窗的進度條一直停在 60/100，Output 窗格是自繪控制項、讀不出文字；stdout 大概也沒有東西"
            "（PowerDC.exe 是 GUI 程式，沒有確認）。要知道跑到哪一段，讀這一輪結果資料夾 "
            "`<ws>_Result_Files_<MMDDYY_hhmmss>/` 裡的 `<ws>_ResourceProfile.log`：每段結束才附加，區塊有 `[Initialization]`、"
            "`[Geometry Processing]`、`[Mesh Generation]`（底下每層一組 `[FEM Node Count]`）、`[Arrange FEM Information]`、"
            "`[Voltage Drop Analysis]`、`[Total Simulation Time]`，後面是後處理與損耗計算（`[Post-processing Time]`、"
            "`[Calculate Power Loss]`），記憶體寫成 `[Peak Memory] <數字>K` 這種數字加 K。"
            "`[Voltage Drop Analysis]` 要等求解完才出現，整段求解期間檔案完全不變；網格那一段要看到下一段開頭才算寫完整，"
            "最後一段也可能只寫了一半，解析要容許。求解期間能做的只有心跳：讀行程樹的 CPU 時間與工作集，證明還在算"
            "（那一次 CPU 時間持續增加、工作集也一路長大）；沒有百分比，也估不出剩餘時間。"
            "上一輪留在同一個輸出資料夾的結果資料夾不要讀。"
            "（PowerDC 17.2 batch 實測，2026-12-07；stdout 沒有東西是推論；解析器拿真實的檔案在每個位元組截斷重播過，審查，2026-12-07）",
            "目錄列表上的檔案大小可能是舊的。PowerDC 還開著、腳本自己寫的記錄檔（這裡叫 `pdc_out.txt`，Tcl 每一步寫完就 flush）"
            "在目錄列表（PowerShell `Get-ChildItem`）上顯示 0 位元組，實際上已經有數百 KB。寫入端還握著檔案時，目錄項目裡記的大小不會跟著更新"
            "（看起來是 NTFS 延後更新目錄項目，這是已知行為，這裡只量到現象），所以靠列目錄看大小的輪詢會漏掉成長，"
            "靠 FileSystemWatcher 抓成長多半也漏（沒有實際試）。要看真實大小，直接開檔：用 `FileShare.ReadWrite | FileShare.Delete` "
            "開啟，從開啟的串流讀 `Length` 與內容，每次輪詢讀完就關，不要一直握著。實測不會擋到 PowerDC 寫檔。"
            "進度怎麼讀見上一條。（PowerDC 17.2 batch 實測，2026-12-07；FileSystemWatcher 的行為是推論）",
            "★ 同一個 Windows 帳號同一時間只該跑一個 PowerDC。轉檔設定（前面登錄檔那條的 `sigrity::spdif_option`）放在 HKCU，"
            "是帳號層級的設定，同帳號的所有 PowerDC 共用：批次開跑時使用者的 PowerDC GUI 還開著，或另一個批次 PowerDC 還在跑，"
            "批次改設定與還原時就會跟它搶同一份設定。（PowerDC 17.2 batch 實測，2026-12-04）",
            "工作路徑與網路名稱裡的特殊字元會弄壞 PowerDC 的 Tcl 腳本，要在開跑前擋掉。腳本把輸出資料夾寫在 `set dir {...}` 裡，"
            "網路名與零件名也放在大括號之間。Tcl 的大括號字串遇到不成對的大括號、或最後一個字是反斜線（會把收尾的 `}` 跳脫掉），"
            "就收不了尾；其他情形 Tcl 照字面保留，但名稱還要經過第二層 Tcl 剖析（每一步外層的 `{...}` 再 `eval`），"
            "`{-Circuit {...} -Node {...}}` 這類選項字串還要給 PowerDC 自己拆，這些都沒有試過，所以保守起見，"
            "含大括號或反斜線的名稱一律不放。網路名含逗號則確定放不進（`-net {電源,地}` 靠逗號分隔一對網路）。"
            "路徑裡的反斜線會先換成 `/` 才寫進 `set dir`，所以路徑只要擋大括號。"
            "中文路徑在 Allegro 與 PowerDC 上都沒有實際跑過，以下是推論。假設產生的 `.scr` 與 Tcl 都存成無 BOM 的 UTF-8，"
            "路徑直接寫在裡面。Allegro 這邊，SKILL 的檔案 I/O 用 ANSI 字碼頁解讀路徑，收到 UTF-8 位元組就開不了檔（env 主題的 GUI 實測），"
            "`-s` 讀進來的 `.scr` 應該也一樣；PowerDC 這邊，Tcl 8.6 預設用系統字碼頁（繁中 Windows 是 CP950）讀腳本，"
            "`set dir` 的路徑會變亂碼，這是假設 PowerDC 照 Tcl 的預設方式讀檔。改用 ANSI 字碼頁寫檔也許收得了中文路徑，"
            "但 SKILL 遇到第二個位元組是 0x5C 的字仍會出錯（見 env 主題），也沒有試過，所以只收 ASCII。"
            "做法：輸出資料夾只用可見的 ASCII 字元、不含大括號，違反時在建任何東西之前就拒絕，或改放到 ASCII 的備用資料夾；"
            "網路名含逗號、大括號、反斜線的，以及零件名、腳名含大括號、反斜線的，都略過不模擬。"
            "（PowerDC 17.2 batch，推論：依 Tcl 語法、指令格式與 env 主題，中文路徑在 Allegro 與 PowerDC 上都沒有量過，2026-12-04）",
            "改名之後兩條網路可能撞名。轉檔器把名稱裡的「.」換成「_」（見上面轉檔改名那條），板上同時有 `.RAIL_A` 與 `_RAIL_A` 時，"
            "換完是兩條同名的網路，Tcl 只能用名稱指定，分不出是哪一條。模擬前先把每條要用的網路名換成 PowerDC 的拼法，"
            "檢查換完之後有沒有和板上另一條網路同名，撞名的兩條都不要模擬。（改名規則為 PowerDC 17.2 batch 實測；"
            "撞名的後果是推論，沒有真的做出來看，2026-12-04）",
            "實際用過、確認能批次跑的 PowerDC 只有 17.2 附的那支，只確認過它能讀 17.2 格式的板子。25.1 的安裝裡沒有 PowerDC；"
            "17.4 的安裝在 `tools/_allegroSigrity_private/tools/bin` 底下有一支 `PowerDC.exe`（檔案版本 18.1.4），"
            "沒有試過能不能批次跑、讀不讀得了 17.4 的板。17.4 格式的 `.brd` 要先用 "
            "headless 17.4 降成 17.2 再交給 PowerDC（做法見 downrev 主題與 docs/headless.md 第 12 節）；17.4 S024 打不開的 "
            "17.4 檔（檔頭 0x141402、0x141405、0x141502）也送不進來；23.1 以上存的板子沒有現成的路，要先在較新的 Allegro 降版。"
            "批次工具應先讀檔頭的版本值（對照見 downrev 主題），認不得就停下來、講清楚要先降成哪一版，不要硬送。PowerDC 直接開 17.4 "
            "格式的板會怎樣沒有量過，17.4 附的那支也沒有試，所以只走降版這條路。"
            "（推論：依安裝資料夾與工具的檢查，2026-12-04、2026-12-07）",
            "★ PowerDC 對有短路的版面照樣模擬，不報錯也不停，短路只能從 `<board>_<pid>.err` 與結果裡的數值看出來。版面檢查只寫警告，"
            "格式是 `WARNING [Short Circuit]: … shorts the following nets, <A> and <B>`，中間依短路的物件而不同：節點是 "
            "`<節點>::<網路> (x, y) on layer <層>`，走線碰到 via 是 `<走線>::<網路> on layer <層> overlaps with via <via>::<網路>`；"
            "設定與求解照常過，結果也照常輸出，只是數值不對：一個電源對地短路的案例，VRM 的 `ActualCurrent` 是負載電流的幾十倍，sink 的電壓也幾乎掉到 0。"
            "只轉帶 VOLTAGE 屬性的網路時（`OnlyVoltageNets`），經過沒載入的訊號線或地的短路在模擬裡看不到，結果看起來沒事。"
            "做法：解析 `.err` 裡的 `[Short Circuit]`，並拿 VRM 的 `ActualCurrent` 跟負載電流比，對不上就當成短路或斷路；"
            "再用 `report.exe -v drc_shorts` 交叉檢查，它也抓得到經過沒載入的訊號網路的橋接（見 report 主題）。"
            "（PowerDC 17.2 batch 實測，2026-12-04；經沒載入網路的短路在模擬裡看不到，是依只轉 VOLTAGE 網路的做法推論）",
            "★ 同一次模擬裡所有節點電壓共用一個全域參考點，不是各自 VRM 的負端。幾條電源接在同一個地網路時，別條電源的回流電流會把"
            "這個 VRM 的負端腳抬到 0 V 以上，共用地上的壓差是 mV 等級；所以 `<MapNode ActualVoltage=...>` 是「對 VRM 負端」的說法，"
            "只在單一 VRM 的跑法成立。把每條電源的壓降拆成「標稱電壓減球電壓」，在這種板子上有幾條電源的電源側壓降算成負值，"
            "路徑電阻也跟著是負的。改成對 VRM 兩端腳的電壓來拆：`PowerSide = mean(VRM+ 腳) - mean(電源球)`、"
            "`GroundSide = mean(地球) - mean(VRM- 腳)`、`Source = 標稱 - (VRM+ - VRM-)`，Source 應該約為 0。"
            "電源側壓降除以電流是路徑電阻，只在這條網路只餵一個負載時成立（共用的銅上還有別的負載的電流）；"
            "負載用 `Equal Current` 時，它等於結果裡這條網路的損耗除以電流平方，可以當交叉檢查，那塊板實測在四位有效數字內相同"
            "（電流很小的電源差得多一些，原因見後面「直接供電的電源」與接在它後面的「ByNet ÷ I² 要留容差」兩條）。"
            "sink 的 `ActualVoltage` 是電源腳減地腳，參考點互相抵消，不受影響。（PowerDC 17.2 batch 實測，2026-12-07）",
            "sink 的電壓和逐顆球的電壓不完全一樣。多腳 sink 的 `ActualVoltage` 是「最低的電源腳減最高的地腳」，不是減地腳的平均。"
            "VRM 與 sink 底下各有一個 `<TopologyPlot>`，列出正端腳電壓的 `PositivePinVoltageMax`／`Avg`／`Min` 與負端的 "
            "`NegativePinVoltageMax`／`Avg`／`Min`；sink 的 `ActualVoltage` 就是 `PositivePinVoltageMin` 減 `NegativePinVoltageMax`。"
            "所以它比「球的電位減該負載地球的平均電位」低，差的正是地球最高與平均的差"
            "（差值隨板子與電源而不同）。判定用逐顆球（從 `MapNode` 算），PowerDC 的 sink 值另外當第二道下限，"
            "低於下限也算 FAIL，但最差腳仍指向實際的球。（PowerDC 17.2 batch 實測，2026-12-04；定義是 2026-12-16 讀幾塊板既有的結果 XML 核對，"
            "每個負載的 sink 都對得上，差在三個值的列印位數內）",
            "PowerDC 的 VRM 是理想電壓源，接在正端的每支腳都被設成同一個電壓（比負端高出設定的電壓）；結果 XML 裡每個 VRM 正端各腳的電壓逐位相同，"
            "負端各腳也是，正減負等於設定電壓（差在列印位數內）。所以只斷一部分的情形在模擬裡看不出來：一條電源只有部分 "
            "VRM 腳接上銅，或串聯零件靠負載的那一腳沒落在電源銅皮上，模擬照樣乾淨地跑完。VRM 也沒有 remote sense（sense 腳不接，"
            "見前面），結果偏保守，因為實際有 remote sense 的電源會補償一部分壓降；報告要寫明這是理想 VRM 的假設。部分斷路另外查："
            "用 `report.exe -v ucn` 或 `net->branches` 看這條網路的銅分成幾塊、哪些腳在另一塊。（看不出部分斷路是推論：依理想 VRM 的行為推得，"
            "沒有單獨做斷腳的實驗，2026-12-04；各腳電壓相同是 2026-12-16 讀幾塊板既有的結果 XML 實測）",
            "用桌面 UI 自動化操作或擷取 PowerDC 時，它的視窗必須看得見；批次跑時只在模擬那段閃一下主視窗（見上面的用法），結果圖改用 `pdcReport` 產生。（PowerDC 17.2 實測，2026-12-03）",
            "★ 記憶體不夠時，`sigrity::begin simulation` 照樣成功返回：Tcl 的 `catch` 拿到 rc=0，結果字串是空的。"
            "原因只寫在結果資料夾的 `<ws>_Result_Files_<MMDDYY_hhmmss>/<ws>.log`：`Out of memory!`、"
            "`Run this case on another machine with larger memory!`，再隔一行 Ending time 才寫 `Simulation failed`。之後的 "
            "`sigrity::save pdcResults` 在同一份 log 回 `Run a simulation firstly.`，`catch` 拿到 rc=1，結果字串也是空的，"
            "所以只看步驟回傳值，會以為是存檔失敗。19.0 這份 log 每行開頭是 `[yyyy/MM/dd-HH:mm:ss]--`，接續行沒有；"
            "17.2 沒有這個開頭，成功時寫 `Simulation succeed`。19.0 的主程式沒有在腳本資料夾留下 `PowerDC_<pid>.log`。"
            "判斷模擬成敗，要讀這份 log 裡最後一次 begin simulation 之後寫的是 succeed 還是 failed。"
            "大型板的網格峰值記憶體可能超過可用記憶體；看結果資料夾 `<ws>_ResourceProfile.log` 的 `[Peak Memory]`。"
            "（Sigrity 2019 的 PowerDC 19.0.0.10161 batch 實測，2026-12-15）",
            "`sigrity::update option -CoarseMesh {1}` 不一定讓網格變粗。17.2 接受這個選項：步驟 rc=0，"
            "`<ws>_Options.xml` 的 `CoarseMesh` 變成 true，log 也記了這行指令。但實測加不加這個選項，"
            "網格的節點數與記憶體峰值幾乎相同；"
            "`MaxMeshEdgeLength` 兩次相同；每一路饋線用 VRM 電壓減 sink 電壓再除以電流算出的電阻，"
            "到 0.0001 mΩ 都相同。網格若是密集的 via 和焊墊撐起來的（推論），"
            "最大邊長本來就不是限制，粗網格就省不了記憶體。"
            "這個選項的用途說明（給一般模擬記憶體不夠時用、結果較不準）不是實測所得；19.0 有沒有不同，沒有試。"
            "（PowerDC 17.2 batch 實測，2026-12-15）",
            "★ 在串聯零件處拆段之後，每一段饋線的銅電阻可以直接從結果 XML 算："
            "DCR =（這一段 VRM 的 `NominalVoltage` − 這一段 sink 的 `ActualVoltage`）÷ sink 的 `Current`。"
            "條件是 sink 的負端腳正好是這一段 VRM 的負端腳之一：sink 的 `ActualVoltage` 是電源腳減地腳，"
            "VRM 的各支負端腳又是同一個節點，所以地的壓降不在裡面。VRM 負端本身不一定是 0 V"
            "（全域參考點在別處，見前面「全域參考點」那條），所以不要拿 MapNode 的電壓去減標稱電壓，要用 sink 的 `ActualVoltage`。"
            "DCR 是線性的：拆段後每段只帶自己這顆 sink 的電流，地的壓降又抵消，"
            "所以和 sink 的電流設多少、別段怎麼分電流都無關（依線性推論，沒有改電流重跑）。"
            "這樣算出的每路 DCR 和另外獨立算出的值對得上；多數饋線略高一點，"
            "短饋線平均高得多一些，推論是 via 與焊墊的建模不同。（PowerDC 17.2 batch 實測，2026-12-15）",
            "★ 直接供電的電源（VRM 的腳直接接到負載、中間沒有串聯零件），電源側銅的 DCR 也能從同一次結果算，不必另外跑："
            "R =（VRM 正端腳的電壓 − 負載電源球 `MapNode` 電壓的平均）÷ sink 的 `Current`。"
            "`<VRM>` 元素本身沒有 `ActualVoltage` 屬性，電壓要讀它腳下的 `MapNode`（或 `<TopologyPlot>`）；"
            "正端各腳的電壓相同（見前面理想 VRM 那條），取哪一支都一樣。負載是 `Equal Current`、網路是線性的，"
            "所以這個值只和這條電源自己的電源側銅有關，和 sink 的電流設多少無關（依線性推論，沒有改電流重跑），"
            "也等於結果裡這條網路的 `<PowerLoss>` `ByNet` 除以電流平方（見前面全域參考點那條），可以拿來核對。"
            "一個網路餵好幾個負載時用電流加權：R = Σ(I_s × ΔV_s) ÷ I²，仍等於 ByNet ÷ I²；這只用合成資料測過，"
            "實測的板子都是一個網路一個負載。經串聯零件供電、已在零件處拆段的電源，主段的 VRM 在零件靠負載的那一腳，"
            "所以這個值只代表「零件 → 負載」這段；VRM 到球的完整路徑是饋線（並聯）＋零件＋主段。"
            "它不含地（見後面共用地那條），也不含板子以外的電阻。"
            "（PowerDC 17.2 batch 實測：讀幾塊板既有的結果 XML 算，和 ByNet ÷ I² 都對得上；"
            "2026-12-15 另跑兩次，算出的值逐位相同；多負載的加權只有合成資料）",
            "用 `ByNet` ÷ I² 核對上一條的值時要留容差，電流越小差越多。結果 XML 的數字一律印成 7 位有效數字"
            "（`d.dddddde±ddd`），1 V 以上的電壓一格是 1 µV，對 10 mA 的電源就是 0.1 mΩ。"
            "差距大多來自 VRM 正端：它印出來的是「標稱電壓＋負端電壓」四捨五入後的值，負端接近 0 V，反而印得很細。"
            "改用 `<VRM>` 的 `NominalVoltage` 加負端腳的電壓當正端電壓，電流最小的電源"
            "和 ByNet ÷ I² 的差明顯縮小；電流大得多的電源原本就很接近。"
            "所以 ByNet ÷ I² 只當交叉檢查，容差依電流訂，不要要求逐位相同。"
            "（PowerDC 17.2 batch 實測，讀既有結果 XML 重算，2026-12-16）",
            "★ 不要把拆段饋線的公式（標稱 − sink 的 `ActualVoltage`）÷ 電流套到負載的 sink 上。負載 sink 的負端是負載的地球，"
            "`ActualVoltage` 是最低電源腳減最高地腳（見前面 sink 電壓那條），共用地上的升壓也被算進去；"
            "饋線 sink 能這樣算，是因為它的負端就是 VRM 負端那個節點，地的部分剛好抵掉。"
            "共用地的板上這樣估會明顯偏高，電流越小的電源，地側升壓造成的偏高越多。"
            "電源側要用前面「直接供電的電源」那條的做法。（PowerDC 17.2 batch 實測，讀既有結果 XML，2026-12-16）",
            "全板共用一個地網路時，每條電源的地側或迴路 DCR 從一次模擬分不出來。地側壓降"
            "（負載地球電壓的平均 − 這條電源 VRM 負端腳的電壓）是所有電源的回流一起造成的，不是這條電源的性質："
            "同一個負載的各條電源共用同一組地球，地球的平均電位只有一個值；各 VRM 的負端接在地上不同位置，電壓分成幾群。"
            "同一群的電源即使電流相差很大，地側壓降實際上也一樣；"
            "拿它除以自己的電流沒有意義。真的要地側，得讓每一組「同一套負載地球＋同一套 VRM 負端腳」的電源各自單獨跑一次，"
            "數值還會受 VRM 負端的參考點怎麼取影響。（PowerDC 17.2 batch 實測，讀既有結果 XML，2026-12-16；"
            "分組模擬只估過工作量，沒有實跑）",
            "比較兩次模擬結果（例如佈局修改前後）時，「沒變」要用絕對門檻，對齊報告顯示的位數，不能用相對容差。"
            "同一塊板、同樣設定重跑，電壓通常逐位相同，偶爾有接近 0 V 的地節點差最後一位，"
            "網格也可能多一個節點而數值不變（見前面重跑 10 次那條）。"
            "網格差得多一些時最後幾位會動，例如前面 `-CoarseMesh {1}` 那條的兩次執行網格只差幾個節點，比對兩次的報告資料："
            "約一半的電源球壓降不同，最大差 0.0001 mV；各電源最差壓降、各饋線銅壓降差在 1e-6 mV；"
            "每層銅損占比的相對差最大約 0.009%。"
            "若用 1e-9 這種相對容差判斷，這些全會被當成「有變」；"
            "門檻取報告顯示的位數（例如 0.01 mV、0.01 mΩ）就不會誤報。"
            "兩次的電鍍設定也要相同，不然差異大多來自電鍍：一塊小板從實心 via 改成 1 mil 電鍍、其他輸入都沒變，"
            "直接供電的電源與經串聯零件的饋線，DCR 都會增加，"
            "增加多少看 via 在路徑上占多少。比對前先核對兩邊轉檔紀錄的 `Plating thickness`（見前面電鍍那條）。"
            "（PowerDC 17.2 batch 實測兩次執行的報告資料比對，2026-12-15；電鍍的影響是 2026-12-16 比對既有的結果 XML）",
        ],
    },
    "si": {
        "title": "SI：用 Sigrity SPEED2000 Trace Check 批次算走線阻抗（Tcl）",
        "release": "Sigrity SPEED2000 17.2（SPDGEN 17.2.12，隨 Allegro 17.2 S083 安裝）與 Allegro 17.2 S083 SKILL（各條標註）",
        "verified": "一塊 2 層 FR-4 板的 RF 50 Ω 單端與 USB 90 Ω 差動走線（2026-12-03），SPDLinks 與 SPDGEN 以 -b 批次執行；一般微帶段的結果和 Allegro 場解算器（BOTTOM 改成 PLANE）差 1% 以內，微帶線公式比它高 2.6～4.1%；各條標註實測程度與日期",
        "signatures": [
            "SPDLinks.exe -b -brd <board.brd>   約 4 秒，在 .brd 旁寫出同名 .spd 與 .LOG，沒有視窗",
            "SPDGEN.exe -b -tcl \"<script.tcl>\"   Trace Check 加報告約 30 秒，執行中會出現主視窗",
            "sigrity::open document {<x>.spd} {!}   一定要帶檔名；不帶會跳 Select New Workflow Mode",
            "sigrity::move net {PowerNets} {3V3} {VIN} {!}   電源網路要自己分類",
            "sigrity::update option -mode {TraceCheck} {!} / sigrity::update option -ercSimCheckMode {SimSkipVioCheck}",
            "sigrity::add DiffPair {D_N} {D_P} / sigrity::update net Polarity -auto {D_N} {D_P}",
            "sigrity::add netGroup -name {NG_D_P} -startLink {J1} -net1 {D_P} -endLink {U1} {!}   中間有串聯零件時加 -passive1 {R1} -net2 {...}",
            "sigrity::update net selected 0 -all {!} / sigrity::update net selected 1 {D_P} {!}",
            "sigrity::update option -isCoupline 1 -isImpedance 1 -coupline 0.02 -riseTime 50 -netsForTraceCheck ByNetGroup -isCoplanarTracesCheck 1 {!}",
            "sigrity::set ERCResult -ERCFolderName {} -FolderTimestamp 0 -FileTimestamp 0",
            "sigrity::set ERCResultFileOption -ImpSum 1 -ImpDetailed 1 -DiffImpSum 1 -DiffImpDetailed 1 -CplSum 1 -CplDetailed 1 -UpperLowerRefDetailed 1 -CoplanarRefDetailed 1 -BoardRoutingInfo 1",
            "sigrity::process shape {!} / sigrity::save {!} / sigrity::begin Simulation {!}",
            "sigrity::save Report -FileName {<x>.htm} {!}   各網路群組的疊圖、放大圖與阻抗曲線在 <x>.files/",
            "sigrity::snapshot layer {all} -width 2400 -height 1530 -path {<dir>}   每層一張 PNG，沒有阻抗顏色",
            "sigrity::exit -nosave {!}",
            "axlWidth2Impedance(\"ETCH/TOP\" 20.0) / axlImpdedanceGetLayerEdgeDPImp(\"ETCH/TOP\" 8.0 18.21)   Allegro 對照值；兩層板先把 BOTTOM 改成 PLANE",
        ],
        "gotchas": [
            "★ 17.2 附的 SPEED2000 可以批次算走線阻抗，不用人操作：先 `SPDLink"
            "s.exe -b -brd <board.brd>` 轉成 .spd，再 `SPDGEN.exe -b "
            "-tcl \"<script.tcl>\"` 跑 ERC Trace Check（Trace Impedance／"
            "Coupling／Reference Check）。一條到六條網路、無群組到六個群組，模擬都是 6～8 秒、存報告 4～10"
            " 秒，整支約 30 秒。`-b` 仍會出現 `SPEED2000 Generator - [<x>.spd"
            " Layer View]` 主視窗，結束時自己關，所以要有互動桌面；`-NoUI` 是另一個旗標，"
            "那個模式下 `snapshot` 這類畫圖指令不能用（不是實測所得）。HOME 指到專案自己的資料夾，"
            "和 Allegro、PowerDC 一樣不碰使用者的設定目錄。（SPEED2000 17.2 batch 實測，"
            "2026-12-03）",
            "★ 不帶檔名的 `sigrity::open document {!}` 在 SPDGEN 會跳出 `Selec"
            "t New Workflow Mode`，`-b` 就停在那裡，log 只到 `Run TCL Com"
            "mand: sigrity::open document`，要等到逾時。PowerDC 的寫法（先開空"
            "文件再 `-attach <board.brd>`）在這裡不能照抄。做法：先用 SPDLinks 轉"
            "檔，再開現成的 .spd。啟動器每 3 秒記一次行程樹的視窗標題，看到這個標題就截"
            "圖並結束，不用乾等。（SPEED2000 17.2 batch 實測，2026-12-03）",
            "★ 裝了多版 SPB 時，17.2 的 SPDLinks 可能用到較新安裝的 `extracta.exe` 與 env"
            " 目錄，看 `.LOG` 的 `Extract Location`、`ENV Install Path` "
            "兩行就知道；行程環境的 `CDSROOT` 指 17.2 也一樣。推測是從登錄檔找最新"
            "版。轉出的疊構與網路核對過是對的，但裝了多版時要知道它用哪一版。GND 自動歸到 Gro"
            "undNets，3V3、VIN 這類電源網路被當成訊號網路，要 `sigrity::move ne"
            "t {PowerNets} ...` 自己分；依 Trace Check 文件，電源與地網路只當參考、不檢查。（SPEED2000"
            " 17.2 batch 實測，參考面分類依 17.2 安裝的 ERC 官方文件，2026-12-03）",
            "★ `sigrity::snapoverlay` 在 17.2 用不了：照它自己的用法字串 `-type {"
            "NET_IMP|NET_CPL|NG_IMP|NG_CPL} -width -height -AutoFitSize"
            " {0|1}` 寫，回 `The parameter {-type} isn't supported.`；"
            "`-Type`、位置引數、加 `-path` 也都被拒；只給 `-type` 回 `wrong # ar"
            "gs`。疊圖改從報告拿：用網路群組模式（`-netsForTraceCheck ByNetGroup`）"
            "跑，`sigrity::save Report` 會為每個群組寫出整板阻抗疊圖、阻抗疊圖的放大圖（`*Impe"
            "danceViewZoomIn.png`）與阻抗沿線長曲線；只用網路模式時只有一張整板疊圖。阻抗疊圖的放大"
            "圖不是每個群組都有：這次 RF 鏈的三個單網路群組與跨兩顆串聯電阻的 XNet 群組都沒有，另"
            "一個單網路 RF 群組與 USB 群組有。原因不明：有放大圖的群組剛好都有一端是連接器，沒驗證是不是這個原因。色階也是每個群組"
            "自己設，不同張不能比顏色。沒找到把 GUI 切到阻抗疊圖的 Tcl 指令，縮放只"
            "找到 `sigrity::zoom selected`，沒有試過；要視窗本身的畫面得操作 GUI。（S"
            "PEED2000 17.2 batch 實測，2026-12-03）",
            "結果檔：`<spd>_Trace/` 裡九個 CSV（`<spd>_ImpDetailedTraceC"
            "KResult_si.csv` 等；這次 `-FileTimestamp 0` 時結尾都是 `_si`，從哪來沒查）、結果 XML 與可重新載入的 .bin；報告 `.htm` 加 `"
            ".files/` 的 PNG。逐行 log 叫 `<開啟的 spd>_<日期>_<時間>_<pid>.lo"
            "g`，每行 Tcl 與回應都在裡面。CSV 的座標是 mm，原點與 Allegro 相同（mil × 0"
            ".0254）。（SPEED2000 17.2 batch 實測，2026-12-03）",
            "讀結果：阻抗欄是 `-` 的段落沒有參考面（正下方沒有地、上方也沒有）；這塊板底層的兩段訊號"
            "（上方 TOP 沒有地）也是 `-`，上方有地鋪銅時會不會算參考沒試過。共面地只在旁邊剛好有地或電源的銅時才算進去，同一條線會被切成好幾段，"
            "阻抗差 30 Ω 以上（18.21 mil：無共面 104.8 Ω、旁有地 60～83 Ω），要配共面參"
            "考表看。各參考表切段的方式和阻抗表不同，合併時用位置比對（取包含段落中心、中心最近的那一"
            "列），不能照列序。耦合只算啟用網路彼此，via 不算阻抗也不算延遲。（SPEED2000"
            " 17.2 batch 實測與 17.2 安裝的 ERC 文件，2026-12-03）",
            "★ Allegro 的 `axlWidth2Impedance`、`axlSegDelayAndZ0` 在"
            "兩層板上不把 BOTTOM 當參考面：TOP、BOTTOM 都是 CONDUCTOR 層時，20 mi"
            "l 回 159.2 Ω（Sigrity 101.8 Ω、公式約 104 Ω），100 mil 還有 110.7 Ω。"
            "`axlXSectionSet(\"BOTTOM\" axlXSectionModify(?shield t))` 回 t "
            "但數字不變；改 `?layerType \"PLANE\"` 後 20 mil 102.2 Ω、10 mil 1"
            "23.7 Ω。之後 `axlXSectionGet(nil 'all)` 讀回 BOTTOM 仍是 CONDUCT"
            "OR、shield nil，讀回值不能證明有沒有改成。只在板子複本上改，算完另存新檔再 `exit`"
            "（有未存的修改時 `-nograph` 的 exit 會卡在看不見的存檔詢問）。寬線不準：51.84 mil 算 82."
            "8 Ω、公式 72 Ω，20 mil 以內才拿來核對。（Allegro 17.2 S083 headless 實測，2026-12-03）",
            "`axlImpdedanceGetLayerEdgeDPImp` 的名稱本來就拼成 Impdedance。18.21／8 mil 算出"
            " 101.1 Ω，改不改 PLANE 只差約 2 Ω，和 Sigrity 的 100.7 Ω 一致。疊構欄位是 `di"
            "electricConst`（字串），寫成 `dielectricConstant` 只會拿到 nil。（Allegro 17.2"
            " S083 headless 實測，2026-12-03）",
            "核對方法與數量級：只比旁邊沒有共面地的一般微帶段，Sigrity 與 Allegro（BOTTOM 改 PLANE）差"
            " 0.4～0.7%；Hammerstad–Jensen 公式（Wheeler 厚度修正）比 Sigrity 高 2.6～4.1%。介質 56.3 mil、Dk 4.5 的兩層板"
            "上，10 mil 約 123 Ω、20 mil 約 102 Ω、18.21／8 mil 差動約 101 Ω；50 Ω 單端微帶要約"
            " 105 mil 寬，實際只能靠上層共面地。（SPEED2000 17.2 與 Allegro 17.2 S083 實測，"
            "2026-12-03）",
            "IPC-2141 的差動近似 `Zdiff = 2·Z0·(1 − 0.48·e^(−0.96·s/h))` 在線距遠小於介"
            "質厚度時不準：18.21／8 mil、h＝56.3 mil（s/h 約 0.14）估出 125 Ω，兩種解算器都是約 101 Ω。"
            "兩條線之間的耦合主導，這時要用解算器。（設計分析，SPEED2000 17.2 與 Allegro 17.2"
            " 實測核對，2026-12-03）",
            "17.2 安裝裡的範例 recipe（`share/SpeedXP/Samples/SPEED2000/Trac"
            "e_ImpCpl_Check/ERC_Automation`）是 2016 年版：路徑寫死在舊的 Sigrity"
            " 2016 安裝目錄，Opt3 有一行 `[llength signalnetingrouplist]` 少了 `$`"
            "，`-isCoplanarTracesCheck $CoplanarTrace{!}` 少一個空白。照抄要改。安裝裡有"
            " Trace Check 的說明（ERCtraceqa、ERCtracetut），沒有 Tcl 參考手冊；`snapo"
            "verlay`、`snapshot`、`exit -nosave` 的用法不是實測所得。（S"
            "PEED2000 17.2 安裝範例與文件，官方文件，2026-12-03）",
        ],
    },
    "jog": {
        "title": "走線多餘折角：偵測規則與用 SKILL 整條重建 cline",
        "release": "Allegro 17.2 S083（各條標註）",
        "verified": "一塊 2 層 FR-4 板的走線清理（2026-12-03）：-nograph 下每處修改各開一個交易、以 DRC 守門，套用 78 處並重現先前手改的 4 處；收尾在存檔後新開的 session 核對連通，另做 Gerber 比對與四組獨立驗證；另有一條取自建板時的佈線幾何（2026-12-02，錯開焊墊間的 45° 與差動對轉彎）；各條標註實測程度與日期",
        "signatures": [
            "axlPathStart(list(xy)) / axlPathLine(r_path f_width xy) / axlDBCreatePath(r_path t_layer t_net)   回傳值的 car 是新建或被修改的 path 清單（cline 可能跟既有的合併）",
            "axlDeleteObject(list(o_path))   給線段 dbid 也會刪掉整條 path",
            "axlSetFindFilter(?enabled list(\"noall\" \"clines\") ?onButtons list(\"noall\" \"clines\")) / axlAddSelectAll() / axlGetSelSet()   改過之後找 path 用這個；只選得到可見物件",
            "axlDBTransactionStart() / axlDBTransactionCommit(mark) / axlDBTransactionRollback(mark)",
            "axlShapeDynamicUpdate(nil nil) 之後 axlDRCUpdate(nil) -> DRC 數",
            "axlSaveDesign(?design \"<另一個檔名>\" ?noConfirm t)   結束前一定要存",
        ],
        "code": """\
; 一處修改：整條 path 重建，DRC 仍是 0、新線在原網路上才提交
; 開工前 DRC 必須是 0；不是 0 時只比數量不夠，見守門那條
; oldPath 用 find filter 選出來（不要走 net->branches），pts / ws 是新的頂點與各段線寬
; 先在資料庫外把新 path 組好，每一段都成功才動資料庫
pa = car(errset(axlPathStart(list(car(pts))) t))
foreach((q w) cdr(pts) ws
    when(pa && !car(errset(axlPathLine(pa w q) t)) pa = nil))
kept = nil
when(pa
    mark = axlDBTransactionStart()
    r = car(errset(axlDeleteObject(list(oldPath)) t)) &&
        car(errset(axlDBCreatePath(pa layer net) t))
    ood = axlShapeDynamicUpdate(nil nil)   ; 更新失敗的鋪銅數，要是 0
    drc = axlDRCUpdate(nil)                ; 只跑線上檢查，見守門那條
    kept = r && ood == 0 && drc == 0 &&
        exists(d car(r) d->net && d->net->name == net) &&
        axlDBTransactionCommit(mark)       ; commit 回 nil 也當失敗
    unless(kept axlDBTransactionRollback(mark)))
kept   ; t 才是留下這處""",
        "gotchas": [
            "把手改前後的對照歸納成兩條規則，加上另外處理的 SMD 焊墊進線。進 via 或通孔焊墊：沿一段水平或垂直的直線過去，"
            "最後轉一次 45° 進中心。中途台階：兩段同方向的平行線之間夾一小段台階，延長其中一段"
            "拉成共線。進 SMD 焊墊另外處理：要求直進直出，只改指定的 3 處刻意繞長的進線，"
            "加 1 處同類的：從頂端繞一圈才進焊墊的改成從側面直進，另一處保留原來的進入側、只拿掉 S "
            "形繞路；細腳距 IC 的 S 形扇出不是繞路，不改。阻抗控制的網路（RF、USB 差動對）"
            "一段都不動。（規則出自設計者的圖例，"
            "17.2 S083 headless 實測套用，2026-12-03）",
            "找基準段時只取水平或垂直段：取「往回最近的一段」會取到斜線，改出來的形狀變成"
            "「斜線接一小段直線進中心」，正是設計者不要的。只取最近的正交段也不夠：碰到鉤形時會"
            "取到鉤裡的短橫段，算出的偏移很小，被當成已經是理想形狀。所以要往回多看幾段，"
            "選能拿掉最多轉角的那段（至少少掉一個 45°）。偏移很大的多半是必要的繞線，"
            "不改。自己寫的粗略間距檢查漏過通孔腳到線 14 mil 的違規，最後一律以 Allegro DRC "
            "為準。（17.2 S083 headless 實測，2026-12-03）",
            "★ `axlDeleteObject` 給 cline 的線段 dbid，會刪掉整條 path，不是只刪那幾段：要刪 "
            "3 段，整條 5 段都沒了。要改中間一截就整條重建：照順序取出 path 的頂點和每段線寬"
            "（`path->segments` 各段的 `startEnd`、`width`；有弧的 path 這次直接跳過），把那"
            "一截換成新折線，刪掉整條，再用 `axlPathStart`、`axlPathLine(path 線寬 點)`、"
            "`axlDBCreatePath(path layer net)` 畫回去。（17.2 S083 headless 實測，2026-12-03）",
            "★ 同一個 session 裡改過銅之後，`net->branches` 不會更新：新畫的 path 不在裡面，"
            "已經刪掉的還在。修改途中要找 path 一律用選取：`axlSetFindFilter(?enabled "
            "list(\"noall\" \"clines\") ?onButtons list(\"noall\" \"clines\"))`、"
            "`axlAddSelectAll()`，再從 `axlGetSelSet()` 篩層與網路，用完清掉選取、還原過濾器。"
            "`axlAddSelectAll` 只選得到可見物件（見 select 主題）：這次 ETCH 層都開著，沒碰到；"
            "板子存檔時若有 ETCH 層是隱藏的，那一層的 path 會全部找不到，每處修改都被當成找不到而跳過，"
            "要先照 select 主題的寫法打開可見性。cline 主題記過另一種情況（改過之後找不到同網路"
            "的線段與 via，舊線卻還在），用這裡和上一條的兩件事看來解釋不了，原因仍不清楚。（17.2 "
            "S083 headless 實測；隱藏層的後果是依 select 主題推論，2026-12-03）",
            "未接通數（`net->unconnected`）同一個 session 裡也不可靠：鋪銅更新後不會變（見 shape"
            " 主題）。這次刪線之後讀到的有變，但中間另存過檔，沒有單獨驗證；`axlDBRefreshId` 也"
            "沒試過（見 dbid 主題）。連通與鋪銅一律存檔後在新開的 session 讀，不拿來守門。（刪線"
            "後的讀數為 17.2 S083 headless 實測，「不可靠」是依 shape 主題推論，2026-12-03）",
            "★ `axlDBCreatePath` 畫的線沒碰到任何腳、via 或鋪銅時，給了網路名稱也不會掛上網路；"
            "碰到的話會掛到第一個碰到的網路，不一定是給的那個（官方文件；cline 主題講的是 axlDBCreateLine，那裡的 netName 只在碰到多個網路時決定歸屬，兩者不要混用）。"
            "這次在 GND 鋪銅裡畫一條指定 IO0 的測試線，建完只查了它不在 IO0 上；存檔重開後的 dump "
            "把它列在 GND 底下，鋪銅沒有讓開、DRC 0，都跟它是 GND 的線相符。線畫過別的網路的銅，"
            "就這樣悄悄併進那個網路，DRC 不會報。沒碰到任何銅、離走線 2 mil 的另一條測試線則有報 "
            "DRC。探路或測 DRC 用的測試線，建完要確認回傳物件的 `->net->name` 就是指定的網路，不要"
            "只看是不是 nil。（掛網路的規則出自官方文件；掛到 GND 為 17.2 S083 headless 實測，"
            "2026-12-03）",
            "每處修改的守門做法：先在資料庫外組好新 path（`axlPathLine` 有一段回 nil 就放棄這處，"
            "不動資料庫），再開交易 → 刪舊 path、建新 path → `axlShapeDynamicUpdate(nil nil)`（回傳"
            "更新失敗的鋪銅數，要是 0）→ `axlDRCUpdate(nil)`；DRC 數跟開工前的基準相同、新 path 掛在"
            "原網路上才提交，否則 `axlDBTransactionRollback`。這次的程式沒有檢查 `axlPathLine` 與鋪銅"
            "更新的回傳值；log 裡更新失敗的鋪銅數每次都是 0。`axlDRCUpdate(nil)` 只跑線上（interactive）"
            "檢查，給 t 才連批次檢查一起跑（這次用 nil）。這塊板每一批開工前都是 DRC 0，只比數量才夠用；基準不是 0 "
            "時，一處修改可能清掉一個舊錯誤、又多一個新的，數量不變卻照樣提交。這時要比錯誤本身："
            "用選取（filter 給 \"drcs\" 和 \"invisible\"，見 drc 主題）列出每個標記的座標與類型，排序後跟基準比，"
            "或先把基準清到 0 再開工。rollback 能把 etch 完全還原（用選取方式 dump 前後，"
            "逐段相同）；故意畫一條線距 2 mil 的測試線，DRC 多 1 個；動態鋪銅會自己重新讓開"
            "（底層 GND 鋪銅面積變了 +709 mil²，DRC 0）。未接通數不拿來守門，理由見前面未接通數那條。（17.2 "
            "S083 headless 實測；回傳值與 axlDRCUpdate 的模式出自官方文件，基準不是 0 時的比法是設計"
            "分析，2026-12-04）",
            "★ 資料庫改過、沒存檔就 `exit`，`-nograph` 會停在看不見的存檔詢問，直到啟動器逾時，"
            "即使所有修改都已經 rollback。結束前一律 "
            "`axlSaveDesign(?design \"<另一個檔名>\" ?noConfirm t)`，另存也不會蓋掉輸入的板子。"
            "batch 主題記的是 17.4 APD 上的同一招。存檔不保證不卡：symbol 主題記過 17.2 板子已經"
            "存檔、exit 仍跳確認框，啟動器還是要有逾時，看到自己行程的視窗就結束它。（17.2 S083 "
            "headless 實測，2026-12-03）",
            "★ 一次套用約 80 處時，每處的 `axlDRCUpdate(nil)` 本來約 10 秒，大約從第 22 處起變成"
            "固定 60 秒，偶爾 120 秒。那時還沒有任何一處被退回（這批第一次退回在第 41 處），觸發"
            "原因沒查到。工作資料夾裡 `batch_drc.log` 的修改時間每次間隔 60.00 秒、誤差幾"
            "毫秒，像在等某個計時，不像在計算。修改累積越多，每次 `axlDRCUpdate` 就越慢，"
            "而用 `outfile` 寫的 log 在關檔前是空的，中途被中止就整批白跑。一批的修改數要控制住，"
            "或分成較小的批次在新的 session 跑；外層程式要能沿用已經存好的板子和 log。（17.2 S083 "
            "headless 實測，2026-12-03）",
            "這次的補救是只結束外層的 PowerShell 啟動器：Allegro 是它的子行程，不會跟著結束，"
            "就讓它自己跑完、存檔。存檔和 log 都寫好了，Allegro 卻停在腳本最後的 `exit`：CPU "
            "幾乎不動、沒有視窗、6 分鐘不結束。推測是 stdout 的讀取端跟著啟動器關掉了，也可能是"
            "上面說的存檔後仍跳確認框（沒有視窗可看，分不出來）。呼叫端"
            "的 Python `subprocess.run` 也一起卡住，因為 Allegro 繼承了那條 stdout 管線（launch "
            "主題有 GUI 版的同一件事）。確認存檔和 log 都完整，才結束那個 Allegro。（17.2 S083 "
            "headless 實測；卡在 exit 的原因是推論，2026-12-03）",
            "★ 動態鋪銅的散熱輻條在 `net->branches` 底下是一段一段的 path，clines 的選取過濾器"
            "卻選不到。走線離開 TH 焊墊後，鋪銅會在空出來的方向長出新輻條（這次 GND 4 mil、"
            "3V3 20 mil 寬，長 39.5～52.3 mil），用 branches 做前後比對時，看起來像多了一段"
            "懸空的線。判法：只有一段、水平或垂直、一端在同網路 TH 焊墊或 via 的中心、那一層有"
            "該網路的鋪銅。用選取過濾器 dump 重做一次修改，每一步都看不到那段線，原本就有的輻條"
            "也看不到，才確定不是另外畫出來的 cline。官方文件也寫了：動態鋪銅產生的散熱輻條要在 "
            "`?enabled` 加 `\"DYNTHEMALS\"` 才選得到，而且只能拿來讀。（17.2 S083 headless 實測；"
            "DYNTHEMALS 出自官方文件，沒試過，2026-12-03）",
            "分幾輪偵測時，每輪從上一輪的 dump 重新偵測，同一處修改在不同輪的編號不同；同一條 "
            "path 上有兩處修改時，後一處要等下一輪重新偵測才套上。所以收尾檢查不看編號或輪次，"
            "看幾何：新折線每 1 mil 取一點，都落在同網路、同層的銅上；拿掉的轉角不再是任何線段"
            "的端點（同網路另一條線可能直直穿過舊轉角，只看端點才不會誤判）；被後一處修改接手的"
            "那一截不算。（17.2 S083 headless 實測，2026-12-03）",
            "使用者可能直接在最終板上手動改過線。開工前拿上一版板子和最終板的走線 dump 比對，"
            "找出手改的地方，在自動流程裡一起重現；也比對絲印與零件位置，確認只改了銅。這次手改"
            "的 4 處都跟某個候選修改逐點相同。（17.2 S083 headless 實測，2026-12-03）",
            "檢查工具讀的板子資料要跟受檢的製造檔是同一張板：重出 Gerber 後，連通檢查仍讀舊板"
            "的 dump，把清理拿掉的舊轉角報成 87 段「找不到銅」。（17.2 S083 headless 實測，"
            "2026-12-03）",
            "比對修改前後的 Gerber 點陣圖時，離所有修改都很遠的地方出現成對、相距約一個線寬的 "
            "1 px 差異：那條走線在兩份 Gerber 的座標完全相同，只是改過的板子輸出時折線的串法和"
            "畫線方向不同，光柵化粗線時兩側邊緣的取捨跟著變。1 px 厚的差異不算銅移動，有厚度的"
            "差異才要求落在修改附近（這次 30 mil 內）。（17.2 S083 headless 實測，2026-12-03）",
            "45° 斜線靠近鋪銅邊時，鋪銅會留下寬度不到 8 mil 的尖角或細舌（這次 10 處，6～72 "
            "mil²），DRC 不報。收尾時用 Gerber 另外找出來給人看，由使用者決定要不要撤回附近的"
            "修改。（17.2 S083 headless 實測，2026-12-03）",
            "兩排錯開的焊墊之間用 45° 跨過去，折點要錯開；差動對一起轉彎時，外側的切角要比內側長。USB-C 的上下兩排焊墊彼此錯開 "
            "0.25 mm（9.84 mil），相鄰的斜對角腳要用「水平、一段 45°、再水平」跨過約 0.75 mm 的排間空隙，幾條線的 45° 折點要錯開"
            "（這塊板是 252、256、268 mil），留出 via 的位置。差動對一起轉 90° 時，兩條線的斜邊要保持平行，間距才不變：外側斜邊離內側斜邊"
            "的垂直距離等於兩線的中心距 p，沿軸向算，外側每邊的切角比內側長 `p × (2 - √2)`，斜邊比內側的斜邊長 `2p × (√2 - 1)`。"
            "這塊板中心距 26.25 mil（線寬 18.21 mil，邊到邊約 8 mil），每邊多 15.38 mil。早先寫作「間距 × (√2 - 1)」的公式，"
            "拿中心距代入是 10.87，對不上實際用的 15.38；15.38 等於 `p × (2 - √2)`，這裡以幾何推導的式子為準。"
            "（17.2 S083 headless 佈線，切角差是幾何推導，沒有拿 Allegro DRC 單獨驗證，設計分析，2026-12-02）",
        ],
    },
    "silk": {
        "title": "絲印：照板廠規則剪線、移極性記號、改字型與標號",
        "release": "嘉立創製程能力頁與下單須知（2026-12-03 查閱）＋ Allegro 17.2 S083（各條標註）",
        "verified": "同一塊 2 層板的絲印重做（2026-12-03）：17.2 -nograph 下改字型區塊、轉正標號、剪零件框、移極性記號，出 Gerber 後用自己的三層光柵（1／0.25／0.05 mil）量到露銅的距離，另有兩組獨立驗證（其中用了精確幾何）；各條標註實測程度與日期",
        "signatures": [
            "axlGetParam(\"paramTextBlock:<n>\") 改 ->height ->width ->photoWidth ->charSpace 再 axlSetParam   同一 session 的 bBox 不變",
            "axlDBTextBlockCreate(x_範本區塊號 ?width ?height ?lineSpace ?charSpace ?photoWidth) -> 新區塊號   這塊板以 18 為範本，回 19",
            "axlDBChangeText(text nil <區塊號>) 換區塊 / axlDBChangeText(text \"<內容>\" nil) 改內容",
            "axlTransformObject(list(text) ?move list(dx dy) ?angle a)   一次只給一個文字",
            "axlSymbolDetach(symbol l_children) -> t   零件裡的線要先 detach 才能 axlChangeWidth；刪除前這次也都先 detach（沒試過不 detach 直接刪）",
            "axlDBCreatePath(r_path t_layer nil symbol) / axlDBCreateShape(r_path t t_layer nil symbol)   parent 給零件",
            "ARC 段：->xy 是圓心、->startEnd、->isClockwise、->isCircle；axlPathArcCenter(r_path 線寬 終點 順時針 圓心)",
            "axlDBCreateText(txt xy make_axlTextOrientation(?textBlock \"19\" ?rotation 90.0 ?mirrored t ?justify \"LEFT\") \"BOARD GEOMETRY/SILKSCREEN_BOTTOM\" nil)",
        ],
        "gotchas": [
            "★ 嘉立創的絲印規則量的是露銅：製程能力頁寫「字符到露銅焊盤間隙 ≧0.15mm」（5.906 mil），"
            "不到的話工廠會把那段絲印挖掉；下單須知另外說明只挖開窗焊墊上的絲印。露銅是銅箔和防焊"
            "開窗的交集（上層 GTL ∩ GTS、下層 GBL ∩ GBS，兩面分開量），不是開窗邊；絲印到板邊沒有規定。下次用前再查一次。（嘉立創"
            "製程能力頁與下單須知，官方文件，2026-12-03 查閱）",
            "這塊板用的 footprint，絲印框離銅只有約 0.1 mm，照 0.15 mm 到露銅去剪，電容、電阻的框"
            "和測試點的圓圈幾乎整個剪掉（51 顆），另有 18 顆剪掉一部分；只剪壓到開窗的部分則只動 "
            "12 顆，但送廠後工廠還會再挖一次。剪多少由使用者決定，先把兩種做法的數字給使用者看。"
            "（17.2 S083 headless 實測，2026-12-03）",
            "要知道「壓到開窗的絲印」是哪個物件畫的，逐物件判斷像素是否落在它自己的形狀裡。拿"
            "「離像素最近的物件框」去歸類會歸錯：第一次全歸給標號，其實沒有一個像素在文字框裡。"
            "（17.2 S083 headless 實測，2026-12-03）",
            "17.2 的 ARC 段：`->xy` 是圓心，另有 `->startEnd`、`->isClockwise`、`->isCircle`；"
            "沒有半徑屬性，用圓心到起點的距離算。畫回去用 `axlPathArcCenter(path 線寬 終點 順時針 "
            "圓心)`，整圓拆成兩個半圓。（17.2 S083 headless 實測，屬性名對照官方文件 axlDbidDoc，"
            "2026-12-03）",
            "★ 剪零件上的絲印線：用圖層加第一段的 `startEnd`，從 `sym->children` 裡找到那條 "
            "path，`axlSymbolDetach(sym paths)` 回 t 之後再 `axlDeleteObject`；留下的段落用 "
            "`axlDBCreatePath(path layer nil sym)` 建回去。parent 給零件是成功的，新線是零件的"
            "子物件，之後 dump 零件列得出來（這次剪了 69 顆零件的框；建回的 99 段折線分屬 35 顆零件，"
            "全部掛在零件底下）。實心的極性條同理，用 `axlDBCreateShape(path t layer nil sym)`；"
            "17.2 官方文件寫第一個引數可以是 o_polygon 或 r_path，`axlPathStart` 建的 path 直接"
            "給就行。之後若 refresh 這些零件，庫裡完整的框會再載回來，剪線等於白做（官方文件在 axlSymbolDetach"
            " 的注意事項寫 refresh 會讓 detach 過的物件再多一份）。（17.2 S083 headless 實測；"
            "refresh 的後果是依官方文件推論，2026-12-03）",
            "零件裡的絲印線直接 `axlChangeWidth(paths 6.0 t)` 回 nil、寬度不變；先 "
            "`axlSymbolDetach(sym paths)` 再改就成功，回傳新的寬度物件清單。之後 refresh 那顆零件，"
            "庫裡的線會再多一份。detach 之後的線不再是零件的子物件，`axlDBGetDesign()` 也沒有"
            "列出板上線段的屬性，所以拿來當障礙物的線要在 detach 之前 dump。（17.2 S083 headless "
            "實測；refresh 後多一份出自官方文件，2026-12-03）",
            "改字型區塊（`paramTextBlock:<n>` 的 height、width、photoWidth，再 `axlSetParam`）"
            "回傳成功、讀回也是新值，但同一個 session 裡用到它的文字 `bBox` 還是舊尺寸，存檔重開"
            "才變。筆畫改粗後 bBox 每邊大半個增加量（4 改 6 mil 時每邊大 1 mil）：剪線要用改完之後"
            "的框，用改之前的 dump 會剪不夠（這次一個腳號離別的零件框只剩 2.7 mil）。（17.2 S083 "
            "headless 實測，2026-12-03）",
            "★ `axlTransformObject(list_of_texts ?angle 180.0)` 一次給一整組文字，是繞整組的"
            "共同中心轉，不是各自繞自己的 anchor；官方文件其實寫明給清單時繞整組的中心轉，要各自轉就"
            "逐一呼叫（見官方文件的注意事項）。"
            "22 個標號一次轉，全部甩到板子另一邊；後面的擺位又剛好判成「原地保留」，有一個標號因此"
            "跑到 1742 mil 外的另一顆零件旁，同封裝鄰件的標號反而貼著這顆零件，照絲印會把兩顆裝反。一個一個轉："
            "`foreach( c sel axlTransformObject(list(c) ?angle 180.0))`；「原地保留」也要檢查離自己"
            "的零件夠近，而且最近的零件是自己。（17.2 S083 headless 實測，獨立驗證發現；行為與做法"
            "也見官方文件，2026-12-03）",
            "背面（`?mirrored t`）轉 90° 的文字從 anchor 往 −y 長，正面的往 +y 長；對齊照 dump "
            "出來的 bBox，不要自己推方向（text 主題有 17.4 的鏡像文字方向）。（17.2 S083 "
            "headless 實測，2026-12-03）",
            "`-nograph` 的 .scr 跑 auto silkscreen（`silkscreen param`、`setwindow form.autosilk`、"
            "`FORM autosilk ... done`），跑完沒有任何 AUTOSILK 物件，也沒有 autosilk.log，等於沒"
            "執行；標號位置要自己算。（17.2 S083 headless 實測，2026-12-03）",
            "17.2 的 `axlDBFindByName('refdes \"C1\")` 直接回 dbid，外面包 `car` 會報 `car: "
            "argument #1 should be a list`。SKILL 的參數名不能叫 `t`（`t is reserved and cannot "
            "be used as a variable`）。（17.2 S083 headless 實測，2026-12-03）",
            "擺標號時，零件底下絲印層的實心圖形（pin 1 三角形、極性條，objType 是 shape）也要當"
            "障礙物；第一版漏了，一個標號壓在別顆零件的三角形上。搜尋位置要從零件外框往外算，從"
            "中心算的話，排針這種長零件兩端的空位找不到。字高要配板子密度：56 × 36 mm 的板上 "
            "40 mil 太大，要搬的 74 個標號離零件的中位數 122 mil，改 32 mil 後是 11 mil。32 mil "
            "低於 dfm 主題記的嘉立創建議字高 40 mil，是設計者看過取捨後選的；照板廠的值就要接受標號"
            "離零件較遠或少印一些。（17.2 S083 headless 實測，2026-12-03）",
            "★ 先放極性記號，別的零件的框再讓路。實心的 pin 1 點不剪，整顆搬到最近的合法位置，"
            "而且搬完之後，在自己零件的焊墊裡最近的仍要是 pin 1（這次有兩顆的點離別顆零件的焊墊"
            "更近，沒有處理；要更嚴就連別顆零件的焊墊一起比）；只看這點還不夠，點落在 pin 1 和 pin 2 的間隙旁時"
            "兩邊都像，要優先選「從其他腳的重心穿過 pin 1、往外 60° 以內」的位置。極性條也不剪："
            "先試平移 8 mil 內，再試削短（留 ≥ 40% 且 ≥ 6 mil），最後平移 25 mil 內。逐一貪婪"
            "放置時，三條極性條加兩顆焊墊擠在 38.8 mil 裡，總有一條被擠掉；這一角改成手算一組位置，"
            "程式只驗證，不合法就停。（17.2 S083 headless 實測，2026-12-03）",
            "★ 剪線會把線畫的 + / − 剪壞：一個「+」剪成「┘」；剪短的「−」剛好跨在鄰件的框線上，"
            "看起來像「+」，而且在陰極那一側，意思相反。清碎段也要分清楚：一律清掉 30 mil 以下的"
            "段，會把「+」的橫筆清掉，剩下的直筆在轉 90° 的零件上就是「−」，等於印反極性。只清原本"
            " ≥ 60 mil 的外框剪剩的段；線畫的極性字樣被剪到時，交給使用者決定（這次全部拿掉，只留"
            "實心的陰極條和極性條）。（17.2 S083 headless 實測，2026-12-03）",
            "判斷一段線要不要剪：沿中心線每 0.5 mil 取樣，到露銅的距離 ≥ 6 mil ＋ 半線寬 ＋ 0.96 mil"
            "（光柵半個對角線加餘量）才留。擺標號用的障礙物取舊線加新線的聯集，擺位結果才不會跟著"
            "剪線結果變；最後的驗證則要用最終的線，用聯集驗證會把已經剪掉的線當成還在。（17.2 S083 "
            "headless 實測，2026-12-03）",
            "★ 1 mil 光柵量不到走線穿過開窗邊時露出的楔形銅：一段框線實際離露銅 5.837 mil（低於 "
            "5.906），1 mil 光柵量起來 ≥ 6.96，0.25 mil 光柵的一般交集量起來 7.4，楔形一個像素都"
            "沒畫出來；獨立驗證用精確幾何才抓到。改法：門檻 ±4 mil 內的點改用 0.25 mil 光柵重判"
            "（容差 0.5 mil），露銅取「銅箔 AND 開窗外擴 1 像素」，走線本身一定畫得出來，楔形就不會"
            "漏。銅箔不能外擴：開窗角落旁 0.75 mil 處有一塊被防焊蓋住的鋪銅，兩邊都外擴就接起來，"
            "變成假露銅（量出 3.7，實際 6.9）。也不能先 AND 再外擴：楔形整個不見時，外擴補不回來。"
            "（17.2 S083 headless 實測，2026-12-03）",
            "最終檢查分三層：1 mil 全板；0.25 mil 篩出 6.4 mil 以下的邊緣點；每個可疑點在 ±12 mil "
            "的視窗裡用 0.05 mil 重畫，用一般交集量。檢查工具要先拿已知的缺陷去測：第一版 0.25 mil "
            "檢查在有問題的版本上報 OK；三層版在同一個版本上只抓到那一處（5.90），其他點重新量過都 ≥ 6.0。"
            "（17.2 S083 headless 實測，2026-12-03）",
            "出 Gerber 後另外查一次絲印：壓到防焊開窗的像素、到露銅的距離分佈、離板邊 8 mil 內的"
            "像素。這塊板改之前，上層有 15,612 個像素離露銅不到 4.5 mil、5,176 個像素貼著板邊（天線"
            "畫在板邊上的框、半顆在板外的 pin 1 點），改之後上下兩層都是 0。（17.2 S083 headless 實測，"
            "2026-12-03）",
            "檢查剪線的結果時，比對用的範圍要照剪完的幾何寫，一律從剪完之後的 dump 取，不要沿用剪之前的 dump；"
            "範圍對不上時，也可能是零件的記號被剪壞了（見上面剪壞 + / − 那條）。（17.2 S083 headless 實測，審查發現，2026-12-03）",
        ],
    },
}


def topics() -> str:
    lines = [f"Allegro SKILL cookbook -- {RELEASE}", ""]
    lines.append("basics    每次呼叫前必讀的 8 個坑(強烈建議先讀)")
    for key, r in RECIPES.items():
        lines.append(f"{key:<9} {r['title']}")
    lines.append("")
    lines.append("用 allegro_cookbook(topic=\"basics\") 取內容。")
    lines.append("")
    lines.append("這份 cookbook 是「經驗與陷阱」,不是權威文件。查證順序建議:")
    lines.append("  allegro_doc  官方逐函式參考(取自偵測到的安裝,最權威)")
    lines.append("  allegro_api  函式是否存在 + 執行中 session 的真實 arglist")
    lines.append("  allegro_lib  你的 SKILL library 與 Cadence 範例裡的既有 helper")
    return "\n".join(lines)


# A field-note gotcha ends with its evidence tag, e.g. （17.4 S024 GUI 實測，2026-10-16）.
TAGGED = re.compile(r"（[^（）]*20\d\d-\d\d-\d\d[^（）]*）$")


def render(topic: str) -> str:
    if topic == "basics":
        return BASICS
    r = RECIPES.get(topic)
    if r is None:
        return f"unknown topic: {topic}\n\n{topics()}"
    out = [f"# {r['title']}", f"_{r.get('release', RELEASE)} — {r['verified']}_"]
    if "各條標註" not in r.get("release", "") and any(TAGGED.search(g) for g in r["gotchas"]):
        out.append("_後段結尾帶（版本，日期）標記的條目是另外整理的實測，各以自己的標記為準，上面的版本不適用於它們。_")
    out += ["", "## 簽名"]
    out += [f"    {s}" for s in r["signatures"]]
    if r.get("code"):
        out += ["", "## 範例", "```skill", r["code"], "```"]
    out += ["", "## 坑"]
    out += [f"- {g}" for g in r["gotchas"]]
    return "\n".join(out)
