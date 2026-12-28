# -*- coding: utf-8 -*-
"""真实 ChatGPT 适配器 + 真实 Tkinter 界面回调的集成验收（不读取/登录账号）。

在真实 Tk mainloop 中，通过程序化调用与按钮相同的回调入口驱动 MultiOpenApp：
  doctor/list → 新建 A 并打开 → 新建 B 并打开 → 验证两个真实 ChatGPT 实例并行
  → 停止 A（B 继续运行）→ 重开 A 并验证同一数据目录持久 → 停止并删除 A/B。

启动使用 MULTIOPEN_TEST_MINIMIZE=1，使真实 ChatGPT 测试实例最小化；所有临时
profile 位于 ASCII 临时根，绝不触碰默认 ChatGPT 数据。结束后清理。

    python tests/integration_real_gui.py --json docs/verification-integration.json
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import tkinter as tk
import traceback
import faulthandler

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT = os.path.dirname(HERE)
SRC = os.path.join(PROJECT, "src")
if SRC not in sys.path:
    sys.path.insert(0, SRC)

import app as appmod  # noqa: E402
import ui_model as model  # noqa: E402

PWSH = shutil.which("pwsh") or shutil.which("powershell.exe") or "pwsh"
DEBUG_LOG = os.path.join(PROJECT, "docs", "integration-debug.log")
_DBG = None


def audit(message):
    global _DBG
    try:
        if _DBG is None:
            _DBG = open(DEBUG_LOG, "a", encoding="utf-8")
        _DBG.write("%s %s\n" % (time.strftime("%H:%M:%S"), message))
        _DBG.flush()
    except Exception:
        pass


class IntegrationFailure(AssertionError):
    pass


def check(cond, message):
    if not cond:
        raise IntegrationFailure(message)
    print("[PASS]", message, flush=True)


def get_chatgpt_main_pids():
    ps = (
        "$ErrorActionPreference='SilentlyContinue';"
        "@(Get-CimInstance Win32_Process -Filter \"Name='ChatGPT.exe'\" | "
        "Where-Object { $_.CommandLine -and $_.CommandLine -notmatch '--type=' } | "
        "ForEach-Object { [int]$_.ProcessId }) -join ','"
    )
    out = subprocess.run([PWSH, "-NoProfile", "-NonInteractive", "-Command", ps],
                         capture_output=True, text=True, encoding="utf-8", errors="replace",
                         timeout=20)
    raw = (out.stdout or "").strip()
    return sorted(int(x) for x in raw.split(",") if x.strip().isdigit())


def file_count(path):
    total = 0
    for _base, _dirs, files in os.walk(path):
        total += len(files)
    return total


def live_profiles(client):
    payload = client.list_profiles()
    rows = payload.get("profiles") if isinstance(payload, dict) else None
    return rows if isinstance(rows, list) else []


class Driver:
    def __init__(self, root, app, base, summary, baseline_pids):
        self.root = root
        self.app = app
        self.base = base
        self.summary = summary
        self.baseline_pids = baseline_pids
        self.phase = "init"
        self.phase_start = time.time()
        self.finished = False
        self.ok = False
        self.error = None
        self.created = []
        self.pid_a = None
        self.main_a = None
        self.pid_b = None
        self.main_b = None
        self.counts_before = {}
        self.before_ids = set()

    def set_phase(self, phase, timeout):
        self.phase = phase
        self.phase_start = time.time()
        self.timeout = timeout

    def again(self):
        self.root.after(80, self.tick)

    def check_timeout(self):
        if time.time() - self.phase_start > self.timeout:
            raise IntegrationFailure("超时等待阶段 %s（%.0fs）" % (self.phase, self.timeout))

    def start_create(self, label):
        s = self.app.session
        self.before_ids = set(p["name"] for p in s.profiles)
        self.app.open_new_dialog()
        self.root.update_idletasks()
        dlg = self.app._new_dialog
        check(dlg is not None, "新建对话框已创建：" + label)
        dlg.var.set(label)
        dlg._submit(True)

    def new_item(self):
        s = self.app.session
        if s is None or s.ops:
            return None
        return next((p for p in s.profiles
                     if p["name"] not in self.before_ids and p.get("running")), None)

    def inspect_created(self, label, pid, initial_main_pid):
        s = self.app.session
        live = next(p for p in live_profiles(s.client) if p["name"] == pid)
        check(live.get("running") is True and live.get("pid"),
              "真实 ChatGPT 实例已运行：" + label)
        check(os.path.isfile(os.path.join(s.client.root, pid, "profile.json")),
              "profile.json 存在：" + label)
        meta = model.read_profile_meta(s.client.root, pid)
        check((meta or {}).get("label") == label, "显示名已保存：" + label)
        cmd_path = os.path.join(s.client.root, pid, "launch.cmd")
        with open(cmd_path, "r", encoding="ascii", newline="") as fh:
            cmd_lines = fh.read().split("\r\n")
        check(len(cmd_lines) == 5 and cmd_lines[0] == "@echo off",
              "launch.cmd 精确 4 行：" + label)
        codex_home = os.path.join(s.client.root, pid, "codex-home")
        electron = os.path.join(s.client.root, pid, "electron")
        check(cmd_lines[1] == 'set "CODEX_HOME=' + codex_home + '"',
              "CODEX_HOME 指向本实例：" + label)
        check(cmd_lines[2] == 'set "CODEX_ELECTRON_USER_DATA_PATH=' + electron + '"',
              "Electron userData 指向本实例：" + label)
        check('--user-data-dir="' + electron + '"' in cmd_lines[3],
              "--user-data-dir 指向本实例：" + label)
        counts = {}
        for sub, d in (("codex-home", codex_home), ("electron", electron)):
            c = file_count(d)
            check(c > 10, "隔离目录已有应用写入：%s\\%s files=%d" % (pid, sub, c))
            counts[(pid, sub)] = c
        return live["pid"], counts

    def tick(self):
        if self.finished:
            return
        s0 = self.app.session
        audit("tick phase=%s ops=%r poll=%r profiles=%r" % (
            self.phase, sorted(s0.ops.keys()) if s0 else None,
            getattr(s0, "poll_inflight", None) if s0 else None,
            [(p.get("name"), p.get("running")) for p in s0.profiles] if s0 else None))
        try:
            self.check_timeout()
            s = self.app.session
            if self.phase == "init":
                if (s is not None and s.adapter.id == "chatgpt" and s.doctor_loaded
                        and s.list_loaded and not s.ops):
                    check(s.adapter.backend.endswith(
                        os.path.join("adapters", "chatgpt", "launcher.ps1")),
                        "已加载真实 adapters/chatgpt/launcher.ps1")
                    check(s.client.root == os.path.join(self.base, "profiles", "chatgpt"),
                          "ChatGPT 数据根指向临时 MULTIOPEN_ROOT/chatgpt")
                    check(bool(s.doctor and s.doctor.get("packageInstalled")),
                          "doctor：已检测到本机 ChatGPT 商店应用")
                    check(s.doctor.get("inPackageLaunchAvailable") is True,
                          "doctor：包内启动能力可用")
                    check(s.list_loaded and len(s.profiles) == 0, "初始列表为空")
                    self.summary["doctor"] = {
                        k: s.doctor.get(k) for k in
                        ("packageVersion", "packageFamily", "root", "isolationHooksFound")
                    }
                    self.summary["steps"].append("doctor/list")
                    print("[PASS] 初始 doctor/list 完成")
                    audit("start create A")
                    self.start_create("集成账号 A")
                    self.set_phase("creating_a", 90)
                    self.again()
                    return
            elif self.phase == "creating_a":
                item = self.new_item()
                if item is not None:
                    audit("A ready item=%s" % item)
                    self.pid_a = item["name"]
                    self.created.append(self.pid_a)
                    audit("A created list entry (keep-on-fail safe)")
                    self.main_a, cnt = self.inspect_created("集成账号 A", self.pid_a, None)
                    self.counts_before.update(cnt)
                    self.set_phase("opening_b", 5)
                    audit("start create B")
                    self.start_create("集成账号 B")
                    self.set_phase("creating_b", 90)
                    self.again()
                    return
            elif self.phase == "creating_b":
                item = self.new_item()
                if item is not None:
                    audit("B ready item=%s" % item)
                    self.pid_b = item["name"]
                    self.created.append(self.pid_b)
                    self.main_b, cnt = self.inspect_created("集成账号 B", self.pid_b, None)
                    self.counts_before.update(cnt)
                    check(self.pid_a != self.pid_b and self.main_a != self.main_b,
                          "两个实例 ID 与主进程 PID 均不同")
                    live = {p["name"]: p for p in live_profiles(s.client)}
                    check(live[self.pid_a]["running"] and live[self.pid_b]["running"],
                          "两个真实实例同时运行")
                    now_pids = get_chatgpt_main_pids()
                    check(set(now_pids) - set(self.baseline_pids) == {self.main_a, self.main_b},
                          "新增主进程恰为两个测试实例，默认主实例 PID 集合未变")
                    self.summary["instances"] = [
                        {"id": self.pid_a, "pid": self.main_a, "label": "集成账号 A"},
                        {"id": self.pid_b, "pid": self.main_b, "label": "集成账号 B"},
                    ]
                    self.summary["baseline_unchanged_after_open"] = True
                    self.summary["steps"].append("create-open-two")
                    self.app.stop_profile(s, self.pid_a)
                    self.set_phase("stop_a1", 35)
                    self.again()
                    return
            elif self.phase == "stop_a1":
                if not s.ops and any(p["name"] == self.pid_a and not p["running"]
                                    for p in s.profiles):
                    live = {p["name"]: p for p in live_profiles(s.client)}
                    check(not live[self.pid_a]["running"] and live[self.pid_b]["running"]
                          and live[self.pid_b]["pid"] == self.main_b,
                          "关闭 A 后 A 已停止、B 保持原 PID 继续运行")
                    self.summary["steps"].append("stop-A-keeps-B")
                    self.app.open_profile(self.pid_a)
                    self.set_phase("reopen_a", 80)
                    self.again()
                    return
            elif self.phase == "reopen_a":
                item = next((p for p in s.profiles
                             if p["name"] == self.pid_a and p.get("running")), None)
                if not s.ops and item is not None:
                    live = {p["name"]: p for p in live_profiles(s.client)}
                    check(live[self.pid_a]["running"] and live[self.pid_a]["pid"] != self.main_a,
                          "A 已在新主进程重新打开")
                    for sub in ("codex-home", "electron"):
                        c_after = file_count(os.path.join(s.client.root, self.pid_a, sub))
                        check(c_after >= self.counts_before[(self.pid_a, sub)],
                              "A 重开仍使用同一目录且文件数未减少：%s %d -> %d" %
                              (sub, self.counts_before[(self.pid_a, sub)], c_after))
                        self.summary.setdefault("relaunch_counts", {})[sub] = [
                            self.counts_before[(self.pid_a, sub)], c_after]
                    self.summary["steps"].append("relaunch-A-persistent")
                    self.app.stop_profile(s, self.pid_a)
                    self.set_phase("stop_a2", 35)
                    self.again()
                    return
            elif self.phase == "stop_a2":
                if not s.ops and any(p["name"] == self.pid_a and not p["running"]
                                    for p in s.profiles):
                    self.app.stop_profile(s, self.pid_b)
                    self.set_phase("stop_b", 35)
                    self.again()
                    return
            elif self.phase == "stop_b":
                if not s.ops and any(p["name"] == self.pid_b and not p["running"]
                                    for p in s.profiles):
                    live = {p["name"]: p for p in live_profiles(s.client)}
                    check(not live[self.pid_a]["running"] and not live[self.pid_b]["running"],
                          "A、B 均已停止")
                    self.summary["steps"].append("stop-all")
                    self.app.delete_profile(s, self.pid_a)
                    self.set_phase("delete_a", 35)
                    self.again()
                    return
            elif self.phase == "delete_a":
                if not s.ops and not any(p["name"] == self.pid_a for p in s.profiles):
                    check(not os.path.exists(os.path.join(s.client.root, self.pid_a)),
                          "实例 A 目录已移入回收站")
                    self.created.remove(self.pid_a)
                    self.app.delete_profile(s, self.pid_b)
                    self.set_phase("delete_b", 35)
                    self.again()
                    return
            elif self.phase == "delete_b":
                if not s.ops and not any(p["name"] == self.pid_b for p in s.profiles):
                    check(not os.path.exists(os.path.join(s.client.root, self.pid_b)),
                          "实例 B 目录已移入回收站")
                    self.created.remove(self.pid_b)
                    check(len(live_profiles(s.client)) == 0, "临时根最终无残留实例")
                    final_pids = get_chatgpt_main_pids()
                    check(set(final_pids) == set(self.baseline_pids),
                          "结束后默认主实例 PID 集合与开始前一致")
                    self.summary["baseline_default_main_pids_after"] = final_pids
                    self.summary["steps"].append("delete-all")
                    print("[PASS] 集成流程全部通过")
                    print("INTEGRATION_REAL_RESULT: PASS")
                    self.ok = True
                    self.finished = True
                    self.root.quit()
                    return
        except Exception as exc:  # noqa: BLE001
            self.error = "%s: %s" % (type(exc).__name__, exc)
            audit("EXCEPTION phase=%s %s\n%s" % (self.phase, self.error, traceback.format_exc()))
            print("INTEGRATION_REAL_RESULT: FAIL")
            print("ERROR:", self.error)
            traceback.print_exc(limit=3)
            self.finished = True
            self.ok = False
            self.root.quit()
            return
        self.root.after(80, self.tick)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", default=os.path.join(PROJECT, "docs", "verification-integration.json"))
    args = ap.parse_args(argv)

    summary = {"started_at": time.strftime("%Y-%m-%d %H:%M:%S"), "steps": []}
    backup_env = dict(os.environ)
    try:
        open(DEBUG_LOG, "w", encoding="utf-8").close()
        dbg_file = open(DEBUG_LOG, "a", encoding="utf-8")
        faulthandler.enable(file=dbg_file, all_threads=True)
        faulthandler.dump_traceback_later(70, repeat=False, file=dbg_file)
    except Exception:
        pass
    base = None
    app = None
    root = None
    driver = None
    s = None
    try:
        temp_parent = os.path.join(os.environ.get("LOCALAPPDATA", tempfile.gettempdir()), "Temp")
        base = tempfile.mkdtemp(prefix="multiopen-ui-real-", dir=temp_parent)
        profiles_base = os.path.join(base, "profiles")
        os.environ["MULTIOPEN_ROOT"] = profiles_base
        os.environ["MULTIOPEN_TEST_MINIMIZE"] = "1"
        for key in ("CHATGPT_MULTI_ROOT", "CHATGPT_MULTI_BACKEND",
                    "CHATGPT_MULTI_TEST_MINIMIZE", "CHATGPT_MULTI_MOCK_STATE",
                    "CHATGPT_MULTI_MOCK_LOG", "CHATGPT_MULTI_MOCK_MODE",
                    "MULTIOPEN_ADAPTERS_DIR"):
            os.environ.pop(key, None)
        summary["temp_root"] = base
        baseline_pids = get_chatgpt_main_pids()
        summary["baseline_default_main_pids"] = baseline_pids
        print("temp_root=", base, " baseline_main_pids=", baseline_pids, flush=True)

        root = tk.Tk()
        app = appmod.MultiOpenApp(root, start_polling=True)
        s = app.session
        driver = Driver(root, app, base, summary, baseline_pids)
        driver.set_phase("init", 30)
        root.after(80, driver.tick)
        root.mainloop()
        if driver.error:
            summary["error"] = driver.error
    except Exception as exc:  # noqa: BLE001
        summary["error"] = "%s: %s" % (type(exc).__name__, exc)
        print("INTEGRATION_REAL_RESULT: FAIL")
        print("ERROR:", summary["error"], flush=True)
        traceback.print_exc(limit=4)
    finally:
        keep_failed = (os.environ.get("MULTIOPEN_INTEGRATION_KEEP_FAIL") == "1"
                       and not (driver and driver.ok and driver.error is None))
        if s is None and app is not None:
            s = app.session
        if s is not None and not keep_failed:
            for pid in list(driver.created if driver else []):
                try:
                    lf = os.path.join(s.client.root, pid, "launcher.log")
                    if os.path.isfile(lf):
                        with open(lf, "r", encoding="ascii", errors="replace") as fh:
                            audit("launcher.log %s:\n%s" % (pid, fh.read()))
                except Exception:
                    pass
            for pid in list(driver.created if driver else []):
                try:
                    s.client.stop(pid)
                except Exception:
                    pass
                try:
                    s.client.remove(pid)
                except Exception:
                    pass
                try:
                    model.remove_profile_meta(s.client.root, pid)
                except Exception:
                    pass
        if app is not None:
            try:
                app.on_close()
            except Exception:
                pass
        elif root is not None:
            try:
                root.destroy()
            except Exception:
                pass
        if keep_failed:
            print("KEEP_ON_FAIL root:", base, flush=True)
        elif base is not None:
            shutil.rmtree(base, ignore_errors=True)
        os.environ.clear()
        os.environ.update(backup_env)
        ok = bool(driver and driver.ok and "error" not in summary)
        summary["finished_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
        summary["result"] = "PASS" if ok else "FAIL"
        try:
            os.makedirs(os.path.dirname(os.path.abspath(args.json)), exist_ok=True)
            with open(args.json, "w", encoding="utf-8") as fh:
                json.dump(summary, fh, ensure_ascii=False, indent=2)
            print("summary:", os.path.abspath(args.json))
        except Exception as exc:  # noqa: BLE001
            print("summary write failed:", exc)
    return 0 if bool(driver and driver.ok and "error" not in summary) else 1


if __name__ == "__main__":
    sys.exit(main())
