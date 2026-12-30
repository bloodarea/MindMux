"""Bridge task journal invariants, including real process termination."""

import multiprocessing as mp
import os
import sqlite3
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import task_store as tasks  # noqa: E402


def _owner(path, started, stop):
    def work():
        tasks.progress("测试中")
        started.set()
        stop.wait(15)
        return {"ok": True}

    tasks.TaskStore(path).submit("same", "create", "arg", work)
    stop.wait(15)


def _finish(store, task_id):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        task = store.get(task_id)
        if "result" in task:
            return task
        time.sleep(.01)
    raise AssertionError("task did not finish")


def test_cross_process_exit_and_replay(tmp_path):
    path = tmp_path / "tasks.db"
    ctx = mp.get_context("spawn")
    started, stop = ctx.Event(), ctx.Event()
    process = ctx.Process(target=_owner, args=(path, started, stop))
    process.start()
    try:
        assert started.wait(10)
        other = tasks.TaskStore(path)
        replay = other.submit("same", "create", "arg", lambda: {"ok": True})
        assert replay["ownerPid"] == process.pid
        assert replay["state"] == "running" and replay["stage"] == "测试中"
    finally:
        process.terminate()
        process.join(5)
    failed = other.submit("same", "create", "arg", lambda: {"ok": True})
    assert failed["taskId"] == replay["taskId"]
    assert failed["state"] == "failed"
    assert failed["result"]["error"]["code"] == "task_interrupted"
    events = other.events(failed["taskId"])
    assert [entry["pid"] for entry in events] == [process.pid] * 3 + [os.getpid()]


def test_parallel_deduplication_and_history(tmp_path):
    store = tasks.TaskStore(tmp_path / "tasks.db")
    calls = []

    def work():
        calls.append(tasks.current_task_id())
        tasks.progress("检查环境", pid=123, source="adapter")
        return {"ok": True, "pid": "test"}

    with ThreadPoolExecutor(max_workers=8) as pool:
        replies = list(pool.map(lambda _: store.submit("id", "create", "a", work), range(20)))
    task_id = replies[0]["taskId"]
    assert all(r["taskId"] == task_id for r in replies)
    assert _finish(store, task_id)["result"] == {"ok": True, "pid": "test"}
    assert calls == [task_id]
    assert tasks.current_task_id() is None
    assert "result" not in store.recent()[0]
    assert [r["state"] for r in store.events(task_id)] == ["queued", "running", "running", "succeeded"]
    assert store.events(task_id)[2]["source"] == "adapter"
    assert store.events(task_id)[2]["pid"] == 123
    for op, arg in [("open", "a"), ("create", "b")]:
        assert store.submit("id", op, arg, work)["error"]["code"] == "request_id_conflict"


def test_failure_and_expiry(tmp_path):
    path = tmp_path / "tasks.db"
    store = tasks.TaskStore(path)
    original = {"ok": False, "error": {"code": "blocked"}}
    first = store.submit("a", "launch", "x", lambda: original)
    assert _finish(store, first["taskId"])["result"] == original
    second = store.submit("b", "launch", "y", lambda: 1 / 0)
    assert _finish(store, second["taskId"])["result"]["error"]["code"] == "task_failed"
    db = sqlite3.connect(path)
    try:
        db.execute("UPDATE tasks SET updatedAt=0 WHERE requestId='a'")
        db.commit()
    finally:
        db.close()
    reopened = tasks.TaskStore(path)
    assert reopened.get(first["taskId"]) is None
    assert not reopened.events(first["taskId"])
    assert reopened.get(second["taskId"])["state"] == "failed"


def test_bounded_admission_and_pid_reuse(tmp_path):
    store = tasks.TaskStore(tmp_path / "tasks.db")
    with patch.object(tasks, "_slots", threading.BoundedSemaphore(0)):
        assert store.submit("full", "prepare", "", None)["error"]["code"] == "task_queue_full"
        assert not store.recent()
    owner = {"ownerPid": 1, "birth": "old"}
    with patch.object(tasks, "_identity", return_value=None):
        assert not tasks._abandoned(owner)
    with patch.object(tasks, "_identity", return_value="new"):
        assert tasks._abandoned(owner)


def test_progress_is_best_effort(tmp_path):
    store = tasks.TaskStore(tmp_path / "new" / "tasks.db")

    def work():
        with patch.object(store, "_transition", side_effect=sqlite3.OperationalError("locked")):
            tasks.progress("检查环境")
        return {"ok": True}

    task = store.submit("id", "doctor", "a", work)
    assert _finish(store, task["taskId"])["state"] == "succeeded"


def test_retry_terminal_commit_without_repeating_work(tmp_path):
    store = tasks.TaskStore(tmp_path / "tasks.db")
    transition = store._transition
    attempts, calls = [], []

    def flaky(task_id, state, *args):
        if state == "succeeded":
            attempts.append(task_id)
            if len(attempts) < 3:
                raise sqlite3.OperationalError("database is locked")
        return transition(task_id, state, *args)

    def work():
        calls.append(tasks.current_task_id())
        return {"ok": True, "pid": 42}

    with patch.object(store, "_transition", side_effect=flaky):
        task = store.submit("id", "open", "a", work)
        assert _finish(store, task["taskId"])["result"] == {"ok": True, "pid": 42}
    assert calls == [task["taskId"]]
    assert attempts == calls * 3
    assert len(store.events(task["taskId"])) == 3


def test_refresh_history_priority_and_short_retention(tmp_path):
    path = tmp_path / "tasks.db"
    store = tasks.TaskStore(path)
    for key, op, ok in [("a", "open", True), ("b", "profiles", False), ("c", "profiles", True)]:
        task = store.submit(key, op, "", lambda: {"ok": ok})
        _finish(store, task["taskId"])
    assert [r["operation"] for r in store.recent()] == ["profiles", "open", "profiles"]
    db = sqlite3.connect(path)
    try:
        db.execute("UPDATE tasks SET updatedAt=updatedAt-601")
        db.commit()
    finally:
        db.close()
    assert [r["operation"] for r in tasks.TaskStore(path).recent()] == ["profiles", "open"]
