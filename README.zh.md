<p align="center">
  <img src="docs/assets/readme-banner.png" alt="MindMux — 一个窗口管理工作中的多个隔离实例" width="100%">
</p>

<h1 align="center">MindMux</h1>
<p align="center">在一个工作台窗口里，同时运行同一个 Windows 桌面应用的多个隔离实例。</p>
<p align="center"><a href="README.md">English</a></p>

<p align="center">
  <a href="https://v2.tauri.app/"><img src="https://img.shields.io/badge/Tauri-2-24C8DB?style=flat-square&logo=tauri&logoColor=white" alt="Tauri 2"></a>
  <a href="https://react.dev/"><img src="https://img.shields.io/badge/React-18-61DAFB?style=flat-square&logo=react&logoColor=black" alt="React 18"></a>
  <a href="https://www.typescriptlang.org/"><img src="https://img.shields.io/badge/TypeScript-5-3178C6?style=flat-square&logo=typescript&logoColor=white" alt="TypeScript"></a>
  <a href="https://tailwindcss.com/"><img src="https://img.shields.io/badge/Tailwind_CSS-3-06B6D4?style=flat-square&logo=tailwindcss&logoColor=white" alt="Tailwind CSS"></a>
  <a href="https://www.python.org/"><img src="https://img.shields.io/badge/Python-3.13-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python"></a>
  <a href="https://github.com/bloodarea/MindMux/blob/main/LICENSE"><img src="https://img.shields.io/github/license/bloodarea/MindMux?style=flat-square" alt="许可证"></a>
  <a href="https://github.com/bloodarea/MindMux/releases"><img src="https://img.shields.io/github/v/release/bloodarea/MindMux?include_prereleases&style=flat-square" alt="最新版本"></a>
</p>

## 这是什么？

MindMux 是一个本机 Windows 工作台，用来同时打开同一个桌面应用的多个**互相隔离的实例**。首个适配器面向微软商店版的 ChatGPT（Codex 桌面版）：每个实例拥有自己的登录态、配置、缓存和窗口，既不复制也不修改原程序的安装文件。

它按“工作台 + 适配器”设计：界面、进程控制和安全校验是通用的，接入新应用只需在 `adapters/` 下写一个适配器，不必改动主界面。

MindMux 是非官方本地工具，不隶属于 OpenAI，也不代表其认可。它不修改目标应用的安装文件，不读取、复制或上传账号 token，不登录任何账号，也不会自行向外网发送数据。

## 解决的问题

桌面应用通常按“一个人、一个账号”设计：一份数据根、一把单实例锁、同时只允许一处登录。要登录第二个账号，往往得先退出第一个账号，或者每次手动改环境变量和快捷方式。而当两个窗口共享同一套凭据存储时，仅仅多开窗口也解决不了问题。

MindMux 的做法是把每个实例的两套数据根都重定向到自己的 profile 目录，通过包身份启动**未经修改**的原程序，并在启动后校验 profile 数据与 Chromium 数据确实写入了预期目录。

## 核心功能

- **同一应用的多个隔离实例**，各有独立登录态、配置与缓存；关闭后重新打开仍使用原来的数据目录。
- **每实例操作**：打开或唤起窗口、打开数据目录、重命名（只改显示名）、关闭该实例的进程树、删除到回收站。
- **系统默认实例单独列出**：它不参与管理，不能被重命名、关闭或删除，MindMux 也不会改动它的数据目录。
- **启动安全校验**而非“尽力而为”的启动：生成的 `launch.cmd` 必须精确匹配预期内容，两个环境变量必须非空且指向本实例目录，启动后两套数据根都必须有新鲜写入。校验失败时，只结束命令行携带本实例 `--user-data-dir` 的进程树。
- **适配器接口**，固定动作为 `doctor / list / prepare / launch / stop / remove`，返回一行 JSON；新增适配器在重新扫描或重启后出现在侧栏。
- **应用内自助升级**：经 GitHub Releases 检查更新、下载、校验 SHA-256，退出后由启动器替换 `app/`、`bridge/` 与 `adapters/` 并重启；新版本未能启动时自动回滚。

![MindMux 主界面](docs/screenshots/main.png)

## 隔离原理

ChatGPT 桌面版会读取两处独立的数据位置，MindMux 把两者都重定向：

| profile 内目录 | 作用 | 对应机制 |
| --- | --- | --- |
| `codex-home/` | 登录与凭据、配置、会话、本地 Codex 状态 | `CODEX_HOME` |
| `electron/` | Chromium 用户数据：Cookie、缓存、窗口状态、单实例锁 | `CODEX_ELECTRON_USER_DATA_PATH` + `--user-data-dir` |

profile 位于 `%LOCALAPPDATA%\MindMux\profiles\<adapter>\<instance>\`。商店包的安装路径每次启动都通过 `Get-AppxPackage` 重新解析，因此应用更新换了版本目录无需改代码，也不设版本白名单。

## 快速开始

环境要求：Windows 10/11 x64、已安装微软商店版 ChatGPT、WebView2 运行时（Windows 11 自带），以及供 ChatGPT 适配器使用的 PowerShell 7（`pwsh`）。

1. 从 [Releases](https://github.com/bloodarea/MindMux/releases) 下载 `MindMux-<version>-Windows-x64.zip`，解压到任意目录。
2. 双击解压目录里的 `MindMux.exe`。请保持目录结构完整：启动器需要同级的 `app\`、`bridge\`、`adapters\` 与 `version.json`。
3. 点击某个实例的**打开**，或新建一个实例，然后在它自己的窗口里登录你想让它使用的账号。

从源码构建：

```powershell
npm install
pwsh -NoProfile -ExecutionPolicy Bypass -File build.ps1
python -m pytest tests -q
```

`build.ps1` 会构建前端资源、用 PyInstaller 以 onedir 方式打包 Python 桥接、编译 Tauri 应用与启动器，并组装 `dist\MindMux\`。成功时输出 `BUILD_RESULT: OK` 与入口路径 `dist\MindMux\MindMux.exe`。

界面目前仅提供中文。

## 文档

- [公开文档索引](docs/README.md)
- [前端架构与 CC Switch 复用清单](docs/web-frontend.md)
- [适配器后台契约](docs/backend-contract.md)
- [升级管线与发布流程](docs/update-pipeline.md)
- [本地任务与日志](docs/tasks.md)
- [其它应用的兼容性评估](docs/compatibility.md)
- [版本号规则（SemVer）](SEMANTIC.md)

## 版本号与自助升级

仓库根目录的 `VERSION` 是唯一真源。`scripts/set-version.ps1` 负责同步 `package.json`、`src-tauri/tauri.conf.json`、`src-tauri/Cargo.toml` 与 `src/version.py`，版本不一致时 `build.ps1` 会拒绝构建。发布标签为 `v<version>`，资产同时包含 `MindMux-<version>-Windows-x64.zip` 与 `SHA256SUMS`。

`scripts/package-release.ps1` 负责构建并发布压缩包；加 `-Publish` 时，有 `gh` 就用 `gh` 创建 GitHub Release，否则走 GitHub REST API。

```powershell
pwsh -NoProfile -ExecutionPolicy Bypass -File scripts\package-release.ps1
pwsh -NoProfile -ExecutionPolicy Bypass -File scripts\package-release.ps1 -Publish -NotesFile docs\release-notes\v1.3.0.md
```

应用内入口是**设置 → 检查更新**：查询 GitHub Releases、下载并校验更新包，然后在退出时交给启动器替换组件。更新不会改动 `%LOCALAPPDATA%\MindMux\profiles` 下的账号数据。

## 已知限制

- 目前只实现了 ChatGPT 适配器。ZCode 经评估具备接入基础但尚未实现；Antigravity 因登录凭据存放在固定名称的系统凭据中，当前无法安全隔离（见[兼容性评估](docs/compatibility.md)）。
- 隔离依赖 ChatGPT 桌面版未公开的环境变量。若未来版本改变这些变量，启动校验会失败，而不是默默共享数据。
- 自动化测试不做真实账号登录，因此“两个不同账号在重启后仍各自保持登录”未被机器验证。
- `auth.json` 徽标只表示本地凭据文件是否存在，不能证明在线会话有效。
- HTTPS 加 `SHA256SUMS` 只能证明下载完整性，不能证明发布方真实性；发布签名尚未实现。

## 致谢与许可

采用 MIT 许可证，见 [LICENSE](LICENSE)。ChatGPT 适配器的启动思路与安全校验改编自 MIT 项目 `tandem-chatgpt-desktop`（Copyright (c) 2026 Jiahao Zhang）；界面复用了 MIT 项目 [CC Switch](https://github.com/farion1231/cc-switch)（Copyright (c) 2025-2026 Jason Young）的设计 token 与基础组件。完整声明见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。ChatGPT、OpenAI 等名称与商标归各自权利人所有。
