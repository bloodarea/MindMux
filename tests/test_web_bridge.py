# -*- coding: utf-8 -*-
"""MindMux 前端桥接服务（src/web_bridge.py）测试。

用 ui_selftest 里的 mock launcher 与临时 ASCII 数据根，经 Flask test client
走完 适配器扫描 → doctor → 列表 → 新建(并打开/仅创建) → 重命名 → 打开 →
关闭 → 删除 全流程；并验证错误映射、元数据回滚与 open-dir 的目录校验。

    python -m pytest tests/test_web_bridge.py -q
    python -m unittest tests.test_web_bridge -v
"""

from __future__ import annotations

import os
import shutil
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import ui_selftest as selftest  # noqa: E402
import ui_model as model  # noqa: E402
import web_bridge  # noqa: E402


class WebBridgeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.env = selftest.setup_environment()
        cls.app = web_bridge.create_app()
        cls.app.testing = True
        cls.client = cls.app.test_client()

    @classmethod
    def tearDownClass(cls):
        try:
            shutil.rmtree(cls.env["base"], ignore_errors=True)
        except Exception:
            pass

    def setUp(self):
        selftest.set_mode("ok")
        for aid in selftest.ADAPTER_IDS:
            selftest.write_state(self.env, [], aid)
            root = self.env["roots"][aid]
            for name in os.listdir(root):
                path = os.path.join(root, name)
                if os.path.isdir(path):
                    shutil.rmtree(path, ignore_errors=True)

    def _json(self, response):
        self.assertEqual(response.status_code, 200, response.data[:200])
        return response.get_json()

    def test_health_and_adapters(self):
        self.assertEqual(self._json(self.client.get("/api/health"))["ok"], True)
        scan = self._json(self.client.get("/api/adapters"))
        self.assertTrue(scan["ok"])
        self.assertEqual([a["id"] for a in scan["adapters"]], ["chatgpt", "mockapp"])
        self.assertEqual({e["dir"] for e in scan["errors"]}, {"broken", "escape"})
        self.assertEqual(scan["adaptersDir"], self.env["adapters_dir"])
        self.assertFalse(scan["adaptersMissing"])
        self.assertEqual(scan["adapters"][1]["itemNoun"], "角色")
        # 适配器 id 不存在 → 结构化错误
        missing = self._json(self.client.get("/api/adapters/nope/profiles"))
        self.assertFalse(missing["ok"])
        self.assertEqual(missing["error"]["code"], "adapter_not_found")

    def test_doctor(self):
        data = self._json(self.client.get("/api/adapters/chatgpt/doctor"))
        self.assertTrue(data["ok"])
        view = data["view"]
        self.assertEqual(view["state"], "ok")
        self.assertTrue(view["canOpen"])
        self.assertTrue(view["canCreate"])
        self.assertIn("ChatGPT 已安装", view["pillText"])
        # hooks 缺失只是 info 诊断，不阻断
        selftest.set_mode("hooks_missing")
        data = self._json(self.client.get("/api/adapters/chatgpt/doctor"))
        self.assertTrue(data["ok"])
        self.assertTrue(data["view"]["canOpen"])
        self.assertTrue(data["view"]["canCreate"])
        self.assertTrue(any("隔离钩子" in n["text"] and n["level"] == "info"
                            for n in data["view"]["notices"]))
        # 未安装 → 阻断，error 提示
        selftest.set_mode("not_installed")
        data = self._json(self.client.get("/api/adapters/chatgpt/doctor"))
        self.assertFalse(data["view"]["canOpen"])
        self.assertFalse(data["view"]["canCreate"])
        self.assertEqual(data["view"]["pillLevel"], "error")
        self.assertTrue(any(n["level"] == "error" for n in data["view"]["notices"]))
        # 后台失败 → ok=false，仍带可展示的 view 与 error
        selftest.set_mode("backend_fail")
        data = self._json(self.client.get("/api/adapters/chatgpt/doctor"))
        self.assertFalse(data["ok"])
        self.assertEqual(data["view"]["state"], "error")
        self.assertIn("error", data)
        self.assertTrue(data["error"]["code"])
        self.assertTrue(data["error"]["friendly"])

    def test_full_profile_lifecycle(self):
        # 空列表
        listing = self._json(self.client.get("/api/adapters/chatgpt/profiles"))
        self.assertTrue(listing["ok"])
        self.assertEqual(listing["profiles"], [])
        self.assertEqual(listing["summary"], "0 个实例 · 0 个运行中")
        self.assertIn("defaultInstance", listing)
        self.assertEqual(listing["defaultInstance"]["running"], False)

        # 新建并打开
        created = self._json(self.client.post(
            "/api/adapters/chatgpt/profiles",
            json={"label": "工作账号", "launch": True},
        ))
        self.assertTrue(created["ok"], created)
        pid = created["pid"]
        self.assertTrue(model.is_valid_profile_id(pid))
        self.assertEqual(created["label"], "工作账号")
        self.assertTrue(created["launch"]["ok"])
        self.assertEqual(created["launch"]["status"], "started")
        log = selftest.read_log(self.env)
        prepares = [e for e in log if e["action"] == "prepare" and e["name"] == pid]
        launches = [e for e in log if e["action"] == "launch" and e["name"] == pid]
        self.assertEqual(len(prepares), 1)
        self.assertEqual(len(launches), 1)
        self.assertEqual(launches[0]["verifySeconds"], model.LAUNCH_VERIFY_SECONDS)
        self.assertTrue(launches[0]["minimized"])

        # 列表出现且运行中，meta 带上 label / created
        listing = self._json(self.client.get("/api/adapters/chatgpt/profiles"))
        self.assertTrue(listing["ok"])
        self.assertEqual(len(listing["profiles"]), 1)
        item = listing["profiles"][0]
        self.assertEqual(item["name"], pid)
        self.assertTrue(item["running"])
        self.assertEqual(listing["metas"][pid]["label"], "工作账号")
        self.assertTrue(listing["metas"][pid].get("created"))
        self.assertEqual(listing["summary"], "1 个实例 · 1 个运行中")
        self.assertEqual(listing["defaultInstance"]["running"], False)

        # 重命名
        renamed = self._json(self.client.patch(
            "/api/adapters/chatgpt/profiles/%s" % pid,
            json={"label": "  改名账号  "},
        ))
        self.assertTrue(renamed["ok"], renamed)
        self.assertEqual(renamed["meta"]["label"], "改名账号")
        self.assertEqual(renamed["meta"]["created"], listing["metas"][pid]["created"])
        # 重命名不动目录
        self.assertTrue(os.path.isdir(os.path.join(self.env["roots"]["chatgpt"], pid)))

        # 打开已运行实例 → already-running
        opened = self._json(self.client.post(
            "/api/adapters/chatgpt/profiles/%s/open" % pid))
        self.assertTrue(opened["ok"])
        self.assertEqual(opened["status"], "already-running")

        # 关闭
        stopped = self._json(self.client.post(
            "/api/adapters/chatgpt/profiles/%s/stop" % pid))
        self.assertTrue(stopped["ok"])
        self.assertEqual(stopped["status"], "stopped")
        self.assertTrue(stopped["stopped"])

        # 删除 → 目录与元数据都清掉
        removed = self._json(self.client.delete(
            "/api/adapters/chatgpt/profiles/%s" % pid))
        self.assertTrue(removed["ok"], removed)
        self.assertFalse(os.path.exists(os.path.join(self.env["roots"]["chatgpt"], pid)))
        listing = self._json(self.client.get("/api/adapters/chatgpt/profiles"))
        self.assertEqual(listing["profiles"], [])

    def test_open_default_instance(self):
        """系统默认实例只通过 AUMID 打开/唤起，不进入隔离目录管理。"""
        result = self._json(self.client.post("/api/adapters/chatgpt/default/open"))
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["status"], "launched")
        log = selftest.read_log(self.env)
        self.assertTrue(any(e["action"] == "default" for e in log))
        # 不存在的适配器 → 结构化错误
        missing = self._json(self.client.post("/api/adapters/nope/default/open"))
        self.assertFalse(missing["ok"])
        self.assertEqual(missing["error"]["code"], "adapter_not_found")

    def test_create_only_and_errors(self):
        created = self._json(self.client.post(
            "/api/adapters/chatgpt/profiles",
            json={"label": "备用账号", "launch": False},
        ))
        self.assertTrue(created["ok"], created)
        self.assertIsNone(created["launch"])
        listing = self._json(self.client.get("/api/adapters/chatgpt/profiles"))
        self.assertFalse(listing["profiles"][0]["running"])

        # 名称为空 / 过长 → invalid_name，且不创建目录
        for bad in ("   ", "x" * (model.LABEL_MAX_LEN + 1)):
            data = self._json(self.client.post(
                "/api/adapters/chatgpt/profiles", json={"label": bad, "launch": False}))
            self.assertFalse(data["ok"])
            self.assertEqual(data["error"]["code"], "invalid_name")
            self.assertTrue(data["error"]["friendly"])
        leftovers = [n for n in os.listdir(self.env["roots"]["chatgpt"])
                     if n.startswith("acc-")]
        self.assertEqual(len(leftovers), 1)

        # 重命名成非法名称
        pid = created["pid"]
        bad_rename = self._json(self.client.patch(
            "/api/adapters/chatgpt/profiles/%s" % pid, json={"label": " "}))
        self.assertFalse(bad_rename["ok"])
        self.assertEqual(bad_rename["error"]["code"], "invalid_name")
        # 非法 pid
        bad_pid = self._json(self.client.post(
            "/api/adapters/chatgpt/profiles/..%2fescape/open"))
        self.assertFalse(bad_pid["ok"])

    def test_launch_failure_keeps_created_profile(self):
        selftest.set_mode("launch_isolated_fail")
        created = self._json(self.client.post(
            "/api/adapters/chatgpt/profiles",
            json={"label": "失败账号", "launch": True},
        ))
        self.assertTrue(created["ok"])
        self.assertFalse(created["launch"]["ok"])
        self.assertEqual(created["launch"]["error"]["code"], "profile_data_not_isolated")
        self.assertIn("未检测到独立数据写入", created["launch"]["error"]["friendly"])
        self.assertTrue(os.path.isdir(
            os.path.join(self.env["roots"]["chatgpt"], created["pid"])))

    def test_metadata_failure_rolls_back(self):
        original = model.write_profile_meta

        def failing_write(*_args, **_kwargs):
            raise OSError("mock 写入失败")

        model.write_profile_meta = failing_write
        try:
            data = self._json(self.client.post(
                "/api/adapters/chatgpt/profiles",
                json={"label": "回滚测试", "launch": False},
            ))
        finally:
            model.write_profile_meta = original
        self.assertFalse(data["ok"])
        self.assertEqual(data["error"]["code"], "metadata_failed")
        self.assertIn("写入实例元数据失败", data["error"]["friendly"])
        leftovers = [n for n in os.listdir(self.env["roots"]["chatgpt"])
                     if n.startswith("acc-")]
        self.assertEqual(leftovers, [])
        state = selftest.read_log(self.env)
        self.assertTrue(any(e["action"] == "prepare" for e in state))

    def test_open_dir_validation(self):
        created = self._json(self.client.post(
            "/api/adapters/chatgpt/profiles",
            json={"label": "目录账号", "launch": False},
        ))
        self.assertTrue(created["ok"])
        pid = created["pid"]
        calls = []
        original = getattr(os, "startfile", None)
        os.startfile = lambda path: calls.append(path)  # type: ignore[attr-defined]
        try:
            ok = self._json(self.client.post(
                "/api/open-dir", json={"kind": "profile", "adapterId": "chatgpt", "pid": pid}))
            self.assertTrue(ok["ok"])
            self.assertEqual(calls[-1], os.path.join(self.env["roots"]["chatgpt"], pid))
            adapters = self._json(self.client.post(
                "/api/open-dir", json={"kind": "adapters"}))
            self.assertTrue(adapters["ok"])
            self.assertEqual(calls[-1], self.env["adapters_dir"])
            # 非法目录类型 / 不存在实例 → 结构化错误，不调用 startfile
            before = len(calls)
            unknown = self._json(self.client.post("/api/open-dir", json={"kind": "nope"}))
            self.assertFalse(unknown["ok"])
            missing = self._json(self.client.post(
                "/api/open-dir",
                json={"kind": "profile", "adapterId": "chatgpt", "pid": "acc-000000"}))
            self.assertFalse(missing["ok"])
            self.assertEqual(len(calls), before)
        finally:
            if original is None:
                del os.startfile  # type: ignore[attr-defined]
            else:
                os.startfile = original  # type: ignore[attr-defined]


if __name__ == "__main__":
    unittest.main(verbosity=2)
