# 安裝

需要 Windows、Python 3.9 以上（bridge 本身只用標準函式庫；`tests/` 的離線測試要 Python 3.12 以上）和 Allegro PCB Editor／APD。完整清單見 README 的[系統需求](../README.md#系統需求)，驗證過的版本見[驗證範圍](verification.md)。

下圖是裝好之後，各個檔案放在哪裡。圖上的編號對應下面的第 1 到第 4 步。

![安裝後的檔案位置：.mcp.json 在專案資料夾，ccbridge.il 與 allegro.ilinit 在 pcbenv，enable 在 IO 目錄](img/setup.svg)

## 1. 部署 SKILL 端

請求與回應都放在 IO 目錄 `%USERPROFILE%\.ccbridge\<電腦名>`，`ccbridge.il` 第一次載入時自動建立。能寫入這個目錄的帳號就能在你的 Allegro 裡執行 SKILL，所以它放在你自己的使用者資料夾底下，那裡預設只有你、SYSTEM 與系統管理員寫得進去。先用執行 Allegro 的那個帳號確認你的電腦也是這樣：

```powershell
icacls $env:USERPROFILE
```

帶有 `(F)`、`(M)` 或 `(W)` 的項目應該只有你自己、`NT AUTHORITY\SYSTEM` 與 `BUILTIN\Administrators`。還有別的帳號或群組的話，先請系統管理員處理，不要往下做。只有 `(RX)` 的項目寫不進去，但讀得到請求與回應的內容。已經在用舊版（IO 目錄是 `C:\SPB_Data\ccbridge`）的話，照 [deploy.md](deploy.md) 的「從舊的 IO 目錄升級」做。

接著取得 repo，clone 到你自己的使用者資料夾底下。別的帳號改得了裡面的檔，就能用你的身分執行程式碼；磁碟根目錄底下新建的資料夾，預設同一台電腦的其他帳號也能修改。這個資料夾之後要留著，MCP server 從這裡執行：

```bash
git clone https://github.com/markgoob/allegro-pcb-ccbridge.git
```

把裡面的 `skill/ccbridge.il` 複製到 Allegro 的 SKILL 載入路徑（常見的是 `C:\SPB_Data\pcbenv\`）。先確認要改哪個啟動檔：APD 若在 `pcbenv` 裡有自己的 `apd.ilinit`，就只讀它、不讀 `allegro.ilinit`，這時下面說的 `allegro.ilinit` 都換成 `apd.ilinit`（見 `allegro_cookbook(topic="ilinit")`）。檔案裡有中文註解的話，先看這一步後面的 PowerShell 指令，不要用編輯器重存。

`pcbenv` 裡還沒有 `allegro.ilinit` 的話，建一個只有下面這一行的純文字檔就好，不用備份。已經有的話，先把 `allegro.ilinit` 原樣複製成 `allegro.ilinit.pre-ccbridge` 當備份，再在 `allegro.ilinit` 加一行：

```skill
load("ccbridge.il")
```

`allegro.ilinit` 若混有非 ASCII 位元組（例如 Big5 編碼的註解），不要用編輯器開啟再存檔，整個檔案可能被換成別的編碼。備份之後，改用下面的 PowerShell 指令。它只在檔尾附加這一行，不會重寫原有的內容（路徑換成你的）：

```powershell
[IO.File]::AppendAllText('C:\SPB_Data\pcbenv\allegro.ilinit', "`r`nload(`"ccbridge.il`")`r`n", [Text.Encoding]::ASCII)
```

IO 目錄的路徑由 `allegro_eval.py` 的 `IO_DIR` 和 `ccbridge.il` 的 `ccBridgeDir` 各自算出來，兩邊要一致；要放到別的地方，見 [deploy.md](deploy.md) 的「IO 目錄放在別的地方時」。⚠ `pcbenv` 的權限要另外看：`C:\SPB_Data` 常常沿用寬鬆的繼承權限（例如 `Authenticated Users:(M)`，可用 `icacls C:\SPB_Data\pcbenv` 查看），別的帳號改得了 `ccbridge.il` 或 `allegro.ilinit`，一樣能在你的 Allegro 裡執行程式碼，要不要收緊由你決定。

## 2. 註冊 MCP

專案的 `.mcp.json`：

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

已經有 `.mcp.json` 的話，只把 `allegro` 那一段加進 `mcpServers`。`<repo>` 換成 clone 的位置，路徑用斜線就好，例如 `<你的使用者資料夾>/mcp/allegro-pcb-ccbridge/mcp_server.py`；要用反斜線的話，每一個都要寫成兩個。找不到 `python` 時，`command` 改填 `python.exe` 的完整路徑。

## 3. 讓 Allegro 開始接收請求

`ccbridge.il` 裡有一個輪詢器，啟動後每 700 ms 看一次 IO 目錄有沒有新的請求；文件裡把啟動它叫做「武裝」。在 IO 目錄建一個空檔 `enable`（沒有副檔名），之後每次載入 `ccbridge.il` 都會自動武裝：

```powershell
New-Item -ItemType File -Force "$env:USERPROFILE\.ccbridge\$env:COMPUTERNAME\enable"
```

17.4 一定要武裝：`allegro_sendcmd.exe` 在 17.4 上實測沒有效果，沒武裝的話請求會等到逾時。不想建這個檔，就要每次開 Allegro 都在命令列打一次 `ccbridgewatch`。17.2 的 sendcmd 有效，不武裝也能用，但它失效時請求一樣會等到逾時。

> ⚠ `enable` 不要放進任何會自動同步到其他機器的目錄。武裝過的輪詢器會執行任何丟進 `req.il` 的 SKILL，能寫入 IO 目錄就等於能在你的 Allegro 裡執行程式碼，所以不要放寬 IO 目錄的權限。路徑裡有電腦名，是為了讓漫遊的使用者資料夾不會把 `enable` 帶到另一台去武裝。完整說明見 [deploy.md](deploy.md)。

> ⚠ 同一台電腦同時開著兩個以上載入 ccbridge 的 Allegro 時，只有先取得 `owner.lock` 的那個會執行請求，其他的不會武裝，console 會印一行說明；`allegro_status` 會列出擁有者的 PID。你想改的若是另一塊板，請求仍然會在擁有者開著的那塊板上執行，所以寫入類請求最好指定設計：`allegro_eval` 的 `design` 參數，或命令列的 `--design <板名.brd>`。開著的設計不符時不會執行，回 `NOT RUN`。要換成另一個 Allegro 接手，先在擁有者的命令列打 `ccbridgeunwatch`，再到另一個打 `ccbridgewatch`。兩個 Allegro 都開著時不要用 `allegro_command`：`allegro_sendcmd.exe` 只挑第一個標題含 `Allegro` 的視窗，命令可能送進另一個 session。

## 4. 驗證

重開 Allegro，讓它載入 `ccbridge.il` 並依 `enable` 武裝（不想重開，也可以在 Allegro 命令列打 `skill load("ccbridge.il")`，`enable` 存在時載入就會武裝）。接著重開 Claude Code，跑 `allegro_status`，應該回 `bridge: responding`，同一行裡有 `poller armed`。也可以直接用命令列（這一頁的 `python` 命令都在 repo 根目錄執行）：

```bash
python allegro_eval.py --ping
```

## 5. （選用）建立本機索引

下面兩個索引都由 `indexer.py` 在你的機器上產生，不入庫：

- `api_index.json`：`allegro_api` 靠它判斷 `axl*` 函式在你這一版存不存在。沒有它也能查內建的[函式參考](axl/README.md)，但回覆會註明還沒在執行中的 session 確認。Allegro 開著、bridge 通了之後跑 `python indexer.py --api-index`，它透過 bridge 在執行中的 session 呼叫 `listFunctions("^axl")`，把結果寫成這個檔；IO 目錄不在預設位置時加 `--iodir <dir>`。檔案不存在時，`allegro_api` 會提示怎麼產生。
- `usage_index.json`：`allegro_lib` 與 `allegro_api` 的呼叫點區段要用，內容是你自己 library 的程式碼片段。先把環境變數 `CCBRIDGE_LIB_APD`、`CCBRIDGE_LIB_PCB` 設成你自己 APD 與 PCB SKILL library 資料夾的路徑（沒設的那一個會略過），再跑 `python indexer.py --stats`；Cadence 官方範例會自動找到。

```bash
python indexer.py --api-index
python indexer.py --stats
```

## 6. （選用）提供手冊給 `allegro_guide`

repo 不附 Cadence 的手冊。把你自己取得的手冊檔放進環境變數 `CCBRIDGE_GUIDE_DIR` 指定的資料夾，沒設時是 repo 裡的 `docs/local/`（不入庫）。自訂 `CCBRIDGE_GUIDE_DIR`，或用 `indexer.py --out`、`batchdoc.py --out` 指定輸出位置時，請放在 repo 以外或 `docs/local/` 底下，免得手冊內容或程式庫片段被提交。`python batchdoc.py` 會從本機安裝的 `share/pcb/batchhelp` 整理出批次程式參考，放進同一個資料夾。`allegro_doc`、`allegro_guide` 會把本機 Cadence 安裝與手冊裡的文字經 MCP 交給 AI 模型，使用前請先確認 Cadence 的授權條款與你所屬單位的 AI／資料政策。資料夾裡沒有手冊時，`allegro_guide` 會說明要放什麼、放在哪裡。
