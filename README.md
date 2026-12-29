# MindMux

**一个窗口管理多个应用的多个隔离实例。** 首版内置 ChatGPT（OpenAI Codex 桌面商店版）适配器，其他应用通过 `adapters/` 插件接口接入。

![MindMux 主界面](docs/screenshots/main.png)

> 非官方本地工具，不隶属于 OpenAI，也不代表其认可。它不修改应用安装文件，不读取、复制或上传账号 token，不登录任何账号，也不发起网络请求。

---

## 现在就能用

- **桌面入口**：`桌面\AI软件\MindMux.lnk`（也可直接运行 [`dist/MindMux/MindMux.exe`](dist/MindMux/MindMux.exe)）。
- 已预建两个空白实例：**账号 1**、**账号 2**。
- 在本机交付时，**ChatGPT 主程序的原快捷方式完全不受影响**；你原来的账号继续用原快捷方式打开即可。
- 打开工具 → 点某个实例的 **打开**（或 **新建账号 → 创建并打开**）→ 弹出的 ChatGPT 窗口就是该实例的独立实例。
- **第一次使用某个实例时，在它自己的窗口里登录想让它使用的账号。** 关闭再打开同一实例，会继续使用该实例的本地数据；实测重开仍指向同一目录（详见 [`docs/verification-integration.md`](docs/verification-integration.md)）。

### 日常操作

- **打开 / 显示窗口**：启动该实例；已运行时再次点击会尝试唤起现有窗口。
- **打开目录**：打开该实例的本地数据目录。
- **更多 → 重命名**：只改显示名，不移动数据目录。
- **更多 → 关闭实例**：结束该实例的进程树（会强制关闭；不是退出整个工具）。
- **更多 → 删除**：先关闭，再确认。该实例的本地登录、缓存、配置会被移到回收站；服务器上的账号本身不受影响。
- **＋ 新建账号**：选择“创建并打开”或“仅创建”。每个新实例都从空的独立数据目录开始，不读取、不迁移默认账号数据。
- **检查环境**：重新检测应用安装情况与启动能力。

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

- 新增一个应用：复制 `adapters/_template/`，改 `adapter.json`，实现同一套后台动作：`doctor / list / prepare / launch / stop / remove`，返回一行 JSON。界面会自动出现新的应用标签，可用“重新扫描”或重启加载。
- 后台契约、错误码和安全要求见 [`docs/backend-contract.md`](docs/backend-contract.md)，示例模板见 [`adapters/_template/README.txt`](adapters/_template/README.txt)。
- 当前**只内置 ChatGPT**。本机已评估用户提到的两个应用，结论见 [`docs/compatibility.md`](docs/compatibility.md)：
  - **ZCode 4.2.1**：静态证据显示存在独立数据根环境变量、且登录凭据按凭据文件路径派生根名，具备接入基础；尚未实现/实测适配器，不能算已支持。
  - **Antigravity 2.43.1**：登录落在固定名称的系统凭据 `gemini:antigravity`，并且对话数据/配置位于共享的 `~\.gemini\antigravity`；仅换 userData 目录不能安全隔离账号，因此当前不宣称支持。

---

## 文件与目录

| 路径 | 说明 |
| --- | --- |
| [`dist/MindMux/MindMux.exe`](dist/MindMux/MindMux.exe) | 最终可执行入口（onedir，同目录必须有 `_internal/`、`adapters/`；构建产物不入 Git） |
| [`src/app.py`](src/app.py) | 通用多适配器 Tkinter 工作台 |
| [`src/adapter_model.py`](src/adapter_model.py) | 适配器发现、校验、每应用数据根解析 |
| [`src/ui_model.py`](src/ui_model.py) | 后台客户端、状态分类、实例元数据、错误映射 |
| [`adapters/chatgpt/launcher.ps1`](adapters/chatgpt/launcher.ps1) | ChatGPT 适配器后台（PowerShell 7，唯一维护源） |
| [`adapters/_template/`](adapters/_template/) | 新应用适配器模板与说明 |
| [`tests/test_ui_model.py`](tests/test_ui_model.py) | 110 项 Python 单元/集成测试 |
| [`tests/backend_smoke.ps1`](tests/backend_smoke.ps1) | 236 项真实 ChatGPT 双实例动态验收 |
| [`tests/integration_real_gui.py`](tests/integration_real_gui.py) | 真实界面回调 + 真实后台 + 真实 ChatGPT 的端到端验收 |
| [`src/ui_selftest.py`](src/ui_selftest.py)、[`src/exe_smoke.py`](src/exe_smoke.py) | 界面全流程自检驱动、冻结 exe 冒烟 |
| [`build.ps1`](build.ps1) | 一键构建到 `dist/MindMux/` |
| [`scripts/install-shortcut.ps1`](scripts/install-shortcut.ps1) | 创建桌面快捷方式 |
| [`docs/`](docs/) | 契约、验证记录、事故记录、兼容性评估、截图 |
| [`docs/incident.md`](docs/incident.md) | 测试事故透明记录（见下文） |

### 其他应用：适配器要满足什么

一个应用适合做“目录级多开”，至少要满足：每实例的数据根确实可被环境变量/参数重定向；登录凭据存在该目录或以该目录路径为命名空间，而不是固定全局项；单实例锁按数据目录隔离。只把窗口打开而登录凭据仍全局共享，**不算账号隔离**。

---

## 构建 / 测试 / 更新快捷方式

需要 Python 3.13、PyInstaller 6.x、Pillow（仅生成图标时用）；实际运行还需要 PowerShell 7 (`pwsh`)，因为 ChatGPT 适配器使用 `Invoke-CommandInDesktopPackage -PreventBreakaway`。

```powershell
cd F:\SourceCodeLibrary\Projects\MindMux
pwsh -NoProfile -ExecutionPolicy Bypass -File build.ps1
pwsh -NoProfile -ExecutionPolicy Bypass -File scripts\install-shortcut.ps1 -ShortcutDirectory "C:\Users\Administrator\Desktop\AI软件"

python -m pytest tests -q
pwsh -NoProfile -NonInteractive -ExecutionPolicy Bypass -File tests\backend_smoke.ps1 -VerifySeconds 50
python -X utf8 tests\integration_real_gui.py --json docs\verification-integration.json
python -X utf8 src\exe_smoke.py --shot docs\screenshots\selftest\20-frozen-exe-ondir.png
```

- 正式分发用 **onedir**：本机环境里 PyInstaller onefile 的最小 hello-world 也会在自解压时报 `Could not create temporary directory!`，onedir 正常。不要单独复制 exe，要连同 `_internal/` 和 `adapters/` 整个文件夹一起移动。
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

| 验证 | 结果 |
| --- | --- |
| `pytest tests -q` | **110 passed** |
| `tests/backend_smoke.ps1`（真实 ChatGPT，minimized） | **236/236 PASS**，两次连续通过；并行、精确停止、重开同目录持久、回收站删除、负向输入全部通过 |
| `tests/integration_real_gui.py`（真实 Tk mainloop 回调 + 真实后台） | **PASS**：新建 A/B 并打开 → 两实例同时运行、不同 PID → 关闭 A 后 B 继续运行 → A 重开同目录并保留全部旧文件 → 停止并删除两者；默认实例 PID 集合保持 `[1972]` |
| 冻结版 `dist/MindMux/MindMux.exe` + 真实适配器 + 真实运行中实例 | **PASS**；真实截图 [`docs/screenshots/main.png`](docs/screenshots/main.png)；退出码、窗口、实例状态记录在 [`docs/verification-frozen.json`](docs/verification-frozen.json) |

证据文件：[`docs/verification-integration.json`](docs/verification-integration.json)、[`docs/verification-frozen.json`](docs/verification-frozen.json)、[`docs/verification-ui.md`](docs/verification-ui.md)、[`docs/backend-contract.md`](docs/backend-contract.md)。

### 没有验证到的边界

- **没有替你登录任何真实账号**，因此“两个不同真实账号在某次重启后仍各自自动保持登录”这一点没有被机器验证；已验证的是：两个实例同时运行、分别写入自己的两套目录、不引用默认 `.codex` / `Roaming\Codex`、重开读取同一数据目录。请按上面的第一次登录流程在每个实例里登录自己的账号。
- 功能依赖 ChatGPT 未公开的环境变量钩子。当前版本 `26.1218.6710.0` 实测通过；未来版本若改变机制，会在启动校验处失败，而不是默默串用。
- 头像徽标只表示本地凭据文件是否存在，不代表在线有效登录。
- 未在其它 Windows 用户/系统缩放比例下测试；本机为 125% 缩放。

### 已知事故（已在过程中披露并修复）

在一次早期后台开发测试中，`launch.cmd` 拼接缺陷导致一个测试实例的 `CODEX_HOME` 为空，在约 20 秒内写入默认 `~/.codex` 的 22 个文件（未删文件，`auth.json` 未变，默认主实例全程存活）。随后修复了脚本、加入逐字符自检和双目录新鲜写入校验；最终版本的测试只使用隔离临时目录，并在 `tests/backend_smoke.ps1` 中断言测试进程绝不该引用默认路径。默认 `config.toml` 等被应用改写的 22 个文件无法按原字节回滚。完整清单、时间线与修复见 [`docs/incident.md`](docs/incident.md)。

---

## Credits / License

本项目采用 MIT License（见 [`LICENSE`](LICENSE)）。ChatGPT 适配器的启动思路与安全校验设计参考并改编自 MIT 开源项目 `tandem-chatgpt-desktop`（Copyright (c) 2026 Jiahao Zhang）；完整声明与其它参考项目见 [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md)。ChatGPT、OpenAI、Antigravity、ZCode 等名称与商标归各自权利人所有。
