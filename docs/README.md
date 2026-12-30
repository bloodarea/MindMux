# MindMux 公开文档

本目录面向使用者、适配器开发者与贡献者，描述当前已实现的公开行为与稳定约定。版本号规则见 [`SEMANTIC.md`](../SEMANTIC.md)，README 入口见 [`README.md`](../README.md)（[中文](../README.zh.md)）。

## 使用

| 文档 | 内容 |
| --- | --- |
| [`update-pipeline.md`](update-pipeline.md) | 启动器架构、自助升级流程、发布脚本与安全边界 |
| [`compatibility.md`](compatibility.md) | 其它桌面应用能否做目录级多开的评估结论 |

## 开发与接口

| 文档 | 内容 |
| --- | --- |
| [`architecture.md`](architecture.md) | 整体架构；历史图描述旧 Tkinter 入口，当前分发形态见文件头部说明 |
| [`backend-contract.md`](backend-contract.md) | 适配器后台契约：动作、返回结构、错误码与安全要求 |
| [`web-frontend.md`](web-frontend.md) | Tauri + React 前端架构、CC Switch 复用清单、桥接 API、开发与验证 |
| [`update-pipeline.md`](update-pipeline.md) | 组件目录、`version.json` 安装契约、`pending.json` / `applied.json` 状态文件 |
| [`tasks.md`](tasks.md) | 本地异步任务协议、任务记录、跨进程日志与保留策略 |

## 验证与记录

| 文档 | 内容 |
| --- | --- |
| [`verification-integration.md`](verification-integration.md) | 真实后台与实例的端到端验证记录 |
| [`verification-ui.md`](verification-ui.md) | 旧 Tkinter 界面的自检与截图记录（历史） |
| [`verification-multiopen.json`](verification-multiopen.json)、[`verification-integration.json`](verification-integration.json)、[`verification-frozen.json`](verification-frozen.json) | 对应的机器可读验证证据 |
| [`incident.md`](incident.md) | 早期测试事故的完整时间线、影响与修复 |

## 品牌与发布

| 文档 | 内容 |
| --- | --- |
| [`brand/README.md`](brand/README.md) | Split Prism 品牌视觉、图标资产清单与色板 |
| [`release-notes/v1.2.0.md`](release-notes/v1.2.0.md) | 1.2.0 发布说明（中英双语） |
| [`release-notes/v1.3.0.md`](release-notes/v1.3.0.md) | 1.3.0 发布说明（中英双语） |
| [`assets/readme-banner.png`](assets/readme-banner.png) | README 顶部横幅 |

说明：本目录只收录面向外部的资料；维护者本地的研发过程记录位于 `docs/internal/`，已被 `.gitignore` 忽略，不随仓库发布。
