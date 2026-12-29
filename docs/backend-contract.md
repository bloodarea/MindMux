# 适配器后台契约（Adapter Backend Contract）— v1

状态：已实现并动态验证（2026-12-29，Asia/Shanghai）
实现：`adapters\chatgpt\launcher.ps1`（迁移后的**唯一维护源**；根 `launcher.ps1` 重复副本已移除）
测试：`tests\backend_smoke.ps1`（默认即测试 `adapters\chatgpt\launcher.ps1`）
关联事故记录：[`incident.md`](incident.md)

---

## 1. 定位

“适配器后台接口”是每个应用适配器（`adapters\<id>\launcher.ps1`）都要实现的通用后台：一个 PowerShell 7 脚本，
接收 `-Action` 等参数，**stdout 恰好输出一行压缩 UTF-8 JSON**，成功退出码 0、失败退出码 1。

* ChatGPT（OpenAI.Codex MSIX 桌面应用）适配器是本契约的首版参考实现。
* 其它应用（Antigravity、ZCode …）后续复制本契约：只替换“应用发现 / 启动方式 / 隔离钩子 / 数据子目录”等适配器相关细节，
  CLI、JSON 形状、错误码、安全护栏保持一致（见 §12）。
* **产品定位是开放多开**：没有版本白名单、没有 hooks 阻断、没有功能开关。
  `doctor` 的版本/hooks 字段只是信息；安全护栏只做“防串号 / 防误杀”（精确匹配本 profile 的进程、精确自检 launch.cmd、双数据域 AND 新鲜写入）。

## 2. 部署与调用

脚本与路径无关（不引用项目目录、不依赖 `$PSScriptRoot` 下的其它文件），把 `launcher.ps1` 放进 `adapters\<id>\` 即可。
宿主程序按隐藏窗口调用：

```
pwsh -NoProfile -NonInteractive -WindowStyle Hidden -File <adapter>\launcher.ps1 ^
-Action <doctor|list|prepare|launch|stop|remove|default> -Root <dir> [-Name <id>] [-VerifySeconds 45] [-Minimized]
```

* 运行环境：仅需 PowerShell 7 可用函数（实测 pwsh 7.6.6 / Windows）。不需要管理员会话；**无任何网络请求**。
* 不登录账号，不读取 auth/token，不修改用户默认 ChatGPT 实例与默认数据目录。
* 测试/自检时宿主可加 `-Minimized`（`start "" /min ...`）；`MINDMUX_TEST_MINIMIZE=1` 之类的开关由宿主转换为 `-Minimized`。

## 3. 参数

| 参数 | 类型 | 默认 | 说明 |
|---|---|---|---|
| `-Action` | string | —（必填） | `doctor` \| `list` \| `prepare` \| `launch` \| `stop` \| `remove` \| `default`（大小写不敏感） |
| `-Root` | string | `%LOCALAPPDATA%\MindMux\profiles\chatgpt` | 该适配器的 profile 根目录（UI 通常会显式传入） |
| `-Name` | string | — | 实例 id，正则 `^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$`；`prepare/launch/stop/remove` 必填 |
| `-VerifySeconds` | int | `45` | 仅 `launch`：启动后验证等待秒数，范围 1..600 |
| `-Minimized` | switch | 关 | 仅 `launch`：`start "" /min "<exe>"`，减少抢焦点 |

## 4. 输出契约

* **成功**：exit 0；stdout 恰好一行压缩 JSON（无缩进、无额外行）：

  ```
  {"ok":true,"action":"...",...}
  ```

* **失败**：exit 1；stdout 恰好一行：

  ```
  {"ok":false,"action":"<action>","errorCode":"<code>","error":"<message>"}
  ```

* JSON 使用 UTF-8；日志/诊断信息一律**不**写 stdout（`$ProgressPreference` 等静默，cmdlet 输出全部被吞掉）。
* 诊断日志追加到 `<Root>\<id>\launcher.log`（ASCII、每行 `UTC时间 action status=... k=v`、>256KB 轮转为 `launcher.log.1`；**不含账号/token**）。
* PowerShell 参数绑定错误（例如未知参数、`-VerifySeconds abc`）由 pwsh 自己写 stderr 并以非 0 退出，不产生 JSON——宿主应保证传参合法。

## 5. Root 校验（所有 action 先执行）

1. 必须**绝对路径**（否则 `invalid_root`）；
2. 不能是盘符根或共享根（`C:\`、`\\srv\share`）；
3. **纯 ASCII 0x20–0x7E**（任何非 ASCII / 控制字符 → `unsupported_path`；含中文的 workspace 路径会被拒，UI 需保证 root 为 ASCII）；
4. 不含 `%`；不含 `* ? " < > |` 或其它非法路径字符；盘符前缀之外不得有 `:`（ADS）；
5. 已存在时不能是文件；
6. **路径链上任何已存在的分量（含 root 及其上级）不得是 reparse point**（junction / symlink / mount point）→ `reparse_point`；
   profile 目录、`codex-home`、`electron` 同样拒绝 reparse point。
7. root 不存在是允许的（`prepare` 创建；`list` 返回空数组；`launch/stop/remove` 按 profile 不存在处理）。

## 6. Profile id

`^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$`，否则 `invalid_name`；profile 目录恒为 `<Root>\<Name>`，解析后必须仍在 root 前缀内。

## 7. 动作与返回

### 7.1 doctor（只读诊断，不启动任何东西、不建目录）

```json
{"ok":true,"action":"doctor","packageInstalled":true,"packageVersion":"26.1218.6710.0",
 "packageFamily":"OpenAI.Codex_2p2nqsd0c76g0","exe":"C:\\...\\app\\ChatGPT.exe",
 "root":"C:\\...","rootAscii":true,"inPackageLaunchAvailable":true,
 "isolationHooksFound":true,"warnings":[]}
```

* 用 `Get-AppxPackage -Name OpenAI.Codex`（当前用户，多个时取版本最高）解析 `packageVersion` / `packageFamily` / `InstallLocation`；
  `exe = <install>\app\ChatGPT.exe`。
* `isolationHooksFound`：流式扫描 `<install>\app\resources\app.asar`，是否同时存在 ASCII token `CODEX_HOME` 与 `CODEX_ELECTRON_USER_DATA_PATH`（不联网、不解包写盘）。**纯信息字段。**
* `inPackageLaunchAvailable`：当前 pwsh 会话是否有 `Invoke-CommandInDesktopPackage`（没有它无法以包身份启动，是真实能力判断）。
* 未安装包时仍返回 `ok:true, packageInstalled:false, packageVersion:null, exe:null, isolationHooksFound:false`，`warnings` 说明原因。
* `warnings` 还可能包含“root 尚不存在，先运行 prepare”等提示。
* 不再有 `supportedVersion` 字段（版本门禁已按产品要求取消）。

### 7.2 list（只读）

```json
{"ok":true,"action":"list","root":"C:\\...","profiles":[{"name":"acc-1a2b3c","running":true,"pid":1234,"loggedIn":false}],
 "default":{"running":true,"pid":1972,"loggedIn":true}}
```

* 只扫描 root 下**名字匹配 id 正则、且含 `codex-home` 目录**的目录（reparse point 一律跳过）；按名字排序。
* `running`：存在主进程 = `ChatGPT.exe` 且命令行含精确带引号的 `--user-data-dir="<profile>\electron"` 且**不含** `--type=`；`pid` 取按 (CreationDate, ProcessId) 排序的第一个，否则 `null`。
* `loggedIn`：仅检查 `<codex-home>\auth.json` **存在且 Length > 0**；**绝不读取内容**。
* root 不存在 → `profiles: []`。
* `default`（2026-12-29 起）：系统默认实例（原版快捷方式启动、命令行里不引用任何受管 `electron` 目录的 ChatGPT 主进程）。
  `running` / `pid` 来自进程枚举；`loggedIn` 仅检查 `%USERPROFILE%\.codex\auth.json` 存在且 Length > 0（不读内容）。
  它只是列表里的只读信息，**不参与 prepare/launch/stop/remove，也不写入任何默认目录**。

### 7.3 prepare（幂等）

```json
{"ok":true,"action":"prepare","name":"acc-1a2b3c"}
```

* 创建 `<Root>`（缺则建）、`<Root>\<Name>`、`<Root>\<Name>\codex-home`、`<Root>\<Name>\electron`。
* `<codex-home>\config.toml` **不存在才写入** ASCII 内容 `cli_auth_credentials_store = "file"\n`；已存在绝不覆盖。
  （实测：应用首次启动/退出后会在该文件追加自己的 section，但 `cli_auth_credentials_store = "file"` 行保留；再次 prepare 不会覆盖它。）
* 错误：`prepare_failed`、`reparse_point`、`profile_not_directory`、`invalid_name`/`invalid_root`/`unsupported_path`。

### 7.4 launch

请求：`-Action launch -Root <root> -Name <id> [-VerifySeconds n] [-Minimized]`

执行步骤：

1. 校验 root / name；profile 目录必须已存在且含 `codex-home` 与 `electron`（否则 `profile_not_found`）。
2. **每次**用 `Get-AppxPackage` 重新解析安装路径（应用更新换版本目录后无需改代码）；`exe` 不存在 → `package_not_found`。
   **不做版本比较**；`isolationHooksFound=false` 也不拒绝，只在 launcher.log 写一条信息性 note。
3. **每次重写** `<profile>\launch.cmd`（ASCII + CRLF，恰好 4 行）：

   ```
   @echo off
   set "CODEX_HOME=<profile>\codex-home"
   set "CODEX_ELECTRON_USER_DATA_PATH=<profile>\electron"
   start "" [/min ]"<exe>" --user-data-dir="<profile>\electron"
   ```

   写后**立即读回自检**：内容必须逐字符相等且恰好 4 行、两个 `set` 行值非空且等于两个数据目录、start 行带引号 `--user-data-dir`；
   任何不符 → 删除该 cmd、`internal_error`、**绝不触发**。（该自检源于 `incident.md` 的事故。）
4. 若 profile 已在运行（精确匹配主进程存在）→ 再次触发同一 `launch.cmd` 尝试唤起已有窗口，返回：

   ```json
   {"ok":true,"action":"launch","name":"acc-1a2b3c","status":"already-running","pid":1234,"retriggered":true}
   ```

   （`retriggered` 为 false 时附带 `warning`；pid 填已有主进程。）
5. 否则以包身份触发（已实测配方）：

   ```
   Invoke-CommandInDesktopPackage -PackageFamilyName <PackageFamilyName> -AppId App ^
       -Command "$env:SystemRoot\System32\cmd.exe" -Args '/d /c "<profile>\launch.cmd"' -PreventBreakaway
   ```

6. 轮询（0.4s，截止 VerifySeconds，1..600）。**成功条件（AND）**：
   * 存在精确匹配主进程（带引号 `--user-data-dir="<profile>\electron"`，无 `--type=`）；**且**
   * `codex-home` 顶层 与 `electron` 顶层 **各自**至少有一个文件的 `LastWriteTimeUtc >= 启动开始时刻`（两域都必须是新鲜写入，AND 不是 OR）。
     `prepare` 写的 `config.toml` 早于启动开始，**不计入**。

   成功返回：

   ```json
   {"ok":true,"action":"launch","name":"acc-1a2b3c","status":"started","pid":1234,"verified":true}
   ```

7. 失败分支：
   * 超过 VerifySeconds 仍缺任一目录的新鲜写入（或两个都缺）→ **仅终止该 profile 精确匹配的主进程树** → `errorCode:"profile_data_not_isolated"`；
     错误文本给出两目录 fresh 布尔与终止进程数。
   * 曾看到两目录新鲜写入但主进程消失（连续两次 0.4s 轮询均无主进程）→ `errorCode:"launch_failed"`，**不杀任何进程**。
   * `Invoke-CommandInDesktopPackage` 异常 → `launch_trigger_failed`。
   * 其它前置错误：`profile_not_found` / `package_not_found` / `in_package_launch_unavailable` / `unsupported_path`（exe 路径非 ASCII）/ `invalid_verify_seconds`。

### 7.5 stop

```json
{"ok":true,"action":"stop","name":"acc-1a2b3c","status":"stopped","stopped":11}
```

* 只终止**精确匹配该 profile 的主进程树**：主进程 = `ChatGPT.exe` 且 cmdline 含带引号 `--user-data-dir="<profile>\electron"` 且无 `--type=`；
  子树 = 按 `Win32_Process.ParentProcessId` 做 BFS（ChatGPT 子进程、codex.exe、conhost…），自叶向根 `Stop-Process -Force`。
* `status:'stopped'`（`stopped` = 实际终止数，通常 10–12）或 `status:'not-running', stopped:0`（含 profile 目录不存在的情况）。
* 轮询确认主进程消失；若仍有匹配主进程残留 → `stop_failed`。
* **绝不按进程名批量杀、绝不模糊匹配路径**；用户默认实例（无 `--user-data-dir=`）永远不会被匹配。

### 7.6 remove

```json
{"ok":true,"action":"remove","name":"acc-1a2b3c","status":"recycled"}
```

* profile 仍在运行 → `errorCode:"profile_running"`（目录保留）。
* profile / `codex-home` / `electron` 或路径链为 reparse point → `reparse_point`（先拒绝，绝不递归删）。
* 用 `Microsoft.VisualBasic.FileIO.FileSystem.DeleteDirectory(path, OnlyErrorDialogs, SendToRecycleBin)` **移入回收站**；
  确认目录消失后返回 `status:'recycled'`，否则 `remove_failed`。
* profile 不存在 → `profile_not_found`。

### 7.7 default（只读辅助：打开/唤起系统原版 ChatGPT）

```json
{"ok":true,"action":"default","status":"launched","aumid":"OpenAI.Codex_2p2nqsd0c76g0!App"}
```

* 用 `explorer.exe shell:AppsFolder\<PackageFamilyName>!App` 打开（未运行时）或唤起（已运行时）**系统原版** ChatGPT。
* 只作用于默认实例的窗口，不传 isolate 参数、不改写 `launch.cmd`、不触碰 MindMux profile 目录；不会 `stop`/`remove` 默认实例。
* 未安装包 → `package_not_installed`；触发失败 → `launch_default_failed`。

## 8. 错误码

| errorCode | 触发条件 |
|---|---|
| `invalid_action` | Action 为空或不在 7 个动作内 |
| `invalid_name` | Name 为空 / 不匹配 `^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$` / 解析后越界 |
| `invalid_root` | 非绝对路径、盘符/共享根、含 `%`、非法字符、冒号越界、首尾空白、已存在文件 |
| `unsupported_path` | root（或 exe 路径）含非 ASCII（0x20–0x7E 之外）字符 |
| `invalid_verify_seconds` | VerifySeconds 不在 1..600 |
| `reparse_point` | root/profile/数据子目录/路径链上任一分量为 reparse point |
| `profile_not_directory` | profile 路径或数据子目录名被实体文件占用 |
| `profile_not_found` | launch 或 remove 时 profile 目录（或 codex-home/electron）不存在 |
| `package_not_found` | 当前用户未安装 OpenAI.Codex，或安装目录下无 exe |
| `in_package_launch_unavailable` | 当前会话没有 `Invoke-CommandInDesktopPackage` |
| `launch_trigger_failed` | 触发包内 cmd 时抛出异常 |
| `launch_failed` | 两目录均出现新鲜写入但主进程已消失（不杀进程） |
| `launch_default_failed` | `default` 动作调用 explorer/AUMID 打开系统默认 ChatGPT 失败 |
| `profile_data_not_isolated` | VerifySeconds 超时仍未同时满足“主进程存在 + 两目录都有新鲜写入”；已仅终止该 profile 匹配进程树 |
| `stop_failed` | 终止后仍有该 profile 匹配主进程残留 |
| `profile_running` | remove 时 profile 仍在运行 |
| `remove_failed` | 回收站删除失败或删除后目录仍存在 |
| `prepare_failed` | 创建目录/写 config.toml 失败 |
| `internal_error` | 未预期异常；launch.cmd 读回自检失败也用它（且不触发） |

> 已删除的错误码（按“开放多开、不设限制”的产品要求，自 2026-12-29 起不再出现）：
> `unsupported_version`、`isolation_hooks_missing`。`supportedVersion` 字段也已从 doctor 移除。

## 9. 进程匹配 / 终止语义（安全护栏）

* needle 是**完整带引号**子串：`--user-data-dir="<electron 完整路径>"`（OrdinalIgnoreCase 比较），并要求 cmdline **不含** `--type=`。
  这样 `...\p1\electron"` 不会误配 `...\p10\electron"`，也不会匹配任何 Chromium 子进程或默认实例（默认实例无该参数）。
* 主进程 pid = 匹配集中按 (CreationDate, ProcessId) 排序第一个；`list`/`launch(already-running)` 均用此规则。
* 杀树：从匹配主进程出发、按 `Win32_Process.ParentProcessId` 做 BFS 收集全部子孙（排除当前 pwsh 自身 `$PID`），
  逆序（叶→根）`Stop-Process -Force`；随后轮询（100ms，最多 30 次/轮，最多 3 轮）直到匹配主进程消失；返回实际终止数。
* 所有 匹配/终止 入口共用同一规则：`stop`、`launch` 超时的回滚清理、smoke 的兜底清理。

## 10. 日志

`<profile>\launcher.log`（ASCII，追加）：

```
2026-12-28T19:46:51.327Z launch status=triggering
2026-12-28T19:46:57.862Z launch status=started pid=44008 verified=true freshCodexHome=true freshElectron=true
2026-12-28T19:47:16.000Z stop status=stopped stopped=11
```

仅 action / status / pid / 布尔 / errorCode / 计数等；非 ASCII 字符替换为 `?`；不记录账号、token、路径以外的数据。

## 11. 安全边界（绝不做什么）

* 不登录任何账号；**不读取/输出 auth.json 内容**（只 `Exists && Length>0`）；不读 token；不联网。
* 不修改、不结束用户默认 ChatGPT 实例；不读写 `%USERPROFILE%\.codex`、`%APPDATA%\Codex` 等默认数据（测试也只用新建 ASCII 临时根）。
* 不按进程名批量结束进程；不模糊匹配路径；不触碰非本 profile 的进程。
* 不复制/篡改 MSIX 应用本体；不装软件；不改系统设置。
* 根目录及 profile 路径强制 ASCII（包身份上下文里的 cmd 对非 ASCII / junction 路径不可靠）。
* launch.cmd 必须通过读回自检；触发前任何校验失败都不会启动进程。
* remove 只走回收站（可恢复），不直接永久删除。

## 12. 泛化到其它应用（Antigravity / ZCode …）

把 `adapters\chatgpt\launcher.ps1` 复制为 `adapters\<id>\launcher.ps1`，改以下“适配器相关”常量/步骤，其余契约（CLI、JSON、错误码、root/name 校验、精确匹配、AND 新鲜写入、回收站、日志）原样保留：

| 位置（launcher.ps1） | ChatGPT 值 | 新应用需替换为 |
|---|---|---|
| `$script:PackageName` | `OpenAI.Codex` | 目标 MSIX 包名（`Get-AppxPackage` 名） |
| `$script:AppId` | `App` | 包清单里的 AppId |
| exe 相对路径（`Get-CodexPackageInfo`） | `app\ChatGPT.exe` | 目标 exe 相对路径 |
| 资源文件（`AsarPath`） | `app\resources\app.asar` | 目标隔离钩子所在文件（或换成其它钩子探测） |
| `Test-AsarHooks` 的 token | `CODEX_HOME` / `CODEX_ELECTRON_USER_DATA_PATH` | 目标应用的环境变量/参数钩子（仅信息性探测） |
| `launch.cmd` 的 `set` 行 | 两个 CODEX_* 变量 | 目标应用隔离所需的 env + 参数 |
| 进程名 `ChatGPT.exe` | — | 目标主进程名（`Get-ChatGptProcesses` 的过滤） |
| 数据子目录 | `codex-home` / `electron` | 目标两个数据域（fresh 写入 AND 验证用） |
| 初始配置文件 | `codex-home\config.toml`（不存在才写） | 目标配置（若无需则删） |
| 启动触发 | `Invoke-CommandInDesktopPackage`（包身份） | Win32 应用可直接 `Start-Process`（去掉 in_package 检查即可） |
| 默认 `-Root` | `%LOCALAPPDATA%\MindMux\profiles\chatgpt` | `%LOCALAPPDATA%\MindMux\profiles\<id>` |

* `doctor` 沿用同名字段（`packageInstalled/packageVersion/packageFamily/exe/root/rootAscii/inPackageLaunchAvailable/isolationHooksFound/warnings`），无可查项时返回 `null`/`false` 并在 `warnings` 说明，**不得因此阻断**（除 `inPackageLaunchAvailable=false` 这种真实无法启动）。
* 记住：**不设版本白名单、不因 hooks 探测失败拒绝启动**；只保留防串号的运行校验。

## 13. 测试（tests\backend_smoke.ps1）

```
cd MindMux
pwsh -NoProfile -File tests\backend_smoke.ps1              # 默认 -VerifySeconds 50
pwsh -NoProfile -File tests\backend_smoke.ps1 -VerifySeconds 50
```

测试行为：新建唯一纯 ASCII 临时根 `%LOCALAPPDATA%\Temp\mindmux-backend-test-<12hex>`；用隐藏的 child pwsh 逐个调用 launcher
（每次断言 stdout 恰好一行 JSON + 退出码）；失败时保留临时根（`smoke-report.txt`、各 `launcher.log`）并仅按精确 `--user-data-dir` 停止测试进程；成功时删除临时根。

断言（共 **236** 项）覆盖：

1. 参数/校验负路径：相对 root → `invalid_root`；含中文 root → `unsupported_path`；未知 action → `invalid_action`；`../evil` → `invalid_name`；不存在 profile → `profile_not_found`；且都不产生目录。
2. doctor：packageInstalled、packageVersion==当前安装版本、packageFamily、exe 存在、root 归一、rootAscii、inPackageLaunchAvailable、isolationHooksFound 为布尔（信息性）、warnings 为数组。
3. list：空 root → `[]`；prepare 后 2 条、`running:false,pid:null,loggedIn:false`；运行中/停止后状态、pid 对应、`loggedIn:false`。
4. prepare：目录创建、config.toml 精确内容、幂等；已有 config.toml 再 prepare 不被覆盖。
5. launch A（`-Minimized -VerifySeconds 50`）：`started`+`verified:true`；**launch.cmd 恰好 4 行**、`@echo off`、两个 env 非空且等于 profile 两目录、start 行带引号 `--user-data-dir` 与 `/min`、纯 ASCII；
   CIM 独立核对主进程 cmdline；**两目录 top-level 新鲜写入（AND，>= 启动开始时刻）**；codex.exe 子进程参数含 `<profile>\codex-home`、任何引用测试根的进程都不得含默认 `.codex`/`Roaming\Codex`。
6. launch B 与 A 并发：同上断言，两 profile PID 不同，A 仍存活；两者 fresh 写入各自独立成立。
7. 默认 ChatGPT 主实例 PID 集合（无 `--type=` 且无 `--user-data-dir=`）在全部 10+ 检查点（launch 前后、stop 后、remove 后、final）与基线一致。
8. stop A：`status:stopped`、`stopped>=1`；A 主进程消失、B 仍以原 pid 运行；再 stop A → `not-running, stopped:0`。
9. remove 运行中的 B → exit 1 `profile_running`，目录与进程保留。
10. **持久化重开**：记录 A 两数据域递归文件数（codex-home=311、electron=1018）与全部顶层非空文件名 → stop A → 重新 launch A：
    `started/verified`、新 pid、主进程 cmdline 仍是同一个 `--user-data-dir="<A>\electron"`；两域递归文件数不减少（311→311、1018→1045）；
    顶层文件全部仍在；`electron\Local State`、`codex-home\config.toml` 仍在且 config.toml 仍含 `cli_auth_credentials_store = "file"`。
11. stop A、remove A（recycled，目录消失）、stop B、remove B（recycled）、list → `[]`；final 无任何非 pwsh 进程引用测试根、默认 PID 集合不变；成功时临时根已删除。

### 实测结果（最终）

| 运行 | 时间 (UTC) | 结果 | 用时 |
|---|---|---|---|
| 第 1 次（归因断言版） | 2026-12-28T19:45:21Z | **236/236 PASS**，exit 0 | 65.3s |
| 第 2 次（最终，全新 root） | 2026-12-28T19:46:40Z → 19:47:42Z | **236/236 PASS**，exit 0，`SMOKE PASS` | 62.1s |

最终运行（19:46:40Z 起，临时根 `…\Temp\mindmux-backend-test-beb12f97c972`，结束后已删除）关键实测值：

* 默认 ChatGPT 主实例：main PID 集合 `{1972}`，全部检查点前后一致；测试期间 ChatGPT.exe 总数 12（1 main + 11 child）。
* `launch smoke_a -Minimized -VerifySeconds 50` → `{"ok":true,...,"status":"started","pid":44008,"verified":true}`；
  fresh 写入：codex-home 最新 19:46:57.86Z、electron 最新 19:46:54.87Z（启动开始 19:46:51.33Z）。
* `launch smoke_b`（A 运行中）→ `status:started, pid:32376, verified:true`；fresh：codex-home 19:47:08.16Z、electron 19:47:04.87Z（开始 19:47:01.15Z）；与 A PID 不同。
* `list`：A `running:true pid:44008`、B `running:true pid:32376`、`loggedIn:false`。
* A 数据（stop 前）：codex-home 311 文件、electron 1018 文件；顶层非空文件 19 + 5 个（`config.toml`、`.codex-global-state.json`、`Local State` 等，重开后全部仍在）。
* `stop smoke_a` → `status:stopped`（stopped 10–11）；B 仍在（pid 32376）；`list`：A `running:false, pid:null`。
* `remove smoke_b`（运行中）→ exit 1 `{"ok":false,...,"errorCode":"profile_running",...}`。
* 重新 `launch smoke_a` → `status:started, pid:43092, verified:true`（新 pid），cmdline 的 `--user-data-dir` 仍是同一个 `<A>\electron`；
  重开后文件数 codex-home 311（不减少）、electron 1045（不减少）；`config.toml` 512B 且仍含 `cli_auth_credentials_store = "file"`（应用自己追加了 sections）。
* 期间每次归因检查：引用测试根的进程均只指向 `<root>\smoke_a|smoke_b` 下的 `codex-home`/`electron`，**没有**任何进程引用 `C:\Users\Administrator\.codex` 或 `C:\Users\Administrator\AppData\Roaming\Codex`；profile 的 `codex.exe`（app-server）参数均指向各自 `codex-home`。
* 结束时 `remove` 两个 profile 均 `status:recycled`；`list` → `[]`；临时根 `removed=True`；无残留 ChatGPT/codex 进程（仅默认 1972 及原 11 子进程、2 个默认 codex.exe）。

> 说明：更早一版 smoke 曾用“默认 `~/.codex` / `%APPDATA%\Codex` 顶层快照必须完全不变”作为断言（238→232 项）。
> 运行发现**用户默认实例自己在活动**：它在空闲时也会周期性改写 `~/.codex\logs_2.sqlite-wal`（约 150s）与 `~/.codex\codex-global-state.sqlite`（不定期），
> 该断言对用户活动敏感。经队长确认改为“归因断言”（测试根进程绝不指向默认路径 + 默认 main PID 集合不变），不再要求默认数据 mtime 不变。
> 同时确认：应用会在启动/退出时**改写 profile 内 `config.toml`（追加自己的 sections）**，但保留 `cli_auth_credentials_store = "file"` 行 —— 已验证 prepare/launch/stop/relaunch 全程该行仍在。

## 14. 已知限制 / 未验证项

* `launch` 的 `already-running` 分支（再次触发唤起已有窗口）已实现但**未纳入 smoke 自动断言**；`retriggered=true` 是否真的把窗口提到前台未验证（executor-2 也标注 second-instance 唤醒未测）。
* `-Minimized` 的 `/min` 在历史探针中出现过偶尔不生效（窗口未最小化）；不影响隔离验证。
* 依赖未公开环境变量 `CODEX_HOME` / `CODEX_ELECTRON_USER_DATA_PATH`；App 更新若改名，`doctor.isolationHooksFound` 会变 false（信息性），
  launch 仍继续（按产品要求不阻断）——届时超时后会自动 `profile_data_not_isolated` 回滚该 profile 的进程树，不会污染默认数据。
* 仅支持当前用户已安装的 MSIX 包；非 MSIX 分发方式不支持。
* 非 ASCII 的 root 被拒（`unsupported_path`）；UI 必须选 ASCII 根（默认 `%LOCALAPPDATA%\MindMux\profiles\chatgpt` 满足）。
* 未构造旧版本/假版本拒绝测试（版本门禁已取消）；未测试多用户/管理员/服务会话。
* `remove` 走回收站：每次回收会在回收站留下 `mindmux-backend-test-*` 条目（产品行为，未自动清空回收站）。
