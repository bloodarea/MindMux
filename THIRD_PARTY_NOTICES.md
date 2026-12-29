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

## 构建/分发中包含的第三方运行库

`dist/MindMux/` 由 PyInstaller 6.x 打包，包含（或通过系统提供）：

- **CPython 3.13** — Python Software Foundation License Version 2
- **Tcl/Tk** — Tcl/Tk License（BSD 风格）
- **PyInstaller bootloader** — GPL-2.0-or-later，附带允许将打包应用以其它许可证分发的 bootloader exception

对应的许可证文本随这些组件在上游项目中提供；若将 `dist/MindMux/` 单独再分发，请同时保留本声明与上述上游许可信息。

## 商标

ChatGPT、OpenAI、Codex 是 OpenAI 的商标或产品名；Antigravity、Google 是 Google LLC 的商标；ZCode、Z扣及任何其它应用名称/商标归各自权利人所有。本工具为非官方独立项目，不隶属于、也不代表上述任何公司。
