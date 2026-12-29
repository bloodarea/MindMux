# MindMux 品牌视觉（Split Prism · 折叠分面）

设计稿由项目作者提供（2026-12-29）：[`mindmux-brand-sheet.jpg`](mindmux-brand-sheet.jpg)（2688×1512 原始分辨率）。

## 当前使用

| 资产 | 来源 / 用途 |
| --- | --- |
| `src/assets/brand-split-prism.png` | 从设计稿「彩色渐变版」裁出的透明底棱镜 mark（512px，四周 4% 留白）；差分与去白边后制的母版，供其它界面/宣传场景使用 |
| `src/assets/brand-app-icon.png` | 1024px 应用图标：白色圆角方形底板 + 彩色渐变棱镜（设计稿 01 区的核心应用图标样式） |
| `src/assets/icon.png` / `icon.ico` | 由应用图标母版缩出（旧 Tk 窗口图标 / 通用图标位置） |
| `src-tauri/icons/*` | Tauri 窗口、任务栏与 exe 资源图标（32/128/256 与多尺寸 ico） |
| `web/src/assets/logo.png` | 侧栏品牌标志（128px 白底圆角图标，22px 展示） |
| `web/src/assets/favicon.png` | 浏览器 favicon（64px） |
| `docs/brand/mindmux-app-icon-1024.png`、`mindmux-mark-512.png` | 留档 / 对外使用母版 |

## 品牌色（取自设计稿）

| 用途 | 色值 |
| --- | --- |
| 主色 · 品牌青 | `#117870` |
| 辅色 · 极光蓝 | `#1A82A0` |
| 渐变 · 棱镜紫蓝 | `#5B52A3` |
| 深色 · 暗夜黑 | `#111827` |
| 背景 · 纯白 | `#FFFFFF` |

## 留档的其他方案

设计稿里包含的其它方案全部保留在原始设计稿 [`mindmux-brand-sheet.jpg`](mindmux-brand-sheet.jpg) 中，未覆盖/未删改，后续需要时可再矢量化：

- 01 核心应用图标：品牌原色版（Brand Teal）、**彩色渐变版（Vibrant Multi-Color，本次主用）**、极简纯黑版（Pure Black）、反白深色版（Reverse White on Dark）
- 02 水平/垂直组合 Logo：横版、深色横版、页头横版、竖版组合徽标
- 03 基础规范：色板、favicon 浏览器徽标、线框单色版（Stencil）、桌面客户端应用示例

应用内的 UI 设计 token（侧栏灰底、橙色主操作、圆角等）仍沿用 CC Switch v7 风格；品牌色 `#117870 / #1A82A0 / #5B52A3` 只用于品牌图标本身，不在界面里大面积铺色。
