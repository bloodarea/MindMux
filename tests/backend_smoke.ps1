#requires -Version 7.0
<#
backend_smoke.ps1 - dynamic acceptance test for adapters\chatgpt\launcher.ps1 (ChatGPT adapter).

Requires PowerShell 7 (pwsh). Uses a throw-away, purely ASCII test root under
%LOCALAPPDATA%\Temp\cgpt-multi-backend-test-<guid>.

What it proves (all against the real OpenAI.Codex MSIX package):
  1. doctor / list / prepare contract and basic argument validation.
  2. Two profiles launched concurrently with -Minimized -VerifySeconds 50 are both
     verified (fresh top-level writes in BOTH codex-home and electron + exact
     --user-data-dir main process), get distinct PIDs, and leave the user's default
     ChatGPT main PID set unchanged.
  3. launch.cmd is exactly 4 lines, ASCII, both env vars non-empty and pointing to
     the two profile data directories; the profile's codex.exe arguments point to
     that profile's codex-home (never the default ~\.codex).
  4. Attribution: before/after every launch, every process whose command line
     references the test root is checked to reference profile data dirs only and
     NEVER the user's default %USERPROFILE%\.codex or %APPDATA%\Codex; the user's
     default ChatGPT main PID set stays unchanged. (The default instance keeps
     writing its own ~/.codex while idle, so raw mtimes there are not used as an
     assertion.)
  5. stop of profile A leaves profile B running (same PID) and default PID set unchanged.
  6. remove of a running profile is refused (profile_running).
  7. Persistence: after stop A, relaunch A reuses the same data directories with
     the same electron path in its command line, remains verified, recursive file
     counts in both data domains do not decrease, pre-existing top-level files are
     still present, and config.toml still carries cli_auth_credentials_store = "file".
  8. Final cleanup: both profiles recycled via remove, temp root deleted, no
     process references the test root, default PID set still unchanged.

On failure the temp root (with launcher.log files and smoke-report.txt) is kept for
evidence and test processes are stopped by exact --user-data-dir match only.
Exit code 0 = PASS, 1 = FAIL. Never logs in, never reads auth.json contents.
#>

[CmdletBinding()]
param(
    [string]$Launcher = '',
    [int]$VerifySeconds = 50
)

$ErrorActionPreference = 'Stop'
$WarningPreference = 'SilentlyContinue'
$InformationPreference = 'SilentlyContinue'
$VerbosePreference = 'SilentlyContinue'
$ProgressPreference = 'SilentlyContinue'
try { [Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false) } catch { }

if ([string]::IsNullOrEmpty($Launcher)) { $Launcher = Join-Path (Split-Path -Parent $PSScriptRoot) 'adapters\chatgpt\launcher.ps1' }
$script:LauncherPath = [System.IO.Path]::GetFullPath($Launcher)
$script:ProjectDir = Split-Path -Parent $script:LauncherPath
$script:VerifySeconds = [int]$VerifySeconds
$script:IdPattern = '^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$'
$script:PwshExe = [System.Environment]::ProcessPath
if (-not $script:PwshExe -or ([System.IO.Path]::GetFileNameWithoutExtension($script:PwshExe) -ne 'pwsh')) { $script:PwshExe = (Get-Process -Id $PID).Path }

$script:Checks = New-Object 'System.Collections.Generic.List[object]'
$script:FailCount = 0
$script:ReportLines = New-Object 'System.Collections.Generic.List[string]'

$script:CodexDefaultDir = Join-Path $env:USERPROFILE '.codex'
$script:RoamingDefaultDir = Join-Path $env:APPDATA 'Codex'
$script:BaselineDefaultMains = @()
$script:TempRoot = ''

# ---------------------------------------------------------------------------
# Reporting helpers
# ---------------------------------------------------------------------------

function Write-Report {
    param([string]$Text)
    $script:ReportLines.Add($Text)
    Write-Host $Text
}

function Check {
    param([string]$Name, [bool]$Condition, [string]$Detail = '')
    $line = '[PASS] ' + $Name
    if ($Detail) { $line = $line + ' -- ' + $Detail }
    if (-not $Condition) {
        $line = '[FAIL] ' + $Name
        if ($Detail) { $line = $line + ' -- ' + $Detail }
        $script:FailCount++
    }
    $script:Checks.Add([pscustomobject]@{ ok = [bool]$Condition; name = $Name; detail = $Detail })
    Write-Report $line
}

function Check-Critical {
    param([string]$Name, [bool]$Condition, [string]$Detail = '')
    Check $Name $Condition $Detail
    if (-not $Condition) { throw ('critical check failed: ' + $Name) }
}

# ---------------------------------------------------------------------------
# Launcher invocation (child pwsh, stdout/stderr captured separately)
# ---------------------------------------------------------------------------

function Invoke-Launcher {
    param([string[]]$Arguments)
    $psi = [System.Diagnostics.ProcessStartInfo]::new()
    $psi.FileName = $script:PwshExe
    $psi.UseShellExecute = $false
    $psi.CreateNoWindow = $true
    $psi.RedirectStandardInput = $true
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    foreach ($a in @('-NoProfile', '-NonInteractive', '-File', $script:LauncherPath) + $Arguments) { [void]$psi.ArgumentList.Add([string]$a) }
    $psi.WorkingDirectory = $script:ProjectDir
    $p = [System.Diagnostics.Process]::Start($psi)
    try { $p.StandardInput.Close() } catch { }
    $outTask = $p.StandardOutput.ReadToEndAsync()
    $errTask = $p.StandardError.ReadToEndAsync()
    $deadline = [DateTime]::UtcNow.AddMilliseconds(180000 + $script:VerifySeconds * 1000)
    while (-not $p.WaitForExit(200)) {
        if ([DateTime]::UtcNow -gt $deadline) { try { $p.Kill($true) } catch { }; break }
    }
    $out = ''
    $err = ''
    try { $out = $outTask.GetAwaiter().GetResult() } catch { }
    try { $err = $errTask.GetAwaiter().GetResult() } catch { }
    $code = -1
    try { $p.WaitForExit(); $code = $p.ExitCode } catch { }
    $lines = @($out -split "`r?`n" | Where-Object { $_.Length -gt 0 })
    $json = $null
    if ($lines.Count -ge 1) { try { $json = $lines[0] | ConvertFrom-Json } catch { $json = $null } }
    return [pscustomobject]@{ ExitCode = $code; Out = $out; Err = $err; Lines = $lines; Json = $json }
}

function Get-ResSummary {
    param($Res)
    $s = 'exit=' + $Res.ExitCode + ' lines=' + $Res.Lines.Count + ' out=' + (($Res.Lines) -join ' | ')
    if ($Res.Err) { $s = $s + ' stderr=' + (($Res.Err -replace '\s+', ' ').Trim()) }
    return $s
}

function Check-CliShape {
    param([string]$Label, $Res, [int]$ExpectExit)
    Check ($Label + ': stdout is exactly one non-empty JSON line') ($Res.Lines.Count -eq 1) ('lines=' + $Res.Lines.Count + ' stderr=' + (($Res.Err -replace '\s+', ' ').Trim()))
    Check ($Label + ': exit code is ' + $ExpectExit) ($Res.ExitCode -eq $ExpectExit) ('exit=' + $Res.ExitCode)
    Check ($Label + ': stdout parses as JSON object') ($null -ne $Res.Json) ''
    if ($null -ne $Res.Json) {
        Check ($Label + ': ok is ' + $(if ($ExpectExit -eq 0) { 'true' } else { 'false' })) ($Res.Json.ok -eq ($ExpectExit -eq 0)) ('ok=' + $Res.Json.ok)
    }
}

# ---------------------------------------------------------------------------
# Default ChatGPT / default data snapshots
# ---------------------------------------------------------------------------

function Test-ProfileConfigLine {
    param([string]$ProfileDir)
    $p = [System.IO.Path]::Combine($ProfileDir, 'codex-home', 'config.toml')
    if (-not [System.IO.File]::Exists($p)) { return $false }
    try {
        $t = [System.IO.File]::ReadAllText($p)
        return [bool]($t -match '(?m)^\s*cli_auth_credentials_store\s*=\s*"file"\s*$')
    } catch { return $false }
}

# The default ChatGPT instance legitimately writes its own ~/.codex while idle.
# What must never happen is a *test* process pointing at the default data dirs.
# Every process whose command line references the test root must reference the
# profile dirs of that root only and must not mention default .codex / Roaming\Codex.
function Check-TestProcessAttribution {
    param([string]$Label)
    $bad = New-Object 'System.Collections.Generic.List[string]'
    $procs = @(Get-CimInstance -ClassName Win32_Process -ErrorAction SilentlyContinue | Where-Object {
            $_.CommandLine -and ($_.CommandLine.IndexOf($script:TempRoot, [System.StringComparison]::OrdinalIgnoreCase) -ge 0) -and ($_.Name -ne 'pwsh.exe')
        })
    foreach ($p in $procs) {
        $cl = [string]$p.CommandLine
        if ($cl.IndexOf($script:CodexDefaultDir, [System.StringComparison]::OrdinalIgnoreCase) -ge 0) { $bad.Add($p.Name + ':' + $p.ProcessId + ' references default .codex') }
        if ($cl.IndexOf($script:RoamingDefaultDir, [System.StringComparison]::OrdinalIgnoreCase) -ge 0) { $bad.Add($p.Name + ':' + $p.ProcessId + ' references default Roaming\Codex') }
        $inA = ($cl.IndexOf($script:TempRoot + '\smoke_a', [System.StringComparison]::OrdinalIgnoreCase) -ge 0)
        $inB = ($cl.IndexOf($script:TempRoot + '\smoke_b', [System.StringComparison]::OrdinalIgnoreCase) -ge 0)
        if (-not ($inA -or $inB)) { $bad.Add($p.Name + ':' + $p.ProcessId + ' references test root but no test profile dir') }
        if ($p.Name -eq 'codex.exe') {
            $inCodexHome = ($cl.IndexOf([System.IO.Path]::Combine($script:TempRoot, 'smoke_a', 'codex-home'), [System.StringComparison]::OrdinalIgnoreCase) -ge 0) -or
                           ($cl.IndexOf([System.IO.Path]::Combine($script:TempRoot, 'smoke_b', 'codex-home'), [System.StringComparison]::OrdinalIgnoreCase) -ge 0)
            if (-not $inCodexHome) { $bad.Add('codex.exe:' + $p.ProcessId + ' has no profile codex-home argument') }
        }
    }
    Check ($Label + ': test-root processes never reference default .codex / Roaming\Codex') ($bad.Count -eq 0) ($bad -join '; ')
    if ($procs.Count -gt 0) {
        Write-Report ($Label + ': test-root process count=' + $procs.Count + ' (' + (($procs | Group-Object Name | ForEach-Object { $_.Name + 'x' + $_.Count }) -join ', ') + ')')
    }
}

function Get-DefaultMainPids {
    return @(Get-CimInstance -ClassName Win32_Process -Filter "Name='ChatGPT.exe'" -ErrorAction SilentlyContinue |
        Where-Object { $_.CommandLine -and ($_.CommandLine -notmatch '--type=') -and ($_.CommandLine -notmatch '--user-data-dir=') } |
        ForEach-Object { [int]$_.ProcessId } | Sort-Object)
}

function Check-DefaultMainsUnchanged {
    param([string]$Label)
    $cur = @(Get-DefaultMainPids)
    Check ($Label + ': default ChatGPT main PID set unchanged') (($cur -join ',') -eq ($script:BaselineDefaultMains -join ',')) ('baseline=' + ($script:BaselineDefaultMains -join ',') + ' now=' + ($cur -join ','))
}

# ---------------------------------------------------------------------------
# Independent profile inspection helpers (do not reuse launcher code)
# ---------------------------------------------------------------------------

function Get-ProfileMainProcessesIndependent {
    param([string]$ElectronDir)
    $needle = '--user-data-dir="' + $ElectronDir + '"'
    return @(Get-CimInstance -ClassName Win32_Process -Filter "Name='ChatGPT.exe'" -ErrorAction SilentlyContinue | Where-Object {
            $_.CommandLine -and ($_.CommandLine.IndexOf($needle, [System.StringComparison]::OrdinalIgnoreCase) -ge 0) -and ($_.CommandLine -notmatch '--type=')
        })
}

function Get-NewestTopLevelWriteUtc {
    param([string]$Dir)
    $newest = [System.DateTime]::MinValue
    try {
        foreach ($f in [System.IO.Directory]::EnumerateFiles($Dir)) {
            try { $t = [System.IO.File]::GetLastWriteTimeUtc($f); if ($t -gt $newest) { $newest = $t } } catch { }
        }
    } catch { }
    return $newest
}

function Check-FreshWritesBoth {
    param([string]$Label, [string]$ProfileDir, [System.DateTime]$SinceUtc)
    $ch = Get-NewestTopLevelWriteUtc ([System.IO.Path]::Combine($ProfileDir, 'codex-home'))
    $el = Get-NewestTopLevelWriteUtc ([System.IO.Path]::Combine($ProfileDir, 'electron'))
    Check ($Label + ': fresh top-level write in codex-home (>= launch start)') ($ch -ge $SinceUtc) ('newest=' + $ch.ToString('o') + ' since=' + $SinceUtc.ToString('o'))
    Check ($Label + ': fresh top-level write in electron (>= launch start)') ($el -ge $SinceUtc) ('newest=' + $el.ToString('o') + ' since=' + $SinceUtc.ToString('o'))
}

function Get-LaunchCmdParsed {
    param([string]$ProfileDir)
    $path = [System.IO.Path]::Combine($ProfileDir, 'launch.cmd')
    $exists = [System.IO.File]::Exists($path)
    $text = ''
    if ($exists) { $text = [System.IO.File]::ReadAllText($path, [System.Text.Encoding]::ASCII) }
    $norm = $text -replace "`r`n", "`n"
    $lines = @($norm.TrimEnd("`n") -split "`n")
    if (-not $exists) { $lines = @() }
    $codex = $null
    $electron = $null
    if ($lines.Count -ge 3) {
        if ($lines[1] -match '^set "CODEX_HOME=(.+)"$') { $codex = $Matches[1] }
        if ($lines[2] -match '^set "CODEX_ELECTRON_USER_DATA_PATH=(.+)"$') { $electron = $Matches[1] }
    }
    return [pscustomobject]@{ Exists = $exists; Text = $text; Lines = $lines; CodexHome = $codex; Electron = $electron }
}

function Check-LaunchCmd {
    param([string]$Label, [string]$ProfileDir)
    $q = Get-LaunchCmdParsed $ProfileDir
    $expectCh = [System.IO.Path]::Combine($ProfileDir, 'codex-home')
    $expectEl = [System.IO.Path]::Combine($ProfileDir, 'electron')
    Check ($Label + ': launch.cmd exists') $q.Exists ''
    Check ($Label + ': launch.cmd has exactly 4 lines') ($q.Lines.Count -eq 4) ('lines=' + $q.Lines.Count)
    $l0 = ''; $l3 = ''
    if ($q.Lines.Count -ge 1) { $l0 = $q.Lines[0] }
    if ($q.Lines.Count -ge 4) { $l3 = $q.Lines[3] }
    Check ($Label + ': launch.cmd line 1 is @echo off') ($l0 -eq '@echo off') ('line1=' + $l0)
    Check ($Label + ': CODEX_HOME non-empty and points to profile codex-home') ((-not [string]::IsNullOrEmpty($q.CodexHome)) -and ($q.CodexHome -eq $expectCh)) ('CODEX_HOME=' + $q.CodexHome)
    Check ($Label + ': CODEX_ELECTRON_USER_DATA_PATH non-empty and points to profile electron') ((-not [string]::IsNullOrEmpty($q.Electron)) -and ($q.Electron -eq $expectEl)) ('CODEX_ELECTRON_USER_DATA_PATH=' + $q.Electron)
    Check ($Label + ': start line carries quoted --user-data-dir of profile electron') ($l3.Contains('--user-data-dir="' + $expectEl + '"')) ''
    Check ($Label + ': start line passes /min (Minimized)') ($l3.Contains('start "" /min "')) ''
    Check ($Label + ': launch.cmd contains only printable ASCII/CRLF') ($q.Text -notmatch '[^\x20-\x7E\r\n]') ''
}

function Wait-ProfileCodexProcess {
    param([string]$ProfileDir, [int]$TimeoutSeconds)
    $profileCodexHome = [System.IO.Path]::Combine($ProfileDir, 'codex-home')
    $deadline = [DateTime]::UtcNow.AddSeconds($TimeoutSeconds)
    do {
        $procs = @(Get-CimInstance -ClassName Win32_Process -Filter "Name='codex.exe'" -ErrorAction SilentlyContinue | Where-Object {
                $_.CommandLine -and ($_.CommandLine.IndexOf($profileCodexHome, [System.StringComparison]::OrdinalIgnoreCase) -ge 0)
            })
        if ($procs.Count -gt 0) { return $procs }
        Start-Sleep -Milliseconds 500
    } while ([DateTime]::UtcNow -lt $deadline)
    return @()
}

function Measure-ProfileData {
    param([string]$ProfileDir)
    $res = @{}
    foreach ($sub in @('codex-home', 'electron')) {
        $d = [System.IO.Path]::Combine($ProfileDir, $sub)
        $count = -1
        $top = @()
        try {
            $count = @([System.IO.Directory]::GetFiles($d, '*', [System.IO.SearchOption]::AllDirectories)).Count
            $top = @([System.IO.Directory]::GetFiles($d) | ForEach-Object {
                    $fi = [System.IO.FileInfo]::new($_)
                    [pscustomobject]@{ Name = $fi.Name; Length = $fi.Length }
                })
        } catch { $count = -1 }
        $res[$sub] = [pscustomobject]@{ Count = $count; Top = $top }
    }
    return $res
}

function Stop-ProfileDirect {
    param([string]$ElectronDir)
    $killed = 0
    for ($round = 0; $round -lt 2; $round++) {
        $mains = @(Get-ProfileMainProcessesIndependent $ElectronDir)
        if ($mains.Count -eq 0) { break }
        $all = @(Get-CimInstance -ClassName Win32_Process -ErrorAction SilentlyContinue | Select-Object ProcessId, ParentProcessId)
        $children = @{}
        foreach ($p in $all) {
            $pp = [int]$p.ParentProcessId
            if (-not $children.ContainsKey($pp)) { $children[$pp] = New-Object 'System.Collections.Generic.List[int]' }
            $children[$pp].Add([int]$p.ProcessId)
        }
        $ids = New-Object 'System.Collections.Generic.HashSet[int]'
        $q = New-Object 'System.Collections.Generic.Queue[int]'
        foreach ($m in $mains) { if ($ids.Add([int]$m.ProcessId)) { $q.Enqueue([int]$m.ProcessId) } }
        while ($q.Count -gt 0) {
            $c = $q.Dequeue()
            if ($children.ContainsKey($c)) { foreach ($k in $children[$c]) { if ($k -ne $PID -and $ids.Add($k)) { $q.Enqueue($k) } } }
        }
        foreach ($id in @($ids)) {
            if ($id -eq $PID) { continue }
            try { Stop-Process -Id $id -Force -ErrorAction Stop; $killed++ } catch { }
        }
        Start-Sleep -Milliseconds 600
    }
    return $killed
}

# ===========================================================================
# MAIN
# ===========================================================================

$reportPath = ''
try {
    Write-Report ('=== backend_smoke ' + [DateTime]::UtcNow.ToString('o') + ' ===')
    Write-Report ('launcher=' + $script:LauncherPath)
    Write-Report ('pwsh=' + $script:PwshExe + ' verifySeconds=' + $script:VerifySeconds)

    Check-Critical 'ChatGPT adapter launcher.ps1 exists' ([System.IO.File]::Exists($script:LauncherPath)) $script:LauncherPath

    $tag = [guid]::NewGuid().ToString('N').Substring(0, 12)
    $script:TempRoot = Join-Path $env:LOCALAPPDATA ('Temp\cgpt-multi-backend-test-' + $tag)
    Check-Critical 'temp root is pure printable ASCII' ($script:TempRoot -notmatch '[^\x20-\x7E]') $script:TempRoot
    Check-Critical 'temp root does not exist yet' (-not (Test-Path -LiteralPath $script:TempRoot)) $script:TempRoot
    Write-Report ('tempRoot=' + $script:TempRoot)

    $nameA = 'smoke_a'
    $nameB = 'smoke_b'
    $profA = [System.IO.Path]::Combine($script:TempRoot, $nameA)
    $profB = [System.IO.Path]::Combine($script:TempRoot, $nameB)
    $electronA = [System.IO.Path]::Combine($profA, 'electron')
    $electronB = [System.IO.Path]::Combine($profB, 'electron')

    # ---- baseline: user's default ChatGPT main PID set ----------------------
    $script:BaselineDefaultMains = @(Get-DefaultMainPids)
    Write-Report ('baseline default ChatGPT main PIDs: ' + ($script:BaselineDefaultMains -join ','))
    Write-Report ('default data dirs (never written by test profiles; default instance keeps writing its own): ' + $script:CodexDefaultDir + ' | ' + $script:RoamingDefaultDir)

    # ---- negative contract checks (must not create anything) ----------------
    $r = Invoke-Launcher @('-Action', 'doctor', '-Root', 'relative\root')
    Check-CliShape 'doctor(relative root)' $r 1
    if ($null -ne $r.Json) { Check 'doctor(relative root): errorCode=invalid_root' ($r.Json.errorCode -eq 'invalid_root') ('errorCode=' + $r.Json.errorCode) }

    $nonAsciiRoot = Join-Path $env:LOCALAPPDATA 'cgpt-multi-测试-root'
    $r = Invoke-Launcher @('-Action', 'doctor', '-Root', $nonAsciiRoot)
    Check-CliShape 'doctor(non-ASCII root)' $r 1
    if ($null -ne $r.Json) { Check 'doctor(non-ASCII root): errorCode=unsupported_path' ($r.Json.errorCode -eq 'unsupported_path') ('errorCode=' + $r.Json.errorCode) }

    $r = Invoke-Launcher @('-Action', 'bogus', '-Root', $script:TempRoot)
    Check-CliShape 'unknown action' $r 1
    if ($null -ne $r.Json) { Check 'unknown action: errorCode=invalid_action' ($r.Json.errorCode -eq 'invalid_action') ('errorCode=' + $r.Json.errorCode) }

    $r = Invoke-Launcher @('-Action', 'prepare', '-Root', $script:TempRoot, '-Name', '../evil')
    Check-CliShape 'prepare(bad name)' $r 1
    if ($null -ne $r.Json) { Check 'prepare(bad name): errorCode=invalid_name' ($r.Json.errorCode -eq 'invalid_name') ('errorCode=' + $r.Json.errorCode) }

    $r = Invoke-Launcher @('-Action', 'launch', '-Root', $script:TempRoot, '-Name', 'ghost', '-VerifySeconds', '5')
    Check-CliShape 'launch(missing profile)' $r 1
    if ($null -ne $r.Json) { Check 'launch(missing profile): errorCode=profile_not_found' ($r.Json.errorCode -eq 'profile_not_found') ('errorCode=' + $r.Json.errorCode) }

    Check 'negative calls created nothing under temp root' (-not (Test-Path -LiteralPath $script:TempRoot)) $script:TempRoot

    # ---- doctor ------------------------------------------------------------
    $r = Invoke-Launcher @('-Action', 'doctor', '-Root', $script:TempRoot)
    Check-CliShape 'doctor' $r 0
    if ($null -ne $r.Json) {
        Check 'doctor: packageInstalled=true' ($r.Json.packageInstalled -eq $true) ''
        $installedPkg = @(Get-AppxPackage -Name 'OpenAI.Codex' -ErrorAction SilentlyContinue) | Sort-Object -Property @{ Expression = { try { [version]$_.Version } catch { [version]'0.0.0.0' } } } -Descending | Select-Object -First 1
        $installedVer = ''
        if ($null -ne $installedPkg) { $installedVer = [string]$installedPkg.Version }
        Check 'doctor: packageVersion matches currently installed Get-AppxPackage version' (($installedVer.Length -gt 0) -and ($r.Json.packageVersion -eq $installedVer)) ('packageVersion=' + $r.Json.packageVersion + ' installed=' + $installedVer)
        Check 'doctor: packageFamily=OpenAI.Codex_2p2nqsd0c76g0' ($r.Json.packageFamily -eq 'OpenAI.Codex_2p2nqsd0c76g0') ('packageFamily=' + $r.Json.packageFamily)
        Check 'doctor: exe exists' ((-not [string]::IsNullOrEmpty($r.Json.exe)) -and (Test-Path -LiteralPath $r.Json.exe)) ('exe=' + $r.Json.exe)
        Check 'doctor: root echoes normalized temp root' ($r.Json.root -eq $script:TempRoot) ('root=' + $r.Json.root)
        Check 'doctor: rootAscii=true' ($r.Json.rootAscii -eq $true) ''
        Check 'doctor: inPackageLaunchAvailable=true' ($r.Json.inPackageLaunchAvailable -eq $true) ''
        Check 'doctor: isolationHooksFound is a boolean (informational only)' ($r.Json.isolationHooksFound -is [bool]) ('isolationHooksFound=' + $r.Json.isolationHooksFound)
        Check 'doctor: warnings is an array' ($r.Json.warnings -is [System.Array]) ''
    }

    Check-DefaultMainsUnchanged 'after doctor'
    Check-TestProcessAttribution 'after doctor'

    # ---- list on non-existent root ------------------------------------------
    $r = Invoke-Launcher @('-Action', 'list', '-Root', $script:TempRoot)
    Check-CliShape 'list(empty)' $r 0
    if ($null -ne $r.Json) { Check 'list(empty): profiles is empty array' (@($r.Json.profiles).Count -eq 0) ('count=' + @($r.Json.profiles).Count) }

    # ---- prepare ------------------------------------------------------------
    $r = Invoke-Launcher @('-Action', 'prepare', '-Root', $script:TempRoot, '-Name', $nameA)
    Check-CliShape ('prepare ' + $nameA) $r 0
    if ($null -ne $r.Json) { Check ('prepare ' + $nameA + ': name echoed') ($r.Json.name -eq $nameA) '' }
    $r = Invoke-Launcher @('-Action', 'prepare', '-Root', $script:TempRoot, '-Name', $nameB)
    Check-CliShape ('prepare ' + $nameB) $r 0
    if ($null -ne $r.Json) { Check ('prepare ' + $nameB + ': name echoed') ($r.Json.name -eq $nameB) '' }

    foreach ($p in @(@{ n = $nameA; d = $profA }, @{ n = $nameB; d = $profB })) {
        $d = $p.d
        Check ('prepare: ' + $p.n + '\codex-home exists') ([System.IO.Directory]::Exists([System.IO.Path]::Combine($d, 'codex-home'))) ''
        Check ('prepare: ' + $p.n + '\electron exists') ([System.IO.Directory]::Exists([System.IO.Path]::Combine($d, 'electron'))) ''
        $cfg = [System.IO.Path]::Combine($d, 'codex-home', 'config.toml')
        $cfgOk = $false
        if ([System.IO.File]::Exists($cfg)) { $cfgOk = ([System.IO.File]::ReadAllText($cfg) -eq ('cli_auth_credentials_store = "file"' + "`n")) }
        Check ('prepare: ' + $p.n + '\codex-home\config.toml has cli_auth_credentials_store = "file"') $cfgOk ''
    }

    $r = Invoke-Launcher @('-Action', 'prepare', '-Root', $script:TempRoot, '-Name', $nameA)
    Check-CliShape ('prepare ' + $nameA + ' (idempotent)') $r 0

    $r = Invoke-Launcher @('-Action', 'list', '-Root', $script:TempRoot)
    Check-CliShape 'list(after prepare)' $r 0
    if ($null -ne $r.Json) {
        $ps = @($r.Json.profiles)
        Check 'list(after prepare): 2 profiles' ($ps.Count -eq 2) ('count=' + $ps.Count)
        $pa = @($ps | Where-Object { $_.name -eq $nameA }); $pb = @($ps | Where-Object { $_.name -eq $nameB })
        Check 'list(after prepare): profiles A and B present' ($pa.Count -eq 1 -and $pb.Count -eq 1) ''
        if ($pa.Count -eq 1) { Check 'list(after prepare): A not running, pid null, loggedIn false' (($pa[0].running -eq $false) -and ($null -eq $pa[0].pid) -and ($pa[0].loggedIn -eq $false)) '' }
        if ($pb.Count -eq 1) { Check 'list(after prepare): B not running, pid null, loggedIn false' (($pb[0].running -eq $false) -and ($null -eq $pb[0].pid) -and ($pb[0].loggedIn -eq $false)) '' }
    }

    # ---- launch A -----------------------------------------------------------
    Check-TestProcessAttribution 'before launch A'
    Check-DefaultMainsUnchanged 'before launch A'
    $tA = [DateTime]::UtcNow
    Write-Report ('launch A start (utc)=' + $tA.ToString('o'))
    $r = Invoke-Launcher @('-Action', 'launch', '-Root', $script:TempRoot, '-Name', $nameA, '-VerifySeconds', [string]$script:VerifySeconds, '-Minimized')
    Write-Report ('launch A result: ' + (Get-ResSummary $r))
    Check-CliShape ('launch ' + $nameA) $r 0
    $pidA = -1
    if ($null -ne $r.Json) {
        Check ('launch ' + $nameA + ': status=started') ($r.Json.status -eq 'started') ('status=' + $r.Json.status)
        Check ('launch ' + $nameA + ': verified=true') ($r.Json.verified -eq $true) ''
        if ($null -ne $r.Json.pid) { $pidA = [int]$r.Json.pid }
        Check ('launch ' + $nameA + ': pid present') ($pidA -gt 0) ('pid=' + $pidA)
    }
    Check-Critical ('launch ' + $nameA + ': pid present') ($pidA -gt 0) ''
    Check-LaunchCmd ('launch ' + $nameA) $profA
    Check-FreshWritesBoth ('launch ' + $nameA) $profA $tA
    $mainsA = @(Get-ProfileMainProcessesIndependent $electronA)
    Check ('launch ' + $nameA + ': CIM shows main process for exact quoted --user-data-dir') ($mainsA.Count -ge 1) ('count=' + $mainsA.Count)
    $mainA = @($mainsA | Where-Object { [int]$_.ProcessId -eq $pidA })
    Check ('launch ' + $nameA + ': launcher pid matches CIM main process') ($mainA.Count -eq 1) ''
    $codexProcsA = @(Wait-ProfileCodexProcess $profA 15)
    Check ('launch ' + $nameA + ': codex.exe command line points to profile codex-home') ($codexProcsA.Count -ge 1) ('count=' + $codexProcsA.Count)
    $badCodex = @(Get-CimInstance -ClassName Win32_Process -Filter "Name='codex.exe'" -ErrorAction SilentlyContinue | Where-Object {
            $_.CommandLine -and ($_.CommandLine.IndexOf($script:TempRoot, [System.StringComparison]::OrdinalIgnoreCase) -ge 0) -and ($_.CommandLine.IndexOf([System.IO.Path]::Combine($profA, 'codex-home'), [System.StringComparison]::OrdinalIgnoreCase) -lt 0)
        })
    Check ('launch ' + $nameA + ': no codex.exe references test root without profile codex-home') ($badCodex.Count -eq 0) ('count=' + $badCodex.Count)
    Check-DefaultMainsUnchanged ('after launch ' + $nameA)
    Check-TestProcessAttribution ('after launch ' + $nameA)
    Check ('launch ' + $nameA + ': config.toml still contains cli_auth_credentials_store = "file"') (Test-ProfileConfigLine $profA) ''

    # ---- launch B (concurrently with A) -------------------------------------
    Check-TestProcessAttribution 'before launch B'
    $tB = [DateTime]::UtcNow
    Write-Report ('launch B start (utc)=' + $tB.ToString('o'))
    $r = Invoke-Launcher @('-Action', 'launch', '-Root', $script:TempRoot, '-Name', $nameB, '-VerifySeconds', [string]$script:VerifySeconds, '-Minimized')
    Write-Report ('launch B result: ' + (Get-ResSummary $r))
    Check-CliShape ('launch ' + $nameB) $r 0
    $pidB = -1
    if ($null -ne $r.Json) {
        Check ('launch ' + $nameB + ': status=started') ($r.Json.status -eq 'started') ('status=' + $r.Json.status)
        Check ('launch ' + $nameB + ': verified=true') ($r.Json.verified -eq $true) ''
        if ($null -ne $r.Json.pid) { $pidB = [int]$r.Json.pid }
    }
    Check-Critical ('launch ' + $nameB + ': pid present') ($pidB -gt 0) ('pid=' + $pidB)
    Check-LaunchCmd ('launch ' + $nameB) $profB
    Check-FreshWritesBoth ('launch ' + $nameB) $profB $tB
    Check ('both profiles have distinct PIDs') ($pidA -ne $pidB) ('pidA=' + $pidA + ' pidB=' + $pidB)
    $mainsA2 = @(Get-ProfileMainProcessesIndependent $electronA)
    $mainsB = @(Get-ProfileMainProcessesIndependent $electronB)
    Check ('A: CIM main process still present while B runs') ($mainsA2.Count -ge 1) ('count=' + $mainsA2.Count)
    Check ('B: CIM main process present') ($mainsB.Count -ge 1) ('count=' + $mainsB.Count)
    $codexProcsB = @(Wait-ProfileCodexProcess $profB 15)
    Check ('launch ' + $nameB + ': codex.exe command line points to profile codex-home') ($codexProcsB.Count -ge 1) ('count=' + $codexProcsB.Count)

    $r = Invoke-Launcher @('-Action', 'list', '-Root', $script:TempRoot)
    Check-CliShape 'list(both running)' $r 0
    if ($null -ne $r.Json) {
        $pa = @($r.Json.profiles | Where-Object { $_.name -eq $nameA }); $pb = @($r.Json.profiles | Where-Object { $_.name -eq $nameB })
        if ($pa.Count -eq 1) { Check 'list(both): A running with pidA, loggedIn false' (($pa[0].running -eq $true) -and ([int]$pa[0].pid -eq $pidA) -and ($pa[0].loggedIn -eq $false)) ('pid=' + $pa[0].pid) }
        if ($pb.Count -eq 1) { Check 'list(both): B running with pidB, loggedIn false' (($pb[0].running -eq $true) -and ([int]$pb[0].pid -eq $pidB) -and ($pb[0].loggedIn -eq $false)) ('pid=' + $pb[0].pid) }
    }
    Check-DefaultMainsUnchanged 'after launch B'
    Check-TestProcessAttribution 'after launch B'
    Check ('launch ' + $nameB + ': config.toml still contains cli_auth_credentials_store = "file"') (Test-ProfileConfigLine $profB) ''

    # ---- persistence baseline for A -----------------------------------------
    $dataABefore = Measure-ProfileData $profA
    Write-Report ('A data before stop: codex-home files=' + $dataABefore['codex-home'].Count + ' electron files=' + $dataABefore['electron'].Count)
    $beforeTopNamesCh = @($dataABefore['codex-home'].Top | Where-Object { $_.Length -gt 0 } | ForEach-Object { $_.Name })
    $beforeTopNamesEl = @($dataABefore['electron'].Top | Where-Object { $_.Length -gt 0 } | ForEach-Object { $_.Name })
    Write-Report ('A codex-home top-level non-empty files: ' + ($beforeTopNamesCh -join ', '))
    Write-Report ('A electron top-level non-empty files: ' + ($beforeTopNamesEl -join ', '))

    # ---- stop A -------------------------------------------------------------
    $r = Invoke-Launcher @('-Action', 'stop', '-Root', $script:TempRoot, '-Name', $nameA)
    Write-Report ('stop A result: ' + (Get-ResSummary $r))
    Check-CliShape ('stop ' + $nameA) $r 0
    if ($null -ne $r.Json) {
        Check ('stop ' + $nameA + ': status=stopped') ($r.Json.status -eq 'stopped') ('status=' + $r.Json.status)
        Check ('stop ' + $nameA + ': stopped >= 1') ([int]$r.Json.stopped -ge 1) ('stopped=' + $r.Json.stopped)
    }
    Check ('stop A: A main process gone (CIM)') (@(Get-ProfileMainProcessesIndependent $electronA).Count -eq 0) ''
    $mainsBAfterStopA = @(Get-ProfileMainProcessesIndependent $electronB)
    Check ('stop A: B still running with same pidB') (($mainsBAfterStopA.Count -ge 1) -and (@($mainsBAfterStopA | Where-Object { [int]$_.ProcessId -eq $pidB }).Count -eq 1)) ('B pids=' + (($mainsBAfterStopA | ForEach-Object { $_.ProcessId }) -join ','))
    $r = Invoke-Launcher @('-Action', 'list', '-Root', $script:TempRoot)
    Check-CliShape 'list(after stop A)' $r 0
    if ($null -ne $r.Json) {
        $pa = @($r.Json.profiles | Where-Object { $_.name -eq $nameA }); $pb = @($r.Json.profiles | Where-Object { $_.name -eq $nameB })
        if ($pa.Count -eq 1) { Check 'list(after stop A): A not running, pid null' (($pa[0].running -eq $false) -and ($null -eq $pa[0].pid)) '' }
        if ($pb.Count -eq 1) { Check 'list(after stop A): B still running pidB' (($pb[0].running -eq $true) -and ([int]$pb[0].pid -eq $pidB)) ('pid=' + $pb[0].pid) }
    }
    Check-DefaultMainsUnchanged 'after stop A'
    Check-TestProcessAttribution 'after stop A'
    Check 'stop A: config.toml still contains cli_auth_credentials_store = "file"' (Test-ProfileConfigLine $profA) ''

    $r = Invoke-Launcher @('-Action', 'stop', '-Root', $script:TempRoot, '-Name', $nameA)
    Check-CliShape ('stop ' + $nameA + ' (already stopped)') $r 0
    if ($null -ne $r.Json) { Check 'stop A again: status=not-running, stopped=0' (($r.Json.status -eq 'not-running') -and ([int]$r.Json.stopped -eq 0)) ('status=' + $r.Json.status + ' stopped=' + $r.Json.stopped) }

    # ---- remove a running profile must be refused ---------------------------
    $r = Invoke-Launcher @('-Action', 'remove', '-Root', $script:TempRoot, '-Name', $nameB)
    Check-CliShape ('remove running ' + $nameB) $r 1
    if ($null -ne $r.Json) { Check 'remove(running): errorCode=profile_running' ($r.Json.errorCode -eq 'profile_running') ('errorCode=' + $r.Json.errorCode) }
    Check 'remove(running): B directory still exists' ([System.IO.Directory]::Exists($profB)) ''
    Check 'remove(running): B still running' (@(Get-ProfileMainProcessesIndependent $electronB).Count -ge 1) ''
    Check-DefaultMainsUnchanged 'after refused remove'

    # ---- relaunch A: persistence of the same data directories ---------------
    Check-TestProcessAttribution 'before relaunch A'
    $tA2 = [DateTime]::UtcNow
    Write-Report ('relaunch A start (utc)=' + $tA2.ToString('o'))
    $r = Invoke-Launcher @('-Action', 'launch', '-Root', $script:TempRoot, '-Name', $nameA, '-VerifySeconds', [string]$script:VerifySeconds, '-Minimized')
    Write-Report ('relaunch A result: ' + (Get-ResSummary $r))
    Check-CliShape ('relaunch ' + $nameA) $r 0
    $pidA2 = -1
    if ($null -ne $r.Json) {
        Check ('relaunch ' + $nameA + ': status=started') ($r.Json.status -eq 'started') ('status=' + $r.Json.status)
        Check ('relaunch ' + $nameA + ': verified=true') ($r.Json.verified -eq $true) ''
        if ($null -ne $r.Json.pid) { $pidA2 = [int]$r.Json.pid }
    }
    Check-Critical ('relaunch ' + $nameA + ': pid present') ($pidA2 -gt 0) ('pid=' + $pidA2)
    Check ('relaunch A: new pid differs from previous pidA') ($pidA2 -ne $pidA) ('pidA=' + $pidA + ' pidA2=' + $pidA2)
    Check-LaunchCmd ('relaunch ' + $nameA) $profA
    Check-FreshWritesBoth ('relaunch ' + $nameA) $profA $tA2
    $mainsA2 = @(Get-ProfileMainProcessesIndependent $electronA)
    $mainA2 = @($mainsA2 | Where-Object { [int]$_.ProcessId -eq $pidA2 })
    Check ('relaunch A: main command line still uses the same quoted electron dir') (($mainA2.Count -eq 1) -and ($mainA2[0].CommandLine.IndexOf('--user-data-dir="' + $electronA + '"') -ge 0)) ''
    $dataAAfter = Measure-ProfileData $profA
    Write-Report ('A data after relaunch: codex-home files=' + $dataAAfter['codex-home'].Count + ' electron files=' + $dataAAfter['electron'].Count)
    Check 'persistence: codex-home recursive file count did not decrease' (($dataAAfter['codex-home'].Count -ge $dataABefore['codex-home'].Count) -and ($dataABefore['codex-home'].Count -gt 0)) ('before=' + $dataABefore['codex-home'].Count + ' after=' + $dataAAfter['codex-home'].Count)
    Check 'persistence: electron recursive file count did not decrease' (($dataAAfter['electron'].Count -ge $dataABefore['electron'].Count) -and ($dataABefore['electron'].Count -gt 0)) ('before=' + $dataABefore['electron'].Count + ' after=' + $dataAAfter['electron'].Count)
    $afterTopNamesCh = @($dataAAfter['codex-home'].Top | ForEach-Object { $_.Name })
    $afterTopNamesEl = @($dataAAfter['electron'].Top | ForEach-Object { $_.Name })
    $missingCh = @($beforeTopNamesCh | Where-Object { $afterTopNamesCh -notcontains $_ })
    $missingEl = @($beforeTopNamesEl | Where-Object { $afterTopNamesEl -notcontains $_ })
    Check 'persistence: codex-home top-level files present before stop still exist' (($missingCh.Count -eq 0) -and ($beforeTopNamesCh.Count -gt 0)) ('before=' + ($beforeTopNamesCh -join ',') + ' missing=' + ($missingCh -join ','))
    Check 'persistence: electron top-level files present before stop still exist' (($missingEl.Count -eq 0) -and ($beforeTopNamesEl.Count -gt 0)) ('before=' + ($beforeTopNamesEl -join ',') + ' missing=' + ($missingEl -join ','))
    Check 'persistence: electron\Local State still exists' ([System.IO.File]::Exists([System.IO.Path]::Combine($profA, 'electron', 'Local State'))) ''
    $cfgAfterRelaunch = [System.IO.Path]::Combine($profA, 'codex-home', 'config.toml')
    Check 'persistence: codex-home\config.toml still exists and is non-empty' (([System.IO.File]::Exists($cfgAfterRelaunch)) -and ((Get-Item -LiteralPath $cfgAfterRelaunch).Length -gt 0)) ''
    Check 'persistence: config.toml still contains cli_auth_credentials_store = "file" after relaunch' (Test-ProfileConfigLine $profA) ''
    Write-Report ('A codex-home config.toml after relaunch: size=' + (Get-Item -LiteralPath $cfgAfterRelaunch).Length + ' (the app appends its own sections; the credential-store line must survive)')
    $r = Invoke-Launcher @('-Action', 'list', '-Root', $script:TempRoot)
    if ($null -ne $r.Json) {
        $pa = @($r.Json.profiles | Where-Object { $_.name -eq $nameA }); $pb = @($r.Json.profiles | Where-Object { $_.name -eq $nameB })
        if ($pa.Count -eq 1) { Check 'list(after relaunch A): A running pidA2' (($pa[0].running -eq $true) -and ([int]$pa[0].pid -eq $pidA2)) ('pid=' + $pa[0].pid) }
        if ($pb.Count -eq 1) { Check 'list(after relaunch A): B still running pidB' (($pb[0].running -eq $true) -and ([int]$pb[0].pid -eq $pidB)) ('pid=' + $pb[0].pid) }
    }
    Check-DefaultMainsUnchanged 'after relaunch A'
    Check-TestProcessAttribution 'after relaunch A'

    # ---- stop A (2nd), remove A ---------------------------------------------
    $r = Invoke-Launcher @('-Action', 'stop', '-Root', $script:TempRoot, '-Name', $nameA)
    Check-CliShape ('stop ' + $nameA + ' (after relaunch)') $r 0
    if ($null -ne $r.Json) { Check 'stop A (after relaunch): status=stopped' (($r.Json.status -eq 'stopped') -and ([int]$r.Json.stopped -ge 1)) ('status=' + $r.Json.status + ' stopped=' + $r.Json.stopped) }
    Check 'stop A (after relaunch): B still running' (@(Get-ProfileMainProcessesIndependent $electronB).Count -ge 1) ''
    Check-DefaultMainsUnchanged 'after stop A (after relaunch)'

    $cfgTextBeforeReprepare = [System.IO.File]::ReadAllText($cfgAfterRelaunch)
    $r = Invoke-Launcher @('-Action', 'prepare', '-Root', $script:TempRoot, '-Name', $nameA)
    Check-CliShape ('prepare ' + $nameA + ' (existing profile)') $r 0
    $cfgTextAfterReprepare = [System.IO.File]::ReadAllText($cfgAfterRelaunch)
    Check 'prepare does not overwrite an existing config.toml' ($cfgTextBeforeReprepare -eq $cfgTextAfterReprepare) ('len=' + $cfgTextAfterReprepare.Length)

    $r = Invoke-Launcher @('-Action', 'remove', '-Root', $script:TempRoot, '-Name', $nameA)
    Check-CliShape ('remove ' + $nameA) $r 0
    if ($null -ne $r.Json) { Check ('remove ' + $nameA + ': status=recycled') ($r.Json.status -eq 'recycled') ('status=' + $r.Json.status) }
    Check 'remove A: profile directory is gone' (-not [System.IO.Directory]::Exists($profA)) ''

    # ---- stop B, remove B ----------------------------------------------------
    $r = Invoke-Launcher @('-Action', 'stop', '-Root', $script:TempRoot, '-Name', $nameB)
    Check-CliShape ('stop ' + $nameB) $r 0
    if ($null -ne $r.Json) { Check ('stop ' + $nameB + ': status=stopped') (($r.Json.status -eq 'stopped') -and ([int]$r.Json.stopped -ge 1)) ('status=' + $r.Json.status + ' stopped=' + $r.Json.stopped) }
    Check 'stop B: B main process gone (CIM)' (@(Get-ProfileMainProcessesIndependent $electronB).Count -eq 0) ''
    Check-DefaultMainsUnchanged 'after stop B'

    $r = Invoke-Launcher @('-Action', 'remove', '-Root', $script:TempRoot, '-Name', $nameB)
    Check-CliShape ('remove ' + $nameB) $r 0
    if ($null -ne $r.Json) { Check ('remove ' + $nameB + ': status=recycled') ($r.Json.status -eq 'recycled') ('status=' + $r.Json.status) }
    Check 'remove B: profile directory is gone' (-not [System.IO.Directory]::Exists($profB)) ''

    $r = Invoke-Launcher @('-Action', 'list', '-Root', $script:TempRoot)
    Check-CliShape 'list(final)' $r 0
    if ($null -ne $r.Json) { Check 'list(final): no profiles left' (@($r.Json.profiles).Count -eq 0) ('count=' + @($r.Json.profiles).Count) }

    # ---- final invariants -----------------------------------------------------
    Check-DefaultMainsUnchanged 'final'
    Check-TestProcessAttribution 'final'
    $stray = @(Get-CimInstance -ClassName Win32_Process -ErrorAction SilentlyContinue | Where-Object {
            $_.CommandLine -and $_.CommandLine.IndexOf($script:TempRoot, [System.StringComparison]::OrdinalIgnoreCase) -ge 0 -and $_.Name -notin @('pwsh.exe')
        })
    Check 'final: no non-pwsh process references the test root' ($stray.Count -eq 0) (($stray | ForEach-Object { $_.Name + ':' + $_.ProcessId }) -join ',')
    Check 'final: default main PID set equals baseline' ((@(Get-DefaultMainPids) -join ',') -eq ($script:BaselineDefaultMains -join ',')) ('baseline=' + ($script:BaselineDefaultMains -join ',') + ' now=' + (@(Get-DefaultMainPids) -join ','))
}
catch {
    $msg = [string]$_.Exception.Message
    if (-not $msg.StartsWith('critical check failed:')) {
        Check 'unexpected exception' $false ($msg + ' @ ' + [string]$_.InvocationInfo.PositionMessage)
    }
}
finally {
    # Stop any leftover test-profile processes (exact --user-data-dir match only).
    try {
        foreach ($el in @($electronA, $electronB)) {
            if ([string]::IsNullOrEmpty($el)) { continue }
            $left = @(Get-ProfileMainProcessesIndependent $el)
            if ($left.Count -gt 0) {
                $n = Stop-ProfileDirect $el
                Write-Report ('cleanup: stopped ' + $n + ' leftover process(es) for ' + $el)
            }
        }
    } catch { Write-Report ('cleanup stop error: ' + $_.Exception.Message) }

    # Summary
    $total = $script:Checks.Count
    $passed = $total - $script:FailCount
    Write-Report ''
    Write-Report ('CHECK SUMMARY: total=' + $total + ' passed=' + $passed + ' failed=' + $script:FailCount)
    if ($script:FailCount -eq 0) {
        Write-Report 'SMOKE PASS'
    } else {
        Write-Report 'SMOKE FAIL'
        # diagnostics for the failure
        try {
            Write-Report ('DIAG tempRoot=' + $script:TempRoot)
            Write-Report ('DIAG baseline default mains=' + ($script:BaselineDefaultMains -join ','))
            Write-Report ('DIAG now default mains=' + (@(Get-DefaultMainPids) -join ','))
            foreach ($p in @($profA, $profB)) {
                if ($p -and [System.IO.Directory]::Exists($p)) {
                    Write-Report ('DIAG profile dir exists: ' + $p)
                    foreach ($sub in @('codex-home', 'electron', 'launcher.log', 'launch.cmd')) {
                        $x = [System.IO.Path]::Combine($p, $sub)
                        if ([System.IO.Directory]::Exists($x)) { Write-Report ('DIAG   ' + $sub + ' files=' + @([System.IO.Directory]::GetFiles($x, '*', [System.IO.SearchOption]::AllDirectories)).Count) }
                        elseif ([System.IO.File]::Exists($x)) { Write-Report ('DIAG   ' + $sub + ' size=' + ([System.IO.FileInfo]::new($x)).Length) }
                    }
                    $lp = [System.IO.Path]::Combine($p, 'launcher.log')
                    if ([System.IO.File]::Exists($lp)) { foreach ($l in @(Get-Content -LiteralPath $lp -ErrorAction SilentlyContinue)) { Write-Report ('DIAG   log: ' + $l) } }
                }
            }
            $strayNow = @(Get-CimInstance -ClassName Win32_Process -ErrorAction SilentlyContinue | Where-Object { $_.CommandLine -and $_.CommandLine.IndexOf($script:TempRoot, [System.StringComparison]::OrdinalIgnoreCase) -ge 0 -and $_.Name -notin @('pwsh.exe') })
            foreach ($sp in $strayNow) { Write-Report ('DIAG process: ' + $sp.Name + ' ' + $sp.ProcessId + ' :: ' + $sp.CommandLine) }
        } catch { }
    }

    # Write report file (kept on failure, deleted with root on success)
    try {
        if ($script:TempRoot -and [System.IO.Directory]::Exists($script:TempRoot)) {
            $reportPath = [System.IO.Path]::Combine($script:TempRoot, 'smoke-report.txt')
            [System.IO.File]::WriteAllLines($reportPath, [string[]]$script:ReportLines.ToArray(), [System.Text.UTF8Encoding]::new($false))
        }
    } catch { }

    # Cleanup temp root only when everything passed.
    if ($script:FailCount -eq 0) {
        try {
            if ([System.IO.Directory]::Exists($script:TempRoot)) { Remove-Item -LiteralPath $script:TempRoot -Recurse -Force -ErrorAction Stop }
            $gone = -not (Test-Path -LiteralPath $script:TempRoot)
            Write-Report ('cleanup: temp root removed=' + $gone + ' (' + $script:TempRoot + ')')
            if (-not $gone) { $script:FailCount++; Write-Report 'SMOKE FAIL' }
        } catch {
            $script:FailCount++
            Write-Report ('cleanup: failed to remove temp root: ' + $_.Exception.Message)
            Write-Report 'SMOKE FAIL'
        }
    } else {
        Write-Report ('evidence kept at ' + $script:TempRoot + ' (report: ' + $reportPath + ')')
    }

    if ($script:FailCount -eq 0) { exit 0 } else { exit 1 }
}
