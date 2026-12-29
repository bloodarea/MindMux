#requires -Version 5.1
<#
  MindMux —— 一键构建脚本（在项目根执行）

    pwsh -NoProfile -ExecutionPolicy Bypass -File build.ps1

  分发形态：PyInstaller --onedir（本机安全软件环境会拦截 onefile 的临时自解压，onedir 可直接运行）。
    dist\MindMux\MindMux.exe + _internal\ + adapters\    ← 完整分发目录

  说明：
    * 只打包 src\app.py 及其依赖（标准库 + tkinter）；图标由 Pillow 预先在 src\make_icon.py 生成。
    * adapters 不打包进 exe；运行时从 exe 同级的 adapters\<id>\adapter.json 与后端脚本加载。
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
$Entry = Join-Path $ProjectRoot 'src\app.py'
$Assets = Join-Path $ProjectRoot 'src\assets'
$Icon = Join-Path $Assets 'icon.ico'
$DistRoot = Join-Path $ProjectRoot 'dist'
$DistDir = Join-Path $DistRoot $AppName
$DistExe = Join-Path $DistDir ($AppName + '.exe')
$BuildDir = Join-Path $ProjectRoot 'build'
$AdaptersDir = Join-Path $ProjectRoot 'adapters'
$DistAdapters = Join-Path $DistDir 'adapters'
$ChatGptLauncher = Join-Path $AdaptersDir 'chatgpt\launcher.ps1'

function Stop-Build([string]$Message) {
    Write-Host 'BUILD_RESULT: FAILED'
    Write-Host ("BUILD_ERROR: " + $Message)
    exit 1
}

if (-not (Test-Path -LiteralPath $Entry)) { Stop-Build '找不到入口 src\app.py' }
$pythonCmd = Get-Command python -ErrorAction SilentlyContinue | Select-Object -First 1
if (-not $pythonCmd) { Stop-Build '找不到 python（需要 Python 3.13 + PyInstaller 6.x）' }
$pythonExe = $pythonCmd.Source

Write-Host ("[1/4] python = " + $pythonExe)
if (-not (Test-Path -LiteralPath $Icon)) {
    Write-Host '[icon] 未找到 src\assets\icon.ico，先用 Pillow 生成…'
    & $pythonExe (Join-Path $ProjectRoot 'src\make_icon.py')
    if ($LASTEXITCODE -ne 0) { Stop-Build '图标生成失败（需要 Pillow）' }
}
if (-not (Test-Path -LiteralPath $Icon)) { Stop-Build '缺少 src\assets\icon.ico' }
if (-not (Test-Path -LiteralPath $AdaptersDir)) { Stop-Build '缺少 adapters 目录' }
if (-not (Test-Path -LiteralPath $ChatGptLauncher)) { Stop-Build '缺少 adapters\chatgpt\launcher.ps1' }

New-Item -ItemType Directory -Path $DistRoot, $BuildDir -Force | Out-Null

Write-Host '[2/4] PyInstaller 打包（--onedir / --windowed）…'
& $pythonExe -m PyInstaller --noconfirm --clean --onedir --windowed --name $AppName `
    --icon $Icon --add-data "$Assets;assets" --distpath $DistRoot --workpath $BuildDir --specpath $BuildDir $Entry
if ($LASTEXITCODE -ne 0) { Stop-Build 'PyInstaller 构建失败' }
if (-not (Test-Path -LiteralPath $DistExe)) { Stop-Build ("未生成 dist\" + $AppName + "\" + $AppName + '.exe') }
if (-not (Test-Path -LiteralPath (Join-Path $DistDir '_internal'))) { Stop-Build '未生成 _internal 目录（onedir 不完整）' }

Write-Host '[3/4] 复制 adapters 到分发目录…'
if (Test-Path -LiteralPath $DistAdapters) { Remove-Item -LiteralPath $DistAdapters -Recurse -Force }
Copy-Item -LiteralPath $AdaptersDir -Destination $DistAdapters -Recurse -Force

Write-Host '[4/4] 检查分发包 adapters 目录…'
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

Write-Host ''
Write-Host '===== BUILD REPORT ====='
$exeItem = Get-Item -LiteralPath $DistExe
$shaExe = (Get-FileHash -LiteralPath $DistExe -Algorithm SHA256).Hash
$internalDir = Join-Path $DistDir '_internal'
$internalSize = (Get-ChildItem -LiteralPath $internalDir -Recurse -File | Measure-Object -Property Length -Sum).Sum
$shaL = (Get-FileHash -LiteralPath $ChatGptLauncher -Algorithm SHA256).Hash
Write-Host ("DIST_DIR      : " + $DistDir)
Write-Host ("ENTRY_EXE     : " + $DistExe)
Write-Host ("SIZE_BYTES    : " + $exeItem.Length)
Write-Host ("SIZE_MB       : " + ('{0:N2}' -f ($exeItem.Length / 1MB)))
Write-Host ("SHA256        : " + $shaExe)
Write-Host ("INTERNAL_DIR  : " + $internalDir + "  (" + [math]::Round($internalSize / 1MB, 2) + " MB)")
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
