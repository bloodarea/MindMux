# Changelog

## 1.3.0 — 2026-12-30

- 长任务异步化：新增 `POST /api/tasks` 及任务查询、列表、日志接口。环境检查、实例列表与管理、打开系统默认实例、更新检查/准备/提交共 10 类操作改为提交任务→查询进度→读取结果；原有同步接口保留，创建、关闭、删除和更新弹窗显示执行阶段，下载更新显示已下载大小。
- 任务记录与跨进程追踪：页头新增「任务记录」，可查看最近任务、失败原因及桥接、适配器、更新启动器日志；任务库按用户共享并持久化，更新以 `taskId` / `prepareTaskId` / `transactionId` 关联准备、交接、启动确认和回滚。
- 幂等与断线恢复：跨进程按 `requestId` 去重并拒绝参数冲突，响应丢失后复用任务 ID 或请求 ID 而不是重复执行；进程异常退出时未完成任务标记为中断，不自动重放；完成任务与幂等键保留 7 天，成功的实例列表查询保留 10 分钟。
- 超时与更新可靠性：任务提交/轮询不再等待整个长操作，旧同步接口保留原读取预算；更新准备与提交串行化，启动器独占更新目录锁并校验目标版本、包摘要、任务 ID 与事务 ID，失败保持可恢复事务并自动回滚。

## 1.2.0 — 2026-12-29

- 前端改为 Tauri 2 + React 18 + TypeScript + Vite + Tailwind：设计 token / 基础组件 / 页头侧栏卡片弹窗沿用 CC Switch（MIT），后台仍是 Python 桥接 + 原 launcher.ps1。
- 界面精简：账号卡片改用统一的账号 SVG 图标（淡色底区分账号）+ 状态点；OpenAI 图标只保留侧栏与页头；系统默认实例改为浅灰提示条；侧栏收拢为「应用列表 / 设置 / 刷新」；检查环境结果有右下角淡入淡出 toast；侧栏展开收起有宽度与文字淡入淡出过渡；宽屏下列表 2 列。
- 品牌图标换成作者设计的「折叠分面 · Split Prism」彩色渐变版（窗口/任务栏/exe 图标、侧栏 Logo、favicon）。
- 新增版本号规则（SemVer + `VERSION` 唯一真源）与发布脚本：`MindMux-<version>-Windows-x64.zip`、`SHA256SUMS`、`version.json`；`-Publish` 可直接发布 GitHub Release。
- 新增应用内自助升级：`MindMux.exe` 为薄启动器，界面程序放在 `app\MindMuxApp.exe`。检测 GitHub Releases → 下载 zip → 校验 SHA256 → 安全解压 → 退出后由启动器替换 `app/`、`bridge/`、`adapters/` 并校验新版本，失败自动回滚并记录 `last-error.json`；用户数据目录不参与更新。

## 1.1.0 — 2026-12-29

- 品牌更名为 **MindMux**：不再使用中文产品名，也不沿用原工作名；界面标题、程序文件名、桌面快捷方式、项目目录与 README 统一。
- 默认数据根改为 `%LOCALAPPDATA%\MindMux\profiles\<adapter>`，环境变量统一为 `MINDMUX_*`；移除对早期品牌环境变量的兼容分支。
- 保留并迁移两个已有空白实例的本地数据；核心多实例能力、适配器接口和安全护栏不变。

## 1.0.0 — 2026-12-29

首次发布。

- 通用“工作台 + 适配器”Windows 桌面界面：多应用标签、每应用独立的实例列表/缓存、新建并打开、仅创建、打开/显示窗口、打开目录、重命名、关闭实例、删除到回收站。
- 内置 ChatGPT 适配器：通过 MSIX 包身份 + 每实例 `CODEX_HOME` / `CODEX_ELECTRON_USER_DATA_PATH` / `--user-data-dir` 启动原版 ChatGPT；不复制程序、不修改默认账号数据。
- 不设版本白名单；每次动态解析当前安装路径。
- 安全护栏：`launch.cmd` 逐字符四行自检、`codex-home` 与 `electron` 双域新鲜写入 AND 校验、失败只终止精确匹配本实例的进程树。
- 适配器 manifest v1 与后台契约 v1；`adapters/_template/` 模板；Antigravity/ZCode 兼容性只读评估。
- PyInstaller onedir 构建、桌面快捷方式脚本、完整测试（Python 单元/集成测试 + 236 后台 smoke + 真实界面回调集成 + 冻结版真实适配器截图）。
- 修复并记录早期测试事故：畸形 `launch.cmd` 曾导致测试实例短暂写入默认 `~/.codex`（见 `docs/incident.md`）。
