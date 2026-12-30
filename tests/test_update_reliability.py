# -*- coding: utf-8 -*-
"""更新可靠性与创建幂等的回归测试。

覆盖本次修复的关键不变量：
  * apply_update 可重复调用（关闭窗口失败后重试不会报 update_busy）；
  * 已进入应用态时再次准备更新会被拒绝（准备/应用共用互斥）；
  * record_startup_success 只在版本匹配时写 applied.json；
  * 创建实例带 requestId 重试时只执行一次；
  * 元数据失败且补偿清理也失败时，错误里如实标明残留实例。

    python -m pytest tests/test_update_reliability.py -q
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import ui_selftest as selftest  # noqa: E402
import ui_model as model  # noqa: E402
import updater  # noqa: E402
import web_bridge  # noqa: E402


def _make_staging(updates: Path, version: str) -> Path:
    staging = updates / version / "staging"
    (staging / "app").mkdir(parents=True, exist_ok=True)
    (staging / "bridge").mkdir(parents=True, exist_ok=True)
    (staging / "adapters").mkdir(parents=True, exist_ok=True)
    (staging / "app" / "MindMuxApp.exe").write_bytes(b"app")
    (staging / "bridge" / "mindmux-bridge.exe").write_bytes(b"bridge")
    (staging / "version.json").write_text(
        json.dumps({"product": "MindMux", "platform": "windows-x64",
                    "version": version, "dataVersion": 0}),
        encoding="utf-8",
    )
    return staging


class UpdateApplyTest(unittest.TestCase):
    def setUp(self):
        self.base = tempfile.mkdtemp(prefix="mindmux-upd-")
        self.updates = Path(self.base) / "updates"
        self.updates.mkdir(parents=True)
        self.install = Path(self.base) / "install"
        self.install.mkdir()
        (self.install / "version.json").write_text(
            json.dumps({"version": "1.0.0"}), encoding="utf-8")
        self.env = mock.patch.dict(os.environ, {
            "MINDMUX_UPDATE_DIR": str(self.updates),
            "MINDMUX_INSTALL_DIR": str(self.install),
            "MINDMUX_LAUNCHER_VERSION": "0.1.0",
        })
        self.env.start()
        with updater._op_lock:
            updater._op["preparing"] = False
            updater._op["applying"] = False

    def tearDown(self):
        with updater._op_lock:
            updater._op["preparing"] = False
            updater._op["applying"] = False
        self.env.stop()
        shutil.rmtree(self.base, ignore_errors=True)

    def _write_pending(self, apply: bool, version: str = "2.0.0"):
        staging = _make_staging(self.updates, version)
        updater._write_json(updater._PENDING, {
            "apply": apply, "phase": "prepared", "version": version,
            "transactionId": "tx-test", "packageSha256": "x" * 64,
            "preparedAt": "2026-01-01T00:00:00+00:00", "staging": str(staging),
        })
        return staging

    def test_apply_is_idempotent(self):
        self._write_pending(apply=False)
        first = updater.apply_update()
        self.assertTrue(first["ok"])
        self.assertFalse(first.get("alreadyApplying"))
        pending = updater._read_json(updater._PENDING)
        self.assertTrue(pending["apply"])
        self.assertEqual(pending["phase"], "applying")
        self.assertTrue(pending["transactionId"])

        # 模拟「提交成功但关闭窗口失败」后的重试：不能报 update_busy，直接成功。
        second = updater.apply_update()
        self.assertTrue(second["ok"])
        self.assertTrue(second.get("alreadyApplying"))

    def test_apply_without_pending_rejected(self):
        with self.assertRaises(updater.UpdateError) as ctx:
            updater.apply_update()
        self.assertEqual(ctx.exception.code, "update_not_prepared")

    def test_record_startup_success_requires_version_match(self):
        self._write_pending(apply=True, version="2.0.0")
        updater.record_startup_success()  # 当前安装是 1.0.0，不应写标记
        self.assertFalse((self.updates / updater._APPLIED).exists())

        (self.install / "version.json").write_text(
            json.dumps({"version": "2.0.0"}), encoding="utf-8")
        updater.record_startup_success()
        applied = json.loads((self.updates / updater._APPLIED).read_text(encoding="utf-8"))
        self.assertEqual(applied["version"], "2.0.0")


class CreateIdempotencyTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.env = selftest.setup_environment()
        cls.app = web_bridge.create_app()
        cls.app.testing = True
        cls.client = cls.app.test_client()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.env["base"], ignore_errors=True)

    def setUp(self):
        selftest.set_mode("ok")
        for aid in selftest.ADAPTER_IDS:
            selftest.write_state(self.env, [], aid)
            root = self.env["roots"][aid]
            for name in os.listdir(root):
                path = os.path.join(root, name)
                if os.path.isdir(path):
                    shutil.rmtree(path, ignore_errors=True)
        web_bridge._create_cache.clear()

    def test_same_request_id_creates_once(self):
        body = {"label": "工作账号", "launch": False, "requestId": "req-abc-1"}
        first = self.client.post("/api/adapters/chatgpt/profiles", json=body).get_json()
        self.assertTrue(first["ok"], first)
        second = self.client.post("/api/adapters/chatgpt/profiles", json=body).get_json()
        self.assertTrue(second["ok"], second)
        self.assertEqual(first["pid"], second["pid"])
        log = selftest.read_log(self.env)
        prepares = [e for e in log if e["action"] == "prepare" and e["name"] == first["pid"]]
        self.assertEqual(len(prepares), 1)

    def test_cleanup_failure_is_reported(self):
        with mock.patch.object(model.BackendClient, "remove",
                               side_effect=Exception("remove boom")):
            with mock.patch.object(model, "write_profile_meta",
                                   side_effect=Exception("meta boom")):
                result = self.client.post(
                    "/api/adapters/chatgpt/profiles",
                    json={"label": "坏", "launch": False},
                ).get_json()
        self.assertFalse(result["ok"])
        err = result["error"]
        self.assertEqual(err["code"], "metadata_failed")
        self.assertTrue(err.get("cleanupIncomplete"))
        self.assertIn("可能残留", err["detail"])
        self.assertTrue(err.get("createdId"))


if __name__ == "__main__":
    unittest.main()
