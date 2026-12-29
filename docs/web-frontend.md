# MindMux 前端（Tauri 2 + React + TypeScript + Tailwind）

> 2026-12-29 起，MindMux 的界面层从「Tkinter 自绘」换成与 [CC Switch](https://github.com/farion1231/cc-switch)（MIT）同一套前端技术栈，
> 并直接复用它的设计 token、基础组件、页头/侧栏/卡片的样式布局与交互；只有数据层和业务文案按 MindMux 的「多应用 · 多实例」语义改写。

![MindMux 主界面](screenshots/main.png)

## 1. 架构

```
┌──────────────────────── Tauri 外壳（src-tauri，Rust）────────────────────────┐
│  MindMux.exe                                                                 │
│   ├─ 启动时选一个空闲回环端口，拉起 Python 桥接服务                           │
│   ├─ 命令 api_request(method, path, body) ── 转发到 127.0.0.1:<port>          │
│   └─ 退出时结束桥接子进程                                                     │
│                                                                              │
│  ┌──────────── 内嵌 WebView2（web/dist，由 Tauri 打包进 exe）────────────┐   │
│  │ React 18 + TypeScript + Vite 7 + Tailwind 3 + Radix UI               │   │
│  │ @tanstack/react-query（列表 2.5s 轮询）· lucide-react · sonner         │   │
│  │ App.tsx → Sidebar / AppPageHeader / InstanceCard / Notice / Dialogs   │   │
│  └───────────────────────────────────────────────────────────────────────┘   │
└──────────────────────────────────────────────────────────────────────────────┘
              │ IPC（结构化 JSON，只允许 /api/*）
              ▼
┌──────────── Python 桥接服务（src/web_bridge.py，Flask，仅监听 127.0.0.1）────┐
│  复用 src/ui_model.py / src/adapter_model.py 的全部校验与安全护栏             │
│  └─ 调用 adapters\<id>\launcher.ps1（PowerShell 7）· 读写 profile.json        │
└──────────────────────────────────────────────────────────────────────────────┘
```

- 分发形态：`dist\MindMux\MindMux.exe` + `dist\MindMux\bridge\mindmux-bridge.exe`（PyInstaller onedir，旁有 `_internal\`）+ `dist\MindMux\adapters\`。
- 后台逻辑没有重写：桥接层只做「路由 + JSON 序列化 + 统一错误结构」，校验、实例过滤、进程隔离、回滚都继续走 `ui_model.py` 和原来的 `launcher.ps1`。
- 旧的 Tkinter 界面（`src/app.py`）仅保留给历史测试脚本，不再进入分发包，也不再是产品入口。

## 2. 复用的 CC Switch 前端代码

CSS 变量（`--bg-app / --bg-sidebar / --bg-subtle / --bg-selected / --action-* / --success-* / --warning-* / --danger-*` 等）与组件类名完全沿用 CC Switch v7 设计系统。

| 文件 | 来源 / 说明 |
| --- | --- |
| `web/src/index.css` | CC Switch `src/index.css` 整份复用（暗色主题、滚动条、焦点环、`.scroll-stable` 等） |
| `web/tailwind.config.cjs` | 复用 CC Switch 的色板、字号角色、圆角/阴影 token（仅把 content 指向 `web/src`） |
| `web/src/assets/openai.svg` | CC Switch `src/icons/extracted/openai.svg`（ChatGPT/Codex 应用图标），内联成 `<OpenAIMark>`，侧栏 / 页头 / 实例卡片 / 默认实例卡片统一使用 |
| `web/src/components/ui/*` | 原样复用 `button`、`badge`、`dialog`、`dropdown-menu`、`input`、`label`、`notice`、`tooltip`、`hover-tip`、`sonner`、`alert`、`overlay-animation-guard` |
| `web/src/lib/utils.ts` `platform.ts` `toast.ts` `inputModality.ts` | 原样复用（`cn`、拖拽区域常量、去重 toast、键盘/指针模态判断） |
| `web/src/components/theme-provider.tsx` | 复用主题切换逻辑（去掉了 Tauri 侧的 `set_window_theme` invoke） |
| `web/src/components/shell/AppPageHeader.tsx` | 原样复用（52px 页头、可拖拽区域、窗口按钮插槽、`WindowControlsContext`） |
| `web/src/components/shell/WindowControls.tsx` | 按 MindMux 文案改写的中文版（最小化 / 最大化 / 关闭，复用同一套样式与 Tauri window API） |
| `web/src/components/shell/Sidebar.tsx` | 沿用 CC Switch 侧栏的布局/类名/收起逻辑（200px ↔ 52px 图标轨、窄于 960 自动收起），数据改为 MindMux 适配器列表与 4 个全局动作 |
| `web/src/components/providers/InstanceCard.tsx` | 沿用 CC Switch `ProviderCard` 的结构与类名（`rounded-panel border ... hover:shadow-v7-sm`、32px 图标框、chip、neutral 主操作 + 纯图标次操作 + `⋯` 菜单），字段换成实例的 label / 运行状态 / 凭据状态 |
| `web/src/components/providers/DefaultInstanceCard.tsx` | 「系统默认实例」只读卡片：显示原版 ChatGPT 的运行/凭据状态，仅提供「显示窗口 / 打开」，不提供重命名/关闭/删除 |
| `web/src/components/providers/StateViews.tsx` | 空状态、错误状态、加载状态，版式对齐 CC Switch `ProviderEmptyState` |
| `web/src/components/providers/DefaultInstanceBar.tsx` | v8：系统默认实例的紧凑浅灰提示条（显示器图标 + 单行说明 + 运行状态 + 显示窗口/打开） |
| `web/src/components/SettingsDialog.tsx` | v8：设置弹窗，收拢「检查环境」与「当前应用数据目录」两个低频入口 |
| `web/src/components/dialogs.tsx` | 新建/重命名输入框与确认框，复用 CC Switch `ConfirmDialog` 的图标标题、`DialogHeader/Footer` 结构与按钮顺序 |

与 CC Switch 产品本身的差异只在业务层：MindMux 没有「供应商 / 模式 / 路由」概念，侧栏的应用项来自 `adapters/`，卡片是隔离实例而不是 API 供应商；因此没有搬 CC Switch 的 MCP、技能、会话、设置等页面，也没有搬它调用 Tauri 后端的那几百个命令。

品牌资产不属于 CC Switch 复用：侧栏品牌标志、窗口/任务栏图标与 favicon 使用作者设计的「折叠分面 · Split Prism」**彩色渐变版**（从设计稿裁出的母版与完整方案见 [`docs/brand/README.md`](brand/README.md)）；ChatGPT 应用项与页头仍用 CC Switch 的 `openai.svg`，账号卡片用 lucide `UserRound`，系统默认实例用 lucide `Monitor`。

### v8 界面精简（按用户视觉反馈）

- **不再重复应用图标**：OpenAI 图标只留在侧栏当前应用项与页头（DOM 内共 2 处）；托管实例卡片统一用账号 SVG 图标（lucide `UserRound`），配以各自配色的淡色底，右下角叠状态圆点（绿=运行中、灰=未运行），不再显示「● 运行中/未运行」胶囊；凭据状态并入副标题一行（`acc-xxxx · 创建于 … · 暂无本地凭据`，浅灰 `fg-3`）。
- **默认实例降噪**：一条 `bg-subtle` 的紧凑提示条替代原来的分组标题 + 大卡片，使用低饱和度 `Monitor` 图标与单行「原版快捷方式 · 默认数据目录」，去掉重复的「未受 MindMux 管理」标签。
- **卡片密度**：卡片内容高度压到约 52px（`min-h-[52px] py-1.5`），去掉左侧拖拽占位留白；窗口达到 `xl`（≥1280px）时实例列表切换为 2 列网格，默认宽度仍为单列。
- **侧栏精简**：应用项去掉重复的 `itemNoun`（「账号」），改为显示当前应用中 `运行中/总数`（如 `0/2`）；删除「适配器目录」「接入新应用」「重新扫描」入口（应用由开发者定义），把「重新扫描」合并进底部「刷新」；低频的「检查环境」「数据目录」收进「设置」弹窗。侧栏最终只保留：应用列表 → 设置 → 刷新。
- **动效**：侧栏展开/收起时 `width` 200↔52 过渡 200ms，同时行内文字/数量通过 `max-width + opacity` 淡出淡入；toast 改到右下角、默认留存 3000ms，`sonner` 的 unstyled 样式补充 `mm-toast-in` / `mm-toast-out` 淡入淡出（使用独立 `translate` 属性，避免覆盖 Sonner 堆叠定位），并尊重 `prefers-reduced-motion`。
- **检查环境反馈**：手动点击「设置 → 检查」后，按结果弹出 toast：通过=绿色 `环境检查通过：<状态>`（3s）；未通过/失败=红/黄提示 + 原因（4.5s）；初始自动检查不打扰。

## 3. 桥接 API（`src/web_bridge.py`）

全部返回 HTTP 200 + `{ok: true/false, ...}`；失败时带统一 `error = {code, message, friendly, detail}`（`friendly` 直接是中文可展示文案，`detail` 是原始错误摘要）。

| 方法 & 路径 | 作用 |
| --- | --- |
| `GET /api/health` | 健康检查 |
| `GET /api/adapters` | 扫描适配器目录：`adapters / errors / adaptersDir / adaptersMissing` |
| `GET /api/adapters/<id>/doctor` | 运行环境检查，返回 `view = {state, pillText, pillLevel, canOpen, canCreate, notices}` |
| `GET /api/adapters/<id>/profiles` | 后台 `list` → `load_managed_profiles` → `{root, profiles, metas, summary}` |
| `POST /api/adapters/<id>/default/open` | 打开/唤起系统默认（原版）ChatGPT（`explorer shell:AppsFolder\<包族>!App`），不进入隔离目录、不修改其数据 |
| `POST /api/adapters/<id>/profiles` | 新建实例 `{label, launch}`：`prepare` → 写 `profile.json`（失败回滚）→ 可选 `launch` |
| `POST /api/adapters/<id>/profiles/<pid>/open` | 启动/唤起实例 |
| `POST /api/adapters/<id>/profiles/<pid>/stop` | 关闭实例进程树 |
| `PATCH /api/adapters/<id>/profiles/<pid>` | 重命名（只改 `profile.json` 的 `label`） |
| `DELETE /api/adapters/<id>/profiles/<pid>` | 删除实例（后台移入回收站 + 清理元数据） |
| `POST /api/open-dir` | 打开 `adapters` / `root` / `profile` 目录（pid 会做合法性校验） |

`profiles` 返回里另有 `defaultInstance = {running, pid, loggedIn}`：由 `launcher.ps1 list` 检测「命令行不引用任何受管 electron 目录」的 ChatGPT 主进程得出；`loggedIn` 只检查默认 `%USERPROFILE%\.codex\auth.json` 是否存在且非空，不读取内容。前端把它单独渲染成「系统默认实例」只读卡片，不会混入受管实例的打开/关闭/删除逻辑。

安全边界：
- 只监听 `127.0.0.1`；`before_request` 校验 Host 必须是 `127.0.0.1` / `localhost`（防 DNS rebinding）；CORS 只允许 Vite 调试源 `http://localhost:3000` / `http://127.0.0.1:3000`。
- Rust 的 `api_request` 只接受 `/api/` 前缀和 GET/POST/PATCH/DELETE；用 `async + spawn_blocking` 转发，PowerShell 长操作不会卡住窗口主线程。
- `pid` 只接受 `acc-xxxxxxxx` 形式的合法 id；目录打开接口只接受白名单类型并校验目标在受管目录内。

## 4. 开发 / 构建 / 测试

环境：Node.js 20+（npm）、Rust 1.85+（MSVC Build Tools，Tauri 2）、Python 3.13（Flask、PyInstaller、Pillow）、PowerShell 7（ChatGPT 适配器）、WebView2 Runtime（Windows 自带/随系统更新）。

```powershell
# 安装前端依赖
npm install

# 浏览器里单独调前端（Vite 代理 /api → 127.0.0.1:17890）
python src\web_bridge.py --port 17890
npm run dev:web                      # http://localhost:3000

# Tauri 开发模式：Rust 自动用 `python src\web_bridge.py --port <随机空闲端口>` 拉起桥接
npm run dev

# 一键构建（前端 → 桥接 exe → Tauri release → 组装 dist\MindMux）
pwsh -NoProfile -ExecutionPolicy Bypass -File build.ps1

# 测试
python -m pytest tests\test_web_bridge.py -q      # 桥接 API（mock 后台，8 项）
python -m pytest tests\test_ui_model.py -q        # 后台逻辑（110 项）
```

## 5. 已验证结果（2026-12-29）

| 检查 | 结果 |
| --- | --- |
| `npm run build:web`（`tsc --noEmit` + `vite build`） | **通过**；1824 modules，`web/dist` 产出约 446 KB JS / 38 KB CSS |
| `pytest tests/test_web_bridge.py -q` | **8 passed**（适配器扫描、doctor、完整实例生命周期、错误/回滚、目录校验、默认实例打开） |
| `pytest tests/test_ui_model.py -q` | **110 passed**（原后台逻辑回归） |
| `build.ps1` 完整构建 | **OK**：`dist/MindMux/MindMux.exe`（8.65 MB）、`bridge/mindmux-bridge.exe`（5.21 MB，目录 22.19 MB）、`adapters/chatgpt` |
| 真实 Tauri 窗口（`dist/MindMux/MindMux.exe` + 打包桥接） | **通过**：正常渲染适配器/实例列表、环境状态胶囊、自绘窗口按钮；关闭窗口后 `MindMux.exe` 与 `mindmux-bridge.exe` 均退出 |
| WebView2 CDP 真实鼠标事件验证窗口按钮 | **通过**：最大化后视口 1000×650 → 1920×1032，点击关闭后两个进程均结束 |
| ChatGPT 图标 / 系统默认实例 | **通过**：复用 CC Switch 的 `openai.svg`（v8 后只在侧栏应用项与页头显示，共 2 处）；真实环境 `launcher.ps1 -Action list` 返回 `default = {running:true,pid:1972,loggedIn:true}`，界面显示「系统默认实例」提示条；`-Action default` 打开/唤起原版 ChatGPT 返回 `aumid` 成功 |
| 浏览器（Vite + mock 后端）交互走查 | 新建/新建并打开/重命名（含空名校验）/侧栏收起展开/切换适配器/空状态/菜单 均通过 |
| v8 视觉精简（真实 Tauri + WebView2 CDP 鼠标事件） | **通过**：侧栏文本只剩「MindMux / ChatGPT 0/2 / 设置 / 刷新」；DOM 内 OpenAI 图标 2 个；卡片为统一的账号 SVG 图标（淡色底区分账号）且凭据并入副标题；侧栏 `transition-duration: 0.2s`（nav=width，文字=max-width,opacity），收起/展开实测宽度 52↔200；设置弹窗只含「检查环境 / ChatGPT 数据目录」；点击检查后右下角出现 `环境检查通过：ChatGPT 已安装 · v26.1218.6710.0` toast（`animation: mm-toast-in 0.24s`，right=24, bottom=24），约 3.1s 后自动消失 |
| 真实 ChatGPT 多开（打包 `mindmux-bridge.exe` + 真实 launcher，`MINDMUX_TEST_MINIMIZE=1`） | **PASS（2026-12-29 16:58–16:59）**：创建并同时打开两个临时实例 A/B → 与默认实例三者并存（PID 42132 / 53316 / 1972），进程命令行分别带各自 `--user-data-dir="…\<pid>\electron"`，两实例的 codex-home / electron 均有新鲜写入、互不共用；仅关闭 A 时 B 与默认实例继续运行；关闭并删除 A/B 后，受管账号仍为原有「账号 1/账号 2」，默认实例 PID 不变，无临时目录残留。证据：[`verification-multiopen.json`](verification-multiopen.json) |

## 6. 已知边界

- 窗口框架与 CC Switch 一样在 Windows 上关闭系统边框、使用自定义窗口按钮；页面仍由 WebView2（系统运行时）渲染，不额外打包浏览器。
- 仅做了浅色/深色 token 与主题初始化，没有做 CC Switch「设置 → 外观」里的主题切换页（MindMux 的设置面不在本次范围）。
- CC Switch 的其它页面（MCP、会话、用量、供应商表单等）没有对应功能，因此未复刻；当前 1:1 对齐的是它「应用页 = 侧栏 + 页头 + 通知槽 + 分组标题 + 卡片列表 + 弹窗」的主界面。
- Tauri 安装包（MSI/NSIS）未配置：`bundle.active = false`，分发采用便携目录（与旧版一致）。如需安装器可在 `src-tauri/tauri.conf.json` 打开 bundle 并补图标/许可证配置。
