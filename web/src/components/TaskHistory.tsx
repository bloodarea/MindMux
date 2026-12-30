import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ChevronRight, History } from "lucide-react";
import { errorText, getTaskFailure, getTaskLog, getTasks, type TaskSummary } from "@/lib/api";
import { Button, IconButton } from "@/components/ui/button";
import {
  Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle,
} from "@/components/ui/dialog";

const operations: Record<string, string> = {
  doctor: "检查环境",
  profiles: "读取实例列表",
  create_profile: "创建实例",
  open_profile: "打开实例",
  stop_profile: "关闭实例",
  remove_profile: "删除实例",
  open_default_instance: "打开系统默认实例",
  update_check: "检查更新",
  update_prepare: "准备更新",
  update_apply: "提交更新",
};

const states = { queued: "排队中", running: "执行中", succeeded: "已完成", failed: "失败" };
const localTime = (seconds: number) => new Date(seconds * 1000).toLocaleString();

function TaskLog({ task }: { task: TaskSummary }) {
  const id = task.taskId;
  const { data } = useQuery({
    queryKey: ["task-log", id, task.state],
    queryFn: () => getTaskLog(id),
    refetchInterval: task.state === "running" || task.state === "queued" ? 1500 : false,
  });
  const failure = useQuery({
    queryKey: ["task-failure", id],
    queryFn: () => getTaskFailure(id),
    enabled: task.state === "failed",
  });
  return (
    <div className="selectable space-y-1 break-words bg-subtle px-3 py-2 text-caption text-fg-2">
      <p>任务 ID　{id}</p>
      {failure.data?.error && (
        <p className="whitespace-pre-wrap text-danger-text">{errorText(failure.data.error)}</p>
      )}
      {!data ? "正在读取日志…" : !data.ok ? errorText(data.error) : (
        <ol>
          {data.events.map((event, index) => (
            <li key={index}>
              <span className="tabular-nums text-fg-3">
                {localTime(event.time)} · {event.source} · PID {event.pid}
              </span>{" "}
              {event.stage}
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}

function TaskRow({ task }: { task: TaskSummary }) {
  const [expanded, setExpanded] = useState(false);
  return (
    <li>
      <button
        type="button"
        aria-expanded={expanded}
        onClick={() => setExpanded(!expanded)}
        className="flex w-full items-center gap-2 rounded-control px-3 py-2 text-left hover:bg-subtle"
      >
        <ChevronRight className={`h-4 w-4 shrink-0 text-fg-3 ${expanded ? "rotate-90" : ""}`} />
        <span className="min-w-0 flex-1 break-words text-body">
          {operations[task.operation] ?? task.operation}
          <span className="block text-caption text-fg-2">{task.stage}</span>
        </span>
        <span className="shrink-0 text-right text-caption">
          <span className={task.state === "failed" ? "text-danger-text" : "text-fg-2"}>
            {states[task.state]}
          </span>
          <span className="block tabular-nums text-fg-3">{localTime(task.updatedAt)}</span>
        </span>
      </button>
      {expanded && <TaskLog task={task} />}
    </li>
  );
}

export function TaskHistory() {
  const [open, setOpen] = useState(false);
  const [showReads, setShowReads] = useState(false);
  const { data } = useQuery({
    queryKey: ["tasks"],
    queryFn: getTasks,
    enabled: open,
    refetchInterval: 1500,
  });
  const tasks = data?.tasks?.filter((task) =>
    showReads || task.operation !== "profiles" || task.state === "failed",
  );
  return (
    <>
      <IconButton label="任务记录" title="任务记录" variant="quiet" onClick={() => setOpen(true)}>
        <History className="h-4 w-4" />
      </IconButton>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>任务记录</DialogTitle>
            <DialogDescription>显示本机最近的任务，展开可查看各进程的执行日志。</DialogDescription>
          </DialogHeader>
          <div className="min-h-0 overflow-y-auto px-3 text-body">
            {!data ? <p className="px-3">正在读取任务…</p>
              : !data.ok ? <p role="alert" className="px-3 text-danger-text">{errorText(data.error)}</p>
              : tasks?.length ? (
                <ul className="divide-y divide-border">
                  {tasks.map((task) => <TaskRow key={task.taskId} task={task} />)}
                </ul>
              ) : <p className="px-3 text-fg-2">暂无符合条件的任务。</p>}
          </div>
          <DialogFooter className="justify-between">
            <label className="flex items-center gap-2 text-caption text-fg-2">
              <input type="checkbox" checked={showReads} onChange={(e) => setShowReads(e.target.checked)} />
              显示全部实例列表查询
            </label>
            <Button onClick={() => setOpen(false)}>关闭</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}
