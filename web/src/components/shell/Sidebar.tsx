import type { LucideIcon } from "lucide-react";
import { ChevronsLeft, ChevronsRight, RefreshCw, Settings } from "lucide-react";
import type { Adapter } from "@/lib/api";
import { AppGlyph } from "@/components/shell/AppGlyph";
import { HoverTip } from "@/components/ui/hover-tip";
import {
  DRAG_REGION_ATTR,
  DRAG_REGION_STYLE,
  isMac,
} from "@/lib/platform";
import { cn } from "@/lib/utils";
import logoUrl from "@/assets/logo.png";

/** 侧栏展开 / 收起的宽度，与 CC Switch 的 useSidebarCollapsed 常量一致。 */
export const SIDEBAR_EXPANDED_WIDTH = 200;
export const SIDEBAR_RAIL_WIDTH = 52;
export const SIDEBAR_AUTO_COLLAPSE_WIDTH = 960;

interface SidebarProps {
  adapters: Adapter[];
  activeId: string | null;
  collapsed: boolean;
  onToggle: () => void;
  onSelect: (id: string) => void;
  onOpenSettings: () => void;
  onRefreshList: () => void;
  /** 当前应用已添加实例的「运行中 / 总数」（列表尚未加载时为 null） */
  runningCount?: number | null;
  totalCount?: number | null;
  refreshPending?: boolean;
}

/**
 * MindMux 侧栏（v8 精简版），沿用 CC Switch Sidebar 的结构与类名：
 * 顶条 44 → 应用列表（唯一滚动区）→ 分隔线 → 设置 → 分隔线 → 刷新。
 * 应用由开发者通过 adapters/ 定义，界面不提供接入/适配器目录入口；
 * 刷新会重新扫描 adapters 再刷新列表。收起/展开时宽度与文字都带 200ms 淡入淡出。
 */
export function Sidebar(props: SidebarProps) {
  const { collapsed } = props;

  return (
    <nav
      aria-label="主导航"
      className="relative flex h-full shrink-0 flex-col overflow-hidden whitespace-nowrap border-e border-border bg-sidebar text-body text-fg-1 transition-[width] duration-200 ease-out motion-reduce:transition-none"
      style={{
        width: collapsed ? SIDEBAR_RAIL_WIDTH : SIDEBAR_EXPANDED_WIDTH,
      }}
    >
      <SidebarTopBar collapsed={collapsed} onToggle={props.onToggle} />
      <div
        className={cn(
          "flex min-h-0 flex-1 flex-col overflow-y-auto overflow-x-hidden pb-2 pt-0.5",
          collapsed && "no-scrollbar",
        )}
      >
        <div role="group" aria-label="应用" className="flex shrink-0 flex-col">
          {props.adapters.map((adapter) => (
            <AppNavItem
              key={adapter.id}
              adapter={adapter}
              collapsed={collapsed}
              selected={props.activeId === adapter.id}
              running={
                props.activeId === adapter.id ? props.runningCount ?? null : null
              }
              total={
                props.activeId === adapter.id ? props.totalCount ?? null : null
              }
              onSelect={() => props.onSelect(adapter.id)}
            />
          ))}
          {props.adapters.length === 0 && (
            <div className="px-4 py-2 text-caption text-fg-3">未发现适配器</div>
          )}
        </div>
      </div>

      <SidebarDivider collapsed={collapsed} />

      <div className="flex shrink-0 flex-col">
        <NavItem
          collapsed={collapsed}
          icon={Settings}
          label="设置"
          title="环境检查与数据目录"
          onClick={props.onOpenSettings}
        />
      </div>

      <SidebarDivider collapsed={collapsed} />

      <div className="flex shrink-0 flex-col pb-2">
        <NavItem
          collapsed={collapsed}
          icon={RefreshCw}
          label={props.refreshPending ? "刷新中" : "刷新"}
          title="重新扫描适配器并刷新实例列表"
          onClick={props.onRefreshList}
        />
      </div>
    </nav>
  );
}

function SidebarDivider({ collapsed }: { collapsed: boolean }) {
  return (
    <div
      className={cn(
        "h-px shrink-0 bg-border transition-[margin,width] duration-200 ease-out",
        collapsed
          ? "mx-auto my-1.5 w-rail-item"
          : "mx-4 mb-1.5 mt-0.5 w-auto",
      )}
    />
  );
}

function SidebarTopBar({
  collapsed,
  onToggle,
}: {
  collapsed: boolean;
  onToggle: () => void;
}) {
  const label = collapsed ? "展开侧栏" : "收起侧栏";
  const Icon = collapsed ? ChevronsRight : ChevronsLeft;
  return (
    <div
      className={cn(
        "flex h-11 shrink-0 items-center gap-0.5 px-2",
        collapsed ? "justify-center" : "justify-between",
      )}
      {...DRAG_REGION_ATTR}
      style={DRAG_REGION_STYLE as React.CSSProperties}
    >
      <span
        className={cn(
          "pointer-events-none flex min-w-0 items-center gap-2 overflow-hidden transition-[max-width,opacity,padding] duration-200 ease-out motion-reduce:transition-none",
          collapsed
            ? "max-w-0 ps-0 opacity-0"
            : "max-w-[160px] ps-1.5 opacity-100",
        )}
      >
        {!isMac() && (
          <>
            <img
              src={logoUrl}
              alt=""
              draggable={false}
              className="h-[22px] w-[22px] shrink-0"
            />
            <span className="truncate text-strong font-semibold text-fg-1">
              MindMux
            </span>
          </>
        )}
      </span>
      <HoverTip content={label} side={collapsed ? "right" : "left"} disableHoverableContent>
        <button
          type="button"
          onClick={onToggle}
          aria-label={label}
          className="flex h-7 w-7 shrink-0 items-center justify-center rounded-control text-fg-2 transition-[background-color,color,scale] hover:bg-subtle hover:text-fg-1 active:scale-[0.96]"
        >
          <Icon className="h-4 w-4" strokeWidth={1.5} />
        </button>
      </HoverTip>
    </div>
  );
}

function AppNavItem({
  adapter,
  collapsed,
  selected,
  running,
  total,
  onSelect,
}: {
  adapter: Adapter;
  collapsed: boolean;
  selected: boolean;
  running: number | null;
  total: number | null;
  onSelect: () => void;
}) {
  const hasCount = typeof total === "number" && total > 0;
  const countText = hasCount ? `${running ?? 0}/${total}` : "";
  const countTitle = hasCount
    ? `${adapter.name}：${running ?? 0}/${total} 个实例运行中`
    : adapter.name;

  return (
    <HoverTip
      content={collapsed ? countTitle : undefined}
      side="right"
      disableHoverableContent
    >
      <button
        type="button"
        onClick={onSelect}
        aria-label={collapsed ? countTitle : undefined}
        aria-current={selected ? "page" : undefined}
        title={countTitle}
        className={cn(
          "flex shrink-0 items-center rounded-control text-start transition-[width,height,padding,gap,background-color,color] duration-200 ease-out motion-reduce:transition-none",
          collapsed
            ? "mx-auto h-8 w-8 justify-center gap-0 p-0"
            : "mx-2 h-nav-row w-[184px] gap-2 px-2",
          selected ? "bg-selected font-medium hover:bg-selected" : "hover:bg-subtle",
        )}
      >
        <AppGlyph
          name={adapter.name}
          accent={adapter.accent}
          adapterId={adapter.id}
          size={collapsed ? 18 : 16}
        />
        <span
          className={cn(
            "min-w-0 overflow-hidden text-start transition-[max-width,opacity] duration-200 ease-out motion-reduce:transition-none",
            collapsed ? "max-w-0 flex-none opacity-0" : "max-w-[130px] flex-1 opacity-100",
          )}
        >
          {adapter.name}
        </span>
        <span
          className={cn(
            "shrink-0 overflow-hidden text-badge tabular-nums text-fg-3 transition-[max-width,opacity] duration-200 ease-out motion-reduce:transition-none",
            collapsed || !hasCount ? "max-w-0 opacity-0" : "max-w-[48px] opacity-100",
          )}
        >
          {countText}
        </span>
      </button>
    </HoverTip>
  );
}

function NavItem({
  collapsed,
  icon: Icon,
  label,
  title,
  disabled,
  onClick,
}: {
  collapsed: boolean;
  icon: LucideIcon;
  label: string;
  title?: string;
  disabled?: boolean;
  onClick: () => void;
}) {
  const accessibleName = title ?? label;
  const hoverContent = collapsed
    ? accessibleName
    : title && title !== label
      ? title
      : undefined;
  return (
    <HoverTip content={hoverContent} side="right" disableHoverableContent>
      <button
        type="button"
        onClick={onClick}
        aria-label={collapsed ? accessibleName : undefined}
        disabled={disabled}
        className={cn(
          "flex shrink-0 items-center rounded-control text-start transition-[width,height,padding,gap,background-color,color] duration-200 ease-out motion-reduce:transition-none hover:bg-subtle disabled:pointer-events-none disabled:opacity-45",
          collapsed
            ? "mx-auto h-8 w-8 justify-center gap-0 p-0"
            : "mx-2 h-nav-row w-[184px] gap-2 px-2",
        )}
      >
        <span aria-hidden="true" className="relative flex shrink-0 text-fg-2">
          <Icon
            className={collapsed ? "h-5 w-5" : "h-[18px] w-[18px]"}
            strokeWidth={1.5}
          />
          {disabled && (
            <span className="absolute -end-1 -top-[3px] h-2.5 w-2.5 rounded-full border-2 border-sidebar bg-warning" />
          )}
        </span>
        <span
          className={cn(
            "min-w-0 overflow-hidden transition-[max-width,opacity] duration-200 ease-out motion-reduce:transition-none",
            collapsed ? "max-w-0 flex-none opacity-0" : "max-w-[140px] flex-1 opacity-100",
          )}
        >
          {label}
        </span>
      </button>
    </HoverTip>
  );
}
