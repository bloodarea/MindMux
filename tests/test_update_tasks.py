"""Update preparation, restart handoff, and launcher event correlation."""

import hashlib
import json
import os
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import updater  # noqa: E402


class UpdateTasksTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        env = patch.dict(os.environ, {
            "MINDMUX_UPDATE_DIR": str(self.root),
            "MINDMUX_INSTALL_DIR": str(self.root),
            "MINDMUX_LAUNCHER_VERSION": "0.1.0",
        })
        env.start()
        self.addCleanup(env.stop)

    def test_prepare_apply_and_retry_preserve_original_handoff(self):
        filename = "MindMux-2.0.0-Windows-x64.zip"
        manifest = {"product": "MindMux", "platform": "windows-x64", "version": "2.0.0"}
        updater._write_json("version.json", {"version": "1.0.0"})
        archive = self.root / filename
        with zipfile.ZipFile(archive, "w") as package:
            package.writestr("version.json", json.dumps(manifest))
            package.writestr("app/MindMuxApp.exe", b"app")
            package.writestr("bridge/mindmux-bridge.exe", b"bridge")
            package.writestr("adapters/example", b"adapter")
        digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        (self.root / "SHA256SUMS").write_text(f"{digest}  {filename}\n", encoding="utf-8")
        release = {"tag_name": "v2.0.0", "assets": [
            {"name": name, "browser_download_url": (self.root / name).as_uri()}
            for name in (filename, "SHA256SUMS")
        ]}
        with patch.object(updater, "_op", {"applying": False, "preparing": False}), \
                patch.object(updater, "_latest_release", return_value=(release, False)), \
                patch.object(updater, "progress") as progress, \
                patch.object(updater, "current_task_id", side_effect=["prepare-id", "apply-id"]):
            prepared = updater.prepare_update()
            progress.assert_any_call("正在校验更新包")
            progress.assert_any_call("正在解压更新包")
            accepted = updater.apply_update()
            self.assertEqual(accepted["transactionId"], prepared["transactionId"])
            status = updater.update_status()
            self.assertEqual(status["prepareTaskId"], "prepare-id")
            self.assertEqual(status["taskId"], "apply-id")
            updater._write_json("version.json", manifest)
            updater.record_startup_success()
            retry = updater.apply_update()
            self.assertTrue(retry["alreadyApplying"])
            self.assertEqual(retry["taskId"], "apply-id")
            applied = updater.update_status()["applied"]
            self.assertEqual(applied["taskId"], "apply-id")
            self.assertEqual(applied["transactionId"], prepared["transactionId"])

    def test_launcher_events_survive_cleanup_and_truncated_tail(self):
        event = {"taskId": "apply", "transactionId": "tx", "pid": 9, "time": 10.5,
                 "stage": "正在安装更新组件", "phase": "installing"}
        (self.root / "launcher-events.previous.jsonl").write_text(
            json.dumps(event) + "\n", encoding="utf-8")
        latest = dict(event, stage="已完成", phase="committed")
        (self.root / "launcher-events.jsonl").write_text(
            json.dumps(dict(event, taskId="other")) + "\n" + json.dumps(latest) + "\n{",
            encoding="utf-8")
        self.assertEqual(updater.launcher_events("apply"), [event, latest])
        self.assertEqual(updater.update_status()["launcher"], latest)
        self.assertEqual(updater.launcher_events(""), [])
