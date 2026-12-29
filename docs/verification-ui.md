# MindMux —— 图形界面 / 适配器 / 打包 验证记录（BUILD-UI）

> **历史文档（2026-12-29 更新）**：本文记录的是旧 **Tkinter** 界面的自检与截图；产品界面现已迁移为 **Tauri 2 + React + TypeScript + Tailwind**（后台仍为 Python 桥接 + launcher.ps1），新前端的架构、测试与验证见 [`web-frontend.md`](web-frontend.md)。文中 Tk 界面截图路径已不再随仓库提供。

日期：2026-12-29　执行者：executor-4（BUILD-UI 工作包）

> **集成迁移说明（最终状态优先）**：项目已迁入 `F:\SourceCodeLibrary\Projects\MindMux`。最终构建只写 `dist\MindMux\`（`MindMux.exe` + `_internal\` + `adapters\`），不再向项目根复制 exe / `_internal`，根 `launcher.ps1` 重复副本已移除，后台唯一维护源是 `adapters\chatgpt\launcher.ps1`；自检截图迁到 `docs\screenshots\selftest\`。下文是 BUILD-UI 工作包的原始记录（保留审计）；其中“未验证”的真实 ChatGPT 后端集成、冻结版真实适配器展示已由队长在迁移后补验，见 `verification-integration.json`、`verification-frozen.json`、`docs\screenshots\main.png` 及 `README.md`。

> 本文只记录**实际跑过**的验证及结果。未验证项单独列在最后。
> 所有 GUI 自检都使用 ASCII 临时根 + mock 后台；**没有登录任何账号，没有读写真实 ChatGPT 数据根，没有触碰用户默认 ChatGPT 进程**。

## 1. 交付形态与真实可运行入口

最终分发形态为 **PyInstaller `--onedir`**（本机火绒环境会拦截 `--onefile` 的临时解压，见 §5）：

| 路径（相对 `MindMux\`） | 说明 |
| --- | --- |
| `dist\MindMux\MindMux.exe` + `_internal\` + `adapters\` | 完整分发目录（自包含，可整体拷走） |
| 桌面快捷方式 `MindMux.lnk`（由 `scripts\install-shortcut.ps1` 创建） | **实际双击入口**；指向 `dist\MindMux\MindMux.exe` |
| `adapters\chatgpt\adapter.json` + `launcher.ps1` | 内置 ChatGPT 适配器；`launcher.ps1` 是唯一维护源 |
| `adapters\_template\adapter.json` + `README.txt` | 接入新应用的示例模板（以 `_` 开头，程序会忽略） |

- 构建命令：`pwsh -NoProfile -ExecutionPolicy Bypass -File build.ps1`
- 最终 `dist\MindMux\MindMux.exe`：1,890,888 字节，SHA256 `9835CE75DC7BD90448C829EE11D01C4267DB9DD5F3DFC3D733C5DC3E2F224BA7`；`_internal\` 约 22.93 MB。
- `adapters\chatgpt\launcher.ps1` SHA256 `0EBC95E3502D9EEFBC5BD3366F64B0F8C7FD8EF8FFFF4A444E0B60FD1B5F25C8`（唯一维护源）。
- 运行注意：`MindMux.exe` 必须与 `_internal\`、`adapters\` 位于同一目录；不要单独复制 exe。真实运行从 exe 同级的 `adapters\chatgpt\launcher.ps1` 加载适配器（构建时由 build.ps1 复制进分发包）。

## 2. 本轮（多适配器工作台）新增 / 修改文件

| 文件 | 说明 |
| --- | --- |
| `src/adapter_model.py`（新） | 适配器扫描/校验（schema=1、id 正则且与目录名一致、name/backend 非空、backend 必须位于适配器目录内且存在；忽略 `_` 目录；按 (order,name,id) 排序）；`MINDMUX_ADAPTERS_DIR` / frozen exe 同级 `adapters` / 项目根 `adapters` 解析；每适配器 root 解析（`MINDMUX_ROOT\<id>` / 默认 `%LOCALAPPDATA%\MindMux\profiles\<id>`）；`MINDMUX_TEST_MINIMIZE`；`已加载 N 个应用适配器` 文案 |
| `src/ui_model.py` | 标题/副标题改“MindMux / 多应用 · 多实例 · 各自独立的数据与登录状态”；`classify_doctor(..., app_name=)` 胶囊改为“<应用名> 已安装 · vX”/“未检测到 <应用名>”；`BackendClient(adapter=...)` 模式（`-Root`=适配器专属目录、`-File`=适配器内 backend），保留旧构造（`adapter=None`）兼容测试；`launch_success_message` / `delete_warning_text` 使用 `itemNoun`；`friendly_error/format_error_for_user` 支持 app_name |
| `src/app.py`（重写为多适配器工作台） | 头部（MindMux / 副标题 / “非官方本地工具” / 应用状态胶囊 / 检查环境）；**应用切换区**（适配器 chips + 「重新扫描 / 接入新应用 / 适配器目录」；只有一个适配器也不隐藏）；每适配器独立 `AdapterSession`（client / doctor / list 缓存 / flash / 进行中操作），切换即刷新该应用的 doctor+list 并保留各自缓存；轮询 2.5s 只轮询当前适配器；空状态、新建按钮、默认名、对话框提示、footer 数据目录等文案读 adapter 字段（name/subtitle/itemNoun）；footer 另显示“已加载 N 个应用适配器”；无适配器时给出可操作的“未找到可用的应用适配器”空态 + 加载失败原因 |
| `adapters\chatgpt\adapter.json`（新） | 内置 ChatGPT 清单：`{schema:1,id:'chatgpt',name:'ChatGPT',subtitle:'OpenAI Codex 桌面应用',backend:'launcher.ps1',accent:'#0F9D76',itemNoun:'账号',order:10}` |
| `adapters\chatgpt\launcher.ps1`（最终唯一维护源） | 来自后台工作包并已通过 236 项动态 smoke；根 `launcher.ps1` 重复副本已移除 |
| `adapters\_template\`（新） | 接入新应用示例（`adapter.json` + README：字段/后台契约） |
| `build.ps1`（最终版） | `--onedir --windowed` 构建到 `dist\MindMux\`；把 `adapters\` 放进分发目录；中间产物写到 `build\`，**不再复制 exe/_internal 到项目根**；报告大小/SHA256/入口路径；adapter 自检 |
| `src/ui_selftest.py`（开发用） | GUI 自检驱动 + 有状态 mock `launcher.ps1`（按 BACKEND CONTRACT）+ 临时 `adapters\`（chatgpt、演示应用 mockapp、`_template`、schema 非法 `broken`、backend 越界 `escape`、无 manifest 的 `orphan`）|
| `src/exe_smoke.py`（开发用） | 冻结 exe 冒烟：临时 mock 适配器/临时 profiles 根 → 启动 `dist\MindMux\MindMux.exe` → 找窗口（标题=MindMux）→ 用 `ImageGrab.grab(window=hwnd)` 截窗口 → 结束本次进程 → 清理临时目录 |
| `src/make_icon.py`、`src/assets\icon.*` | 图标生成（Pillow，仅生成期使用）：两个重叠对话窗 + 加号，256px `.ico/.png` |
| `tests\test_ui_model.py` | 保留原 UI 逻辑测试并新增适配器测试（见 §3） |
| `docs\screenshots\selftest\*.png` | 自检截图（见 §4） |
| 构建产物（git 忽略） | `dist\MindMux\`（最终分发目录）、`build\`（PyInstaller 中间产物） |

> 说明：`docs\backend-contract.md`、`docs\incident.md`、`tests\backend_smoke.ps1`、后台 `launcher.ps1` 属于其它工作包；集成迁移、桌面快捷方式、最终 README/LICENSE/Git 由队长完成。

## 3. 测试结果（实际执行）

环境：Windows，Python 3.13.7，Tk 8.6，Pillow 13.0.0，PyInstaller 6.22.1，pwsh 7（`C:\Program Files\PowerShell\7\pwsh.EXE`）。

| # | 命令（在 `MindMux\` 下） | 结果 |
| --- | --- | --- |
| 1 | `python -m pytest tests -q`（`PYTHONUTF8=1`） | **PASS — 110 passed in 10.26s**（MindMux 更名后；旧名兼容用例已移除） |
| 2 | `python -m unittest discover -s tests -p "test_ui_model.py"` | **PASS — Ran 110 tests … OK** |
| 3 | `python -X utf8 src\ui_selftest.py --scenario shots --out docs\screenshots\selftest` | **PASS**（实现阶段；16 张截图） |
| 4 | `python -X utf8 src\ui_selftest.py --scenario flow --out docs\screenshots\selftest` | **PASS**（实现阶段；7 张截图） |
| 5 | `pwsh -NoProfile -ExecutionPolicy Bypass -File build.ps1` | **PASS（迁移后）** — `BUILD_RESULT: OK (适配器 1 个; 警告 0 条)`；入口 `…\MindMux\dist\MindMux\MindMux.exe` |
| 6 | `python -X utf8 src\exe_smoke.py --shot docs\screenshots\selftest\20-frozen-exe-ondir.png` | **PASS（实现阶段）** — `EXE_SMOKE_RESULT: PASS`，窗口标题 `MindMux`，`capture_mode=window`，980×690 |

### 3.1 `tests\test_ui_model.py` 覆盖（110 项）

- 实例 id：`acc-<6 hex>` 生成/校验、冲突重试、耗尽报错、非法 token、`collect_existing_ids`。
- 显示名：去首尾空白/折叠空白、空值报错、>40 字报错、`next_label(prefix=itemNoun)`。
- `profile.json`：原子写/读、损坏回退、重命名只改 label（保留 created）、缺目录报错、非法 id 拒绝、删除 meta。
- 受管实例过滤：只保留「合法 ASCII id + 存在 profile.json」的目录；不收养孤儿目录；重复/非法名字剔除；排序（created,id）；卡片模型（首字母、颜色循环稳定、状态/按钮文案）；**凭据文案为“已有本地凭据 / 暂无本地凭据”**。
- doctor 分类（最终契约）：`supportedVersion=false` **不阻断也不提示**；`isolationHooksFound=false` 仅 info 诊断不阻断；`rootAscii=false` 阻断；`inPackageLaunchAvailable=false` 只阻断打开；`packageInstalled=false` 禁用新建/打开；warnings 透传；自定义 `app_name` 胶囊“演示应用 已安装 · v…/未检测到 演示应用”。
- 错误码 → 中文：`package_not_installed / profile_not_found / profile_running / profile_data_not_isolated / profile_not_isolated(兼容) / unsupported_path / unsupported_version / invalid_name / launch_failed / empty` 等；`profile_data_not_isolated` 文案含“未检测到独立数据写入，为保护主账号已中止该实例……请先运行环境检查”；`unsupported_version` 为“本次启动失败…重试；这不是永久限制”（非永久限制文案）。
- 输出解析：日志前缀 + 最后一行 JSON、BOM、整段 JSON 回退、空输出 `empty`、非法 `invalid_response`。
- `BackendClient`（mock `subprocess.run`）：命令形状（`-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File … -Action … -Root …`）、`-Name`、`-VerifySeconds 50` 仅 launch、**`-Minimized` 仅在 `MINDMUX_TEST_MINIMIZE=1` 时附加且仅 launch**、超时 launch=75s 其它=30s、`CREATE_NO_WINDOW`、失败 JSON → `BackendError(code,message,action)`、超时/缺 pwsh/缺 backend 错误码、UTF-8 中文解码。
- 路径发现：适配器 root（`MINDMUX_ROOT\<id>` / 默认 `%LOCALAPPDATA%\MindMux\profiles\<id>`）、`adapters_dir`（env / frozen exe 同级 / 项目根）、PowerShell 回退、`resource_path`（`sys._MEIPASS`）。
- 适配器模型：**加载真实 `adapters\chatgpt`**（name/subtitle/backend 存在/accent/itemNoun/order=10）；临时适配器排序 (order,name)；忽略 `_template`/无 manifest 目录；非法 manifest（坏 JSON、schema≠1/字符串/布尔、非法 id、id≠目录名、name/backend 空、backend 不存在、`../` 越界、绝对路径）逐个报错并跳过；可选字段缺省值；BOM 容忍；`resolve_adapter_root` 优先级；`minimize_flag`；`adapters_summary`。
- `BackendClient(adapter=...)`：root/backend 取自适配器、命令 `-File`/`-Root` 对应；**真实 mock 后台集成**：适配器扫描 → doctor/list/prepare/launch → 日志验证 `-Root=<MINDMUX_ROOT>\<id>`、`-VerifySeconds 50`、`-Minimized`（以及未设测试变量时无 `-Minimized`）。
- `app.MindMuxApp._rollback_created`：删除本工具写入的 `profile.json` 并调用 backend `remove`；backend 抛错被吞；无 session 为空操作。

### 3.2 GUI 自检 `shots`（真实 Tkinter 窗口，mock 适配器 + ASCII 临时根）

临时 `adapters\` 同时放入：`chatgpt`（用真实 `adapters\chatgpt\adapter.json` 字段，backend 指向 mock 脚本）、`mockapp`（演示应用，`itemNoun=角色`，accent 紫）、`_template`（应忽略）、`broken`（schema=2）、`escape`（backend `../` 越界）、`orphan`（无 manifest）。断言：只加载 `[chatgpt, mockapp]` 且顺序正确；`broken`/`escape` 进错误并在通知区提示；`_template` 被忽略；两个 chip 都渲染、chatgpt 默认选中。之后依次：空状态 → 新建对话框 → 写入 3 个带 `profile.json` 的实例并刷新（列表）→ 重命名对话框 → 运行中删除被拦截 → 删除确认 → 关闭确认 → `isolationHooksFound=false`（可打开，仅 info 诊断）→ `supportedVersion=false`（胶囊仍“ChatGPT 已安装 · v26.1218.6710.0”，按钮可用，无“版本未验证”文案）→ 未安装（新建/打开禁用）→ 后台失败（列表错误态 + 重试/检查环境）→ launch 错误对话框（`profile_data_not_isolated`）→ **切到 mockapp**（独立空列表、chip 选中切换、新建按钮“＋ 新建角色”、footer 数据目录 `…\profiles\mockapp`、`已加载 2 个应用适配器`）→ 切回 chatgpt（缓存 3 个实例仍在）→ 最小尺寸 860×590 → 1240×820 宽窗（无滚动条）。

### 3.3 GUI 自检 `flow`（程序化走通完整业务流）

chatgpt：新建对话框默认名“账号 1” → 输入“工作账号” → 创建并打开：校验 `prepare` 1 次、`launch` 1 次（mock 日志：`-Root=<MINDMUX_ROOT>\chatgpt`、`-VerifySeconds 50`、`-Minimized` 于 argv 末尾）、`root/<id>/profile.json` 含 `label=工作账号` 与 `created`、卡片 running、flash 精确等于“已打开「工作账号」。首次使用请在新窗口内登录对应账号，登录数据会保存在此实例。” → 重命名（输入带空格“  改名账号  ”→ 去空白；`created` 不变、目录不移动）→ 再次打开返回 already-running 提示 → 关闭（确认框 `_confirm()`；mock `stop` → running=false，flash“已关闭…”）→ 删除（确认框文案含“该实例的本地登录、缓存和配置将被移到回收站，账号本身不受影响。”；`remove` → 目录消失、回空状态）→ **元数据写入失败原子性**：monkeypatch `write_profile_meta` 抛错 → 对话框就地显示 `metadata_failed` 中文 + 错误码摘要 → 临时根无 `acc-*` 残留、mock state 为空 → 恢复后重试“仅创建”成功 → 删除清理 → 新建“备用账号”仅创建（不启动；默认名“账号 1”）→ 在 `launch_isolated_fail` 模式下打开 → 错误对话框文本含“未检测到独立数据写入，为保护主账号已中止该实例”与“错误码：profile_data_not_isolated” → **切换适配器隔离**：切到 mockapp（初始列表空、`-Root=…\profiles\mockapp`、默认名“角色 1”、对话框标题含“角色”、启动提示“对应角色”）→ 创建“测试角色”并打开 → chatgpt 根目录仍只有它的 1 个实例、mockapp 根目录只有新实例、id 不同；两份 mock 日志的 `-Root` 各自正确 → 切回 chatgpt 立刻看到自己的缓存（不含 mockapp 实例），刷新后仍只有自己 → 再切回 mockapp 仍只看到它的实例（缓存）。

### 3.4 冻结 exe 冒烟（`MindMux.exe`，onedir）

`src\exe_smoke.py` 用临时 `adapters\`（chatgpt + 演示应用，mock 后台）与临时 `MINDMUX_ROOT` 启动冻结版 `MindMux.exe`，并预置 2 个实例（`冻结烟测` running、`第二个实例` idle）到 mock 状态 + `profile.json`。
结果：`EXE_SMOKE_RESULT: PASS` — 进程存活、可见窗口标题 `MindMux`（TkTopLevel，980×690 客户区）、`ImageGrab.grab(window=hwnd)` 截图成功；截图 `docs\screenshots\selftest\20-frozen-exe-ondir.png` 可见：“MindMux / 多应用 · 多实例 · 各自独立的数据与登录状态”、chips（ChatGPT 选中、演示应用）、`2 个实例 · 1 个运行中`、卡片“冻结烟测（运行中 · 已有本地凭据）”“第二个实例（未运行 · 暂无本地凭据）”、footer `数据目录：…\profiles\chatgpt · 本地数据仅保存在此电脑 | 已加载 2 个应用适配器`。结束后仅终止本次启动的进程并删除临时目录。

## 4. 截图（`docs\screenshots\selftest\`）

说明：主界面截图里的两条黄色“适配器加载失败：broken / escape”是自检临时 `adapters\` 故意放入的坏适配器，用来演示“加载失败跳过并提示”，不是产品缺陷。

| 文件 | 内容 |
| --- | --- |
| `01-empty.png` | 通用标题“MindMux”、适配器 chips（ChatGPT 选中 / 演示应用）、`＋ 新建账号`、空状态“还没有账号”、footer“已加载 2 个应用适配器” |
| `02-new-dialog.png` | 新建账号对话框（默认“账号 1”、4/40、“创建并打开 / 仅创建 / 取消”） |
| `03-list.png` | 3 个实例卡片（头像色循环、运行中/未运行、已有本地凭据/暂无本地凭据、显示窗口/打开、打开目录、更多 ▾） |
| `04-rename-dialog.png` | 重命名对话框（只改名、不动目录） |
| `05-delete-running-blocked.png` | 运行中实例点击删除 → “正在运行，请先关闭该实例” |
| `06-delete-confirm.png` | 删除确认（“本地登录、缓存和配置将被移到回收站，账号本身不受影响”） |
| `07-stop-confirm.png` | 关闭实例确认（强制结束/隐藏到托盘说明） |
| `08-hooks-diagnostic.png` | `isolationHooksFound=false`：仅信息条“诊断信息…这不阻止多开”，按钮仍可用 |
| `09-version-ignored.png` | mock `supportedVersion=false`：胶囊仍“ChatGPT 已安装 · v26.1218.6710.0”、无版本阻断文案 |
| `10-not-installed.png` | 未安装：胶囊“未检测到 ChatGPT”、新建/打开禁用 + 提示 |
| `11-error-state.png` | 后台失败：胶囊“环境检查失败”、错误条、列表错误空态（重试/检查环境） |
| `12-launch-error-dialog.png` | `profile_data_not_isolated` 打开失败对话框（中文映射 + 错误码/原始信息摘要） |
| `13-min-size.png` | 最小窗口 860×590（卡片宽度自适应、出现滚动条） |
| `14-resized-wide.png` | 1240×820 宽窗（无滚动条） |
| `15-adapter-mockapp-empty.png` | 切到“演示应用”：紫 chip 选中、空状态“还没有角色”、`＋ 新建角色`、数据目录 `…\profiles\mockapp` |
| `16-adapter-back-chatgpt.png` | 切回 ChatGPT：列表缓存 3 个实例仍在 |
| `flow-01-created-opened.png` | 创建并打开后的成功提示条（“已打开「工作账号」。首次使用请在新窗口内登录对应账号…”） |
| `flow-02-empty-after-delete.png` | 删除后回到空状态 |
| `flow-03-launch-error.png` | `profile_data_not_isolated` 对话框（flow 版） |
| `flow-04-create-failed-rollback.png` | 元数据写入失败 → 对话框就地报错（metadata_failed，可重试） |
| `flow-05-adapter-mockapp-empty.png` | 切到 mockapp 初始空态（列表隔离） |
| `flow-06-adapter-mockapp-created.png` | mockapp 内创建并打开“测试角色”（卡片、提示“对应角色”） |
| `flow-07-adapter-chatgpt-back.png` | 切回 chatgpt（只剩自己的“备用账号”） |
| `20-frozen-exe-ondir.png` | **真实 `MindMux.exe`（onedir 冻结版）窗口截图**（mock 适配器 + 临时根，预置 2 个实例） |

图标：`src\assets\icon.png`（256px）与 `src\assets\icon.ico`（16/24/32/48/64/128/256）已生成，作为窗口图标与 exe 图标（`--icon`）。

## 5. 关键环境发现：onefile 在本机不可用（已改用 onedir）

- 首次按原计划 `--onefile` 构建出 `MindMux.exe`（10.76 MB），但双击运行弹出 `[PYI-…:ERROR] Could not create temporary directory!`，**无法启动**。
- 对照实验：同版本 PyInstaller 6.22.1 打的最小 hello-world `--onefile` 也报同一错误；`--onedir` 的 hello 与我们的应用均正常（onedir 应用窗口标题 `MindMux`、正常显示列表）。因此判断是本机安全软件（`HipsDaemon` 火绒安全正在运行；`Get-MpComputerStatus` 显示 Defender 实时保护关闭）拦截 onefile bootloader 的临时目录自解压，**不是应用代码问题**。
- 处理：正式分发改为 **onedir**；最终 `build.ps1` 只构建到 `dist\MindMux\`（含 exe、`_internal\`、`adapters\`），不再复制到项目根；onefile 未作为交付物。

## 6. 约定与取舍（实现要点）

- **版本不阻断（用户最终纠正）**：`supportedVersion` 完全不参与 UI 逻辑；`isolationHooksFound=false` 只是 info 诊断；可打开条件 = `packageInstalled && rootAscii && inPackageLaunchAvailable`；可新建 = `packageInstalled && rootAscii`。旧后台若返回 `unsupported_version`，只显示为一次“启动失败…请刷新/检查环境后重试；不是永久限制”，不显示“已禁止启动”。
- **受管实例**：只展示 `<root>\acc-<6hex>\profile.json` 存在的目录（`profile.json` 由本工具在 `prepare` 成功后写入 `{label, created}`）；不收养无 `profile.json` 的目录；创建失败（元数据写入失败）回滚：删 `profile.json` + 调 backend `remove`。
- **凭据状态**：徽标用“已有本地凭据 / 暂无本地凭据”，工具栏说明“凭据状态仅根据本地文件判断，实际登录状态以 <应用名> 窗口为准”；不出现“已登录”。
- **root 优先级**：`MINDMUX_ROOT\<adapter.id>` > `%LOCALAPPDATA%\MindMux\profiles\<adapter.id>`。传给后端的 `-Root` 永远是适配器专属目录（ASCII 绝对路径；后台另会校验）。
- **最小化 flag**：仅当 `MINDMUX_TEST_MINIMIZE=1`（兼容 `MINDMUX_TEST_MINIMIZE=1`）时，`launch` 命令追加 `-Minimized`（位于 `-VerifySeconds 50` 之后）；其它动作不带。
- **适配器校验**：除 lead 列的规则外，额外要求 `id == 目录名`（防止重复 id 与目录不一致；测试覆盖）。加载失败/重复 id 跳过并显示在通知区（“适配器加载失败：<dir> —— <原因>（已跳过）”）。
- **切换**：`select_adapter` → 立即渲染该适配器的缓存（若无则 loading）→ 重新 `doctor` → `list`；每个适配器独立 `AdapterSession`（缓存、进行中操作、flash），在途回调只写自己的 session。
- **对话框**：模态 Toplevel（非 messagebox），Enter=主操作 / Esc=取消；忙碌期间按钮与输入禁用防重复。
- **不打包 adapters**：exe 运行时只从 exe 同级 `adapters` 读取（或 `MINDMUX_ADAPTERS_DIR` 覆盖）；`build.ps1` 把 `adapters\` 复制进 `dist\MindMux\`，项目根本来就有。

## 7. 未验证 / 已知局限（如实）

1. **未用真实 ChatGPT 后台从 UI 走真实 `prepare/launch/stop/remove`**：GUI 流程全部用 mock 后端（契约字段按 `docs/backend-contract.md` / lead 消息）。真实 `launcher.ps1` 只做了**静态核对**（参数 `-Action/-Root/-Name/-VerifySeconds/-Minimized` 存在、doctor 字段、`acc-*` 命名规则、`<root>\<name>` 目录布局、`-Root` 允许 `%LOCALAPPDATA%\MindMux\profiles\chatgpt` 这种路径）并对它做了 `doctor` 的**只读**调用不涉及本 UI 自动化（`tests\backend_smoke.ps1` 属后台工作包）。真实 launching ChatGPT 窗口、登录、`profile_data_not_isolated` 等的真实触发请在后台就绪后做一次人工验收。
2. **未登录任何账号**；未对真实默认根 `%LOCALAPPDATA%\MindMux\profiles\chatgpt` 写入任何测试数据；自检全部用 `MINDMUX_ROOT` 临时 ASCII 根；未触碰用户默认 ChatGPT 进程/数据。
3. **真实 `MindMux.exe` 只用 mock 适配器冒烟**（窗口、渲染、mock 列表卡片、截图），未用真实 `adapters\chatgpt` + 真实后台在冻结版里点一次“打开”（避免误启动真实 ChatGPT）。
4. **鼠标真实交互**（实际点按、滚轮、右键菜单 tk_popup 的屏幕位置、拖选文本）未做机器断言：流程测试通过调用与按钮相同的回调入口（`open_new_dialog` / `dlg._submit` / `_confirm` / `select_adapter` 等）并断言状态与界面模型；Tk 事件绑定、悬停/禁用的视觉状态经过代码审查与截图确认。`tk.Menu` 的弹出菜单未单独截图。
5. **“打开目录”** 的 `os.startfile` 真机效果未在自检中断言（避免在验证时弹出的资源管理器窗口）；仅路径校验与错误分支代码审阅。
6. **高 DPI / 非 100% 缩放**：本机 Tk 报告 `tk scaling=1.333`（125%），截图布局正常；未在其它缩放比例/分辨率下实测。
7. **onefile 未作为分发**（见 §5）；桌面快捷方式由集成阶段 `scripts\install-shortcut.ps1` 创建（入口 `dist\MindMux\MindMux.exe`，`dist\MindMux\` 可整体拷走）。
8. `tests\test_ui_model.py` 里“真实 mock 后台集成”类在没有 pwsh/powershell.exe 的机器会 `skip`；本机实际执行（未跳过）。
9. 未实现系统托盘、开机自启（不在本工作包范围）。

## 8. 复现步骤（PowerShell，在 `MindMux\` 下）

```powershell
$env:PYTHONUTF8='1'
python -m pytest tests -q                                   # 110 passed
python -m unittest discover -s tests -p "test_ui_model.py"   # 110 tests OK
python -X utf8 src\ui_selftest.py --scenario shots --out docs\screenshots\selftest   # PASS
python -X utf8 src\ui_selftest.py --scenario flow  --out docs\screenshots\selftest   # PASS
pwsh -NoProfile -ExecutionPolicy Bypass -File build.ps1     # BUILD_RESULT: OK
python -X utf8 src\exe_smoke.py --shot docs\screenshots\selftest\20-frozen-exe-ondir.png  # PASS
```

自检环境变量（由 `ui_selftest.setup_environment()` 自动设置，均为临时 ASCII 目录）：
`MINDMUX_ADAPTERS_DIR=<temp>\adapters`、`MINDMUX_ROOT=<temp>\profiles`、`MINDMUX_TEST_MINIMIZE=1`、`MINDMUX_MOCK_MODE=ok`；会移除 `MINDMUX_CHATGPT_ROOT / MINDMUX_BACKEND / MINDMUX_MOCK_STATE / MINDMUX_MOCK_LOG` 以免与运行环境串用。

手动启动（真实使用）：双击桌面快捷方式，或双击 `dist\MindMux\MindMux.exe`。首次运行会读取同目录 `adapters\chatgpt\adapter.json`，默认数据目录 `%LOCALAPPDATA%\MindMux\profiles\chatgpt`；如该路径含非 ASCII 用户名，请设置 `MINDMUX_ROOT` 为纯英文目录（界面会提示）。测试/调试时可设 `MINDMUX_TEST_MINIMIZE=1` 让后台测试启动最小化。
