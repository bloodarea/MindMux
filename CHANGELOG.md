# Changelog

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
