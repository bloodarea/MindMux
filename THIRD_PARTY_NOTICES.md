# Third-Party Notices / 第三方声明

MindMux（MindMux）自身源代码以 MIT License 发布，见 [`LICENSE`](LICENSE)。

## 启动思路与安全设计参考

ChatGPT（OpenAI.Codex）适配器的启动方法、环境变量方案、双数据域校验与进程精确归属思路，参考并改编自：

- **tandem-chatgpt-desktop** — Copyright (c) 2026 Jiahao Zhang — MIT License
  https://github.com/jiahaozhang2025/tandem-chatgpt-desktop

其 MIT 许可全文如下：

```
MIT License

Copyright (c) 2026 Jiahao Zhang

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

其它仅作产品/界面/调研参考、没有直接复制代码的项目：

- `kociden/chatgpt-switcher`（MIT）— 账号选择器与托盘交互思路参考
- `AI-Native-Lab/chatgpt-multi-accounts`（MIT）— 目录隔离与适配范围参考

## 界面代码：CC Switch

`web/` 中的前端界面直接复用并改编自 **CC Switch**（https://github.com/farion1231/cc-switch ）：

- 设计 token 与全局样式：`src/index.css`、`tailwind.config.cjs` 的色板 / 字号 / 圆角 / 阴影
- UI 基础组件：`button`、`badge`、`dialog`、`dropdown-menu`、`input`、`label`、`notice`、`tooltip`、`hover-tip`、`sonner`、`alert`、`overlay-animation-guard`
- 应用图标：`src/icons/extracted/openai.svg`（ChatGPT/Codex 图标，落在 `web/src/assets/openai.svg`；另 `chatgpt.svg` 亦一并复制备用）
- 布局 / 交互：`AppPageHeader`、`WindowControls`、侧栏的展开收起与行样式、`ConfirmDialog` 与 `ProviderCard` / `ProviderEmptyState` 的结构与类名
- 前端工具：`lib/utils.ts`、`lib/platform.ts`、`lib/toast.ts`、`lib/inputModality.ts`、`theme-provider.tsx`

MindMux 侧按自己的业务（多应用适配器 + 隔离实例）改写了数据层、文案和页面组合；CC Switch 后端（Tauri commands / Rust 业务）与它的其它页面没有被复制。

CC Switch 以 MIT License 发布，Copyright (c) 2025-2026 Jason Young：

```
MIT License

Copyright (c) 2025-2026 Jason Young

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## 构建/分发中包含的第三方运行库

`dist/MindMux/` 由三部分组成：Tauri 2 外壳（Rust 编译的 `MindMux.exe`，内嵌 Vite 前端产物）、PyInstaller 6.x 打包的 Python 桥接服务（`bridge/mindmux-bridge.exe` + `_internal/`）以及适配器脚本。包含（或通过系统提供）：

- **CPython 3.13** — Python Software Foundation License Version 2
- **PyInstaller bootloader** — GPL-2.0-or-later，附带允许将打包应用以其它许可证分发的 bootloader exception
- **Flask / Werkzeug / Jinja2 / MarkupSafe / itsdangerous / click / blinker** — BSD-3-Clause（桥接服务）
- **Tauri 2 / Wry / TAO / WebView2 loader** — Apache-2.0 / MIT；页面由系统 **Microsoft Edge WebView2 Runtime** 渲染
- **React 18 / React DOM / TanStack Query / Radix UI / Lucide / Sonner / Tailwind CSS / Vite / TypeScript** — MIT（前端依赖；构建产物已打包进 `MindMux.exe`，源码与许可证见 `node_modules/` 各自包）

对应的许可证文本随这些组件在上游项目中提供（`package-lock.json` / `src-tauri/Cargo.lock` 锁定了版本）；若将 `dist/MindMux/` 单独再分发，请同时保留本声明与上述上游许可信息。

## 商标

ChatGPT、OpenAI、Codex 是 OpenAI 的商标或产品名；Antigravity、Google 是 Google LLC 的商标；ZCode、Z扣及任何其它应用名称/商标归各自权利人所有。本工具为非官方独立项目，不隶属于、也不代表上述任何公司。
