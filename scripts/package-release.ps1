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
    [switch]$SkipBuild,
    [string]$Repo = 'bloodarea/MindMux',
    [string]$NotesFile = ''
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

if (-not $SkipBuild) {
    & (Join-Path $root 'build.ps1')
    if ($LASTEXITCODE -ne 0) { throw 'build.ps1 失败' }
} else {
    Write-Host '跳过构建（-SkipBuild），直接复用 dist\MindMux 现有产物' -ForegroundColor Yellow
}

$name = "MindMux-$Version-Windows-x64"
$stage = Join-Path $root "dist\$name"
$zip = Join-Path $root "dist\$name.zip"
if (Test-Path -LiteralPath $stage) { Remove-Item -LiteralPath $stage -Recurse -Force }
New-Item -ItemType Directory -Path $stage -Force | Out-Null
Copy-Item -Path (Join-Path $root 'dist\MindMux\*') -Destination $stage -Recurse -Force
foreach ($f in 'README.md', 'README.zh.md', 'CHANGELOG.md', 'LICENSE', 'THIRD_PARTY_NOTICES.md') {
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
if ($Publish) {
    $notes = ''
    if ($NotesFile) {
        if (-not (Test-Path -LiteralPath $NotesFile)) { throw "--NotesFile 不存在：$NotesFile" }
        $notes = Get-Content -LiteralPath $NotesFile -Raw -Encoding UTF8
    }
    if (Get-Command gh -ErrorAction SilentlyContinue) {
        $ghArgs = @('release', 'create', $tag, $zip, $sumsPath, '--repo', $Repo, '--title', "MindMux $Version")
        if ($prerelease) { $ghArgs += '--prerelease' }
        if ($notes) {
            $notesPath = Join-Path $root 'dist\release-notes.md'
            [System.IO.File]::WriteAllText($notesPath, $notes, (New-Object System.Text.UTF8Encoding($false)))
            $ghArgs += @('--notes-file', $notesPath)
        } else {
            $ghArgs += '--generate-notes'
        }
        & gh @ghArgs
        if ($LASTEXITCODE -ne 0) { throw "gh release create 失败（exit $LASTEXITCODE）" }
        Write-Host "已发布：https://github.com/$Repo/releases/tag/$tag"
    } else {
        # 没有 gh CLI：直接用 GitHub REST API 建 Release 并上传资产（凭据来自 Git 凭据管理器或 GH_TOKEN）
        Write-Host '未找到 gh，改用 GitHub REST API 发布…' -ForegroundColor Yellow
        $token = $env:GH_TOKEN
        if ([string]::IsNullOrWhiteSpace($token)) { $token = $env:GITHUB_TOKEN }
        if ([string]::IsNullOrWhiteSpace($token)) {
            $cred = "protocol=https`nhost=github.com`n`n" | git credential fill 2>$null
            foreach ($line in $cred) { if ($line -like 'password=*') { $token = $line.Substring(9) } }
        }
        if ([string]::IsNullOrWhiteSpace($token)) {
            throw "没有可用的 GitHub 凭据：请设置 GH_TOKEN，或先 git push 让凭据管理器保存一次，或到 https://github.com/$Repo/releases/new 手动上传；tag=$tag"
        }
        $headers = @{
            Authorization          = 'token ' + $token
            Accept                 = 'application/vnd.github+json'
            'X-GitHub-Api-Version' = '2022-11-28'
            'User-Agent'           = 'MindMux-release'
        }
        $api = "https://api.github.com/repos/$Repo"
        $existing = $null
        try {
            $existing = Invoke-RestMethod -Uri "$api/releases/tags/$tag" -Headers $headers -TimeoutSec 30
        } catch {
            $existing = $null
        }
        if (-not $existing) {
            $payload = @{ tag_name = $tag; name = "MindMux $Version"; draft = $false; prerelease = [bool]$prerelease }
            if ($notes) { $payload.body = $notes } else { $payload.generate_release_notes = $true }
            $bodyJson = $payload | ConvertTo-Json -Depth 4
            $existing = Invoke-RestMethod -Uri "$api/releases" -Method Post -Headers $headers `
                -ContentType 'application/json; charset=utf-8' -Body ([System.Text.Encoding]::UTF8.GetBytes($bodyJson)) -TimeoutSec 60
            Write-Host "已创建 Release：$($existing.html_url)"
        } else {
            Write-Host "Release $tag 已存在，直接补传资产" -ForegroundColor Yellow
        }
        $uploadBase = ([string]$existing.upload_url) -replace '\{\?.*$', ''
        $assetNames = @($existing.assets | ForEach-Object { $_.name })
        foreach ($file in @($zip, $sumsPath)) {
            $fileName = Split-Path -Leaf $file
            if ($assetNames -contains $fileName) {
                Write-Host "  跳过已存在资产：$fileName" -ForegroundColor DarkGray
                continue
            }
            $uploadUrl = "{0}?name={1}" -f $uploadBase, [uri]::EscapeDataString($fileName)
            $bytes = [System.IO.File]::ReadAllBytes($file)
            Invoke-RestMethod -Uri $uploadUrl -Method Post -Headers $headers -ContentType 'application/octet-stream' -Body $bytes -TimeoutSec 600 | Out-Null
            Write-Host "  已上传：$fileName（$([math]::Round($bytes.Length / 1MB, 1)) MB）"
        }
        Write-Host "已发布：https://github.com/$Repo/releases/tag/$tag"
    }
} else {
    Write-Host '未加 -Publish，手动上传这两个资产（缺一不可）：'
    Write-Host "  $(Split-Path -Leaf $zip)"
    Write-Host "  SHA256SUMS"
    Write-Host "  tag: $tag   repo: $Repo$(if ($prerelease) { '   （预发布）' } else { '' })"
}
