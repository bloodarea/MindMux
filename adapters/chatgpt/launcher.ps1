#requires -Version 7.0
<#
ChatGPT Multi backend launcher (PowerShell 7).

Launches additional isolated ChatGPT desktop instances (OpenAI.Codex MSIX package)
by giving every profile its own codex-home (CODEX_HOME) and electron
(CODEX_ELECTRON_USER_DATA_PATH + --user-data-dir) directories.

API contract: stdout is exactly one line of compressed UTF-8 JSON.
Success exits 0, failure exits 1 with {ok:false,action,errorCode,error}.
See docs/backend-contract.md for the full contract and safety boundaries.

Safety:
  * Never reads auth.json contents (only existence + length).
  * Never modifies or terminates the user's default ChatGPT instance or data directories.
    The `default` action only opens/activates the original app via its shell AUMID; `list`
    reports whether an unmanaged (original) ChatGPT main process is running so the UI can
    show it read-only side by side with the isolated instances.
  * Only processes whose command line contains the exact quoted
    --user-data-dir="<profile>\electron" and no --type= switch are matched
    and terminated.
  * No allow-list / version gate: the package install path is resolved from
    Get-AppxPackage on every launch so app updates keep working. Version and
    isolation-hook checks are informational (doctor) only.
#>

[CmdletBinding()]
param(
    [Parameter(Position = 0)]
    [string]$Action = '',

    [string]$Root = (Join-Path $env:LOCALAPPDATA 'MindMux\profiles\chatgpt'),

    [string]$Name = '',

    [int]$VerifySeconds = 45,

    [switch]$Minimized
)

$ErrorActionPreference = 'Stop'
$WarningPreference = 'SilentlyContinue'
$InformationPreference = 'SilentlyContinue'
$VerbosePreference = 'SilentlyContinue'
$DebugPreference = 'SilentlyContinue'
$ProgressPreference = 'SilentlyContinue'
try { [Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false) } catch { }

$script:ActionValue = [string]$Action
$script:TaskId = $env:MINDMUX_TASK_ID
# Keep the correlation ID local to the adapter, out of launched applications.
Remove-Item Env:MINDMUX_TASK_ID -ErrorAction SilentlyContinue
$script:PackageName = 'OpenAI.Codex'
$script:AppId = 'App'
$script:Minimized = [bool]$Minimized
$script:Verify = [int]$VerifySeconds
$script:IdPattern = '^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$'

# ---------------------------------------------------------------------------
# Output helpers (the ONLY things that may write to stdout)
# ---------------------------------------------------------------------------

function Write-JsonLine {
    param([Parameter(Mandatory = $true)]$Payload)
    if ($script:TaskId -match '^[a-zA-Z0-9_-]{1,128}$') {
        $Payload['adapterPid'] = $PID
    }
    $json = ([pscustomobject]$Payload) | ConvertTo-Json -Compress -Depth 8
    [Console]::Out.WriteLine($json)
    [Console]::Out.Flush()
}

function Complete-Success {
    param($Payload)
    Write-JsonLine $Payload
    exit 0
}

function Complete-Failure {
    param([string]$Code, [string]$Message)
    Write-JsonLine ([ordered]@{
            ok        = $false
            action    = [string]$script:ActionValue
            errorCode = $Code
            error     = $Message
        })
    exit 1
}

# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

function Test-AsciiPrintable {
    param([string]$Text)
    if ($null -eq $Text) { return $false }
    foreach ($ch in $Text.ToCharArray()) {
        $code = [int]$ch
        if ($code -lt 0x20 -or $code -gt 0x7E) { return $false }
    }
    return $true
}

function Test-ReparsePoint {
    param([string]$Path)
    try { $attr = [System.IO.File]::GetAttributes($Path) } catch { return $false }
    return [bool]($attr -band [System.IO.FileAttributes]::ReparsePoint)
}

# Reject any existing component of the path (root or profile or their parents)
# that is a reparse point (junction / symlink / mount point).
function Assert-NoReparseInChain {
    param([string]$FullPath)
    $pathRoot = [System.IO.Path]::GetPathRoot($FullPath)
    if ([string]::IsNullOrEmpty($pathRoot)) { return }
    $current = $pathRoot.TrimEnd('\', '/')
    $remainder = $FullPath.Substring($pathRoot.Length)
    $segments = $remainder.Split([char[]]@('\', '/'), [System.StringSplitOptions]::RemoveEmptyEntries)
    foreach ($seg in $segments) {
        $current = $current + '\' + $seg
        if ([System.IO.Directory]::Exists($current) -or [System.IO.File]::Exists($current)) {
            if (Test-ReparsePoint $current) {
                Complete-Failure 'reparse_point' ('path component is a reparse point: ' + $current)
            }
        }
    }
}

# Logging: ASCII-only, append to <profile>\launcher.log; never contains account data.
function Write-LauncherLog {
    param([string]$ProfileDir, [string]$Message)
    try {
        if ([string]::IsNullOrEmpty($ProfileDir)) { return }
        if (-not [System.IO.Directory]::Exists($ProfileDir)) { return }
        $logPath = [System.IO.Path]::Combine($ProfileDir, 'launcher.log')
        try {
            if ([System.IO.File]::Exists($logPath) -and ([System.IO.FileInfo]::new($logPath)).Length -gt 262144) {
                $old = [System.IO.Path]::Combine($ProfileDir, 'launcher.log.1')
                if ([System.IO.File]::Exists($old)) { [System.IO.File]::Delete($old) }
                [System.IO.File]::Move($logPath, $old)
            }
        } catch { }
        $safe = ([string]$Message) -replace '[\r\n]+', ' '
        $safe = $safe -replace '[^\x20-\x7E]', '?'
        if ($safe.Length -gt 400) { $safe = $safe.Substring(0, 400) }
        if ($script:TaskId -match '^[a-zA-Z0-9_-]{1,128}$') {
            $safe = "taskId=$script:TaskId pid=$PID $safe"
        }
        $line = [System.DateTime]::UtcNow.ToString('yyyy-MM-ddTHH:mm:ss.fffZ') + ' ' + $safe
        [System.IO.File]::AppendAllText($logPath, $line + "`r`n", [System.Text.Encoding]::ASCII)
    } catch { }
}

# ---------------------------------------------------------------------------
# Root / profile path validation
# ---------------------------------------------------------------------------

function Resolve-RootPath {
    param([string]$Raw)
    if ($null -eq $Raw) { $Raw = '' }
    if ($Raw.Length -eq 0) { Complete-Failure 'invalid_root' 'root path is empty' }
    if (-not (Test-AsciiPrintable $Raw)) { Complete-Failure 'unsupported_path' 'root path must contain only printable ASCII characters (0x20-0x7E)' }
    if ($Raw.IndexOf('%') -ge 0) { Complete-Failure 'invalid_root' 'root path must not contain % characters' }
    if ($Raw -ne $Raw.Trim()) { Complete-Failure 'invalid_root' 'root path must not have leading or trailing whitespace' }
    if (-not [System.IO.Path]::IsPathFullyQualified($Raw)) { Complete-Failure 'invalid_root' 'root path must be an absolute path' }
    $full = ''
    try { $full = [System.IO.Path]::GetFullPath($Raw) } catch { Complete-Failure 'invalid_root' ('root path is not a valid path: ' + $_.Exception.Message) }
    if (-not (Test-AsciiPrintable $full)) { Complete-Failure 'unsupported_path' 'root path must contain only printable ASCII characters (0x20-0x7E)' }
    $pathRoot = [System.IO.Path]::GetPathRoot($full)
    $trimmed = $full.TrimEnd('\', '/')
    if ($trimmed.Length -eq 0 -or $trimmed -ieq $pathRoot.TrimEnd('\', '/')) { Complete-Failure 'invalid_root' 'root path must not be a drive or share root' }
    if ($full.Length -gt 2 -and $full.Substring(2).IndexOf(':') -ge 0) { Complete-Failure 'invalid_root' 'root path must not contain ":" beyond the drive prefix' }
    foreach ($bad in [char[]]@('*', '?', '"', '<', '>', '|')) {
        if ($full.IndexOf($bad) -ge 0) { Complete-Failure 'invalid_root' 'root path contains invalid characters (* ? " < > |)' }
    }
    foreach ($ch in [System.IO.Path]::GetInvalidPathChars()) {
        if ($full.IndexOf($ch) -ge 0) { Complete-Failure 'invalid_root' 'root path contains invalid characters' }
    }
    if ([System.IO.File]::Exists($full)) { Complete-Failure 'invalid_root' 'root path exists as a file' }
    Assert-NoReparseInChain $full
    return $trimmed
}

function Resolve-ProfileDir {
    param([string]$RootPath, [string]$ProfileName)
    if ([string]::IsNullOrEmpty($ProfileName)) { Complete-Failure 'invalid_name' 'name is required and must match ^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$' }
    if ($ProfileName -notmatch $script:IdPattern) { Complete-Failure 'invalid_name' ('name must match ^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$; got: ' + $ProfileName) }
    $full = [System.IO.Path]::GetFullPath([System.IO.Path]::Combine($RootPath, $ProfileName))
    $prefix = $RootPath.TrimEnd('\') + '\'
    if (-not $full.StartsWith($prefix, [System.StringComparison]::OrdinalIgnoreCase)) { Complete-Failure 'invalid_name' 'profile path escapes root' }
    if ([System.IO.File]::Exists($full)) { Complete-Failure 'profile_not_directory' 'profile path exists as a file' }
    Assert-NoReparseInChain $full
    return $full
}

# ---------------------------------------------------------------------------
# Package / asar inspection (no network access)
# ---------------------------------------------------------------------------

function Get-CodexPackageInfo {
    $pkg = $null
    try {
        $all = @(Get-AppxPackage -Name $script:PackageName -ErrorAction SilentlyContinue)
        if ($all.Count -gt 0) {
            $pkg = $all | Sort-Object -Property @{ Expression = { try { [version]$_.Version } catch { [version]'0.0.0.0' } } } -Descending | Select-Object -First 1
        }
    } catch { $pkg = $null }
    if ($null -eq $pkg) { return $null }
    $location = [string]$pkg.InstallLocation
    return [ordered]@{
        Version  = [string]$pkg.Version
        Family   = [string]$pkg.PackageFamilyName
        Install  = $location
        ExePath  = [System.IO.Path]::Combine($location, 'app', 'ChatGPT.exe')
        AsarPath = [System.IO.Path]::Combine($location, 'app', 'resources', 'app.asar')
    }
}

# Streams the asar file and reports whether the two isolation hooks exist as ASCII tokens.
function Test-AsarHooks {
    param([string]$AsarPath)
    $result = [ordered]@{ CodexHome = $false; ElectronUserData = $false }
    if (-not [System.IO.File]::Exists($AsarPath)) { return $result }
    $tokens = @('CODEX_HOME', 'CODEX_ELECTRON_USER_DATA_PATH')
    $found = @($false, $false)
    $fs = $null
    try {
        $fs = [System.IO.FileStream]::new($AsarPath, [System.IO.FileMode]::Open, [System.IO.FileAccess]::Read, [System.IO.FileShare]::ReadWrite)
        $chunkSize = 4MB
        $buffer = [byte[]]::new($chunkSize)
        $tail = [byte[]]::new(0)
        while (($n = $fs.Read($buffer, 0, $chunkSize)) -gt 0) {
            $combined = [byte[]]::new($tail.Length + $n)
            if ($tail.Length -gt 0) { [System.Array]::Copy($tail, 0, $combined, 0, $tail.Length) }
            [System.Array]::Copy($buffer, 0, $combined, $tail.Length, $n)
            $text = [System.Text.Encoding]::ASCII.GetString($combined)
            for ($i = 0; $i -lt $tokens.Count; $i++) {
                if (-not $found[$i] -and $text.IndexOf($tokens[$i], [System.StringComparison]::Ordinal) -ge 0) { $found[$i] = $true }
            }
            if ($found[0] -and $found[1]) { break }
            $keep = [Math]::Min(64, $combined.Length)
            $tail = [byte[]]::new($keep)
            [System.Array]::Copy($combined, $combined.Length - $keep, $tail, 0, $keep)
        }
    } catch {
        # treat unreadable asar as "hooks not found"
    } finally {
        if ($null -ne $fs) { $fs.Dispose() }
    }
    $result.CodexHome = $found[0]
    $result.ElectronUserData = $found[1]
    return $result
}

# ---------------------------------------------------------------------------
# Process matching / termination (exact profile match only)
# ---------------------------------------------------------------------------

function Get-ChatGptProcesses {
    return @(Get-CimInstance -ClassName Win32_Process -Filter "Name='ChatGPT.exe'" -ErrorAction SilentlyContinue)
}

function Get-ProfileMainProcesses {
    param([string]$ElectronDir, [object[]]$Processes)
    $needle = '--user-data-dir="' + $ElectronDir + '"'
    $found = New-Object System.Collections.Generic.List[object]
    if ($null -eq $Processes) { $Processes = Get-ChatGptProcesses }
    foreach ($p in @($Processes)) {
        $cl = [string]$p.CommandLine
        if ([string]::IsNullOrEmpty($cl)) { continue }
        if ($cl.IndexOf($needle, [System.StringComparison]::OrdinalIgnoreCase) -ge 0 -and
            $cl.IndexOf('--type=', [System.StringComparison]::OrdinalIgnoreCase) -lt 0) {
            $found.Add($p)
        }
    }
    return @($found | Sort-Object -Property @{ Expression = { if ($_.CreationDate) { $_.CreationDate } else { [System.DateTime]::MaxValue } } }, ProcessId)
}

# Terminates the process tree(s) rooted at main processes that exactly match this
# profile's electron dir. Returns the number of processes terminated.
function Stop-ProfileTree {
    param([string]$ElectronDir)
    $stoppedIds = New-Object 'System.Collections.Generic.HashSet[int]'
    for ($round = 0; $round -lt 3; $round++) {
        $mains = @(Get-ProfileMainProcesses -ElectronDir $ElectronDir -Processes $null)
        if ($mains.Count -eq 0) { break }
        $all = @(Get-CimInstance -ClassName Win32_Process -ErrorAction SilentlyContinue | Select-Object ProcessId, ParentProcessId)
        $children = @{}
        foreach ($p in $all) {
            $pp = [int]$p.ParentProcessId
            $cid = [int]$p.ProcessId
            if (-not $children.ContainsKey($pp)) { $children[$pp] = New-Object 'System.Collections.Generic.List[int]' }
            $children[$pp].Add($cid)
        }
        $seen = New-Object 'System.Collections.Generic.HashSet[int]'
        $queue = New-Object 'System.Collections.Generic.Queue[int]'
        foreach ($m in $mains) {
            $mid = [int]$m.ProcessId
            if ($mid -ne $PID -and $seen.Add($mid)) { $queue.Enqueue($mid) }
        }
        $targets = New-Object 'System.Collections.Generic.List[int]'
        while ($queue.Count -gt 0) {
            $cur = $queue.Dequeue()
            $targets.Add($cur)
            if ($children.ContainsKey($cur)) {
                foreach ($c in $children[$cur]) {
                    if ($c -ne $PID -and $seen.Add($c)) { $queue.Enqueue($c) }
                }
            }
        }
        for ($i = $targets.Count - 1; $i -ge 0; $i--) {
            $id = $targets[$i]
            if ($id -eq $PID) { continue }
            try {
                Stop-Process -Id $id -Force -ErrorAction Stop
                [void]$stoppedIds.Add($id)
            } catch { }
        }
        $wait = 0
        while ($wait -lt 30) {
            Start-Sleep -Milliseconds 100
            if (@(Get-ProfileMainProcesses -ElectronDir $ElectronDir -Processes $null).Count -eq 0) { break }
            $wait++
        }
    }
    return [int]$stoppedIds.Count
}

# ---------------------------------------------------------------------------
# Fresh-write detection (top-level files of both data directories, AND)
# ---------------------------------------------------------------------------

function Get-NewestTopLevelFileWriteUtc {
    param([string]$Directory)
    $newest = [System.DateTime]::MinValue
    try {
        foreach ($f in [System.IO.Directory]::EnumerateFiles($Directory)) {
            try {
                $t = [System.IO.File]::GetLastWriteTimeUtc($f)
                if ($t -gt $newest) { $newest = $t }
            } catch { }
        }
    } catch { }
    return $newest
}

function Test-FreshWrites {
    param([string]$ProfileDir, [System.DateTime]$SinceUtc)
    $ch = Get-NewestTopLevelFileWriteUtc ([System.IO.Path]::Combine($ProfileDir, 'codex-home'))
    $el = Get-NewestTopLevelFileWriteUtc ([System.IO.Path]::Combine($ProfileDir, 'electron'))
    $chFresh = ($ch -ge $SinceUtc)
    $elFresh = ($el -ge $SinceUtc)
    return [ordered]@{ CodexHome = [bool]$chFresh; Electron = [bool]$elFresh; Both = [bool]($chFresh -and $elFresh) }
}

# ---------------------------------------------------------------------------
# Launch command file + package-context trigger
# ---------------------------------------------------------------------------

function Write-LaunchCommandFile {
    param([string]$ProfileDir, [string]$ExePath)
    $codexHome = [System.IO.Path]::Combine($ProfileDir, 'codex-home')
    $electronDir = [System.IO.Path]::Combine($ProfileDir, 'electron')
    $minFlag = ''
    if ($script:Minimized) { $minFlag = '/min ' }
    $startLine = 'start "" ' + $minFlag + '"' + $ExePath + '" --user-data-dir="' + $electronDir + '"'
    $lines = @(
        '@echo off',
        ('set "CODEX_HOME=' + $codexHome + '"'),
        ('set "CODEX_ELECTRON_USER_DATA_PATH=' + $electronDir + '"'),
        $startLine
    )
    $content = ($lines -join "`r`n") + "`r`n"
    if ($content -match '[^\x20-\x7E\r\n]') { Complete-Failure 'unsupported_path' 'launch.cmd content would not be pure ASCII' }
    $cmdPath = [System.IO.Path]::Combine($ProfileDir, 'launch.cmd')
    [System.IO.File]::WriteAllText($cmdPath, $content, [System.Text.Encoding]::ASCII)
    # Self-check: read the file back and require an exact match with the expected
    # four-line structure before anything is triggered.
    $readBack = [System.IO.File]::ReadAllText($cmdPath, [System.Text.Encoding]::ASCII)
    $parsed = @($readBack -split "`r`n")
    $valid = ($readBack -ceq $content) -and
        ($parsed.Count -eq 5) -and
        ($parsed[0] -ceq '@echo off') -and
        ($parsed[1] -ceq ('set "CODEX_HOME=' + $codexHome + '"')) -and
        ($parsed[2] -ceq ('set "CODEX_ELECTRON_USER_DATA_PATH=' + $electronDir + '"')) -and
        ($parsed[3] -ceq $startLine) -and
        ($parsed[4] -ceq '')
    if (-not $valid) {
        try { [System.IO.File]::Delete($cmdPath) } catch { }
        Complete-Failure 'internal_error' 'launch.cmd self-check failed; refusing to launch'
    }
}

function Invoke-PackageLaunch {
    param([string]$Family, [string]$LaunchCmdPath)
    $cmdExe = [System.IO.Path]::Combine($env:SystemRoot, 'System32', 'cmd.exe')
    $argLine = '/d /c "' + $LaunchCmdPath + '"'
    $null = Invoke-CommandInDesktopPackage -PackageFamilyName $Family -AppId $script:AppId -Command $cmdExe -Args $argLine -PreventBreakaway -ErrorAction Stop
}

# ---------------------------------------------------------------------------
# Actions
# ---------------------------------------------------------------------------

function Invoke-Doctor {
    $rootPath = Resolve-RootPath $Root
    $warnings = New-Object 'System.Collections.Generic.List[string]'
    $packageInstalled = $false
    $version = $null
    $family = $null
    $exe = $null
    $hooksFound = $false
    $info = Get-CodexPackageInfo
    if ($null -ne $info) {
        $packageInstalled = $true
        $version = $info.Version
        $family = $info.Family
        if ([System.IO.File]::Exists($info.ExePath)) {
            $exe = $info.ExePath
        } else {
            $warnings.Add('ChatGPT.exe not found under the package install location')
        }
        if ([System.IO.File]::Exists($info.AsarPath)) {
            $hooks = Test-AsarHooks $info.AsarPath
            $hooksFound = [bool]($hooks.CodexHome -and $hooks.ElectronUserData)
            if (-not $hooksFound) { $warnings.Add('app.asar does not contain both CODEX_HOME and CODEX_ELECTRON_USER_DATA_PATH') }
        } else {
            $warnings.Add('app.asar not found under the package install location')
        }
    } else {
        $warnings.Add('OpenAI.Codex package is not installed for the current user')
    }
    $inPackage = $null -ne (Get-Command Invoke-CommandInDesktopPackage -ErrorAction SilentlyContinue)
    if (-not $inPackage) { $warnings.Add('Invoke-CommandInDesktopPackage is not available in this PowerShell session') }
    if (-not [System.IO.Directory]::Exists($rootPath)) { $warnings.Add('root directory does not exist yet; run prepare to create it') }
    Complete-Success ([ordered]@{
            ok                       = $true
            action                   = 'doctor'
            packageInstalled         = [bool]$packageInstalled
            packageVersion           = $version
            packageFamily            = $family
            exe                      = $exe
            root                     = $rootPath
            rootAscii                = $true
            inPackageLaunchAvailable = [bool]$inPackage
            isolationHooksFound      = [bool]$hooksFound
            warnings                 = [string[]]$warnings.ToArray()
        })
}

function Invoke-List {
    $rootPath = Resolve-RootPath $Root
    $rows = New-Object 'System.Collections.Generic.List[object]'
    $allProcs = @(Get-ChatGptProcesses)
    $managedElectron = New-Object 'System.Collections.Generic.List[string]'
    if ([System.IO.Directory]::Exists($rootPath)) {
        $names = @([System.IO.Directory]::GetDirectories($rootPath) | ForEach-Object { [System.IO.Path]::GetFileName($_) } | Sort-Object)
        foreach ($n in $names) {
            if ($n -notmatch $script:IdPattern) { continue }
            $dir = [System.IO.Path]::Combine($rootPath, $n)
            if (Test-ReparsePoint $dir) { continue }
            $ch = [System.IO.Path]::Combine($dir, 'codex-home')
            if (-not [System.IO.Directory]::Exists($ch)) { continue }
            if (Test-ReparsePoint $ch) { continue }
            $el = [System.IO.Path]::Combine($dir, 'electron')
            $managedElectron.Add($el)
            $mains = @(Get-ProfileMainProcesses -ElectronDir $el -Processes $allProcs)
            $mainPid = $null
            if ($mains.Count -gt 0) { $mainPid = [int]$mains[0].ProcessId }
            $loggedIn = $false
            $auth = [System.IO.Path]::Combine($ch, 'auth.json')
            try {
                if ([System.IO.File]::Exists($auth)) { $loggedIn = ([System.IO.FileInfo]::new($auth)).Length -gt 0 }
            } catch { $loggedIn = $false }
            $rows.Add([ordered]@{ name = $n; running = [bool]($mains.Count -gt 0); pid = $mainPid; loggedIn = [bool]$loggedIn })
        }
    }
    # 系统默认实例：命令行里没有 --type= 且不引用任何受管 electron 目录的 ChatGPT 主进程
    $managedNeedles = @($managedElectron | ForEach-Object { '--user-data-dir="' + $_ + '"' })
    $defaultCandidates = @()
    foreach ($p in $allProcs) {
        $cl = [string]$p.CommandLine
        if ($cl.IndexOf('--type=', [System.StringComparison]::OrdinalIgnoreCase) -ge 0) { continue }
        $isManaged = $false
        foreach ($needle in $managedNeedles) {
            if ($cl.IndexOf($needle, [System.StringComparison]::OrdinalIgnoreCase) -ge 0) { $isManaged = $true; break }
        }
        if (-not $isManaged) { $defaultCandidates += $p }
    }
    $defaultRunning = $false
    $defaultPid = $null
    if ($defaultCandidates.Count -gt 0) {
        $defaultRunning = $true
        $pick = @($defaultCandidates | Sort-Object -Property @{ Expression = { if ($_.CreationDate) { $_.CreationDate } else { [System.DateTime]::MaxValue } } }, ProcessId | Select-Object -First 1)[0]
        $defaultPid = [int]$pick.ProcessId
    }
    $defaultLoggedIn = $false
    try {
        $defaultAuth = [System.IO.Path]::Combine([Environment]::GetFolderPath('UserProfile'), '.codex', 'auth.json')
        if ([System.IO.File]::Exists($defaultAuth)) { $defaultLoggedIn = ([System.IO.FileInfo]::new($defaultAuth)).Length -gt 0 }
    } catch { $defaultLoggedIn = $false }
    Complete-Success ([ordered]@{
        ok = $true
        action = 'list'
        root = $rootPath
        profiles = [object[]]$rows.ToArray()
        default = [ordered]@{ running = [bool]$defaultRunning; pid = $defaultPid; loggedIn = [bool]$defaultLoggedIn }
    })
}

function Invoke-Default {
    $info = Get-CodexPackageInfo
    if ($null -eq $info) { Complete-Failure 'package_not_installed' 'ChatGPT (OpenAI.Codex) is not installed' }
    $aumid = [string]$info.Family + '!App'
    try {
        Start-Process -FilePath 'explorer.exe' -ArgumentList ('shell:AppsFolder\' + $aumid) -ErrorAction Stop | Out-Null
    } catch {
        Complete-Failure 'launch_default_failed' ('failed to open the system default ChatGPT: ' + $_.Exception.Message)
    }
    Complete-Success ([ordered]@{ ok = $true; action = 'default'; status = 'launched'; aumid = $aumid })
}

function Invoke-Prepare {
    $rootPath = Resolve-RootPath $Root
    $profileDir = Resolve-ProfileDir $rootPath $Name
    try {
        if (-not [System.IO.Directory]::Exists($rootPath)) { [void][System.IO.Directory]::CreateDirectory($rootPath) }
    } catch { Complete-Failure 'prepare_failed' ('cannot create root directory: ' + $_.Exception.Message) }
    if (Test-ReparsePoint $rootPath) { Complete-Failure 'reparse_point' 'root directory is a reparse point' }
    try {
        if (-not [System.IO.Directory]::Exists($profileDir)) { [void][System.IO.Directory]::CreateDirectory($profileDir) }
    } catch { Complete-Failure 'prepare_failed' ('cannot create profile directory: ' + $_.Exception.Message) }
    if (Test-ReparsePoint $profileDir) { Complete-Failure 'reparse_point' 'profile directory is a reparse point' }
    foreach ($sub in @('codex-home', 'electron')) {
        $d = [System.IO.Path]::Combine($profileDir, $sub)
        if ([System.IO.File]::Exists($d)) { Complete-Failure 'profile_not_directory' ($sub + ' exists as a file') }
        if (Test-ReparsePoint $d) { Complete-Failure 'reparse_point' ($sub + ' directory is a reparse point') }
        try {
            if (-not [System.IO.Directory]::Exists($d)) { [void][System.IO.Directory]::CreateDirectory($d) }
        } catch { Complete-Failure 'prepare_failed' ('cannot create ' + $sub + ': ' + $_.Exception.Message) }
    }
    $configPath = [System.IO.Path]::Combine($profileDir, 'codex-home', 'config.toml')
    try {
        if (-not [System.IO.File]::Exists($configPath)) {
            [System.IO.File]::WriteAllText($configPath, 'cli_auth_credentials_store = "file"' + "`n", [System.Text.Encoding]::ASCII)
        }
    } catch { Complete-Failure 'prepare_failed' ('cannot write config.toml: ' + $_.Exception.Message) }
    Write-LauncherLog $profileDir 'prepare status=ok'
    Complete-Success ([ordered]@{ ok = $true; action = 'prepare'; name = $Name })
}

function Invoke-Launch {
    $rootPath = Resolve-RootPath $Root
    $profileDir = Resolve-ProfileDir $rootPath $Name
    if ($script:Verify -lt 1 -or $script:Verify -gt 600) { Complete-Failure 'invalid_verify_seconds' 'VerifySeconds must be between 1 and 600' }
    if (-not [System.IO.Directory]::Exists($profileDir)) {
        Complete-Failure 'profile_not_found' ('profile "' + $Name + '" does not exist; run prepare first')
    }
    $codexHome = [System.IO.Path]::Combine($profileDir, 'codex-home')
    $electronDir = [System.IO.Path]::Combine($profileDir, 'electron')
    if (-not [System.IO.Directory]::Exists($codexHome) -or -not [System.IO.Directory]::Exists($electronDir)) {
        Complete-Failure 'profile_not_found' ('profile "' + $Name + '" is incomplete (missing codex-home or electron); run prepare first')
    }
    if ((Test-ReparsePoint $codexHome) -or (Test-ReparsePoint $electronDir)) {
        Complete-Failure 'reparse_point' 'profile data directory is a reparse point'
    }

    # The package install path is resolved from Get-AppxPackage on every launch,
    # so app updates (new versioned install folder) keep working. Version and
    # isolation-hook detection are informational only and never block a launch.
    # Open multi-instance by design: no allow-list, no version gate.
    $info = Get-CodexPackageInfo
    if ($null -eq $info) { Complete-Failure 'package_not_found' 'the OpenAI.Codex MSIX package is not installed for the current user' }
    if (-not [System.IO.File]::Exists($info.ExePath)) { Complete-Failure 'package_not_found' ('ChatGPT.exe not found in package install location: ' + $info.Install) }
    if (-not (Test-AsciiPrintable $info.ExePath)) { Complete-Failure 'unsupported_path' 'package executable path must be printable ASCII' }
    if ($null -eq (Get-Command Invoke-CommandInDesktopPackage -ErrorAction SilentlyContinue)) {
        Complete-Failure 'in_package_launch_unavailable' 'Invoke-CommandInDesktopPackage is not available in this PowerShell session'
    }
    $hooksFound = $false
    if ([System.IO.File]::Exists($info.AsarPath)) {
        $hooks = Test-AsarHooks $info.AsarPath
        $hooksFound = [bool]($hooks.CodexHome -and $hooks.ElectronUserData)
    }
    if (-not $hooksFound) { Write-LauncherLog $profileDir ('launch note=isolation_hooks_not_detected version=' + $info.Version + ' (informational only, launch continues)') }

    $launchCmd = [System.IO.Path]::Combine($profileDir, 'launch.cmd')
    try { Write-LaunchCommandFile $profileDir $info.ExePath }
    catch { Complete-Failure 'internal_error' ('failed to write launch.cmd: ' + $_.Exception.Message) }

    # Already running: rewrite launch.cmd, retrigger to try to show the existing window.
    $existing = @(Get-ProfileMainProcesses -ElectronDir $electronDir -Processes $null)
    if ($existing.Count -gt 0) {
        $mainPid = [int]$existing[0].ProcessId
        $triggered = $false
        $triggerError = ''
        try { Invoke-PackageLaunch $info.Family $launchCmd; $triggered = $true }
        catch { $triggerError = [string]$_.Exception.Message }
        Write-LauncherLog $profileDir ('launch status=already-running pid=' + $mainPid + ' retriggered=' + $triggered)
        $result = [ordered]@{ ok = $true; action = 'launch'; name = $Name; status = 'already-running'; pid = $mainPid; retriggered = [bool]$triggered }
        if (-not $triggered) { $result['warning'] = ('retrigger failed: ' + $triggerError) }
        Complete-Success $result
    }

    $startUtc = [System.DateTime]::UtcNow
    Write-LauncherLog $profileDir 'launch status=triggering'
    try { Invoke-PackageLaunch $info.Family $launchCmd }
    catch {
        Write-LauncherLog $profileDir 'launch status=launch_failed errorCode=launch_trigger_failed'
        Complete-Failure 'launch_trigger_failed' ('Invoke-CommandInDesktopPackage failed: ' + $_.Exception.Message)
    }

    $sw = [System.Diagnostics.Stopwatch]::StartNew()
    $sawProcess = $false
    $goneStreak = 0
    $lastPid = $null
    $fresh = [ordered]@{ CodexHome = $false; Electron = $false; Both = $false }
    while ($sw.Elapsed.TotalSeconds -lt $script:Verify) {
        $procs = @(Get-ProfileMainProcesses -ElectronDir $electronDir -Processes $null)
        $fresh = Test-FreshWrites $profileDir $startUtc
        if ($procs.Count -gt 0) {
            $sawProcess = $true
            $goneStreak = 0
            $lastPid = [int]$procs[0].ProcessId
            if ($fresh.Both) {
                Write-LauncherLog $profileDir ('launch status=started pid=' + $lastPid + ' verified=true freshCodexHome=true freshElectron=true')
                Complete-Success ([ordered]@{ ok = $true; action = 'launch'; name = $Name; status = 'started'; pid = $lastPid; verified = $true })
            }
        } else {
            if ($fresh.Both -and $sawProcess) {
                $goneStreak++
                if ($goneStreak -ge 2) {
                    Write-LauncherLog $profileDir 'launch status=launch_failed reason=process_exited_after_write'
                    Complete-Failure 'launch_failed' 'ChatGPT main process exited after writing fresh profile data (fresh writes were observed in both data directories); no process was killed'
                }
            } else {
                $goneStreak = 0
            }
        }
        Start-Sleep -Milliseconds 400
    }

    # Final evaluation after VerifySeconds.
    $procs = @(Get-ProfileMainProcesses -ElectronDir $electronDir -Processes $null)
    $fresh = Test-FreshWrites $profileDir $startUtc
    if ($procs.Count -gt 0 -and $fresh.Both) {
        $lastPid = [int]$procs[0].ProcessId
        Write-LauncherLog $profileDir ('launch status=started pid=' + $lastPid + ' verified=true freshCodexHome=true freshElectron=true')
        Complete-Success ([ordered]@{ ok = $true; action = 'launch'; name = $Name; status = 'started'; pid = $lastPid; verified = $true })
    }
    if ($fresh.Both -and $procs.Count -eq 0) {
        Write-LauncherLog $profileDir 'launch status=launch_failed reason=process_exited_after_write'
        Complete-Failure 'launch_failed' 'ChatGPT main process exited after writing fresh profile data (fresh writes were observed in both data directories); no process was killed'
    }

    $killed = 0
    if ($procs.Count -gt 0) { $killed = Stop-ProfileTree -ElectronDir $electronDir }
    $codexFresh = [bool]$fresh.CodexHome
    $electronFresh = [bool]$fresh.Electron
    $detail = 'profile isolation was not verified within ' + $script:Verify + 's: fresh top-level writes codex-home=' + $codexFresh + ', electron=' + $electronFresh + '; terminated ' + $killed + ' matched process(es) of this profile only'
    Write-LauncherLog $profileDir ('launch status=profile_data_not_isolated freshCodexHome=' + $codexFresh + ' freshElectron=' + $electronFresh + ' killed=' + $killed)
    Complete-Failure 'profile_data_not_isolated' $detail
}

function Invoke-Stop {
    $rootPath = Resolve-RootPath $Root
    $profileDir = Resolve-ProfileDir $rootPath $Name
    $electronDir = [System.IO.Path]::Combine($profileDir, 'electron')
    $n = Stop-ProfileTree -ElectronDir $electronDir
    $remaining = @(Get-ProfileMainProcesses -ElectronDir $electronDir -Processes $null).Count
    if ($remaining -gt 0) {
        Write-LauncherLog $profileDir ('stop status=stop_failed remaining=' + $remaining)
        Complete-Failure 'stop_failed' ('profile main process still running after stop attempt; remaining=' + $remaining)
    }
    $status = 'not-running'
    if ($n -gt 0) { $status = 'stopped' }
    Write-LauncherLog $profileDir ('stop status=' + $status + ' stopped=' + $n)
    Complete-Success ([ordered]@{ ok = $true; action = 'stop'; name = $Name; status = $status; stopped = [int]$n })
}

function Invoke-Remove {
    $rootPath = Resolve-RootPath $Root
    $profileDir = Resolve-ProfileDir $rootPath $Name
    if (-not [System.IO.Directory]::Exists($profileDir)) {
        Complete-Failure 'profile_not_found' ('profile "' + $Name + '" does not exist')
    }
    Assert-NoReparseInChain $profileDir
    foreach ($sub in @('codex-home', 'electron')) {
        $d = [System.IO.Path]::Combine($profileDir, $sub)
        if (Test-ReparsePoint $d) { Complete-Failure 'reparse_point' ($sub + ' directory is a reparse point') }
    }
    $electronDir = [System.IO.Path]::Combine($profileDir, 'electron')
    if (@(Get-ProfileMainProcesses -ElectronDir $electronDir -Processes $null).Count -gt 0) {
        Complete-Failure 'profile_running' ('profile "' + $Name + '" is running; stop it before remove')
    }
    try {
        Add-Type -AssemblyName Microsoft.VisualBasic -ErrorAction Stop
        [Microsoft.VisualBasic.FileIO.FileSystem]::DeleteDirectory($profileDir, [Microsoft.VisualBasic.FileIO.UIOption]::OnlyErrorDialogs, [Microsoft.VisualBasic.FileIO.RecycleOption]::SendToRecycleBin)
    } catch {
        Write-LauncherLog $profileDir 'remove status=remove_failed'
        Complete-Failure 'remove_failed' ('failed to move profile to the recycle bin: ' + $_.Exception.Message)
    }
    if ([System.IO.Directory]::Exists($profileDir)) {
        Complete-Failure 'remove_failed' 'profile directory still exists after recycle'
    }
    Complete-Success ([ordered]@{ ok = $true; action = 'remove'; name = $Name; status = 'recycled' })
}

# ---------------------------------------------------------------------------
# Dispatch
# ---------------------------------------------------------------------------

try {
    $act = ([string]$Action).Trim().ToLowerInvariant()
    if ($act.Length -eq 0) { Complete-Failure 'invalid_action' 'action is required: doctor|list|prepare|launch|stop|remove|default' }
    switch ($act) {
        'doctor' { Invoke-Doctor }
        'list' { Invoke-List }
        'prepare' { Invoke-Prepare }
        'launch' { Invoke-Launch }
        'stop' { Invoke-Stop }
        'remove' { Invoke-Remove }
        'default' { Invoke-Default }
        default { Complete-Failure 'invalid_action' ('unknown action: ' + $act + ' (expected doctor|list|prepare|launch|stop|remove|default)') }
    }
} catch {
    Complete-Failure 'internal_error' ([string]$_.Exception.Message)
}
