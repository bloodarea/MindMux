import { useEffect, useState } from "react";
import { getCurrentWindow } from "@tauri-apps/api/window";
import { Maximize2, Minimize2, Minus, X } from "lucide-react";
import { cn } from "@/lib/utils";
import { HoverTip } from "@/components/ui/hover-tip";
import { toast } from "@/lib/toast";

const BUTTON =
  "flex h-7 w-7 items-center justify-center rounded-control text-fg-2 transition-colors hover:bg-subtle hover:text-fg-1";

/**
 * 页头最右端的最小化 / 最大化 / 关闭（Windows 无系统边框，自绘窗口按钮）。
 * 与 CC Switch 的 WindowControls 同一套样式与交互。
 */
export function WindowControls() {
  const [maximized, setMaximized] = useState(false);

  useEffect(() => {
    let active = true;
    let unlisten: (() => void) | undefined;
    const sync = async () => {
      try {
        const win = getCurrentWindow();
        const update = async () => {
          try {
            const value = await win.isMaximized();
            if (active) setMaximized(value);
          } catch (error) {
            if (active) {
              console.error("[WindowControls] Failed to sync maximized state", error);
            }
          }
        };
        await update();
        if (!active) return;
        const off = await win.onResized(() => void update());
        if (!active) {
          off();
          return;
        }
        unlisten = off;
      } catch (error) {
        console.error("[WindowControls] Failed to sync maximized state", error);
      }
    };
    void sync();
    return () => {
      active = false;
      unlisten?.();
    };
  }, []);

  const run = async (action: () => Promise<void>) => {
    try {
      await action();
    } catch (error) {
      console.error("[WindowControls] Window control failed", error);
      toast.error(`窗口控制失败：${error instanceof Error ? error.message : String(error)}`);
    }
  };

  const maximizeLabel = maximized ? "还原窗口" : "最大化";

  return (
    <>
      <HoverTip content="最小化">
        <button
          type="button"
          className={BUTTON}
          aria-label="最小化"
          onClick={() => void run(() => getCurrentWindow().minimize())}
        >
          <Minus className="h-4 w-4" />
        </button>
      </HoverTip>
      <HoverTip content={maximizeLabel}>
        <button
          type="button"
          className={BUTTON}
          aria-label={maximizeLabel}
          onClick={() =>
            void run(async () => {
              const win = getCurrentWindow();
              await win.toggleMaximize();
              setMaximized(await win.isMaximized());
            })
          }
        >
          {maximized ? <Minimize2 className="h-4 w-4" /> : <Maximize2 className="h-4 w-4" />}
        </button>
      </HoverTip>
      <HoverTip content="关闭">
        <button
          type="button"
          className={cn(BUTTON, "hover:bg-danger-soft hover:text-danger-text")}
          aria-label="关闭"
          onClick={() => void run(() => getCurrentWindow().close())}
        >
          <X className="h-4 w-4" />
        </button>
      </HoverTip>
    </>
  );
}
