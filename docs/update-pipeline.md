# MindMux 自助升级与发布管线（参考 TermDeck）

## 目录结构（启动器架构）

```
dist\MindMux\
  MindMux.exe                薄启动器（launcher/，契约版本 0.1.0，升级时自身不被替换）
  app\MindMuxApp.exe         Tauri 壳 + 内嵌 React 前端（可替换）
  bridge\mindmux-bridge.exe  Python 桥接服务 + _internal\（可替换）
  adapters\chatgpt\...       适配器（可替换）
  version.json               安装契约（product/version/channel/platform/dataVersion/minLauncherVersion/components）
```

- 启动器只做：启动 `app\MindMuxApp.exe`（注入 `MINDMUX_INSTALL_DIR` / `MINDMUX_LAUNCHER_VERSION`）、等待退出、发现 `%LOCALAPPDATA%\MindMux\updates\pending.json` 且 `apply=true` 时替换 `app/`、`bridge/`、`adapters/`、`version.json`、启动新版本并在 20s 内核对新桥接服务写出的 `applied.json`，失败则用 `*.prev` 回滚并重启旧版本。
- 启动器绝不修改 `%LOCALAPPDATA%\MindMux\profiles` 的账号数据，也不替换正在运行的自己。
- 上次替换被强行中断（断电/任务管理器）时，下次启动若发现 `app\` 缺失且有 `app.prev\`，会先整体回滚再启动。

## 发布 / 版本

- 版本规则见 [`SEMANTIC.md`](../SEMANTIC.md)；`VERSION` 是唯一真源，`scripts/set-version.ps1 -Version X.Y.Z` 同步 `package.json`、`src-tauri/tauri.conf.json`、`src-tauri/Cargo.toml`、`src/version.py`。
- `build.ps1` 每次校验五处版本一致；产物写入 `dist\MindMux\version.json`。
- `scripts/package-release.ps1` 调 `build.ps1` → 生成 `dist\MindMux-<version>-Windows-x64.zip`（含启动器、app、bridge、adapters、version.json、README/CHANGELOG/LICENSE/THIRD_PARTY_NOTICES）与 `dist\SHA256SUMS`；`-Publish` 用 `gh release create v<version>` 上传两个资产（预发布版本自动 `--prerelease`）。默认仓库 `bloodarea/MindMux`（`-Repo` 可改）。

## 更新流水线（接口在 `src/web_bridge.py`，实现 `src/updater.py`）

1. `GET /api/update/check?force=1`：只由用户点击触发；抓 GitHub Releases（默认 `https://api.github.com/repos/bloodarea/MindMux/releases?per_page=10`，可用环境变量 `MINDMUX_UPDATE_FEED` 覆盖调试），取语义版本最高的非草稿条目；成功结果缓存 60s，失败不缓存、绝不伪装成「已是最新」。网络/解析失败如实返回 `update_check_failed`。
2. `POST /api/update/prepare`：选中 `MindMux-<version>-Windows-x64.zip` 与 `SHA256SUMS` 下载到 `%LOCALAPPDATA%\MindMux\updates\<version>\`，校验 SHA256，再安全解压到 `staging\`（拒绝绝对路径、盘符、`..`、反斜杠、NUL、符号链接，限制条目数/单文件/总量）；校验包内 `version.json`：product=MindMux、platform=windows-x64、version=目标版本、`dataVersion <= 1`、`minLauncherVersion <= 启动器契约版本（缺失时不阻断）`、必需组件齐全；原子写 `pending.json`（`apply=false`）。
3. `POST /api/update/apply`：校验 pending/staging 仍在 updates 根内且完整，置 `apply=true`，随后前端关闭窗口 → 启动器替换并重启；无启动器环境（`MINDMUX_LAUNCHER_VERSION` 缺失，例如开发模式）如实拒绝。
4. 新桥接服务启动时若 `pending.apply && version.json.version == pending.version` → 写 `applied.json`；启动器核对成功才删除 pending/applied；校验失败/超时回滚并写 `last-error.json`（界面「检查更新」打开时显示）。
5. `GET /api/update/status`：返回当前/待应用版本、`state(idle|ready|applying)`、`lastError`、`applied`；`GET /api/version` 返回 `version.json` 中的当前版本。

前端入口：`设置 → 检查更新`（`web/src/components/UpdateDialog.tsx`）；`ready` 可恢复上次已下载的包（不重复下载），检查失败显示错误与重试。

## 安全边界（如实说明）

- HTTPS + SHA256SUMS 只保证**完整性**（防传输损坏/镜像改写），防不了发布方被入侵或同源篡改（能换 zip 也能换校验文件）；包内 `version.json` 防装错版本/跨平台/旧启动器/更高数据结构版本。若要**真实性**，需对 `SHA256SUMS` 做签名（minisign/cosign）并在启动器/桥接内置公钥——本次未做。
- 更新包在 `%LOCALAPPDATA%\MindMux\updates` 下操作；安装位置（`dist\MindMux`）只需普通用户可写；若安装到 Program Files，需要由有权限的安装方式运行。
- 开发模式（`npm run dev` / 直接运行 `app\MindMuxApp.exe`）可检查更新、下载校验，但拒绝 apply；必须通过根目录启动器运行。
- 与 TermDeck 的差异：TermDeck 启动器常驻父进程按引擎 HTTP `/api/version` 校验；MindMux 的 Tauri 界面程序无独立后端端口，由新桥接服务启动时写 `applied.json` 完成同一目的（等价契约）。

## 验证

- `pytest tests -q`（见 README）；应用内更新界面用 mock 桥接可走通检查/错误/已就绪/重启流程。
- 真实发布前请：`scripts/set-version.ps1` → `scripts/package-release.ps1` → 上传 zip 与 SHA256SUMS → 安装旧版本后用 `设置 → 检查更新` 演练一次并确认失败可回滚。
