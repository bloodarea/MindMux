"""Shared task journal. Only the submitting bridge owns the in-memory work.

Never replay abandoned requests: the owner may have committed external effects
before dying. The request key, result and events expire together after 7 days
(10 minutes for successful profile refreshes).
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path


_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="bridge-task")
_slots = threading.BoundedSemaphore(32)  # running + waiting, across stores in this process
_current = threading.local()
_retention = 7 * 86400


def current_task_id() -> str | None:
    return getattr(_current, "task_id", None)


def progress(stage: str, *, pid=None, source="bridge") -> None:
    task_id = current_task_id()
    if task_id:
        try:
            _current.store._transition(task_id, "running", stage, pid=pid, source=source)
        except (sqlite3.Error, OSError, OverflowError):
            # A transient journal failure must not interrupt an adapter operation.
            pass


def _error(code, message):
    return {"ok": False, "error": {"code": code, "message": message,
                                   "friendly": message, "detail": ""}}


def _identity(pid: int) -> str | None:
    """Return birth stamp, '' for known dead, or None for inconclusive.

    Never infer death from elapsed time, even for a long, silent subprocess.
    """
    if os.name == "nt":
        import ctypes as c
        from ctypes import wintypes as w

        kernel = c.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.argtypes = (w.DWORD, w.BOOL, w.DWORD)
        kernel.OpenProcess.restype = w.HANDLE
        handle = kernel.OpenProcess(0x101000, False, pid)  # SYNCHRONIZE | QUERY_LIMITED_INFORMATION
        if not handle:
            return "" if c.get_last_error() == 87 else None  # invalid PID / access denied
        handle = w.HANDLE(handle)
        try:
            if kernel.WaitForSingleObject(handle, 0) == 0:
                return ""
            created, exited, system, user = (w.FILETIME() for _ in range(4))
            if not kernel.GetProcessTimes(handle, c.byref(created), c.byref(exited),
                                          c.byref(system), c.byref(user)):
                return None
            return str((created.dwHighDateTime << 32) | created.dwLowDateTime)
        finally:
            kernel.CloseHandle(handle)

    try:
        os.kill(pid, 0)
        if Path("/proc/self/stat").exists():
            # Linux stat fields 3 (state) and 22 (starttime), after '(comm)'.
            fields = Path(f"/proc/{pid}/stat").read_bytes().rsplit(b")", 1)[1].split()
            return "" if fields[0] == b"Z" else fields[19].decode("ascii")
    except ProcessLookupError:
        return ""
    except (OSError, IndexError, ValueError):
        pass
    return None


def _abandoned(row):
    stamp = _identity(row["ownerPid"])
    return stamp == "" or bool(stamp and row["birth"] and stamp != row["birth"])


_summary = "taskId,operation,state,stage,createdAt,updatedAt,ownerPid"


def _payload(row):
    data = {key: row[key] for key in _summary.split(",")}
    data["ok"] = True
    if "result" in row.keys() and row["result"]:
        data["result"] = json.loads(row["result"])
    return data


class TaskStore:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS tasks (
                    taskId TEXT PRIMARY KEY, requestId TEXT NOT NULL UNIQUE,
                    operation TEXT NOT NULL, fingerprint TEXT NOT NULL,
                    state TEXT NOT NULL, stage TEXT NOT NULL,
                    createdAt REAL NOT NULL, updatedAt REAL NOT NULL,
                    ownerPid INTEGER NOT NULL, birth TEXT, result TEXT
                );
                CREATE INDEX IF NOT EXISTS task_time ON tasks(updatedAt);
                CREATE INDEX IF NOT EXISTS tasks_active ON tasks(ownerPid) WHERE result IS NULL;
                CREATE INDEX IF NOT EXISTS tasks_refresh ON tasks(updatedAt)
                    WHERE operation='profiles' AND state='succeeded';
                CREATE TABLE IF NOT EXISTS task_events (
                    taskId TEXT NOT NULL REFERENCES tasks(taskId) ON DELETE CASCADE,
                    time REAL NOT NULL, pid INTEGER NOT NULL,
                    state TEXT NOT NULL, stage TEXT NOT NULL, source TEXT NOT NULL DEFAULT 'bridge'
                );
                CREATE INDEX IF NOT EXISTS event_task ON task_events(taskId);
            """)
        self._recover()
        with self._db(write=True) as db:
            self._expire(db)

    @contextmanager
    def _db(self, write=False):
        # Each thread opens its own short-lived connection. Work never runs
        # inside a transaction or holds a SQLite lock while waiting on I/O.
        db = sqlite3.connect(self.path, timeout=5)
        try:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            with db:
                if write:
                    db.execute("BEGIN IMMEDIATE")
                yield db
        finally:
            db.close()

    @staticmethod
    def _expire(db):
        db.execute("DELETE FROM tasks WHERE updatedAt < ? AND state IN ('succeeded','failed')",
                   (time.time() - _retention,))
        db.execute("DELETE FROM tasks WHERE operation='profiles' AND state='succeeded' AND updatedAt < ?",
                   (time.time() - 600,))

    def submit(self, request_id, operation, fingerprint, work):
        reserved = False
        try:
            with self._db(write=True) as db:
                self._expire(db)
                existing = db.execute("SELECT * FROM tasks WHERE requestId=?", (request_id,)).fetchone()
                if existing:
                    if existing["operation"] != operation or existing["fingerprint"] != fingerprint:
                        return _error("request_id_conflict", "该请求标识已用于其他操作或参数。")
                else:
                    reserved = _slots.acquire(blocking=False)
                    if not reserved:
                        return _error("task_queue_full", "后台任务队列已满，请稍后重试。")
                    task_id = uuid.uuid4().hex
                    now, pid = time.time(), os.getpid()
                    db.execute("INSERT INTO tasks VALUES (?,?,?,?,'queued','等待执行',?,?,?,?,NULL)",
                               (task_id, request_id, operation, fingerprint, now, now, pid, _identity(pid)))
                    db.execute("INSERT INTO task_events VALUES (?,?,?,'queued','等待执行','bridge')",
                               (task_id, now, pid))
                    queued = db.execute("SELECT * FROM tasks WHERE taskId=?", (task_id,)).fetchone()
            if existing:
                return self.get(existing["taskId"])
            try:
                _pool.submit(self._run, task_id, work)
            except RuntimeError:
                reserved = False
                self._finish(task_id, "failed", "调度失败", _error("task_failed", "无法启动后台任务。"))
                return self.get(task_id)
            reserved = False  # released by worker
            return _payload(queued)
        finally:
            if reserved:
                _slots.release()

    def _transition(self, task_id, state, stage, result=None, *, pid=None, source="bridge"):
        encoded = json.dumps(result, allow_nan=False) if result is not None else None
        with self._db(write=True) as db:
            now = time.time()
            changed = db.execute("""UPDATE tasks SET state=?, stage=?, updatedAt=?, result=?
                                    WHERE taskId=? AND state IN ('queued','running')""",
                                 (state, stage, now, encoded, task_id)).rowcount
            if changed:
                db.execute("INSERT INTO task_events VALUES (?,?,?,?,?,?)",
                           (task_id, now, pid if pid is not None else os.getpid(), state, stage, source))
            return bool(changed)

    def _run(self, task_id, work):
        _current.task_id, _current.store = task_id, self
        try:
            if not self._transition(task_id, "running", "执行中"):
                _slots.release()
                return
            result = work()
            state, stage = ("succeeded", "执行完成") if result["ok"] else ("failed", "执行失败")
        except BaseException:  # SystemExit from a worker must also leave a terminal task
            state, stage = "failed", "执行异常"
            result = _error("task_failed", "后台执行异常，请核对操作结果。")
        finally:
            del _current.task_id, _current.store
        self._finish(task_id, state, stage, result)

    def _finish(self, task_id, state, stage, result):
        try:
            self._transition(task_id, state, stage, result)
        except (ValueError, TypeError, RecursionError):
            self._finish(task_id, "failed", "结果编码失败", _error("task_failed", "无法保存结果，请核对操作结果。"))
            return
        except (sqlite3.Error, OSError):
            # Retry only the journal write. Keep this admission slot until it
            # succeeds so even a prolonged outage cannot grow an unbounded queue.
            # Daemon threads don't keep a closing bridge alive.
            threading.Thread(target=self._retry_finish, args=(task_id, state, stage, result),
                             name="bridge-task-journal", daemon=True).start()
            return
        _slots.release()

    def _retry_finish(self, *args):
        delay = .1
        while True:
            time.sleep(delay)
            try:
                self._transition(*args)
            except (sqlite3.Error, OSError):
                delay = min(5, delay * 2)
            else:
                _slots.release()
                return

    def _recover(self):
        with self._db() as db:
            active = db.execute("SELECT taskId,ownerPid,birth FROM tasks WHERE result IS NULL").fetchall()
        for row in active:
            self._check_owner(row)

    def _check_owner(self, row):
        if _abandoned(row):
            self._transition(row["taskId"], "failed", "进程已退出",
                             _error("task_interrupted", "后台进程已退出，请核对操作结果。任务不会自动重试。"))
            return True
        return False

    def get(self, task_id):
        with self._db() as db:
            row = db.execute("SELECT * FROM tasks WHERE taskId=?", (task_id,)).fetchone()
        if row and row["result"] is None and self._check_owner(row):
            return self.get(task_id)
        return _payload(row) if row else None

    def recent(self, limit=100):
        self._recover()
        with self._db() as db:
            rows = db.execute(f"""SELECT {_summary} FROM tasks ORDER BY
                                  CASE WHEN result IS NULL THEN 0
                                       WHEN operation='profiles' AND state='succeeded' THEN 2
                                       ELSE 1 END, updatedAt DESC, rowid DESC LIMIT ?""", (limit,))
            return [_payload(row) for row in rows]

    def events(self, task_id):
        self.get(task_id)  # record owner exit even when only logs are being read
        with self._db() as db:
            return [dict(row) for row in db.execute(
                "SELECT * FROM task_events WHERE taskId=? ORDER BY rowid", (task_id,))]
