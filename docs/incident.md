# 事故记录：测试 profile 短暂写入用户默认 `~/.codex`

日期：2026-12-29（Asia/Shanghai，UTC 2026-12-28 19:25）
级别：测试事故（产品代码缺陷 → 已修复 + 加护栏）；未读凭据、未删文件、未影响默认实例存活
处置：已按安全事件上报队长；默认数据**未回滚/未改写**（无备份，无法恢复原字节）

> **迁移说明**：事故发生时本项目位于临时工作区 `chatgpt-multi\`，当时根 `launcher.ps1` 是该版本源文件。最终项目迁入 `F:\SourceCodeLibrary\Projects\MultiOpen` 后，唯一维护位置是 `adapters\chatgpt\launcher.ps1`（已含全部修复与护栏）。下文保留事故当时路径与证据原样。

## 1. 一句话

`chatgpt-multi\launcher.ps1` 第一版 `Write-LaunchCommandFile` 里有一处 PowerShell 运算符优先级错误，
生成的 `launch.cmd` 被拆成 8 行且 `set "CODEX_HOME=` 被截断为空值。动态测试的测试 profile（alpha）因此以空 `CODEX_HOME` 启动，
其 `codex.exe`（app-server）回落到用户默认 `C:\Users\Administrator\.codex`，在 20 秒窗口内新建/修改了 22 个文件。
Electron 用户数据仍被 `--user-data-dir` 正确限制在测试 profile 内；默认 ChatGPT 主实例（PID 1972）全程存活。

## 2. 时间线（UTC；本地 = UTC+8）

| 时间 (UTC) | 事件 |
|---|---|
| 19:25:23.217Z | 修复“CRLF 被误判非 ASCII”后重跑 launch（launcher.log `launch status=triggering`）。此时 launch.cmd 已因优先级 bug 畸形（见 §3） |
| 19:25:24–19:25:47Z | alpha 实例启动；`codex.exe` app-server 因 `CODEX_HOME` 为空，写入默认 `~/.codex`（22 个文件，见 §4）；同一时刻 alpha 的 electron 目录也正常写入（1147 文件，`--user-data-dir` 生效） |
| 19:26:15.219Z | launcher 超时（`profile_data_not_isolated`: `freshCodexHome=False freshElectron=True killed=15`）——**因双目录 AND 校验（codex-home 无新鲜写入）自动只终止了该 profile 的 15 个匹配进程**；默认实例未受影响 |
| ~19:26:50Z | 复查 `~/.codex` 最近 20 分钟修改文件，发现 22 个文件时间窗口与 alpha 启动重合；立即定位到 launch.cmd 内容（`Get-Content` 显示被拆行）→ 确认运算符优先级根因 |
| ~19:26:55Z | 向 lead 上报（未读 token / 未读 auth.json 内容 / 未改默认数据） |
| ~19:27:00Z | 修复 `launcher.ps1`：数组元素拼接全部加括号；新增 launch.cmd 写后读回自检（见 §6） |
| 19:27:06–19:27:15Z | 用全新 ASCII 根重测：`launch status=started pid=10508 verified=true freshCodexHome=true freshElectron=true`；`codex.exe` 子进程参数指向该 profile `codex-home`；检查 `~/.codex` 无 alpha 归因的写入（19:27:34Z 的 `.codex-global-state.sqlite` 后证实为默认实例自身空闲也写的周期文件，见 §5） |
| 19:27:5xZ | stop alpha（10 进程），ChatGPT.exe 总数回到 12（1 main + 11 child），默认 main 仅 1972；两个开发测试根 remove→回收站→删根目录 |
| 后续 | smoke 再加 launch.cmd 精确 4 行断言、归因断言（测试根进程不得指向默认 `.codex`/`Roaming\Codex`）、codex.exe 参数断言 |

## 3. 根因（代码）

```powershell
# 错误写法（第一版）：PowerShell 里逗号优先级高于 +，数组字面量被拆开
$lines = @(
    '@echo off',
    'set "CODEX_HOME=' + $codexHome + '"',
    'set "CODEX_ELECTRON_USER_DATA_PATH=' + $electronDir + '"',
    $startLine
)
```

实际被拼成了 8 个元素（`'@echo off'`, `'set "CODEX_HOME='`, `'C:\...\codex-home'`, `'"'`, …），
用 CRLF 连接后 cmd 看到：

```
set "CODEX_HOME=                       ← 变量被设为空/未正确赋值
C:\Users\...\alpha\codex-home          ← 被当作命令执行（报错被忽略）
"
set "CODEX_ELECTRON_USER_DATA_PATH=
C:\Users\...\alpha\electron
"
start "" /min "<exe>" --user-data-dir="C:\Users\...\alpha\electron"
```

* `start` 行本身是对的，所以 Electron 的 `--user-data-dir` 隔离仍然生效（alpha\electron 1147 文件；`%APPDATA%\Codex` 无变化，`Roaming\Codex\lockfile` 不存在）→ 未与默认实例抢单实例锁。
* `CODEX_HOME` 无效 → codex app-server 用默认 `C:\Users\Administrator\.codex` → 写入见 §4。
* 触发前 launcher 的 `Test-AsciiPrintable $content` 误把 CRLF 当非法字符（首轮在触发前就失败，`unsupported_path`，没有启动进程）；修掉该误判后放行了畸形内容 → 事故发生。
  之后增加了“写后读回、逐字符比对 4 行结构”的自检，这类畸形内容再也不可能被触发。

## 4. 受影响的默认 `~/.codex` 文件清单（2026-12-28 19:25:27Z–19:25:47Z）

由测试 alpha 实例的 codex app-server 写入（新建或修改）。仅路径/大小/mtime 元数据；未读取内容（`auth.json` 未动，见 §5）。

| mtime (UTC) | 大小 | 相对 `C:\Users\Administrator\.codex\` 路径 |
|---|---|---|
| 19:25:27.730Z | 1006 | `vendor_imports\skills-curated-cache.json` |
| 19:25:28.876Z | 117 | `tmp\arg0-windows\codex-arg0FoQfXd\apply_patch.bat`（新目录） |
| 19:25:28.876Z | 0 | `tmp\arg0-windows\codex-arg0FoQfXd\.lock` |
| 19:25:28.877Z | 117 | `tmp\arg0-windows\codex-arg0FoQfXd\applypatch.bat` |
| 19:25:29.016Z | 32768 | `goals_1.sqlite-shm` |
| 19:25:29.016Z | 0 | `goals_1.sqlite-wal` |
| 19:25:29.018Z | 32768 | `memories_1.sqlite-shm` |
| 19:25:29.035Z | 14770176 | `logs_2.sqlite` |
| 19:25:33.896Z | 66 | `.tmp\rollout-compression.lock`（目录 `.tmp` mtime 亦变） |
| 19:25:34.991Z | 2689270 | `cache\codex_apps_tools\07fbae906a521402067cd02ac270d319e3eccbea.json` |
| 19:25:34.993Z | 189 | `cache\codex_apps_server_info\07fbae906a521402067cd02ac270d319e3eccbea.json` |
| 19:25:36.204Z | 13270 | `plugins\cache\openai-bundled\unified-computer-use\26.1218.51550\.mcp.json` |
| 19:25:36.209Z | 3372 | `config.toml`（被应用改写；内容无法还原） |
| 19:25:36.655Z | 117 | `tmp\arg0-windows\codex-arg0VIfvmI\applypatch.bat`（新目录） |
| 19:25:36.655Z | 0 | `tmp\arg0-windows\codex-arg0VIfvmI\.lock` |
| 19:25:36.655Z | 117 | `tmp\arg0-windows\codex-arg0VIfvmI\apply_patch.bat` |
| 19:25:36.962Z | 124456 | `node_repl\events.jsonl` |
| 19:25:37.570Z | 4120032 | `sqlite\codex.db-wal` |
| 19:25:39.034Z | 4223032 | `logs_2.sqlite-wal` |
| 19:25:39.202Z | 1024000 | `.codex-global-state.sqlite` |
| 19:25:46.995Z | 22 | `.sandbox\deny_read_acl_state.json` |
| 19:25:47.260Z | 2041804 | `.sandbox\sandbox.2026-12-28.log` |

（合计 22 个文件；另有目录 mtime 变化：`.tmp`、`.sandbox`、`cache`、`plugins\cache`、`tmp\arg0-windows\codex-arg0*` 等。）

## 5. 明确没有发生的事

* **没有读取/输出 token 或账号内容**：全过程未读 `auth.json` 内容（`~/.codex\auth.json` mtime 仍为 14:16:47Z，大小 4418 未变；profile 内也没有 auth.json）。
* **默认 ChatGPT 实例未受影响**：main PID 1972（及 11 个 `--type=` 子进程、2 个默认 `codex.exe` 20352 / 4356）在事故前后与后续全部测试中存活、PID 集合不变；无窗口/句柄操作。
* **`%APPDATA%\Codex`（默认 Electron 用户数据）未被触碰**：最新 mtime 仍是 15:40:43Z（事故前）；`Roaming\Codex\lockfile` 不存在 → alpha 没有落到默认 Electron profile，也没有抢默认单实例锁。
* **没有删除任何用户文件**；没有改系统设置、没有装软件、没有改 MSIX 本体；没有登录任何账号。
* 事故实例的进程在 19:26:15Z 已被 launcher 的 AND 隔离校验自动终止（15 个，全部为 alpha 精确匹配树），之后 dev 测试根已 `remove` 进回收站并删根目录。

## 6. 修复与新增护栏

1. `Write-LaunchCommandFile`：所有数组元素拼接显式加括号，生成严格 4 行 CRLF、纯 ASCII 的 launch.cmd。
2. **写后读回自检**（触发前）：文件内容必须与期望**逐字符相等**、`-split CRLF` 后恰为 5 段（4 行+结尾空段）、
   第 1 行 `@echo off`、第 2/3 行等于 `set "CODEX_HOME=<p>\codex-home"` / `set "CODEX_ELECTRON_USER_DATA_PATH=<p>\electron"`、第 4 行等于预期 start 行；
   任何不符 → 删除 cmd、返回 `internal_error`、**不调用 Invoke-CommandInDesktopPackage**。
3. smoke 新增断言：launch.cmd 精确 4 行 + 两个 env 非空且指向本 profile 两目录 + `/min` + `--user-data-dir` 引号形式；
   独立 CIM 查询确认主进程 cmdline 含精确引号 `--user-data-dir="…\electron"`；
   `codex.exe` 子进程参数必须含 `<profile>\codex-home`；
   `Check-TestProcessAttribution`：任何 cmdline 引用测试根的进程都不得包含默认 `.codex` 或 `Roaming\Codex`，且必须指向测试 profile 目录。
4. 仍保留的隔离判据（AND）：主进程存在 + **codex-home 与 electron 两域顶层都有 >= 启动时刻的新鲜写入**；
   超时仅杀该 profile 精确匹配树（`profile_data_not_isolated`）。——本次正是该判据在 `freshCodexHome=False` 时触发回滚，限制了事故时长。

## 7. 修复后验证

* 19:27 首次修复后实测（dev 根）：`launch status=started verified=true`；`codex.exe` 参数指向 profile `codex-home`；`~/.codex` 无测试归因写入。
* 最终 `tests\backend_smoke.ps1` 两次完整运行均 **236/236 PASS**（详见 `backend-contract.md` §13）：
  launch.cmd 4 行自检、双域新鲜写入、两 profile 并发、持久化重开、归因断言（无 test 进程引用默认 `.codex`/`Roaming\Codex`）、默认 main PID 集合 `{1972}` 全程不变。
* 空闲观察确认：`~/.codex\.codex-global-state.sqlite` 与 `logs_2.sqlite-wal` 在**无任何测试进程**时也会被默认 ChatGPT 实例周期性改写
  （19:27:34Z、19:28:43Z、19:34:43Z、19:35:29Z…）→ 不是测试归因，但也说明“默认 `.codex` 顶层 mtime 不变”不能作断言（已按队长要求改为归因断言）。

## 8. 遗留

* `C:\Users\Administrator\.codex\config.toml` 等 22 个文件的**原有字节未回滚**（无备份；按指示不尝试改写默认数据）。
  其中 `config.toml` 现为应用改写后的 3372 字节版本。
* 生成的两个临时 arg0 目录 `~/.codex\tmp\arg0-windows\codex-arg0FoQfXd`、`codex-arg0VIfvmI` 为应用自建（正常清理机制由应用负责）。
* 回收站中留有若干 `cgpt-multi-backend-test-*` / dev 测试 profile 条目（`remove` 的回收站语义所致）。
* 后续若 App 更新改变 `CODEX_HOME`/`CODEX_ELECTRON_USER_DATA_PATH` 钩子名称，需重新评估隔离（`doctor.isolationHooksFound` 会显示 false）。
