// node --test web/tests/tasks.test.mjs (Node 22.18+)
import assert from "node:assert/strict";
import test from "node:test";
import * as api from "../src/lib/api.ts";

const queued = { ok: true, state: "queued", stage: "等待执行", taskId: "task-1" };
const done = (result) => ({ ...queued, state: result.ok ? "succeeded" : "failed", result });
const error = { code: "task_interrupted", message: "中断", friendly: "后台退出", detail: "" };

function bridge(t, ...replies) {
  const calls = [];
  t.mock.method(globalThis, "setTimeout", (callback) => queueMicrotask(callback));
  t.mock.method(globalThis, "fetch", async (path, options) => {
    calls.push({ method: options.method, path, body: options.body && JSON.parse(options.body) });
    const next = replies.shift();
    if (next instanceof Error) throw next;
    return Response.json(next);
  });
  return calls;
}

test("lost submission and poll replies preserve identity and progress", async (t) => {
  const result = { ok: true, pid: "p1", launch: { ok: false, error } };
  const calls = bridge(t, new Error(), queued, new Error(),
    { ...queued, state: "running", stage: "创建中" }, done(result));
  const stages = [];
  assert.deepEqual(await api.createProfile("a", "测试", true, "id-1", (s) => stages.push(s)), result);
  assert.deepEqual(calls[0], { method: "POST", path: "/api/tasks", body: {
    requestId: "id-1", method: "POST", path: "/api/adapters/a/profiles", body: { label: "测试", launch: true },
  } });
  assert.deepEqual(calls[1], calls[0]);
  assert.deepEqual(calls.slice(2).map((c) => `${c.method} ${c.path}`), Array(3).fill("GET /api/tasks/task-1"));
  assert.deepEqual(stages, ["连接中断，正在重试…", "等待执行", "连接中断，正在重试…", "创建中"]);
});

test("manual retries resume unknown writes and fresh operations get new IDs", async (t) => {
  const offline = Array(4).fill(new Error());
  const calls = bridge(t, ...offline, queued, ...offline, done({ ok: true }), done({ ok: true }));
  assert.equal((await api.prepareUpdate()).error.code, "bridge_unavailable");
  assert.equal((await api.prepareUpdate()).error.code, "bridge_unavailable");
  assert.ok((await api.prepareUpdate()).ok);
  assert.ok((await api.prepareUpdate()).ok);
  const ids = calls.filter((c) => c.method === "POST").map((c) => c.body.requestId);
  assert.equal(ids.length, 6);
  assert.deepEqual(ids.slice(0, 5), Array(5).fill(ids[0]));
  assert.notEqual(ids[0], ids[5]);
});

test("structured errors preserve doctor and profiles fallbacks", async (t) => {
  const calls = bridge(t, done({ ok: false, error }), { ok: false, error }, queued, done({ ok: false, error }));
  const doctor = await api.getDoctor("a");
  assert.deepEqual(doctor.error, error);
  assert.equal(doctor.view.state, "error");
  const profiles = await api.getProfiles("a");
  assert.deepEqual(profiles.error, error);
  assert.deepEqual(profiles.profiles, []);
  assert.deepEqual(await api.checkUpdate(true), { ok: false, error });
  assert.equal(calls[2].body.path, "/api/update/check?force=1");
});

test("profile mutations, default launch and update apply submit as tasks", async (t) => {
  const calls = bridge(t, ...Array(5).fill(done({ ok: true })));
  await api.openProfile("a", "p");
  await api.stopProfile("a", "p");
  await api.removeProfile("a", "p");
  await api.openDefaultInstance("a");
  await api.applyUpdate();
  assert.deepEqual(calls.map(({ body }) => `${body.method} ${body.path}`), [
    "POST /api/adapters/a/profiles/p/open", "POST /api/adapters/a/profiles/p/stop",
    "DELETE /api/adapters/a/profiles/p", "POST /api/adapters/a/default/open", "POST /api/update/apply",
  ]);
  assert.ok(calls.every((c) => c.path === "/api/tasks" && c.body.requestId));
});

test("task history, launcher logs and error detail are read-only", async (t) => {
  const events = [
    { source: "bridge", pid: 10, stage: "提交更新", time: 100 },
    { source: "launcher", pid: 20, stage: "重启", time: 101 },
  ];
  const calls = bridge(t, { ok: true, tasks: [queued] }, { ok: true, events }, done({ ok: false, error }));
  assert.deepEqual((await api.getTasks()).tasks, [queued]);
  assert.deepEqual((await api.getTaskLog(queued.taskId)).events, events);
  assert.deepEqual((await api.getTaskFailure(queued.taskId)).error, error);
  assert.deepEqual(calls.map((c) => `${c.method} ${c.path}`), [
    "GET /api/tasks", "GET /api/tasks/task-1/logs", "GET /api/tasks/task-1",
  ]);
});
