# 集成验收记录（最终项目目录）

日期：2026-12-29（Asia/Shanghai）  
项目：`F:\SourceCodeLibrary\Projects\MultiOpen`  
环境：Windows 11 x64，ChatGPT 商店应用 `OpenAI.Codex 26.1218.6710.0`，PowerShell 7，Python 3.13.7，PyInstaller 6.22.1。

## 1. 自动化与动态测试

| 项目 | 命令 | 结果 |
| --- | --- | --- |
| Python 测试 | `python -m pytest tests -q` | **113 passed in 9.06s** |
| ChatGPT 适配器真实 smoke | `pwsh -NoProfile -NonInteractive -ExecutionPolicy Bypass -File tests\backend_smoke.ps1 -VerifySeconds 50` | **236/236 PASS**，详情见 `backend-contract.md` |
| 真实界面回调 + 真实后端端到端 | `python -X utf8 tests\integration_real_gui.py --json docs\verification-integration.json` | **PASS**，见 §2 |
| 冻结版 + 真实适配器 + 运行中实例 | 一次性本机验证脚本（见 `verification-frozen.json`） | **PASS**，见 §3 |

## 2. 真实 Tk 界面回调集成（`tests/integration_real_gui.py`）

测试在真实 Tk `mainloop` 内驱动真实 `MultiOpenApp` 的回调（与按钮相同的入口），并调用真实 `adapters/chatgpt/launcher.ps1` 启动本机 ChatGPT。所有 profile 放在新的 ASCII 临时根，`MULTIOPEN_TEST_MINIMIZE=1` 仅用于让测试实例最小化；不登录、不读 token、不写默认数据根。测试结束后通过真实 `stop/remove` 清理测试实例并删除临时根。

实际通过（JSON 摘要见 `verification-integration.json`）：

- 加载真实 ChatGPT 适配器、读 doctor：`packageVersion=26.1218.6710.0`，`packageInstalled=true`，`inPackageLaunchAvailable=true`，`isolationHooksFound=true`。
- 新建“集成账号 A”并打开：真实 ChatGPT 主进程运行，`launch.cmd` 精确 4 行，`CODEX_HOME`/`CODEX_ELECTRON_USER_DATA_PATH`/`--user-data-dir` 均指向该实例目录；两个数据目录分别写入应用文件（`codex-home=171`、`electron=693` 个文件，测试时点）。
- 新建“集成账号 B”并打开：两实例同时运行，ID、PID 均不同；A 的 PID `48312`、B 的 PID `31492`；默认 ChatGPT 主进程 PID 集合保持 `[1972]`。
- 关闭 A 后：A 停止，B 仍以原 PID 继续运行。
- 再次打开 A：新主进程 PID 与之前不同，仍指向同一 profile 目录；文件数没有减少（`codex-home 171→271`、`electron 693→1075`）。
- 停止两者后分别调用界面删除路径：两个 profile 目录均消失（回收站），临时根最终无实例；默认主进程 PID 集合仍为 `[1972]`。

### 调试过程中确认的行为

- **C 盘写满时**：曾测到一次 `electron` 有新鲜写入而 `codex-home` 初始化未完成；后台在 50 秒后返回 `profile_data_not_isolated` 并只终止该测试实例的 5 个进程，没有报告成功，也没有碰默认主实例。清理本轮测试自己移入回收站的 profile 释放约 1.4 GB 后，集成测试通过。这验证了“双域 AND 新鲜写入 + 失败回滚”的护栏确实会拦截不可靠启动。
- 上述 C 盘写满事件的 profile 是**本次会话的临时测试实例**，默认 `~/.codex` 与 `Roaming\Codex` 未被该次失败实例引用；更早的 22 文件默认 `.codex` 写入事故见 `incident.md`。

## 3. 冻结版 + 真实适配器展示验收

用真实 `dist\多开助手\多开助手.exe`（PyInstaller onedir，SHA256 `A54D7449E84BC4F62AF3E9F9F6D8811A8D67341B618EF6AE23CDC25791AAF9CC`）读取真实默认数据根，预建并展示两个实例；截图前通过真实 ChatGPT 适配器启动“账号 1”（最小化启动并验证双域写入），随后仅用 WM_CLOSE 关闭帮助器窗口，再用适配器精确停止“账号 1”。结果记录在 `verification-frozen.json`：

- 帮助器窗口标题 `多开助手`，980×690，截图 [`screenshots/main.png`](screenshots/main.png)。
- 会话中先后有默认主实例（PID 1972）与真实实例 `账号 1`（PID 5572）；默认主实例 PID 集合保持 `[1972]`。
- “账号 1”启动返回 `status=started, verified=true`；停止只结束了该实例的 10 个进程；结束时两个预建实例均为 `running=false`。
- 真实截图中显示“2 个实例 · 1 个运行中”、两个实例卡片与真实数据目录 `C:\Users\Administrator\AppData\Local\MultiOpen\profiles\chatgpt`；该运行中状态是截图时点的真实状态，交付后两个实例均为空闲。

## 4. 未验证/限制

1. **没有登录任何真实账号**。因此“两个不同账号各自首次登录后，重启仍分别保持登录”未由自动化验证；只验证了本地目录隔离、真实应用写入、重开同目录持久和失败回滚。首次登录由用户在每个 ChatGPT 实例窗口中自行完成。
2. 未验证真实鼠标点击/滚轮（自检通过调用与按钮相同的回调）；窗口弹出由 Tk 自身处理。
3. 未验证 ChatGPT 更新后的行为；版本差异不会触发代码级禁令，但若未公开环境变量不再生效，启动会被运行时校验拦下。
4. 未在非 100%/125% 缩放的其它环境中验证布局。
5. `unins/清理` 仅提供文档步骤，没有卸载程序；删除工具文件夹不会删除 `%LOCALAPPDATA%\MultiOpen` 中的 profile。要彻底清除工具数据需另行移除该目录（会删除本工具的本地登录）。
