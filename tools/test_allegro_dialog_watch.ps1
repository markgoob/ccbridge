<#
test_allegro_dialog_watch.ps1 - offline check of allegro_dialog_watch.ps1.
No Allegro and no OCR of a real dialog:
  T1-T7   lock rule: a fake <board>.lck in a temp folder, -LockDecisionOnly
  T8      title match, -TitleReadyOnly
  T9      rule match on OCR text, -RuleMatchOnly -OcrText
  T10     rule match on a #32770 dialog, -RuleMatchOnly -NativeButtons
          [-NativeControls]
  T11     rule match on OCR text read from a window of a given class,
          -RuleMatchOnly -OcrText -OcrWindowClass (a #32770 read by OCR)
  T12-T13 lock rule again, with Get-Process shadowed by a function of the
          same name, so an Allegro or APD process can be faked by PID and
          name without starting one; T13b holds the .lck open exclusively
  N1-N13  the whole watcher against a stand-in: a powershell.exe that opens a
          large "Allegro PCB Designer" form and a real Win32 MessageBox
          (#32770) owned by it; -AllegroPid is the stand-in's pid. N5-N10
          alter the open MessageBox (button disabled, button restyled as a
          check box, hidden second button, visible combo box, read-only
          Edit, editable Edit) so the watcher's own reading of button style,
          enabled state, visibility and the other controls is tested.
          N11-N13 make the box drop WM_COMMAND, so no press lands: N11
          ends STUCK, N12 hits the deadline after 1-2 presses, N13 hides
          and shows the box again (same handle) to restart the count; all
          three must end with exit 3

  powershell -NoProfile -ExecutionPolicy Bypass -File tools\test_allegro_dialog_watch.ps1
      [-Only <regex>]      # only the cases whose id matches, e.g. '^T1[23]'

Only T2, T3, T12j, T13f and T13h may return OVERRIDE. Exit 0 when every case
matches; with -Only, when every selected case does (none selected is exit 1).

N1-N13 put a message box on the screen, for about 30 seconds (N13, which
runs to its timeout) and 15 seconds or less for the others, and it takes the
keyboard focus: do not type Enter or Space meanwhile, or the box closes
without the watcher (N1, N7 and N9 then fail with no HANDLED line, N2-N6, N8
and N10 with the box closed). N11-N13 drop the WM_COMMAND that Enter or
Space sends, so a key press does not close their box.
#>
param([string] $Only = '')
$ErrorActionPreference = 'Stop'
$watch = Join-Path $PSScriptRoot 'allegro_dialog_watch.ps1'
$ps = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
$dir = Join-Path $env:TEMP ('adw_test_' + $PID)
New-Item -ItemType Directory -Force -Path $dir | Out-Null

$selfName = (Get-Process -Id $PID).ProcessName
$deadPid = 4194303                       # odd, so never a Windows PID
while (Get-Process -Id $deadPid -ErrorAction SilentlyContinue) { $deadPid -= 2 }

function Write-Lock([string]$board, [hashtable]$fields) {
    $lines = @('# Allegro advisory lock file', 'DATE=Thu Sep 17 09:00:00 2026', 'USER=tester')
    foreach ($k in 'HOST', 'PROGRAM', 'PID') {
        if ($fields.ContainsKey($k)) { $lines += "$k=$($fields[$k])" }
    }
    [System.IO.File]::WriteAllText("$board.lck", (($lines -join "`n") + "`n"))
}

function Invoke-Decision([string]$board) {
    $argv = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $watch, '-LockDecisionOnly')
    if ($board) { $argv += @('-DesignPath', $board) }
    $out = & $ps @argv
    return (@($out) -join ' ').Trim()
}

$me = $env:COMPUTERNAME
$cases = @(
    @{ Id = 'T1';  Lock = @{ HOST = $me; PROGRAM = $selfName; PID = $PID };      Expect = 'REPORT:lock-owner-alive' }
    @{ Id = 'T2';  Lock = @{ HOST = $me; PROGRAM = 'allegro'; PID = $PID };      Expect = 'OVERRIDE' }
    @{ Id = 'T3';  Lock = @{ HOST = $me; PROGRAM = 'allegro'; PID = $deadPid };  Expect = 'OVERRIDE' }
    @{ Id = 'T4';  NoPath = $true;                                               Expect = 'REPORT:no-design-path' }
    @{ Id = 'T5';  NoLock = $true;                                               Expect = 'REPORT:no-lock-file' }
    @{ Id = 'T6a'; Lock = @{ PROGRAM = 'allegro'; PID = $deadPid };              Expect = 'REPORT:incomplete-lock' }
    @{ Id = 'T6b'; Lock = @{ HOST = $me; PROGRAM = 'allegro' };                  Expect = 'REPORT:incomplete-lock' }
    @{ Id = 'T7';  Lock = @{ HOST = 'OTHERPC'; PROGRAM = 'allegro'; PID = $deadPid }; Expect = 'REPORT:other-host' }
)

# Get-Process as the watcher sees it in T12 and T13. -Id: a faked process, an
# error, or the real cmdlet (for a PID nobody has). No -Id: the faked processes
# only, so a real Allegro on this machine does not change a result.
# $global: because $script: inside the function would mean the watcher's scope.
$shadowCode = @'
param([string] $Watch, [string] $Board, [int] $OwnPid, [string] $Fakes, [string] $Fail)
$global:procs = @{}
foreach ($f in ($Fakes -split ',' | Where-Object { $_ })) { $k, $v = $f -split '=', 2; $global:procs[[int]$k] = $v }
function Get-Process {
    [CmdletBinding()] param([int] $Id, [string[]] $Name)
    $kind = if ($PSBoundParameters.ContainsKey('Id')) { 'id' } else { 'list' }
    if ($Fail -eq $kind) {
        $e = New-Object System.ComponentModel.Win32Exception 5
        $PSCmdlet.WriteError((New-Object System.Management.Automation.ErrorRecord $e, 'FakeAccessDenied', 'PermissionDenied', $Id))
        return
    }
    if ($kind -eq 'list') {
        foreach ($k in $global:procs.Keys) { New-Object psobject -Property @{ Id = $k; ProcessName = $global:procs[$k] } }
        return
    }
    if ($global:procs.ContainsKey($Id)) { return New-Object psobject -Property @{ Id = $Id; ProcessName = $global:procs[$Id] } }
    Microsoft.PowerShell.Management\Get-Process -Id $Id
}
$a = @{ LockDecisionOnly = $true; DesignPath = $Board }
if ($OwnPid) { $a['AllegroPid'] = $OwnPid }
& $Watch @a
'@

function Invoke-ShadowedDecision($c, [string] $board) {
    $script = Join-Path $dir 'shadow.ps1'
    [System.IO.File]::WriteAllText($script, $shadowCode)
    $argv = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $script, '-Watch', $watch, '-Board', $board)
    if ($c.OwnPid) { $argv += @('-OwnPid', $c.OwnPid) }
    if ($c.Fakes) { $argv += @('-Fakes', $c.Fakes) }
    if ($c.Fail) { $argv += @('-Fail', $c.Fail) }
    $hold = if ($c.Hold) { [System.IO.File]::Open("$board.lck", 'Open', 'Read', 'None') }
    try { $out = & $ps @argv } finally { if ($hold) { $hold.Dispose() } }
    return (@($out) -join ' ').Trim()
}

# 41001 is the faked lock owner, 41005 the watched Allegro, 41009 another one.
$shadowed = @(
    # APD runs as allegro.exe but writes PROGRAM=apd.
    @{ Id = 'T12a'; Lock = @{ HOST = $me; PROGRAM = 'apd'; PID = 41001 };         Fakes = '41001=allegro';  Expect = 'REPORT:lock-owner-alive' }
    @{ Id = 'T12b'; Lock = @{ HOST = $me; PROGRAM = 'allegro.exe'; PID = 41001 }; Fakes = '41001=allegro';  Expect = 'REPORT:lock-owner-alive' }
    @{ Id = 'T12c'; Lock = @{ HOST = $me; PROGRAM = 'Allegro.EXE'; PID = 41001 }; Fakes = '41001=ALLEGRO';  Expect = 'REPORT:lock-owner-alive' }
    @{ Id = 'T12d'; Lock = @{ HOST = $me; PROGRAM = 'allegro'; PID = '-1' };      Expect = 'REPORT:incomplete-lock' }
    @{ Id = 'T12e'; Lock = @{ HOST = $me; PROGRAM = 'allegro'; PID = '0' };       Expect = 'REPORT:incomplete-lock' }
    @{ Id = 'T12f'; Lock = @{ HOST = $me; PROGRAM = 'allegro'; PID = "+$deadPid" }; Expect = 'REPORT:incomplete-lock' }
    @{ Id = 'T12g'; Lock = @{ HOST = $me; PROGRAM = 'allegro'; PID = '99999999999' }; Expect = 'REPORT:incomplete-lock' }
    @{ Id = 'T12h'; Lock = @{ HOST = $me; PROGRAM = 'allegro'; PID = 41001 };     Fakes = '41001=apd';      Expect = 'REPORT:lock-owner-alive' }
    @{ Id = 'T12i'; Lock = @{ HOST = $me; PROGRAM = 'sip'; PID = 41001 };         Fakes = '41001=cdnsip';   Expect = 'REPORT:lock-owner-alive' }
    @{ Id = 'T12j'; Lock = @{ HOST = $me; PROGRAM = 'allegro.exe'; PID = 41001 }; Fakes = '41001=explorer'; Expect = 'OVERRIDE' }
    @{ Id = 'T12k'; Lock = @{ HOST = $me; PID = 41001 };                          Fakes = '41001=explorer'; Expect = 'REPORT:lock-owner-alive' }
    @{ Id = 'T13a'; Lock = @{ HOST = $me; PROGRAM = 'allegro'; PID = 41001 };     Fail = 'id';              Expect = 'REPORT:lock-check-failed' }
    @{ Id = 'T13b'; Lock = @{ HOST = $me; PROGRAM = 'allegro'; PID = $deadPid };  Hold = $true;             Expect = 'REPORT:lock-unreadable' }
    @{ Id = 'T13c'; Lock = @{ HOST = $me; PROGRAM = 'viewer'; PID = 41001 };      Fakes = '41001=explorer'; Expect = 'REPORT:lock-owner-alive' }
    # Overriding a lock leaves its .lck as it was, so another running Allegro
    # may hold this board although the PID in the .lck is gone.
    @{ Id = 'T13d'; Lock = @{ HOST = $me; PROGRAM = 'allegro'; PID = $deadPid };  OwnPid = 41005; Fakes = '41005=allegro,41009=allegro'; Expect = 'REPORT:other-allegro-running' }
    @{ Id = 'T13e'; Lock = @{ HOST = $me; PROGRAM = 'allegro'; PID = $deadPid };  OwnPid = 41005; Fakes = '41005=allegro'; Fail = 'list'; Expect = 'REPORT:other-allegro-running' }
    @{ Id = 'T13f'; Lock = @{ HOST = $me; PROGRAM = 'allegro'; PID = $deadPid };  OwnPid = 41005; Fakes = '41005=allegro,41010=explorer'; Expect = 'OVERRIDE' }
    @{ Id = 'T13g'; Lock = @{ HOST = $me; PROGRAM = 'allegro'; PID = 41010 };     OwnPid = 41005; Fakes = '41005=allegro,41009=apd,41010=explorer'; Expect = 'REPORT:other-allegro-running' }
    # A process whose name could not be read is not a reused PID.
    @{ Id = 'T13i'; Lock = @{ HOST = $me; PROGRAM = 'allegro'; PID = 41001 };     Fakes = '41001=';         Expect = 'REPORT:lock-owner-alive' }
    # Without -AllegroPid (this test hook only) there is no "other" Allegro.
    @{ Id = 'T13h'; Lock = @{ HOST = $me; PROGRAM = 'allegro'; PID = $deadPid };  Fakes = '41009=allegro'; Expect = 'OVERRIDE' }
)

function Invoke-TitleCheck([string]$title, [string]$name) {
    $argv = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $watch, '-TitleReadyOnly', '-Title', $title)
    if ($name) { $argv += @('-DesignName', $name) }
    $out = & $ps @argv
    return (@($out) -join ' ').Trim()
}

# Board names with [ ] must match literally: -like read "rev[1]" as "rev1".
$titles = @(
    @{ Id = 'T8a'; Title = 'Allegro PCB Designer: rev[1].brd  Project: C:/work'; Name = 'rev[1].brd'; Expect = 'True' }
    @{ Id = 'T8b'; Title = 'Allegro PCB Designer: rev1.brd  Project: C:/work';    Name = 'rev[1].brd'; Expect = 'False' }
    @{ Id = 'T8c'; Title = 'Allegro PCB Designer: BOARD_A.BRD  Project: C:/work'; Name = 'board_a';    Expect = 'True' }
    @{ Id = 'T8d'; Title = 'Allegro PCB Designer: x.brd  Project: C:/work';       Name = 'x*.brd';     Expect = 'False' }
    @{ Id = 'T8e'; Title = 'Allegro PCB Designer: any.brd  Project: C:/work';     Name = '';           Expect = 'True' }
    @{ Id = 'T8f'; Title = 'Allegro PCB Designer';                                 Name = '';           Expect = 'False' }
)

function Invoke-RuleMatch([string]$text) {
    $argv = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $watch, '-RuleMatchOnly', '-OcrText', $text)
    $out = & $ps @argv
    return (@($out) -join ' ').Trim()
}

# T9a is OCR text read live on 2026-10-01 from the 17.2 notice (a design
# opened with -designer), its non-ASCII OCR noise replaced by ASCII; the rest
# of the notice is shortened to placeholder text that keeps some of the noise.
$tier = 'Design features are disabled because selected product and options dO not match design capabillty required: feature list C 055t | k 0 click tO suppress the message. OK'
# The 17.2 (S083) notice, live on 2026-10-12: a MessageBox whose text Static
# reads as below up to "capabilit" (one line break after "do not"). The rest of
# the notice is replaced by placeholder text; the rule only needs the code and
# the words up to "disabled".
$tier172 = "WARNING(SPMHDB-212): Design feature(s) are disabled because selected product and option(s) do not`nmatch design capability required: feature list. Change the product selection to suppress the message."
$updateOcr = 'The design created using release 17.2 will be updated for compatibility with the current software. Yes NO'
$lockOcr = 'File x.brd is being edited by user u on date d on system s. Would you like to override the lock? Yes No'
$matches9 = @(
    @{ Id = 'T9a'; Text = "A | | eg 0 PCB Designer WARNlNG(SPMHDB-212): $tier";  Expect = 'product tier notice' }
    @{ Id = 'T9b'; Text = "WARNING(SPMHDB- 212): $tier";                          Expect = 'product tier notice' }
    @{ Id = 'T9c'; Text = "WARNING(SPMHDB-213): $tier";                           Expect = 'NONE' }
    @{ Id = 'T9h'; Text = "WARNING(SPMHDB-2120): $tier";                          Expect = 'NONE' }
    @{ Id = 'T9i'; Text = "WARNING(SPMHDB-212): $tier Cancel";                    Expect = 'NONE' }
    @{ Id = 'T9j'; Text = "WARNING(SPMHDB-212): Click OK to continue. $tier";     Expect = 'NONE' }
    @{ Id = 'T9k'; Text = "WARNING(SPMHDB" + [char]0x2013 + "212): $tier";         Expect = 'product tier notice' }
    @{ Id = 'T9l'; Text = "WARNING: $tier";                                       Expect = 'NONE' }
    @{ Id = 'T9d'; Text = 'WARNING(SPMHDB-212): The license could not be checked out. OK'; Expect = 'NONE' }
    @{ Id = 'T9e'; Text = $updateOcr;                                             Expect = 'release update' }
    @{ Id = 'T9f'; Text = $lockOcr;                                               Expect = 'design lock' }
    @{ Id = 'T9g'; Text = 'Save changes to x.brd? Yes No Cancel';                 Expect = 'NONE' }
    @{ Id = 'T9m'; Text = "$tier172 OK";                                          Expect = 'product tier notice' }
)

$okZh = [string][char]0x78BA + [char]0x5B9A        # OK on a zh-TW Windows MessageBox
$cancelZh = [string][char]0x53D6 + [char]0x6D88    # Cancel on a zh-TW Windows MessageBox
$lockText = 'File x.brd is being edited by user u on date d on system s. Would you like to override the lock?'

function Invoke-NativeMatch([string]$text, [string]$buttons, [string]$controls) {
    $argv = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $watch, '-RuleMatchOnly', '-OcrText', $text, '-NativeButtons', $buttons)
    if ($controls) { $argv += @('-NativeControls', $controls) }
    $out = & $ps @argv
    return (@($out) -join ' ').Trim()
}

$natives = @(
    @{ Id = 'T10a'; Text = $tier172; Buttons = "push:$okZh";                  Expect = 'product tier notice' }
    @{ Id = 'T10b'; Text = "WARNING(SPMHDB-212): $tier"; Buttons = 'push:OK'; Expect = 'product tier notice' }
    @{ Id = 'T10c'; Text = $tier172; Buttons = 'push:&OK';                    Expect = 'product tier notice' }
    @{ Id = 'T10d'; Text = $tier172; Buttons = "push:$okZh(&O)";              Expect = 'product tier notice' }
    @{ Id = 'T10e'; Text = $tier172; Buttons = "push:$okZh|push:$cancelZh";   Expect = 'NONE' }
    @{ Id = 'T10f'; Text = $tier172; Buttons = "push-disabled:$okZh";         Expect = 'NONE' }
    @{ Id = 'T10g'; Text = $tier172; Buttons = "push:$okZh|check:Do not show this again"; Expect = 'NONE' }
    @{ Id = 'T10h'; Text = $tier172; Buttons = 'radio:OK';                    Expect = 'NONE' }
    @{ Id = 'T10i'; Text = $tier172; Buttons = 'push:Close';                  Expect = 'NONE' }
    @{ Id = 'T10j'; Text = ($tier172 -replace '212', '213'); Buttons = "push:$okZh"; Expect = 'NONE' }
    @{ Id = 'T10k'; Text = $lockText; Buttons = 'push:Yes';                   Expect = 'NONE' }
    @{ Id = 'T10l'; Text = 'The design created using release 16.6 will be updated for compatibility with the current software.'; Buttons = 'push:Yes'; Expect = 'NONE' }
    # The other controls: a real MessageBox has two Statics (icon, text).
    @{ Id = 'T10m'; Text = $tier172; Buttons = "push:$okZh"; Controls = 'Static|Static';                       Expect = 'product tier notice' }
    @{ Id = 'T10n'; Text = $tier172; Buttons = "push:$okZh"; Controls = 'Static|Static|ComboBox';              Expect = 'NONE' }
    @{ Id = 'T10o'; Text = $tier172; Buttons = "push:$okZh"; Controls = 'Static|Static|ListBox';               Expect = 'NONE' }
    @{ Id = 'T10p'; Text = $tier172; Buttons = "push:$okZh"; Controls = 'Static|Static|Edit';                  Expect = 'NONE' }
    @{ Id = 'T10q'; Text = $tier172; Buttons = "push:$okZh"; Controls = 'Static|Static|Edit:readonly';         Expect = 'product tier notice' }
    @{ Id = 'T10r'; Text = $tier172; Buttons = "push:$okZh"; Controls = 'Static|Static|RichEdit20W:readonly';  Expect = 'NONE' }
)

function Invoke-OcrClassMatch([string]$text, [string]$class) {
    $argv = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $watch, '-RuleMatchOnly', '-OcrText', $text, '-OcrWindowClass', $class)
    $out = & $ps @argv
    return (@($out) -join ' ').Trim()
}

# The T9f, T9e and T9m texts, as OCR read them from a window of this class.
# A #32770 is read by OCR only when its controls held no text and no button,
# and is then only reported, whatever its text.
$ocrClasses = @(
    @{ Id = 'T11a'; Text = $lockOcr;      Class = '#32770';         Expect = 'NONE' }
    @{ Id = 'T11b'; Text = $updateOcr;    Class = '#32770';         Expect = 'NONE' }
    @{ Id = 'T11c'; Text = "$tier172 OK"; Class = '#32770';         Expect = 'NONE' }
    @{ Id = 'T11d'; Text = $lockOcr;      Class = 'Qt5QWindowIcon'; Expect = 'design lock' }
    @{ Id = 'T11e'; Text = $updateOcr;    Class = 'Qt5QWindowIcon'; Expect = 'release update' }
    @{ Id = 'T11f'; Text = "$tier172 OK"; Class = 'Qt5QWindowIcon'; Expect = 'product tier notice' }
)

# The stand-in: a large main form titled like Allegro, then a MessageBox owned
# by it. Its result goes to ResultFile; after it closes the form title shows
# the design, so the watcher ends with READY. -Mutate changes the open
# MessageBox before ShownFile is written: disable its button, restyle the
# button as a check box, add a hidden second push button, or add a visible
# drop-down combo box, read-only Edit or editable Edit.
$standinCode = @'
param([string] $TextFile, [string] $Buttons, [string] $ShownFile, [string] $ResultFile, [string] $Mutate = 'none')
Add-Type -AssemblyName System.Windows.Forms, System.Drawing
Add-Type @"
using System; using System.Text; using System.Runtime.InteropServices;
public static class StandinWin32 {
  public delegate bool EnumProc(IntPtr h, IntPtr l);
  [DllImport("user32.dll")] public static extern bool EnumThreadWindows(uint tid, EnumProc cb, IntPtr l);
  [DllImport("kernel32.dll")] public static extern uint GetCurrentThreadId();
  [DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern int GetClassName(IntPtr h, StringBuilder s, int n);
  [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr h);
  [DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern IntPtr FindWindowEx(IntPtr p, IntPtr after, string cls, string title);
  [DllImport("user32.dll")] public static extern bool EnableWindow(IntPtr h, bool on);
  [DllImport("user32.dll")] public static extern bool IsWindowEnabled(IntPtr h);
  // In C#: from PowerShell a $null title arrives as "" and matches no button.
  public static IntPtr FindButton(IntPtr dlg) { return FindWindowEx(dlg, IntPtr.Zero, "Button", null); }
  public delegate IntPtr WndProc(IntPtr h, uint m, IntPtr w, IntPtr l);
  [DllImport("user32.dll", EntryPoint = "SetWindowLongPtrW")] static extern IntPtr SetWndProc64(IntPtr h, int i, WndProc p);
  [DllImport("user32.dll", EntryPoint = "SetWindowLongW")] static extern IntPtr SetWndProc32(IntPtr h, int i, WndProc p);
  [DllImport("user32.dll")] static extern IntPtr CallWindowProc(IntPtr prev, IntPtr h, uint m, IntPtr w, IntPtr l);
  [DllImport("user32.dll")] static extern bool ShowWindow(IntPtr h, int cmd);
  static WndProc keep; static IntPtr prev; static int commands; static System.Threading.Timer reshow;
  // Subclasses the dialog so every WM_COMMAND is dropped: no button press reaches
  // it. hideAfter > 0: the hideAfter-th WM_COMMAND also hides the dialog for 3 s,
  // after which the same window (same handle) is shown again.
  public static bool SwallowCommands(IntPtr dlg, int hideAfter) {
    keep = delegate(IntPtr h, uint m, IntPtr w, IntPtr l) {
      if (m != 0x0111) return CallWindowProc(prev, h, m, w, l);
      commands++;
      if (commands == hideAfter) {
        ShowWindow(h, 0);   // SW_HIDE
        reshow = new System.Threading.Timer(delegate(object o) { ShowWindow(h, 5); }, null, 3000, System.Threading.Timeout.Infinite);   // SW_SHOW
      }
      return IntPtr.Zero; };
    prev = IntPtr.Size == 8 ? SetWndProc64(dlg, -4, keep) : SetWndProc32(dlg, -4, keep);   // GWLP_WNDPROC
    return prev != IntPtr.Zero;
  }
  [DllImport("user32.dll")] public static extern int GetWindowLong(IntPtr h, int i);
  [DllImport("user32.dll")] public static extern int SetWindowLong(IntPtr h, int i, int v);
  [DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern IntPtr CreateWindowEx(int ex, string cls, string title,
      int style, int x, int y, int w, int h, IntPtr parent, IntPtr id, IntPtr inst, IntPtr p);
  public static IntPtr FindDialog() {
    IntPtr found = IntPtr.Zero;
    EnumThreadWindows(GetCurrentThreadId(), delegate(IntPtr h, IntPtr l) {
      StringBuilder s = new StringBuilder(64); GetClassName(h, s, 64);
      if (s.ToString() == "#32770" && IsWindowVisible(h)) { found = h; return false; }
      return true; }, IntPtr.Zero);
    return found;
  }
}
"@
$text = [System.IO.File]::ReadAllText($TextFile)
$form = New-Object System.Windows.Forms.Form
$form.Text = 'Allegro PCB Designer'
$form.StartPosition = 'Manual'
$form.Location = New-Object System.Drawing.Point 40, 40
$form.Size = New-Object System.Drawing.Size 1400, 1000
$timer = New-Object System.Windows.Forms.Timer
$timer.Interval = 200
# Ticks inside the MessageBox's own message loop.
$mutator = New-Object System.Windows.Forms.Timer
$mutator.Interval = 100
$mutator.add_Tick({
    $dlg = [StandinWin32]::FindDialog()
    if ($dlg -eq [IntPtr]::Zero) { return }
    $mutator.Stop()
    $btn = [StandinWin32]::FindButton($dlg)
    # ShownFile says 'shown' only when the change really took effect.
    $ok = switch ($Mutate) {
        'none'     { $btn -ne [IntPtr]::Zero }
        'disable'  { [void][StandinWin32]::EnableWindow($btn, $false); $btn -ne [IntPtr]::Zero -and -not [StandinWin32]::IsWindowEnabled($btn) }
        'checkbox' { $s = [StandinWin32]::GetWindowLong($btn, -16); [void][StandinWin32]::SetWindowLong($btn, -16, ($s -band (-bnot 0xF)) -bor 3)   # BS_AUTOCHECKBOX
                     $btn -ne [IntPtr]::Zero -and ([StandinWin32]::GetWindowLong($btn, -16) -band 0xF) -eq 3 }
        'hiddenextra' { [StandinWin32]::CreateWindowEx(0, 'Button', 'Cancel', 0x40000000, 0, 0, 60, 20, $dlg, [IntPtr]3, [IntPtr]::Zero, [IntPtr]::Zero) -ne [IntPtr]::Zero }  # WS_CHILD, not WS_VISIBLE
        # Control id 1000: with id 4 (IDRETRY) the MessageBox hid itself as
        # soon as the Edit was created, as if a button had been pressed.
        'combo'    { $c = [StandinWin32]::CreateWindowEx(0, 'ComboBox', '', 0x50000003, 0, 0, 120, 100, $dlg, [IntPtr]1000, [IntPtr]::Zero, [IntPtr]::Zero)   # WS_CHILD|WS_VISIBLE, CBS_DROPDOWNLIST
                     $c -ne [IntPtr]::Zero -and [StandinWin32]::IsWindowVisible($c) }
        'readonlyedit' { $c = [StandinWin32]::CreateWindowEx(0, 'Edit', 'details', 0x50000800, 0, 0, 120, 20, $dlg, [IntPtr]1000, [IntPtr]::Zero, [IntPtr]::Zero)  # ES_READONLY
                     $c -ne [IntPtr]::Zero -and [StandinWin32]::IsWindowVisible($c) -and ([StandinWin32]::GetWindowLong($c, -16) -band 0x0800) -ne 0 }
        'edit'     { $c = [StandinWin32]::CreateWindowEx(0, 'Edit', 'details', 0x50000000, 0, 0, 120, 20, $dlg, [IntPtr]1000, [IntPtr]::Zero, [IntPtr]::Zero)
                     $c -ne [IntPtr]::Zero -and [StandinWin32]::IsWindowVisible($c) -and ([StandinWin32]::GetWindowLong($c, -16) -band 0x0800) -eq 0 }
        'ignorecommand' { [StandinWin32]::SwallowCommands($dlg, 0) }
        'hidereshow'    { [StandinWin32]::SwallowCommands($dlg, 2) }
        default    { $false }
    }
    [System.IO.File]::WriteAllText($ShownFile, $(if ($ok) { 'shown' } else { "mutate $Mutate failed" }))
})
$timer.add_Tick({
    $timer.Stop()
    $mutator.Start()
    $r = [System.Windows.Forms.MessageBox]::Show($form, $text, 'Allegro PCB Designer',
        [System.Windows.Forms.MessageBoxButtons]$Buttons, [System.Windows.Forms.MessageBoxIcon]::Warning)
    [System.IO.File]::WriteAllText($ResultFile, [string]$r)
    $form.Text = 'Allegro PCB Designer: standin.brd  Project: C:/standin'
})
$form.add_Shown({ $timer.Start() })
[System.Windows.Forms.Application]::Run($form)
'@

# N4's board: a stale local lock, the case the Qt lock rule answers (T3).
$standins = @(
    @{ Id = 'N1'; Text = $tier172; Buttons = 'OK';       Timeout = 30; Expect = 'handled' }
    @{ Id = 'N2'; Text = $tier172; Buttons = 'OKCancel'; Timeout = 6;  Expect = 'reported' }
    @{ Id = 'N3'; Text = ($tier172 -replace '212', '213'); Buttons = 'OK'; Timeout = 6; Expect = 'reported' }
    @{ Id = 'N4'; Text = $lockText; Buttons = 'YesNo';   Timeout = 6;  Expect = 'reported'; StaleLock = $true }
    @{ Id = 'N5'; Text = $tier172; Buttons = 'OK';       Timeout = 6;  Expect = 'reported'; Mutate = 'disable' }
    @{ Id = 'N6'; Text = $tier172; Buttons = 'OK';       Timeout = 6;  Expect = 'reported'; Mutate = 'checkbox' }
    @{ Id = 'N7'; Text = $tier172; Buttons = 'OK';       Timeout = 30; Expect = 'handled';  Mutate = 'hiddenextra' }
    @{ Id = 'N8'; Text = $tier172; Buttons = 'OK';       Timeout = 6;  Expect = 'reported'; Mutate = 'combo' }
    @{ Id = 'N9'; Text = $tier172; Buttons = 'OK';       Timeout = 30; Expect = 'handled';  Mutate = 'readonlyedit' }
    @{ Id = 'N10'; Text = $tier172; Buttons = 'OK';      Timeout = 6;  Expect = 'reported'; Mutate = 'edit' }
    # The box drops WM_COMMAND: 3 presses, then STUCK, then exit 3 (not 2).
    @{ Id = 'N11'; Text = $tier172; Buttons = 'OK';      Timeout = 15; Expect = 'stuck';    Mutate = 'ignorecommand' }
    # Same box, but the deadline comes after 1-2 presses: still exit 3 (was 2).
    @{ Id = 'N12'; Text = $tier172; Buttons = 'OK';      Timeout = 3;  Expect = 'pending';  Mutate = 'ignorecommand' }
    # The 2nd press hides the box for 3 s, then the same window comes back: its
    # count starts again, so 2 + 3 presses before STUCK.
    @{ Id = 'N13'; Text = $tier172; Buttons = 'OK';      Timeout = 30; Expect = 'reshown';  Mutate = 'hidereshow' }
)

# Runs the watcher against one stand-in. Returns '' on success, else why not.
function Invoke-Standin($c) {
    $text = Join-Path $dir "$($c.Id).txt"; $shown = Join-Path $dir "$($c.Id).shown"; $result = Join-Path $dir "$($c.Id).result"
    $script = Join-Path $dir 'standin.ps1'
    [System.IO.File]::WriteAllText($text, $c.Text)
    [System.IO.File]::WriteAllText($script, $standinCode)
    $psi = New-Object System.Diagnostics.ProcessStartInfo $ps
    $mutate = if ($c.Mutate) { $c.Mutate } else { 'none' }
    $psi.Arguments = "-NoProfile -ExecutionPolicy Bypass -File `"$script`" -TextFile `"$text`" -Buttons $($c.Buttons) -ShownFile `"$shown`" -ResultFile `"$result`" -Mutate $mutate"
    $psi.UseShellExecute = $false; $psi.CreateNoWindow = $true
    $proc = [System.Diagnostics.Process]::Start($psi)
    try {
        $until = (Get-Date).AddSeconds(30)
        while (-not (Test-Path -LiteralPath $shown) -and (Get-Date) -lt $until -and -not $proc.HasExited) { Start-Sleep -Milliseconds 200 }
        if (-not (Test-Path -LiteralPath $shown)) { return 'stand-in did not show its message box' }
        $state = ''
        for ($i = 0; $i -lt 10 -and -not $state; $i++) {
            try { $state = [System.IO.File]::ReadAllText($shown) } catch { }
            if (-not $state) { Start-Sleep -Milliseconds 100 }
        }
        if ($state -ne 'shown') { return "stand-in: '$state'" }
        $argv = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $watch, '-AllegroPid', $proc.Id,
                  '-DesignName', 'standin.brd', '-TimeoutSec', $c.Timeout)
        if ($c.StaleLock) {
            $board = Join-Path $dir "$($c.Id).brd"
            Write-Lock $board @{ HOST = $me; PROGRAM = 'allegro'; PID = $deadPid }
            $argv += @('-DesignPath', $board)
        }
        $out = @(& $ps @argv)
        $code = $LASTEXITCODE
        $closed = Test-Path -LiteralPath $result
        $handled = @($out | Where-Object { $_ -like 'HANDLED product tier notice -> OK (#32770 button id *' })
        $dialog = @($out | Where-Object { $_ -like "DIALOG 'Allegro PCB Designer' #32770: *" })
        $log = ($out -join ' | ')
        if ($c.Expect -eq 'handled') {
            if ($code -ne 0 -or $handled.Count -ne 1) { return "exit $code, output: $log" }
            $r = if ($closed) { [System.IO.File]::ReadAllText($result) } else { '' }
            if ($r -ne 'OK') { return "message box result '$r', output: $log" }
        } elseif ($c.Expect -in 'stuck', 'pending', 'reshown') {
            $stuck = @($out | Where-Object { $_ -like "STUCK product tier notice: 'Allegro PCB Designer' #32770 still open after 3 presses: *" })
            $retries = @($out | Where-Object { $_ -like 'HANDLED * `[press [23]/3`]: *' })
            $want = @{ 'stuck' = @(3, 2, 1); 'reshown' = @(5, 3, 1) }[$c.Expect]
            $bad = if ($c.Expect -eq 'pending') { $handled.Count -lt 1 -or $handled.Count -gt 2 -or $stuck.Count -ne 0 }
                   else { $handled.Count -ne $want[0] -or $retries.Count -ne $want[1] -or $stuck.Count -ne $want[2] }
            if ($code -ne 3 -or $bad -or $dialog.Count -ne 0) { return "exit $code, output: $log" }
            if ($closed) { return "message box was closed (by someone else?), output: $log" }
        } else {
            if ($code -ne 3 -or @($out | Where-Object { $_ -like 'HANDLED*' }).Count -ne 0 -or $dialog.Count -ne 1) { return "exit $code, output: $log" }
            if ($closed) { return "message box was closed (by someone else?), output: $log" }
        }
        "$($c.Id) watcher: $log" | Out-Host
        return ''
    } finally {
        if (-not $proc.HasExited) { Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue }
        $proc.WaitForExit(5000) | Out-Null
    }
}

if ($Only) {
    $cases, $titles, $matches9, $natives, $ocrClasses, $shadowed, $standins = foreach ($group in
        $cases, $titles, $matches9, $natives, $ocrClasses, $shadowed, $standins) { , @($group | Where-Object { $_.Id -match $Only }) }
}
$pass = 0
$total = $cases.Count + $titles.Count + $matches9.Count + $natives.Count + $ocrClasses.Count + $shadowed.Count + $standins.Count
try {
    foreach ($c in $cases) {
        $board = Join-Path $dir ($c.Id + '.brd')
        if ($c.Lock) { Write-Lock $board $c.Lock }
        $got = if ($c.NoPath) { Invoke-Decision '' } else { Invoke-Decision $board }
        if ($got -eq $c.Expect) { $pass++; "PASS $($c.Id) $got" } else { "FAIL $($c.Id) expected $($c.Expect) got '$got'" }
    }
    foreach ($c in $titles) {
        $got = Invoke-TitleCheck $c.Title $c.Name
        if ($got -eq $c.Expect) { $pass++; "PASS $($c.Id) $got" } else { "FAIL $($c.Id) expected $($c.Expect) got '$got'" }
    }
    foreach ($c in $matches9) {
        $got = Invoke-RuleMatch $c.Text
        if ($got -eq $c.Expect) { $pass++; "PASS $($c.Id) $got" } else { "FAIL $($c.Id) expected $($c.Expect) got '$got'" }
    }
    foreach ($c in $natives) {
        $got = Invoke-NativeMatch $c.Text $c.Buttons $c.Controls
        if ($got -eq $c.Expect) { $pass++; "PASS $($c.Id) $got" } else { "FAIL $($c.Id) expected $($c.Expect) got '$got'" }
    }
    foreach ($c in $ocrClasses) {
        $got = Invoke-OcrClassMatch $c.Text $c.Class
        if ($got -eq $c.Expect) { $pass++; "PASS $($c.Id) $got" } else { "FAIL $($c.Id) expected $($c.Expect) got '$got'" }
    }
    foreach ($c in $shadowed) {
        $board = Join-Path $dir ($c.Id + '.brd')
        Write-Lock $board $c.Lock
        $got = Invoke-ShadowedDecision $c $board
        if ($got -eq $c.Expect) { $pass++; "PASS $($c.Id) $got" } else { "FAIL $($c.Id) expected $($c.Expect) got '$got'" }
    }
    foreach ($c in $standins) {
        $why = Invoke-Standin $c
        if (-not $why) { $pass++; "PASS $($c.Id) $($c.Expect)" } else { "FAIL $($c.Id) expected $($c.Expect): $why" }
    }
} finally {
    Remove-Item -LiteralPath $dir -Recurse -Force -ErrorAction SilentlyContinue
}
"$pass/$total passed (self=$selfName pid=$PID, dead pid=$deadPid)"
if ($total -gt 0 -and $pass -eq $total) { exit 0 } else { exit 1 }
