import type { ReactNode } from "react";
import {
  type LucideIcon,
  CircleAlert,
  Loader2,
  Plus,
  RefreshCw,
  Server,
} from "lucide-react";
import { Button, type ButtonProps } from "@/components/ui/button";
import { cn } from "@/lib/utils";

interface CenterAction {
  label: string;
  icon?: LucideIcon;
  variant?: ButtonProps["variant"];
  disabled?: boolean;
  onClick: () => void;
}

interface CenterStateProps {
  icon: LucideIcon;
  tone?: "neutral" | "danger";
  title: ReactNode;
  description?: ReactNode;
  detail?: ReactNode;
  actions?: CenterAction[];
}

/** 列表区居中的空状态 / 错误状态容器，版式对齐 CC Switch 的 ProviderEmptyState。 */
export function CenterState({
  icon: Icon,
  tone = "neutral",
  title,
  description,
  detail,
  actions = [],
}: CenterStateProps) {
  return (
    <div className="flex flex-col items-center justify-center px-6 py-16 text-center">
      <div className="flex max-w-lg flex-col items-center rounded-panel px-6 py-4">
        <div
          className={cn(
            "mb-5 flex h-14 w-14 items-center justify-center rounded-2xl border",
            tone === "danger"
              ? "border-danger-soft bg-danger-soft text-danger-text"
              : "border-border bg-subtle text-fg-2",
          )}
        >
          <Icon className="h-6 w-6" strokeWidth={1.5} aria-hidden="true" />
        </div>
        <h2 className="m-0 text-section text-fg-1">{title}</h2>
        {description ? (
          <p className="mt-2 max-w-lg whitespace-pre-line text-body text-fg-2">
            {description}
          </p>
        ) : null}
        {detail ? (
          <pre className="selectable m-0 mt-3 max-w-lg whitespace-pre-wrap break-words text-caption text-fg-3">
            {detail}
          </pre>
        ) : null}
        {actions.length > 0 && (
          <div className="mt-5 flex flex-wrap items-center justify-center gap-2">
            {actions.map((action) => {
              const ActionIcon = action.icon;
              return (
                <Button
                  key={action.label}
                  variant={action.variant ?? "neutral"}
                  size="regular"
                  disabled={action.disabled}
                  onClick={action.onClick}
                >
                  {ActionIcon && <ActionIcon className="h-4 w-4" />}
                  {action.label}
                </Button>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}

export function LoadingState({ text = "正在读取实例列表…" }: { text?: string }) {
  return (
    <div className="flex flex-col items-center justify-center px-6 py-16 text-center">
      <Loader2 className="h-6 w-6 animate-spin text-fg-3" aria-hidden="true" />
      <p className="mt-3 text-body text-fg-2">{text}</p>
    </div>
  );
}

export function InstanceEmptyState({
  noun,
  appName,
  canCreate,
  onCreate,
}: {
  noun: string;
  appName: string;
  canCreate: boolean;
  onCreate: () => void;
}) {
  return (
    <CenterState
      icon={Server}
      title={`还没有${noun}`}
      description={`每个${noun}使用独立的本地数据，可同时打开多个 ${appName} 窗口`}
      actions={[
        {
          label: `新建第一个${noun}`,
          icon: Plus,
          variant: "neutral",
          disabled: !canCreate,
          onClick: onCreate,
        },
      ]}
    />
  );
}

export function ListErrorState({
  description,
  detail,
  onRetry,
  onCheck,
}: {
  description: string;
  detail?: string;
  onRetry: () => void;
  onCheck: () => void;
}) {
  return (
    <CenterState
      icon={CircleAlert}
      tone="danger"
      title="暂时无法读取实例列表"
      description={description}
      detail={detail}
      actions={[
        { label: "重试", icon: RefreshCw, variant: "neutral", onClick: onRetry },
        { label: "检查环境", variant: "neutral", onClick: onCheck },
      ]}
    />
  );
}

export function AdaptersEmptyState({
  adaptersDir,
  errors,
  error,
  onRefresh,
}: {
  adaptersDir: string;
  errors: { dir: string; message: string }[];
  error?: string;
  onRefresh: () => void;
}) {
  const lines = [
    "请确认适配器目录中存在 <id>\\adapter.json 与对应的后台脚本：",
    adaptersDir || "—",
    ...errors.slice(0, 4).map((item) => `· ${item.dir}：${item.message}`),
  ];
  return (
    <CenterState
      icon={CircleAlert}
      tone="danger"
      title="未找到可用的应用适配器"
      description={error}
      detail={lines.join("\n")}
      actions={[
        { label: "刷新", icon: RefreshCw, variant: "neutral", onClick: onRefresh },
      ]}
    />
  );
}
