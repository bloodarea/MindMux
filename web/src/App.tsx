import { useEffect, useState, type ReactNode } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import {
  createProfile,
  errorText,
  getAdapters,
  getDoctor,
  getProfiles,
  getVersion,
  openDefaultInstance,
  openDirectory,
  openProfile,
  removeProfile,
  renameProfile,
  stopProfile,
  type AdapterScan,
  type ApiError,
  type DoctorView,
  type NoticeLevel,
  type PillLevel,
  type Profile,
  type ProfilesResult,
} from "@/lib/api";
import { toast } from "@/lib/toast";
import { isLinux, isWindows } from "@/lib/platform";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Notice, NoticeSlot, type NoticeTone } from "@/components/ui/notice";
import {
  AppPageHeader,
  WindowControlsContext,
} from "@/components/shell/AppPageHeader";
import { WindowControls } from "@/components/shell/WindowControls";
import { Sidebar, SIDEBAR_AUTO_COLLAPSE_WIDTH } from "@/components/shell/Sidebar";
import { AppGlyph } from "@/components/shell/AppGlyph";
import { InstanceCard } from "@/components/providers/InstanceCard";
import { DefaultInstanceBar } from "@/components/providers/DefaultInstanceBar";
import {
  AdaptersEmptyState,
  InstanceEmptyState,
  ListErrorState,
  LoadingState,
} from "@/components/providers/StateViews";
import {
  ConfirmDialog,
  MessageDialog,
  NameDialog,
} from "@/components/dialogs";
import { SettingsDialog } from "@/components/SettingsDialog";
import { UpdateDialog } from "@/components/UpdateDialog";
import { TaskHistory } from "@/components/TaskHistory";

const PILL_STYLE: Record<PillLevel, { box: string; dot: string }> = {
  pending: { box: "bg-subtle text-fg-2", dot: "bg-fg-3" },
  ok: { box: "bg-success-soft text-success-text", dot: "bg-success" },
  warn: { box: "bg-warning-soft text-warning-text", dot: "bg-warning" },
  error: { box: "bg-danger-soft text-danger-text", dot: "bg-danger" },
};

const NOTICE_TONE: Record<NoticeLevel, NoticeTone> = {
  error: "danger",
  warning: "warning",
  success: "neutral",
  info: "neutral",
};

const PENDING_VIEW: DoctorView = {
  state: "pending",
  pillText: "环境检查中…",
  pillLevel: "pending",
  canOpen: false,
  canCreate: false,
  notices: [],
};

interface NoticeItem {
  level: NoticeLevel;
  text: string;
  check?: boolean;
}

type NameDialogState =
  | { kind: "new" }
  | { kind: "rename"; pid: string; label: string };

interface ConfirmState {
  kind: "stop" | "delete";
  pid: string;
  label: string;
}

interface MessageState {
  title: string;
  message: string;
  detail?: string;
  buttonText?: string;
}

/** 默认显示名：最小的未被占用的「账号 N」（与 ui_model.next_label 规则一致）。 */
function nextLabel(labels: (string | undefined)[], prefix: string): string {
  const used = new Set(
    labels
      .filter((item): item is string => Boolean(item))
      .map((item) => item.replace(/\s+/g, " ").trim()),
  );
  let n = 1;
  while (used.has(`${prefix} ${n}`)) n += 1;
  return `${prefix} ${n}`;
}

/** 不可操作时给出原因：优先医生检查里的 error / warning 提示。 */
function blockedText(view: DoctorView | null): string {
  if (!view || view.state === "pending") {
    return "环境检查尚未完成，请稍候再试。";
  }
  const found = view.notices.find(
    (item) => item.level === "error" || item.level === "warning",
  );
  return (
    found?.text ||
    "当前环境不满足启动条件，请先点击「检查环境」并处理提示的问题。"
  );
}

export default function App() {
  const queryClient = useQueryClient();

  // ---- 适配器 / 当前应用 ------------------------------------------------
  const adaptersQuery = useQuery({
    queryKey: ["adapters"],
    queryFn: getAdapters,
    staleTime: 5_000,
  });
  const versionQuery = useQuery({
    queryKey: ["app-version"],
    queryFn: getVersion,
    staleTime: Infinity,
  });
  const adapterScan: AdapterScan | undefined = adaptersQuery.data;
  const adapters = adapterScan?.adapters ?? [];
  const [activeId, setActiveId] = useState<string | null>(null);

  useEffect(() => {
    if (adapters.length > 0) {
      if (!activeId || !adapters.some((item) => item.id === activeId)) {
        setActiveId(adapters[0].id);
      }
    } else if (adaptersQuery.isSuccess && activeId) {
      setActiveId(null);
    }
  }, [adapters, activeId, adaptersQuery.isSuccess]);

  const activeAdapter = adapters.find((item) => item.id === activeId) ?? null;
  const noun = activeAdapter?.itemNoun || "实例";

  // ---- 医生检查 / 实例列表（列表每 2.5s 轮询，与旧界面一致） ------------
  const doctorQuery = useQuery({
    queryKey: ["doctor", activeId],
    queryFn: () => getDoctor(activeId as string),
    enabled: Boolean(activeId),
  });
  const profilesQuery = useQuery({
    queryKey: ["profiles", activeId],
    queryFn: () => getProfiles(activeId as string),
    enabled: Boolean(activeId),
    refetchInterval: 2500,
    refetchIntervalInBackground: false,
  });
  const profilesData: ProfilesResult | undefined = profilesQuery.data;
  const metas = profilesData?.metas ?? {};
  const summary = profilesData?.summary ?? "";

  const doctorView: DoctorView | null = activeAdapter
    ? doctorQuery.data?.view ?? PENDING_VIEW
    : null;

  const labelOf = (pid: string) => metas[pid]?.label || pid;
  const invalidateProfiles = () => {
    if (activeId) {
      void queryClient.invalidateQueries({ queryKey: ["profiles", activeId] });
    }
  };

  // ---- 侧栏收起：窄于 960 自动收成图标轨，手动切换后以手动为准 ---------
  const [manualCollapsed, setManualCollapsed] = useState<boolean | null>(null);
  const [narrow, setNarrow] = useState(
    () => window.innerWidth < SIDEBAR_AUTO_COLLAPSE_WIDTH,
  );
  useEffect(() => {
    const onResize = () =>
      setNarrow(window.innerWidth < SIDEBAR_AUTO_COLLAPSE_WIDTH);
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, []);
  const collapsed = manualCollapsed ?? narrow;

  // ---- 进行中的操作（互斥 / 禁用按钮 / 忙碌文案） -----------------------
  const [busyKeys, setBusyKeys] = useState<string[]>([]);
  const hasBusy = (key: string) => busyKeys.includes(key);
  const withBusy = async (key: string, work: () => Promise<void>) => {
    setBusyKeys((prev) => (prev.includes(key) ? prev : [...prev, key]));
    try {
      await work();
    } finally {
      setBusyKeys((prev) => prev.filter((item) => item !== key));
    }
  };

  // ---- 对话框 ------------------------------------------------------------
  const [nameDialog, setNameDialog] = useState<NameDialogState | null>(null);
  const [nameInitial, setNameInitial] = useState("");
  const [nameError, setNameError] = useState("");
  const [dialogStage, setDialogStage] = useState("");
  const [confirmState, setConfirmState] = useState<ConfirmState | null>(null);
  const [message, setMessage] = useState<MessageState | null>(null);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [updateOpen, setUpdateOpen] = useState(false);

  const showMessage = (
    title: string,
    text: string,
    detail?: string,
    buttonText?: string,
  ) => setMessage({ title, message: text, detail, buttonText });

  // ---- 动作 --------------------------------------------------------------
  const handleCheckDoctor = async () => {
    if (!activeId || hasBusy("doctor")) return;
    await withBusy("doctor", async () => {
      const result = await getDoctor(activeId);
      queryClient.setQueryData(["doctor", activeId], result);
      const view = result.view;
      if (result.ok && view.state === "ok") {
        toast.success(`环境检查通过：${view.pillText}`, { duration: 3000 });
      } else {
        const reason =
          view.notices.find((item) => item.level === "error")?.text ||
          view.notices.find((item) => item.level === "warning")?.text ||
          result.error?.friendly;
        const text = reason ? `${view.pillText} — ${reason}` : view.pillText;
        if (view.pillLevel === "error") {
          toast.error(text, { duration: 4500 });
        } else {
          toast.warning(text, { duration: 4500 });
        }
      }
    });
  };

  /** 刷新 = 重新扫描适配器（应用由开发者定义）+ 重读环境与实例列表。 */
  const handleRefreshList = async () => {
    if (hasBusy("list")) return;
    await withBusy("list", async () => {
      const scan = await getAdapters();
      queryClient.setQueryData(["adapters"], scan);
      if (!scan.ok) {
        toast.error(errorText(scan.error), { duration: 4500 });
        return;
      }
      if (activeId) {
        await Promise.all([
          queryClient.invalidateQueries({ queryKey: ["doctor", activeId] }),
          queryClient.invalidateQueries({ queryKey: ["profiles", activeId] }),
        ]);
      }
    });
  };

  const handleOpenRootDir = async () => {
    if (!activeId) {
      toast.info("请先选择一个应用。");
      return;
    }
    await withBusy("rootDir", async () => {
      const result = await openDirectory("root", activeId);
      if (!result.ok) toast.error(errorText(result.error));
    });
  };

  // ---- 打开 / 目录 -------------------------------------------------------
  const handleOpen = async (profile: Profile) => {
    if (!activeId || !activeAdapter) return;
    const pid = profile.name;
    const label = labelOf(pid);
    if (hasBusy(`open:${pid}`) || hasBusy(`stop:${pid}`) || hasBusy(`remove:${pid}`)) {
      return;
    }
    if (!doctorView?.canOpen) {
      toast.warning(blockedText(doctorView));
      return;
    }
    const appNoun = activeAdapter.itemNoun || "账号";
    await withBusy(`open:${pid}`, async () => {
      const result = await openProfile(activeId, pid);
      if (result.ok) {
        toast.success(
          result.status === "already-running"
            ? `「${label}」已在运行，已将其窗口调到前台。`
            : `已打开「${label}」。首次使用请在新窗口内登录对应${appNoun}，登录数据会保存在此实例。`,
        );
      } else {
        showMessage(
          `打开实例「${label}」失败`,
          result.error?.friendly || "启动失败，请稍后重试。",
          result.error?.detail,
        );
      }
      invalidateProfiles();
    });
  };

  const handleOpenDir = async (pid: string) => {
    if (!activeId) return;
    await withBusy(`dir:${pid}`, async () => {
      const result = await openDirectory("profile", activeId, pid);
      if (!result.ok) toast.error(errorText(result.error));
    });
  };

  // ---- 打开 / 唤起系统默认实例（只读卡片，不进入隔离管理） --------------
  const handleOpenDefault = async () => {
    if (!activeId || hasBusy("default")) return;
    const wasRunning = Boolean(profilesData?.defaultInstance?.running);
    await withBusy("default", async () => {
      const result = await openDefaultInstance(activeId);
      if (result.ok) {
        toast.success(
          wasRunning
            ? "已切换到系统默认 ChatGPT 窗口。"
            : "已打开系统默认 ChatGPT。",
        );
      } else {
        showMessage(
          "打开系统默认实例失败",
          result.error?.friendly || "无法打开系统默认 ChatGPT。",
          result.error?.detail,
        );
      }
      invalidateProfiles();
    });
  };

  // ---- 新建 / 重命名 -----------------------------------------------------
  const openNewDialog = () => {
    if (!activeAdapter) return;
    if (!doctorView?.canCreate) {
      toast.warning(blockedText(doctorView));
      return;
    }
    const used = Object.values(metas).map((meta) => meta.label);
    setNameInitial(nextLabel(used, noun));
    setNameError("");
    setNameDialog({ kind: "new" });
  };

  const openRenameDialog = (profile: Profile) => {
    const label = labelOf(profile.name);
    setNameInitial(label);
    setNameError("");
    setNameDialog({ kind: "rename", pid: profile.name, label });
  };

  const handleCreate = async (label: string, launch: boolean) => {
    if (!activeId || !activeAdapter || hasBusy("create")) return;
    const appNoun = activeAdapter.itemNoun || "账号";
    setNameError("");
    setDialogStage("");
    await withBusy("create", async () => {
      const result = await createProfile(activeId, label, launch, undefined, setDialogStage);
      if (result.ok) {
        setNameDialog(null);
        invalidateProfiles();
        if (launch && result.launch) {
          if (result.launch.ok) {
            toast.success(
              result.launch.status === "already-running"
                ? `「${label}」已在运行，已将其窗口调到前台。`
                : `已打开「${label}」。首次使用请在新窗口内登录对应${appNoun}，登录数据会保存在此实例。`,
            );
          } else {
            showMessage(
              `打开实例「${label}」失败`,
              result.launch.error?.friendly || "启动失败，请稍后重试。",
              result.launch.error?.detail,
            );
          }
        } else {
          toast.success(`已创建「${label}」。`);
        }
      } else {
        setNameError(errorText(result.error));
        invalidateProfiles();
      }
    });
  };

  const handleRenameSubmit = async (pid: string, label: string) => {
    if (!activeId || hasBusy("rename")) return;
    setNameError("");
    await withBusy("rename", async () => {
      const result = await renameProfile(activeId, pid, label);
      if (result.ok) {
        setNameDialog(null);
        toast.success(`已将实例重命名为「${label}」。`);
        invalidateProfiles();
      } else {
        setNameError(errorText(result.error));
      }
    });
  };

  // ---- 关闭 / 删除 -------------------------------------------------------
  const askStop = (profile: Profile) => {
    setConfirmState({ kind: "stop", pid: profile.name, label: labelOf(profile.name) });
  };

  const askDelete = (profile: Profile) => {
    const label = labelOf(profile.name);
    if (profile.running) {
      showMessage(
        "暂时无法删除",
        `「${label}」正在运行`,
        "请先关闭该实例，再执行删除，以免误删正在使用的数据。\n可在卡片的「更多 → 关闭实例」中关闭它。",
      );
      return;
    }
    setConfirmState({ kind: "delete", pid: profile.name, label });
  };

  const handleConfirm = async () => {
    if (!confirmState || !activeId) return;
    setDialogStage("");
    const { kind, pid, label } = confirmState;
    if (kind === "stop") {
      await withBusy(`stop:${pid}`, async () => {
        const result = await stopProfile(activeId, pid, setDialogStage);
        if (result.ok) {
          toast.success(
            result.status === "stopped"
              ? `已关闭「${label}」的实例窗口。`
              : `「${label}」当前没有在运行。`,
          );
        } else {
          showMessage(
            `关闭实例「${label}」失败`,
            result.error?.friendly || "关闭失败，请稍后重试。",
            result.error?.detail,
          );
        }
        invalidateProfiles();
      });
    } else {
      await withBusy(`remove:${pid}`, async () => {
        const result = await removeProfile(activeId, pid, setDialogStage);
        if (result.ok) {
          toast.success(`已将「${label}」移到回收站。`);
        } else {
          showMessage(
            `删除实例「${label}」失败`,
            result.error?.friendly || "删除失败，请稍后重试。",
            result.error?.detail,
          );
        }
        invalidateProfiles();
      });
    }
    setConfirmState(null);
  };

  // ---- 通知 --------------------------------------------------------------
  const notices: NoticeItem[] = [];
  if (adapterScan) {
    for (const item of adapterScan.errors) {
      notices.push({
        level: "warning",
        text: `适配器加载失败：${item.dir} —— ${item.message}（已跳过）`,
      });
    }
    if (adapterScan.adaptersMissing) {
      notices.push({
        level: "warning",
        text:
          `未找到适配器目录：${adapterScan.adaptersDir}。请确认 adapters 目录与程序位于同一位置，` +
          "或设置环境变量 MINDMUX_ADAPTERS_DIR。",
      });
    }
    if (
      adapterScan.ok &&
      adapterScan.adapters.length === 0 &&
      !adapterScan.adaptersMissing
    ) {
      notices.push({
        level: "error",
        text:
          "没有可用的应用适配器。请在适配器目录中放入 <id>\\adapter.json " +
          "与后台脚本，然后点击「重新扫描」。",
      });
    }
  }
  if (activeAdapter && doctorView) {
    for (const item of doctorView.notices) {
      notices.push({
        level: item.level,
        text: item.text,
        check: true,
      });
    }
    const doctorError = doctorQuery.data?.error;
    if (!doctorQuery.data?.ok && doctorError) {
      notices.push({
        level: "error",
        text: `环境检查失败：${doctorError.friendly}`,
        check: true,
      });
    }
  }

  // ---- 内容区 ------------------------------------------------------------
  let body: ReactNode;
  if (adaptersQuery.isPending) {
    body = <LoadingState text="正在读取应用适配器…" />;
  } else if (!activeAdapter) {
    const scanError: ApiError | undefined = adapterScan?.error;
    body = (
      <AdaptersEmptyState
        adaptersDir={adapterScan?.adaptersDir ?? ""}
        errors={adapterScan?.errors ?? []}
        error={scanError ? errorText(scanError) : undefined}
        onRefresh={() => void handleRefreshList()}
      />
    );
  } else if (profilesQuery.isPending) {
    body = <LoadingState text="正在读取实例列表…" />;
  } else if (profilesData && !profilesData.ok) {
    body = (
      <ListErrorState
        description={profilesData.error?.friendly || "无法读取实例列表，请稍后重试。"}
        detail={profilesData.error?.detail}
        onRetry={() => void handleRefreshList()}
        onCheck={() => void handleCheckDoctor()}
      />
    );
  } else if (!profilesData) {
    body = <LoadingState text="正在读取实例列表…" />;
  } else {
    const managedProfiles = profilesData.profiles;
    const defaultInfo = profilesData.defaultInstance;
    const managedView =
      managedProfiles.length === 0 ? (
        <InstanceEmptyState
          noun={noun}
          appName={activeAdapter.name}
          canCreate={Boolean(doctorView?.canCreate)}
          onCreate={openNewDialog}
        />
      ) : (
        <div className="space-y-2">
          <div className="flex min-h-8 items-center gap-3">
            <div className="min-w-0 flex-1">
              <div className="flex items-center gap-1 text-caption font-semibold text-fg-2">
                <h2 className="m-0 text-caption font-semibold">
                  已添加 · {managedProfiles.length}
                </h2>
              </div>
            </div>
            <span className="shrink-0 text-caption text-fg-3">{summary}</span>
          </div>
          <div className="grid grid-cols-1 gap-2 xl:grid-cols-2">
            {managedProfiles.map((profile, index) => (
              <InstanceCard
                key={profile.name}
                profile={profile}
                index={index}
                meta={metas[profile.name]}
                canOpen={Boolean(doctorView?.canOpen)}
                busyOpen={hasBusy(`open:${profile.name}`)}
                busyOther={["stop", "remove", "dir"].some((action) =>
                  hasBusy(`${action}:${profile.name}`),
                )}
                onOpen={() => void handleOpen(profile)}
                onOpenDir={() => void handleOpenDir(profile.name)}
                onRename={() => openRenameDialog(profile)}
                onStop={() => askStop(profile)}
                onDelete={() => askDelete(profile)}
              />
            ))}
          </div>
        </div>
      );
    body = defaultInfo ? (
      <div className="space-y-3">
        <DefaultInstanceBar
          info={defaultInfo}
          busy={hasBusy("default")}
          onOpen={() => void handleOpenDefault()}
        />
        {managedView}
      </div>
    ) : (
      managedView
    );
  }

  const useAppWindowControls = isWindows() || isLinux();
  const pillStyles = PILL_STYLE[doctorView?.pillLevel ?? "pending"];
  const isRenaming = nameDialog?.kind === "rename";
  const nameBusy = hasBusy("create") || hasBusy("rename");
  const confirmPending = confirmState
    ? hasBusy(`stop:${confirmState.pid}`) || hasBusy(`remove:${confirmState.pid}`)
    : false;
  const managedTotal = profilesData?.ok ? profilesData.profiles.length : null;
  const managedRunning = profilesData?.ok
    ? profilesData.profiles.filter((profile) => profile.running).length
    : null;

  return (
    <WindowControlsContext.Provider
      value={useAppWindowControls ? <WindowControls /> : null}
    >
      <div className="flex h-screen overflow-hidden bg-app text-fg-1 selection:bg-action/25">
        <Sidebar
          adapters={adapters}
          activeId={activeId}
          collapsed={collapsed}
          onToggle={() => setManualCollapsed(!collapsed)}
          onSelect={(id) => {
            if (id !== activeId) {
              setActiveId(id);
            }
          }}
          onOpenSettings={() => setSettingsOpen(true)}
          onRefreshList={() => void handleRefreshList()}
          runningCount={managedRunning}
          totalCount={managedTotal}
          refreshPending={hasBusy("list")}
        />

        <main className="relative isolate flex min-w-0 flex-1 flex-col overflow-hidden bg-app">
          <AppPageHeader
            variant="app"
            icon={
              <AppGlyph
                name={activeAdapter?.name || "MindMux"}
                accent={activeAdapter?.accent || "#F97316"}
                adapterId={activeAdapter?.id}
                size={20}
                badgeClassName="bg-app"
              />
            }
            title={activeAdapter?.name || "MindMux"}
            subtitle={activeAdapter ? noun : "应用适配器"}
            actions={
              <>
                <TaskHistory />
                {doctorView && (
                  <span
                    className={cn(
                      "inline-flex h-7 items-center gap-1.5 whitespace-nowrap rounded-full px-2.5 text-caption font-medium",
                      pillStyles.box,
                    )}
                    title="当前环境状态"
                  >
                    <span
                      aria-hidden="true"
                      className={cn("h-1.5 w-1.5 rounded-full", pillStyles.dot)}
                    />
                    {doctorView.pillText}
                  </span>
                )}
                <Button
                  variant="default"
                  size="regular"
                  onClick={openNewDialog}
                  disabled={
                    !activeAdapter ||
                    !doctorView?.canCreate ||
                    hasBusy("create")
                  }
                >
                  <Plus className="h-4 w-4" />
                  新建{noun}
                </Button>
              </>
            }
          />

          <div
            id="main-content"
            className="min-h-0 flex-1 overflow-y-auto scroll-stable overflow-x-hidden px-6 pb-12 pt-4"
          >
            <div className="space-y-4">
              {notices.length > 0 && (
                <NoticeSlot>
                  {notices.map((item, index) => (
                    <Notice
                      key={`${item.level}:${index}`}
                      tone={NOTICE_TONE[item.level]}
                      title={item.text}
                      actions={
                        item.check ? (
                          <Button
                            variant="neutral"
                            size="compact"
                            disabled={hasBusy("doctor")}
                            onClick={() => void handleCheckDoctor()}
                          >
                            重新检查
                          </Button>
                        ) : undefined
                      }
                    />
                  ))}
                </NoticeSlot>
              )}
              {body}
            </div>
          </div>
        </main>
      </div>

      {settingsOpen && (
        <SettingsDialog
          open
          onClose={() => setSettingsOpen(false)}
          adapterName={activeAdapter?.name}
          root={profilesData?.root || ""}
          hasAdapter={Boolean(activeAdapter)}
          version={versionQuery.data?.version}
          busy={{
            doctor: hasBusy("doctor"),
            rootDir: hasBusy("rootDir"),
          }}
          onCheckDoctor={() => void handleCheckDoctor()}
          onOpenRootDir={() => void handleOpenRootDir()}
          onCheckUpdate={() => {
            setSettingsOpen(false);
            setUpdateOpen(true);
          }}
        />
      )}

      {updateOpen && (
        <UpdateDialog
          open
          onClose={() => {
            setUpdateOpen(false);
            setSettingsOpen(true);
          }}
        />
      )}

      {nameDialog && (
        <NameDialog
          open
          title={isRenaming ? "重命名实例" : `新建${noun}`}
          description={
            isRenaming
              ? "只修改显示名称，不会移动或改动该实例的数据目录。"
              : `每个${noun}从空的独立数据目录开始，拥有独立的本地数据；不会读取或迁移 ${
                  activeAdapter?.name || ""
                } 的主账号数据。`
          }
          initial={nameInitial}
          primaryText={isRenaming ? "保存" : "创建并打开"}
          secondaryText={isRenaming ? undefined : "仅创建"}
          busy={nameBusy}
          stage={hasBusy("create") ? dialogStage : undefined}
          error={nameError}
          onPrimary={(label) => {
            if (nameDialog?.kind === "rename") {
              void handleRenameSubmit(nameDialog.pid, label);
            } else {
              void handleCreate(label, true);
            }
          }}
          onSecondary={(label) => void handleCreate(label, false)}
          onClose={() => {
            if (!nameBusy) {
              setNameDialog(null);
              setNameError("");
            }
          }}
        />
      )}

      {confirmState && (
        <ConfirmDialog
          open
          title={confirmState.kind === "stop" ? "关闭这个实例？" : "删除这个实例？"}
          message={
            confirmState.kind === "stop"
              ? `要关闭「${confirmState.label}」这个实例吗？\n\n该实例的窗口会被强制结束（窗口会隐藏到系统托盘或直接关闭，相关进程会被终止）；其他实例不受影响。`
              : `确定要删除「${confirmState.label}」吗？\n\n该实例的本地登录、缓存和配置将被移到回收站，${noun}本身不受影响。`
          }
          confirmText={confirmState.kind === "stop" ? "关闭实例" : "移到回收站"}
          variant="destructive"
          pending={confirmPending}
          stage={confirmPending ? dialogStage : undefined}
          onConfirm={() => void handleConfirm()}
          onCancel={() => setConfirmState(null)}
        />
      )}

      {message && (
        <MessageDialog
          open
          title={message.title}
          message={message.message}
          detail={message.detail}
          buttonText={message.buttonText}
          onClose={() => setMessage(null)}
        />
      )}
    </WindowControlsContext.Provider>
  );
}
