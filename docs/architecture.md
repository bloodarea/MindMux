# 架构与扩展点

> **历史文档（2026-12-29 更新）**：下面的 ASCII 图描述的是旧 **Tkinter** 入口；当前分发形态是 `MindMux.exe`（Tauri 2 外壳，内嵌 React 前端）+ `bridge\mindmux-bridge.exe`（Python 桥接）+ `adapters\`，`src/ui_model.py`、`src/adapter_model.py`、`adapters/` 的职责与契约保持不变。新前端架构见 [`web-frontend.md`](web-frontend.md)。

```text
MindMux.exe（PyInstaller onedir，Tkinter）
  ├─ src/app.py             界面、对话框、异步操作、会话缓存、轮询
  ├─ src/ui_model.py        纯逻辑：实例元数据/错误分类/后台客户端
  ├─ src/adapter_model.py   适配器扫描、manifest 校验、每应用数据根
  └─ adapters/              exe 同级的应用插件目录（不打包进 exe）
       ├─ chatgpt/adapter.json
       ├─ chatgpt/launcher.ps1
       └─ _template/       模板，被扫描器忽略

每个适配器会话 AdapterSession
  ├─ adapter      应用描述（名称、itemNoun、accent、backend 路径……）
  ├─ client       BackendClient：调用本适配器的 PowerShell 后台
  ├─ doctor       安装/启动能力/隔离钩子诊断（仅信息）
  ├─ profiles     后台 list 返回的实例 + 本工具 profile.json 的显示名
  └─ flash        当前应用的提示条（各应用缓存互不干扰）

每个实例 profile（默认 %LOCALAPPDATA%\MindMux\profiles\<adapter>\<acc-6hex>）
  ├─ profile.json  {label, created}         显示元数据，不参与隔离
  ├─ codex-home/   CODEX_HOME（登录/状态）
  ├─ electron/     CODEX_ELECTRON_USER_DATA_PATH + --user-data-dir（缓存/单实例锁）
  ├─ launch.cmd    每次启动重新生成并由后台精确回读自检
  └─ launcher.log  仅 ASCII、无账号内容的操作日志
```

## 一次“打开”的调用链

1. 用户在主界面点击某实例的打开/显示窗口。
2. `MindMuxApp.open_profile` 把动作放到后台线程，调用 `BackendClient(adapter, root).launch(id)`。
3. `adapters/<id>/<backend> -Action launch -Root <root> -Name <id> -VerifySeconds 50 [-Minimized]` 启动 PowerShell 7。
4. ChatGPT 适配器解析当前 `Get-AppxPackage OpenAI.Codex` 的安装路径，重写 `launch.cmd`（4 行、ASCII、CRLF），回读逐字符校验。
5. 若没有精确匹配的本实例主进程，就通过 `Invoke-CommandInDesktopPackage -PackageFamilyName … -AppId App -Command cmd.exe -Args '/d /c "<launch.cmd>"' -PreventBreakaway` 在包身份内运行 `launch.cmd`。
6. 后台轮询主进程与本实例两套目录的新鲜写入；两者都满足才返回 `{ok:true,status:'started',verified:true}`。超时则只结束本实例精确匹配的进程树并返回 `profile_data_not_isolated`。
7. 界面在操作结束后刷新列表，并根据结果显示成功提示或可读错误对话框。

同一 profile 已在运行时，适配器再次触发同一启动命令并返回 `already-running`，不会创建第二个主进程。

## 为什么是“适配器”，而不是给每个应用加 if

- 应用差异（发现 exe、环境变量名、是否走 MSIX、哪些目录算证据、进程怎么归属）全部关在适配器后台里。
- 主界面只认 `adapter.json` 与通用后台契约（`doctor/list/prepare/launch/stop/remove` + 一行 JSON）。新增应用只需增加 `adapters/<id>/` 并在界面点“重新扫描”/重启，不需要改 `app.py`。
- 每个适配器有自己的 profiles 根、会话缓存、启动命令参数和错误提示中的应用名；切换应用不会混用列表或目录。

## 数据隔离与界面状态

- 界面只展示 `<adapter root>/<acc-6位hex>/profile.json` 存在的受管实例，不收养任意目录。
- “已有本地凭据 / 暂无本地凭据”仅来自后台 `list` 中 `loggedIn`（对应实例凭据文件是否存在且非空），UI 明确标注“实际登录状态以应用窗口为准”。
- 运行状态来自精确用户数据目录匹配的进程；手动把 ChatGPT 指向别的数据目录不会污染本工具列表。
- 删除是后台 `remove` 的语义：实例仍在运行时拒绝；否则移入回收站；界面最后移除本工具的 `profile.json`。

## 扩展一个新应用时的边界

- 只复制适配器目录，不修改共享源码。
- 后台 stdout 只能输出一行 JSON，所有诊断写日志/错误对象；错误码必须让界面可映射为清晰中文。
- 隔离必须覆盖“登录凭据 + 会话/配置 + 窗口/缓存”；不能只换缓存目录却让凭据存在全局位置。
- 失败回滚只能动本实例精确可归属的路径/进程。其它应用的进程匹配策略需要自己严格设计，不能按进程名误杀。
