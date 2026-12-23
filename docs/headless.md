# Allegro PCB Editor／APD 17.4 headless 批次執行

不開視窗，也不經過 ccbridge，直接讓 `allegro.exe` 開板檔（PCB 的 `.brd`，或 APD 的 `.mcm`）、跑 SKILL、把輸出留在磁碟上。要一次對很多塊板子做回歸比對、螢幕鎖著、或 bridge 不通時，用這條路。

內容來自實際的批次驗收。環境是 SPB 17.4（S024）、Windows 11、Windows PowerShell 5.1，對數塊大小不一的板子跑了多次，另外跑了隔離探測。APD 的部分是 2026-09-29 補上的，對一個 `.mcm` 複本跑過（見 [1.1](#11-apdmcm)）。17.2（S079）的部分是 2026-09-30 補上的：17.4 存的板 17.2 開不了，要先降版，見 [第 12 節](#12-在-172-上跑同一塊板先用-downrev-存成-172-格式)。

照抄程式碼之前，先知道它們驗證到哪裡：

- **PowerShell 腳本**（launcher、依序執行、分離執行）是把實際用過的版本抽成通用版，再用一支假的 `allegro.exe` 驗過拒絕條件、逾時、同一個 tag 重跑、輸出改名與改名失敗、launcher 內部錯誤、含空白的路徑、環境變數還原與分離執行。launcher 的 APD 分支（`-Apd`、`.mcm`）是後來加的，用真的 Allegro 17.4 S024 跑過 APD 探測、一次 `.mcm` 批次，以及一次 `.brd` 批次（確認 PCB 路徑沒變）。17.2 S079 上用 `-Exe` 跑過一次探測與一次降版後的 `.brd`。之後把防護磁碟機改成沒有預設值的 `-GuardDrive`（沒給就略過防護並印出 `WARNING`，見 [第 6 節](#6-網路磁碟防護)），這次修改的 launcher、`run_set.ps1`、`round.ps1` 只過了 PowerShell 的語法剖析，沒有重跑上面的驗證。
- **SKILL 骨架**同樣從實際跑過的 harness 抽出來，但通用版本身沒有在 Allegro 裡重跑過，只過了 `req_check.py` 的靜態檢查。

路徑一律是佔位符。`D:\work\runs\` 是批次根目錄，`<board>` 是板子名稱，`D:\work\code` 是受測程式碼。要防護的網路磁碟機沒有預設值，用 launcher 的 `-GuardDrive` 明確指定（見 [第 6 節](#6-網路磁碟防護)）。

## 檔案配置

```
D:\work\runs\
├─ launch.ps1                  一次啟動一個 Allegro
├─ run_set.ps1                 同一個 tag 依序跑多塊板
├─ round.ps1                   分離執行的長批次
├─ probe.scr    probe.il       隔離探測
├─ harness.scr  harness.il     SKILL harness
├─ downrev.scr                 17.4 存成 17.2 格式（第 12 節）
├─ run_log.txt                 launcher 每次追加一行
├─ home\pcbenv\allegro.ilinit  隔離用的啟動檔
├─ home\pcbenv\env             從原本的 pcbenv 複製
├─ probe\                      探測的輸出
├─ <board>\<board>.brd         板檔複本（或 APD 的 .mcm），一塊板一個資料夾
└─ <board>_172\<board>_172.brd 降版存成 17.2 的複本，放在自己的資料夾
```

## 1. 命令列

```
allegro.exe -designer -nographic -readonly -s "<script.scr>" "<board.brd>"
```

| 參數 | 作用 |
|---|---|
| `-designer` | 指定產品，**不能省**。少了它 Allegro 會停在「Product Choices」對話框，錯誤訊息卻是 `No licenses available`，看起來像授權不夠，其實不是。`-product help` 實測時什麼都沒印，直接寫 `-designer` 就好 |
| `-nographic` | 不開視窗 |
| `-readonly` | 不寫回板檔 |
| `-s <script.scr>` | 開完板後逐行執行的 console 命令，journal 裡記成 `replay` |
| 最後一個參數 | 板檔。省略時開空白設計，stdout 會印 `Starting new design...` |

`.scr` 一行一個 console 命令。先用 `skill load(...)` 進 SKILL，最後一行 `exit`。SKILL 字串裡的路徑用正斜線。

```
skill load("D:/work/runs/harness.il")
exit
```

### 1.1 APD（`.mcm`）

APD 的設計要換成 APD 的產品：

```
allegro.exe -apd -product adv_package_designer_expert -nographic -readonly -s "<script.scr>" "<design.mcm>"
```

| 參數 | 作用 |
|---|---|
| `-apd` | 以 APD 啟動。開始功能表的「APD+」捷徑指向 `apd.exe`，它只是替 `allegro.exe` 補上 `-apd` 的啟動器，而且轉交參數時會拿掉路徑的引號，含空白的路徑就斷了，所以直接呼叫 `allegro.exe` |
| `-product <名稱>` | 和 PCB 的 `-designer` 一樣**不能省**。只給 `-apd` 會印 `No licenses available, exiting program.` 然後結束 |

產品名稱列在 `<安裝根目錄>\share\pcb\batchhelp\apd.txt`，例如 `Allegro_Adv_Packaging_Plus`、`Allegro_Packaging_Designer_XL_II`、舊版的 `adv_package_designer_expert` 與 `SiP_Layout_XL`。每個產品都要有對應的授權才能用，能用哪一個要實際試：

- 用探測逐一試：`launch.ps1 -Probe -Apd -ApdProduct <名稱>`，能跑到 `PROBE_DONE` 的那個就是可用的。
- 實際拿到的是哪個產品，看 stderr 的版本橫幅（見 [第 7 節](#7-stdoutstderr-與-journal)）。
- 沒有對應授權的產品名稱，Allegro 會印 `No licenses available, exiting program.` 就結束，或在取授權時失敗。

和 PCB 不一樣的地方：

- journal 叫 `apd.jrl`，不是 `allegro.jrl`。
- 類別與子類別名稱不同：etch 類別是 `CONDUCTOR`，板框是 `SUBSTRATE GEOMETRY/DESIGN_OUTLINE`。第 5 節的 harness 骨架沒有處理這件事；受測程式或 harness 要自己用 `axlMapClassName("ETCH")`、`axlConductorTopLayer()`、`axlConductorBottomLayer()` 取得實際名稱，再用 `axlIsLayer` 過濾掉這塊設計沒有的層。
- headless 拿到的產品等級可能和平常 GUI 用的不同。只驗證 SKILL、`pdf out`、film 這類基本功能時沒有差別；要驗證只有高階產品才有的功能，先確認授權。

實測（2026-09-29）：對一個 `.mcm` 複本開檔，再由 harness 做六次 `pdf out`，都正常完成。

## 2. 用 HOME 隔離啟動檔

Allegro 靠 `HOME` 環境變數找 `~/pcbenv/allegro.ilinit`。常見的設定是使用者層級的 `HOME` 指向 Cadence 的資料夾（例如 `C:\SPB_Data`），所以平常用的 ilinit 在每次 headless 啟動時照跑。若 allegro.ilinit 是共用的啟動檔，下面兩件常見的事在無人值守的批次裡都是麻煩。

1. 共用的 `allegro.ilinit` 可能載入額外的程式碼，或開出影響批次執行的對話框。受測版本沒有重新定義到的函式會沿用已載入的版本，測到的是兩個版本的混合。
2. 載入 ccbridge。它的 IO 目錄在 `%USERPROFILE%\.ccbridge\<電腦名>`，不隨 `HOME` 改變。那裡有 `enable` 標記時，先啟動的 headless 行程會取得 `owner.lock`，但 `-nographic` 下計時器不會觸發（17.4 實測，2026-12-23），它佔著擁有權卻不處理請求，之後開的 GUI session 就不能武裝：60 秒內 headless 結束會自動接手（它不會更新 `poller.state`），超過就要在 GUI 打 `ccbridgewatch`。GUI 先開著時，headless 只會被拒絕武裝，不影響 GUI。沒有標記就不會自動輪詢，但額外載入的函式照樣會被載入。

解法是讓 launcher 只對 Allegro 子行程把 `HOME` 指到 `D:\work\runs\home`。APD 讀的是同一個 `~/pcbenv/allegro.ilinit`（隔離的 `pcbenv` 裡沒有 `apd.ilinit` 時），同樣的隔離照樣有效（實測）。這個目錄只放兩個檔：

| 檔案 | 內容 |
|---|---|
| `pcbenv\allegro.ilinit` | 自己寫的，只設一個標記變數，什麼都不載入 |
| `pcbenv\env` | 從原本的 `pcbenv` 複製過來，讓裡面的 `set`（例如 library 路徑）維持原樣 |

`home\pcbenv\allegro.ilinit`

```skill
; Isolated startup for headless runs. Allegro loads this instead of the shared
; allegro.ilinit because the launcher points HOME at D:\work\runs\home.
; Loads nothing on purpose: the -s script loads the harness by absolute path.
HL_ISOLATED_ILINIT = t
printf("HL_ISOLATED_ILINIT loaded\n")
```

Allegro 跑過之後會在這個 `pcbenv` 自己寫出 `allegro.ini` 與 `allegro.mru`，裡面有最近開過的目錄和板檔路徑。這個目錄不要提交進任何 repo。

### 每批次開跑前先跑探測

不帶板檔啟動一次，讓 SKILL 把啟動後的狀態寫下來，確認隔離真的生效。

```powershell
D:\work\runs\launch.ps1 -Probe
```

`probe.scr`

```
skill load("D:/work/runs/probe.il")
exit
```

`probe.il`。把 `SITE_FUNCTION_1` 到 `SITE_FUNCTION_3` 換成只有原本的 ilinit（或它載入的檔案）才會定義的函式，個數不限。

```skill
/*  Isolation probe. Launched with HOME=D:\work\runs\home and no board.
    Records what startup did and did not load. Replace the SITE_FUNCTION_n
    names with functions that only the original allegro.ilinit (or what it
    loads) defines; list as many as you like.                                */
_pl = outfile(getShellEnvVar("HL_LOG") "a")
when( _pl
    fprintf(_pl "==== probe %s ====\n" getCurrentTime())
    fprintf(_pl "HOME=%s\n" getShellEnvVar("HOME"))
    fprintf(_pl "isolated ilinit marker bound=%L\n" boundp('HL_ISOLATED_ILINIT))
    foreach( _fn list('SITE_FUNCTION_1 'SITE_FUNCTION_2 'SITE_FUNCTION_3)
        fprintf(_pl "%s callable=%L\n" get_pname(_fn) isCallable(_fn))
    )
    /* HL_GUARD is the guard drive root (e.g. "Z:/"), or unset when launch.ps1
       ran without -GuardDrive. Unset means skipped, never a pass.            */
    _pg = getShellEnvVar("HL_GUARD")
    if( stringp(_pg) && strlen(_pg) > 0 then
        fprintf(_pl "guard %s reachable=%L\n" _pg isDir(_pg))
    else
        fprintf(_pl "WARNING: HL_GUARD not set, drive guard skipped\n")
    )
    fprintf(_pl "skillPath=%L\n" getSkillPath())
    fprintf(_pl "PROBE_DONE\n")
    close(_pl)
)
t
```

下面四項都符合才算通過，另外確認探測結束後沒有殘留的行程或對話框。有給 `-GuardDrive` 時，同檔的 `guard ... reachable` 應該是 `nil`；寫著 `WARNING: HL_GUARD not set` 時，代表這次沒有檢查防護磁碟機，不算通過。第一次探測的檔名是 `probe_harness.txt`、`probe_stdout.txt`，再跑一次會變成 `probe_2_*`，依此類推。

| 看哪裡 | 應該是 |
|---|---|
| `probe\probe_harness.txt` 的 `isolated ilinit marker bound` | `t` |
| 同檔每一行 `<函式名> callable` | 全部 `nil` |
| 同檔的 `skillPath` | 含 `D:/work/runs/home/pcbenv`，不含原本的 pcbenv |
| `probe\probe_stdout.txt` | 沒有共用啟動檔印出的訊息，也沒有 ccbridge 訊息 |

實測通過時的輸出如下，路徑、時間、函式名與防護磁碟機已換成本文的佔位符（`<X:>`、`<date>`），防護那一行也改成現在骨架的格式。探測一次約 8 秒。

`probe_harness.txt`

```
==== probe <date> ====
HOME=D:\work\runs\home
isolated ilinit marker bound=t
SITE_FUNCTION_1 callable=nil
SITE_FUNCTION_2 callable=nil
SITE_FUNCTION_3 callable=nil
guard <X:>/ reachable=nil
skillPath=("." "D:/work/runs/home/pcbenv" "<安裝根目錄>/share/local/pcb/skill" "<安裝根目錄>/share/pcb/etc")
PROBE_DONE
```

`probe_stdout.txt`

```
Loading axlcore.cxt
HL_ISOLATED_ILINIT loaded
Starting new design...
t
```

## 3. PowerShell launcher

`launch.ps1` 一次只啟動一個 Allegro。寫法上有幾條不能省：

- 用 `Start-Process -PassThru`，stdout 與 stderr 各導到一個檔，再 `WaitForExit(毫秒)`，逾時就 `Stop-Process`。
- **不要用 `-Wait`。** 原本的 ilinit 若帶出對話框，它可能活得比 Allegro 久，`-Wait` 會連它一起等，批次就停在那裡。隔離之後照理不會有這個對話框，但 launcher 不必賭這件事。
- 參數用環境變數傳。在 `Start-Process` 之前設好，子行程會繼承，SKILL 用 `getShellEnvVar("NAME")` 讀。路徑先換成正斜線。
- 子行程一啟動就把環境變數還原。`$env:` 改的是整個 PowerShell 行程，不還原的話，同一個 shell 接下來跑的 git 也會跑去 `D:\work\runs\home` 找 `.gitconfig`。
- Windows PowerShell 5.1 的 `-ArgumentList` 只是用空白把陣列接起來，含空白的路徑要自己加引號。
- 實測時 `$p.ExitCode` 每次都是空的。同樣的寫法換成假程式也是空的，在 `Start-Process` 之後立刻讀一次 `$p.Handle` 就拿得到，所以空值應該出在 PowerShell 這邊。不過 allegro.exe 的結束碼沒有文件說明，成敗仍然看 harness log 的 `HARNESS_DONE completed=t`，結束碼只記進 `run_log.txt` 備查。
- APD：板檔資料夾裡放的是 `.mcm` 就自動改用 `-apd -product <ApdProduct>`（見 [1.1](#11-apdmcm)），journal 是 `apd.jrl`。探測沒有板檔可看，要加 `-Apd` 才會用 APD 的參數。直接呼叫 `allegro.exe`，不要經過 `apd.exe`：它不會等 Allegro 結束，`WaitForExit` 等到的是它自己。

- 防護磁碟機沒有預設值。沒給 `-GuardDrive` 時不做防護檢查，launcher 在輸出與 `run_log.txt` 各記一行 `WARNING`（`GUARD SKIPPED`），也不把 `HL_GUARD` 傳給 SKILL；給了卻不是 `Z:` 這種「一個字母加冒號」的格式，直接以結束碼 7 停下。空字串或寫錯的代號不會被當成「磁碟機不在」而默默通過。

開跑前遇到結束碼 3、4、5 的狀況就不啟動 Allegro。同一次執行寫出的檔案共用一個名字，第一次是 tag 本身，同一個 tag 重跑時變成 `<tag>_2`、`<tag>_3`，stdout、stderr、harness log、輸出資料夾與 journal 一起編號，不會蓋掉前一次的任何檔案。傳給 SKILL 的 `HL_TAG` 仍然是原本的 tag。

| 結束碼 | 意思 | `run_set.ps1` 怎麼處理 |
|---|---|---|
| 0 | 找到標記 | 繼續 |
| 1 | 跑完了，但這次的 harness log 裡沒有標記 | 繼續，算這塊板自己的問題 |
| 2 | 逾時，已經 `Stop-Process` | 停 |
| 3 | 有給 `-GuardDrive`，而且開跑前防護磁碟機連得到 | 停 |
| 4 | 輸出資料夾已經存在 | 停 |
| 5 | 沒給 `BoardDir`，或它不存在、不在 `RunsRoot` 底下、裡面的 `.brd`／`.mcm` 加起來不是剛好一個 | 停 |
| 6 | 有給 `-GuardDrive`，而且跑完後防護磁碟機連得到 | 停 |
| 7 | launcher 本身出錯，例如找不到 `allegro.exe`，或 `-GuardDrive` 的格式不對。`run_log.txt` 會記一行 `LAUNCHER ERROR`，環境變數照樣還原 | 停 |

`run_set.ps1` 連 launcher 都叫不起來時記成 99，同樣停下。

`launch.ps1`

```powershell
# Allegro PCB Editor / APD 17.4 headless launcher (Windows PowerShell 5.1).
# One Allegro process per call. Run one Allegro at a time.
#
#   launch.ps1 -Probe                                              isolation probe, no board
#   launch.ps1 -Probe -Apd [-ApdProduct <name>]                    the same probe as APD
#   launch.ps1 -BoardDir D:\work\runs\<board> -Tag base -CodeDir D:\work\code -GuardDrive <X:>
#     (<board> holds one .brd, or one .mcm, which is run as APD)
#
# -GuardDrive has no default. Without it the drive guard is skipped and a WARNING
# line says so (here and in run_log.txt); it is never treated as a pass.
#
# Exit codes: 0 marker found   1 ran, no marker   2 timeout
#             3 guard drive reachable before launch   4 output dir already there
#             5 bad BoardDir   6 guard drive reachable after the run
#             7 launcher error (including a malformed -GuardDrive)
param(
    [switch]$Probe,
    [string]$BoardDir   = '',
    [string]$Tag        = 'run',
    [string]$CodeDir    = '',
    [int]   $TimeoutSec = 900,
    [string]$RunsRoot   = 'D:\work\runs',
    [string]$Exe        = 'C:\Cadence\Cadence_SPB_17.4-2019\tools\bin\allegro.exe',   # adjust to your install
    [string]$GuardDrive = '',                            # e.g. 'Z:'; empty = guard skipped, with a WARNING
    [string]$OutDirName = 'json_file',
    [switch]$Apd,                                        # probe as APD; .mcm boards are APD anyway
    [string]$ApdProduct = 'adv_package_designer_expert'  # see share\pcb\batchhelp\apd.txt
)
$ErrorActionPreference = 'Stop'
$runLog = $null
$who    = if ($Probe) { 'probe' } elseif ($BoardDir) { "$(Split-Path -Leaf $BoardDir)/$Tag" } else { "(no BoardDir)/$Tag" }

# Any unexpected error ends here with 7, so it is never mistaken for 1 ("ran, no marker").
# A pending finally block still runs first, so the environment is restored.
trap {
    $msg = $_.Exception.Message
    if ($runLog) {
        try { Add-Content -LiteralPath $runLog -Encoding UTF8 -Value "$((Get-Date).ToString('yyyy-MM-dd HH:mm:ss'))`t$who`tLAUNCHER ERROR`t$msg" } catch {}
    }
    Write-Output "$who LAUNCHER ERROR: $msg"
    exit 7
}

$RunsRoot = (Resolve-Path -LiteralPath $RunsRoot).Path
$runLog   = Join-Path $RunsRoot 'run_log.txt'

# The guard drive is an explicit parameter. A malformed value stops here (the trap gives exit 7)
# instead of being tested as a path: Test-Path on '\' would check the current drive.
$guardOn = [bool]$GuardDrive
if ($guardOn -and $GuardDrive -notmatch '^[A-Za-z]:$') {
    throw "-GuardDrive must be a drive letter with a colon, such as Z:, not '$GuardDrive'"
}

function ConvertTo-SkillPath([string]$p) { $p -replace '\\', '/' }
function Write-RunLog([string]$line) { Add-Content -LiteralPath $runLog -Value $line -Encoding UTF8 }
# PCB needs -designer, APD needs -apd plus a licensed -product; without them Allegro
# stops at "Product Choices" or prints "No licenses available" and exits.
# Call it as @(Get-ProductArgs ...): a one-element result comes back as a plain
# string, and string + array would glue the arguments into one.
function Get-ProductArgs([bool]$isApd) {
    if ($isApd) { @('-apd', '-product', $ApdProduct) } else { @('-designer') }
}

function Test-GuardDrive {
    if (-not $guardOn) { return @{ path = 'n/a'; mapping = 'n/a'; any = $false } }
    $path = Test-Path -LiteralPath "$GuardDrive\"
    # Redirect inside cmd: a PowerShell-side 2>$null on a native exe can throw under 'Stop' in 5.1.
    $net  = cmd /c "net use 2>nul"
    $map  = [bool]($net | Select-String -Pattern "\s$([regex]::Escape($GuardDrive))\s")
    @{ path = $path; mapping = $map; any = ($path -or $map) }
}

$stamp = (Get-Date).ToString('yyyy-MM-dd HH:mm:ss')

if (-not $guardOn) {
    Write-RunLog "$stamp`t$who`tWARNING`tGUARD SKIPPED: no -GuardDrive given, network drive not checked"
    Write-Output "$who WARNING: no -GuardDrive given; network drive guard skipped"
}
$pre = Test-GuardDrive
if ($pre.any) {
    Write-RunLog "$stamp`t$who`tREFUSED`t$GuardDrive reachable before launch (path=$($pre.path) mapping=$($pre.mapping))"
    Write-Output "$who REFUSED: $GuardDrive reachable before launch"
    exit 3
}

if ($Probe) {
    $tag = 'probe'
    $dir = Join-Path $RunsRoot 'probe'
    New-Item -ItemType Directory -Force -Path $dir | Out-Null
    $scr = Join-Path $RunsRoot 'probe.scr'
    $isApd   = [bool]$Apd
    $argList = @(Get-ProductArgs $isApd) + @('-nographic', '-readonly', '-s', "`"$scr`"")
    $marker  = 'PROBE_DONE'
} else {
    $tag = $Tag
    if (-not $BoardDir -or -not (Test-Path -LiteralPath $BoardDir -PathType Container)) {
        Write-Output "$who REFUSED: BoardDir not found"; exit 5
    }
    $dir = (Resolve-Path -LiteralPath $BoardDir).Path
    # Outputs land next to the board, so only ever run on a copy under RunsRoot.
    if (-not $dir.StartsWith("$RunsRoot\", [StringComparison]::OrdinalIgnoreCase)) {
        Write-Output "$who REFUSED: BoardDir is not under $RunsRoot"; exit 5
    }
    $brds = @(Get-ChildItem -LiteralPath $dir -File | Where-Object { $_.Extension -in '.brd', '.mcm' })
    if ($brds.Count -ne 1) {
        Write-Output "$who REFUSED: expected one .brd or .mcm, found $($brds.Count)"; exit 5
    }
    $isApd = [bool]$Apd -or $brds[0].Extension -eq '.mcm'
    if (Test-Path -LiteralPath (Join-Path $dir $OutDirName)) {
        Write-RunLog "$stamp`t$who`tREFUSED`t$OutDirName already exists"
        Write-Output "$who REFUSED: $OutDirName already exists"; exit 4
    }
    $scr = Join-Path $RunsRoot 'harness.scr'
    # 5.1 joins -ArgumentList with spaces and adds no quotes: quote paths yourself.
    $argList = @(Get-ProductArgs $isApd) + @('-nographic', '-readonly', '-s', "`"$scr`"", "`"$($brds[0].FullName)`"")
    $marker  = 'HARNESS_DONE completed=t'
}
$jrl = if ($isApd) { 'apd.jrl' } else { 'allegro.jrl' }   # APD names its journal after itself

# One name for everything this run writes. Rerunning a tag gives <tag>_2, <tag>_3 ... and overwrites nothing.
$run = $tag; $n = 2
while (@("$($run)_stdout.txt", "$($run)_stderr.txt", "$($run)_harness.txt", "$($run)_$jrl", "out_$run") |
         Where-Object { Test-Path -LiteralPath (Join-Path $dir $_) }) {
    $run = "$($tag)_$n"; $n++
}
$who = if ($Probe) { $run } else { "$(Split-Path -Leaf $dir)/$run" }
$harnessLog = Join-Path $dir "$($run)_harness.txt"

# Parameters reach SKILL as environment variables; getShellEnvVar("NAME") reads them.
$childEnv = [ordered]@{
    HOME      = (Join-Path $RunsRoot 'home')      # Allegro finds pcbenv\allegro.ilinit through HOME
    HL_TAG    = $tag
    HL_LOG    = (ConvertTo-SkillPath $harnessLog)
    HL_CODE   = (ConvertTo-SkillPath $CodeDir)
    HL_EXPECT = ((ConvertTo-SkillPath $dir).TrimEnd('/') + '/')
    HL_GUARD  = $(if ($guardOn) { "$GuardDrive/" } else { '' })   # '' removes it: the harness then skips the guard
}
$saved = @{}
foreach ($k in $childEnv.Keys) {
    $saved[$k] = [Environment]::GetEnvironmentVariable($k, 'Process')
    [Environment]::SetEnvironmentVariable($k, $childEnv[$k], 'Process')
}

$out = Join-Path $dir "$($run)_stdout.txt"
$err = Join-Path $dir "$($run)_stderr.txt"
$t0  = Get-Date
try {
    # No -Wait: a dialog started by a site allegro.ilinit can outlive Allegro, and -Wait waits for it too.
    $p = Start-Process -FilePath $Exe -WorkingDirectory $dir -ArgumentList $argList `
            -RedirectStandardOutput $out -RedirectStandardError $err -PassThru
    $null = $p.Handle   # without this, 5.1 leaves $p.ExitCode empty after WaitForExit
} finally {
    # The child has its own copy by now. Do not leave this shell with HOME pointing at runs\home.
    foreach ($k in $saved.Keys) { [Environment]::SetEnvironmentVariable($k, $saved[$k], 'Process') }
}

$timedOut = -not $p.WaitForExit($TimeoutSec * 1000)
if ($timedOut) {
    try { Stop-Process -Id $p.Id -Force } catch {}
    [void]$p.WaitForExit(15000)   # Stop-Process does not wait; let the files go before renaming
}
$elapsed = [int]((Get-Date) - $t0).TotalSeconds
$post = Test-GuardDrive

# Rename, never delete. A failed rename (a process still has its current directory inside,
# WinError 5/32) is logged and reported instead of stopping here; the files keep their names.
$renamed = @(); $renameErrors = @()
foreach ($item in @(@{ from = $OutDirName;   to = "out_$run" },
                    @{ from = $jrl;          to = "$($run)_$jrl" })) {
    $src = Join-Path $dir $item.from
    if (-not (Test-Path -LiteralPath $src)) { continue }
    try {
        Rename-Item -LiteralPath $src -NewName $item.to
        $renamed += $item.to
    } catch {
        $renameErrors += "$($item.from): $($_.Exception.Message)"
    }
}

# The harness marker is the verdict; allegro.exe's own exit code is logged for information only.
$procExit = if ($timedOut) { 'n/a' } else { $p.ExitCode }
$marked = (Test-Path -LiteralPath $harnessLog) -and
          [bool](Select-String -LiteralPath $harnessLog -SimpleMatch -Pattern $marker -Quiet)
$code = if ($timedOut) { 2 } elseif ($post.any) { 6 } elseif (-not $marked) { 1 } else { 0 }

Write-RunLog ("$stamp`t$who`texit=$code`tproc_exit=$procExit`telapsed_s=$elapsed`ttimeout=$timedOut`tmarker=$marked`t" +
              "guard=$(if ($guardOn) { $GuardDrive } else { 'SKIPPED' })`tguard_post=$($post.any) (path=$($post.path) mapping=$($post.mapping))`trenamed=$($renamed -join ',')" +
              $(if ($renameErrors) { "`tRENAME FAILED`t$($renameErrors -join ' | ')" } else { '' }))
Write-Output ("$who exit=$code elapsed_s=$elapsed marker=$marked guard_post=$($post.any)" +
              $(if ($renameErrors) { ' RENAME FAILED' } else { '' }))
exit $code
```

### 依序跑多塊板

`run_set.ps1`

```powershell
# One tag across several board copies, strictly one after another.
param(
    [Parameter(Mandatory = $true)] [string]  $Tag,
    [Parameter(Mandatory = $true)] [string[]]$BoardDirs,
    [string]$CodeDir = '',
    [string]$ApdProduct = 'adv_package_designer_expert',  # used for .mcm boards; see 1.1
    [string]$GuardDrive = ''                              # passed to launch.ps1; empty = guard skipped, with a WARNING
)
foreach ($d in $BoardDirs) {
    try {
        $line = & (Join-Path $PSScriptRoot 'launch.ps1') -BoardDir $d -Tag $Tag -CodeDir $CodeDir -ApdProduct $ApdProduct -GuardDrive $GuardDrive
        $code = $LASTEXITCODE
    } catch {
        $line = "$d launcher error: $_"; $code = 99
    }
    Write-Output $line
    # 1 (no marker) is one board's problem; timeouts, refusals, drive alarms and launcher errors stop the set.
    if ($code -ge 2) { Write-Output "STOPPING run set: launcher exit $code"; break }
}
Write-Output "RUN SET DONE: $Tag"
```

板子路徑含 `<`、`>` 時要加引號，PowerShell 會把沒加引號的 `<` 當成運算子。

```powershell
D:\work\runs\run_set.ps1 -Tag base -CodeDir D:\work\code -GuardDrive '<X:>' -BoardDirs 'D:\work\runs\<board1>', 'D:\work\runs\<board2>'
```

板子裡有 `.mcm`、而機器上拿得到授權的 APD 產品不是預設的 `adv_package_designer_expert` 時，加 `-ApdProduct <名稱>`；它會一路傳給 `launch.ps1`（`round.ps1` 也有同名參數）。`-GuardDrive` 也一樣一路傳下去，沒給就整批略過防護，每塊板的輸出都會有一行 `WARNING`。

### 超過 10 分鐘的批次改成分離執行

長批次不要塞在有逾時的工具呼叫裡，例如 Claude Code 的命令工具最多等 10 分鐘。改用分離的 PowerShell 跑 `round.ps1`，它把進度一行一行追加到 `<Tag>_output.txt`，最後寫 `ROUND DONE` 或 `ROUND ABORTED`。`-File` 傳不了陣列，所以板子清單和每個 tag 對應的程式碼目錄直接寫在腳本裡。

```powershell
Start-Process powershell.exe -WindowStyle Hidden -ArgumentList @(
    '-NoProfile', '-ExecutionPolicy', 'Bypass',
    '-File', '"D:\work\runs\round.ps1"', '-Tag', 'round1', '-GuardDrive', '<X:>')
```

人工看進度用 `Get-Content -Wait`。在 Claude Code 裡則用 Monitor 等檔案出現 `ROUND DONE` 或 `ROUND ABORTED`，不要反覆輪詢。

```powershell
Get-Content D:\work\runs\round1_output.txt -Wait -Tail 20
```

`round.ps1`

```powershell
# Long batch, meant to run detached. Progress goes to <Tag>_output.txt, one line at a time.
param([string]$Tag = 'round1', [string]$ApdProduct = 'adv_package_designer_expert', [string]$GuardDrive = '')
$BoardDirs = @('D:\work\runs\<board1>', 'D:\work\runs\<board2>')
$Plan = [ordered]@{ base = 'D:\work\code-base'; new = 'D:\work\code-new' }   # tag -> code under test

$outFile = Join-Path $PSScriptRoot "$($Tag)_output.txt"
function Say([string]$s) { Add-Content -LiteralPath $outFile -Value $s -Encoding UTF8 }

Say "ROUND START $Tag $((Get-Date).ToString('yyyy-MM-dd HH:mm:ss'))"
foreach ($t in $Plan.Keys) {
    $stopped = $false
    & (Join-Path $PSScriptRoot 'run_set.ps1') -Tag $t -BoardDirs $BoardDirs -CodeDir $Plan[$t] -ApdProduct $ApdProduct -GuardDrive $GuardDrive | ForEach-Object {
        Say "$_"
        if ("$_" -like 'STOPPING run set*') { $stopped = $true }
    }
    if ($stopped) { Say "ROUND ABORTED $Tag"; exit 1 }
}
Say "ROUND DONE $Tag $((Get-Date).ToString('yyyy-MM-dd HH:mm:ss'))"
```

## 4. 輸出落在板檔旁邊

`getWorkingDir()` 回傳的是板檔所在的目錄，不是啟動時的工作目錄。工具寫出的 `./json_file/`、`allegro.jrl`（APD 是 `apd.jrl`），還有受測程式跑 DRC 時的 `batch_drc.log`（舊的會被 Allegro 改名成 `batch_drc.log,1`、`batch_drc.log,2`），全都落在板檔旁邊。因此：

1. 板檔先複製到 `D:\work\runs\<board>\`，一塊板一個資料夾，**永遠不要對原始專案資料夾跑**。複製完用 `Get-FileHash` 記下 SHA-256，事後可以證明複本沒被動過。launcher 會拒絕不在 `RunsRoot` 底下的板檔資料夾。
2. 每次開跑前確認輸出資料夾不存在，launcher 遇到會回 4。
3. 跑完把輸出資料夾與 journal 改名成這次執行的名字（`out_<run>`、`<run>_allegro.jrl` 或 `<run>_apd.jrl`），不要刪。stdout、stderr 與 harness log 一開始就用同一個名字，所以同一個 tag 重跑也不會蓋掉前一次。

`allegro.jrl`（APD 是 `apd.jrl`）開頭記著主機名稱、使用者名稱與完整命令列。貼到 issue 或放進 repo 之前先清掉。

## 5. SKILL harness

骨架照這幾條寫：

- 參數全從環境變數讀：`HL_CODE`、`HL_EXPECT`、`HL_LOG`、`HL_TAG`，以及有給 `-GuardDrive` 時才有的 `HL_GUARD`。
- 先記 `axlGetDrawingName()`，不是預期的複本就中止。板子沒開成功時是未命名的設計，很多 axl 函式會靜靜回 nil，看起來像跑完了。
- 受測程式碼用絕對路徑重新載入，順序照 `allegro.ilinit`。console 印出 `function X redefined` 是正常的。同一個 session 也可以先載舊版跑一次、再載新版跑一次，做 A/B 比對。
- 原本這裡建議把 `axlMeterCreate`、`axlMeterUpdate`、`axlMeterDestroy`、`axlHttp` 換成空函式，以免 `-nographic` 下卡住。之後的實測推翻了這個做法：`putd` 換不掉 axl 內建函式（回 nil，或報 `given function is internal and can not be redefined`），變數指派只影響經由變數呼叫的程式（骨架註解也這樣寫），所以下面骨架裡的 `hl_stub_interactive` 對這四支不起作用；`axlMeter*` 在 `-nograph` 下實測照常運作、不會卡（17.4 S024／25.1，2026-11）。要攔截內建函式的呼叫，改用 shim 換掉受測檔的呼叫點，見 `allegro_cookbook(topic="test")`。
- 入口呼叫包在 `errset(... t)` 裡，失敗時把 `errset.errset` 寫進 log。
- 故障注入用 `putd('someFunction nil)`。之後呼叫到它的地方會直接出錯，拿來測錯誤路徑。
- 有 `HL_GUARD` 時，呼叫前後各查一次 `isDir(HL_GUARD)`，呼叫前就連得到就中止；沒有時在 log 與 console 各寫一行 `WARNING`，表示這次略過防護。
- 最後寫 `HARNESS_DONE completed=t`，launcher 靠這行判定成敗。

`harness.scr`

```
skill load("D:/work/runs/harness.il")
exit
```

`harness.il`

```skill
/*  Headless harness skeleton. Environment variables set by launch.ps1:
      HL_CODE     directory holding the code under test (forward slashes)
      HL_EXPECT   directory the open drawing must be in, e.g. D:/work/runs/<board>/
      HL_LOG      harness log file (appended)
      HL_TAG      run label; also selects variants such as fault injection
      HL_GUARD    guard drive root such as Z:/, unset when launch.ps1 ran
                  without -GuardDrive; unset means the guard is skipped

    Rename MY_ENTRY, SOME_INTERNAL_FUNCTION and the file list to your tool.   */

HL_LOGFILE = getShellEnvVar("HL_LOG")

defun( hl_log (fmt @rest args)
    prog( (_p)
        _p = outfile(HL_LOGFILE "a")
        when( _p
            apply('fprintf append(list(_p fmt) args))
            close(_p)
        )
        return(t)
    )
)

/*  Stubs that do nothing: under -nographic a progress meter or a browser launch can
    block. Assignment covers callers that go through the variable; putd replaces
    the function itself. errset because a redefinition may be refused.        */
defun( hl_stub_interactive ()
    prog( ()
        axlMeterCreate  = lambda((@rest _a) t)
        axlMeterUpdate  = lambda((@rest _a) t)
        axlMeterDestroy = lambda((@rest _a) t)
        axlHttp         = lambda((@rest _a) t)
        errset(putd('axlMeterCreate  lambda((@rest _a) t)) nil)
        errset(putd('axlMeterUpdate  lambda((@rest _a) t)) nil)
        errset(putd('axlMeterDestroy lambda((@rest _a) t)) nil)
        errset(putd('axlHttp         lambda((@rest _a) t)) nil)
        return(t)
    )
)

/*  Guard drive root from HL_GUARD, or nil when it is not set. nil means the
    guard is skipped and the log says so; it never counts as a pass.        */
defun( hl_guard_root ()
    let( (_g)
        _g = getShellEnvVar("HL_GUARD")
        if( stringp(_g) && strlen(_g) > 0 then _g else nil)
    )
)

defun( hl_run ()
    prog( (_code _tag _expect _dn _dnNorm _ok _loadOk _f _outDir _guard)
        _code   = getShellEnvVar("HL_CODE")
        _tag    = getShellEnvVar("HL_TAG")
        _expect = lowerCase(or(getShellEnvVar("HL_EXPECT") ""))
        hl_log("==== harness start %s tag=%L ====\n" getCurrentTime() _tag)
        hl_log("HOME=%L\n" getShellEnvVar("HOME"))
        hl_log("isolation: MY_ENTRY callable before load = %L\n" isCallable('MY_ENTRY))

        /* A board that failed to open leaves an unnamed design, and many axl calls
           then return nil without complaint. Refuse anything but the run copy. */
        _dn = axlGetDrawingName()
        hl_log("drawing=%L\n" _dn)
        _dnNorm = lowerCase(buildString(parseString(or(_dn "") "\\") "/"))
        unless( stringp(_dn) && strlen(_expect) > 0 && index(_dnNorm _expect)
            hl_log("ABORT: drawing is not under %s\n" _expect)
            hl_log("HARNESS_DONE aborted=drawing\n")
            return(nil)
        )

        /* Absolute paths, in the same order allegro.ilinit uses.
           "function X redefined" on the console is expected. */
        _loadOk = t
        foreach( _f list("common.il" "helpers.il" "my_tool.il")
            _ok = errset(load(strcat(_code "/" _f)) t)
            if( _ok then
                hl_log("load %s -> ok\n" _f)
            else
                _loadOk = nil
                hl_log("load %s -> ERROR %L\n" _f errset.errset)
            )
        )
        hl_log("all loads ok = %L\n" _loadOk)
        unless( _loadOk
            hl_log("HARNESS_DONE aborted=load\n")
            return(nil)
        )

        /* After the loads, so the stubs are the definitions left in effect. */
        hl_stub_interactive()

        /* Fault injection: once undefined, later calls raise inside MY_ENTRY. */
        when( _tag == "fault"
            putd('SOME_INTERNAL_FUNCTION nil)
        )

        _guard = hl_guard_root()
        if( _guard then
            hl_log("guard_before_call=%L (%s)\n" isDir(_guard) _guard)
            when( isDir(_guard)
                hl_log("ABORT: guard drive %s reachable\n" _guard)
                hl_log("HARNESS_DONE aborted=guard\n")
                return(nil)
            )
        else
            hl_log("WARNING: HL_GUARD not set, drive guard skipped\n")
            printf("WARNING: HL_GUARD not set, drive guard skipped\n")
        )

        hl_log("call_start=%s\n" getCurrentTime())
        _ok = errset(MY_ENTRY() t)
        hl_log("call_end=%s\n" getCurrentTime())
        if( _ok then
            hl_log("MY_ENTRY(): completed\n")
        else
            hl_log("MY_ENTRY(): ERROR %L\n" errset.errset)
        )
        when( _guard
            hl_log("guard_after_call=%L\n" isDir(_guard))
        )

        /* getWorkingDir() is the board's directory, not the launch directory. */
        _outDir = strcat(getWorkingDir() "/json_file")
        hl_log("outputs=%L\n" if(isDir(_outDir) getDirFiles(_outDir) 'none))
        hl_log("HARNESS_DONE completed=%L\n" and(_ok t))
        return(t)
    )
)

hl_run()
t
```

log 範例如下，`<X:>` 是防護磁碟機，其他角括號內的文字都是佔位符。

```
==== harness start <date> ====
config=<name> board=<board>
HOME=D:\work\runs\home
isolation: <entry> callable before load = nil
drawing="D:/work/runs/<board>/<board>.brd"
load <file1>.il -> ok
load <file2>.il -> ok
all loads ok = t
guard_before_call=nil (<X:>/)
call_start=<date>
call_end=<date>
<entry>(): completed
guard_after_call=nil
json_file=("." ".." "<output>.json")
HARNESS_DONE completed=t
```

## 6. 網路磁碟防護

受測工具可能把輸出複製到網路共用資料夾，測試產物就會寫到不該寫的地方，防護磁碟機的檢查就是用來抓這種情況。所以開跑前先卸載，前後都檢查。

- 防護磁碟機是明確的參數，沒有預設值：launcher 用 `-GuardDrive`（例如 `-GuardDrive Z:`，換成你要防的那個磁碟機代號），再以環境變數 `HL_GUARD` 傳給 SKILL。沒給時 launcher 與 harness 都略過防護，並各印一行 `WARNING`，這不代表防護通過。格式不對時 launcher 以結束碼 7 停下，不會拿寫錯的代號去測。
- SKILL 端在呼叫前後查 `isDir(HL_GUARD)`。
- launcher 端 `Test-Path <X:>\` 與 `net use` 清單裡的 `<X:>` 兩個都查。對應還留著但目前斷線時，`Test-Path` 回 `False`，只看它會漏掉。
- 卸載要在 PowerShell 或 cmd 裡跑，不要在 Git Bash 裡跑。MSYS 會把 `/delete`、`/y` 當成路徑轉換掉，`net use` 拿到錯的參數，回 `System error 85`（The local device name is already in use）。

  ```
  net use <X:> /delete /y
  ```

- 跑完再接回。實際的 UNC 路徑依環境而定。

  ```
  net use <X:> \\<主機>\<共用>
  ```

## 7. stdout、stderr 與 journal

`<tag>_stdout.txt` 裡會看到這些：

- `Loading axlcore.cxt`，有板檔時還有 `Loading skillExt.cxt`
- 隔離 ilinit 的 `printf`
- `Opening existing design...`（有板檔）或 `Starting new design...`（沒有）。17.2 開 17.4 存的板時兩行都會印，板子沒開成，見 [第 12 節](#12-在-172-上跑同一塊板先用-downrev-存成-172-格式)
- `E- No command active`。實測每次都有，也都正常跑完，可以不理
- harness 與受測程式的 `printf`、`axlMsgPut`
- 最後一行 `t`，是 `.scr` 裡 `skill load(...)` 的回傳值

`<tag>_stderr.txt` 只有版本橫幅，第一行是 `Allegro PCB Designer 17.4 S024 Windows SPB 64-bit Edition`，後面接版權行。APD 是 `Allegro Package Designer L 17.4 S024 ...`（`-product adv_package_designer_expert` 時），從這一行就看得出實際拿到的是哪個產品。

`allegro.jrl`（APD 是 `apd.jrl`）每一行是「前綴 (hh:mm:ss) 內容」，時間是 Allegro 啟動後經過的時間，不是時鐘時間。`axlMsgPut` 的訊息在 stdout 與 jrl 各出現一次。實測看到的前綴：

| 前綴 | 內容 |
|---|---|
| `\t` | `axlMsgPut` 的輸出、`Performing DRC...`、journal 起訖 |
| `\i` | 執行的命令，例如 `replay '...'`、`skill '...'`、`exit` |
| `\d` | `Design opened: ...` |
| `\e` | 錯誤，例如 `No command active` |
| 三個空白 | 直接印到 console 的文字，例如 `Loading axlcore.cxt`、ilinit 的 `printf`、`load()` 的回傳值 |

## 8. SKILL 字串與 PCRE

- `pcreMatchp("[\\x00-\\x08\\x0B\\x0C\\x0E-\\x1F]" s)` 可以用。SKILL 字串字面值裡的 `\\` 變成一個反斜線，PCRE 再把 `\xHH` 解成字元。
- `"a\001b"` 這種八進位跳脫會產生真的控制字元。拿它測上面的 pattern，`"a\001b"` 命中，`"a\tb"` 不命中，因為 TAB 是 0x09，不在範圍內。

## 9. 時間與 license

- 每次的時間含開板，其餘主要看受測工具做了什麼，例如會不會跑 DRC。
- 一份授權同時只能給一個 Allegro 用，批次要依序跑。前一個實例卡住就先關掉，再跑下一個。
- 開跑前先確認 `tasklist | findstr /i allegro` 沒有輸出。如果有別的批次在跑，等它的 `<Tag>_output.txt` 最後一行出現 `ROUND DONE` 或 `ROUND ABORTED`。
- APD 要的是 APD 產品的授權。產品名稱沒有對應的授權時，Allegro 印 `No licenses available, exiting program.` 就結束。

## 10. 有行程待在裡面的資料夾不能改名

只要有任何行程的目前目錄在某個資料夾或它的子資料夾裡，那個資料夾就改不了名，會得到 WinError 5 或 32。整理 run 資料夾之前先把 shell `cd` 出來，或改用複製。launcher 把 Allegro 的工作目錄設在板檔資料夾，要等 Allegro 和它帶出來的行程都結束才能改。逾時被 `Stop-Process` 的情況，launcher 會再等最多 15 秒讓行程真正結束才改名。

輸出改名仍然失敗時，launcher 不會中止。它在 `run_log.txt` 與輸出行加上 `RENAME FAILED`，檔案留在原名。輸出資料夾沒改掉的話，下一次對同一塊板開跑會因為它還在而被拒絕（結束碼 4），先手動改名再跑。

## 11. 只要抽資料時用 extracta

不需要跑 SKILL、只要板檔裡的元件、腳位與 net 資料時，`<安裝根目錄>\tools\bin\extracta.exe` 比開 Allegro 快。

```
extracta -q -r <board.brd> <cmdfile> <out1> [<out2> ...]
```

cmdfile 的**第一行必須是 view 名稱**，寫成欄位名會得到 `ERROR(SPMHDX-10): Illegal view name`。接著列欄位，以 `END` 結束。一個檔可以放多個 view，輸出檔依序對應。

```
COMPONENT_PIN
  REFDES
  PIN_NUMBER
  NET_NAME
END
COMPONENT
  REFDES
  SYM_NAME
  COMP_DEVICE_TYPE
END
```

- view 名稱與範例在 `<安裝根目錄>\share\pcb\text\views\*.txt`，例如 `cpin_bv.txt`、`conn_bv.txt`。
- `extracta -d <board>` 只把欄位名 dump 到 `extract.log`，**不會**列出 view 名稱。
- 輸出是 `A!` 開頭的標頭列加上 `S!` 開頭的資料列，以 `!` 分隔。
- 完整參數看 `extracta -help`，或 `<安裝根目錄>\share\pcb\batchhelp` 裡的說明檔。用 `batchdoc.py` 把本機的說明整理進 `CCBRIDGE_GUIDE_DIR`（預設 `docs/local/`）之後，也可以用 `allegro_guide(name="extracta")` 查。

## 12. 在 17.2 上跑同一塊板：先用 downrev 存成 17.2 格式

17.2 開不了 17.4 存的板檔。`-nographic` 下不會跳對話框，stdout 依序印出 `Opening existing design...`、`Starting new design...` 與下面這行，板子沒開成，Allegro 留在一張空白設計上：

```
E- (SPMHOD-29): Unable to open design, Design was saved under a newer release and contains features not compatible with this version of software. See the newer release's documentation for any conversion capability.
```

這時 `axlGetDrawingName()` 回 `"unnamed"`，後面的 axl 呼叫都在空白設計上跑，看起來像正常跑完。第 5 節要 harness 先比對 drawing 名稱，就是為了擋這種情況。

要在 17.2 上測，先用 17.4 的 `downrev` 命令（GUI 的 File > Export > Downrev design）把複本存成 17.2 格式。這個命令在 `-nographic` 下可以用 `.scr` 操作。輸出要放在**另一個先建好的資料夾**：第 3 節的 launcher 只收裡面剛好一塊板的資料夾，和來源複本放在一起會回 5。

`downrev.scr`

```
downrev
setwindow form.downrev
FORM downrev save2 YES
FORM downrev save
fillin "D:/work/runs/<board>_172/<board>_172.brd"
setwindow form.downrev
FORM downrev close
exit
```

用 17.4 執行，並照第 2 節只對這個子行程把 `HOME` 指到隔離目錄，否則原本的 ilinit 會照常執行：

```powershell
New-Item -ItemType Directory -Path 'D:\work\runs\<board>_172' | Out-Null
$old = $env:HOME
$env:HOME = 'D:\work\runs\home'
try {
    $p = Start-Process -FilePath '<17.4 的安裝根目錄>\tools\bin\allegro.exe' -WorkingDirectory 'D:\work\runs\<board>' -PassThru `
            -RedirectStandardOutput 'D:\work\runs\downrev_stdout.txt' -RedirectStandardError 'D:\work\runs\downrev_stderr.txt' `
            -ArgumentList @('-designer', '-nographic', '-s', '"D:\work\runs\downrev.scr"', '"D:\work\runs\<board>\<board>.brd"')
} finally {
    $env:HOME = $old
}
if (-not $p.WaitForExit(300000)) { Stop-Process -Id $p.Id -Force }
```

- 表單定義在 `<17.4 的安裝根目錄>\share\pcb\text\forms\downrev.form`。`save2` 是「Save design to 17.2」，`save3`、`save4`、`save5` 是 17.4 RTM、S007、S013。
- 按下 `save` 會開檔案對話框。`-nographic` 下，下一行的 `fillin "<完整路徑>"` 就是對話框的答案。路徑用正斜線，含副檔名。
- 存好時 stdout 最後一行是 `'<輸出路徑>' saved to disk.`。
- 會多出一份 `downrev.log`，列出為了相容 17.2 改掉的東西。它和 `allegro.jrl` 一樣寫在來源板旁邊（第 4 節），不在輸出資料夾；實測把工作目錄換到第三個資料夾，log 仍在來源板旁邊。那塊板的 log 只有標頭與 `Changes made to design for 17.2 compatibility.` 一行，沒有列出任何項目。拿結果去測之前先讀這份 log：有東西被拿掉的話，17.2 的結果只代表拿掉之後的板。
- 實測沒有加 `-readonly`。跑完之後，來源複本的 SHA-256 和跑之前相同，沒有被改寫。還是一樣只對複本跑。
- 降版後的輸出檔大小與來源相近，整個行程很快。

17.2 照舊用 `-designer -nographic -readonly -s` 與第 2 節的 HOME 隔離。用第 3 節的 launcher 時，`-BoardDir` 指到降版後的資料夾，並用 `-Exe` 換掉預設的 17.4；探測也一樣加 `-Exe`：

```powershell
D:\work\runs\launch.ps1 -BoardDir 'D:\work\runs\<board>_172' -Tag base -CodeDir D:\work\code -Exe '<17.2 的安裝根目錄>\tools\bin\allegro.exe'
```

實測的 17.2 版本是 S079。把本文的 launcher 原樣抽出來，在 17.2 上跑了一次探測和一次降版後的板，結束碼都是 0（這兩次沒有指定 -GuardDrive，所以略過防護檢查）。探測的 stdout 與 17.4 相同，隔離標記是 `t`，`skillPath` 指向隔離目錄。開降版後的板時，stdout 有 `Opening existing design...`，沒有 `Starting new design...`，也沒有 SPMHOD-29；`axlGetDrawingName()` 回板檔的完整路徑。

`run_set.ps1` 與 `round.ps1` 會轉交 `-GuardDrive`，但目前不會轉交 `-Exe`。要用它們跑 17.2，得先替這兩支腳本加上這個參數，或直接呼叫 launcher。

同一塊板在 17.2 與 17.4 上量到的 SKILL 行為相同（2026-09-30）：

| 項目 | 兩版的結果 |
|---|---|
| 先讀過 pin 的 `->xy`，再搬它的元件 | 重新找到元件後，那隻 pin 仍回舊座標，`axlDBRefreshId(pin)` 之後才是新值。元件本身的 `->rotation` 是新的；有 `?move` 時 `->xy` 也是新的 |
| 鏡像元件 `axlTransformObject ?angle 90` | 在設計座標上逆時針轉，`->rotation` 加 90。同時給 `?move` 時，結果等同先移動、再繞新的原點轉 |
| 高亮一條網路 | 網路上的 pin `axlIsHighlighted` 回 4，接在上面的元件本身仍是 nil |
| 高亮一顆元件 | 它的 pin 全部回 4 |
| 沒接網路的 pin | `->net` 是名稱為 `""` 的虛擬網路，不是 nil |
| `axlDBGetConnect(pin)` | 不帶 `t` 只回 cline。實測那些 pin 直接坐在 via 上、沒有 cline，所以回 nil。帶 `t` 才看得到 via，而 `axlDBGetConnect(via t)` 會列出 BGA 的 pin |
| `axlStrcmpAlpNum(a b)` | a 小於 b 回 `t`，其他情況（含相等）回 `nil` |

這次兩個版本的結果相同，但 Allegro 版本之間本來就可能有差異。做回歸比對時，新舊兩份程式碼仍要在同一個 Allegro 版本上各跑一次再比。

## 疑難排解

| 症狀 | 原因與處理 |
|---|---|
| `No licenses available`，或卡在「Product Choices」 | 少了 `-designer` |
| APD（`.mcm`）印 `No licenses available, exiting program.` 就結束 | 少了 `-product`，或那個產品沒有對應的授權。換 `apd.txt` 列的其他名稱，見 [1.1](#11-apdmcm) |
| 用 `apd.exe` 啟動，launcher 馬上判定跑完、harness log 沒有標記，或結束碼 7、`run_log.txt` 記著行程已結束（讀 `$p.Handle` 時它已經退出），或 `-s` 的路徑斷掉 | `apd.exe` 只是替 `allegro.exe` 補 `-apd` 的啟動器：它自己很快就結束，而且轉交參數時拿掉引號。改成直接呼叫 `allegro.exe -apd -product <名稱>` |
| launcher 一直不返回 | 用了 `Start-Process -Wait`，在等原本的 ilinit 留下的對話框。改用 `WaitForExit` 加逾時，並做 HOME 隔離 |
| 探測顯示原本 ilinit 的函式 callable 是 `t` | `HOME` 沒傳到子行程，或隔離目錄裡沒有 `pcbenv\allegro.ilinit` |
| log 的 `drawing=` 是 nil，或 axl 呼叫一律回 nil | 板子沒開成功。看 stdout 有沒有 `Opening existing design...`。有這行也不代表開成了，17.2 開 17.4 存的板時，這行之後還會印 `Starting new design...` 與 SPMHOD-29，見下一列 |
| stdout 有 `E- (SPMHOD-29): Unable to open design`，`drawing=` 是 `"unnamed"` | 板檔是比這個 Allegro 新的版本存的。要在 17.2 上跑，先用 17.4 的 `downrev` 存成 17.2 格式，見 [第 12 節](#12-在-172-上跑同一塊板先用-downrev-存成-172-格式) |
| `-nographic` 下卡住不動 | 進度表實測不會卡，axl 內建函式也換不成空函式（見第 5 節）。先查是不是停在存檔詢問這類對話框，或等使用者操作的呼叫；要攔截就用 shim 換掉受測檔的呼叫點 |
| 找不到輸出 | 在板檔旁邊，不在啟動目錄 |
| `net use <X:> /delete /y` 回 `System error 85` | 在 Git Bash 裡跑的，改用 PowerShell 或 cmd |
| run 資料夾改名失敗（WinError 5 或 32），或輸出行出現 `RENAME FAILED` | 還有行程的目前目錄在裡面。等它結束或把它關掉，再手動改名，見第 10 節 |
| 結束碼 7，`run_log.txt` 有 `LAUNCHER ERROR` | launcher 本身出錯，錯誤訊息在同一行。常見的是 `-Exe` 路徑不對，或 `-GuardDrive` 不是 `Z:` 這種格式 |
| 輸出或 `run_log.txt` 有 `WARNING`、`GUARD SKIPPED`，harness log 有 `HL_GUARD not set` | 沒給 `-GuardDrive`，這次沒有做網路磁碟防護。要防護就明確指定，見第 6 節 |
| `$p.ExitCode` 是空的 | 見第 3 節，成敗看 harness 標記 |
