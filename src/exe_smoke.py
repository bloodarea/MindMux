# -*- coding: utf-8 -*-
"""冻结 exe 冒烟脚本（开发验证用）：用临时 mock 适配器/临时 profiles 根启动真实的
多开助手.exe，等窗口出现后截图（验证 exe 能打开中文界面并加载 mock 列表），随后只结束
本次启动的进程并清理临时目录。不触碰真实 ChatGPT 数据根，不登录任何账号。

    python src/exe_smoke.py --shot docs/screenshots/selftest/20-frozen-exe-ondir.png
"""

from __future__ import annotations

import argparse
import ctypes
import ctypes.wintypes as wt
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import ui_selftest  # noqa: E402


def find_windows(pid):
    user32 = ctypes.windll.user32
    found = []
    proc_type = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)

    def callback(hwnd, _lparam):
        wpid = wt.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(wpid))
        if wpid.value == pid and user32.IsWindowVisible(hwnd):
            length = user32.GetWindowTextLengthW(hwnd)
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            rect = wt.RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(rect))
            found.append({
                "hwnd": int(hwnd),
                "title": buf.value,
                "rect": [rect.left, rect.top, rect.right, rect.bottom],
            })
        return True

    user32.EnumWindows(proc_type(callback), 0)
    return found


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--exe", default=os.path.join(os.path.dirname(HERE), "dist", "多开助手", "多开助手.exe"))
    ap.add_argument("--shot", default=os.path.join(os.path.dirname(HERE), "docs", "screenshots", "selftest", "20-frozen-exe-ondir.png"))
    ap.add_argument("--timeout", type=float, default=25.0)
    args = ap.parse_args(argv)
    exe = os.path.abspath(args.exe)
    if not os.path.isfile(exe):
        print("EXE_SMOKE: FAIL 找不到 exe:", exe)
        return 1

    base = tempfile.mkdtemp(prefix="cpm-exe-smoke-", dir=ui_selftest.ascii_temp_base())
    env_info = ui_selftest.setup_environment(base)
    # 预置 2 个实例，冻结 exe 应把它们渲染成卡片（证明 exe -> mock 后台 -> 界面 全链路）
    ui_selftest.seed_profiles(env_info, [
        ("acc-aa11bb", "冻结烟测", True, True),
        ("acc-cc22dd", "第二个实例", False, False),
    ], "chatgpt")
    env = dict(os.environ)
    for key in ("CHATGPT_MULTI_ROOT", "CHATGPT_MULTI_BACKEND",
                "CHATGPT_MULTI_MOCK_STATE", "CHATGPT_MULTI_MOCK_LOG"):
        env.pop(key, None)
    env.update({
        "MULTIOPEN_ADAPTERS_DIR": env_info["adapters_dir"],
        "MULTIOPEN_ROOT": env_info["profiles_root"],
        "MULTIOPEN_TEST_MINIMIZE": "1",
        "CHATGPT_MULTI_MOCK_MODE": "ok",
    })

    creation = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    proc = subprocess.Popen([exe], cwd=os.path.dirname(exe), env=env,
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, creationflags=creation, close_fds=True)
    result = {"exe": exe, "pid": proc.pid, "window": None, "shot": None, "alive": None}
    try:
        deadline = time.time() + args.timeout
        win = None
        while time.time() < deadline:
            if proc.poll() is not None:
                break
            wins = find_windows(proc.pid)
            win = next((w for w in wins if w["title"] == "多开助手"), None) or (wins[0] if wins else None)
            if win is not None:
                break
            time.sleep(0.25)
        if win is None:
            result["error"] = "未等到窗口（exe 退出码=%r）" % (proc.poll(),)
            print("EXE_SMOKE:", json.dumps(result, ensure_ascii=False))
            return 1
        result["window"] = win
        time.sleep(3.0)  # 等首次 doctor/list 渲染
        result["alive"] = proc.poll() is None
        # 把目标窗口提到最前再截屏（屏幕区域截图会被其它窗口遮挡）
        user32 = ctypes.windll.user32
        hwnd = win["hwnd"]
        try:
            user32.ShowWindow(hwnd, 9)  # SW_RESTORE
            user32.SetWindowPos(hwnd, -1, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0040)  # TOPMOST
            user32.SetForegroundWindow(hwnd)
            time.sleep(0.8)
            rect = wt.RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(rect))
            win["rect"] = [rect.left, rect.top, rect.right, rect.bottom]
        except Exception:
            pass
        try:
            from PIL import ImageGrab
            left, top, right, bottom = win["rect"]
            os.makedirs(os.path.dirname(os.path.abspath(args.shot)), exist_ok=True)
            img = None
            try:
                # Pillow 支持按 HWND 直接抓取窗口内容（不受其它窗口遮挡影响）
                img = ImageGrab.grab(window=hwnd)
                result["capture_mode"] = "window"
            except Exception:
                img = ImageGrab.grab(bbox=(left, top, right, bottom), all_screens=True)
                result["capture_mode"] = "bbox"
            img.save(args.shot)
            result["shot"] = os.path.abspath(args.shot)
            result["shot_size"] = list(img.size)
        except Exception as exc:  # noqa: BLE001
            result["shot_error"] = repr(exc)
        try:
            user32.SetWindowPos(hwnd, -2, 0, 0, 0, 0, 0x0001 | 0x0002)  # NOTOPMOST
        except Exception:
            pass
        state_ok = os.path.isfile(os.path.join(env_info["profiles_root"], "chatgpt",
                                               "acc-aa11bb", "profile.json"))
        result["seeded_profile_present"] = state_ok
        ok = bool(result.get("alive") and result.get("shot") and win["title"] == "多开助手")
        print("EXE_SMOKE:", json.dumps(result, ensure_ascii=False))
        print("EXE_SMOKE_RESULT:", "PASS" if ok else "FAIL")
        return 0 if ok else 1
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=4)
            except Exception:
                proc.kill()
        shutil.rmtree(base, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
