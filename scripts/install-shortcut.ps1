#requires -Version 5.1
<#
  为已构建的“多开助手”创建桌面快捷方式。

    pwsh -NoProfile -ExecutionPolicy Bypass -File scripts\install-shortcut.ps1
    pwsh -NoProfile -ExecutionPolicy Bypass -File scripts\install-shortcut.ps1 -ShortcutDirectory "D:\MyShortcuts"

  默认创建在桌面根目录；-ShortcutDirectory 可指定其它目录。
  需要先运行 build.ps1 生成 dist\多开助手\多开助手.exe。
#>
[CmdletBinding()]
param(
    [string]$ShortcutDirectory
)

$ErrorActionPreference = 'Stop'
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$DistDir = Join-Path $ProjectRoot 'dist\多开助手'
$Exe = Join-Path $DistDir '多开助手.exe'
if (-not (Test-Path -LiteralPath $Exe -PathType Leaf)) {
    throw "找不到已构建的程序：$Exe。请先在项目根运行 build.ps1。"
}
if ([string]::IsNullOrWhiteSpace($ShortcutDirectory)) {
    $ShortcutDirectory = [Environment]::GetFolderPath('Desktop')
}
$ShortcutDirectory = [System.IO.Path]::GetFullPath($ShortcutDirectory)
if (-not (Test-Path -LiteralPath $ShortcutDirectory -PathType Container)) {
    New-Item -ItemType Directory -Path $ShortcutDirectory -Force | Out-Null
}
$ShortcutPath = Join-Path $ShortcutDirectory '多开助手.lnk'
$shell = New-Object -ComObject WScript.Shell
try {
    $lnk = $shell.CreateShortcut($ShortcutPath)
    $lnk.TargetPath = $Exe
    $lnk.Arguments = ''
    $lnk.WorkingDirectory = $DistDir
    $lnk.IconLocation = "$Exe,0"
    $lnk.Description = '多开助手 - 多应用 · 多实例 · 独立持久数据'
    $lnk.WindowStyle = 1
    $lnk.Save()
} finally {
    [void][Runtime.InteropServices.Marshal]::ReleaseComObject($shell)
}
Write-Host ('SHORTCUT: ' + $ShortcutPath)
Write-Host ('TARGET  : ' + $Exe)
