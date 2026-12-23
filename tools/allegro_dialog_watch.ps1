<#
allegro_dialog_watch.ps1 - watch a freshly launched Allegro GUI for startup
dialogs and answer the three whose answer is already decided.

  powershell -NoProfile -ExecutionPolicy Bypass -File allegro_dialog_watch.ps1 `
      -AllegroPid <pid> -DesignPath <board.brd> [-DesignName <name>] [-TimeoutSec 240]

  powershell -NoProfile -ExecutionPolicy Bypass -File allegro_dialog_watch.ps1 `
      -LockDecisionOnly -DesignPath <board.brd> [-AllegroPid <pid>]
      # test hook, no GUI, no OCR

  powershell -NoProfile -ExecutionPolicy Bypass -File allegro_dialog_watch.ps1 `
      -TitleReadyOnly -Title <title> [-DesignName <name>]   # test hook

  powershell -NoProfile -ExecutionPolicy Bypass -File allegro_dialog_watch.ps1 `
      -RuleMatchOnly -OcrText <dialog OCR text> [-OcrWindowClass <class>]
      # test hook: the rule's name, or NONE; -OcrWindowClass is the class of
      # the window the text was read from (a #32770 read by OCR gives NONE)

  powershell -NoProfile -ExecutionPolicy Bypass -File allegro_dialog_watch.ps1 `
      -RuleMatchOnly -OcrText <dialog text> -NativeButtons 'push:OK|check:...' `
      [-NativeControls 'Static|Edit:readonly|ComboBox']
      # test hook for a #32770 dialog: kind:label per Button control, kinds
      # push, push-disabled, check, radio, group; -NativeControls gives the
      # class of each other visible control, :readonly for ES_READONLY

Run it right after starting allegro.exe; it returns once the main window
title shows the design. docs/dialog-watch.md has the verification record.

How dialogs are read
  Every visible top-level window of the process except the largest (the main
  frame) is a dialog. Two kinds occur:
  - Allegro 17.4 draws its dialogs with its own Qt (window class
    Qt5QWindowIcon, title "Allegro PCB Designer"). An EnumWindows search for
    #32770 finds none, and UI Automation reaches the window but reads no text
    inside it. So the window is captured with PrintWindow, inverted
    (Allegro's light-on-dark text OCRs badly), scaled 2x, and read with
    Windows.Media.Ocr.
  - Allegro 17.2 shows the SPMHDB-212 notice in a native Win32 dialog (class
    #32770, a MessageBox). Its Static and Edit controls are read with
    WM_GETTEXT (GetWindowText cannot read a control in another process), and
    each Button control gives its label, style, enabled state and control id.
    No OCR. A #32770 whose controls hold no text and no button is read by
    OCR like a Qt dialog, but only reported, never answered.

How a button is pressed
  Qt dialog: the OCR word box of the button label gives its position; a
  posted WM_LBUTTONDOWN/UP at that client point clicks it without moving the
  mouse.
  #32770 dialog: WM_COMMAND (BN_CLICKED) with the button's own control id is
  posted to its parent. The id is read, not assumed: the one button of a
  MessageBox with MB_OK has id 2 (IDCANCEL), not 1.
  Either way nothing confirms the press; the next poll does. A dialog that is
  still there gets pressed again (printed with "[press n/3]"), and after 3
  presses for the same rule it is printed once as STUCK and left alone. A
  dialog whose window a poll finds gone is forgotten, so a new one starts at
  press 1 (a close and a new dialog on the same handle between two polls
  look like one dialog).

Rules
  "being edited by ... override the lock"  -> Yes, ONLY for a stale local lock
      Get-LockDecision reads <DesignPath>.lck (KEY=VALUE lines written by
      Allegro: DATE, USER, HOST, PROGRAM, PID) and returns OVERRIDE only when
      HOST equals this computer's name, the owner is known to be gone, and no
      Allegro other than -AllegroPid is running. Gone means that no process
      has that PID, or that a program outside the Allegro family (allegro,
      apd, cdnsip, sip*) has reused it. APD runs as allegro.exe but writes
      PROGRAM=apd, so names are compared as a family, not one to one. The
      other-Allegro check is there because overriding a lock leaves the .lck
      as it was: a board whose .lck names a dead PID may still be open.
      Anything else - no -DesignPath, no .lck or one that cannot be read, no
      HOST or usable PID, another host, owner still running, a process query
      that failed - is REPORT: the dialog is printed and left open, because
      the board may really be open elsewhere. The .lck read is the one of
      -DesignPath; the file name in the dialog is not compared with it,
      because OCR misreads names.
  "design created using release ... will be updated"  -> Yes
      Opening a board saved by an older release. Nothing changes on disk
      until a save; after a save, the older release can no longer open it.
  "WARNING(SPMHDB-212): Design features are disabled ..."  -> OK
      (17.2 words it "Design feature(s) are disabled ... product and
      option(s)" and labels the button in the Windows UI language: on a
      zh-TW Windows U+78BA U+5B9A, the Chinese for OK.) The product/tier
      notice when the licensed product is below the
      design's required capability (e.g. Maximum Crosstalk). OK is the only
      button and only acknowledges it: the features stay disabled in this
      session and nothing changes on disk. Both the code SPMHDB-212 and
      "design feature(s) ... disabled" must be read. In a Qt dialog the
      words must hold exactly one OK and no other button word (Cancel, Yes,
      No, Retry, Ignore, Abort, Close). In a #32770 dialog the dialog must
      have exactly one visible Button control, and it must be an enabled
      push button labelled OK or its zh-TW form; a second button, a check box, a radio
      button or a group box means it is only reported. Every other visible
      control must be a Static or a read-only Edit: a combo box, a list
      box, an editable Edit or any other control means it is only
      reported. Other SPMHDB notices are not answered.
  In a #32770 dialog only the SPMHDB-212 rule applies: a lock or
  release-update question drawn as #32770 is reported, never answered.
  anything else -> printed once with its text, left open

Verified only on: Allegro 17.4-2019 S024 GUI launches (Qt dialogs), 100%
display scaling, dialogs drawn light-on-dark, and the zh-Hant-TW OCR
recognizer; the #32770 path on a stand-in MessageBox (see
test_allegro_dialog_watch.ps1) and on Allegro 17.2-2016 S083 GUI launches
(see docs/dialog-watch.md), where only the SPMHDB-212 notice was #32770.
Not for -nographic runs (no windows exist), and dialogs owned by other
processes (for example a sign-in prompt of another program) are not seen at all.

Exit codes
  0  main window title shows the design (any design if -DesignName is omitted);
     -DesignName is a literal, case-insensitive substring, so [ ] * ? in a
     board name are not wildcards
     -LockDecisionOnly, -TitleReadyOnly, -RuleMatchOnly: decision printed
  1  Allegro exited
  2  timeout
  3  timeout after an unhandled dialog: one printed as DIALOG (even if it was
     closed later), or a pressed one still open (whether or not it was printed
     as STUCK)
  4  no Windows OCR recognizer available
  5  bad arguments
#>
param(
    [int] $AllegroPid = 0,
    [string] $DesignName = '',
    [string] $DesignPath = '',
    [int] $TimeoutSec = 240,
    [switch] $LockDecisionOnly,
    [switch] $TitleReadyOnly,
    [string] $Title = '',
    [switch] $RuleMatchOnly,
    [string] $OcrText = '',
    [string] $OcrWindowClass = '',
    [string] $NativeButtons = '',
    [string] $NativeControls = ''
)

# The dialogs with a decided answer. Pattern is matched against the dialog's
# whole text; Button is the OCR word clicked; LockGuard adds the lock rule;
# SoleButton: only when Button is the dialog's one and only button word;
# Native: also answered in a #32770 dialog (see Get-NativeButton).
$rules = @(
    @{ Name = 'design lock';    Pattern = '(?i)being edited by.*override the lock'; Button = 'Yes'; LockGuard = $true }
    @{ Name = 'release update'; Pattern = '(?i)design created using release.*updated'; Button = 'Yes'; LockGuard = $false }
    # \W{0,2}: the OCR may read the hyphen as a dash or split it with a space;
    # (?!\d): the code must end after 212 (SPMHDB-2120 is another notice);
    # feature(s): 17.4 says "Design features", 17.2 "Design feature(s)"
    @{ Name = 'product tier notice'; Pattern = '(?is)SPMHDB\W{0,2}212(?!\d).*design feature(?:s|\s?\(s\)).*disabled'; Button = 'OK'; LockGuard = $false; SoleButton = $true; Native = $true }
)

$ButtonWords = '^(OK|Cancel|Yes|No|Retry|Ignore|Abort|Close)$'
# OK as a MessageBox labels it on a zh-TW Windows (U+78BA U+5B9A); kept as
# code points so this file stays ASCII for Windows PowerShell 5.1.
$OkZhTw = [string][char]0x78BA + [char]0x5B9A

# True when $Button occurs exactly once among the OCR words and no other
# button word does: an OK in the message text, or an OK/Cancel dialog, is
# not the single-OK notice the rule was written for.
function Test-SoleButton([string[]] $Words, [string] $Button) {
    $same = @($Words | Where-Object { $_ -ieq $Button })
    $other = @($Words | Where-Object { $_ -imatch $ButtonWords -and $_ -ine $Button })
    return ($same.Count -eq 1 -and $other.Count -eq 0)
}

# A #32770 button label as a rule's button word: the & mnemonic marker and a
# trailing "(O)"-style accelerator are dropped, and the zh-TW OK reads as OK.
function Get-ButtonWord([string] $Label) {
    $word = ($Label -replace '&', '' -replace '\s*\(\w\)\s*$', '').Trim()
    if ($word -eq $OkZhTw) { return 'OK' }
    return $word
}

# True for a visible #32770 control that only shows text: a Static, or an
# Edit with ES_READONLY. Button controls are counted apart; anything else (a
# combo box, a list box, an editable Edit, a RichEdit) asks for input.
function Test-TextControl([string] $Class, [int] $Style) {
    if ($Class -ieq 'Static') { return $true }
    return ($Class -ieq 'Edit' -and ($Style -band 0x0800) -ne 0)                # ES_READONLY
}

# The button to press in a #32770 dialog, or $null. $Dialog is a
# Read-NativeDialog record. The rule must be Native, the dialog must have no
# other control (Others, see Test-TextControl), and it must have exactly one
# visible Button control: an enabled push button whose label is the rule's
# button. A second button, a check box, a radio button or a group box (all
# Button controls) is a choice.
function Get-NativeButton($Dialog, $Rule) {
    if (-not $Rule.Native -or @($Dialog.Others).Count -ne 0 -or @($Dialog.Buttons).Count -ne 1) { return $null }
    $b = @($Dialog.Buttons)[0]
    if ($b.Push -and $b.Enabled -and (Get-ButtonWord $b.Label) -ieq $Rule.Button) { return $b }
    return $null
}

# $Dialog: a #32770 read from its controls (Read-NativeDialog); its Buttons
# and Others decide and $Words is not used.
function Find-Rule([string] $Text, [string[]] $Words, $Dialog = $null) {
    foreach ($rule in $rules) {
        if ($Text -notmatch $rule.Pattern) { continue }
        if ($Dialog) {
            if (-not (Get-NativeButton $Dialog $rule)) { continue }
        } elseif ($rule.SoleButton -and -not (Test-SoleButton $Words $rule.Button)) { continue }
        return $rule
    }
    return $null
}

# The rule for a dialog read by OCR, or $null. A #32770 read by OCR (its
# controls held no text and no button) is only reported: in a #32770 only
# the Native rule may answer, and only from its controls.
function Find-OcrRule([string] $Class, [string] $Text, [string[]] $Words) {
    if ($Class -eq '#32770') { return $null }
    return Find-Rule $Text $Words
}

# True for a program or process name (with or without .exe) of a tool that
# writes Allegro lock files. APD is allegro.exe -apd.
function Test-AllegroFamily([string] $Name) {
    return $Name -match '^\s*(allegro|apd|cdnsip|sip.*?)(\.exe)?\s*$'
}

# OVERRIDE only when the lock's owner is known to be gone; whatever cannot be
# determined is a REPORT. Uses $AllegroPid itself, so the main loop and
# -LockDecisionOnly cannot differ in what they pass.
function Get-LockDecision([string] $Path) {
    if (-not $Path) { return 'REPORT:no-design-path' }
    $lck = "$Path.lck"
    if (-not (Test-Path -LiteralPath $lck -PathType Leaf)) { return 'REPORT:no-lock-file' }
    try { $lines = [System.IO.File]::ReadAllLines($lck) } catch { return 'REPORT:lock-unreadable' }
    $fields = @{}
    foreach ($line in $lines) {
        if ($line -match '^\s*([A-Za-z_]+)\s*=\s*(.*?)\s*$') { $fields[$Matches[1].ToUpper()] = $Matches[2] }
    }
    # Digits only: TryParse alone takes -1 and +5, and PID 0 is the idle process.
    $lockPid = 0
    if (-not $fields['HOST'] -or $fields['PID'] -notmatch '^[0-9]+$' -or
        -not [int]::TryParse($fields['PID'], [ref] $lockPid) -or $lockPid -eq 0) { return 'REPORT:incomplete-lock' }
    if ($fields['HOST'] -ine $env:COMPUTERNAME) { return 'REPORT:other-host' }

    # "No such process" is the only error that means the owner is gone.
    $gone = $false
    try { $owner = Get-Process -Id $lockPid -ErrorAction Stop }
    catch {
        if ($_.FullyQualifiedErrorId -notlike 'NoProcessFoundForGivenId*') { return 'REPORT:lock-check-failed' }
        $gone = $true
    }
    if (-not $gone) {
        # A live PID is a reused one only when the lock names a program of the
        # Allegro family and the process has a name that is not one.
        if (-not (Test-AllegroFamily $fields['PROGRAM']) -or -not $owner.ProcessName -or
            (Test-AllegroFamily $owner.ProcessName)) { return 'REPORT:lock-owner-alive' }
    }

    if ($AllegroPid -gt 0) {
        try { $others = @(Get-Process -ErrorAction Stop | Where-Object { $_.Id -ne $AllegroPid -and (Test-AllegroFamily $_.ProcessName) }) }
        catch { return 'REPORT:other-allegro-running' }
        if ($others.Count -gt 0) { return 'REPORT:other-allegro-running' }
    }
    return 'OVERRIDE'
}

function Test-TitleReady([string] $WindowTitle, [string] $Name) {
    # Literal match: -like would read [ ] * ? in a board name as a pattern.
    if ($Name) { return $WindowTitle.IndexOf($Name, [StringComparison]::OrdinalIgnoreCase) -ge 0 }
    return $WindowTitle -match ': '
}

if ($LockDecisionOnly) {
    Get-LockDecision $DesignPath
    exit 0
}
if ($TitleReadyOnly) {
    Test-TitleReady $Title $DesignName
    exit 0
}
if ($RuleMatchOnly) {
    if ($NativeButtons -or $NativeControls) {
        if ($OcrWindowClass) { 'BAD ARGUMENTS: -OcrWindowClass is for OCR text, not with -NativeButtons or -NativeControls'; exit 5 }
        $kinds = @{ 'push' = @($true, $true); 'push-disabled' = @($true, $false)
                    'check' = @($false, $true); 'radio' = @($false, $true); 'group' = @($false, $true) }
        $buttons = New-Object System.Collections.ArrayList
        if ($NativeButtons) {
            foreach ($spec in ($NativeButtons -split '\|')) {
                $kind, $label = $spec -split ':', 2
                if (-not $kinds.ContainsKey($kind)) { "BAD ARGUMENTS: -NativeButtons kind '$kind'"; exit 5 }
                [void]$buttons.Add(@{ Label = $label; Push = $kinds[$kind][0]; Enabled = $kinds[$kind][1] })
            }
        }
        # As Read-NativeDialog builds Others: one class per control, :readonly
        # standing for ES_READONLY in its style.
        $others = New-Object System.Collections.ArrayList
        if ($NativeControls) {
            foreach ($spec in ($NativeControls -split '\|')) {
                $class, $flag = $spec -split ':', 2
                if (-not $class -or $class -ieq 'Button' -or ($flag -and $flag -ne 'readonly')) { "BAD ARGUMENTS: -NativeControls '$spec'"; exit 5 }
                $style = if ($flag) { 0x0800 } else { 0 }
                if (-not (Test-TextControl $class $style)) { [void]$others.Add($class) }
            }
        }
        $hit = Find-Rule $OcrText @() @{ Buttons = $buttons.ToArray(); Others = $others.ToArray() }
    } else {
        $hit = Find-OcrRule $OcrWindowClass $OcrText @($OcrText -split '\s+' | Where-Object { $_ })
    }
    if ($hit) { $hit.Name } else { 'NONE' }
    exit 0
}
if ($AllegroPid -le 0) { 'BAD ARGUMENTS: -AllegroPid is required'; exit 5 }

Add-Type -AssemblyName System.Drawing, System.Runtime.WindowsRuntime
Add-Type @'
using System; using System.Text; using System.Runtime.InteropServices;
public static class AdwWin32 {
  public delegate bool EnumProc(IntPtr h, IntPtr l);
  [StructLayout(LayoutKind.Sequential)] public struct RECT { public int L, T, R, B; }
  [StructLayout(LayoutKind.Sequential)] public struct POINT { public int X, Y; }
  [DllImport("user32.dll")] public static extern bool EnumWindows(EnumProc cb, IntPtr l);
  [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
  [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr h);
  [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr h, out RECT r);
  [DllImport("user32.dll")] public static extern int GetWindowText(IntPtr h, StringBuilder s, int n);
  [DllImport("user32.dll")] public static extern bool PrintWindow(IntPtr h, IntPtr hdc, uint flags);
  [DllImport("user32.dll")] public static extern bool ScreenToClient(IntPtr h, ref POINT p);
  [DllImport("user32.dll")] public static extern bool PostMessage(IntPtr h, uint msg, IntPtr w, IntPtr l);
  [DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern int GetClassName(IntPtr h, StringBuilder s, int n);
  [DllImport("user32.dll")] public static extern bool EnumChildWindows(IntPtr parent, EnumProc cb, IntPtr l);
  [DllImport("user32.dll")] public static extern IntPtr GetParent(IntPtr h);
  [DllImport("user32.dll")] public static extern int GetDlgCtrlID(IntPtr h);
  [DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern int GetWindowLong(IntPtr h, int index);
  [DllImport("user32.dll")] public static extern bool IsWindowEnabled(IntPtr h);
  [DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern IntPtr SendMessageTimeout(
      IntPtr h, uint msg, IntPtr w, IntPtr l, uint flags, uint ms, out IntPtr result);
  [DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern IntPtr SendMessageTimeout(
      IntPtr h, uint msg, IntPtr w, StringBuilder l, uint flags, uint ms, out IntPtr result);
}
'@
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics, ContentType = WindowsRuntime]
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
$null = [Windows.Globalization.Language, Windows.Globalization, ContentType = WindowsRuntime]
$asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' } | Select-Object -First 1
function Await($op, [Type]$type) {
    $task = $asTask.MakeGenericMethod($type).Invoke($null, @($op)); $task.Wait(); $task.Result
}
$ocr = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage((New-Object Windows.Globalization.Language 'en-US'))
if (-not $ocr) { $ocr = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages() }
if (-not $ocr) { 'NO OCR ENGINE: install a Windows OCR language (Settings > Language)'; exit 4 }

$Scale = 2

function Get-ClassName([IntPtr]$h) {
    $s = New-Object System.Text.StringBuilder 256
    [void][AdwWin32]::GetClassName($h, $s, 256)
    return $s.ToString()
}

# WM_GETTEXT, because GetWindowText cannot read a control of another process.
# SMTO_ABORTIFHUNG: a hung Allegro gives '' instead of blocking the watcher.
function Get-ControlText([IntPtr]$h) {
    $len = [IntPtr]::Zero
    if ([AdwWin32]::SendMessageTimeout($h, 0x000E, [IntPtr]::Zero, [IntPtr]::Zero, 2, 1000, [ref]$len) -eq [IntPtr]::Zero) { return '' }  # WM_GETTEXTLENGTH
    $n = [Math]::Min([int]$len + 1, 32768)
    $s = New-Object System.Text.StringBuilder $n
    $got = [IntPtr]::Zero
    if ([AdwWin32]::SendMessageTimeout($h, 0x000D, [IntPtr]$n, $s, 2, 1000, [ref]$got) -eq [IntPtr]::Zero) { return '' }      # WM_GETTEXT
    return $s.ToString()
}

# Reads a #32770 dialog from its controls. Returns @{ Text; Buttons; Others }
# or $null when no control holds text and there is no button. Text is the
# visible Static/Edit text, whitespace collapsed, then each button label in
# [ ]. Buttons: one entry per visible Button control (push buttons, check
# boxes, radio buttons and group boxes are all class Button). Others: the
# class of each other visible control that is not text (Test-TextControl).
function Read-NativeDialog($win) {
    $kids = New-Object System.Collections.ArrayList
    $cb = [AdwWin32+EnumProc]{ param($h, $l); [void]$kids.Add($h); return $true }
    [void][AdwWin32]::EnumChildWindows($win.Handle, $cb, [IntPtr]::Zero)
    $texts = New-Object System.Collections.ArrayList
    $buttons = New-Object System.Collections.ArrayList
    $others = New-Object System.Collections.ArrayList
    foreach ($h in $kids) {
        if (-not [AdwWin32]::IsWindowVisible($h)) { continue }
        $class = Get-ClassName $h
        $style = [AdwWin32]::GetWindowLong($h, -16)                                # GWL_STYLE
        if ($class -ieq 'Button') {
            $kind = $style -band 0xF                                               # BS_TYPEMASK
            [void]$buttons.Add(@{
                Label = Get-ControlText $h; Handle = $h; Id = [AdwWin32]::GetDlgCtrlID($h)
                Push = ($kind -eq 0 -or $kind -eq 1)                               # BS_PUSHBUTTON, BS_DEFPUSHBUTTON
                Enabled = [AdwWin32]::IsWindowEnabled($h) })
            continue
        }
        if (-not (Test-TextControl $class $style)) { [void]$others.Add($class) }
        if ($class -ieq 'Static' -or $class -ieq 'Edit' -or $class -like 'RichEdit*') {
            $t = (Get-ControlText $h).Trim()
            if ($t) { [void]$texts.Add($t) }
        }
    }
    if ($texts.Count -eq 0 -and $buttons.Count -eq 0) { return $null }
    $labels = @($buttons | ForEach-Object { "[$($_.Label)]" })
    $text = ((@($texts) + $labels) -join ' ') -replace '\s+', ' '
    return @{ Text = $text.Trim(); Buttons = $buttons.ToArray(); Others = $others.ToArray() }
}

# BN_CLICKED from the button, posted to the window that owns its id.
function Press-NativeButton($button) {
    $parent = [AdwWin32]::GetParent($button.Handle)
    $w = [IntPtr]($button.Id -band 0xFFFF)
    [void][AdwWin32]::PostMessage($parent, 0x0111, $w, $button.Handle)              # WM_COMMAND
}

function Get-TopWindows([int]$procId) {
    $list = New-Object System.Collections.ArrayList
    $cb = [AdwWin32+EnumProc]{
        param($h, $l)
        $owner = [uint32]0
        [void][AdwWin32]::GetWindowThreadProcessId($h, [ref]$owner)
        if ($owner -eq $procId -and [AdwWin32]::IsWindowVisible($h)) {
            $r = New-Object AdwWin32+RECT
            [void][AdwWin32]::GetWindowRect($h, [ref]$r)
            $t = New-Object System.Text.StringBuilder 512
            [void][AdwWin32]::GetWindowText($h, $t, 512)
            [void]$list.Add([pscustomobject]@{
                Handle = $h; Title = $t.ToString(); Rect = $r; Class = Get-ClassName $h
                Area = ($r.R - $r.L) * ($r.B - $r.T) })
        }
        return $true
    }
    [void][AdwWin32]::EnumWindows($cb, [IntPtr]::Zero)
    return $list
}

# Returns @{ Text; Words = @(@{ Text; X; Y }) } with X/Y = word centre in window-rect pixels.
function Read-Window($win) {
    $w = $win.Rect.R - $win.Rect.L; $hgt = $win.Rect.B - $win.Rect.T
    if ($w -le 0 -or $hgt -le 0) { return $null }
    $png = Join-Path $env:TEMP ("allegro_dialog_{0}.png" -f $win.Handle)
    try {
        $bmp = New-Object System.Drawing.Bitmap $w, $hgt
        $g = [System.Drawing.Graphics]::FromImage($bmp); $hdc = $g.GetHdc()
        [void][AdwWin32]::PrintWindow($win.Handle, $hdc, 2)
        $g.ReleaseHdc($hdc); $g.Dispose()
        $big = New-Object System.Drawing.Bitmap ($w * $Scale), ($hgt * $Scale)
        $g2 = [System.Drawing.Graphics]::FromImage($big)
        $g2.InterpolationMode = [System.Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
        $cm = New-Object System.Drawing.Imaging.ColorMatrix
        $cm.Matrix00 = -1; $cm.Matrix11 = -1; $cm.Matrix22 = -1
        $cm.Matrix40 = 1; $cm.Matrix41 = 1; $cm.Matrix42 = 1
        $ia = New-Object System.Drawing.Imaging.ImageAttributes; $ia.SetColorMatrix($cm)
        $g2.DrawImage($bmp, (New-Object System.Drawing.Rectangle 0, 0, ($w * $Scale), ($hgt * $Scale)),
                      0, 0, $w, $hgt, [System.Drawing.GraphicsUnit]::Pixel, $ia)
        $g2.Dispose(); $bmp.Dispose()
        $big.Save($png, [System.Drawing.Imaging.ImageFormat]::Png); $big.Dispose()

        $file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($png)) ([Windows.Storage.StorageFile])
        $stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
        try {
            $dec = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
            $sb = Await ($dec.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
            $res = Await ($ocr.RecognizeAsync($sb)) ([Windows.Media.Ocr.OcrResult])
        } finally { $stream.Dispose() }
    } finally {
        Remove-Item -LiteralPath $png -Force -ErrorAction SilentlyContinue
    }
    $words = foreach ($line in $res.Lines) {
        foreach ($word in $line.Words) {
            $b = $word.BoundingRect
            @{ Text = $word.Text; X = [int](($b.X + $b.Width / 2) / $Scale); Y = [int](($b.Y + $b.Height / 2) / $Scale) }
        }
    }
    return @{ Text = $res.Text; Words = @($words) }
}

function Click-At($win, [int]$x, [int]$y) {
    $pt = New-Object AdwWin32+POINT
    $pt.X = $win.Rect.L + $x; $pt.Y = $win.Rect.T + $y
    [void][AdwWin32]::ScreenToClient($win.Handle, [ref]$pt)
    $lp = [IntPtr](($pt.Y -shl 16) -bor ($pt.X -band 0xFFFF))
    [void][AdwWin32]::PostMessage($win.Handle, 0x0200, [IntPtr]::Zero, $lp)   # WM_MOUSEMOVE
    [void][AdwWin32]::PostMessage($win.Handle, 0x0201, [IntPtr]1, $lp)        # WM_LBUTTONDOWN
    [void][AdwWin32]::PostMessage($win.Handle, 0x0202, [IntPtr]::Zero, $lp)   # WM_LBUTTONUP
}

$reported = @{}
# Presses per dialog, keyed by window handle and rule (not the text: OCR text
# flickers). A dialog still open after $MaxPresses presses ignored them: it is
# printed once as STUCK ($stuck) and not pressed again. Both forget a dialog
# as soon as its window is gone, so a later dialog that gets the same handle
# starts from zero. At the deadline a pressed dialog that is still open counts
# as unhandled (exit 3), stuck or not.
$pressed = @{}
$stuck = @{}
$MaxPresses = 3
$deadline = (Get-Date).AddSeconds($TimeoutSec)
while ((Get-Date) -lt $deadline) {
    if (-not (Get-Process -Id $AllegroPid -ErrorAction SilentlyContinue)) { "EXITED pid=$AllegroPid"; exit 1 }

    $wins = @(Get-TopWindows $AllegroPid | Sort-Object Area -Descending)
    $open = @($wins | ForEach-Object { [string]$_.Handle })
    foreach ($k in @($pressed.Keys)) {
        if ($open -notcontains $k.Split('|')[0]) { $pressed.Remove($k); $stuck.Remove($k) }
    }
    if ($wins.Count -gt 0) {
        $main = $wins[0]
        $ready = Test-TitleReady $main.Title $DesignName
        if ($ready -and $wins.Count -eq 1) { "READY '$($main.Title)'"; exit 0 }

        foreach ($win in ($wins | Select-Object -Skip 1)) {
            $key = [string]$win.Handle
            $native = $null
            try {
                if ($win.Class -eq '#32770') { $native = Read-NativeDialog $win }
                $seen = if ($native) { $native } else { Read-Window $win }
            } catch {
                if (-not $reported.ContainsKey("err$key")) { $reported["err$key"] = 1; "READ ERROR '$($win.Title)': $($_.Exception.Message)" }
                continue
            }
            if (-not $seen) { continue }
            if ($native) {
                $rule = Find-Rule $native.Text @() $native
                if ($rule) {
                    $pkey = "$key|$($rule.Name)"
                    if ([int]$pressed[$pkey] -ge $MaxPresses) {
                        if (-not $stuck.ContainsKey($pkey)) {
                            $stuck[$pkey] = 1
                            "STUCK $($rule.Name): '$($win.Title)' #32770 still open after $MaxPresses presses: $($native.Text)"
                        }
                        continue
                    }
                    $pressed[$pkey] = [int]$pressed[$pkey] + 1
                    $button = Get-NativeButton $native $rule
                    Press-NativeButton $button
                    $try = if ($pressed[$pkey] -gt 1) { " [press $($pressed[$pkey])/$MaxPresses]" } else { '' }
                    "HANDLED $($rule.Name) -> $($rule.Button) (#32770 button id $($button.Id))$($try): $($native.Text)"
                    $reported.Remove($key)
                    Start-Sleep -Milliseconds 1500
                    continue
                }
                # Control text does not flicker like OCR, so compare all of it.
                if ($reported[$key] -cne $native.Text) {
                    $reported[$key] = $native.Text
                    "DIALOG '$($win.Title)' #32770: $($native.Text)"
                }
                continue
            }
            $why = if ($win.Class -eq '#32770') { ' #32770 (OCR)' } else { '' }
            $rule = Find-OcrRule $win.Class $seen.Text @($seen.Words | ForEach-Object { $_.Text })
            if ($rule -and $rule.LockGuard) {
                $decision = Get-LockDecision $DesignPath
                if ($decision -ne 'OVERRIDE') { $why = " [$decision]"; $rule = $null }
            }
            $button = if ($rule) { $seen.Words | Where-Object { $_.Text -ieq $rule.Button } | Select-Object -First 1 }
            if ($button) {
                $pkey = "$key|$($rule.Name)"
                if ([int]$pressed[$pkey] -ge $MaxPresses) {
                    if (-not $stuck.ContainsKey($pkey)) {
                        $stuck[$pkey] = 1
                        "STUCK $($rule.Name): '$($win.Title)' still open after $MaxPresses presses: $($seen.Text)"
                    }
                    continue
                }
                $pressed[$pkey] = [int]$pressed[$pkey] + 1
                Click-At $win $button.X $button.Y
                $try = if ($pressed[$pkey] -gt 1) { " [press $($pressed[$pkey])/$MaxPresses]" } else { '' }
                "HANDLED $($rule.Name) -> $($rule.Button)$($try): $($seen.Text)"
                $reported.Remove($key)
                Start-Sleep -Milliseconds 1500
                continue
            }
            # OCR of the dialog icon flickers between readings ("| |" vs a
            # Roman numeral), so compare letters and digits only.
            $norm = $seen.Text -replace '[^A-Za-z0-9]', ''
            if ($reported[$key] -ne $norm) {
                $reported[$key] = $norm
                "DIALOG '$($win.Title)'$($why): $($seen.Text)"
            }
        }
    }
    Start-Sleep -Milliseconds 1000
}
# One more look: the last press may have come just before the deadline, or a
# pressed dialog may have become unreadable since.
$open = @(Get-TopWindows $AllegroPid | ForEach-Object { [string]$_.Handle })
$pressedOpen = @($pressed.Keys | Where-Object { $open -contains $_.Split('|')[0] })
if (@($reported.Keys | Where-Object { $_ -notlike 'err*' }).Count -gt 0 -or $pressedOpen.Count -gt 0) { "TIMEOUT with unhandled dialog(s)"; exit 3 }
"TIMEOUT"; exit 2
