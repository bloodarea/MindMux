import { invoke } from "@tauri-apps/api/core";

/**
 * MindMux 前端 ↔ Python 后台桥接层。
 *
 * 在 Tauri 里通过 `invoke("api_request")` 走本地 IPC（Rust 转发到 Python 桥接服务）；
 * 在浏览器里单独跑前端（Vite dev）时走同源 `/api`（Vite 代理到 127.0.0.1:17890）。
 */

export type NoticeLevel = "error" | "warning" | "success" | "info";

export interface Adapter {
  id: string;
  name: string;
  subtitle: string;
  description: string;
  accent: string;
  itemNoun: string;
  order: number;
}

export interface AdapterScan {
  ok: boolean;
  adapters: Adapter[];
  errors: { dir: string; message: string }[];
  adaptersDir: string;
  adaptersMissing: boolean;
  error?: ApiError;
}

export interface ApiError {
  code: string;
  message: string;
  friendly: string;
  detail: string;
}

export interface Profile {
  name: string;
  running: boolean;
  pid?: number | null;
  loggedIn: boolean;
}

export interface ProfileMeta {
  label?: string;
  created?: string;
}

export interface DefaultInstanceInfo {
  running: boolean;
  pid?: number | null;
  loggedIn?: boolean;
}

export interface ProfilesResult {
  ok: boolean;
  root: string;
  profiles: Profile[];
  metas: Record<string, ProfileMeta>;
  summary: string;
  defaultInstance?: DefaultInstanceInfo | null;
  error?: ApiError;
}

export type DoctorState = "pending" | "ok" | "blocked" | "error";
export type PillLevel = "pending" | "ok" | "warn" | "error";

export interface DoctorView {
  state: DoctorState;
  pillText: string;
  pillLevel: PillLevel;
  canOpen: boolean;
  canCreate: boolean;
  notices: { level: NoticeLevel; text: string }[];
}

export interface DoctorResult {
  ok: boolean;
  view: DoctorView;
  error?: ApiError;
}

export interface LaunchResult {
  ok: boolean;
  status?: string;
  pid?: number | null;
  verified?: boolean;
  name?: string;
  error?: ApiError;
}

export interface CreateResult {
  ok: boolean;
  pid?: string;
  label?: string;
  launch?: LaunchResult | null;
  requestId?: string;
  error?: ApiError;
}

export interface RenameResult {
  ok: boolean;
  meta?: ProfileMeta;
  error?: ApiError;
}

export interface SimpleResult {
  ok: boolean;
  status?: string;
  stopped?: boolean;
  name?: string;
  error?: ApiError;
}

export interface VersionResult {
  ok: boolean;
  version?: string;
  product?: string;
  platform?: string;
  channel?: string;
  error?: ApiError;
}

export interface UpdateLastError {
  stage?: string;
  reason?: string;
  error?: string;
  time?: string;
}

export interface UpdateStatusResult extends VersionResult {
  state?: "idle" | "ready" | "applying";
  phase?: string;
  transactionId?: string;
  preparedAt?: string;
  launcherVersion?: string;
  lastError?: UpdateLastError | null;
  applied?: { version?: string; at?: string } | null;
  /** status 接口里 version 是「待应用版本」 */
  version?: string;
}

export interface UpdateCheckResult extends VersionResult {
  currentVersion?: string;
  latestVersion?: string;
  updateAvailable?: boolean;
  prerelease?: boolean;
  releaseName?: string;
  releaseUrl?: string;
  publishedAt?: string;
  checkedAt?: string;
  cached?: boolean;
}

export interface UpdatePrepareResult extends VersionResult {
  packageSha256?: string;
  packageBytes?: number;
  dataVersion?: number;
  minLauncherVersion?: string;
  launcherVerified?: boolean;
  preparedAt?: string;
}

export interface UpdateApplyResult extends VersionResult {
  accepted?: boolean;
  restarting?: boolean;
  alreadyApplying?: boolean;
}

const hasTauri =
  typeof window !== "undefined" && "__TAURI_INTERNALS__" in window;

async function request<T>(
  method: "GET" | "POST" | "PATCH" | "DELETE",
  path: string,
  body?: unknown,
): Promise<T> {
  if (hasTauri) {
    return invoke<T>("api_request", { method, path, body: body ?? null });
  }
  const res = await fetch(path, {
    method,
    cache: "no-store",
    signal: path.startsWith("/api/tasks") ? AbortSignal.timeout(15_000) : undefined,
    headers:
      body !== undefined ? { "Content-Type": "application/json" } : undefined,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  return (await res.json()) as T;
}

export function bridgeError(
  code: string,
  message: string,
  friendly: string,
): ApiError {
  return { code, message, friendly, detail: "" };
}

/** 生成一次逻辑请求的幂等标识：传输层重试时复用同一个 id，后台据此去重。 */
export function makeRequestId(): string {
  const cryptoObj = typeof globalThis !== "undefined" ? globalThis.crypto : undefined;
  if (cryptoObj && typeof cryptoObj.randomUUID === "function") {
    return cryptoObj.randomUUID();
  }
  return `req-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
}

/** 统一兜底：传输层失败（桥接服务没起来等）也返回结构化错误。 */
async function safe<T extends { ok: boolean; error?: ApiError }>(
  work: () => Promise<T>,
  fallback: T,
): Promise<T> {
  try {
    return await work();
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error);
    return {
      ...fallback,
      ok: false,
      error: bridgeError(
        "bridge_unavailable",
        message,
        "无法连接 MindMux 后台服务，请稍后重试。",
      ),
    };
  }
}

const enc = encodeURIComponent;

export interface TaskSummary {
  taskId: string;
  operation: string;
  updatedAt: number;
  state: "queued" | "running" | "succeeded" | "failed";
  stage: string;
}

type Outcome = { ok: boolean; error?: ApiError };
type TaskReply<T> =
  | { ok: false; error: ApiError }
  | (TaskSummary & { ok: true; result?: T });
type Progress = (stage: string) => void;
const wait = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms));

export function getTasks() {
  return safe(
    () => request<Outcome & { tasks: TaskSummary[] }>("GET", "/api/tasks"),
    { ok: false, tasks: [] },
  );
}

interface TaskEvent {
  time: number;
  pid: number;
  source: string;
  stage: string;
}

export function getTaskLog(id: string) {
  return safe(
    () => request<Outcome & { events: TaskEvent[] }>("GET", `/api/tasks/${enc(id)}/logs`),
    { ok: false, events: [] },
  );
}

export function getTaskFailure(id: string) {
  return safe(async () => {
    const reply = await request<TaskReply<Outcome>>("GET", `/api/tasks/${enc(id)}`);
    return reply.ok ? reply.result ?? { ok: false } : reply;
  }, { ok: false });
}

// 传输中断时操作可能已经执行。相同参数的手动重试继续查询原任务，
// 只有尚未拿到 taskId 才用同一 requestId 再提交。读操作每次都要取最新数据。
const pendingWrites = new Map<string, { requestId: string; taskId?: string }>();

async function task<T extends Outcome>(
  method: "GET" | "POST" | "DELETE",
  path: string,
  fallback: T,
  progress?: Progress,
  body: Record<string, unknown> = {},
  requestId?: string,
): Promise<T> {
  const key = JSON.stringify([method, path, body, requestId]);
  const ticket = pendingWrites.get(key) ?? { requestId: requestId ?? makeRequestId() };
  if (method !== "GET") pendingWrites.set(key, ticket);
  const submission = { method, path, body, requestId: ticket.requestId };
  let delay = 120;
  let failures = 0;
  for (;;) {
    let reply: TaskReply<T>;
    try {
      reply = ticket.taskId
        ? await request("GET", `/api/tasks/${enc(ticket.taskId)}`)
        : await request("POST", "/api/tasks", submission);
      if (!reply || typeof reply.ok !== "boolean") throw new Error("任务响应无效");
      if (reply.ok) {
        if (!reply.taskId || (ticket.taskId && ticket.taskId !== reply.taskId)) {
          throw new Error("任务标识无效");
        }
        ticket.taskId = reply.taskId;
        if (!["queued", "running", "succeeded", "failed"].includes(reply.state)) {
          throw new Error("任务状态无效");
        }
        if ((reply.state === "succeeded" || reply.state === "failed") &&
          typeof reply.result?.ok !== "boolean") throw new Error("任务结果无效");
      } else if (reply.error?.code === "internal_error") {
        throw new Error(reply.error.message);
      }
      failures = 0;
    } catch (error) {
      if (++failures > 3) {
        const id = ticket.taskId ?? ticket.requestId;
        return { ...fallback, error: bridgeError("bridge_unavailable", String(error),
          `暂时无法确认任务结果（${id}）。请查看任务记录或重试。`) };
      }
      progress?.("连接中断，正在重试…");
      await wait(300 * 2 ** (failures - 1));
      continue;
    }
    if (!reply.ok || reply.state === "succeeded" || reply.state === "failed") {
      if (pendingWrites.get(key) === ticket) pendingWrites.delete(key);
      if (!reply.ok) return { ...fallback, error: reply.error };
      return { ...fallback, ...reply.result };
    }
    progress?.(reply.stage || (reply.state === "queued" ? "排队中…" : "执行中…"));
    await wait(delay);
    delay = Math.min(1000, delay * 2);
  }
}

export function getAdapters(): Promise<AdapterScan> {
  return safe(
    () => request<AdapterScan>("GET", "/api/adapters"),
    {
      ok: false,
      adapters: [],
      errors: [],
      adaptersDir: "",
      adaptersMissing: false,
    },
  );
}

export function getDoctor(adapterId: string): Promise<DoctorResult> {
  return task<DoctorResult>("GET", `/api/adapters/${enc(adapterId)}/doctor`,
    {
      ok: false,
      view: {
        state: "error",
        pillText: "环境检查失败",
        pillLevel: "error",
        canOpen: false,
        canCreate: false,
        notices: [],
      },
    },
  );
}

export function getProfiles(adapterId: string): Promise<ProfilesResult> {
  return task<ProfilesResult>("GET", `/api/adapters/${enc(adapterId)}/profiles`,
    {
      ok: false,
      root: "",
      profiles: [],
      metas: {},
      summary: "0 个实例 · 0 个运行中",
    },
  );
}

export function createProfile(
  adapterId: string,
  label: string,
  launch: boolean,
  requestId?: string,
  progress?: Progress,
): Promise<CreateResult> {
  return task<CreateResult>(
    "POST", `/api/adapters/${enc(adapterId)}/profiles`, { ok: false },
    progress, { label, launch }, requestId,
  );
}

export function openProfile(
  adapterId: string,
  pid: string,
): Promise<LaunchResult> {
  return task<LaunchResult>(
    "POST", `/api/adapters/${enc(adapterId)}/profiles/${enc(pid)}/open`,
    { ok: false },
  );
}

export function stopProfile(
  adapterId: string,
  pid: string,
  progress?: Progress,
): Promise<SimpleResult> {
  return task<SimpleResult>(
    "POST", `/api/adapters/${enc(adapterId)}/profiles/${enc(pid)}/stop`,
    { ok: false }, progress,
  );
}

export function removeProfile(
  adapterId: string,
  pid: string,
  progress?: Progress,
): Promise<SimpleResult> {
  return task<SimpleResult>(
    "DELETE", `/api/adapters/${enc(adapterId)}/profiles/${enc(pid)}`,
    { ok: false }, progress,
  );
}

/** 打开/唤起系统原版 ChatGPT（不进入 MindMux 隔离目录，也不会改动它的数据）。 */
export function openDefaultInstance(adapterId: string): Promise<SimpleResult> {
  return task<SimpleResult>(
    "POST", `/api/adapters/${enc(adapterId)}/default/open`,
    { ok: false },
  );
}

export function renameProfile(
  adapterId: string,
  pid: string,
  label: string,
): Promise<RenameResult> {
  return safe(
    () =>
      request<RenameResult>(
        "PATCH",
        `/api/adapters/${enc(adapterId)}/profiles/${enc(pid)}`,
        { label },
      ),
    { ok: false },
  );
}

export function openDirectory(
  kind: "profile" | "root" | "adapters",
  adapterId?: string,
  pid?: string,
): Promise<SimpleResult> {
  return safe(
    () =>
      request<SimpleResult>("POST", "/api/open-dir", {
        kind,
        adapterId: adapterId ?? null,
        pid: pid ?? null,
      }),
    { ok: false },
  );
}

export function getVersion(): Promise<VersionResult> {
  return safe(() => request<VersionResult>("GET", "/api/version"), { ok: false });
}

export function getUpdateStatus(): Promise<UpdateStatusResult> {
  return safe(() => request<UpdateStatusResult>("GET", "/api/update/status"), { ok: false });
}

export function checkUpdate(force = false, progress?: Progress): Promise<UpdateCheckResult> {
  return task<UpdateCheckResult>(
    "GET", `/api/update/check${force ? "?force=1" : ""}`, { ok: false }, progress,
  );
}

export function prepareUpdate(progress?: Progress): Promise<UpdatePrepareResult> {
  return task<UpdatePrepareResult>("POST", "/api/update/prepare", { ok: false }, progress);
}

export function applyUpdate(progress?: Progress): Promise<UpdateApplyResult> {
  return task<UpdateApplyResult>("POST", "/api/update/apply", { ok: false }, progress);
}

/** 从后端返回的错误对象拼出可直接显示给用户的完整文本。 */
export function errorText(error?: ApiError): string {
  if (!error) return "操作失败，请稍后重试。";
  const friendly = error.friendly || error.message || "操作失败，请稍后重试。";
  if (error.detail) return `${friendly}\n\n${error.detail}`;
  return friendly;
}
