#requires -Version 5.1
<#
  MindMux —— 一键构建脚本（在项目根执行）

    pwsh -NoProfile -ExecutionPolicy Bypass -File build.ps1

  前端：Tauri 2 + React 18 + TypeScript + Vite 7 + Tailwind 3（web/）
        UI 结构 / 设计 token / 基础组件直接沿用 CC Switch（MIT）的前端代码。
  后台：Python（src/web_bridge.py 复用 ui_model / adapter_model / launcher.ps1），
        用 PyInstaller --onedir 打成 bridge\mindmux-bridge.exe。
  外壳：src-tauri 用 Rust 编译 MindMux.exe，启动时自动拉起桥接服务。

  分发形态（便携目录，本机安全软件会拦截 onefile 自解压）：
    dist\MindMux\MindMux.exe
    dist\MindMux\bridge\mindmux-bridge.exe + _internal\
    dist\MindMux\adapters\<id>\adapter.json + launcher.ps1

  说明：
    * 旧的 Tkinter 界面（src\app.py）不再进入分发包，仅保留给历史测试脚本。
    * 适配器不打包进 exe；运行时从 exe 同级的 adapters\<id>\ 加载。
    * 后台源码唯一维护位置：adapters\chatgpt\launcher.ps1。
    * 构建中间产物写到 build\，最终目录写到 dist\；两者均已 gitignore。
#>
[CmdletBinding()]
param(
    [switch]$SkipAdapterCheck
)

$ErrorActionPreference = 'Stop'
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch {}
$ProjectRoot = $PSScriptRoot
Set-Location -LiteralPath $ProjectRoot
$env:PYTHONUTF8 = '1'

$AppName = 'MindMux'
$DistRoot = Join-Path $ProjectRoot 'dist'
$DistDir = Join-Path $DistRoot $AppName
$DistExe = Join-Path $DistDir ($AppName + '.exe')
$BuildDir = Join-Path $ProjectRoot 'build'
$AdaptersDir = Join-Path $ProjectRoot 'adapters'
$DistAdapters = Join-Path $DistDir 'adapters'
$ChatGptLauncher = Join-Path $AdaptersDir 'chatgpt\launcher.ps1'
$BridgeEntry = Join-Path $ProjectRoot 'src\web_bridge.py'
$BridgeDist = Join-Path $ProjectRoot 'src-tauri\bridge'
$BridgeExe = Join-Path $BridgeDist 'mindmux-bridge\mindmux-bridge.exe'
$TauriDir = Join-Path $ProjectRoot 'src-tauri'
$TauriExe = Join-Path $TauriDir 'target\release\MindMux.exe'
$LauncherDir = Join-Path $ProjectRoot 'launcher'
$LauncherExe = Join-Path $LauncherDir 'target\release\MindMux.exe'
$VersionFile = Join-Path $ProjectRoot 'VERSION'
$IconsDir = Join-Path $TauriDir 'icons'
$IconSource = Join-Path $ProjectRoot 'src\assets\icon.png'

function Stop-Build([string]$Message) {
    Write-Host 'BUILD_RESULT: FAILED'
    Write-Host ("BUILD_ERROR: " + $Message)
    exit 1
}

# ---- 1/5 环境检查 ---------------------------------------------------------
Write-Host '[1/5] 检查构建环境…'
$pythonCmd = Get-Command python -ErrorAction SilentlyContinue | Select-Object -First 1
if (-not $pythonCmd) { Stop-Build '找不到 python（需要 Python 3.13 + Flask + PyInstaller 6.x + Pillow）' }
$pythonExe = $pythonCmd.Source
$npmCmd = Get-Command npm -ErrorAction SilentlyContinue | Select-Object -First 1
if (-not $npmCmd) { Stop-Build '找不到 npm（需要 Node.js 20+，用于 Vite 前端与 Tauri CLI）' }
$cargoCmd = Get-Command cargo -ErrorAction SilentlyContinue | Select-Object -First 1
if (-not $cargoCmd) { Stop-Build '找不到 cargo（需要 Rust 1.85+ 与 MSVC Build Tools，用于 Tauri 外壳）' }
if (-not (Test-Path -LiteralPath (Join-Path $TauriDir 'tauri.conf.json'))) { Stop-Build '缺少 src-tauri\tauri.conf.json' }
if (-not (Test-Path -LiteralPath (Join-Path $ProjectRoot 'package.json'))) { Stop-Build '缺少 package.json' }
$canonicalVersion = (Get-Content -LiteralPath $VersionFile -Raw -Encoding UTF8).Trim()
if ($canonicalVersion -notmatch '^\d+\.\d+\.\d+(-[0-9A-Za-z.-]+)?(\+[0-9A-Za-z.-]+)?$') { Stop-Build ('VERSION 不是合法 SemVer：' + $canonicalVersion) }
$pkgVersion = (Get-Content (Join-Path $ProjectRoot 'package.json') -Raw | ConvertFrom-Json).version
$confVersion = (Get-Content (Join-Path $TauriDir 'tauri.conf.json') -Raw | ConvertFrom-Json).version
$cargoText = Get-Content (Join-Path $TauriDir 'Cargo.toml') -Raw
$cargoVersion = if ($cargoText -match '(?m)^version = "([^"]+)"') { $Matches[1] } else { '' }
$pyVersion = if ((Get-Content (Join-Path $ProjectRoot 'src\version.py') -Raw) -match '(?m)^VERSION = "([^"]+)"') { $Matches[1] } else { '' }
if ($pkgVersion -ne $canonicalVersion -or $confVersion -ne $canonicalVersion -or $cargoVersion -ne $canonicalVersion -or $pyVersion -ne $canonicalVersion) {
    Stop-Build ("版本号不一致：VERSION=$canonicalVersion package.json=$pkgVersion tauri.conf=$confVersion Cargo.toml=$cargoVersion version.py=$pyVersion（运行 scripts\set-version.ps1 同步）")
}
if (-not (Test-Path -LiteralPath $BridgeEntry)) { Stop-Build '缺少桥接服务入口 src\web_bridge.py' }
if (-not (Test-Path -LiteralPath $AdaptersDir)) { Stop-Build '缺少 adapters 目录' }
if (-not (Test-Path -LiteralPath $ChatGptLauncher)) { Stop-Build '缺少 adapters\chatgpt\launcher.ps1' }

& $pythonExe -c "import flask, PyInstaller, PIL" 2>$null
if ($LASTEXITCODE -ne 0) { Stop-Build '缺少 Python 构建依赖：请先执行 python -m pip install flask pyinstaller pillow' }
Write-Host ("      python = " + $pythonExe + " / npm = " + $npmCmd.Source)

# Tauri 窗口图标：缺失时从 src\assets\icon.png 生成
foreach ($name in '32x32.png', '128x128.png', '128x128@2x.png', 'icon.ico', 'icon.png') {
    if (-not (Test-Path -LiteralPath (Join-Path $IconsDir $name))) {
        Write-Host '[icon] 生成 src-tauri\icons 图标集…'
        $iconScript = @'
from PIL import Image
import os, sys
src, out_dir = sys.argv[1], sys.argv[2]
os.makedirs(out_dir, exist_ok=True)
img = Image.open(src).convert("RGBA")
for size, name in [(32, "32x32.png"), (128, "128x128.png"), (256, "128x128@2x.png"), (256, "icon.png")]:
    img.resize((size, size), Image.LANCZOS).save(os.path.join(out_dir, name))
img.save(os.path.join(out_dir, "icon.ico"), sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
'@
        & $pythonExe -c $iconScript $IconSource $IconsDir
        if ($LASTEXITCODE -ne 0) { Stop-Build '图标生成失败（需要 Pillow 与 src\assets\icon.png）' }
        break
    }
}

New-Item -ItemType Directory -Path $BuildDir, $DistRoot -Force | Out-Null

# ---- 2/5 前端：依赖 + Vite 生产构建 --------------------------------------
Write-Host '[2/5] 前端依赖与构建（React + TypeScript + Vite + Tailwind）…'
if (-not (Test-Path -LiteralPath (Join-Path $ProjectRoot 'node_modules'))) {
    & cmd /c "npm install --no-audit --no-fund --loglevel=error"
    if ($LASTEXITCODE -ne 0) { Stop-Build 'npm install 失败' }
}
& cmd /c "npm run build:web"
if ($LASTEXITCODE -ne 0) { Stop-Build '前端构建失败（tsc / vite build）' }
if (-not (Test-Path -LiteralPath (Join-Path $ProjectRoot 'web\dist\index.html'))) { Stop-Build '未生成 web\dist\index.html' }

# ---- 3/5 Python 桥接服务：PyInstaller --onedir ---------------------------
Write-Host '[3/5] PyInstaller 打包 Python 桥接服务（--onedir）…'
if (Test-Path -LiteralPath $BridgeDist) { Remove-Item -LiteralPath $BridgeDist -Recurse -Force }
& $pythonExe -m PyInstaller --noconfirm --clean --onedir --name mindmux-bridge `
    --distpath $BridgeDist --workpath (Join-Path $BuildDir 'pyinstaller-bridge') `
    --specpath $BuildDir --paths (Join-Path $ProjectRoot 'src') `
    --hidden-import flask --hidden-import flask.json.provider --hidden-import werkzeug.serving `
    $BridgeEntry
if ($LASTEXITCODE -ne 0) { Stop-Build 'PyInstaller 构建桥接服务失败' }
if (-not (Test-Path -LiteralPath $BridgeExe)) { Stop-Build '未生成 src-tauri\bridge\mindmux-bridge\mindmux-bridge.exe' }

# ---- 4/5 Tauri 外壳：Rust release 可执行文件 ------------------------------
Write-Host '[4/5] Tauri 外壳编译（cargo release，--no-bundle）…'
# Tauri 生成的 Windows 资源脚本不会跟踪 icon 文件变更，清掉该 crate 的 build-script 输出，
# 强制重新生成 resource.rc / resource.lib（否则换了图标 exe 内嵌的仍是旧图标）
foreach ($profileName in 'release', 'debug') {
    $mmBuild = Join-Path $TauriDir ("target\" + $profileName + "\build\mindmux")
    if (Test-Path -LiteralPath $mmBuild) { Remove-Item -LiteralPath $mmBuild -Recurse -Force }
}
& cmd /c "npm run tauri -- build --no-bundle"
if ($LASTEXITCODE -ne 0) { Stop-Build 'Tauri 构建失败（cargo / tauri CLI）' }
if (-not (Test-Path -LiteralPath $TauriExe)) { Stop-Build '未生成 src-tauri\target\release\MindMux.exe' }

Write-Host '[4b/5] 编译薄启动器（launcher/，无 Tauri 依赖）…'
& cargo build --release --manifest-path (Join-Path $LauncherDir 'Cargo.toml')
if ($LASTEXITCODE -ne 0) { Stop-Build '启动器构建失败（launcher/）' }
if (-not (Test-Path -LiteralPath $LauncherExe)) { Stop-Build '未生成 launcher\target\release\MindMux.exe' }

# ---- 5/5 组装便携分发目录 -------------------------------------------------
Write-Host '[5/5] 组装 dist\MindMux 便携目录…'
if (Test-Path -LiteralPath $DistDir) { Remove-Item -LiteralPath $DistDir -Recurse -Force }
$distBridgeDir = Join-Path $DistDir 'bridge'
$distAppDir = Join-Path $DistDir 'app'
New-Item -ItemType Directory -Path $DistDir, $distBridgeDir, $distAppDir -Force | Out-Null
# 根 MindMux.exe = 薄启动器；界面程序放 app\，随更新替换
Copy-Item -LiteralPath $LauncherExe -Destination $DistExe -Force
Copy-Item -LiteralPath $TauriExe -Destination (Join-Path $distAppDir 'MindMuxApp.exe') -Force
Copy-Item -Path (Join-Path (Split-Path -Parent $BridgeExe) '*') -Destination $distBridgeDir -Recurse -Force
Copy-Item -LiteralPath $AdaptersDir -Destination $DistAdapters -Recurse -Force
$launcherSource = Get-Content (Join-Path $LauncherDir 'src\main.rs') -Raw
$launcherVersion = if ($launcherSource -match 'const LAUNCHER_VERSION: &str = "([^"]+)"') { $Matches[1] } else { '0.1.0' }
$channel = if ($canonicalVersion -match '-') { 'prerelease' } else { 'stable' }
$manifest = [ordered]@{
    product            = 'MindMux'
    version            = $canonicalVersion
    channel            = $channel
    platform           = 'windows-x64'
    dataVersion        = 1
    minLauncherVersion = $launcherVersion
    launcher           = 'MindMux.exe'
    app                = 'app'
    bridge             = 'bridge'
    adapters           = 'adapters'
    versionFile        = 'version.json'
    generatedAt        = (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')
}
[System.IO.File]::WriteAllText((Join-Path $DistDir 'version.json'), ($manifest | ConvertTo-Json -Depth 4), (New-Object System.Text.UTF8Encoding($false)))

# 检查分发包 adapters 目录
$adapterLines = New-Object System.Collections.Generic.List[string]
$adapterWarnings = New-Object System.Collections.Generic.List[string]
$idPattern = '^[a-z0-9][a-z0-9_-]{0,31}$'
if (-not $SkipAdapterCheck) {
    foreach ($dir in (Get-ChildItem -LiteralPath $DistAdapters -Directory | Sort-Object Name)) {
        if ($dir.Name.StartsWith('_')) { continue }
        $manifestPath = Join-Path $dir.FullName 'adapter.json'
        if (-not (Test-Path -LiteralPath $manifestPath)) { continue }
        try {
            $m = Get-Content -LiteralPath $manifestPath -Raw -Encoding UTF8 | ConvertFrom-Json
        } catch { $adapterWarnings.Add("$($dir.Name): adapter.json 无法解析"); continue }
        if ($null -eq $m -or $m -isnot [pscustomobject]) { $adapterWarnings.Add("$($dir.Name): adapter.json 顶层必须是对象"); continue }
        if ([string]$m.schema -ne '1') { $adapterWarnings.Add("$($dir.Name): schema 必须为 1"); continue }
        if ([string]$m.id -notmatch $idPattern) { $adapterWarnings.Add("$($dir.Name): id 不合法"); continue }
        if ([string]$m.id -ne $dir.Name) { $adapterWarnings.Add("$($dir.Name): id 与目录名不一致"); continue }
        if ([string]::IsNullOrWhiteSpace([string]$m.name)) { $adapterWarnings.Add("$($dir.Name): name 不能为空"); continue }
        if ([string]::IsNullOrWhiteSpace([string]$m.backend)) { $adapterWarnings.Add("$($dir.Name): backend 不能为空"); continue }
        $backendPath = $null
        try { $backendPath = [System.IO.Path]::GetFullPath((Join-Path $dir.FullName ([string]$m.backend))) } catch { }
        if (-not $backendPath) { $adapterWarnings.Add("$($dir.Name): backend 路径非法"); continue }
        $dirFull = [System.IO.Path]::GetFullPath($dir.FullName).TrimEnd('\') + '\'
        if (-not $backendPath.StartsWith($dirFull, [System.StringComparison]::OrdinalIgnoreCase)) {
            $adapterWarnings.Add("$($dir.Name): backend 越界（必须位于适配器目录内）"); continue
        }
        if (-not (Test-Path -LiteralPath $backendPath -PathType Leaf)) {
            $adapterWarnings.Add("$($dir.Name): backend 不存在：$($m.backend)"); continue
        }
        $adapterLines.Add(("{0}  name={1}  backend={2}" -f [string]$m.id, [string]$m.name, $backendPath))
    }
}

$distBridgeExe = Join-Path $DistDir 'bridge\mindmux-bridge.exe'
if (-not (Test-Path -LiteralPath $distBridgeExe)) { Stop-Build '分发目录缺少 bridge\mindmux-bridge.exe' }
if (-not (Test-Path -LiteralPath (Join-Path $DistDir 'app\MindMuxApp.exe'))) { Stop-Build '分发目录缺少 app\MindMuxApp.exe' }
if (-not (Test-Path -LiteralPath (Join-Path $DistDir 'version.json'))) { Stop-Build '分发目录缺少 version.json' }

Write-Host ''
Write-Host '===== BUILD REPORT ====='
$exeItem = Get-Item -LiteralPath $DistExe
$shaExe = (Get-FileHash -LiteralPath $DistExe -Algorithm SHA256).Hash
$distBridgeItem = Get-Item -LiteralPath $distBridgeExe
$shaBridge = (Get-FileHash -LiteralPath $distBridgeExe -Algorithm SHA256).Hash
$bridgeSize = (Get-ChildItem -LiteralPath (Join-Path $DistDir 'bridge') -Recurse -File | Measure-Object -Property Length -Sum).Sum
$shaL = (Get-FileHash -LiteralPath $ChatGptLauncher -Algorithm SHA256).Hash
Write-Host ("DIST_DIR      : " + $DistDir)
Write-Host ("ENTRY_EXE     : " + $DistExe + "  (" + ('{0:N2}' -f ($exeItem.Length / 1MB)) + " MB)")
Write-Host ("SHA256        : " + $shaExe)
Write-Host ("BRIDGE_EXE    : " + $distBridgeExe + "  (" + ('{0:N2}' -f ($distBridgeItem.Length / 1MB)) + " MB, 目录 " + [math]::Round($bridgeSize / 1MB, 2) + " MB)")
Write-Host ("BRIDGE_SHA256 : " + $shaBridge)
Write-Host ("FRONTEND      : Tauri 内嵌 web\dist（React + TS + Vite + Tailwind）")
Write-Host ("DIST_ADAPTERS : " + $DistAdapters)
Write-Host ("CHATGPT_LAUNCHER: " + $ChatGptLauncher + "  SHA256=" + $shaL)
foreach ($line in $adapterLines) { Write-Host ("ADAPTER       : " + $line) }
foreach ($line in $adapterWarnings) { Write-Host ("ADAPTER_WARN  : " + $line) }
Write-Host ''

if (-not $SkipAdapterCheck -and $adapterLines.Count -eq 0) {
    Write-Host 'BUILD_RESULT: FAILED (没有可用的 adapter)'
    exit 1
}
Write-Host ('BUILD_RESULT: OK  (适配器 ' + $adapterLines.Count + ' 个; 警告 ' + $adapterWarnings.Count + ' 条)')
Write-Host ('DOUBLE_CLICK_ENTRY: ' + $DistExe)
exit 0
