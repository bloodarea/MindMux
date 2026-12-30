import { useEffect, useRef, useState } from "react";
import { Loader2 } from "lucide-react";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import {
  applyUpdate,
  checkUpdate,
  errorText,
  getUpdateStatus,
  prepareUpdate,
  type UpdateCheckResult,
  type UpdateStatusResult,
} from "@/lib/api";

type Phase =
  | { kind: "checking" }
  | { kind: "error"; title: string; message: string; retry: "check" | "prepare" | "apply" | "restart" }
  | { kind: "ready"; result: UpdateCheckResult }
  | { kind: "preparing" }
  | { kind: "prepared"; version: string; currentVersion: string; resumed: boolean }
  | { kind: "applying"; version: string };

/** 参考 TermDeck UpdateDialog：检查 → 下载校验 → 重启并更新；错误必须如实展示，不伪装成最新。 */
export function UpdateDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const [phase, setPhase] = useState<Phase>({ kind: "checking" });
  const [status, setStatus] = useState<UpdateStatusResult | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [stage, setStage] = useState("");
  // 请求序号：任何新动作都让旧请求的返回失效，避免慢返回覆盖已推进的状态
  // （例如本地 status 先到、用户已点应用，较慢的远程检查随后又把界面设回 ready）。
  const runIdRef = useRef(0);
  const isActive = (runId: number) => runIdRef.current === runId;

  useEffect(() => {
    if (!open) return;
    const runId = ++runIdRef.current;
    setPhase({ kind: "checking" });
    setStage("");
    setStatus(null);
    getUpdateStatus().then((info) => {
      if (!isActive(runId)) return;
      setStatus(info);
      if (info.ok && info.state === "ready" && info.version) {
        setPhase({
          kind: "prepared",
          version: info.version,
          currentVersion: "",
          resumed: true,
        });
      }
    });
    checkUpdate(true, (text) => { if (isActive(runId)) setStage(text); }).then((result) => {
      if (!isActive(runId)) return;
      if (!result.ok) {
        setPhase((prev) =>
          prev.kind === "prepared"
            ? prev
            : { kind: "error", title: "检查更新失败", message: errorText(result.error), retry: "check" },
        );
        return;
      }
      setPhase((prev) => {
        if (prev.kind === "prepared") {
          return { ...prev, currentVersion: result.currentVersion || "" };
        }
        return { kind: "ready", result };
      });
    });
    return () => {
      // 关闭弹窗时让所有在途请求失效。
      runIdRef.current += 1;
    };
  }, [open, attempt]);

  const runPrepare = async () => {
    const runId = ++runIdRef.current;
    const current = phase.kind === "ready" ? phase.result.currentVersion || "" : "";
    setPhase({ kind: "preparing" });
    setStage("");
    const result = await prepareUpdate((text) => { if (isActive(runId)) setStage(text); });
    if (!isActive(runId)) return;
    if (!result.ok || !result.version) {
      setPhase({
        kind: "error",
        title: "更新准备失败",
        message: errorText(result.error),
        retry: "prepare",
      });
      return;
    }
    setPhase({ kind: "prepared", version: result.version, currentVersion: current, resumed: false });
  };

  const requestWindowClose = async (): Promise<boolean> => {
    try {
      const { getCurrentWindow } = await import("@tauri-apps/api/window");
      await getCurrentWindow().close();
      return true;
    } catch {
      return false;
    }
  };

  const failRestart = () => {
    setPhase({
      kind: "error",
      title: "无法自动重启",
      message: "更新已准备就绪；请点击重试重新关闭窗口，或手动关闭并重新打开 MindMux.exe 完成更新。",
      retry: "restart",
    });
  };

  const runApply = async (version: string) => {
    const runId = ++runIdRef.current;
    setPhase({ kind: "applying", version });
    setStage("");
    const result = await applyUpdate((text) => { if (isActive(runId)) setStage(text); });
    if (!isActive(runId)) return;
    if (!result.ok) {
      setPhase({ kind: "error", title: "应用更新失败", message: errorText(result.error), retry: "apply" });
      return;
    }
    // 关闭窗口 → Tauri 退出 → MindMux.exe 启动器替换文件并重启新版本。
    setStage("更新已提交，正在重启…");
    window.setTimeout(async () => {
      if (!(await requestWindowClose())) failRestart();
    }, 700);
  };

  // 更新已经提交，只需再试一次关闭窗口；不要重复调用 apply（后台已进入应用态）。
  const runRestart = async () => {
    if (!(await requestWindowClose())) failRestart();
  };

  const closeable = phase.kind !== "applying";
  const failure = status?.lastError;
  const failureReason = failure?.reason || failure?.error || "";

  const footer = (() => {
    if (phase.kind === "applying") return null;
    if (phase.kind === "checking" || phase.kind === "preparing") {
      return (
        <Button variant="outline" onClick={onClose}>
          关闭
        </Button>
      );
    }
    if (phase.kind === "prepared") {
      return (
        <>
          <Button variant="outline" onClick={onClose}>稍后</Button>
          <Button variant="default" onClick={() => void runApply(phase.version)}>
            重启并更新
          </Button>
        </>
      );
    }
    if (phase.kind === "ready") {
      return phase.result.updateAvailable ? (
        <>
          <Button variant="outline" onClick={onClose}>稍后</Button>
          <Button variant="default" onClick={() => void runPrepare()}>立即更新</Button>
        </>
      ) : (
        <Button variant="default" onClick={onClose}>确定</Button>
      );
    }
    if (phase.kind === "error") {
      return (
        <>
          <Button variant="outline" onClick={onClose}>关闭</Button>
          <Button
            variant="default"
            onClick={() => {
              if (phase.retry === "check") setAttempt((n) => n + 1);
              else if (phase.retry === "prepare") void runPrepare();
              else if (phase.retry === "restart") void runRestart();
              else {
                const v = status?.version;
                if (v) void runApply(v);
                else setAttempt((n) => n + 1);
              }
            }}
          >
            重试
          </Button>
        </>
      );
    }
    return null;
  })();

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (!next && closeable) onClose();
      }}
    >
      <DialogContent className="max-w-sm" zIndex="alert">
        <DialogHeader>
          <DialogTitle>
            {phase.kind === "checking" && "检测更新"}
            {phase.kind === "error" && phase.title}
            {phase.kind === "ready" && (phase.result.updateAvailable ? "检测到新版本" : "已是最新版本")}
            {phase.kind === "preparing" && "正在准备更新"}
            {phase.kind === "prepared" && "更新已就绪"}
            {phase.kind === "applying" && "正在重启并更新"}
          </DialogTitle>
          <DialogDescription>
            更新只替换程序文件，不会修改 MindMux 的账号数据。
          </DialogDescription>
        </DialogHeader>

        <div className="min-h-[76px] space-y-3 px-6 pb-1 text-body text-fg-2">
          {failureReason && (
            <div className="rounded-panel bg-danger-soft px-3 py-2 text-caption text-danger-text">
              <div>上次更新失败，已回滚到原版本：{failureReason}</div>
              {failure?.error && failure.error !== failureReason && (
                <div className="mt-1 break-words text-fg-2">{failure.error.slice(0, 240)}</div>
              )}
            </div>
          )}
          {(phase.kind === "checking" || phase.kind === "preparing" || phase.kind === "applying") && (
            <div role="status" className="flex items-center gap-2 text-body">
              <Loader2 className="h-4 w-4 animate-spin" />
              {stage || (phase.kind === "checking" ? "正在向 GitHub Releases 查询最新版本…"
                : phase.kind === "preparing" ? "正在提交更新准备任务…" : "正在提交更新…")}
            </div>
          )}
          {phase.kind === "error" && (
            <p className="whitespace-pre-line text-body text-danger-text">{phase.message}</p>
          )}
          {phase.kind === "ready" && (
            <>
              <p>当前版本：{phase.result.currentVersion}</p>
              {phase.result.updateAvailable ? (
                <>
                  <p>最新版本：{phase.result.latestVersion}</p>
                  {phase.result.releaseName && <p className="text-caption">发布：{phase.result.releaseName}</p>}
                  {phase.result.publishedAt && (
                    <p className="text-caption">发布日期：{phase.result.publishedAt.slice(0, 10)}</p>
                  )}
                  {phase.result.prerelease && (
                    <p className="text-caption text-warning-text">该版本标记为预发布，可能仍有问题。</p>
                  )}
                </>
              ) : (
                <p className="text-caption">已核对 GitHub Releases 与当前运行版本。</p>
              )}
            </>
          )}
          {phase.kind === "prepared" && (
            <>
              <p>已下载并校验 {phase.version}，重启后生效。</p>
              {phase.currentVersion && <p className="text-caption">当前版本：{phase.currentVersion}</p>}
              {phase.resumed && (
                <p className="text-caption">上次已下载并校验完成，本次无需重新下载。</p>
              )}
              <p className="text-caption">
                点击「重启并更新」后 MindMux 会退出，由 MindMux.exe 启动器替换 app / bridge / adapters 并重新启动；
                若新版本未通过启动校验会自动回滚。
              </p>
            </>
          )}
        </div>
        {footer && <DialogFooter>{footer}</DialogFooter>}
      </DialogContent>
    </Dialog>
  );
}
