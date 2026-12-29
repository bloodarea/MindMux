import type { LucideIcon } from "lucide-react";
import { FolderOpen, Loader2, RefreshCw, ShieldCheck } from "lucide-react";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";

interface SettingsDialogProps {
  open: boolean;
  onClose: () => void;
  adapterName?: string;
  root: string;
  hasAdapter: boolean;
  version?: string;
  busy: {
    doctor: boolean;
    rootDir: boolean;
  };
  onCheckDoctor: () => void;
  onOpenRootDir: () => void;
  onCheckUpdate: () => void;
}

function SettingRow({
  icon: Icon,
  title,
  description,
  actionLabel,
  busy = false,
  disabled = false,
  onAction,
}: {
  icon: LucideIcon;
  title: string;
  description: string;
  actionLabel: string;
  busy?: boolean;
  disabled?: boolean;
  onAction: () => void;
}) {
  return (
    <div className="flex items-center gap-3 rounded-panel border border-border bg-surface px-3 py-2.5">
      <span
        aria-hidden="true"
        className="flex h-8 w-8 shrink-0 items-center justify-center rounded-[8px] border border-border bg-subtle text-fg-2"
      >
        <Icon className="h-4 w-4" strokeWidth={1.5} />
      </span>
      <div className="min-w-0 flex-1">
        <div className="text-body font-medium text-fg-1">{title}</div>
        <div
          className="mt-0.5 truncate text-caption text-fg-2"
          title={description}
        >
          {description}
        </div>
      </div>
      <Button
        variant="neutral"
        size="compact"
        disabled={disabled || busy}
        onClick={onAction}
      >
        {busy && <Loader2 className="h-4 w-4 animate-spin" />}
        {actionLabel}
      </Button>
    </div>
  );
}

/** 设置弹窗：只保留低频的「检查环境」与「当前应用数据目录」。 */
export function SettingsDialog({
  open,
  onClose,
  adapterName,
  root,
  hasAdapter,
  version,
  busy,
  onCheckDoctor,
  onOpenRootDir,
  onCheckUpdate,
}: SettingsDialogProps) {
  return (
    <Dialog open={open} onOpenChange={(next) => !next && onClose()}>
      <DialogContent className="max-w-lg" zIndex="alert">
        <DialogHeader>
          <DialogTitle>设置</DialogTitle>
          <DialogDescription>环境检查与数据目录</DialogDescription>
        </DialogHeader>
        <div className="space-y-1.5 px-6 pb-1">
          <SettingRow
            icon={ShieldCheck}
            title="检查环境"
            description="重新检测应用安装与启动能力"
            actionLabel="检查"
            busy={busy.doctor}
            onAction={onCheckDoctor}
          />
          <SettingRow
            icon={FolderOpen}
            title={adapterName ? `${adapterName} 数据目录` : "应用数据目录"}
            description={root || "未选择应用"}
            actionLabel="打开"
            busy={busy.rootDir}
            disabled={!hasAdapter}
            onAction={onOpenRootDir}
          />
          <SettingRow
            icon={RefreshCw}
            title="检查更新"
            description={version ? `当前版本 ${version}` : "读取版本信息…"}
            actionLabel="检查更新"
            onAction={onCheckUpdate}
          />
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>
            关闭
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
