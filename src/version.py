# -*- coding: utf-8 -*-
"""MindMux 版本号（与根目录 VERSION / package.json / src-tauri 配置保持一致）。

发布时由 scripts/set-version.ps1 同步；scripts/package-release.ps1 会强制校验。
"""

VERSION = "1.2.0"
PRODUCT = "MindMux"
PLATFORM = "windows-x64"
DATA_VERSION = 1
UPDATE_FEED = "https://api.github.com/repos/bloodarea/MindMux/releases?per_page=10"
