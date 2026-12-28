# 其它应用接入评估：ZCode 与 Antigravity

评估日期：2026-12-29。评估方式为只读检查本机安装目录、Electron `app.asar`/主进程代码、现有数据目录元数据与 Windows 凭据项；**没有启动这两个应用，也没有实现它们的适配器**。下面是是否适合用“每实例独立目录”接入的初步结论，不能替代真实双实例验收。

当前随项目内置的适配器只有 **ChatGPT**。把其它应用写成适配器之前，应先回答三个问题：

1. 用户数据根（窗口数据 / Cookie / 本地缓存）能否按实例重定向？
2. 登录凭据究竟存放在实例目录内，还是共享的系统凭据库/全局数据库？前者能否确保用实例路径作为命名空间？
3. 单实例锁是否按数据目录隔离；能否可靠判断/停止某个实例自己的进程？

只有三者都能落到“每实例”粒度，才能宣称账号数据隔离。仅仅打开第二个窗口不算。

---

## ZCode（本机 4.2.1；另有 4.2.0 安装）

**结论：有较强的目录级隔离基础，静态上可行；尚未实现适配器、未做动态启动/双账号验证，因此当前不支持。**

已观察到（来自 4.2.1 安装的用户级 `out\main\index.js` 与磁盘布局）：

- 主进程读取 `ZCODE_DESKTOP_USER_DATA_DIR`（并在非特殊模式下 `app.setPath('userData', …)`）、`ZCODE_DESKTOP_SESSION_DATA_DIR`（`sessionData`），以及独立业务数据根 `ZCODE_DATA_BASE_DIR`（最终业务目录通常是 `<base>\.zcode`）。
- 因此候选隔离方式应**使用环境变量**，而不是 `--user-data-dir`（后者会被 `app.setPath` 覆盖）：至少同时设置 `ZCODE_DESKTOP_USER_DATA_DIR`、`ZCODE_DESKTOP_SESSION_DATA_DIR`、`ZCODE_DATA_BASE_DIR`。
- 登录凭据文件在 `<base>\.zcode\v2\credentials.json`；密文本身以 `enc:v2:…` 保存，加密密钥在 Windows 凭据库，凭据名按 **credentials.json 绝对路径的 sha256** 生成。换一个数据根，理论上会换一个独立凭据名。
- 单实例锁由 Electron 基于 userData 目录；实例进程归属需要按启动时记录的 PID/创建时间或其它可控标记来识别，因为该类应用主进程命令行走环境变量而不是显示 profile 路径。

风险/待验证项：

- 两套安装（4.2.0 / 4.2.1）与 `dev.zcode.app` AppID 的映射不明确，适配器必须固定解析到实际想要的 exe（建议用户级 4.2.1）。
- 用户若在 `~/.zcode/v2/setting.json` 写过 `dataBaseDir`，可能与环境变量优先级冲突，启动前必须检测并拒绝/提示。
- 启动后到底哪些文件会落在新数据根、两实例并行是否稳定、老凭据解密是否只读各自 profile、关闭实例后重新打开是否恢复登录，都要真实试验。**在此之前不得把 ZCode 列为“已支持”。**

后续适配器方向：复制 `adapters/_template/`，后台启动时只设上述环境变量并启动固定 exe；成功条件应要求新 `userData` 与 `.zcode` 两个区域都出现新鲜写入；事件归属用“记录 PID + 创建时间 + exe 路径”精确核对，不按进程名批量结束。

---

## Antigravity（本机 2.43.1）

**结论：当前不适合仅靠“每实例独立 userData 目录”实现多账号并行；不宣称支持。**

已观察到：

- 安装入口：`%LOCALAPPDATA%\Programs\antigravity\Antigravity.exe`，`resources\app.asar` 的 `package.json` 为 Electron 应用 `antigravity` 2.43.1。其 shell 没有调用 `app.setPath('userData')`，Electron 原生支持 `--user-data-dir`，所以**窗口/缓存层**可以按目录分家，单实例锁也随 userData。
- 但登录态不只在 userData：
  - Windows 凭据管理器存在固定通用凭据 `gemini:antigravity`（User=`antigravity`），不随 userData 目录变化。
  - 对话/设置/进程状态位于共享的 `~\.gemini\antigravity`（会话 SQLite、`hub_*.json`、`presence\*.lock`、brain/state 等）与 `~\.gemini\config\config.json`。
  - 主进程启动 language server 时把 `--app_data_dir antigravity` 写死；仅切 Electron userData 不会改变这条路径。
- 因此两个实例可能共用同一登录凭据并同时写同一会话数据库，存在 token 互相覆盖/互相踢下线以及数据损坏的风险。

能想到的其它隔离方式（独立 Windows 用户、容器、改写 language server 参数并重定向全局状态等）都显著超出本工具“纯目录适配器”的边界，且未实测。**在不存在经过动态验证的严格隔离方案前，不应把 Antigravity 加入可用适配器列表。**

---

## 参考

- ZCode/Antigravity 的原始只读评估报告（工作区 `_work/disc-adapters/DISCOVERY_RESULT.md`）不随 Git 仓库发布；其关键事实与风险已浓缩在上文。
- 适配器接口和验收要求：[`backend-contract.md`](backend-contract.md)、[`../adapters/_template/README.txt`](../adapters/_template/README.txt)。
