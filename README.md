<p align="center">
  <img src="docs/assets/readme-banner.png" alt="MindMux — one workbench, several isolated instances of the same app" width="100%">
</p>

<h1 align="center">MindMux</h1>
<p align="center">Run several isolated instances of the same Windows desktop app side by side, from one workbench window.</p>
<p align="center"><a href="README.zh.md">中文</a></p>

<p align="center">
  <a href="https://v2.tauri.app/"><img src="https://img.shields.io/badge/Tauri-2-24C8DB?style=flat-square&logo=tauri&logoColor=white" alt="Tauri 2"></a>
  <a href="https://react.dev/"><img src="https://img.shields.io/badge/React-18-61DAFB?style=flat-square&logo=react&logoColor=black" alt="React 18"></a>
  <a href="https://www.typescriptlang.org/"><img src="https://img.shields.io/badge/TypeScript-5-3178C6?style=flat-square&logo=typescript&logoColor=white" alt="TypeScript"></a>
  <a href="https://tailwindcss.com/"><img src="https://img.shields.io/badge/Tailwind_CSS-3-06B6D4?style=flat-square&logo=tailwindcss&logoColor=white" alt="Tailwind CSS"></a>
  <a href="https://www.python.org/"><img src="https://img.shields.io/badge/Python-3.13-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python"></a>
  <a href="https://github.com/bloodarea/MindMux/blob/main/LICENSE"><img src="https://img.shields.io/github/license/bloodarea/MindMux?style=flat-square" alt="License"></a>
  <a href="https://github.com/bloodarea/MindMux/releases"><img src="https://img.shields.io/github/v/release/bloodarea/MindMux?include_prereleases&style=flat-square" alt="Latest release"></a>
</p>

## What Is This?

MindMux is a local Windows workbench that keeps several **isolated instances** of the same desktop application open at once. The first adapter targets the Microsoft Store build of ChatGPT (the Codex desktop app): every instance gets its own login, configuration, caches and window, while the original installation is neither copied nor patched.

It is built as a workbench plus adapters: the UI, the process control and the safety checks are generic, and a new application is added by writing an adapter under `adapters/` instead of touching the main interface.

MindMux is an unofficial local tool. It is not affiliated with, endorsed by, or sponsored by OpenAI. It does not modify the target application's installation files, does not read, copy or upload account tokens, does not sign in to any account, and does not send data over the network on its own.

## Problem

Desktop apps usually assume a single person and a single account: one data root, one single-instance lock, one login at a time. Signing into a second account therefore means logging out of the first, or hand-editing environment variables and shortcuts every time. Simply opening a second window does not help when both windows share the same credential store.

MindMux addresses this by redirecting every instance's data roots to its own profile directory, launching the unmodified application through the package identity, and verifying after launch that both the profile data and the Chromium data were actually written to the intended directory.

## Features

- **Multiple isolated instances per application**, each with its own login, configuration and cache; instances keep their data when closed and reopened.
- **Per-instance actions**: open or raise the window, open the data directory, rename (display name only), close the instance's process tree, delete to the Recycle Bin.
- **System default instance** is listed separately: it is never managed, renamed, closed or deleted, and MindMux does not touch its data directory.
- **Launch safety checks** instead of best-effort launching: the generated `launch.cmd` must match its expected content, both environment variables must be non-empty and inside the instance directory, and both data roots must receive fresh writes after launch. A failed check only terminates the process tree whose command line carries this instance's `--user-data-dir`.
- **Adapter interface** with the fixed actions `doctor / list / prepare / launch / stop / remove`, returning one line of JSON; a new adapter appears in the sidebar after a rescan or restart.
- **In-app self-update** through GitHub Releases: check, download, verify SHA-256, then replace `app/`, `bridge/` and `adapters/` after exit and restart, with automatic rollback if the new build does not come up.

![MindMux main window](docs/screenshots/main.png)

## How Isolation Works

The ChatGPT desktop app reads two independent data locations, and MindMux redirects both:

| Directory inside the profile | Purpose | Mechanism |
| --- | --- | --- |
| `codex-home/` | Login and credentials, configuration, sessions, local Codex state | `CODEX_HOME` |
| `electron/` | Chromium user data: cookies, cache, window state, single-instance lock | `CODEX_ELECTRON_USER_DATA_PATH` + `--user-data-dir` |

Profiles live under `%LOCALAPPDATA%\MindMux\profiles\<adapter>\<instance>\`. The installation path of the Store package is resolved with `Get-AppxPackage` on every launch, so application updates that move the version directory do not require code changes and no version whitelist is enforced.

## Quick Start

Requirements: Windows 10 or 11 x64, the Microsoft Store build of ChatGPT installed, the WebView2 runtime (included with Windows 11), and PowerShell 7 (`pwsh`) for the ChatGPT adapter.

1. Download `MindMux-<version>-Windows-x64.zip` from [Releases](https://github.com/bloodarea/MindMux/releases) and extract it anywhere.
2. Double-click `MindMux.exe` in the extracted folder. Keep the folder structure intact: the launcher needs `app\`, `bridge\`, `adapters\` and `version.json` next to it.
3. Click **Open** on an instance, or create a new one, then sign in to the account you want that instance to use inside its own window.

Building from source:

```powershell
npm install
pwsh -NoProfile -ExecutionPolicy Bypass -File build.ps1
python -m pytest tests -q
```

`build.ps1` builds the web assets, packages the Python bridge with PyInstaller (onedir), compiles the Tauri app and the launcher, and assembles `dist\MindMux\`. A successful run prints `BUILD_RESULT: OK` and the entry path `dist\MindMux\MindMux.exe`.

The interface is currently Chinese only.

## Documentation

- [Documentation index](docs/README.md)
- [Web frontend architecture and CC Switch reuse](docs/web-frontend.md)
- [Adapter backend contract](docs/backend-contract.md)
- [Update pipeline and release process](docs/update-pipeline.md)
- [Local tasks and logs](docs/tasks.md)
- [Compatibility assessment for other apps](docs/compatibility.md)
- [Versioning rules (SemVer)](SEMANTIC.md)

## Versioning and Self-Update

`VERSION` at the repository root is the single source of truth. `scripts/set-version.ps1` syncs `package.json`, `src-tauri/tauri.conf.json`, `src-tauri/Cargo.toml` and `src/version.py`, and `build.ps1` refuses to build when they disagree. Releases are tagged `v<version>` and ship `MindMux-<version>-Windows-x64.zip` together with `SHA256SUMS`.

`scripts/package-release.ps1` builds the archive and publishes it; with `-Publish` it creates the GitHub Release through `gh` when available, or through the GitHub REST API otherwise.

```powershell
pwsh -NoProfile -ExecutionPolicy Bypass -File scripts\package-release.ps1
pwsh -NoProfile -ExecutionPolicy Bypass -File scripts\package-release.ps1 -Publish -NotesFile docs\release-notes\v1.3.0.md
```

In the app, **Settings → Check for updates** queries GitHub Releases, downloads and verifies the package, and asks the launcher to replace the components on exit. An update never touches account data under `%LOCALAPPDATA%\MindMux\profiles`.

## Limitations

- Only the ChatGPT adapter is implemented. ZCode was assessed as feasible but is not implemented; Antigravity cannot currently be isolated because its login is stored under a fixed system credential name (see [compatibility assessment](docs/compatibility.md)).
- Isolation depends on undocumented environment variables of the ChatGPT desktop app. If a future version changes them, launch verification fails instead of silently sharing data.
- No real account sign-in is performed during automated tests, so "two different accounts stay signed in after a restart" is not machine-verified.
- The `auth.json` badge only reports whether a local credential file exists; it is not proof of a valid online session.
- HTTPS plus `SHA256SUMS` proves download integrity, not publisher authenticity. Release signing is not implemented yet.

## Credits and License

MIT licensed, see [LICENSE](LICENSE). The ChatGPT launcher approach and its safety checks were adapted from the MIT project `tandem-chatgpt-desktop` (Copyright (c) 2026 Jiahao Zhang). The interface reuses design tokens and base components from the MIT project [CC Switch](https://github.com/farion1231/cc-switch) (Copyright (c) 2025-2026 Jason Young). Full attributions are in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). ChatGPT, OpenAI and other product names belong to their respective owners.
