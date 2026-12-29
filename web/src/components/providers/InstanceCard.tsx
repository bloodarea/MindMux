import {
  Folder,
  MoreHorizontal,
  Pencil,
  Power,
  Trash2,
  UserRound,
} from "lucide-react";
import type { Profile, ProfileMeta } from "@/lib/api";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { HoverTip } from "@/components/ui/hover-tip";
import { cn } from "@/lib/utils";

/** 与 ui_model.AVATAR_COLORS 保持一致，按列表序号循环取色。 */
const AVATAR_COLORS = [
  "#10A37F",
  "#3B82F6",
  "#8B5CF6",
  "#F59E0B",
  "#EC4899",
  "#6366F1",
  "#0EA5E9",
  "#F97316",
];

interface InstanceCardProps {
  profile: Profile;
  index: number;
  meta?: ProfileMeta;
  canOpen: boolean;
  busyOpen?: boolean;
  busyOther?: boolean;
  onOpen: () => void;
  onOpenDir: () => void;
  onRename: () => void;
  onStop: () => void;
  onDelete: () => void;
}

/**
 * 实例卡片（v8 紧凑版）：结构和操作位置沿用 CC Switch ProviderCard；
 * 账号统一用 UserRound 账号 SVG 图标，靠各自配色的浅色底区分，右下角叠状态点。
 * 右侧列表已经明确属于 ChatGPT 视图，不在每张卡片上重复应用图标。
 */
export function InstanceCard({
  profile,
  index,
  meta,
  canOpen,
  busyOpen = false,
  busyOther = false,
  onOpen,
  onOpenDir,
  onRename,
  onStop,
  onDelete,
}: InstanceCardProps) {
  const pid = profile.name;
  const label = meta?.label || pid;
  const running = Boolean(profile.running);
  const loggedIn = Boolean(profile.loggedIn);
  const color = AVATAR_COLORS[index % AVATAR_COLORS.length];
  const created = (meta?.created || "").trim().slice(0, 10);
  const loggedText = loggedIn ? "已有本地凭据" : "暂无本地凭据";
  const runningText = running ? "运行中" : "未运行";
  const subtitle = [pid, created ? `创建于 ${created}` : "", loggedText]
    .filter(Boolean)
    .join(" · ");
  const primaryText = running ? "显示窗口" : "打开";

  return (
    <div
      data-tour="instance-card"
      className="group relative h-full rounded-panel border border-border bg-surface transition-[border-color,box-shadow,background-color] duration-150 hover:border-border-strong hover:shadow-v7-sm"
    >
      <div className="flex min-h-[52px] items-center gap-3 py-1.5 pe-3 ps-3">
        <span className="relative shrink-0">
          <span
            aria-hidden="true"
            className="relative flex h-8 w-8 items-center justify-center rounded-[8px] after:pointer-events-none after:absolute after:inset-0 after:rounded-[inherit] after:ring-1 after:ring-inset after:ring-black/5"
            style={{ backgroundColor: `${color}1F` }}
          >
            <UserRound
              className="h-[19px] w-[19px]"
              strokeWidth={1.5}
              style={{ color }}
            />
          </span>
          <span
            aria-hidden="true"
            title={runningText}
            className={cn(
              "absolute -bottom-0.5 -end-0.5 h-2.5 w-2.5 rounded-full border-2 border-surface",
              running ? "bg-success" : "bg-fg-3",
            )}
          />
        </span>

        <div className="min-w-0 flex-1">
          <div className="flex min-w-0 items-center gap-1.5">
            <h3
              className="m-0 min-w-0 truncate text-strong text-fg-1"
              title={label}
            >
              {label}
            </h3>
            <span className="sr-only">{runningText}</span>
          </div>
          <div
            className="mt-0.5 flex min-w-0 items-center gap-1 text-caption text-fg-3"
            title={subtitle}
          >
            <span className="min-w-0 truncate">{subtitle}</span>
          </div>
        </div>

        <div className="flex shrink-0 items-center gap-2">
          <Button
            variant="neutral"
            size="compact"
            disabled={!canOpen || busyOpen || busyOther}
            onClick={onOpen}
          >
            {primaryText}
          </Button>

          <HoverTip content="打开数据目录">
            <Button
              variant="quiet"
              size="icon-compact"
              aria-label={`打开「${label}」的数据目录`}
              disabled={busyOther}
              onClick={onOpenDir}
            >
              <Folder className="h-4 w-4" strokeWidth={1.5} />
            </Button>
          </HoverTip>

          <DropdownMenu>
            <HoverTip content="更多">
              <DropdownMenuTrigger asChild>
                <Button
                  variant="quiet"
                  size="icon-compact"
                  aria-label={`「${label}」的更多操作`}
                  disabled={busyOther}
                >
                  <MoreHorizontal className="h-4 w-4" strokeWidth={1.5} />
                </Button>
              </DropdownMenuTrigger>
            </HoverTip>
            <DropdownMenuContent align="end" className="min-w-[170px]">
              <DropdownMenuItem onSelect={onRename}>
                <Pencil className="me-1.5 h-4 w-4" strokeWidth={1.5} />
                重命名
              </DropdownMenuItem>
              {running && (
                <DropdownMenuItem onSelect={onStop}>
                  <Power className="me-1.5 h-4 w-4" strokeWidth={1.5} />
                  关闭实例
                </DropdownMenuItem>
              )}
              <DropdownMenuSeparator />
              <DropdownMenuItem
                onSelect={onDelete}
                className="text-danger-text focus:bg-danger-soft focus:text-danger-text"
              >
                <Trash2 className="me-1.5 h-4 w-4" strokeWidth={1.5} />
                删除
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        </div>
      </div>
    </div>
  );
}
