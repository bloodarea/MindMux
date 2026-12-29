# -*- coding: utf-8 -*-
"""GUI 自检脚本（开发验证用，不参与 exe 打包）。

用 mock 后台（临时 ASCII 数据根，不触碰真实 ChatGPT / 真实数据根）启动真实
Tkinter 界面，执行两类脚本化场景并截图：

  python src/ui_selftest.py --scenario shots --out docs/screenshots/selftest
  python src/ui_selftest.py --scenario flow  --out docs/screenshots/selftest

  shots: 空状态、新建对话框、实例列表、重命名、删除/关闭确认、hooks 缺失、
         版本未验证、未安装、后台失败等界面截图（布局自检）。
  flow : 用鼠标回调等价的程序化入口走一遍 新建→打开→重命名→关闭→删除 等流程，
         校验 profile.json、mock 后台调用参数与界面提示文案。

全部在临时目录内完成；结束后清理临时目录（--keep 可保留）。
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import ui_model as model  # noqa: E402
import adapter_model  # noqa: E402

# ---------------------------------------------------------------------------
# mock launcher.ps1（按 BACKEND CONTRACT 返回 JSON；状态存放在 MOCK_STATE 文件）
# ---------------------------------------------------------------------------

MOCK_LAUNCHER_PS1 = r'''param(
  [Parameter(Mandatory=$true)][string]$Action,
  [string]$Root = '',
  [string]$Name = '',
  [int]$VerifySeconds = 0,
  [switch]$Minimized
)
$ErrorActionPreference = 'Stop'
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch {}
$mode = $env:MINDMUX_MOCK_MODE
if ([string]::IsNullOrEmpty($mode)) { $mode = 'ok' }
$stateFile = $env:MINDMUX_MOCK_STATE
$logFile = $env:MINDMUX_MOCK_LOG
if ([string]::IsNullOrEmpty($stateFile)) { $stateFile = (Join-Path $Root '.mock-state.json') }
if ([string]::IsNullOrEmpty($logFile)) { $logFile = (Join-Path $Root '.mock-calls.jsonl') }

function Write-JsonOut($obj) {
  $json = $obj | ConvertTo-Json -Compress -Depth 8
  [Console]::Out.WriteLine($json)
}
function Write-Fail([string]$action, [string]$code, [string]$msg) {
  Write-JsonOut @{ ok = $false; action = $action; errorCode = $code; error = $msg }
  exit 1
}
function Read-State {
  if ($stateFile -and (Test-Path -LiteralPath $stateFile)) {
    try {
      $raw = Get-Content -LiteralPath $stateFile -Raw -Encoding utf8
      if ($raw) { return ($raw | ConvertFrom-Json) }
    } catch {}
  }
  return [pscustomobject]@{ profiles = @() }
}
function Write-State($state) {
  if ($stateFile) {
    $json = $state | ConvertTo-Json -Depth 8 -Compress
    Set-Content -LiteralPath $stateFile -Value $json -Encoding utf8
  }
}

if ($logFile) {
  try {
    $entry = @{
      action = $Action
      name = $Name
      root = $Root
      verifySeconds = $VerifySeconds
      minimized = [bool]$Minimized
      mode = $mode
      argv = [Environment]::GetCommandLineArgs()
    }
    Add-Content -LiteralPath $logFile -Value ($entry | ConvertTo-Json -Compress -Depth 5) -Encoding utf8
  } catch {}
}

if ($mode -eq 'backend_fail') {
  if ($Action -eq 'doctor') { Write-Fail $Action 'unsupported_path' 'mock backend_fail: 数据目录不可用' }
  else { Write-Fail $Action 'backend_not_found' 'mock backend_fail: 后台不可用' }
}

if ($Action -eq 'doctor') {
  $installed = $true; $supported = $true; $inPackage = $true; $hooks = $true; $rootAscii = $true
  $version = '26.1218.6710.0'
  if ($mode -eq 'not_installed') { $installed = $false; $supported = $false; $inPackage = $false; $hooks = $false; $version = '' }
  elseif ($mode -eq 'unsupported_version') { $supported = $false }
  elseif ($mode -eq 'hooks_missing') { $hooks = $false }
  elseif ($mode -eq 'root_nonascii') { $rootAscii = $false }
  elseif ($mode -eq 'no_inpackage') { $inPackage = $false }
  Write-JsonOut @{
    ok = $true; action = 'doctor'; packageInstalled = $installed; packageVersion = $version
    packageFamily = 'OpenAI.ChatGPT-Desktop_2p2nqsd0c76g0'; exe = 'C:\Mock\ChatGPT.exe'
    root = $Root; rootAscii = $rootAscii; inPackageLaunchAvailable = $inPackage
    isolationHooksFound = $hooks; supportedVersion = $supported; warnings = @()
  }
  exit 0
}

if ($Action -eq 'list') {
  $state = Read-State
  $items = @()
  foreach ($p in @($state.profiles)) {
    if ($null -eq $p) { continue }
    $items += @{ name = $p.name; running = [bool]$p.running; pid = $p.pid; loggedIn = [bool]$p.loggedIn }
  }
  Write-JsonOut @{ ok = $true; action = 'list'; root = $Root; profiles = $items; default = @{ running = $false; pid = $null; loggedIn = $false } }
  exit 0
}

if ($Action -eq 'prepare') {
  if ($mode -eq 'prepare_fail') { Write-Fail $Action 'invalid_name' 'mock prepare_fail' }
  if ([string]::IsNullOrWhiteSpace($Name)) { Write-Fail $Action 'invalid_name' 'name 不能为空' }
  if ($Name -notmatch '^acc-[0-9a-f]{6}$') { Write-Fail $Action 'invalid_name' ('非法实例标识: ' + $Name) }
  $state = Read-State
  $list = @()
  $exists = $false
  foreach ($p in @($state.profiles)) {
    if ($null -ne $p) { $list += $p; if ($p.name -eq $Name) { $exists = $true } }
  }
  if (-not $exists) { $list += [pscustomobject]@{ name = $Name; running = $false; pid = $null; loggedIn = $false } }
  $state.profiles = @($list)
  Write-State $state
  $dir = Join-Path $Root $Name
  if (-not (Test-Path -LiteralPath $dir)) { New-Item -ItemType Directory -Path $dir -Force | Out-Null }
  Write-JsonOut @{ ok = $true; action = 'prepare'; name = $Name }
  exit 0
}

if ($Action -eq 'launch') {
  $state = Read-State
  $found = $null
  foreach ($p in @($state.profiles)) { if ($null -ne $p -and $p.name -eq $Name) { $found = $p } }
  if ($null -eq $found) { Write-Fail $Action 'profile_not_found' ('找不到实例: ' + $Name) }
  if ($mode -eq 'launch_isolated_fail') { Write-Fail $Action 'profile_data_not_isolated' '未检测到独立数据写入，已中止该实例' }
  if ($mode -eq 'launch_fail') { Write-Fail $Action 'launch_failed' 'mock launch_failed' }
  $status = 'started'
  if ([bool]$found.running) { $status = 'already-running' }
  else {
    $found.running = $true
    $found.pid = 9000 + (Get-Random -Minimum 0 -Maximum 900)
    Write-State $state
  }
  Write-JsonOut @{ ok = $true; action = 'launch'; name = $Name; status = $status; pid = $found.pid; verified = $true }
  exit 0
}

if ($Action -eq 'stop') {
  $state = Read-State
  $found = $null
  foreach ($p in @($state.profiles)) { if ($null -ne $p -and $p.name -eq $Name) { $found = $p } }
  if ($null -eq $found) { Write-Fail $Action 'profile_not_found' ('找不到实例: ' + $Name) }
  if ([bool]$found.running) {
    $found.running = $false
    $found.pid = $null
    Write-State $state
    Write-JsonOut @{ ok = $true; action = 'stop'; name = $Name; status = 'stopped'; stopped = $true }
  } else {
    Write-JsonOut @{ ok = $true; action = 'stop'; name = $Name; status = 'not-running'; stopped = $false }
  }
  exit 0
}

if ($Action -eq 'remove') {
  $state = Read-State
  $found = $false
  $rest = @()
  foreach ($p in @($state.profiles)) {
    if ($null -eq $p) { continue }
    if ($p.name -eq $Name) { $found = $true } else { $rest += $p }
  }
  if (-not $found) { Write-Fail $Action 'profile_not_found' ('找不到实例: ' + $Name) }
  $state.profiles = @($rest)
  Write-State $state
  $dir = Join-Path $Root $Name
  if (Test-Path -LiteralPath $dir) { Remove-Item -LiteralPath $dir -Recurse -Force }
  Write-JsonOut @{ ok = $true; action = 'remove'; name = $Name; status = 'recycled' }
  exit 0
}

if ($Action -eq 'default') {
  Write-JsonOut @{ ok = $true; action = 'default'; status = 'launched'; aumid = 'Mock.App!App' }
  exit 0
}

Write-Fail $Action 'invalid_name' ('未知 mock 动作: ' + $Action)
'''


# ---------------------------------------------------------------------------
# 临时环境
# ---------------------------------------------------------------------------

def ascii_temp_base():
    candidates = [
        tempfile.gettempdir(),
        os.path.join(os.environ.get("SystemDrive", "C:") + os.sep, "Temp"),
        r"C:\cpm-selftest-temp",
    ]
    for cand in candidates:
        if cand and cand.isascii():
            try:
                os.makedirs(cand, exist_ok=True)
                if os.access(cand, os.W_OK):
                    return cand
            except OSError:
                continue
    raise RuntimeError("找不到可写的纯 ASCII 临时目录")


def write_mock_launcher(directory):
    os.makedirs(directory, exist_ok=True)
    path = os.path.join(directory, "mock-launcher.ps1")
    with open(path, "w", encoding="utf-8-sig") as fh:  # BOM: Windows PowerShell 5.1 也按 UTF-8 读
        fh.write(MOCK_LAUNCHER_PS1)
    return path


ADAPTER_IDS = ("chatgpt", "mockapp")

MOCKAPP_MANIFEST = {
    "schema": 1,
    "id": "mockapp",
    "name": "演示应用",
    "subtitle": "适配器切换测试",
    "description": "临时 mock 适配器（用于验证切换与列表隔离）",
    "backend": "mock-launcher.ps1",
    "accent": "#7C5CFC",
    "itemNoun": "角色",
    "order": 20,
}


def _real_chatgpt_manifest():
    """项目真实 adapters/chatgpt/adapter.json，仅把 backend 换成 mock 脚本名。"""
    path = os.path.join(adapter_model.default_project_root(), "adapters", "chatgpt",
                        "adapter.json")
    try:
        with open(path, "r", encoding="utf-8-sig") as fh:
            data = json.load(fh)
        if isinstance(data, dict):
            data = dict(data)
            data["backend"] = "mock-launcher.ps1"
            data["id"] = "chatgpt"
            return data
    except (OSError, ValueError):
        pass
    return {"schema": 1, "id": "chatgpt", "name": "ChatGPT",
            "subtitle": "OpenAI Codex 桌面应用", "description": "临时 mock 的 ChatGPT 适配器",
            "backend": "mock-launcher.ps1", "accent": "#0F9D76", "itemNoun": "账号",
            "order": 10}


def adapter_root(env, aid="chatgpt"):
    return env["roots"][aid]


def _state_path(env, aid="chatgpt"):
    return os.path.join(env["roots"][aid], ".mock-state.json")


def _log_path(env, aid="chatgpt"):
    return os.path.join(env["roots"][aid], ".mock-calls.jsonl")


def _write_manifest(directory, data):
    os.makedirs(directory, exist_ok=True)
    with open(os.path.join(directory, "adapter.json"), "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)


def setup_environment(base=None):
    """ASCII 临时环境：adapters（chatgpt + mockapp + 坏适配器示例）、按适配器隔离的 profiles 根、mock 后台。"""
    base = base or tempfile.mkdtemp(prefix="cpm-ui-", dir=ascii_temp_base())
    if not base.isascii():
        raise RuntimeError("临时目录不是 ASCII 路径：%s" % base)
    adapters = os.path.join(base, "adapters")
    profiles_root = os.path.join(base, "profiles")
    os.makedirs(adapters, exist_ok=True)
    os.makedirs(profiles_root, exist_ok=True)
    roots = {}
    launchers = {}
    for aid in ADAPTER_IDS:
        d = os.path.join(adapters, aid)
        os.makedirs(d, exist_ok=True)
        roots[aid] = os.path.join(profiles_root, aid)
        os.makedirs(roots[aid], exist_ok=True)
        launchers[aid] = write_mock_launcher(d)
    _write_manifest(os.path.join(adapters, "chatgpt"), _real_chatgpt_manifest())
    _write_manifest(os.path.join(adapters, "mockapp"), MOCKAPP_MANIFEST)
    # 下划线目录被忽略；broken/escape 加载失败应被跳过并提示
    _write_manifest(os.path.join(adapters, "_template"),
                    {"schema": 1, "id": "template", "name": "模板", "backend": "nope.ps1"})
    _write_manifest(os.path.join(adapters, "broken"),
                    {"schema": 2, "id": "broken", "name": "坏适配器", "backend": "mock-launcher.ps1"})
    _write_manifest(os.path.join(adapters, "escape"),
                    {"schema": 1, "id": "escape", "name": "越界适配器",
                     "backend": "../chatgpt/mock-launcher.ps1"})
    os.makedirs(os.path.join(adapters, "orphan"), exist_ok=True)  # 无 adapter.json → 忽略
    env = {
        "base": base,
        "adapters_dir": adapters,
        "profiles_root": profiles_root,
        "roots": roots,
        "launchers": launchers,
    }
    for key in ("MINDMUX_CHATGPT_ROOT", "MINDMUX_BACKEND", "MINDMUX_TEST_MINIMIZE",
                "MINDMUX_MOCK_STATE", "MINDMUX_MOCK_LOG"):
        os.environ.pop(key, None)
    os.environ[adapter_model.ADAPTERS_DIR_ENV] = adapters
    os.environ[adapter_model.PROFILES_ROOT_ENV] = profiles_root
    os.environ[adapter_model.MINIMIZE_ENV] = "1"
    os.environ["MINDMUX_MOCK_MODE"] = "ok"
    for aid in ADAPTER_IDS:
        write_state(env, [], aid)
    return env


def write_state(env, profiles, aid="chatgpt"):
    with open(_state_path(env, aid), "w", encoding="utf-8") as fh:
        json.dump({"profiles": profiles}, fh, ensure_ascii=False)


def read_log(env, aid="chatgpt"):
    try:
        with open(_log_path(env, aid), "r", encoding="utf-8-sig") as fh:
            return [json.loads(line) for line in fh if line.strip()]
    except OSError:
        return []


def set_mode(mode):
    os.environ["MINDMUX_MOCK_MODE"] = mode


def seed_profiles(env, specs, aid="chatgpt"):
    """specs: [(pid, label, running, loggedIn)] -> 写 mock state + <adapter root>/<pid>/profile.json。"""
    profiles = []
    for i, (pid, label, running, logged_in) in enumerate(specs):
        profiles.append({"name": pid, "running": running,
                         "pid": (4242 + i) if running else None, "loggedIn": logged_in})
        pdir = os.path.join(adapter_root(env, aid), pid)
        os.makedirs(pdir, exist_ok=True)
        meta = {"label": label, "created": "2026-12-2%dT10:0%d:00+08:00" % (i + 1, i)}
        with open(os.path.join(pdir, "profile.json"), "w", encoding="utf-8") as fh:
            json.dump(meta, fh, ensure_ascii=False)
    write_state(env, profiles, aid)


# ---------------------------------------------------------------------------
# 驱动
# ---------------------------------------------------------------------------

class Driver:
    def __init__(self, app, outdir, env):
        self.app = app
        self.root = app.root
        self.outdir = outdir
        self.env = env
        self.errors = []
        self.shots = []
        self._finished = False
        os.makedirs(outdir, exist_ok=True)

    # -- 工具 ----------------------------------------------------------------
    def check(self, cond, message):
        if not cond:
            raise AssertionError(message)

    def shot(self, name, window=None):
        try:
            from PIL import ImageGrab
            win = window if window is not None else self.root
            win.update_idletasks()
            win.update()
            try:
                win.lift()
                win.attributes("-topmost", True)
                win.update()
            except Exception:
                pass
            x, y = win.winfo_rootx(), win.winfo_rooty()
            w, h = win.winfo_width(), win.winfo_height()
            img = ImageGrab.grab(bbox=(x, y, x + w, y + h), all_screens=True)
            path = os.path.join(self.outdir, name)
            img.save(path)
            self.shots.append(path)
            print("SHOT", path)
            try:
                win.attributes("-topmost", False)
            except Exception:
                pass
        except Exception as exc:  # noqa: BLE001
            self.errors.append("shot %s failed: %r" % (name, exc))

    def wait_until(self, cond, then, timeout_ms=25000, what="condition", describe=None):
        started = time.time()

        def poll():
            if self._finished:
                return
            try:
                ok = bool(cond())
            except Exception:
                ok = False
            if ok:
                try:
                    then()
                except Exception:
                    self.errors.append(traceback.format_exc())
                    self.finish()
                return
            if (time.time() - started) * 1000.0 > timeout_ms:
                extra = ""
                if describe is not None:
                    try:
                        extra = " | " + str(describe())
                    except Exception as exc:  # noqa: BLE001
                        extra = " | describe failed: %r" % (exc,)
                self.errors.append("timeout waiting for: %s%s" % (what, extra))
                self.finish()
                return
            self.root.after(80, poll)

        self.root.after(80, poll)

    def run_steps(self, steps, index=0):
        if self._finished:
            return
        if index >= len(steps):
            self.finish()
            return

        def done():
            self.root.after(60, lambda: self.run_steps(steps, index + 1))

        try:
            steps[index](done)
        except Exception:
            self.errors.append(traceback.format_exc())
            self.finish()

    def finish(self):
        if self._finished:
            return
        self._finished = True
        ok = not self.errors
        print("SELFTEST_RESULT:", "PASS" if ok else "FAIL")
        for item in self.errors:
            print("SELFTEST_ERROR:", item)
        print("SELFTEST_SHOTS:", json.dumps(self.shots, ensure_ascii=False))
        try:
            self.root.after(120, self.app.on_close)
        except Exception:
            pass


# ---------------------------------------------------------------------------
# 场景：shots（截图 / 布局自检）
# ---------------------------------------------------------------------------

def scenario_shots(driver, env, args):
    app = driver.app
    pid_running = "acc-aa11bb"
    pid_idle = "acc-cc22dd"
    pid_fresh = "acc-ee33ff"

    def step_initial(done):
        def ok():
            try:
                driver.check([a.id for a in app.adapters] == ["chatgpt", "mockapp"],
                             "适配器应按 order 排序为 chatgpt, mockapp：%r" % [a.id for a in app.adapters])
                driver.check(app.session is not None and app.session.adapter.id == "chatgpt",
                             "默认应选中第一个适配器 chatgpt")
                errs = {e["dir"]: e["message"] for e in app.adapter_errors}
                driver.check("broken" in errs and "escape" in errs,
                             "应报告 broken/escape 两个加载失败：%r" % errs)
                driver.check(len(errs) == 2, "不应有其他适配器错误：%r" % errs)
                driver.check("_template" not in [a.id for a in app.adapters], "_template 应被忽略")
                driver.check("chatgpt" in app._adapter_chips and "mockapp" in app._adapter_chips,
                             "应渲染两个适配器 chip")
                driver.check(app._adapter_chips["chatgpt"].is_selected(),
                             "chatgpt chip 应为选中态")
            except Exception:
                driver.errors.append(traceback.format_exc())
                driver.finish()
                return
            driver.root.after(400, shot_and_new)

        def shot_and_new():
            try:
                driver.shot("01-empty.png")
                app.open_new_dialog()
                driver.root.after(450, shot_new_dialog)
            except Exception:
                driver.errors.append(traceback.format_exc())
                driver.finish()

        def shot_new_dialog():
            try:
                driver.check(app._new_dialog is not None, "新建对话框未打开")
                driver.shot("02-new-dialog.png", app._new_dialog)
                app._new_dialog.close()
            except Exception:
                driver.errors.append(traceback.format_exc())
                driver.finish()
                return
            driver.root.after(300, done)

        driver.wait_until(lambda: app.list_loaded and app._doctor_view()["state"] == "ok" and not app._ops,
                          ok, what="initial load ok")

    def step_seed_list(done):
        seed_profiles(env, [
            (pid_running, "工作账号", True, True),
            (pid_idle, "家用账号", False, True),
            (pid_fresh, "备用账号", False, False),
        ])
        app.manual_refresh()

        def ready():
            driver.root.after(450, shoot)

        def shoot():
            try:
                driver.check(len(app.profiles) == 3, "列表应有 3 个实例，实际 %d" % len(app.profiles))
                driver.shot("03-list.png")
            except Exception:
                driver.errors.append(traceback.format_exc())
                driver.finish()
                return
            done()

        driver.wait_until(lambda: len(app.profiles) == 3 and not app._ops, ready,
                          what="list with 3 profiles")

    def step_rename_dialog(done):
        app.ask_rename(pid_idle)

        def shoot():
            try:
                driver.shot("04-rename-dialog.png", app._rename_dialog)
                app._rename_dialog.close()
            except Exception:
                driver.errors.append(traceback.format_exc())
                driver.finish()
                return
            driver.root.after(250, done)

        driver.root.after(450, shoot)

    def step_delete_running_blocked(done):
        app.ask_delete(pid_running)

        def shoot():
            try:
                dlg = app.dialogs[-1]
                driver.shot("05-delete-running-blocked.png", dlg)
                dlg.close()
            except Exception:
                driver.errors.append(traceback.format_exc())
                driver.finish()
                return
            driver.root.after(250, done)

        driver.root.after(450, shoot)

    def step_delete_confirm(done):
        app.ask_delete(pid_idle)

        def shoot():
            try:
                dlg = app.dialogs[-1]
                driver.shot("06-delete-confirm.png", dlg)
                dlg.close()
            except Exception:
                driver.errors.append(traceback.format_exc())
                driver.finish()
                return
            driver.root.after(250, done)

        driver.root.after(450, shoot)

    def step_stop_confirm(done):
        app.ask_stop(pid_running)

        def shoot():
            try:
                dlg = app.dialogs[-1]
                driver.shot("07-stop-confirm.png", dlg)
                dlg.close()
            except Exception:
                driver.errors.append(traceback.format_exc())
                driver.finish()
                return
            driver.root.after(250, done)

        driver.root.after(450, shoot)

    def step_hooks_missing(done):
        set_mode("hooks_missing")
        app.check_doctor()

        def shoot():
            try:
                view = app._doctor_view()
                # 新契约：hooks 缺失只是诊断信息，不得阻断启动
                driver.check(view["can_open"] is True, "hooks 缺失不应阻断打开")
                driver.check(view["can_create"] is True, "hooks 缺失不应阻断新建")
                driver.check(any("隔离钩子" in n["text"] and n["level"] == "info"
                                 for n in view["notices"]), "缺少 hooks 诊断信息")
                driver.check(app._cards and app._cards[pid_running]["primary"].is_enabled(),
                             "hooks 缺失时「显示窗口」按钮应可用")
                driver.shot("08-hooks-diagnostic.png")
            except Exception:
                driver.errors.append(traceback.format_exc())
                driver.finish()
                return
            done()

        driver.wait_until(
            lambda: (not app.doctor_pending) and app.doctor is not None
            and app.doctor.get("isolationHooksFound") is False and not app._ops,
            lambda: driver.root.after(350, shoot), what="hooks_missing doctor")

    def step_version_ignored(done):
        """supportedVersion=false（旧字段）不得成为任何阻断或提示。"""
        set_mode("unsupported_version")
        app.check_doctor()

        def shoot():
            try:
                view = app._doctor_view()
                driver.check(app.doctor.get("supportedVersion") is False, "mock 应返回 supportedVersion=false")
                driver.check(view["pill_text"] == "ChatGPT 已安装 · v26.1218.6710.0",
                             "胶囊应显示已安装+版本，实际 %r" % view["pill_text"])
                driver.check(view["can_open"] is True, "supportedVersion 不应影响打开")
                driver.check(view["can_create"] is True, "supportedVersion 不应影响新建")
                driver.check(not any("版本" in n["text"] for n in view["notices"]),
                             "不应出现版本未验证阻断文案：%r" % view["notices"])
                driver.check(app._cards and app._cards[pid_running]["primary"].is_enabled(),
                             "supportedVersion=false 时「显示窗口」按钮应可用")
                driver.shot("09-version-ignored.png")
            except Exception:
                driver.errors.append(traceback.format_exc())
                driver.finish()
                return
            done()

        driver.wait_until(
            lambda: (not app.doctor_pending) and app.doctor is not None
            and app.doctor.get("supportedVersion") is False and not app._ops,
            lambda: driver.root.after(350, shoot), what="supportedVersion=false doctor")

    def step_not_installed(done):
        set_mode("not_installed")
        app.check_doctor()

        def shoot():
            try:
                view = app._doctor_view()
                driver.check(view["pill_text"] == model.PILL_NOT_INSTALLED, "胶囊应显示未安装")
                driver.check(view["can_create"] is False and view["can_open"] is False,
                             "未安装时应禁用新建/打开")
                driver.shot("10-not-installed.png")
            except Exception:
                driver.errors.append(traceback.format_exc())
                driver.finish()
                return
            done()

        driver.wait_until(
            lambda: (not app.doctor_pending) and app.doctor is not None
            and app.doctor.get("packageInstalled") is False and not app._ops,
            lambda: driver.root.after(350, shoot), what="not_installed doctor")

    def step_backend_fail(done):
        set_mode("backend_fail")
        app.check_doctor()

        def shoot():
            try:
                driver.check(app.list_error is not None, "后台失败时应显示列表错误状态")
                driver.shot("11-error-state.png")
            except Exception:
                driver.errors.append(traceback.format_exc())
                driver.finish()
                return
            done()

        driver.wait_until(
            lambda: (not app.doctor_pending) and app.list_error is not None and not app._ops,
            lambda: driver.root.after(350, shoot), what="backend_fail error state")

    def step_launch_error_dialog(done):
        set_mode("ok")
        app.check_doctor()

        def after_doctor():
            set_mode("launch_isolated_fail")
            app.open_profile(pid_idle)

            def shoot():
                try:
                    driver.check(app.dialogs, "应出现 launch 失败对话框")
                    dlg = app.dialogs[-1]
                    driver.shot("12-launch-error-dialog.png", dlg)
                    dlg.close()
                except Exception:
                    driver.errors.append(traceback.format_exc())
                    driver.finish()
                    return
                driver.root.after(250, done)

            driver.root.after(450, shoot)

        driver.wait_until(
            lambda: (not app.doctor_pending) and app.doctor is not None
            and app.doctor.get("supportedVersion") is True and not app._ops,
            lambda: driver.root.after(250, after_doctor), what="doctor ok again")

    def step_resize(done):
        def restore_and_next():
            driver.root.geometry("980x680")
            driver.root.after(350, done)

        def wide():
            try:
                driver.shot("14-resized-wide.png")
                driver.check(app._scrollbar_shown is False, "宽窗口下不应出现滚动条")
            except Exception:
                driver.errors.append(traceback.format_exc())
                driver.finish()
                return
            restore_and_next()

        def narrow():
            try:
                driver.shot("13-min-size.png")
                min_w, min_h = app.root.minsize()
                driver.check(app.root.winfo_width() == min_w and app.root.winfo_height() == min_h,
                             "窗口应收缩到最小尺寸 %dx%d，实际 %dx%d"
                             % (min_w, min_h, app.root.winfo_width(), app.root.winfo_height()))
            except Exception:
                driver.errors.append(traceback.format_exc())
                driver.finish()
                return
            driver.root.geometry("1240x820")
            driver.root.after(500, wide)

        driver.root.geometry("860x580")
        driver.root.after(500, narrow)

    def step_adapter_switch(done):
        """切换到第二个适配器：独立根目录、独立空列表、通用文案（itemNoun=角色）。"""
        app.select_adapter("mockapp")

        def check_mockapp():
            try:
                s = app.session
                driver.check(s is not None and s.adapter.id == "mockapp", "当前适配器应为 mockapp")
                driver.check(s.client.root == adapter_root(env, "mockapp"),
                             "mockapp 的 -Root 应为 <MINDMUX_ROOT>\\mockapp：%r" % s.client.root)
                driver.check(app.profiles == [], "mockapp 应显示空列表（与 chatgpt 缓存隔离）")
                driver.check(app._adapter_chips["mockapp"].is_selected()
                             and not app._adapter_chips["chatgpt"].is_selected(),
                             "chip 选中态应切换")
                driver.check("角色" in app.btn_new._text, "新建按钮应使用 itemNoun：%r" % app.btn_new._text)
                driver.check("mockapp" in app.lbl_root.cget("text"),
                             "footer 应显示 mockapp 的数据目录：%r" % app.lbl_root.cget("text"))
                driver.check("已加载 2 个应用适配器" in app.lbl_adapters.cget("text"),
                             "footer 应显示适配器数量：%r" % app.lbl_adapters.cget("text"))
                driver.shot("15-adapter-mockapp-empty.png")
            except Exception:
                driver.errors.append(traceback.format_exc())
                driver.finish()
                return
            app.select_adapter("chatgpt")

            def back():
                try:
                    driver.check(app.session.adapter.id == "chatgpt", "应切回 chatgpt")
                    driver.check(len(app.profiles) == 3, "切回后 chatgpt 缓存列表应保持 3 个实例")
                    driver.check(app._adapter_chips["chatgpt"].is_selected(), "chatgpt chip 应重新选中")
                    driver.shot("16-adapter-back-chatgpt.png")
                except Exception:
                    driver.errors.append(traceback.format_exc())
                    driver.finish()
                    return
                done()

            driver.wait_until(
                lambda: (app.session is not None and app.session.adapter.id == "chatgpt"
                         and app._doctor_view()["state"] == "ok" and not app._ops
                         and len(app.profiles) == 3),
                lambda: driver.root.after(350, back), timeout_ms=30000,
                what="switch back to chatgpt")

        driver.wait_until(
            lambda: (app.session is not None and app.session.adapter.id == "mockapp"
                     and app._doctor_view()["state"] == "ok" and app.list_loaded
                     and not app._ops),
            lambda: driver.root.after(350, check_mockapp), timeout_ms=30000,
            what="switch to mockapp")

    driver.run_steps([
        step_initial,
        step_seed_list,
        step_rename_dialog,
        step_delete_running_blocked,
        step_delete_confirm,
        step_stop_confirm,
        step_hooks_missing,
        step_version_ignored,
        step_not_installed,
        step_backend_fail,
        step_launch_error_dialog,
        step_adapter_switch,
        step_resize,
    ])


# ---------------------------------------------------------------------------
# 场景：flow（程序化走通 新建→打开→重命名→关闭→删除）
# ---------------------------------------------------------------------------

def scenario_flow(driver, env, args):
    app = driver.app
    state = {"pid": None, "created": None}

    def mock_state_profiles():
        try:
            with open(_state_path(env), "r", encoding="utf-8") as fh:
                return json.load(fh).get("profiles", [])
        except Exception:
            return []

    def step_create_and_open(done):
        def act():
            try:
                dlg = app._new_dialog
                driver.check(dlg is not None, "新建对话框未打开")
                driver.check(dlg.var.get() == "账号 1", "默认名称应为 账号 1，实际 %r" % dlg.var.get())
                dlg.var.set("工作账号")
                dlg._submit(True)
            except Exception:
                driver.errors.append(traceback.format_exc())
                driver.finish()

        def ready():
            try:
                driver.check(len(app.profiles) == 1, "应创建 1 个实例")
                p = app.profiles[0]
                pid = p["name"]
                state["pid"] = pid
                driver.check(model.is_valid_profile_id(pid), "id 非法：%r" % pid)
                meta_path = os.path.join(adapter_root(env), pid, "profile.json")
                driver.check(os.path.isfile(meta_path), "profile.json 未写入")
                with open(meta_path, "r", encoding="utf-8") as fh:
                    meta = json.load(fh)
                state["created"] = meta.get("created")
                driver.check(meta.get("label") == "工作账号", "profile.json label 不对：%r" % meta)
                driver.check(bool(meta.get("created")), "profile.json 缺少 created")
                driver.check(p["running"] is True, "创建并打开后应显示运行中")
                driver.check(app.metas[pid]["label"] == "工作账号", "卡片名称不对")
                flash = (app.flash or {}).get("text", "")
                driver.check(flash == model.launch_success_message("工作账号"),
                             "启动成功提示不对：%r" % flash)
                ms = mock_state_profiles()
                driver.check(any(x["name"] == pid and x["running"] for x in ms),
                             "mock 后台应记录 running=true")
                log = read_log(env)
                prepares = [e for e in log if e["action"] == "prepare" and e["name"] == pid]
                launches = [e for e in log if e["action"] == "launch" and e["name"] == pid]
                driver.check(len(prepares) == 1, "prepare 应调用一次，实际 %d" % len(prepares))
                driver.check(len(launches) == 1, "launch 应调用一次，实际 %d" % len(launches))
                lv = launches[0]
                driver.check(lv["verifySeconds"] == model.LAUNCH_VERIFY_SECONDS,
                             "launch 应带 -VerifySeconds 50，实际 %r" % lv["verifySeconds"])
                driver.check(lv["minimized"] is True, "测试模式下 launch 应带 -Minimized")
                driver.check(any("-Minimized" in str(a) for a in lv["argv"]), "argv 缺少 -Minimized")
                driver.shot("flow-01-created-opened.png")
            except Exception:
                driver.errors.append(traceback.format_exc())
                driver.finish()
                return
            driver.root.after(200, done)

        driver.wait_until(lambda: app.list_loaded and app._doctor_view()["state"] == "ok" and not app._ops,
                          lambda: (app.open_new_dialog(), driver.root.after(300, act)),
                          what="initial ok then open new dialog")

        driver.wait_until(
            lambda: (app.flash is not None
                     and "已打开" in (app.flash or {}).get("text", "")
                     and not app._ops and app.list_loaded
                     and len(app.profiles) == 1 and app.profiles[0]["running"] is True),
            ready, timeout_ms=40000, what="created + launched")

    def step_rename(done):
        pid = state["pid"]
        app.ask_rename(pid)

        def act():
            try:
                dlg = app._rename_dialog
                driver.check(dlg is not None, "重命名对话框未打开")
                driver.check(dlg.var.get() == "工作账号", "重命名默认值应为当前名称")
                dlg.var.set("  改名账号  ")
                dlg._submit(True)
            except Exception:
                driver.errors.append(traceback.format_exc())
                driver.finish()

        def ready():
            try:
                with open(os.path.join(adapter_root(env), pid, "profile.json"), "r", encoding="utf-8") as fh:
                    meta = json.load(fh)
                driver.check(meta.get("label") == "改名账号", "重命名后 label 应为去空白后的 改名账号：%r" % meta)
                driver.check(meta.get("created") == state["created"], "重命名不应改动 created")
                driver.check(os.path.isdir(os.path.join(adapter_root(env), pid)), "重命名不应移动数据目录")
                driver.check(app.metas[pid]["label"] == "改名账号", "内存中的名称未更新")
                driver.check((app.flash or {}).get("text") == model.rename_message("改名账号"),
                             "重命名提示不对")
                driver.check(app._rename_dialog is None, "重命名对话框应已关闭")
            except Exception:
                driver.errors.append(traceback.format_exc())
                driver.finish()
                return
            driver.root.after(200, done)

        driver.root.after(350, act)
        driver.wait_until(lambda: app.metas.get(pid, {}).get("label") == "改名账号"
                          and app._rename_dialog is None and app.dialogs == [], ready,
                          what="rename applied")

    def step_open_already_running(done):
        pid = state["pid"]

        def ready():
            try:
                text = (app.flash or {}).get("text", "")
                driver.check(text == model.already_running_message("改名账号"),
                             "已在运行提示不对：%r" % text)
            except Exception:
                driver.errors.append(traceback.format_exc())
                driver.finish()
                return
            driver.root.after(200, done)

        app.open_profile(pid)
        driver.wait_until(lambda: not app._ops and app.flash is not None
                          and "已在运行" in (app.flash or {}).get("text", ""), ready,
                          timeout_ms=20000, what="already-running message")

    def step_stop(done):
        pid = state["pid"]
        app.ask_stop(pid)

        def confirm():
            try:
                dlg = [d for d in app.dialogs if isinstance(d, _confirm_cls())]
                driver.check(len(dlg) == 1, "应出现关闭确认框")
                dlg[0]._confirm()
            except Exception:
                driver.errors.append(traceback.format_exc())
                driver.finish()

        def ready():
            try:
                driver.check(app.profiles[0]["running"] is False, "关闭后应显示未运行")
                driver.check((app.flash or {}).get("text", "").startswith("已关闭"),
                             "关闭提示不对：%r" % (app.flash or {}).get("text"))
                driver.check(not any(x["running"] for x in mock_state_profiles()), "mock 状态应为未运行")
            except Exception:
                driver.errors.append(traceback.format_exc())
                driver.finish()
                return
            driver.root.after(200, done)

        driver.root.after(400, confirm)
        driver.wait_until(lambda: not app._ops and app.profiles and app.profiles[0]["running"] is False
                          and (app.flash or {}).get("text", "").startswith("已关闭"), ready,
                          timeout_ms=20000, what="stopped")

    def step_delete(done):
        pid = state["pid"]
        app.ask_delete(pid)

        def confirm():
            try:
                dlg = app.dialogs[-1]
                cls = _confirm_cls()
                driver.check(isinstance(dlg, cls), "删除应出现确认框（非运行中）")
                dlg._confirm()
            except Exception:
                driver.errors.append(traceback.format_exc())
                driver.finish()

        def ready():
            try:
                driver.check(app.profiles == [], "删除后列表应为空")
                driver.check(not os.path.exists(os.path.join(adapter_root(env), pid)),
                             "删除后目录应消失（mock 回收站）")
                driver.check((app.flash or {}).get("text") == model.delete_message("改名账号"),
                             "删除提示不对：%r" % (app.flash or {}).get("text"))
                driver.check(app._render_state_key()[0] == "empty", "应回到空状态")
                driver.shot("flow-02-empty-after-delete.png")
            except Exception:
                driver.errors.append(traceback.format_exc())
                driver.finish()
                return
            driver.root.after(200, done)

        driver.root.after(400, confirm)
        driver.wait_until(lambda: not app._ops and app.profiles == [] and app.list_loaded
                          and (app.flash or {}).get("text", "").startswith("已将"), ready,
                          timeout_ms=25000, what="deleted")

    def step_create_failure_atomicity(done):
        """元数据写入失败时必须回滚：profile.json 与刚建出的目录都要清掉，对话框留在原地可重试。"""
        state["pid"] = None
        stage = {"v": 0}
        orig_write = model.write_profile_meta

        def failing_write(*_a, **_k):
            raise OSError("mock 写入失败")

        model.write_profile_meta = failing_write

        def act():
            try:
                dlg = app._new_dialog
                driver.check(dlg is not None, "新建对话框未打开")
                dlg.var.set("回滚测试")
                stage["v"] = 1
                dlg._submit(True)
            except Exception:
                driver.errors.append(traceback.format_exc())
                driver.finish()

        def rolled_back():
            try:
                dlg = app._new_dialog
                driver.check(dlg is not None, "失败后对话框应保留以允许重试")
                err_text = dlg.err.cget("text")
                driver.check("写入实例元数据失败" in err_text, "应显示 metadata_failed 映射：%r" % err_text)
                driver.check("metadata_failed" in err_text, "应附错误码摘要：%r" % err_text)
                driver.check(not dlg._busy, "失败后应解除忙碌状态")
                leftover = [n for n in os.listdir(adapter_root(env)) if n.startswith("acc-")]
                driver.check(leftover == [], "回滚后不应残留实例目录：%r" % leftover)
                driver.check(mock_state_profiles() == [], "回滚后 mock state 应为空")
                driver.shot("flow-04-create-failed-rollback.png", dlg)
            except Exception:
                driver.errors.append(traceback.format_exc())
                driver.finish()
                return
            model.write_profile_meta = orig_write
            try:
                stage["v"] = 2
                dlg._submit(False)  # 重试：仅创建
            except Exception:
                driver.errors.append(traceback.format_exc())
                driver.finish()

        def retried():
            try:
                driver.check(len(app.profiles) == 1, "重试后应创建成功")
                driver.check(app.profiles[0]["running"] is False, "仅创建不应启动")
                driver.check((app.flash or {}).get("text") == "已创建「回滚测试」。",
                             "重试成功提示不对：%r" % (app.flash or {}).get("text"))
                state["rollback_pid"] = app.profiles[0]["name"]
                driver.check(os.path.isfile(os.path.join(adapter_root(env), state["rollback_pid"], "profile.json")),
                             "重试成功后应有 profile.json")
            except Exception:
                driver.errors.append(traceback.format_exc())
                driver.finish()
                return
            stage["v"] = 3
            driver.root.after(200, cleanup_delete)

        def cleanup_delete():
            try:
                pid = state["rollback_pid"]
                app.ask_delete(pid)
                driver.root.after(350, lambda: app.dialogs[-1]._confirm())
            except Exception:
                driver.errors.append(traceback.format_exc())
                driver.finish()

        driver.wait_until(lambda: stage["v"] == 0 and not app._ops and app.list_loaded
                          and app._render_state_key()[0] == "empty" and not app.dialogs,
                          lambda: (app.open_new_dialog(), driver.root.after(300, act)),
                          what="empty state before rollback test")
        # 失败回滚
        driver.wait_until(lambda: stage["v"] == 1 and "create" not in app._ops
                          and app._new_dialog is not None
                          and app._new_dialog.err.cget("text") != "",
                          lambda: driver.root.after(100, rolled_back),
                          timeout_ms=30000, what="metadata failure shown",
                          describe=lambda: {
                              "stage": stage["v"], "ops": list(app._ops),
                              "dialog": app._new_dialog is not None,
                              "err": (app._new_dialog.err.cget("text")
                                      if app._new_dialog is not None else None),
                              "flash": app.flash, "profiles": len(app.profiles),
                              "dialogs": [type(d).__name__ for d in app.dialogs],
                              "root_listing": os.listdir(adapter_root(env)),
                          })
        # 重试成功（仅创建）
        driver.wait_until(lambda: stage["v"] == 2 and app._new_dialog is None
                          and len(app.profiles) == 1
                          and app.flash is not None
                          and (app.flash or {}).get("text") == "已创建「回滚测试」。"
                          and not app._ops,
                          retried, timeout_ms=30000, what="retry create-only")
        # 清理删除
        driver.wait_until(lambda: stage["v"] == 3 and not app._ops and app.profiles == []
                          and not app.dialogs
                          and (app.flash or {}).get("text", "").startswith("已将"),
                          lambda: done(), timeout_ms=60000, what="rollback instance cleaned up",
                          describe=lambda: {
                              "stage": stage["v"], "ops": list(app._ops),
                              "profiles": len(app.profiles),
                              "dialogs": [type(d).__name__ for d in app.dialogs],
                              "flash": app.flash, "list_error": repr(app.list_error),
                          })

    def step_create_only_and_fail(done):
        # 新建 → 仅创建 → 校验不启动；再在 launch 失败场景中检验孤立数据错误提示
        def act():
            try:
                dlg = app._new_dialog
                driver.check(dlg is not None, "新建对话框未打开")
                driver.check(dlg.var.get() == "账号 1", "空列表默认名称应为 账号 1，实际 %r" % dlg.var.get())
                dlg.var.set("备用账号")
                dlg._submit(False)
            except Exception:
                driver.errors.append(traceback.format_exc())
                driver.finish()

        def created():
            try:
                driver.check(len(app.profiles) == 1, "应创建 1 个实例")
                state["pid"] = app.profiles[0]["name"]
                driver.check(app.profiles[0]["running"] is False, "仅创建不应启动")
                driver.check((app.flash or {}).get("text") == "已创建「备用账号」。",
                             "仅创建提示不对：%r" % (app.flash or {}).get("text"))
                ms = mock_state_profiles()
                driver.check(len(ms) == 1 and not ms[0]["running"], "mock 状态不应运行")
            except Exception:
                driver.errors.append(traceback.format_exc())
                driver.finish()
                return
            driver.root.after(200, try_failed_launch)

        def try_failed_launch():
            try:
                set_mode("launch_isolated_fail")
                app.open_profile(state["pid"])
            except Exception:
                driver.errors.append(traceback.format_exc())
                driver.finish()

        def error_dialog_shown():
            try:
                dlg = app.dialogs[-1]
                text = dlg.children
                driver.check(len(app.dialogs) == 1, "应出现 launch 失败对话框")
                # 对话框文本由 structure 决定，抓取其 label 文本做断言
                flat = _collect_label_texts(dlg)
                driver.check(any("未检测到独立数据写入，为保护主账号已中止该实例" in t for t in flat),
                             "profile_data_not_isolated 中文映射缺失：%r" % flat)
                driver.check(any("错误码：profile_data_not_isolated" in t for t in flat),
                             "应附原始错误码摘要：%r" % flat)
                driver.shot("flow-03-launch-error.png", dlg)
                dlg.close()
                set_mode("ok")
            except Exception:
                driver.errors.append(traceback.format_exc())
                driver.finish()
                return
            driver.root.after(200, done)

        driver.wait_until(lambda: not app._ops and app.list_loaded and app.flash is not None
                          and app._render_state_key()[0] == "empty",
                          lambda: (app.open_new_dialog(), driver.root.after(300, act)),
                          what="empty state before create-only")
        driver.wait_until(lambda: not app._ops and app.flash is not None
                          and (app.flash or {}).get("text") == "已创建「备用账号」。"
                          and len(app.profiles) == 1,
                          created, timeout_ms=30000, what="create-only")
        driver.wait_until(lambda: len(app.dialogs) == 1 and not app._ops
                          and isinstance(app.dialogs[-1], _message_cls()),
                          lambda: driver.root.after(250, error_dialog_shown),
                          timeout_ms=25000, what="launch error dialog")

    def step_switch_isolation(done):
        """切换 adapter 后：根目录 / 列表 / 默认名称 / 调用参数互相隔离。"""
        chatgpt_pid = state["pid"]
        chatgpt_root = adapter_root(env, "chatgpt")
        mock_root = adapter_root(env, "mockapp")

        def start_switch():
            app.select_adapter("mockapp")

            def mockapp_ready():
                try:
                    s = app.session
                    driver.check(s is not None and s.adapter.id == "mockapp", "应切到 mockapp")
                    driver.check(s.client.root == mock_root, "mockapp root 错误：%r" % s.client.root)
                    driver.check(app.profiles == [], "mockapp 初始列表应为空（不应看到 chatgpt 的实例）")
                    driver.check("角色" in app.btn_new._text,
                                 "新建按钮应为 新建角色：%r" % app.btn_new._text)
                    driver.check("已加载 2 个应用适配器" in app.lbl_adapters.cget("text"),
                                 "适配器数量文案不对：%r" % app.lbl_adapters.cget("text"))
                    driver.check("mockapp" in app.lbl_root.cget("text"),
                                 "footer 应显示 mockapp 数据目录：%r" % app.lbl_root.cget("text"))
                    driver.check(app._adapter_chips["mockapp"].is_selected()
                                 and not app._adapter_chips["chatgpt"].is_selected(),
                                 "chip 选中态应切到 mockapp")
                    driver.shot("flow-05-adapter-mockapp-empty.png")
                except Exception:
                    driver.errors.append(traceback.format_exc())
                    driver.finish()
                    return
                app.open_new_dialog()
                driver.root.after(300, submit_role)
                driver.wait_until(
                    lambda: (app.session is not None and app.session.adapter.id == "mockapp"
                             and len(app.profiles) == 1 and app.flash is not None
                             and (app.flash or {}).get("text", "").startswith("已打开「测试角色」")
                             and not app._ops),
                    mockapp_created, timeout_ms=40000, what="mockapp created")

            def submit_role():
                try:
                    dlg = app._new_dialog
                    driver.check(dlg is not None, "mockapp 新建对话框未打开")
                    driver.check(dlg.var.get() == "角色 1", "默认名应为 角色 1，实际 %r" % dlg.var.get())
                    driver.check("角色" in dlg.title(), "对话框标题应含 itemNoun：%r" % dlg.title())
                    dlg.var.set("测试角色")
                    dlg._submit(True)
                except Exception:
                    driver.errors.append(traceback.format_exc())
                    driver.finish()

            def mockapp_created():
                try:
                    p = app.profiles[0]
                    pid2 = p["name"]
                    driver.check(p["running"] is True, "创建并打开后应显示运行中")
                    flash_text = (app.flash or {}).get("text", "")
                    driver.check("对应角色" in flash_text,
                                 "启动提示应使用 itemNoun（对应角色）：%r" % flash_text)
                    driver.check(os.path.isfile(os.path.join(mock_root, pid2, "profile.json")),
                                 "mockapp 的 profile.json 应在其独立根目录")
                    cg_profiles = [n for n in os.listdir(chatgpt_root) if n.startswith("acc-")]
                    mc_profiles = [n for n in os.listdir(mock_root) if n.startswith("acc-")]
                    driver.check(cg_profiles == [chatgpt_pid],
                                 "chatgpt 根目录实例不应被 mockapp 影响：%r" % cg_profiles)
                    driver.check(mc_profiles == [pid2], "mockapp 根目录应只有新实例：%r" % mc_profiles)
                    driver.check(pid2 != chatgpt_pid, "两个适配器的实例 id 应不同")
                    logs = read_log(env, "mockapp")
                    launches = [e for e in logs if e["action"] == "launch" and e["name"] == pid2]
                    driver.check(len(launches) == 1 and launches[0]["root"] == mock_root,
                                 "mockapp launch 的 -Root 应为 mockapp 根：%r" % launches)
                    driver.check(any(e["action"] == "prepare" and e["root"] == mock_root for e in logs),
                                 "mockapp prepare 的 -Root 应为 mockapp 根")
                    cg_roots = [e["root"] for e in read_log(env, "chatgpt")
                                if e["action"] in ("prepare", "launch", "list")]
                    driver.check(cg_roots and all(r == chatgpt_root for r in cg_roots),
                                 "chatgpt 调用日志的 -Root 应始终是 chatgpt 根：%r" % cg_roots)
                    state["mockapp_pid"] = pid2
                    driver.shot("flow-06-adapter-mockapp-created.png")
                except Exception:
                    driver.errors.append(traceback.format_exc())
                    driver.finish()
                    return
                app.select_adapter("chatgpt")
                driver.root.after(60, check_chatgpt_cache)

            def check_chatgpt_cache():
                try:
                    driver.check(app.session.adapter.id == "chatgpt", "应切回 chatgpt")
                    driver.check(len(app.profiles) == 1 and app.profiles[0]["name"] == chatgpt_pid,
                                 "切回 chatgpt 后应只看到自己的实例（缓存）：%r" % app.profiles)
                    driver.check(app.metas[chatgpt_pid]["label"] == "备用账号",
                                 "chatgpt 实例名称应为 备用账号")
                    driver.check(app._adapter_chips["chatgpt"].is_selected(), "chatgpt chip 应选中")
                except Exception:
                    driver.errors.append(traceback.format_exc())
                    driver.finish()
                    return
                driver.wait_until(
                    lambda: (app.session.adapter.id == "chatgpt"
                             and app._doctor_view()["state"] == "ok" and not app._ops
                             and len(app.profiles) == 1),
                    after_refresh, timeout_ms=30000, what="chatgpt refresh after switch back")

            def after_refresh():
                try:
                    driver.check(app.profiles[0]["name"] == chatgpt_pid,
                                 "刷新后 chatgpt 列表仍应只有自己的实例")
                    driver.shot("flow-07-adapter-chatgpt-back.png")
                except Exception:
                    driver.errors.append(traceback.format_exc())
                    driver.finish()
                    return
                app.select_adapter("mockapp")

                def mockapp_back():
                    try:
                        driver.check(len(app.profiles) == 1
                                     and app.profiles[0]["name"] == state["mockapp_pid"],
                                     "再次切到 mockapp 应只看到它的实例（缓存）：%r" % app.profiles)
                    except Exception:
                        driver.errors.append(traceback.format_exc())
                        driver.finish()
                        return
                    driver.root.after(200, done)

                driver.wait_until(
                    lambda: (app.session.adapter.id == "mockapp"
                             and app._doctor_view()["state"] == "ok" and not app._ops
                             and len(app.profiles) == 1),
                    lambda: driver.root.after(300, mockapp_back), timeout_ms=30000,
                    what="mockapp again")

            driver.wait_until(
                lambda: (app.session is not None and app.session.adapter.id == "mockapp"
                         and app._doctor_view()["state"] == "ok" and app.list_loaded
                         and not app._ops),
                lambda: driver.root.after(350, mockapp_ready), timeout_ms=30000,
                what="mockapp ready")

        driver.wait_until(
            lambda: (app.session is not None and app.session.adapter.id == "chatgpt"
                     and app._doctor_view()["state"] == "ok" and not app._ops
                     and len(app.profiles) == 1),
            start_switch, what="chatgpt ready before switch")

    def _confirm_cls():
        import app as app_module
        return app_module.ConfirmDialog

    def _message_cls():
        import app as app_module
        return app_module.MessageDialog

    def _collect_label_texts(widget):
        out = []
        try:
            text = widget.cget("text")
            if text:
                out.append(str(text))
        except Exception:
            pass
        for child in widget.winfo_children():
            out.extend(_collect_label_texts(child))
        return out

    driver.run_steps([
        step_create_and_open,
        step_rename,
        step_open_already_running,
        step_stop,
        step_delete,
        step_create_failure_atomicity,
        step_create_only_and_fail,
        step_switch_isolation,
    ])


SCENARIOS = {"shots": scenario_shots, "flow": scenario_flow}


# ---------------------------------------------------------------------------
# 入口
# ---------------------------------------------------------------------------

def main(argv=None):
    parser = argparse.ArgumentParser(description="MindMux GUI 自检")
    parser.add_argument("--scenario", choices=sorted(SCENARIOS), default="shots")
    parser.add_argument("--out", default=os.path.join(os.path.dirname(HERE), "docs", "screenshots", "selftest"))
    parser.add_argument("--keep", action="store_true", help="保留临时目录")
    args = parser.parse_args(argv)

    import tkinter as tk
    import app as app_module

    env = setup_environment()
    print("SELFTEST_ENV_ADAPTERS:", env["adapters_dir"])
    print("SELFTEST_ENV_PROFILES:", env["profiles_root"])
    root = tk.Tk()
    application = app_module.MindMuxApp(root)
    driver = Driver(application, os.path.abspath(args.out), env)
    print("SELFTEST_CALLED_START")
    root.after(150, lambda: SCENARIOS[args.scenario](driver, env, args))
    root.mainloop()
    ok = not driver.errors
    print("SELFTEST_FINAL:", "PASS" if ok else "FAIL")
    if not args.keep:
        shutil.rmtree(env["base"], ignore_errors=True)
    else:
        print("SELFTEST_TEMP_KEPT:", env["base"])
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
