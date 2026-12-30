import { useEffect, useRef, useState } from "react";
import { AlertTriangle, Info, Loader2 } from "lucide-react";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

interface ConfirmDialogProps {
  open: boolean;
  title: string;
  message: string;
  confirmText?: string;
  cancelText?: string;
  variant?: "destructive" | "info";
  pending?: boolean;
  stage?: string;
  onConfirm: () => void;
  onCancel: () => void;
}

/** 删除 / 关闭确认框：沿用 CC Switch ConfirmDialog 的布局与图标标题。 */
export function ConfirmDialog({
  open,
  title,
  message,
  confirmText,
  cancelText,
  variant = "destructive",
  pending = false,
  stage,
  onConfirm,
  onCancel,
}: ConfirmDialogProps) {
  const IconComponent = variant === "info" ? Info : AlertTriangle;
  const iconClass =
    variant === "info" ? "h-5 w-5 text-fg-1" : "h-5 w-5 text-destructive";
  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (!next && !pending) onCancel();
      }}
    >
      <DialogContent className="max-w-sm" zIndex="alert">
        <DialogHeader className="space-y-3 border-b-0 bg-transparent pb-0">
          <DialogTitle className="flex items-center gap-2 text-lg font-semibold">
            <IconComponent className={iconClass} />
            {title}
          </DialogTitle>
          <DialogDescription className="whitespace-pre-line text-sm leading-relaxed">
            {message}
          </DialogDescription>
          {stage && <p role="status" className="text-caption text-fg-2">{stage}</p>}
        </DialogHeader>
        <DialogFooter className="flex gap-2 border-t-0 bg-transparent pt-2 sm:justify-end">
          <Button variant="outline" onClick={onCancel} disabled={pending}>
            {cancelText || "取消"}
          </Button>
          <Button
            variant={variant === "info" ? "default" : "destructive"}
            disabled={pending}
            onClick={onConfirm}
          >
            {pending && <Loader2 className="h-4 w-4 animate-spin" />}
            {confirmText || "确定"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

interface MessageDialogProps {
  open: boolean;
  title: string;
  message: string;
  detail?: string;
  buttonText?: string;
  onClose: () => void;
}

/** 信息 / 错误提示框（动作失败、实例正在运行无法删除、接入新应用说明等）。 */
export function MessageDialog({
  open,
  title,
  message,
  detail,
  buttonText = "知道了",
  onClose,
}: MessageDialogProps) {
  return (
    <Dialog open={open} onOpenChange={(next) => !next && onClose()}>
      <DialogContent className="max-w-lg" zIndex="alert">
        <DialogHeader className="space-y-3 border-b-0 bg-transparent pb-0">
          <DialogTitle className="text-lg font-semibold">{title}</DialogTitle>
          <DialogDescription className="whitespace-pre-line text-body leading-relaxed">
            {message}
          </DialogDescription>
        </DialogHeader>
        {detail ? (
          <div className="px-6 pt-2">
            <pre className="selectable m-0 max-h-40 overflow-auto whitespace-pre-wrap break-words rounded-control bg-subtle px-3 py-2 font-sans text-caption text-fg-2">
              {detail}
            </pre>
          </div>
        ) : null}
        <DialogFooter className="flex gap-2 border-t-0 bg-transparent pt-2 sm:justify-end">
          <Button variant="default" onClick={onClose}>
            {buttonText}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

interface NameDialogProps {
  open: boolean;
  title: string;
  description: string;
  initial: string;
  primaryText: string;
  /** 提供时显示第二个按钮（新建账号的「仅创建」），主按钮为「创建并打开」 */
  secondaryText?: string;
  busy?: boolean;
  stage?: string;
  /** 服务端返回的错误（新建失败、重命名失败等） */
  error?: string;
  maxLength?: number;
  onPrimary: (label: string) => void;
  onSecondary?: (label: string) => void;
  onClose: () => void;
}

/** 新建 / 重命名实例的名称输入框（对应旧界面的 InputDialog）。 */
export function NameDialog({
  open,
  title,
  description,
  initial,
  primaryText,
  secondaryText,
  busy = false,
  stage,
  error,
  maxLength = 40,
  onPrimary,
  onSecondary,
  onClose,
}: NameDialogProps) {
  const [value, setValue] = useState(initial);
  const [localError, setLocalError] = useState("");
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (open) {
      setValue(initial);
      setLocalError("");
      // 等 Dialog 挂载完再聚焦并全选
      const timer = window.setTimeout(() => {
        inputRef.current?.focus();
        inputRef.current?.select();
      }, 30);
      return () => window.clearTimeout(timer);
    }
  }, [open, initial]);

  const trimmed = value.trim();
  const length = Array.from(trimmed).length;

  const submit = (secondary: boolean) => {
    if (busy) return;
    const cleaned = value.replace(/\s+/g, " ").trim();
    const cleanedLength = Array.from(cleaned).length;
    if (!cleaned) {
      setLocalError("实例名称不能为空。");
      return;
    }
    if (cleanedLength > maxLength) {
      setLocalError(`实例名称最多 ${maxLength} 个字符（当前 ${cleanedLength} 个）。`);
      return;
    }
    setLocalError("");
    if (secondary) {
      onSecondary?.(cleaned);
    } else {
      onPrimary(cleaned);
    }
  };

  const shownError = localError || error;

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (!next && !busy) onClose();
      }}
    >
      <DialogContent className="max-w-lg" zIndex="alert">
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription className="whitespace-pre-line text-body">
            {description}
          </DialogDescription>
        </DialogHeader>
        <div className="px-6 pb-1">
          <div className="flex items-center justify-between">
            <Label
              htmlFor="mindmux-name-input"
              className="text-body font-medium text-fg-1"
            >
              显示名称
            </Label>
            <span className="text-caption tabular-nums text-fg-3">
              {length}/{maxLength}
            </span>
          </div>
          <Input
            id="mindmux-name-input"
            ref={inputRef}
            className="mt-1.5"
            value={value}
            onChange={(event) => {
              setValue(event.target.value);
              if (localError) setLocalError("");
            }}
            maxLength={maxLength}
            disabled={busy}
            aria-invalid={shownError ? true : undefined}
            onKeyDown={(event) => {
              if (event.key === "Enter") {
                event.preventDefault();
                submit(false);
              }
            }}
          />
          {stage && <p role="status" className="mt-2 text-caption text-fg-2">{stage}</p>}
          {shownError ? (
            <p className="mt-2 whitespace-pre-line text-caption text-danger-text">
              {shownError}
            </p>
          ) : null}
        </div>
        <DialogFooter>
          <Button variant="outline" disabled={busy} onClick={onClose}>
            取消
          </Button>
          {secondaryText && onSecondary ? (
            <Button
              variant="outline"
              disabled={busy}
              onClick={() => submit(true)}
            >
              {secondaryText}
            </Button>
          ) : null}
          <Button variant="default" disabled={busy} onClick={() => submit(false)}>
            {busy && <Loader2 className="h-4 w-4 animate-spin" />}
            {primaryText}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
