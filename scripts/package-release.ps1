#requires -Version 5.1
<#
  MindMux 发布打包（参考 TermDeck scripts/package-alpha.ps1）

    pwsh -File scripts\package-release.ps1                 # 构建 + 生成 zip / SHA256SUMS
    pwsh -File scripts\package-release.ps1 -Publish        # 额外用 gh 发布到 GitHub Releases
    pwsh -File scripts\package-release.ps1 -Version 1.2.1  # 先同步版本号再打包

  产物（必须成对上传）：
    dist\MindMux-<version>-Windows-x64.zip   （解压后双击根 MindMux.exe）
    dist\SHA256SUMS                          （GNU coreutils 格式 <sha256>  <filename>）
  更新源：GitHub Releases（默认 bloodarea/MindMux），tag 为 v<version>。
#>
param(
    [string]$Version = '',
    [switch]$Publish,
    [string]$Repo = 'bloodarea/MindMux'
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $root
$canonical = (Get-Content (Join-Path $root 'VERSION') -Raw -Encoding UTF8).Trim()
if ([string]::IsNullOrWhiteSpace($Version)) { $Version = $canonical }
if ($Version -ne $canonical) {
    & (Join-Path $PSScriptRoot 'set-version.ps1') -Version $Version
    if ($LASTEXITCODE -ne 0) { throw 'set-version.ps1 失败' }
}
if ($Version -notmatch '^\d+\.\d+\.\d+(-[0-9A-Za-z.-]+)?(\+[0-9A-Za-z.-]+)?$') {
    throw "版本号不是合法 SemVer：$Version"
}

# 强制一致性校验（build.ps1 也会再次校验）
$pkgVersion = (Get-Content (Join-Path $root 'package.json') -Raw | ConvertFrom-Json).version
$confVersion = (Get-Content (Join-Path $root 'src-tauri\tauri.conf.json') -Raw | ConvertFrom-Json).version
if ($pkgVersion -ne $Version -or $confVersion -ne $Version) {
    throw "版本不一致：VERSION=$Version, package.json=$pkgVersion, tauri.conf.json=$confVersion"
}

& (Join-Path $root 'build.ps1')
if ($LASTEXITCODE -ne 0) { throw 'build.ps1 失败' }

$name = "MindMux-$Version-Windows-x64"
$stage = Join-Path $root "dist\$name"
$zip = Join-Path $root "dist\$name.zip"
if (Test-Path -LiteralPath $stage) { Remove-Item -LiteralPath $stage -Recurse -Force }
New-Item -ItemType Directory -Path $stage -Force | Out-Null
Copy-Item -Path (Join-Path $root 'dist\MindMux\*') -Destination $stage -Recurse -Force
foreach ($f in 'README.md', 'CHANGELOG.md', 'LICENSE', 'THIRD_PARTY_NOTICES.md') {
    if (Test-Path (Join-Path $root $f)) { Copy-Item (Join-Path $root $f) (Join-Path $stage $f) -Force }
}
# 发布目录里不允许出现运行期数据（profiles/updates/日志等只在 %LOCALAPPDATA%）
foreach ($leak in 'profiles', 'updates', 'data') {
    if (Test-Path (Join-Path $stage $leak)) { throw "发布目录出现运行期数据 $leak，已中止" }
}
if (Test-Path -LiteralPath $zip) { Remove-Item -LiteralPath $zip -Force }
Compress-Archive -Path (Join-Path $stage '*') -DestinationPath $zip -CompressionLevel Optimal
$hash = (Get-FileHash -Algorithm SHA256 -Path $zip).Hash.ToLowerInvariant()
$sumsPath = Join-Path $root 'dist\SHA256SUMS'
$sumsText = "$hash  $(Split-Path -Leaf $zip)`n"
[System.IO.File]::WriteAllText($sumsPath, $sumsText, (New-Object System.Text.UTF8Encoding($false)))
Write-Host ("完成：{0}（{1:N1} MB）" -f $zip, ((Get-Item $zip).Length / 1MB))
Write-Host ("SHA256SUMS：{0}" -f $sumsPath)

$tag = "v$Version"
$prerelease = $Version -match '-'
$ghArgs = @('release', 'create', $tag, $zip, $sumsPath, '--repo', $Repo, '--title', "MindMux $Version", '--generate-notes')
if ($prerelease) { $ghArgs += '--prerelease' }
if ($Publish) {
    if (-not (Get-Command gh -ErrorAction SilentlyContinue)) {
        throw "未找到 gh（GitHub CLI）。请先安装并 gh auth login，或到 https://github.com/$Repo/releases/new 手动上传 zip 与 SHA256SUMS；tag=$tag"
    }
    & gh @ghArgs
    if ($LASTEXITCODE -ne 0) { throw "gh release create 失败（exit $LASTEXITCODE）" }
    Write-Host "已发布：https://github.com/$Repo/releases/tag/$tag"
} else {
    Write-Host '未加 -Publish，手动上传这两个资产（缺一不可）：'
    Write-Host "  $(Split-Path -Leaf $zip)"
    Write-Host "  SHA256SUMS"
    Write-Host "  tag: $tag   repo: $Repo$(if ($prerelease) { '   （预发布）' } else { '' })"
}
