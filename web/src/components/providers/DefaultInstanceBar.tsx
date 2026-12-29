import { Monitor } from "lucide-react";
import type { DefaultInstanceInfo } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { HoverTip } from "@/components/ui/hover-tip";
import { cn } from "@/lib/utils";

interface DefaultInstanceBarProps {
  info: DefaultInstanceInfo;
  busy?: boolean;
  onOpen: () => void;
}

/**
 * 系统默认实例的紧凑提示条（浅灰底、单行、弱化边框）：
 * 用低饱和度的显示器图标 + 一次说明，不再重复出现应用图标和「未受管理」标签。
 */
export function DefaultInstanceBar({
  info,
  busy = false,
  onOpen,
}: DefaultInstanceBarProps) {
  const running = Boolean(info.running);
  return (
    <div
      data-tour="default-instance-bar"
      className="flex items-center gap-2.5 rounded-panel border border-border bg-subtle px-3 py-2 text-caption"
    >
      <span
        aria-hidden="true"
        className="flex h-6 w-6 shrink-0 items-center justify-center rounded-control border border-border bg-surface text-fg-2"
      >
        <Monitor className="h-3.5 w-3.5" strokeWidth={1.5} />
      </span>
      <span className="min-w-0 flex-1 truncate text-fg-3">
        <span className="font-medium text-fg-1">系统默认实例</span>
        <span className="ms-2">原版快捷方式 · 默认数据目录</span>
      </span>
      <span
        className="flex shrink-0 items-center gap-1.5 text-fg-2"
        title="系统默认实例的运行状态"
      >
        <span
          aria-hidden="true"
          className={cn(
            "h-1.5 w-1.5 rounded-full",
            running ? "bg-success" : "bg-fg-3",
          )}
        />
        {running ? "运行中" : "未运行"}
      </span>
      <HoverTip
        content={
          running
            ? "把系统默认 ChatGPT 窗口切到前台"
            : "打开系统原版 ChatGPT（不进入隔离目录）"
        }
      >
        <Button
          variant="quiet"
          size="compact"
          disabled={busy}
          onClick={onOpen}
        >
          {running ? "显示窗口" : "打开"}
        </Button>
      </HoverTip>
    </div>
  );
}
