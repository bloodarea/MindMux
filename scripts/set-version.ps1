#requires -Version 5.1
<# 同步版本号到 VERSION / package.json / src-tauri/tauri.conf.json / src-tauri/Cargo.toml / src/version.py #>
param([Parameter(Mandatory = $true)][string]$Version)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
if ($Version -notmatch '^\d+\.\d+\.\d+(-[0-9A-Za-z.-]+)?(\+[0-9A-Za-z.-]+)?$') {
    throw "版本号不是合法 SemVer：$Version（格式 X.Y.Z[-pre][+build]）"
}
$utf8 = New-Object System.Text.UTF8Encoding($false)
[System.IO.File]::WriteAllText((Join-Path $root 'VERSION'), "$Version`n", $utf8)
$pkgPath = Join-Path $root 'package.json'
$pkg = Get-Content $pkgPath -Raw | ConvertFrom-Json
$pkg.version = $Version
[System.IO.File]::WriteAllText($pkgPath, ($pkg | ConvertTo-Json -Depth 20) + "`n", $utf8)
$confPath = Join-Path $root 'src-tauri\tauri.conf.json'
$conf = Get-Content $confPath -Raw | ConvertFrom-Json
$conf.version = $Version
[System.IO.File]::WriteAllText($confPath, ($conf | ConvertTo-Json -Depth 20) + "`n", $utf8)
$cargoPath = Join-Path $root 'src-tauri\Cargo.toml'
$cargo = Get-Content $cargoPath -Raw
$cargo = [regex]::Replace($cargo, '(?m)^version = "[^"]+"', "version = `"$Version`"", 1)
[System.IO.File]::WriteAllText($cargoPath, $cargo, $utf8)
$verPy = Join-Path $root 'src\version.py'
$py = Get-Content $verPy -Raw
$py = [regex]::Replace($py, '(?m)^VERSION = "[^"]+"', "VERSION = `"$Version`"", 1)
[System.IO.File]::WriteAllText($verPy, $py, $utf8)
Write-Host "版本已同步为 $Version（VERSION / package.json / tauri.conf.json / Cargo.toml / src/version.py）"
