# -*- coding: utf-8 -*-
"""多开助手（MultiOpen）—— UI 逻辑层测试。

覆盖：
  * 实例 id 生成/校验、显示名校验、默认名称
  * profile.json 元数据读写与重命名
  * 受管实例过滤（合法 ASCII id + 存在 profile.json，不收养孤儿目录）
  * doctor 结果分类（按最终契约：supportedVersion / isolationHooksFound 不阻断）
  * 错误码 -> 中文提示映射
  * BackendClient：输出解析、命令参数、-Minimized 仅测试 flag、超时、错误解析
  * 用真实 mock launcher.ps1 验证 prepare/list/launch/stop/remove 的调用参数与超时

pytest 与 unittest 均可运行：
  python -m pytest tests -q
  python -m unittest discover -s tests -p "test_ui_model.py" -v
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import ui_model as m  # noqa: E402
import adapter_model as am  # noqa: E402


def _write(path, text, encoding="utf-8"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding=encoding, newline="\n") as fh:
        fh.write(text)


def _good_doctor(**overrides):
    data = {
        "ok": True,
        "action": "doctor",
        "packageInstalled": True,
        "packageVersion": "26.1218.6710.0",
        "packageFamily": "OpenAI.ChatGPT-Desktop_2p2nqsd0c76g0",
        "exe": r"C:\Program Files\WindowsApps\ChatGPT\ChatGPT.exe",
        "root": r"C:\Temp\cpm-root",
        "rootAscii": True,
        "inPackageLaunchAvailable": True,
        "isolationHooksFound": True,
        "supportedVersion": True,
        "warnings": [],
    }
    data.update(overrides)
    return data


def _make_root_with_profiles(specs):
    """在临时目录里创建 root/<pid>/profile.json；specs: [(pid, label, created)]"""
    root = tempfile.mkdtemp(prefix="cpm-test-root-")
    for pid, label, created in specs:
        pdir = os.path.join(root, pid)
        os.makedirs(pdir, exist_ok=True)
        meta = {"label": label}
        if created:
            meta["created"] = created
        _write(os.path.join(pdir, "profile.json"), json.dumps(meta, ensure_ascii=False))
    return root


class TestProfileId(unittest.TestCase):
    def test_generated_format(self):
        pid = m.generate_profile_id()
        self.assertRegex(pid, r"^acc-[0-9a-f]{6}$")
        self.assertTrue(m.is_valid_profile_id(pid))

    def test_validity(self):
        for good in ("acc-000000", "acc-abcdef", "acc-123456"):
            self.assertTrue(m.is_valid_profile_id(good), good)
        for bad in ("acc-ABCDEF", "acc-12345", "acc-1234567", "acc-zzzzzz", "acc-12345g",
                    "acc-../../x", "acc-123456/..", "", None, 123, "acc-123456 ", "ACC-123456"):
            self.assertFalse(m.is_valid_profile_id(bad), repr(bad))

    def test_collision_retry(self):
        tokens = iter(["a1b2c3", "a1b2c3", "d4e5f6"])
        pid = m.generate_profile_id(existing={"acc-a1b2c3"}, token_source=lambda: next(tokens))
        self.assertEqual(pid, "acc-d4e5f6")

    def test_attempts_exhausted(self):
        with self.assertRaises(RuntimeError):
            m.generate_profile_id(existing={"acc-aaaaaa"}, token_source=lambda: "aaaaaa", attempts=3)

    def test_invalid_token_source(self):
        with self.assertRaises(ValueError):
            m.generate_profile_id(token_source=lambda: "not-hex")

    def test_token_normalized_to_lower(self):
        self.assertEqual(m.generate_profile_id(token_source=lambda: "A1B2C3"), "acc-a1b2c3")

    def test_collect_existing_ids(self):
        root = _make_root_with_profiles([("acc-111111", "甲", "")])
        os.makedirs(os.path.join(root, "acc-222222"))            # 空目录也占用 id
        _write(os.path.join(root, "somefile.txt"), "x")            # 文件不算
        ids = m.collect_existing_ids(root, [{"name": "acc-333333"}, "nope", {"x": 1}, None])
        self.assertEqual(ids, {"acc-111111", "acc-222222", "acc-333333"})
        shutil.rmtree(root, ignore_errors=True)

    def test_collect_existing_ids_missing_root(self):
        self.assertEqual(m.collect_existing_ids(os.path.join(tempfile.gettempdir(), "no-such-cpm-root-x"), []), set())


class TestLabels(unittest.TestCase):
    def test_clean_and_validate(self):
        self.assertEqual(m.validate_label("  工作账号  "), "工作账号")
        self.assertEqual(m.validate_label("工作   账号\tA"), "工作 账号 A")
        self.assertEqual(m.validate_label("x" * 40), "x" * 40)

    def test_empty_rejected(self):
        for value in ("", "   ", "\t\n", None):
            with self.assertRaises(m.LabelError) as ctx:
                m.validate_label(value)
            self.assertIn("不能为空", str(ctx.exception))

    def test_too_long_rejected(self):
        with self.assertRaises(m.LabelError) as ctx:
            m.validate_label("x" * 41)
        self.assertIn("40", str(ctx.exception))

    def test_next_label(self):
        self.assertEqual(m.next_label([]), "账号 1")
        self.assertEqual(m.next_label(["账号 1"]), "账号 2")
        self.assertEqual(m.next_label(["账号 1", "账号 2"]), "账号 3")
        self.assertEqual(m.next_label(["账号 1", "账号 3"]), "账号 2")
        self.assertEqual(m.next_label([None, "  账号 1 "]), "账号 2")
        self.assertEqual(m.next_label(["其他"], prefix="实例"), "实例 1")


class TestMeta(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="cpm-test-meta-")
        self.pid = "acc-a1b2c3"
        os.makedirs(os.path.join(self.root, self.pid), exist_ok=True)

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def test_write_read_roundtrip(self):
        m.write_profile_meta(self.root, self.pid, m.new_profile_meta("工作账号", "2026-12-29T03:00:00+08:00"))
        meta = m.read_profile_meta(self.root, self.pid)
        self.assertEqual(meta["label"], "工作账号")
        self.assertEqual(meta["created"], "2026-12-29T03:00:00+08:00")

    def test_new_meta_has_created(self):
        meta = m.new_profile_meta("甲")
        self.assertTrue(meta["created"])
        self.assertIn("T", meta["created"])

    def test_rename_only_changes_label(self):
        m.write_profile_meta(self.root, self.pid, {"label": "旧名", "created": "2026-01-01T00:00:00+08:00", "extra": 1})
        updated = m.rename_profile_meta(self.root, self.pid, "  新名  ")
        self.assertEqual(updated["label"], "新名")
        self.assertEqual(updated["created"], "2026-01-01T00:00:00+08:00")
        meta = m.read_profile_meta(self.root, self.pid)
        self.assertEqual(meta["label"], "新名")
        self.assertEqual(meta["created"], "2026-01-01T00:00:00+08:00")

    def test_rename_rejects_bad_label(self):
        m.write_profile_meta(self.root, self.pid, {"label": "旧名"})
        with self.assertRaises(m.LabelError):
            m.rename_profile_meta(self.root, self.pid, "   ")
        self.assertEqual(m.read_profile_meta(self.root, self.pid)["label"], "旧名")

    def test_read_missing_or_corrupt_returns_none(self):
        self.assertIsNone(m.read_profile_meta(self.root, "acc-ffffff"))
        _write(os.path.join(self.root, self.pid, "profile.json"), "{ not json")
        self.assertIsNone(m.read_profile_meta(self.root, self.pid))
        _write(os.path.join(self.root, self.pid, "profile.json"), "[1,2]")
        self.assertIsNone(m.read_profile_meta(self.root, self.pid))

    def test_read_label_fallback_to_id(self):
        _write(os.path.join(self.root, self.pid, "profile.json"), json.dumps({"created": "x"}))
        self.assertEqual(m.read_profile_meta(self.root, self.pid)["label"], self.pid)

    def test_write_requires_prepared_dir(self):
        with self.assertRaises(FileNotFoundError):
            m.write_profile_meta(self.root, "acc-ffffff", {"label": "x"})

    def test_invalid_pid_raises(self):
        with self.assertRaises(m.InvalidProfileId):
            m.meta_path(self.root, "../escape")
        with self.assertRaises(m.InvalidProfileId):
            m.write_profile_meta(self.root, "bad", {"label": "x"})

    def test_remove_meta(self):
        m.write_profile_meta(self.root, self.pid, {"label": "x"})
        self.assertTrue(m.remove_profile_meta(self.root, self.pid))
        self.assertFalse(os.path.exists(m.meta_path(self.root, self.pid)))
        self.assertFalse(m.remove_profile_meta(self.root, self.pid))

    def test_meta_written_atomically_no_tmp_left(self):
        m.write_profile_meta(self.root, self.pid, {"label": "x"})
        self.assertEqual(sorted(os.listdir(os.path.join(self.root, self.pid))), ["profile.json"])


class TestManagedProfiles(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="cpm-test-managed-")
        # 受管：合法 id + profile.json
        for pid, label, created in [
            ("acc-bbbbbb", "乙", "2026-12-02T10:00:00+08:00"),
            ("acc-aaaaaa", "甲", "2026-12-01T10:00:00+08:00"),
            ("acc-cccccc", "丙", "2026-12-03T10:00:00+08:00"),
        ]:
            pdir = os.path.join(self.root, pid)
            os.makedirs(pdir)
            _write(os.path.join(pdir, "profile.json"),
                   json.dumps({"label": label, "created": created}, ensure_ascii=False))
        # 未受管：没有 profile.json、非法 id、普通目录
        os.makedirs(os.path.join(self.root, "acc-dddddd"))
        os.makedirs(os.path.join(self.root, "notes"))
        os.makedirs(os.path.join(self.root, "acc-EEEEEE"))
        _write(os.path.join(self.root, "acc-EEEEEE", "profile.json"), "{}")

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def test_filter_only_managed(self):
        payload = [
            {"name": "acc-aaaaaa", "running": False, "pid": None, "loggedIn": True},
            {"name": "acc-bbbbbb", "running": True, "pid": "4321", "loggedIn": False},
            {"name": "acc-cccccc", "running": 0, "pid": None, "loggedIn": 1},
            {"name": "acc-dddddd", "running": False, "pid": None, "loggedIn": False},  # 无 profile.json
            {"name": "acc-EEEEEE", "running": False, "pid": None, "loggedIn": False},  # 非法 id
            {"name": "notes", "running": False, "pid": None, "loggedIn": False},
            {"name": "../acc-aaaaaa", "running": False, "pid": None, "loggedIn": False},
            {"name": "acc-aaaaaa", "running": False, "pid": None, "loggedIn": False},  # 重复
            "garbage",
            None,
        ]
        got = m.filter_managed_profiles(self.root, payload)
        self.assertEqual([p["name"] for p in got], ["acc-aaaaaa", "acc-bbbbbb", "acc-cccccc"])
        self.assertEqual(got[1]["pid"], 4321)
        self.assertTrue(got[2]["loggedIn"])
        self.assertFalse(got[2]["running"])

    def test_load_sorted_and_metas(self):
        payload = [
            {"name": "acc-cccccc", "running": False, "pid": None, "loggedIn": False},
            {"name": "acc-aaaaaa", "running": True, "pid": 111, "loggedIn": True},
            {"name": "acc-bbbbbb", "running": False, "pid": None, "loggedIn": False},
        ]
        profiles, metas = m.load_managed_profiles(self.root, payload)
        self.assertEqual([p["name"] for p in profiles], ["acc-aaaaaa", "acc-bbbbbb", "acc-cccccc"])
        self.assertEqual(metas["acc-aaaaaa"]["label"], "甲")
        self.assertEqual(metas["acc-cccccc"]["label"], "丙")

    def test_load_empty_and_none(self):
        self.assertEqual(m.load_managed_profiles(self.root, None), ([], {}))
        self.assertEqual(m.load_managed_profiles(self.root, []), ([], {}))

    def test_card_model(self):
        profile = {"name": "acc-aaaaaa", "running": True, "pid": 123, "loggedIn": True}
        card = m.build_card_model(profile, 0, {"label": "工作账号"})
        self.assertEqual(card["label"], "工作账号")
        self.assertEqual(card["initial"], "工")
        self.assertEqual(card["primary_text"], "显示窗口")
        self.assertEqual(card["running_text"], "运行中")
        self.assertEqual(card["logged_text"], "已有本地凭据")
        self.assertEqual(card["color"], m.avatar_color(0))

        idle = m.build_card_model({"name": "acc-bbbbbb", "running": False, "pid": None,
                                   "loggedIn": False}, 9, None)
        self.assertEqual(idle["label"], "acc-bbbbbb")           # meta 缺失回退为 id
        self.assertEqual(idle["initial"], "A")
        self.assertEqual(idle["primary_text"], "打开")
        self.assertEqual(idle["running_text"], "未运行")
        self.assertEqual(idle["logged_text"], "暂无本地凭据")
        self.assertEqual(idle["color"], m.avatar_color(1))       # 颜色按序号循环

    def test_avatar_color_cycle_stable(self):
        n = len(m.AVATAR_COLORS)
        for i in range(n):
            self.assertEqual(m.avatar_color(i), m.avatar_color(i + n))
            self.assertEqual(m.avatar_color(i), m.avatar_color(i + 3 * n))
        self.assertEqual(len(set(m.AVATAR_COLORS[:n])), n)

    def test_summarize(self):
        self.assertEqual(m.summarize_profiles([]), "0 个实例 · 0 个运行中")
        self.assertEqual(m.summarize_profiles([{"running": True}, {"running": False}, {"running": True}]),
                         "3 个实例 · 2 个运行中")

    def test_credentials_wording_not_login_claim(self):
        self.assertEqual(m.logged_text(True), "已有本地凭据")
        self.assertEqual(m.logged_text(False), "暂无本地凭据")
        self.assertNotIn("已登录", m.logged_text(True))


class TestErrorMapping(unittest.TestCase):
    REQUIRED = [
        "package_not_installed", "profile_not_found", "profile_running",
        "profile_data_not_isolated", "unsupported_path", "unsupported_version",
        "invalid_name", "profile_not_isolated", "launch_failed", "empty",
    ]

    def test_required_codes_mapped_to_chinese(self):
        for code in self.REQUIRED:
            text = m.friendly_error(code)
            self.assertTrue(text and text != m.ERROR_MESSAGES["unknown"], code)
            self.assertRegex(text, r"[\u4e00-\u9fff]", code)

    def test_profile_data_not_isolated_text(self):
        text = m.friendly_error("profile_data_not_isolated")
        self.assertIn("未检测到独立数据写入，为保护主账号已中止该实例", text)
        self.assertIn("可能是 ChatGPT 更新导致，请先运行环境检查", text)
        self.assertEqual(m.friendly_error("profile_not_isolated"), text)   # 兼容旧码

    def test_unsupported_version_not_permanent_block(self):
        text = m.friendly_error("unsupported_version")
        self.assertIn("启动失败", text)
        self.assertIn("重试", text)
        self.assertNotIn("已禁止启动", text)
        self.assertNotIn("等待助手适配更新", text)

    def test_unknown_code_fallback(self):
        self.assertEqual(m.friendly_error("something_else"), m.ERROR_MESSAGES["unknown"])
        self.assertEqual(m.friendly_error(None), m.ERROR_MESSAGES["unknown"])
        self.assertEqual(m.friendly_error(""), m.ERROR_MESSAGES["unknown"])

    def test_summarize_raw(self):
        self.assertEqual(m.summarize_raw("  a \n b  "), "a b")
        self.assertEqual(m.summarize_raw(""), "")
        self.assertEqual(m.summarize_raw(None), "")
        long = m.summarize_raw("x" * 500)
        self.assertEqual(len(long), 301)
        self.assertTrue(long.endswith("…"))
        self.assertEqual(m.summarize_raw("y" * 20, limit=10), "y" * 10 + "…")

    def test_detail_and_format(self):
        detail = m.error_detail("launch_failed", "boom")
        self.assertIn("错误码：launch_failed", detail)
        self.assertIn("原始信息：boom", detail)
        self.assertEqual(m.error_detail("", ""), "")
        text = m.format_error_for_user("launch_failed", "boom")
        self.assertTrue(text.startswith(m.friendly_error("launch_failed")))
        self.assertIn("错误码：launch_failed", text)
        self.assertIn("boom", text)
        self.assertEqual(m.format_error_for_user("empty", ""),
                         m.friendly_error("empty") + "\n\n错误码：empty")
        self.assertEqual(m.format_error_for_user("", ""), m.friendly_error(""))

    def test_backend_error_helpers(self):
        err = m.BackendError("unknown", "x")
        self.assertEqual(err.code, "unknown")
        self.assertEqual(err.user_message(), m.ERROR_MESSAGES["unknown"])
        self.assertIn("错误码：unknown", err.detail())
        err2 = m.BackendError(code=None)
        self.assertEqual(err2.code, "unknown")


class TestDoctorClassification(unittest.TestCase):
    def test_pending(self):
        view = m.classify_doctor(pending=True)
        self.assertEqual(view["state"], "pending")
        self.assertEqual(view["pill_text"], "环境检查中…")
        self.assertFalse(view["can_open"])
        self.assertFalse(view["can_create"])
        self.assertEqual(view["notices"], [])
        self.assertEqual(m.classify_doctor(None)["state"], "pending")

    def test_all_good(self):
        view = m.classify_doctor(_good_doctor())
        self.assertEqual(view["state"], "ok")
        self.assertEqual(view["pill_text"], "ChatGPT 已安装 · v26.1218.6710.0")
        self.assertEqual(view["pill_level"], "ok")
        self.assertTrue(view["can_open"])
        self.assertTrue(view["can_create"])
        self.assertEqual(view["notices"], [])

    def test_version_display_without_extra_v(self):
        self.assertEqual(m.classify_doctor(_good_doctor(packageVersion="v1.2.3"))["pill_text"],
                         "ChatGPT 已安装 · v1.2.3")
        self.assertEqual(m.classify_doctor(_good_doctor(packageVersion=""))["pill_text"],
                         "ChatGPT 已安装")

    def test_not_installed_blocks_everything(self):
        view = m.classify_doctor(_good_doctor(packageInstalled=False))
        self.assertEqual(view["pill_text"], "未检测到 ChatGPT")
        self.assertEqual(view["pill_level"], "error")
        self.assertFalse(view["can_open"])
        self.assertFalse(view["can_create"])
        self.assertTrue(any("未检测到 ChatGPT" in n["text"] for n in view["notices"]))

    def test_supported_version_false_is_ignored(self):
        """最终契约：supportedVersion 不再阻断，也不再显示“版本未验证”。"""
        view = m.classify_doctor(_good_doctor(supportedVersion=False))
        self.assertEqual(view["state"], "ok")
        self.assertEqual(view["pill_text"], "ChatGPT 已安装 · v26.1218.6710.0")
        self.assertTrue(view["can_open"])
        self.assertTrue(view["can_create"])
        self.assertFalse(any("版本" in n["text"] for n in view["notices"]))

    def test_supported_version_missing_is_ignored(self):
        data = _good_doctor()
        del data["supportedVersion"]
        view = m.classify_doctor(data)
        self.assertTrue(view["can_open"])

    def test_hooks_missing_is_diagnostic_only(self):
        view = m.classify_doctor(_good_doctor(isolationHooksFound=False))
        self.assertEqual(view["state"], "ok")
        self.assertTrue(view["can_open"])
        self.assertTrue(view["can_create"])
        self.assertEqual(view["pill_level"], "ok")
        diag = [n for n in view["notices"] if "隔离钩子" in n["text"]]
        self.assertEqual(len(diag), 1)
        self.assertEqual(diag[0]["level"], "info")
        self.assertNotIn("拒绝", diag[0]["text"])
        self.assertNotIn("中止", diag[0]["text"])

    def test_root_non_ascii_blocks(self):
        view = m.classify_doctor(_good_doctor(rootAscii=False))
        self.assertFalse(view["can_open"])
        self.assertFalse(view["can_create"])
        self.assertEqual(view["state"], "blocked")
        self.assertEqual(view["pill_level"], "warn")
        self.assertTrue(any("非 ASCII" in n["text"] for n in view["notices"]))

    def test_in_package_launch_false_blocks_open_only(self):
        view = m.classify_doctor(_good_doctor(inPackageLaunchAvailable=False))
        self.assertFalse(view["can_open"])
        self.assertTrue(view["can_create"])
        self.assertEqual(view["state"], "blocked")
        self.assertTrue(any("inPackageLaunchAvailable" in n["text"] for n in view["notices"]))

    def test_doctor_warnings_passthrough(self):
        view = m.classify_doctor(_good_doctor(warnings=["某项警告", "", None, "  "]))
        warnings = [n["text"] for n in view["notices"] if n["level"] == "warning"]
        self.assertEqual(warnings, ["某项警告"])

    def test_error_view(self):
        err = m.BackendError("backend_not_found", "找不到 launcher.ps1")
        view = m.classify_doctor(error=err)
        self.assertEqual(view["state"], "error")
        self.assertEqual(view["pill_text"], "环境检查失败")
        self.assertEqual(view["pill_level"], "error")
        self.assertFalse(view["can_open"])
        self.assertFalse(view["can_create"])
        joined = " ".join(n["text"] for n in view["notices"])
        self.assertIn("backend_not_found", joined)
        self.assertIn("找不到 launcher.ps1", joined)


class TestParsing(unittest.TestCase):
    def test_last_line_json_with_prefix_log(self):
        payload, err = m.parse_backend_output('some log line\n{"ok": true, "action": "list"}\n')
        self.assertIsNone(err)
        self.assertEqual(payload, {"ok": True, "action": "list"})

    def test_bom_and_whitespace(self):
        payload, err = m.parse_backend_output('\ufeff  \n{"ok": true}\n\n')
        self.assertIsNone(err)
        self.assertEqual(payload, {"ok": True})

    def test_pretty_multiline_json_fallback(self):
        payload, err = m.parse_backend_output('{\n  "ok": true,\n  "action": "doctor"\n}')
        self.assertIsNone(err)
        self.assertEqual(payload["action"], "doctor")

    def test_last_line_wins(self):
        text = '{"ok": false, "errorCode": "x"}\n{"ok": true, "action": "doctor"}\n'
        payload, err = m.parse_backend_output(text)
        self.assertIsNone(err)
        self.assertTrue(payload["ok"])

    def test_empty(self):
        self.assertEqual(m.parse_backend_output(""), (None, "empty"))
        self.assertEqual(m.parse_backend_output("  \n \n"), (None, "empty"))
        self.assertEqual(m.parse_backend_output(None), (None, "empty"))

    def test_invalid(self):
        self.assertEqual(m.parse_backend_output("not json at all"), (None, "invalid_response"))
        self.assertEqual(m.parse_backend_output('[1, 2, 3]'), (None, "invalid_response"))
        self.assertEqual(m.parse_backend_output('"text"'), (None, "invalid_response"))


class _FakeProc:
    def __init__(self, stdout=b"", stderr=b"", returncode=0):
        self.stdout = stdout
        self.stderr = stderr
        self.returncode = returncode


class TestBackendClientCommands(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="cpm-test-client-")
        self.launcher = os.path.join(self.tmp, "launcher.ps1")
        _write(self.launcher, "# mock\n")
        self.root = os.path.join(self.tmp, "root")
        self.base_env = {
            "LOCALAPPDATA": r"C:\Users\Tester\AppData\Local",
            m.ROOT_ENV: self.root,
            m.BACKEND_ENV: self.launcher,
        }

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _client(self, env=None, **kw):
        return m.BackendClient(env=dict(self.base_env if env is None else env), pwsh="pwsh.exe", **kw)

    def test_default_command_shape(self):
        c = self._client()
        cmd = c.build_command("list")
        self.assertEqual(cmd[0], "pwsh.exe")
        self.assertEqual(cmd[1:7], ["-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden",
                                    "-ExecutionPolicy", "Bypass"])
        self.assertEqual(cmd[7:9], ["-File", self.launcher])
        self.assertEqual(cmd[9:11], ["-Action", "list"])
        self.assertEqual(cmd[11:13], ["-Root", self.root])
        self.assertEqual(len(cmd), 13)
        self.assertNotIn("-Name", cmd)
        self.assertNotIn("-Minimized", cmd)
        self.assertNotIn("-VerifySeconds", cmd)

    def test_named_actions(self):
        c = self._client()
        for action in ("prepare", "launch", "stop", "remove"):
            cmd = c.build_command(action, "acc-a1b2c3")
            self.assertEqual(cmd[-2 - (2 if action == "launch" else 0):][0], "-Name"
                             if action != "launch" else "-Name")
            self.assertIn("-Name", cmd)
            idx = cmd.index("-Name")
            self.assertEqual(cmd[idx + 1], "acc-a1b2c3")
        with self.assertRaises(ValueError):
            c.build_command("list", "acc-a1b2c3")
        with self.assertRaises(ValueError):
            c.build_command("bogus")

    def test_launch_verify_seconds_and_no_minimized_by_default(self):
        c = self._client()
        cmd = c.build_command("launch", "acc-a1b2c3")
        self.assertEqual(cmd[-4:], ["-Name", "acc-a1b2c3", "-VerifySeconds", "50"])
        self.assertNotIn("-Minimized", cmd)
        self.assertNotIn("-Minimized", c.build_command("prepare", "acc-a1b2c3"))
        self.assertNotIn("-VerifySeconds", c.build_command("stop", "acc-a1b2c3"))

    def test_minimized_flag_only_when_test_env_enabled(self):
        env = dict(self.base_env)
        env[m.MINIMIZE_ENV] = "1"
        c = self._client(env)
        cmd = c.build_command("launch", "acc-a1b2c3")
        self.assertEqual(cmd[-5:], ["-Name", "acc-a1b2c3", "-VerifySeconds", "50", "-Minimized"])
        self.assertNotIn("-Minimized", c.build_command("prepare", "acc-a1b2c3"))
        self.assertNotIn("-Minimized", c.build_command("doctor"))
        self.assertNotIn("-Minimized", c.build_command("stop", "acc-a1b2c3"))
        self.assertNotIn("-Minimized", c.build_command("remove", "acc-a1b2c3"))

        env0 = dict(self.base_env)
        env0[m.MINIMIZE_ENV] = "0"
        self.assertNotIn("-Minimized", self._client(env0).build_command("launch", "acc-a1b2c3"))

    def test_timeouts(self):
        c = self._client()
        self.assertEqual(c.timeout_for("doctor"), 30.0)
        self.assertEqual(c.timeout_for("list"), 30.0)
        self.assertEqual(c.timeout_for("prepare"), 30.0)
        self.assertEqual(c.timeout_for("stop"), 30.0)
        self.assertEqual(c.timeout_for("remove"), 30.0)
        self.assertEqual(c.timeout_for("launch"), 75.0)
        self.assertEqual(m.TIMEOUT_LAUNCH, 75.0)
        self.assertEqual(m.LAUNCH_VERIFY_SECONDS, 50)
        c2 = self._client(timeout_launch=5, timeout_default=2)
        self.assertEqual(c2.timeout_for("launch"), 5.0)
        self.assertEqual(c2.timeout_for("list"), 2.0)


class TestBackendClientInvoke(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="cpm-test-invoke-")
        self.launcher = os.path.join(self.tmp, "launcher.ps1")
        _write(self.launcher, "# mock\n")
        self.root = os.path.join(self.tmp, "root")
        self.env = {m.ROOT_ENV: self.root, m.BACKEND_ENV: self.launcher}
        self.client = m.BackendClient(env=dict(self.env), pwsh="pwsh.exe")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_success_success_payload_and_kwargs(self):
        proc = _FakeProc(b'log line\n{"ok": true, "action": "doctor", "packageInstalled": true}\n')
        with mock.patch.object(m.subprocess, "run", return_value=proc) as run:
            out = self.client.doctor()
        self.assertTrue(out["ok"])
        self.assertEqual(out["packageInstalled"], True)
        args, kwargs = run.call_args
        cmd = args[0]
        self.assertEqual(cmd[0], "pwsh.exe")
        self.assertIn("-Action", cmd)
        self.assertEqual(kwargs["timeout"], 30.0)
        self.assertIs(kwargs["capture_output"], True)
        self.assertEqual(kwargs["creationflags"], getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.assertEqual(kwargs["env"], dict(self.env))

    def test_launch_uses_launch_timeout(self):
        proc = _FakeProc(b'{"ok": true, "action": "launch", "status": "started", "pid": 1, "verified": true}')
        with mock.patch.object(m.subprocess, "run", return_value=proc) as run:
            self.client.launch("acc-a1b2c3")
        self.assertEqual(run.call_args[1]["timeout"], 75.0)

    def test_failure_json_raises_backend_error(self):
        proc = _FakeProc(b'{"ok": false, "action": "launch", "errorCode": "profile_data_not_isolated", '
                         b'"error": "no isolated data"}\n', returncode=1)
        with mock.patch.object(m.subprocess, "run", return_value=proc):
            with self.assertRaises(m.BackendError) as ctx:
                self.client.launch("acc-a1b2c3")
        err = ctx.exception
        self.assertEqual(err.code, "profile_data_not_isolated")
        self.assertEqual(err.message, "no isolated data")
        self.assertEqual(err.action, "launch")
        self.assertEqual(err.exit_code, 1)
        self.assertIn("未检测到独立数据写入", err.user_message())

    def test_empty_stdout(self):
        proc = _FakeProc(b"", b"some stderr detail", returncode=1)
        with mock.patch.object(m.subprocess, "run", return_value=proc):
            with self.assertRaises(m.BackendError) as ctx:
                self.client.list_profiles()
        self.assertEqual(ctx.exception.code, "empty")
        self.assertIn("some stderr detail", ctx.exception.message)

    def test_garbage_stdout(self):
        proc = _FakeProc(b"<html>error</html>", b"", returncode=1)
        with mock.patch.object(m.subprocess, "run", return_value=proc):
            with self.assertRaises(m.BackendError) as ctx:
                self.client.list_profiles()
        self.assertEqual(ctx.exception.code, "invalid_response")

    def test_payload_without_ok(self):
        proc = _FakeProc(b'{"action": "list"}', b"", returncode=0)
        with mock.patch.object(m.subprocess, "run", return_value=proc):
            with self.assertRaises(m.BackendError) as ctx:
                self.client.list_profiles()
        self.assertEqual(ctx.exception.code, "invalid_response")

    def test_timeout(self):
        with mock.patch.object(m.subprocess, "run",
                               side_effect=subprocess.TimeoutExpired(["pwsh"], 30)):
            with self.assertRaises(m.BackendError) as ctx:
                self.client.launch("acc-a1b2c3")
        self.assertEqual(ctx.exception.code, "timeout")

    def test_powershell_missing(self):
        with mock.patch.object(m.subprocess, "run", side_effect=FileNotFoundError("pwsh")):
            with self.assertRaises(m.BackendError) as ctx:
                self.client.doctor()
        self.assertEqual(ctx.exception.code, "powershell_not_found")

    def test_backend_missing_does_not_spawn(self):
        env = dict(self.env)
        env[m.BACKEND_ENV] = os.path.join(self.tmp, "nope", "launcher.ps1")
        c = m.BackendClient(env=env, pwsh="pwsh.exe")
        self.assertFalse(c.backend_exists)
        with mock.patch.object(m.subprocess, "run") as run:
            with self.assertRaises(m.BackendError) as ctx:
                c.doctor()
        self.assertEqual(ctx.exception.code, "backend_not_found")
        self.assertIn("launcher.ps1", ctx.exception.user_message())
        run.assert_not_called()

    def test_error_message_is_chinese_and_utf8_decoded(self):
        line = '{"ok": false, "action": "list", "errorCode": "unsupported_path", "error": "路径含中文"}\n'
        proc = _FakeProc(line.encode("utf-8"), b"", returncode=1)
        with mock.patch.object(m.subprocess, "run", return_value=proc):
            with self.assertRaises(m.BackendError) as ctx:
                self.client.list_profiles()
        self.assertEqual(ctx.exception.code, "unsupported_path")
        self.assertEqual(ctx.exception.message, "路径含中文")


class TestDiscovery(unittest.TestCase):
    def test_root_env_override(self):
        env = {"LOCALAPPDATA": r"C:\Users\Tester\AppData\Local",
               m.ROOT_ENV: r"D:\ChatGPTMulti\profiles"}
        self.assertEqual(m.resolve_root(env=env), r"D:\ChatGPTMulti\profiles")

    def test_root_default(self):
        env = {"LOCALAPPDATA": r"C:\Users\Tester\AppData\Local"}
        self.assertEqual(m.resolve_root(env=env),
                         os.path.join(r"C:\Users\Tester\AppData\Local", "MultiOpen", "profiles"))

    def test_root_default_without_localappdata(self):
        env = {"USERPROFILE": r"C:\Users\Tester"}
        self.assertEqual(m.resolve_root(env=env),
                         os.path.join(r"C:\Users\Tester", "AppData", "Local", "MultiOpen", "profiles"))

    def test_root_relative_becomes_absolute(self):
        env = {m.ROOT_ENV: "relative-root"}
        resolved = m.resolve_root(env=env)
        self.assertTrue(os.path.isabs(resolved))
        self.assertTrue(resolved.endswith("relative-root"))

    def test_root_explicit_wins(self):
        env = {m.ROOT_ENV: r"D:\from-env"}
        self.assertEqual(m.resolve_root(r"E:\explicit", env=env), r"E:\explicit")

    def test_ascii_checks(self):
        self.assertTrue(m.is_ascii_abs_path(r"C:\Temp\cpm root"))
        self.assertFalse(m.is_ascii_abs_path("relative\\path"))
        self.assertFalse(m.is_ascii_abs_path("C:\\Temp\\中文路径"))
        self.assertFalse(m.is_ascii_abs_path(""))
        self.assertFalse(m.is_ascii_abs_path(None))
        c = m.BackendClient(env={m.ROOT_ENV: "C:\\Temp\\中文"}, pwsh="pwsh.exe")
        self.assertFalse(c.root_ascii)

    def test_backend_env_wins(self):
        env = {m.BACKEND_ENV: r"D:\custom\launcher.ps1"}
        self.assertEqual(m.resolve_backend_path(env=env, frozen=False), r"D:\custom\launcher.ps1")

    def test_backend_frozen_uses_exe_dir(self):
        path = m.resolve_backend_path(env={}, frozen=True, executable=r"C:\Apps\ChatGPT多开助手.exe")
        self.assertEqual(path, os.path.join(r"C:\Apps", "adapters", "chatgpt", "launcher.ps1"))

    def test_backend_source_uses_project_root(self):
        path = m.resolve_backend_path(env={}, frozen=False)
        self.assertEqual(path, os.path.join(str(ROOT), "adapters", "chatgpt", "launcher.ps1"))

    def test_backend_explicit_wins(self):
        path = m.resolve_backend_path(backend=r"F:\x\launcher.ps1",
                                      env={m.BACKEND_ENV: r"D:\custom\launcher.ps1"}, frozen=False)
        self.assertEqual(path, r"F:\x\launcher.ps1")

    def test_find_powershell(self):
        self.assertEqual(m.find_powershell(lambda name: r"C:\pwsh\pwsh.exe" if name == "pwsh" else None),
                         r"C:\pwsh\pwsh.exe")
        self.assertEqual(
            m.find_powershell(lambda name: r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
                              if name == "powershell.exe" else None),
            r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe")
        self.assertEqual(m.find_powershell(lambda name: None), "powershell.exe")

    def test_resource_path_meipass_and_source(self):
        self.assertEqual(m.resource_path("assets/icon.ico", meipass=r"C:\meipass"),
                         os.path.join(r"C:\meipass", "assets", "icon.ico"))
        src_path = m.resource_path("assets/icon.ico", meipass=None)
        self.assertTrue(src_path.endswith(os.path.join("src", "assets", "icon.ico")))
        self.assertTrue(os.path.isfile(src_path), "icon.ico 应已由 src/make_icon.py 生成")
        self.assertTrue(os.path.isfile(m.resource_path("assets/icon.png")))

    def test_app_title_subtitle(self):
        self.assertEqual(m.APP_TITLE, "多开助手")
        self.assertNotIn("ChatGPT", m.APP_TITLE)
        self.assertNotIn("ChatGPT", m.APP_SUBTITLE)
        for word in ("多应用", "实例", "独立"):
            self.assertIn(word, m.APP_SUBTITLE)


class TestSuccessMessages(unittest.TestCase):
    def test_launch_success_message_exact(self):
        self.assertEqual(
            m.launch_success_message("工作账号"),
            "已打开「工作账号」。首次使用请在新窗口内登录对应账号，登录数据会保存在此实例。")

    def test_launch_message_variants(self):
        self.assertEqual(m.launch_message("A", {"status": "started"}), m.launch_success_message("A"))
        self.assertEqual(m.launch_message("A", {}), m.launch_success_message("A"))
        self.assertEqual(m.launch_message("A", None), m.launch_success_message("A"))
        self.assertEqual(m.launch_message("A", {"status": "already-running"}), m.already_running_message("A"))
        self.assertIn("A", m.already_running_message("A"))

    def test_messages_use_adapter_noun(self):
        self.assertEqual(
            m.launch_success_message("X", "角色"),
            "已打开「X」。首次使用请在新窗口内登录对应角色，登录数据会保存在此实例。")
        self.assertEqual(m.launch_message("X", {"status": "started"}, "角色"),
                         m.launch_success_message("X", "角色"))
        self.assertEqual(
            m.delete_warning_text(),
            "该实例的本地登录、缓存和配置将被移到回收站，账号本身不受影响。")
        self.assertEqual(
            m.delete_warning_text("角色"),
            "该实例的本地登录、缓存和配置将被移到回收站，角色本身不受影响。")

    def test_stop_message(self):
        self.assertIn("已关闭", m.stop_message("A", {"status": "stopped"}))
        self.assertIn("没有在运行", m.stop_message("A", {"status": "not-running"}))
        self.assertIn("没有在运行", m.stop_message("A", None))

    def test_delete_and_rename_message(self):
        self.assertEqual(m.delete_message("A"), "已将「A」移到回收站。")
        self.assertEqual(m.rename_message("B"), "已将实例重命名为「B」。")

    def test_action_titles(self):
        self.assertEqual(m.action_title("launch"), "打开实例")
        self.assertEqual(m.action_title("unknown-action"), "操作")


class TestRollbackHelper(unittest.TestCase):
    """app._rollback_created 的行为（不创建 Tk 窗口，直接调用未绑定方法）。"""

    def test_rollback_removes_meta_and_asks_backend_to_remove(self):
        import app as app_module

        root = tempfile.mkdtemp(prefix="cpm-test-rb-")
        pid = "acc-a1b2c3"
        os.makedirs(os.path.join(root, pid))
        m.write_profile_meta(root, pid, m.new_profile_meta("回滚测试"))
        removed = []

        class FakeClient:
            def __init__(self, root):
                self.root = root

            def remove(self, name):
                removed.append(name)
                return {"ok": True, "action": "remove", "name": name, "status": "recycled"}

        session = types.SimpleNamespace(client=FakeClient(root))
        app_module.MultiOpenApp._rollback_created(types.SimpleNamespace(), pid, session)
        self.assertFalse(os.path.exists(m.meta_path(root, pid)))
        self.assertEqual(removed, [pid])
        shutil.rmtree(root, ignore_errors=True)

    def test_rollback_swallows_backend_errors(self):
        import app as app_module

        root = tempfile.mkdtemp(prefix="cpm-test-rb-")
        pid = "acc-a1b2c3"
        os.makedirs(os.path.join(root, pid))
        m.write_profile_meta(root, pid, m.new_profile_meta("x"))

        class FailingClient:
            def __init__(self, root):
                self.root = root

            def remove(self, name):
                raise m.BackendError("profile_not_found", "gone")

        session = types.SimpleNamespace(client=FailingClient(root))
        app_module.MultiOpenApp._rollback_created(types.SimpleNamespace(), pid, session)  # 不应抛出
        self.assertFalse(os.path.exists(m.meta_path(root, pid)))
        shutil.rmtree(root, ignore_errors=True)

    def test_rollback_without_session_is_noop(self):
        import app as app_module
        app_module.MultiOpenApp._rollback_created(types.SimpleNamespace(), "acc-a1b2c3", None)


def _powershell_available():
    return bool(shutil.which("pwsh") or shutil.which("powershell.exe"))


@unittest.skipUnless(_powershell_available(), "需要 pwsh 或 powershell.exe 才能运行 mock 后台脚本")
class TestMockBackendIntegration(unittest.TestCase):
    """用真实 mock launcher.ps1 验证 BackendClient 的调用参数（-Minimized 仅测试 flag、超时等）。"""

    def setUp(self):
        import ui_selftest

        self._ui_selftest = ui_selftest
        self.base = tempfile.mkdtemp(prefix="cpm-test-mock-")
        if not self.base.isascii():
            shutil.rmtree(self.base, ignore_errors=True)
            self.skipTest("临时目录不是 ASCII 路径")
        self.root = os.path.join(self.base, "root")
        os.makedirs(self.root)
        self.launcher = ui_selftest.write_mock_launcher(self.base)
        self.state = os.path.join(self.base, "mock-state.json")
        self.log = os.path.join(self.base, "mock-calls.jsonl")
        self.env = dict(os.environ)
        self.env.update({
            m.ROOT_ENV: self.root,
            m.BACKEND_ENV: self.launcher,
            m.MINIMIZE_ENV: "1",
            "CHATGPT_MULTI_MOCK_MODE": "ok",
            "CHATGPT_MULTI_MOCK_STATE": self.state,
            "CHATGPT_MULTI_MOCK_LOG": self.log,
        })
        self.client = m.BackendClient(env=dict(self.env))

    def tearDown(self):
        shutil.rmtree(getattr(self, "base", ""), ignore_errors=True)

    def _calls(self):
        try:
            with open(self.log, "r", encoding="utf-8-sig") as fh:
                return [json.loads(line) for line in fh if line.strip()]
        except OSError:
            return []

    def _argv_pair(self, argv, flag):
        idx = argv.index(flag)
        return argv[idx + 1]

    def test_full_contract_roundtrip(self):
        d = self.client.doctor()
        self.assertTrue(d["ok"])
        self.assertEqual(d["action"], "doctor")
        self.assertEqual(d["packageVersion"], "26.1218.6710.0")
        self.assertTrue(d["supportedVersion"])
        self.assertEqual(d["root"], self.root)

        listed = self.client.list_profiles()
        self.assertEqual(listed["profiles"], [])

        pid = "acc-a1b2c3"
        r = self.client.prepare(pid)
        self.assertEqual((r["ok"], r["action"], r["name"]), (True, "prepare", pid))

        r = self.client.launch(pid)
        self.assertEqual(r["status"], "started")
        self.assertTrue(r["verified"])
        self.assertIsInstance(r["pid"], int)
        self.assertTrue(os.path.isdir(os.path.join(self.root, pid)))  # mock prepare 建好了目录

        listed = self.client.list_profiles()
        self.assertEqual([p["name"] for p in listed["profiles"]], [pid])
        self.assertTrue(listed["profiles"][0]["running"])

        r = self.client.launch(pid)
        self.assertEqual(r["status"], "already-running")

        r = self.client.stop(pid)
        self.assertEqual((r["status"], r["stopped"]), ("stopped", True))

        r = self.client.stop(pid)
        self.assertEqual((r["status"], r["stopped"]), ("not-running", False))

        r = self.client.remove(pid)
        self.assertEqual((r["action"], r["status"]), ("remove", "recycled"))
        self.assertFalse(os.path.exists(os.path.join(self.root, pid)))
        self.assertEqual(self.client.list_profiles()["profiles"], [])

    def test_call_arguments_for_prepare_list_launch(self):
        pid = "acc-a1b2c3"
        self.client.list_profiles()
        self.client.prepare(pid)
        self.client.launch(pid)
        calls = self._calls()
        actions = [c["action"] for c in calls]
        self.assertEqual(actions, ["list", "prepare", "launch"])

        # doctor 未调用；先单独调一次确认 -Root / -Action 原样传入
        d = self.client.doctor()
        self.assertTrue(d["ok"])
        doc_call = self._calls()[-1]
        argv = doc_call["argv"]
        self.assertEqual(self._argv_pair(argv, "-Action"), "doctor")
        self.assertEqual(self._argv_pair(argv, "-Root"), self.root)
        self.assertEqual(self._argv_pair(argv, "-File"), self.launcher)
        for flag in ("-NoProfile", "-NonInteractive", "-WindowStyle", "-ExecutionPolicy", "Bypass"):
            self.assertIn(flag, argv)

        prep, launch = calls[1], calls[2]
        self.assertEqual(prep["name"], pid)
        self.assertEqual(prep["root"], self.root)
        self.assertEqual(self._argv_pair(prep["argv"], "-Name"), pid)
        self.assertEqual(prep["verifySeconds"], 0)
        self.assertFalse(prep["minimized"])
        self.assertNotIn("-Minimized", prep["argv"])
        self.assertNotIn("-VerifySeconds", prep["argv"])

        self.assertEqual(launch["name"], pid)
        self.assertEqual(launch["verifySeconds"], 50)
        self.assertTrue(launch["minimized"])
        self.assertEqual(self._argv_pair(launch["argv"], "-VerifySeconds"), "50")
        self.assertEqual(launch["argv"][-1], "-Minimized")  # 仅测试 flag 位于末尾
        self.assertIn("-Minimized", launch["argv"])

        # list 调用不带 -Name / -Minimized
        lst = calls[0]
        self.assertEqual(lst["name"], "")
        self.assertNotIn("-Name", lst["argv"])
        self.assertNotIn("-Minimized", lst["argv"])

    def test_minimized_flag_absent_without_test_env(self):
        env = dict(self.env)
        env.pop(m.MINIMIZE_ENV, None)
        client = m.BackendClient(env=env)
        self.assertFalse(client.minimize_for_test)
        self.assertNotIn("-Minimized", client.build_command("launch", "acc-a1b2c3"))

        pid = "acc-def456"
        client.prepare(pid)
        r = client.launch(pid)
        self.assertEqual(r["status"], "started")
        launch_call = self._calls()[-1]
        self.assertEqual(launch_call["action"], "launch")
        self.assertFalse(launch_call["minimized"])
        self.assertNotIn("-Minimized", launch_call["argv"])
        self.assertEqual(launch_call["verifySeconds"], 50)
        client.remove(pid)

    def test_backend_json_failure_is_surfaced(self):
        env = dict(self.env)
        env["CHATGPT_MULTI_MOCK_MODE"] = "launch_isolated_fail"
        client = m.BackendClient(env=env)
        pid = "acc-abc123"
        client.prepare(pid)
        with self.assertRaises(m.BackendError) as ctx:
            client.launch(pid)
        err = ctx.exception
        self.assertEqual(err.code, "profile_data_not_isolated")
        self.assertEqual(err.action, "launch")
        self.assertEqual(err.exit_code, 1)
        self.assertIn("未检测到独立数据写入", err.message)  # 中文 UTF-8 正确解码
        self.assertIn("未检测到独立数据写入", err.user_message())

        with self.assertRaises(m.BackendError) as ctx:
            client.prepare("bad name")
        self.assertEqual(ctx.exception.code, "invalid_name")

        with self.assertRaises(m.BackendError) as ctx:
            client.launch("acc-ffffff")
        self.assertEqual(ctx.exception.code, "profile_not_found")

        env2 = dict(self.env)
        env2["CHATGPT_MULTI_MOCK_MODE"] = "backend_fail"
        client2 = m.BackendClient(env=env2)
        with self.assertRaises(m.BackendError) as ctx:
            client2.doctor()
        self.assertEqual(ctx.exception.code, "unsupported_path")
        self.assertIn("mock backend_fail", ctx.exception.message)


class TestAdapterModel(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="cpm-test-adapters-")
        self.addCleanup(shutil.rmtree, self.dir, True)

    def _adapter_dir(self, name, manifest=None, files=("backend.ps1",)):
        d = os.path.join(self.dir, name)
        os.makedirs(d, exist_ok=True)
        for fn in files:
            _write(os.path.join(d, fn), "# mock backend\n")
        if manifest is not None:
            text = manifest if isinstance(manifest, str) else json.dumps(manifest, ensure_ascii=False)
            _write(os.path.join(d, "adapter.json"), text)
        return d

    @staticmethod
    def _manifest(aid, **kw):
        data = {"schema": 1, "id": aid, "name": aid.upper(), "backend": "backend.ps1"}
        data.update(kw)
        return data

    # -- 真实项目内置 ChatGPT 适配器 --------------------------------------
    def test_real_project_chatgpt_adapter(self):
        project_adapters = os.path.join(str(ROOT), "adapters")
        scan = am.scan_adapters(project_adapters)
        self.assertTrue(scan["exists"])
        self.assertEqual(scan["errors"], [])
        ids = [a.id for a in scan["adapters"]]
        self.assertIn("chatgpt", ids)
        self.assertNotIn("_template", ids)
        self.assertIn("_template", scan["ignored"])
        a = next(x for x in scan["adapters"] if x.id == "chatgpt")
        self.assertEqual(a.name, "ChatGPT")
        self.assertEqual(a.subtitle, "OpenAI Codex 桌面应用")
        self.assertEqual(a.backend, os.path.join(project_adapters, "chatgpt", "launcher.ps1"))
        self.assertTrue(os.path.isfile(a.backend), "adapters/chatgpt/launcher.ps1 应随项目保留")
        self.assertEqual(a.accent, "#0F9D76")
        self.assertEqual(a.item_noun, "账号")
        self.assertEqual(a.order, 10)
        self.assertTrue(a.description)
        with open(a.manifest_path, "r", encoding="utf-8-sig") as fh:
            raw = json.load(fh)
        self.assertEqual(raw["schema"], 1)
        self.assertEqual(set(raw) >= {"schema", "id", "name", "subtitle", "description",
                                      "backend", "accent", "itemNoun", "order"}, True)

    # -- 扫描 / 排序 / 忽略 ------------------------------------------------
    def test_scan_sorts_by_order_then_name_and_ignores(self):
        self._adapter_dir("zeta", self._manifest("zeta", order=5, name="Zeta"))
        self._adapter_dir("beta", self._manifest("beta", order=20, name="Beta"))
        self._adapter_dir("alpha", self._manifest("alpha", order=20, name="Alpha"))
        self._adapter_dir("nine", self._manifest("nine", order=20, name="9Nine"))
        self._adapter_dir("_template", "{ broken")     # 下划线目录：忽略（即使 manifest 坏）
        self._adapter_dir("orphan", None)               # 无 adapter.json：忽略
        _write(os.path.join(self.dir, "loose.txt"), "x")
        scan = am.scan_adapters(self.dir)
        self.assertTrue(scan["exists"])
        self.assertEqual([a.id for a in scan["adapters"]], ["zeta", "nine", "alpha", "beta"])
        self.assertEqual(scan["errors"], [])
        self.assertIn("_template", scan["ignored"])
        self.assertIn("orphan", scan["ignored"])

    def test_scan_missing_dir(self):
        missing = os.path.join(self.dir, "does-not-exist")
        scan = am.scan_adapters(missing)
        self.assertFalse(scan["exists"])
        self.assertEqual(scan["adapters"], [])
        self.assertEqual(scan["errors"], [])

    def test_scan_duplicate_ids_rejected(self):
        # 通过目录名不同但 manifest id 相同来制造重复：id 必须等于目录名，所以先验证无法绕过
        self._adapter_dir("one", self._manifest("one"))
        self._adapter_dir("two", self._manifest("one"))   # id 与目录名不一致 → 错误
        scan = am.scan_adapters(self.dir)
        self.assertEqual([a.id for a in scan["adapters"]], ["one"])
        self.assertEqual(len(scan["errors"]), 1)
        self.assertIn("目录名", scan["errors"][0]["message"])

    # -- 非法 manifest -----------------------------------------------------
    def test_invalid_manifests_reported_and_skipped(self):
        self._adapter_dir("good", self._manifest("good"))
        cases = {
            "badjson": "{ not json",
            "schema2": self._manifest("schema2", schema=2),
            "schema_str": self._manifest("schema_str", schema="1"),
            "schema_bool": self._manifest("schema_bool", schema=True),
            "badid": self._manifest("Bad-ID"),
            "mismatch": self._manifest("other"),
            "noname": self._manifest("noname", name="   "),
            "nobackend": self._manifest("nobackend", backend="  "),
            "missingfile": self._manifest("missingfile", backend="nope.ps1"),
            "escape": self._manifest("escape", backend="../good/backend.ps1"),
            "absbackend": self._manifest(
                "absbackend", backend=os.path.join(self.dir, "good", "backend.ps1")),
            "notdict": "[]",
        }
        for name, manifest in cases.items():
            self._adapter_dir(name, manifest)
        scan = am.scan_adapters(self.dir)
        self.assertEqual([a.id for a in scan["adapters"]], ["good"])
        errs = {e["dir"]: e["message"] for e in scan["errors"]}
        self.assertEqual(sorted(errs), sorted(cases))
        self.assertIn("无法解析", errs["badjson"])
        for key in ("schema2", "schema_str", "schema_bool"):
            self.assertIn("schema", errs[key])
        self.assertIn("id 不合法", errs["badid"])
        self.assertIn("目录名", errs["mismatch"])
        self.assertIn("name", errs["noname"])
        self.assertIn("backend", errs["nobackend"])
        self.assertIn("不存在", errs["missingfile"])
        self.assertIn("越界", errs["escape"])
        self.assertIn("相对路径", errs["absbackend"])
        self.assertIn("JSON 对象", errs["notdict"])

    def test_backend_in_subdirectory_is_allowed(self):
        d = self._adapter_dir("nested", self._manifest("nested", backend="bin/run.ps1"),
                              files=("bin/run.ps1",))
        adapter, err = am.load_adapter_dir(d)
        self.assertIsNone(err)
        self.assertEqual(adapter.backend, os.path.join(d, "bin", "run.ps1"))

    def test_optional_field_defaults(self):
        d = self._adapter_dir("mini", self._manifest("mini"))
        adapter, err = am.load_adapter_dir(d)
        self.assertIsNone(err)
        self.assertEqual(adapter.subtitle, "")
        self.assertEqual(adapter.description, "")
        self.assertEqual(adapter.accent, am.DEFAULT_ACCENT)
        self.assertEqual(adapter.item_noun, am.DEFAULT_ITEM_NOUN)
        self.assertEqual(adapter.order, am.DEFAULT_ORDER)

        d2 = self._adapter_dir(
            "weird", self._manifest("weird", accent="red", itemNoun="  ", order="high",
                                    subtitle=5, description=None))
        a2, err2 = am.load_adapter_dir(d2)
        self.assertIsNone(err2)
        self.assertEqual(a2.accent, am.DEFAULT_ACCENT)
        self.assertEqual(a2.item_noun, am.DEFAULT_ITEM_NOUN)
        self.assertEqual(a2.order, am.DEFAULT_ORDER)
        self.assertEqual(a2.subtitle, "")
        self.assertEqual(a2.description, "")

    def test_manifest_bom_tolerated(self):
        d = os.path.join(self.dir, "bom")
        os.makedirs(d)
        _write(os.path.join(d, "backend.ps1"), "# mock\n")
        with open(os.path.join(d, "adapter.json"), "w", encoding="utf-8-sig") as fh:
            json.dump(self._manifest("bom"), fh)
        adapter, err = am.load_adapter_dir(d)
        self.assertIsNone(err)
        self.assertEqual(adapter.id, "bom")

    # -- 路径解析 ----------------------------------------------------------
    def test_resolve_adapter_root_multiopen_root(self):
        env = {am.PROFILES_ROOT_ENV: r"D:\MultiOpenData"}
        self.assertEqual(am.resolve_adapter_root("chatgpt", env), r"D:\MultiOpenData\chatgpt")
        self.assertEqual(am.resolve_adapter_root("myapp", env), r"D:\MultiOpenData\myapp")

    def test_resolve_adapter_root_default_localappdata(self):
        env = {"LOCALAPPDATA": r"C:\Users\Tester\AppData\Local"}
        self.assertEqual(am.resolve_adapter_root("chatgpt", env),
                         os.path.join(r"C:\Users\Tester\AppData\Local", "MultiOpen", "profiles", "chatgpt"))
        self.assertEqual(am.resolve_adapter_root("myapp", env),
                         os.path.join(r"C:\Users\Tester\AppData\Local", "MultiOpen", "profiles", "myapp"))

    def test_legacy_chatgpt_root_only_for_chatgpt(self):
        env = {"LOCALAPPDATA": r"C:\Users\Tester\AppData\Local",
               am.LEGACY_CHATGPT_ROOT_ENV: r"C:\Temp\legacy-root"}
        self.assertEqual(am.resolve_adapter_root("chatgpt", env), r"C:\Temp\legacy-root")
        self.assertEqual(am.resolve_adapter_root("myapp", env),
                         os.path.join(r"C:\Users\Tester\AppData\Local", "MultiOpen", "profiles", "myapp"))

    def test_multiopen_root_beats_legacy(self):
        env = {am.PROFILES_ROOT_ENV: r"D:\NewRoot", am.LEGACY_CHATGPT_ROOT_ENV: r"C:\Temp\legacy-root"}
        self.assertEqual(am.resolve_adapter_root("chatgpt", env), r"D:\NewRoot\chatgpt")

    def test_resolve_adapter_root_rejects_empty_id(self):
        with self.assertRaises(ValueError):
            am.resolve_adapter_root("", {})
        with self.assertRaises(ValueError):
            am.resolve_adapter_root("   ", {})

    def test_adapters_dir_resolution(self):
        self.assertEqual(am.adapters_dir(env={am.ADAPTERS_DIR_ENV: r"E:\my-adapters"}, frozen=False),
                         r"E:\my-adapters")
        self.assertEqual(
            am.adapters_dir(env={}, frozen=True, executable=r"C:\Apps\多开助手.exe"),
            os.path.join(r"C:\Apps", "adapters"))
        self.assertEqual(am.adapters_dir(env={}, frozen=False, project_root=r"F:\proj"),
                         os.path.join(r"F:\proj", "adapters"))
        self.assertEqual(am.adapters_dir(env={}, frozen=False),
                         os.path.join(str(ROOT), "adapters"))

    def test_minimize_flag(self):
        self.assertFalse(am.minimize_flag({}))
        self.assertTrue(am.minimize_flag({am.MINIMIZE_ENV: "1"}))
        self.assertTrue(am.minimize_flag({am.LEGACY_MINIMIZE_ENV: "1"}))
        self.assertFalse(am.minimize_flag({am.MINIMIZE_ENV: "0"}))
        self.assertFalse(am.minimize_flag({am.MINIMIZE_ENV: "true"}))

    def test_adapters_summary(self):
        self.assertEqual(am.adapters_summary(0), "已加载 0 个应用适配器")
        self.assertEqual(am.adapters_summary(2), "已加载 2 个应用适配器")


class TestAdapterClient(unittest.TestCase):
    """BackendClient(adapter=...) 模式：-Root 用适配器专属目录，-File 用适配器 backend。"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="cpm-test-adc-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.adir = os.path.join(self.tmp, "adapters", "demo")
        os.makedirs(self.adir)
        self.backend = os.path.join(self.adir, "run.ps1")
        _write(self.backend, "# mock\n")
        self.adapter = am.Adapter(id="demo", name="演示应用", subtitle="s", description="d",
                                  backend=self.backend, accent="#123456", item_noun="角色",
                                  order=7, dir=self.adir,
                                  manifest_path=os.path.join(self.adir, "adapter.json"))

    def test_adapter_mode_root_backend_and_flags(self):
        env = {am.PROFILES_ROOT_ENV: os.path.join(self.tmp, "profiles"), am.MINIMIZE_ENV: "1"}
        c = m.BackendClient(adapter=self.adapter, env=env, pwsh="pwsh.exe")
        expected_root = os.path.join(self.tmp, "profiles", "demo")
        self.assertEqual(c.root, expected_root)
        self.assertEqual(c.backend, self.backend)
        self.assertTrue(c.root_ascii)
        cmd = c.build_command("launch", "acc-000001")
        self.assertEqual(cmd[cmd.index("-File") + 1], self.backend)
        self.assertEqual(cmd[cmd.index("-Root") + 1], expected_root)
        self.assertEqual(cmd[cmd.index("-Name") + 1], "acc-000001")
        self.assertIn("-Minimized", cmd)
        self.assertEqual(cmd[cmd.index("-VerifySeconds") + 1], "50")
        self.assertEqual(c.timeout_for("launch"), 75.0)

        env2 = {am.PROFILES_ROOT_ENV: os.path.join(self.tmp, "profiles")}
        c2 = m.BackendClient(adapter=self.adapter, env=env2, pwsh="pwsh.exe")
        self.assertNotIn("-Minimized", c2.build_command("launch", "acc-000001"))

    def test_legacy_root_maps_to_chatgpt_adapter_only(self):
        legacy_env = {am.LEGACY_CHATGPT_ROOT_ENV: os.path.join(self.tmp, "legacy-root"),
                      "LOCALAPPDATA": os.path.join(self.tmp, "local")}
        chatgpt = am.Adapter(id="chatgpt", name="ChatGPT", subtitle="", description="",
                             backend=self.backend, accent="#0F9D76", item_noun="账号",
                             order=1, dir=self.adir,
                             manifest_path=os.path.join(self.adir, "adapter.json"))
        c3 = m.BackendClient(adapter=chatgpt, env=legacy_env, pwsh="pwsh.exe")
        self.assertEqual(c3.root, os.path.join(self.tmp, "legacy-root"))
        c4 = m.BackendClient(adapter=self.adapter, env=legacy_env, pwsh="pwsh.exe")
        self.assertEqual(c4.root, os.path.join(self.tmp, "local", "MultiOpen", "profiles", "demo"))

    def test_adapter_model_scan_powerShell_integration(self):
        """适配器扫描 + BackendClient(adapter) 走真实 mock 后台：-Root 落在 <MULTIOPEN_ROOT>\\<id>。"""
        if not _powershell_available():
            self.skipTest("需要 pwsh 或 powershell.exe")
        import ui_selftest

        base = tempfile.mkdtemp(prefix="cpm-test-adapter-mock-")
        self.addCleanup(shutil.rmtree, base, True)
        if not base.isascii():
            self.skipTest("临时目录不是 ASCII 路径")
        adir = os.path.join(base, "adapters", "mockapp")
        os.makedirs(adir)
        ui_selftest.write_mock_launcher(adir)
        _write(os.path.join(adir, "adapter.json"), json.dumps({
            "schema": 1, "id": "mockapp", "name": "Mock 应用", "subtitle": "s",
            "description": "d", "backend": "mock-launcher.ps1", "accent": "#0F9D76",
            "itemNoun": "角色", "order": 10}, ensure_ascii=False))
        profiles_root = os.path.join(base, "profiles")
        os.makedirs(profiles_root)
        env = dict(os.environ)
        env.pop(am.LEGACY_CHATGPT_ROOT_ENV, None)
        env[am.ADAPTERS_DIR_ENV] = os.path.join(base, "adapters")
        env[am.PROFILES_ROOT_ENV] = profiles_root
        env[am.MINIMIZE_ENV] = "1"
        env["CHATGPT_MULTI_MOCK_MODE"] = "ok"
        env["CHATGPT_MULTI_MOCK_STATE"] = os.path.join(base, "state.json")
        env["CHATGPT_MULTI_MOCK_LOG"] = os.path.join(base, "log.jsonl")

        scan = am.scan_adapters(am.adapters_dir(env=env))
        self.assertEqual([a.id for a in scan["adapters"]], ["mockapp"])
        adapter = scan["adapters"][0]
        client = m.BackendClient(adapter=adapter, env=env)
        expected_root = os.path.join(profiles_root, "mockapp")
        self.assertEqual(client.root, expected_root)
        os.makedirs(expected_root, exist_ok=True)  # mock 的日志/状态文件写在 Root 下
        d = client.doctor()
        self.assertTrue(d["ok"])
        self.assertEqual(d["root"], expected_root)
        self.assertEqual(client.list_profiles()["profiles"], [])
        pid = "acc-abc123"
        client.prepare(pid)
        r = client.launch(pid)
        self.assertEqual(r["status"], "started")
        with open(env["CHATGPT_MULTI_MOCK_LOG"], "r", encoding="utf-8-sig") as fh:
            calls = [json.loads(line) for line in fh if line.strip()]
        launch = [c for c in calls if c["action"] == "launch"][-1]
        self.assertEqual(launch["root"], expected_root)
        self.assertEqual(launch["verifySeconds"], 50)
        self.assertTrue(launch["minimized"])
        argv = launch["argv"]
        self.assertEqual(argv[argv.index("-File") + 1], adapter.backend)
        self.assertEqual(argv[argv.index("-Root") + 1], expected_root)
        self.assertEqual(argv[-1], "-Minimized")
        self.assertEqual(client.remove(pid)["status"], "recycled")


if __name__ == "__main__":
    unittest.main(verbosity=2)
