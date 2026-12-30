# MindMux 本地任务与日志

在窗口顶部选择「任务记录」，展开任务查看 ID、阶段、来源、进程号和时间。列表优先显示仍在执行的任务，默认隐藏正常的实例列表刷新。失败任务可查看业务错误。更新的「提交更新」完成表示桥接已接受交接，安装、启动验证及回滚结果见同一条任务下的启动器日志。需使用随本版本构建的新启动器，旧启动器不会生成这些事件。

## 协议

通过 Tauri `api_request` 或开发代理向 `POST /api/tasks` 提交 JSON。每次新的用户操作生成新的 `requestId`，仅在重试同一操作时沿用。示例使用只读检查。

```json
{"method":"GET","path":"/api/update/check?force=1","requestId":"example-check-001"}
```

- `GET /api/tasks/<taskId>` 返回 `ok`、`taskId`、`operation`、`ownerPid`、`createdAt`、`updatedAt`、`state`、`stage`。时间为 Unix 秒，阶段是实际执行步骤。`queued`、`running` 时继续查询。`succeeded`、`failed` 时读取 `result`，其中保留原业务响应和错误信息。外层 `ok` 表示任务接口请求是否成功。
- `GET /api/tasks` 返回 `tasks` 摘要，最多 100 条，不包含业务结果。
- `GET /api/tasks/<taskId>/logs` 返回 `events`，按时间展示 `source`、`pid`、`time`、`stage` 和 `state`。启动器还会记录更新事务 ID。启动器事件从当前及上一份轮换日志各读取末尾 512 KiB，最多返回 64 条匹配事件。
- 任务接口沿用 HTTP 200 和 `ok:false,error` 的业务错误约定。`request_id_conflict` 表示相同键的参数不一致，`task_queue_full` 表示当前桥接进程无空闲名额，`task_not_found` 表示未找到记录。

| 方法 | 允许提交的业务路径 |
| --- | --- |
| GET | `/api/adapters/<id>/doctor`、`/api/adapters/<id>/profiles` |
| POST | `/api/adapters/<id>/profiles`，`body` 为 `{"label":"工作","launch":true}` |
| POST | `/api/adapters/<id>/profiles/<pid>/open`、`/api/adapters/<id>/profiles/<pid>/stop`、`/api/adapters/<id>/default/open` |
| DELETE | `/api/adapters/<id>/profiles/<pid>` |
| GET | `/api/update/check`，可附 `?force=1` 或 `?force=0` |
| POST | `/api/update/prepare`、`/api/update/apply` |

原同步路由保留兼容。任务去重适用于任务接口，调用方应避免在响应丢失后切换到同步路由。前端在当前页面保留尚未确认的写请求，已拿到 ID 时只重查。页面重载后请先查看任务记录，核对结果再发起新的操作。

## 持久化与异常退出

同一用户下的桥接进程默认共享 `%LOCALAPPDATA%\MindMux\tasks\tasks.sqlite3`，可用 `MINDMUX_TASK_DIR` 指向单独的本地目录。测试环境和不同数据根的独立部署应分别配置。数据库保存业务结果，可能包含实例名称、本地路径和错误详情，分享诊断数据前请脱敏。阶段日志不保存请求正文。

每个桥接进程最多并行执行 4 项，总计接收 32 项运行中或排队任务。SQLite 事务先登记请求标识，再投递到该进程的线程池。相同标识及参数在保留期内返回同一任务。完成记录和幂等键保留 7 天，成功的实例列表查询保留 10 分钟，在初始化和提交时清理。启动器日志独立轮换。

查询时若确认原进程退出或 PID 被复用，未完成任务会记为 `task_interrupted`。外部操作可能已发生，系统不会自动重放。更新另有启动器事务恢复机制，通过 `prepareTaskId`、`taskId` 和 `transactionId` 关联准备、交接与启动确认。适配器通过 `MINDMUX_TASK_ID` 接收标识，内置适配器同时在实例日志中记录任务 ID，并在响应中提供 `adapterPid`。
