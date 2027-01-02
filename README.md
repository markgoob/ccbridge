# ccbridge

繁體中文 · [English](README.en.md)

讓 Claude Code 在你正開著的 Allegro 裡執行 SKILL，再把結果拿回來。

適合用 Allegro PCB Editor 或 APD 做設計、也在用 Claude Code 的工程師。需要 Windows、Allegro 和 Python 3.9 以上，其他需求見[系統需求](#系統需求)。主要在 SPB 17.4 上驗證過。

[系統需求](#系統需求) · [安裝](#安裝) · [操作範例](docs/examples.md) · [安全與資料](docs/security.md) · [疑難排解](docs/troubleshooting.md)

## 可以做什麼

用一句話交代工作就好，下面三件都實際做過：

- **檢查設計規則。** 把板上的線寬、線距與 via 尺寸逐條對照板廠的製程規格，10 項裡找出 1 項不符合，2 項標成未檢查。
- **看某一層的走線。** 統計 BOTTOM 層的走線，找出集中的區域與太長的訊號線，提出改走內層等建議。建議沒有實際拉線驗證。
- **建立零件封裝。** 照資料手冊建立 QFN64 封裝，再讀回 65 支腳的座標與尺寸逐項比對，全部一致。這一件是用不開 GUI 的批次方式做的，沒有經過 bridge。

截圖與完整結果見[操作範例](docs/examples.md)。除了執行 SKILL，它還內建 [873 個 `axl*` 函式的簡短參考](docs/axl/README.md)與 44 個主題的配方，全部 8 個 MCP 工具見[工具與命令列](docs/tools.md)。

## 運作原理

![ccbridge 原理圖：Claude Code 經 MCP 呼叫 mcp_server.py，請求與結果以檔案經過 IO 目錄，由 Allegro 裡的 ccbridge.il 執行](docs/img/architecture.svg)

`mcp_server.py` 是 MCP server，也就是 Claude Code 呼叫外部工具的介面。請求與結果都以檔案交換，不開網路埠。每一步的先後順序見[運作方式](docs/how-it-works.md)。

## 使用前要知道的五件事

1. **寫得進 IO 目錄或 `pcbenv` 的帳號，就能在你的 Allegro 裡執行程式碼。** IO 目錄是放請求與結果的資料夾，預設在你的使用者資料夾底下。`pcbenv` 是 Allegro 的 SKILL 載入路徑，常見的是 `C:\SPB_Data\pcbenv`，權限常常比較寬鬆。安裝時兩個都要檢查，見[安全與資料](docs/security.md)。
2. **`allegro_eval` 會直接改到開著的板子，沒有確認步驟。** 請 Claude 把寫入包進 transaction，出錯時才有辦法退回；重要的板子先備份或用複本。
3. **同時開兩個 Allegro 時，只有一個會執行請求，它開著的不一定是你想改的那塊板。** 寫入時請 Claude 用 `allegro_eval` 並指定 `design`，開著的設計不符就不會執行；有同名的板子時要給完整路徑。這時不要用 `allegro_command`，它不做這個檢查。見[同時開兩個 Allegro](docs/deploy.md#同時開兩個-allegro)。
4. **寫入的請求逾時後，不要急著重送。** 看到 `CLAIMED, NO REPLY` 或 `UNKNOWN`，表示可能已經執行了，先讀回板子確認。見[逾時的時候看第一行](docs/troubleshooting.md#逾時的時候看第一行)。
5. **設計資料會送進 AI 模型。** 工具的回覆包含你查到的設計內容，查手冊的工具還會送出 Cadence 的說明文字。有保密要求時，先看[哪些內容會送進模型](docs/security.md#哪些內容會送進模型)。

## 系統需求

### 必備軟體

| 項目 | 需求 |
|---|---|
| 作業系統 | Windows。測試環境是 Windows 11，其他版本沒有測過 |
| Allegro | Allegro PCB Editor 或 APD，要有可用的授權。主要在 SPB 17.4 上驗證過，其他版本見[驗證到哪裡](#驗證到哪裡) |
| Python | Windows 版 Python 3.9 以上，實測用的是 3.13。在命令列打 `python` 要能執行；不行的話，安裝第 2 步的 `command` 改填 `python.exe` 的完整路徑。只用標準函式庫，不必另外裝套件 |
| Claude Code | 直接裝在 Windows 上，不要裝在 WSL 裡。帳號、網路與硬體需求見[官方說明](https://code.claude.com/docs/en/setup) |
| Git | 用來下載與更新這個 repo |

### 環境

- **Allegro 與 Claude Code 在同一台電腦上，用同一個 Windows 帳號執行。** 兩邊靠 IO 目錄裡的檔案溝通，路徑由使用者資料夾與電腦名決定，兩邊不一樣就接不上。
- **使用者資料夾在 `C:` 這類有代號的磁碟機上。** `\\伺服器\...` 這種網路路徑不能用。
- **其他帳號寫不進你的使用者資料夾**，SYSTEM 與系統管理員除外。檢查方法在[安裝](#安裝)第 1 步。
- **Cadence 裝在 `C:\Cadence` 底下。** 裝在別處的話，要設環境變數 `CDSROOT`，值是裡面直接有 `tools` 與 `share` 的那一層資料夾，不是它的上一層。沒設的話，`allegro_doc` 查不到手冊，讀寫板子不受影響。

### 選用功能另外需要

| 功能 | 需求 |
|---|---|
| [Qt 表單](docs/qtform.md) | Python 3.10 以上與 PySide6 |
| [不開 GUI 的批次執行](docs/headless.md) | 文件附的腳本用 Windows 內建的 PowerShell 5.1 |
| [啟動對話框自動處理](docs/dialog-watch.md) | Windows 內建的 PowerShell 5.1，以及英文或你的 Windows 語言的 OCR |
| `tests/` 的離線測試 | Python 3.12 以上 |

## 安裝

這裡是最短的路徑，細節見[完整的安裝說明](docs/install.md)。從 IO 目錄還在 `C:\SPB_Data\ccbridge` 的舊版升級，見[從舊的 IO 目錄升級](docs/deploy.md#從舊的-io-目錄升級)。

![安裝後的檔案位置：.mcp.json 在專案資料夾，ccbridge.il 與 allegro.ilinit 在 pcbenv，enable 在 IO 目錄](docs/img/setup.svg)

### 1. 部署 SKILL 端

先用執行 Allegro 的那個帳號檢查兩個資料夾的權限：

```powershell
icacls $env:USERPROFILE
icacls C:\SPB_Data\pcbenv
```

使用者資料夾帶有 `(F)`、`(M)` 或 `(W)` 的項目，應該只有你自己、`NT AUTHORITY\SYSTEM` 與 `BUILTIN\Administrators`。還有別的帳號或群組的話，先找系統管理員處理，不要往下做。

`pcbenv` 若有別的帳號寫得進去，他們不靠 ccbridge 也能在你的 Allegro 裡執行程式碼。這個風險原本就在，建議一併請系統管理員收緊。

接著取得 repo，clone 到你自己的使用者資料夾底下。別的帳號改得了裡面的檔，就能用你的身分執行程式碼；磁碟根目錄底下新建的資料夾，預設同一台電腦的其他帳號也能修改。這個資料夾之後要留著，MCP server 從這裡執行：

```bash
git clone https://github.com/markgoob/allegro-pcb-ccbridge.git
```

把裡面的 `skill/ccbridge.il` 複製到 `C:\SPB_Data\pcbenv\`，再讓 Allegro 啟動時載入它。

> **改啟動檔之前先看一下。** 用 APD 而且 `pcbenv` 裡有 `apd.ilinit`，或啟動檔裡有中文註解的話，做法不同，先看[完整的安裝說明](docs/install.md)第 1 步。

`pcbenv` 裡已經有 `allegro.ilinit` 的話，先原樣複製成 `allegro.ilinit.pre-ccbridge` 當備份，再加下面這一行；沒有的話，建一個只有這一行的純文字檔：

```skill
load("ccbridge.il")
```

### 2. 註冊 MCP server

在你的專案資料夾建 `.mcp.json`；已經有的話，只把 `allegro` 那一段加進 `mcpServers`。`<repo>` 換成 clone 的位置，路徑用斜線就好，例如 `<你的使用者資料夾>/mcp/allegro-pcb-ccbridge/mcp_server.py`；要用反斜線的話，每一個都要寫成兩個：

```json
{
  "mcpServers": {
    "allegro": {
      "command": "python",
      "args": ["<repo>/mcp_server.py"]
    }
  }
}
```

### 3. 讓 Allegro 開始接收請求

在 IO 目錄建一個空檔 `enable`。之後每次載入 `ccbridge.il`，它就會自動開始輪詢：

```powershell
New-Item -ItemType File -Force "$env:USERPROFILE\.ccbridge\$env:COMPUTERNAME\enable"
```

⚠ `enable` 不要放進會自動同步到其他機器的目錄。使用者資料夾若會同步，先看[安全與資料](docs/security.md)。不想再自動輪詢時，刪掉 `enable` 再重開 Allegro。

### 4. 確認接上了

重開 Allegro，再從放 `.mcp.json` 的資料夾重開 Claude Code；它若問要不要使用 `allegro` 這個 MCP server，選同意。接著對 Claude 說「用 allegro_status 看連線」，應該看到 `bridge: responding`，同一行裡有 `poller armed`。沒有的話，見[疑難排解](docs/troubleshooting.md)。

第一次試用，建議開一份板子的複本，對 Claude 說「只讀取目前的設計，告訴我板名和 net 數量，不要改任何東西」。在 17.4 上用 Cadence 隨附的 `demo.brd` 複本，讀到的 net 數量是 53。

## 更多用法

- **不開 GUI 的批次執行、啟動對話框自動處理、Qt 表單。** 三件[配套工具](docs/companion-tools.md)都不依賴 bridge，可以單獨使用。
- **一塊做到製造檔的板子。** [ESP32-PICO-D4 雙層板](docs/esp32.md)從網表做到可以交給嘉立創生產的製造檔，再跑走線阻抗與 IR drop 模擬。Allegro 的步驟是在 17.2 上批次執行的，沒有經過 bridge。RF 與 USB 的阻抗沒有達到目標，原因寫在那一頁。

## 驗證到哪裡

- 讀寫通道在 SPB 17.4 的 headless 與開著 GUI 的 session 都驗證過。
- 25.1 只在 headless 確認過能載入，並回應一次請求。
- 17.2 沒有重測使用者資料夾、單一擁有者與 `design` 的改版；23.1 只驗證過舊版 v1。

每個元件驗證過的環境，見[驗證範圍](docs/verification.md)。

## 文件

| 你想做的事 | 看哪一頁 |
|---|---|
| 安裝、確認環境 | [安裝](docs/install.md) · [安全與資料](docs/security.md) · [驗證範圍](docs/verification.md) |
| 開始操作 | [工具與命令列](docs/tools.md) · [axl 函式參考](docs/axl/README.md) · [操作範例](docs/examples.md) · [使用限制](docs/limits.md) · [ESP32 範例板](docs/esp32.md) |
| 排除問題、升級 | [疑難排解](docs/troubleshooting.md) · [部署、升級與多個 Allegro](docs/deploy.md) |
| 用配套工具 | [總覽](docs/companion-tools.md) · [不開 GUI 批次執行](docs/headless.md) · [啟動對話框](docs/dialog-watch.md) · [Qt 表單](docs/qtform.md) |
| 了解原理 | [運作方式](docs/how-it-works.md) · [協定 v2](docs/bridge-v2.md) · [請求守門](docs/req-check.md) · [知識來源](docs/knowledge.md) · [為什麼不用 `ipc*`](docs/why-not-ipc.md) · [檔案一覽](docs/files.md) |

## 授權

本專案以 Apache License 2.0 授權，全文見 [LICENSE](LICENSE)，另見 [NOTICE](NOTICE)。

Cadence、Allegro、OrCAD、Sigrity、PowerDC、SPEED2000、Claude、Claude Code、Qt、Silicon Labs、EFM32 是各自所有者的商標或註冊商標，文中提到的其他產品名稱也可能是。本專案與 Cadence、Anthropic 都沒有隸屬關係，也沒有得到它們的贊助或背書。

`docs/img` 裡有些圖顯示 Cadence 軟體的畫面或經它讀出的設計資料，或是用 Cadence 軟體的輸出做成（逐檔清單見 [NOTICE](NOTICE)）；其中屬於 Cadence 的內容只作說明用途，不在 Apache License 2.0 的授權範圍內。測試與文件裡引用的 Cadence 訊息文字也一樣。
