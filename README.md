# MindMux

**一个窗口管理多个应用的多个隔离实例。** 首版内置 ChatGPT（OpenAI Codex 桌面商店版）适配器，其他应用通过 `adapters/` 插件接口接入。

![MindMux 主界面](docs/screenshots/main.png)

> 界面层（2026-12-29 起）：**Tauri 2 + React 18 + TypeScript + Vite 7 + Tailwind 3**，设计 token、基础组件、页头/侧栏/卡片与弹窗的样式和交互直接复用 CC Switch（MIT）的前端代码；后台仍是 Python 桥接 + PowerShell 适配器。架构与复用清单见 [`docs/web-frontend.md`](docs/web-frontend.md)。
>
> 品牌图标：作者设计的 **MindMux「折叠分面 · Split Prism」彩色渐变版**（窗口/任务栏图标、侧栏品牌标志、favicon）；母版、色板与留档的其它方案见 [`docs/brand/README.md`](docs/brand/README.md)。

> 非官方本地工具，不隶属于 OpenAI，也不代表其认可。它不修改应用安装文件，不读取、复制或上传账号 token，不登录任何账号，也不发起网络请求。

---

## 现在就能用

- **桌面入口**：`桌面\AI软件\MindMux.lnk`（也可直接运行 [`dist/MindMux/MindMux.exe`](dist/MindMux/MindMux.exe)）。
- 已预建两个空白实例：**账号 1**、**账号 2**。
- 在本机交付时，**ChatGPT 主程序的原快捷方式完全不受影响**；你原来的账号继续用原快捷方式打开即可。
- 打开工具 → 点某个实例的 **打开**（或 **新建账号 → 创建并打开**）→ 弹出的 ChatGPT 窗口就是该实例的独立实例。
- **第一次使用某个实例时，在它自己的窗口里登录想让它使用的账号。** 关闭再打开同一实例，会继续使用该实例的本地数据；实测重开仍指向同一目录（详见 [`docs/verification-integration.md`](docs/verification-integration.md)）。

### 日常操作

- **系统默认实例**：列表顶部用一条浅灰提示条显示你平时直接打开的那一个原版 ChatGPT（运行状态 + 「显示窗口 / 打开」）；它**不参与 MindMux 的隔离管理**，不能重命名、关闭或删除，MindMux 也不会改动它的数据目录。
- **打开 / 显示窗口**：启动该实例；已运行时再次点击会尝试唤起现有窗口。卡片左侧统一用账号 SVG 图标（UserRound），以各自配色的淡色底区分账号；右下角小圆点表示运行状态（绿=运行中，灰=未运行）；凭据状态在标题下方一行浅灰小字里。
- **打开目录**：打开该实例的本地数据目录。
- **更多 → 重命名**：只改显示名，不移动数据目录。
- **更多 → 关闭实例**：结束该实例的进程树（会强制关闭；不是退出整个工具）。
- **更多 → 删除**：先关闭，再确认。该实例的本地登录、缓存、配置会被移到回收站；服务器上的账号本身不受影响。
- **＋ 新建账号**：选择“创建并打开”或“仅创建”。每个新实例都从空的独立数据目录开始，不读取、不迁移默认账号数据。
- **设置 → 检查环境**：重新检测应用安装情况与启动能力；完成后右下角会弹出淡入淡出的结果 toast（成功 / 失败）。**设置** 里还保留当前应用的数据目录入口；低频的环境/目录操作都收在这里。
- **刷新**（侧栏底部）：重新扫描 `adapters/` 并刷新环境与实例列表（原「重新扫描」已合并进来）。

> 徽标“已有本地凭据 / 暂无本地凭据”只是根据本实例 `auth.json` 是否存在来判断，**不等于真实的在线登录状态**；实际登录状态以 ChatGPT 窗口为准。

---

## 为什么能互相隔离

ChatGPT 商店版是一个 Electron/MSIX 应用，内部同时使用两套数据：

| 实例内目录 | 作用 | 对应机制 |
| --- | --- | --- |
| `codex-home/` | 登录/凭据、配置、会话与本地 Codex 状态 | `CODEX_HOME` |
| `electron/` | Chromium 用户数据：Cookie、缓存、窗口状态、单实例锁 | `CODEX_ELECTRON_USER_DATA_PATH` + `--user-data-dir` |

每个实例启动时，这两套目录都指向自己的 profile 文件夹。后台通过微软商店应用的包身份运行 `cmd` 包装脚本设置环境变量，再启动**原版** `ChatGPT.exe`，不需要复制程序本体。

默认目录：

```
%LOCALAPPDATA%\MindMux\profiles\chatgpt\<acc-6位hex>\
  codex-home\
  electron\
  launch.cmd
  launcher.log
  profile.json
```

应用更新后安装路径会变化，所以每次启动都动态读取 `Get-AppxPackage OpenAI.Codex`，**没有版本白名单或版本限制**。如果未来版本真的改变了隔离机制，运行时校验会拒绝把未确认隔离的实例报告为成功，并且只清理该实例自己的进程。

---

## 安全护栏（不是功能限制）

- 启动前写出的 `launch.cmd` 必须精确匹配 4 行内容；两个环境变量必须非空并指向本实例目录，否则**不触发启动**。
- 启动成功必须同时满足：精确匹配本实例 `--user-data-dir` 的主进程存在，**并且** `codex-home/` 与 `electron/` **各自**都有启动后的新鲜写入。少一个都不算成功。
- 校验失败时，只结束命令行为本实例精确 `--user-data-dir="…"` 的进程树；不会按 `ChatGPT.exe` 名字乱杀，不会碰默认实例。
- 删除前要求实例未运行；删除走回收站，不直接永久销毁。
- 拒绝含非 ASCII 字符的数据根目录（cmd 包装脚本无法可靠传递，这是技术边界，不是产品限制）。
- `config.toml` 新建时写入 `cli_auth_credentials_store = "file"`，让凭据保存在本 profile 内，而不是共享的系统凭据存储。

---

## 多应用扩展口

这个工具按“工作台 + 适配器”设计，新增应用**不需要改主界面代码**：

```
adapters/
  chatgpt/
    adapter.json       # 应用名、图标色、项称呼、后台脚本
    launcher.ps1       # 实现通用后台契约
  _template/
    adapter.json       # 以 _ 开头的目录会被忽略，作为模板
    README.txt
```

- 新增一个应用：复制 `adapters/_template/`，改 `adapter.json`，实现同一套后台动作：`doctor / list / prepare / launch / stop / remove`，返回一行 JSON。界面会自动在侧栏出现新的应用条目，可用“重新扫描”或重启加载。
- 后台契约、错误码和安全要求见 [`docs/backend-contract.md`](docs/backend-contract.md)，示例模板见 [`adapters/_template/README.txt`](adapters/_template/README.txt)。
- 当前**只内置 ChatGPT**。本机已评估用户提到的两个应用，结论见 [`docs/compatibility.md`](docs/compatibility.md)：
  - **ZCode 4.2.1**：静态证据显示存在独立数据根环境变量、且登录凭据按凭据文件路径派生根名，具备接入基础；尚未实现/实测适配器，不能算已支持。
  - **Antigravity 2.43.1**：登录落在固定名称的系统凭据 `gemini:antigravity`，并且对话数据/配置位于共享的 `~\.gemini\antigravity`；仅换 userData 目录不能安全隔离账号，因此当前不宣称支持。

---

## 文件与目录

| 路径 | 说明 |
| --- | --- |
| [`dist/MindMux/MindMux.exe`](dist/MindMux/MindMux.exe) | 最终可执行入口（Tauri 外壳；同目录必须有 `bridge/mindmux-bridge.exe`（含 `_internal/`）与 `adapters/`；构建产物不入 Git） |
| [`web/`](web/) | React 前端（`src/` 组件与页面、`index.css` 设计 token、`vite.config.ts`） |
| [`src-tauri/`](src-tauri/) | Tauri 2 外壳（Rust：拉起桥接服务 + `api_request` 转发；`tauri.conf.json`、窗口权限、图标） |
| [`src/web_bridge.py`](src/web_bridge.py) | 本机 HTTP 桥接服务（Flask，复用 `ui_model` / `adapter_model`，供前端经 IPC 调用） |
| [`src/app.py`](src/app.py) | 旧版 Tkinter 工作台（仅保留给历史测试，不再进入分发包） |
| [`src/adapter_model.py`](src/adapter_model.py) | 适配器发现、校验、每应用数据根解析 |
| [`src/ui_model.py`](src/ui_model.py) | 后台客户端、状态分类、实例元数据、错误映射 |
| [`adapters/chatgpt/launcher.ps1`](adapters/chatgpt/launcher.ps1) | ChatGPT 适配器后台（PowerShell 7，唯一维护源） |
| [`adapters/_template/`](adapters/_template/) | 新应用适配器模板与说明 |
| [`tests/test_ui_model.py`](tests/test_ui_model.py) | 110 项 Python 单元/集成测试 |
| [`tests/test_web_bridge.py`](tests/test_web_bridge.py) | 7 项桥接 API 测试（mock 后台，覆盖新建→打开→重命名→关闭→删除与回滚） |
| [`tests/backend_smoke.ps1`](tests/backend_smoke.ps1) | 236 项真实 ChatGPT 双实例动态验收 |
| [`tests/integration_real_gui.py`](tests/integration_real_gui.py) | 旧 Tk 界面的真实界面回调 + 真实后台端到端验收（历史） |
| [`src/ui_selftest.py`](src/ui_selftest.py)、[`src/exe_smoke.py`](src/exe_smoke.py) | 旧 Tk 界面全流程自检驱动、冻结 exe 冒烟（历史） |
| [`build.ps1`](build.ps1) | 一键构建到 `dist/MindMux/` |
| [`scripts/install-shortcut.ps1`](scripts/install-shortcut.ps1) | 创建桌面快捷方式 |
| [`docs/`](docs/) | 契约、验证记录、事故记录、兼容性评估、截图 |
| [`docs/web-frontend.md`](docs/web-frontend.md) | 新前端架构、CC Switch 复用清单、桥接 API、开发与验证 |
| [`docs/brand/README.md`](docs/brand/README.md) | Split Prism 品牌视觉：彩色渐变版母版、图标资产清单、色板与备用方案（含设计稿） |
| [`docs/incident.md`](docs/incident.md) | 测试事故透明记录（见下文） |

### 其他应用：适配器要满足什么

一个应用适合做“目录级多开”，至少要满足：每实例的数据根确实可被环境变量/参数重定向；登录凭据存在该目录或以该目录路径为命名空间，而不是固定全局项；单实例锁按数据目录隔离。只把窗口打开而登录凭据仍全局共享，**不算账号隔离**。

---

## 构建 / 测试 / 更新快捷方式

构建需要：Node.js 20+（npm）、Rust 1.85+（Tauri 2，MSVC Build Tools）、Python 3.13（Flask、PyInstaller 6.x、Pillow）。运行时需要 PowerShell 7 (`pwsh`)，因为 ChatGPT 适配器使用 `Invoke-CommandInDesktopPackage -PreventBreakaway`；Windows 上的 WebView2 Runtime 由系统提供。

```powershell
cd F:\SourceCodeLibrary\Projects\MindMux
pwsh -NoProfile -ExecutionPolicy Bypass -File build.ps1
pwsh -NoProfile -ExecutionPolicy Bypass -File scripts\install-shortcut.ps1 -ShortcutDirectory "C:\Users\Administrator\Desktop\AI软件"

python -m pytest tests -q
python -m pytest tests\test_web_bridge.py -q
pwsh -NoProfile -NonInteractive -ExecutionPolicy Bypass -File tests\backend_smoke.ps1 -VerifySeconds 50

# 开发模式
npm install
npm run dev                 # Tauri dev：Vite + Rust，Rust 用 python 拉起 src\web_bridge.py
# 或仅在浏览器调前端：python src\web_bridge.py --port 17890 + npm run dev:web
```

- `build.ps1` 顺序：`npm run build:web` → PyInstaller 打包桥接 exe（onedir）→ Tauri release 编译 → 组装便携目录。**不要单独复制 exe**，要连同 `bridge/` 和 `adapters/` 整个文件夹一起移动。
- 本机环境里 PyInstaller onefile 的自解压会被拦截，所以桥接服务也用 onedir；Tauri 的 exe 本身把前端静态资源内嵌在二进制里。
- 测试会启动最小化的真实 ChatGPT 测试实例，然后精确停止并将测试 profile 移入回收站；测试不会登录账号，也不会操作你的默认 ChatGPT 进程。结束后的测试目录会删除；回收站里会留下由测试名称标识的空壳/profile（可手动清空回收站）。
- 桌面快捷方式脚本默认创建在桌面根目录，`-ShortcutDirectory` 可指定任意快捷方式目录。

### 在其它盘保存 profile（可选）

默认 profile 在 C 盘。如果 C 盘空间紧张，可以在启动工具前设置环境变量 `MINDMUX_ROOT` 指向一个**纯 ASCII** 的文件夹：

```powershell
setx MINDMUX_ROOT "F:\MindMuxData"
```

之后重新打开工具，ChatGPT 的数据根就是 `F:\MindMuxData\chatgpt`。已存在的旧 profile 不会自动迁移；若要迁移，请先关闭所有测试/使用中的实例，再自行移动并保持目录结构不变。

> **本机交付时的磁盘状态**：C 盘约剩 4.5 GB；两个预建实例中“账号 1”约 74 MB，实例增长和回收站里的测试 profile 都会继续占用 C 盘。集成阶段曾因 C 盘写满导致 `codex-home` 未完成初始化，后台按设计判为 `profile_data_not_isolated` 并只回滚了该测试实例。长期增加账号前建议留意磁盘余量，或使用上面的 `MINDMUX_ROOT` 放到空间充足的盘。

---

## 验证结果（2026-12-29）

### 新前端（Tauri + React）

| 验证 | 结果 |
| --- | --- |
| `npm run build:web` | **通过**：`tsc --noEmit` + `vite build`，1824 modules |
| `pytest tests\test_web_bridge.py -q` | **8 passed**：适配器扫描、doctor（含 hooks 诊断/未安装/后台失败）、新建并打开、仅创建、重命名、打开、关闭、删除、失败回滚、目录校验、默认实例打开 |
| 真实 `dist\MindMux\MindMux.exe`（Tauri release + 打包桥接） | **通过**：窗口正常渲染真实适配器/实例；最大化（视口 1000×650 → 1920×1032）与关闭按钮经 WebView2 CDP 真实鼠标事件验证；关闭后应用与桥接子进程均退出 |
| 系统默认实例 + ChatGPT 图标 | `launcher.ps1 -Action list` 在真实环境识别到运行中的默认实例（PID 1972）；界面在侧栏当前应用项与页头显示 OpenAI 图标（卡片改用统一的账号 SVG 图标（淡色底区分账号）），列表顶部显示「系统默认实例」浅灰提示条（运行中 + 显示窗口）；`-Action default` 返回 `{"ok":true,"status":"launched","aumid":"OpenAI.Codex_2p2nqsd0c76g0!App"}` |
| 浏览器（Vite + mock 后端）交互走查 | 新建/新建并打开/重命名（含空名错误）/侧栏收起展开/切换适配器/空状态/`⋯` 菜单 通过；截图 [`docs/screenshots/main.png`](docs/screenshots/main.png) |
| **真实 ChatGPT 多开自查**（打包桥接 exe + 真实 launcher） | **PASS**：经 `/api` 创建并同时打开「自查多开 A」「自查多开 B」→ 与默认实例 PID 1972 三者并存（42132 / 53316 / 1972），各自 `--user-data-dir` 指向独立 electron 目录且两套数据目录都有新鲜写入；只关闭 A 时 B 与默认实例继续运行；随后关闭并删除 A/B（移到回收站），最终受管账号仍只有「账号 1/账号 2」、默认实例 PID 不变、无临时目录残留。证据：[`docs/verification-multiopen.json`](docs/verification-multiopen.json) |

详细记录见 [`docs/web-frontend.md`](docs/web-frontend.md)。

### 历史记录（旧 Tkinter 界面阶段，后台逻辑仍然有效）

| 验证 | 结果 |
| --- | --- |
| `pytest tests -q` | **110 passed** |
| `tests/backend_smoke.ps1`（真实 ChatGPT，minimized） | **236/236 PASS**，两次连续通过；并行、精确停止、重开同目录持久、回收站删除、负向输入全部通过 |
| `tests/integration_real_gui.py`（真实 Tk mainloop 回调 + 真实后台） | **PASS**：新建 A/B 并打开 → 两实例同时运行、不同 PID → 关闭 A 后 B 继续运行 → A 重开同目录并保留全部旧文件 → 停止并删除两者；默认实例 PID 集合保持 `[1972]` |
| 旧冻结版 `MindMux.exe`（PyInstaller + Tkinter） + 真实适配器 + 真实运行中实例 | **PASS**（当时）；退出码、窗口、实例状态记录在 [`docs/verification-frozen.json`](docs/verification-frozen.json)（该界面已被 Tauri 前端取代） |

证据文件：[`docs/verification-integration.json`](docs/verification-integration.json)、[`docs/verification-frozen.json`](docs/verification-frozen.json)、[`docs/verification-ui.md`](docs/verification-ui.md)、[`docs/backend-contract.md`](docs/backend-contract.md)、[`docs/verification-multiopen.json`](docs/verification-multiopen.json)。

### 没有验证到的边界

- **没有替你登录任何真实账号**，因此“两个不同真实账号在某次重启后仍各自自动保持登录”这一点没有被机器验证；已验证的是：两个实例同时运行、分别写入自己的两套目录、不引用默认 `.codex` / `Roaming\Codex`、重开读取同一数据目录。请按上面的第一次登录流程在每个实例里登录自己的账号。
- 功能依赖 ChatGPT 未公开的环境变量钩子。当前版本 `26.1218.6710.0` 实测通过；未来版本若改变机制，会在启动校验处失败，而不是默默串用。
- 头像徽标只表示本地凭据文件是否存在，不代表在线有效登录。
- 未在其它 Windows 用户/系统缩放比例下测试；本机为 125% 缩放。

### 已知事故（已在过程中披露并修复）

在一次早期后台开发测试中，`launch.cmd` 拼接缺陷导致一个测试实例的 `CODEX_HOME` 为空，在约 20 秒内写入默认 `~/.codex` 的 22 个文件（未删文件，`auth.json` 未变，默认主实例全程存活）。随后修复了脚本、加入逐字符自检和双目录新鲜写入校验；最终版本的测试只使用隔离临时目录，并在 `tests/backend_smoke.ps1` 中断言测试进程绝不该引用默认路径。默认 `config.toml` 等被应用改写的 22 个文件无法按原字节回滚。完整清单、时间线与修复见 [`docs/incident.md`](docs/incident.md)。

---

## Credits / License

本项目采用 MIT License（见 [`LICENSE`](LICENSE)）。ChatGPT 适配器的启动思路与安全校验设计参考并改编自 MIT 开源项目 `tandem-chatgpt-desktop`（Copyright (c) 2026 Jiahao Zhang）；界面层直接复用了 MIT 开源项目 **CC Switch**（Copyright (c) 2025-2026 Jason Young）的设计 token、基础 UI 组件与页头/侧栏/卡片样式代码；完整声明与其它参考项目见 [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md)。ChatGPT、OpenAI、Antigravity、ZCode 等名称与商标归各自权利人所有。

## 版本号规则与自助升级（v1.2.0 起）

- **版本号**：遵循 [`SEMANTIC.md`](SEMANTIC.md)（SemVer 2.0.0）。根目录 [`VERSION`](VERSION) 是唯一真源；`scripts/set-version.ps1 -Version X.Y.Z` 同步 `package.json`、`src-tauri/tauri.conf.json`、`src-tauri/Cargo.toml`、`src/version.py`，`build.ps1` 强制校验一致。
- **启动器架构**（参考 TermDeck）：`dist\MindMux\MindMux.exe` 是**薄启动器**，界面程序在 `app\MindMuxApp.exe`，桥接在 `bridge\`，适配器在 `adapters\`，安装契约是 `version.json`；升级只替换 `app/`、`bridge/`、`adapters/`、`version.json`，启动器自身与用户数据不动。
- **发布**：`pwsh -File scripts\package-release.ps1` 生成 `dist\MindMux-<version>-Windows-x64.zip` 与 `dist\SHA256SUMS`；加 `-Publish` 用 `gh release create v<version>` 上传到 `bloodarea/MindMux`（预发布自动 `--prerelease`）。
- **应用内升级**：`设置 → 检查更新` → 检查 GitHub Releases → 下载 zip + SHA256SUMS → 校验 SHA256 → 安全解压并校验 `version.json` → 「重启并更新」后退出，由 `MindMux.exe` 启动器替换并重启新版本；新版本若 20 秒内未报告目标版本则回滚到 `.prev` 并重启旧版本，错误记录在 `updates\last-error.json`。只支持通过启动器运行的分发版本；用户数据目录 `%LOCALAPPDATA%\MindMux\profiles` 不参与更新。
- **真实性边界**：HTTPS + SHA256SUMS 只能证明完整性，不能防止发布方或同源资产被篡改；签名（minisign/cosign）与内置公钥尚未实现。完整流程、安全边界与状态字段见 [`docs/update-pipeline.md`](docs/update-pipeline.md)。
