# 為什麼 bridge 不用 IPC SKILL

Allegro 有 `ipc*` 家族（`ipcBeginProcess`、`ipcReadProcess`⋯⋯），它是 **DFII / Virtuoso** 血統的 SKILL，17.4 上也實測可用。它不能當 bridge 的通道，理由只有一條，但這一條就夠了：

- **方向相反。** IPC 是「Allegro → 子行程」，bridge 要的是「外部 → Allegro」。早期的原型就是因為這一點改成現在的檔案通道。

同一個機制照它本來的方向用，就是正當用途：Allegro 啟動自己的子行程。例如 [qtform](qtform.md) 讓 SKILL 程式除了傳統的 `axlForm` 表單，還能使用 Qt Designer 畫的進階表單。

## 查證紀錄

| 查證來源 | `ipc*` 家族 | `axlCmdRegister` 等 |
|---|---|---|
| 執行中 session `getd()` 逐一探測（23.1，2026-08-21） | **16 個全部有繫結** | 有 |
| 執行中 session 實際使用（17.4，2026-09-16／17） | **可用**：啟動子行程、雙向讀寫都實測過，見 [qtform.md](qtform.md) | 有 |
| 原廠 IPC SKILL 參考文件 | 隨 17.4 安裝在安裝目錄的文件資料夾裡（DFII 版本） | — |
| 原廠 Allegro X 25.1 SKILL 參考文件 | **0 命中** | 有 |

`ipcBeginProcess` 裸呼叫回報的參數個數，與 DFII 版官方文件所載的簽章精確吻合。

## 兩個站不住的理由

「Allegro 沒有註冊 `ipc*` 家族」這個早期的結論，上表的 `getd()` 探測與實際使用都推翻了它。「原廠對這組函式在 Allegro 中的行為零記載，無從查證」這條理由也不成立：Cadence 的 IPC SKILL 參考文件就裝在 17.4 的安裝目錄裡，「Allegro 啟動子行程並雙向傳資料」也已在 17.4 實測，連文件沒寫的陷阱都記錄了（見 [qtform.md](qtform.md)）。

## `allegro_api` 對 `ipc*` 的攔截

Cadence 的通用 SKILL 語言文件是 DFII 血統，介紹語言與開發提示的章節仍會正面提到 interprocess communication，並指向 IPC 的參考文件。使用者把這類文件放進 `CCBRIDGE_GUIDE_DIR` 給 `allegro_guide` 讀時，看到的就是這些段落。文件內容不改，改由 `allegro_api` 對 `ipc*` / `hi*Process` 攔截作答（見 `mcp_server.py` 的 `PHANTOM_RE`）。

攔截一直保留，被改寫過兩次的是**理由**：第一次從「不存在」改成「有繫結，但原廠零記載」；第二次改成「有繫結、有文件、在 17.4 可用，但方向不是 bridge 要的，這個方向的用法見 qtform.md」。攔截可以因為正確的理由而正確，也可以因為錯誤的理由而恰好正確；後者在來源改變時不會發出任何警告。

`(?!ipcspec)` 這個負向前瞻是刻意的：`axlIPCSpec*`（IPC-2581 匯出／匯入）是真實存在的家族，名字恰好同前綴。過寬的否定規則會把真的擋掉。
