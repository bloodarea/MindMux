# -*- coding: utf-8 -*-
"""MindMux 应用内自助升级（桥接服务侧，参考 TermDeck update_api / update_prepare）。

流程：
  check  -> 仅用户触发，查询 GitHub Releases（默认 bloodarea/MindMux），选语义版本最高的非草稿条目
  prepare-> 下载 MindMux-<version>-Windows-x64.zip + SHA256SUMS -> 校验 SHA256 -> 安全解压 ->
            校验包内 version.json（product / platform / version / dataVersion / minLauncherVersion）-> 写 pending.json
  apply  -> 确认 pending 仍完整，标记 apply=true；界面关闭后由 MindMux.exe 启动器完成替换/校验/回滚

本模块绝不替换正在运行的文件；替换、备份、回滚是启动器（launcher/）的职责。
用户数据目录 %LOCALAPPDATA%\\MindMux\\profiles 不在更新范围内。
"""
from __future__ import annotations

import hashlib
import contextlib
import json
import os
import stat
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from task_store import current_task_id, progress
from version import DATA_VERSION, PLATFORM, PRODUCT, UPDATE_FEED, VERSION

CHECK_TIMEOUT = 8.0
CHECK_TTL = 60.0
FEED_LIMIT = 1 << 20
CHECKSUMS_LIMIT = 64 * 1024
ZIP_LIMIT = 200 * 1024 * 1024
MANIFEST_LIMIT = 64 * 1024
MAX_ENTRIES = 20000
MAX_TOTAL_BYTES = 512 * 1024 * 1024
MAX_FILE_BYTES = 256 * 1024 * 1024
LAST_ERROR_LIMIT = 64 * 1024

_PENDING = "pending.json"
_APPLIED = "applied.json"
_LAST_ERROR = "last-error.json"
_CHECKSUMS = "SHA256SUMS"


class UpdateError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = str(code or "update_failed")
        self.message = str(message or "更新失败")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def install_root() -> Path:
    override = os.environ.get("MINDMUX_INSTALL_DIR", "").strip()
    if override:
        return Path(override)
    if getattr(sys, "frozen", False):
        exe = Path(sys.executable).resolve()
        parent = exe.parent
        if parent.name.lower() == "bridge":
            return parent.parent
        return parent
    return Path(__file__).resolve().parent.parent


def updates_dir() -> Path:
    override = os.environ.get("MINDMUX_UPDATE_DIR", "").strip()
    if override:
        return Path(override)
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("USERPROFILE") or str(Path.home())
    return Path(base) / "MindMux" / "updates"


def current_version() -> str:
    manifest = install_root() / "version.json"
    try:
        data = json.loads(manifest.read_text(encoding="utf-8"))
        version = str(data.get("version") or "").strip()
        if version:
            return version
    except (OSError, ValueError):
        pass
    version_file = Path(__file__).resolve().parent.parent / "VERSION"
    try:
        text = version_file.read_text(encoding="utf-8").strip()
        if text:
            return text
    except OSError:
        pass
    return VERSION


def feed_url() -> str:
    return os.environ.get("MINDMUX_UPDATE_FEED", "").strip() or UPDATE_FEED


def channel_of(version: str) -> str:
    return "prerelease" if "-" in version else "stable"


# ---------------------------------------------------------------------------
# SemVer 解析 / 比较（与 SEMANTIC.md、launcher 的 minLauncherVersion 校验一致）
# ---------------------------------------------------------------------------

def parse_version(raw):
    text = str(raw or "").strip()
    text = text[1:] if text[:1] in ("v", "V") else text
    if not text:
        return None
    core, _, rest = text.partition("+")
    pre = ""
    if "-" in core:
        core, _, pre = core.partition("-")
    numbers = []
    for part in core.split("."):
        if not part.isdigit() or (len(part) > 1 and part.startswith("0")):
            return None
        numbers.append(int(part))
    if len(numbers) != 3:
        return None
    pre_parts = [p for p in pre.split(".") if p] if pre else []
    if pre and not pre_parts:
        return None
    return numbers, pre_parts


def compare_versions(left, right) -> int:
    a, b = parse_version(left), parse_version(right)
    if a is None or b is None:
        la, lb = str(left).lstrip("vV"), str(right).lstrip("vV")
        return (la > lb) - (la < lb)
    for i in range(3):
        if a[0][i] != b[0][i]:
            return -1 if a[0][i] < b[0][i] else 1
    ap, bp = a[1], b[1]
    if not ap and not bp:
        return 0
    if not ap:
        return 1
    if not bp:
        return -1
    for i in range(max(len(ap), len(bp))):
        if i >= len(ap):
            return -1
        if i >= len(bp):
            return 1
        x, y = ap[i], bp[i]
        if x == y:
            continue
        if x.isdigit() and y.isdigit():
            return -1 if int(x) < int(y) else 1
        if x.isdigit():
            return -1
        if y.isdigit():
            return 1
        return -1 if x < y else 1
    return 0


# ---------------------------------------------------------------------------
# 发布源（只读 GitHub Releases / 本地 HTTP 调试源；只由后端选择地址）
# ---------------------------------------------------------------------------

_cache_lock = threading.Lock()
_cache = {"feed": "", "at": 0.0, "latest": None}


def _http(url: str, timeout: float, limit: int) -> bytes:
    req = urllib.request.Request(
        url, headers={"Accept": "application/vnd.github+json, application/json",
                      "User-Agent": "MindMux/" + current_version()})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = resp.read(limit + 1)
    if len(data) > limit:
        raise ValueError("响应过大")
    return data


def _fetch_releases():
    feed = feed_url()
    try:
        raw = _http(feed, CHECK_TIMEOUT, FEED_LIMIT)
        releases = json.loads(raw.decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise UpdateError("update_check_failed", "更新源返回 HTTP %d，请稍后重试" % exc.code)
    except Exception:
        raise UpdateError("update_check_failed", "无法连接更新源，请检查网络后重试")
    if not isinstance(releases, list):
        raise UpdateError("update_check_failed", "更新源返回了无法解析的内容")
    return releases


def _pick_latest(releases):
    latest = None
    for item in releases:
        if not isinstance(item, dict) or item.get("draft"):
            continue
        tag = str(item.get("tag_name") or "").strip()
        if parse_version(tag) is None:
            continue
        if latest is None or compare_versions(tag, latest.get("tag_name") or "") > 0:
            latest = item
    if latest is None:
        raise UpdateError("update_check_failed", "更新源里没有可用的发布版本")
    return latest


def _latest_release(force: bool):
    feed = feed_url()
    with _cache_lock:
        now = time.time()
        if (not force and _cache["latest"] is not None and _cache["feed"] == feed
                and now - _cache["at"] < CHECK_TTL):
            return _cache["latest"], True
        latest = _pick_latest(_fetch_releases())
        _cache.update({"feed": feed, "at": now, "latest": latest})
        return latest, False


def check_update(force: bool = False) -> dict:
    progress("正在检查可用更新")
    latest, cached = _latest_release(force)
    current = current_version()
    tag = str(latest.get("tag_name") or "").strip()
    latest_version = tag[1:] if tag[:1] in ("v", "V") else tag
    return {
        "ok": True,
        "currentVersion": current,
        "latestVersion": latest_version,
        "updateAvailable": compare_versions(tag, current) > 0,
        "prerelease": bool(latest.get("prerelease")),
        "releaseName": latest.get("name") or "",
        "releaseUrl": latest.get("html_url") or "",
        "publishedAt": latest.get("published_at") or "",
        "checkedAt": _now(),
        "cached": cached,
    }


def version_info() -> dict:
    current = current_version()
    return {"version": current, "product": PRODUCT, "platform": PLATFORM,
            "channel": channel_of(current)}


# ---------------------------------------------------------------------------
# pending / status / 启动成功标记
# ---------------------------------------------------------------------------

def _read_json(name: str):
    try:
        return json.loads((updates_dir() / name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _write_json(name: str, data) -> None:
    target = updates_dir() / name
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, target)


def _launcher_log(name: str, limit: int):
    """只读有界尾部。启动器异常退出时，忽略不完整的事件。"""
    try:
        with (updates_dir() / name).open("rb") as stream:
            size = stream.seek(0, os.SEEK_END)
            stream.seek(max(0, size - limit))
            lines = stream.read(limit).splitlines()
    except OSError:
        return
    for line in lines:
        try:
            event = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if (isinstance(event, dict) and isinstance(event.get("stage"), str)
                and isinstance(event.get("pid"), int) and isinstance(event.get("time"), (int, float))
                and 0 <= event["time"] < 1e12):
            allowed = ("taskId", "transactionId", "version", "stage", "phase", "state", "source")
            yield {"pid": event["pid"], "time": event["time"],
                   **{key: event[key] for key in allowed if isinstance(event.get(key), str)}}


def launcher_events(task_id: str) -> list[dict]:
    if not task_id:
        return []
    return [event for name in ("launcher-events.previous.jsonl", "launcher-events.jsonl")
            for event in _launcher_log(name, 512 * 1024) if event.get("taskId") == task_id][-64:]


def update_status() -> dict:
    pending = _read_json(_PENDING)
    state = "idle"
    version = ""
    prepared_at = ""
    if isinstance(pending, dict):
        state = "applying" if pending.get("apply") else "ready"
        version = str(pending.get("version") or "")
        prepared_at = str(pending.get("preparedAt") or "")
    last_error = _read_json(_LAST_ERROR)
    if isinstance(last_error, dict):
        last_error = {
            "taskId": str(last_error.get("taskId") or ""),
            "transactionId": str(last_error.get("transactionId") or ""),
            "stage": str(last_error.get("stage") or ""),
            "reason": str(last_error.get("reason") or "")[:500],
            "error": str(last_error.get("error") or "")[:500],
            "time": str(last_error.get("time") or ""),
        }
    else:
        last_error = None
    applied = _read_json(_APPLIED)
    recent = list(_launcher_log("launcher-events.jsonl", 16 * 1024))
    return {
        "ok": True,
        **version_info(),
        "state": state,
        "version": version,
        "phase": str(pending.get("phase") or "") if isinstance(pending, dict) else "",
        "transactionId": str(pending.get("transactionId") or "") if isinstance(pending, dict) else "",
        "taskId": str(pending.get("taskId") or "") if isinstance(pending, dict) else "",
        "prepareTaskId": str(pending.get("prepareTaskId") or "") if isinstance(pending, dict) else "",
        "launcher": recent[-1] if recent else None,
        "preparedAt": prepared_at,
        "launcherVersion": os.environ.get("MINDMUX_LAUNCHER_VERSION", ""),
        "lastError": last_error,
        "applied": applied if isinstance(applied, dict) else None,
    }


def record_startup_success() -> None:
    """桥接服务启动时：若处于 applying 且当前版本等于 pending.version，写 applied.json 供启动器核对。"""
    pending = _read_json(_PENDING)
    if not isinstance(pending, dict) or not pending.get("apply"):
        return
    current = current_version()
    if current != str(pending.get("version") or ""):
        return
    try:
        _write_json(_APPLIED, {"version": current, "at": _now(),
                               "transactionId": str(pending.get("transactionId") or ""),
                               "taskId": str(pending.get("taskId") or ""),
                               "packageSha256": str(pending.get("packageSha256") or "")})
    except OSError:
        pass


def _read_limited(path: Path, limit: int) -> bytes:
    data = path.read_bytes()
    if len(data) > limit:
        raise UpdateError("update_prepare_failed", "校验文件过大，已拒绝")
    return data


def _checksum_for(text: str, filename: str):
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        parts = line.split(None, 1)
        if len(parts) == 2 and parts[1].strip().lstrip("*") == filename:
            return parts[0].strip().lower()
    return None


def safe_extract(zip_path: Path, dest: Path) -> None:
    dest = dest.resolve()
    with zipfile.ZipFile(zip_path) as zf:
        infos = zf.infolist()
        if len(infos) > MAX_ENTRIES:
            raise UpdateError("update_package_unsafe", "更新包条目过多，已拒绝解压")
        total = 0
        for info in infos:
            name = info.filename
            if ("\x00" in name or "\\" in name or name.startswith("/")
                    or (len(name) > 1 and name[1] == ":") or any(p == ".." for p in name.split("/"))):
                raise UpdateError("update_package_unsafe", "更新包结构不安全，已拒绝解压")
            mode = (info.external_attr >> 16) & 0xFFFF
            if stat.S_ISLNK(mode):
                raise UpdateError("update_package_unsafe", "更新包包含符号链接，已拒绝解压")
            target = (dest / name).resolve()
            if dest != target and dest not in target.parents:
                raise UpdateError("update_package_unsafe", "更新包结构不安全，已拒绝解压")
            if info.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            if info.file_size > MAX_FILE_BYTES:
                raise UpdateError("update_package_unsafe", "更新包内存在过大文件，已拒绝解压")
            total += info.file_size
            if total > MAX_TOTAL_BYTES:
                raise UpdateError("update_package_unsafe", "更新包解压总量过大，已拒绝解压")
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info) as src, open(target, "wb") as out:
                while True:
                    chunk = src.read(1024 * 1024)
                    if not chunk:
                        break
                    out.write(chunk)


# 准备 / 应用 / 清理共用同一把可重入锁：Flask 是多线程（threaded=True），
# 必须让「检查-写入」整体串行，避免并发请求把 pending.json 写成互相矛盾的状态。
_op = {"preparing": False, "applying": False}
_op_lock = threading.RLock()


def _acquire_cross_process_lock(timeout: float = 5.0) -> int:
    """获取跨进程更新锁（允许同时开多个 MindMux 实例时只有一个在改更新目录）。"""
    lock_path = updates_dir() / "update.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.time() + timeout
    while True:
        try:
            fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_RDWR)
            try:
                os.write(fd, str(os.getpid()).encode("ascii"))
            except OSError:
                pass
            return fd
        except FileExistsError:
            try:
                if time.time() - lock_path.stat().st_mtime > 1800:  # 30 分钟视为陈旧锁
                    lock_path.unlink(missing_ok=True)
                    continue
            except OSError:
                pass
            if time.time() >= deadline:
                raise UpdateError("update_busy", "另一个 MindMux 实例正在更新，请稍候")
            time.sleep(0.1)


def _release_cross_process_lock(fd: int) -> None:
    try:
        os.close(fd)
    except OSError:
        pass
    try:
        (updates_dir() / "update.lock").unlink(missing_ok=True)
    except OSError:
        pass


@contextlib.contextmanager
def _cross_process_lock(timeout: float = 5.0):
    fd = _acquire_cross_process_lock(timeout)
    try:
        yield
    finally:
        _release_cross_process_lock(fd)


def prepare_update() -> dict:
    progress("正在获取更新信息")
    latest, _ = _latest_release(False)
    target = str(latest.get("tag_name") or "").strip()
    target = target[1:] if target[:1] in ("v", "V") else target
    current = current_version()
    if parse_version(target) is None:
        raise UpdateError("update_not_available", "发布版本号不合法，已拒绝")
    if compare_versions(target, current) <= 0:
        raise UpdateError("update_not_available", "当前已是最新版本")
    if not target.replace("-", "").replace(".", "").isalnum():
        raise UpdateError("update_not_available", "发布版本号无法用作本地目录名，已拒绝")

    with _op_lock:
        if _op["preparing"] or _op["applying"]:
            raise UpdateError("update_busy", "已有更新正在准备或应用，请稍候")
        _op["preparing"] = True
    _lock_fd = None
    try:
        progress("正在等待更新目录解锁")
        _lock_fd = _acquire_cross_process_lock(timeout=10.0)
        pending = _read_json(_PENDING)
        if isinstance(pending, dict) and (pending.get("apply") or pending.get("version") == target):
            raise UpdateError("update_busy", "已有准备完成的更新，请先应用或重启")
        assets = [a for a in (latest.get("assets") or []) if isinstance(a, dict)]
        zip_asset = next((a for a in assets if a.get("name") == "MindMux-%s-Windows-x64.zip" % target), None) \
            or next((a for a in assets if str(a.get("name") or "").endswith("Windows-x64.zip")), None)
        sums_asset = next((a for a in assets if a.get("name") == _CHECKSUMS), None)
        if zip_asset is None or sums_asset is None:
            raise UpdateError("update_asset_missing", "发布缺少 Windows-x64 安装包或 SHA256SUMS 校验文件")

        root = updates_dir()
        pkg_dir = root / target
        staging = pkg_dir / "staging"
        try:
            import shutil
            shutil.rmtree(pkg_dir, ignore_errors=True)
            pkg_dir.mkdir(parents=True, exist_ok=True)
            zip_path = pkg_dir / "package.zip"
            progress("正在下载更新包")
            downloaded = _download(zip_asset.get("browser_download_url"), zip_path, ZIP_LIMIT)
            progress("正在校验更新包")
            sums = _http(sums_asset.get("browser_download_url"), CHECK_TIMEOUT, CHECKSUMS_LIMIT)
            (pkg_dir / _CHECKSUMS).write_bytes(sums)
            digest = hashlib.sha256(zip_path.read_bytes()).hexdigest()
            want = _checksum_for(sums.decode("utf-8", "replace"), str(zip_asset.get("name") or ""))
            if want is None:
                zip_path.unlink(missing_ok=True)
                raise UpdateError("update_checksum_mismatch", "SHA256SUMS 里没有这个安装包的记录，已删除下载文件")
            if want != digest:
                zip_path.unlink(missing_ok=True)
                raise UpdateError("update_checksum_mismatch", "安装包校验失败（可能下载损坏或被改写），已删除下载文件")
            progress("正在解压更新包")
            safe_extract(zip_path, staging)
            progress("正在检查更新组件及版本兼容性")
            manifest = _read_manifest(staging / "version.json")
            launcher_verified = bool(os.environ.get("MINDMUX_LAUNCHER_VERSION", "").strip())
            if manifest["version"] != target:
                raise UpdateError("update_manifest_invalid", "更新包声明的版本与目标版本不一致")
            if manifest["dataVersion"] > DATA_VERSION:
                raise UpdateError("update_incompatible", "这个更新包要求更高的数据结构版本，请下载完整安装包手动升级")
            need = str(manifest.get("minLauncherVersion") or "").strip()
            have = os.environ.get("MINDMUX_LAUNCHER_VERSION", "").strip()
            if need and have and compare_versions(need, have) > 0:
                raise UpdateError("update_incompatible", "这个更新包要求更新的启动器（MindMux.exe），请下载完整安装包")
            for required in ("app/MindMuxApp.exe", "bridge/mindmux-bridge.exe", "adapters"):
                if not (staging / required).exists():
                    raise UpdateError("update_manifest_invalid", "更新包缺少必需组件：" + required)
            prepared_at = _now()
            transaction_id = uuid.uuid4().hex
            _write_json(_PENDING, {
                "apply": False, "phase": "prepared", "version": target,
                "transactionId": transaction_id, "prepareTaskId": current_task_id() or "",
                "dataVersion": manifest["dataVersion"],
                "minLauncherVersion": need,
                "packageSha256": digest, "preparedAt": prepared_at,
                "staging": str(staging), "components": {
                    "app": "app", "bridge": "bridge", "adapters": "adapters",
                    "version": "version.json",
                },
            })
            return {"ok": True, "version": target, "packageSha256": digest,
                    "transactionId": transaction_id,
                    "packageBytes": downloaded, "dataVersion": manifest["dataVersion"],
                    "minLauncherVersion": need, "launcherVerified": launcher_verified,
                    "preparedAt": prepared_at, "downloadBytes": downloaded}
        except UpdateError:
            import shutil
            shutil.rmtree(pkg_dir, ignore_errors=True)
            raise
        except Exception:
            import shutil
            shutil.rmtree(pkg_dir, ignore_errors=True)
            raise UpdateError("update_prepare_failed", "下载、校验或解压更新包失败，请稍后重试")
    finally:
        if _lock_fd is not None:
            _release_cross_process_lock(_lock_fd)
        with _op_lock:
            _op["preparing"] = False


def _download(url, target: Path, limit: int) -> int:
    if not url:
        raise UpdateError("update_download_failed", "更新资产缺少下载地址")
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "MindMux/" + current_version()})
        total = 0
        last_report = time.monotonic()
        with urllib.request.urlopen(req, timeout=60) as resp, open(target, "wb") as out:
            while True:
                chunk = resp.read(1024 * 1024)
                if not chunk:
                    break
                total += len(chunk)
                if total > limit:
                    raise UpdateError("update_download_failed", "更新包超过大小上限，已中止下载")
                out.write(chunk)
                now = time.monotonic()
                if now - last_report >= 1:
                    progress(f"正在下载更新包，已下载 {total / (1024 * 1024):.1f} MiB")
                    last_report = now
        return total
    except UpdateError:
        raise
    except Exception:
        raise UpdateError("update_download_failed", "下载更新包失败，请检查网络后重试")


def _read_manifest(path: Path) -> dict:
    try:
        raw = _read_limited(path, MANIFEST_LIMIT)
        data = json.loads(raw.decode("utf-8"))
    except UpdateError:
        raise
    except Exception:
        raise UpdateError("update_manifest_invalid", "更新包的 version.json 缺失或无法解析")
    if not isinstance(data, dict):
        raise UpdateError("update_manifest_invalid", "更新包的 version.json 无效")
    if data.get("product") != PRODUCT or data.get("platform") != PLATFORM:
        raise UpdateError("update_manifest_invalid", "更新包声明的产品或平台与本机不匹配")
    version = str(data.get("version") or "").strip()
    if parse_version(version) is None:
        raise UpdateError("update_manifest_invalid", "更新包 version.json 的版本号不合法")
    try:
        data_version = int(data.get("dataVersion") or 0)
    except (TypeError, ValueError):
        raise UpdateError("update_manifest_invalid", "更新包 version.json 的 dataVersion 不合法")
    return {"version": version, "dataVersion": data_version,
            "minLauncherVersion": str(data.get("minLauncherVersion") or "")}


def apply_update() -> dict:
    progress("正在检查待应用的更新")
    with _op_lock, _cross_process_lock():
        pending = _read_json(_PENDING)
        if not isinstance(pending, dict):
            raise UpdateError("update_not_prepared", "没有准备好可应用的更新，请先检查更新并下载")
        version = str(pending.get("version") or "")
        if pending.get("apply"):
            # 幂等：已经进入应用态。常见于「提交成功但窗口关闭失败」后的重试，
            # 此时不应再报 update_busy，而是直接让前端重新尝试关闭窗口。
            # 保留第一次交接的任务 ID，也不能删除新桥接服务刚写入的确认标记。
            return {"ok": True, "accepted": True, "alreadyApplying": True,
                    "transactionId": pending.get("transactionId", ""), "taskId": pending.get("taskId", ""),
                    "version": version, "restarting": True}
        staging = Path(str(pending.get("staging") or ""))
        root = updates_dir()
        try:
            staging_res = staging.resolve()
            root_res = root.resolve()
            if root_res not in staging_res.parents:
                raise ValueError("staging outside updates")
        except Exception:
            raise UpdateError("update_not_prepared", "更新包位置异常，请重新准备")
        for required in ("app/MindMuxApp.exe", "bridge/mindmux-bridge.exe", "adapters", "version.json"):
            if not (staging_res / required).exists():
                raise UpdateError("update_not_prepared", "更新包已不完整，请重新准备")
        if not os.environ.get("MINDMUX_LAUNCHER_VERSION", "").strip():
            raise UpdateError("update_unavailable", "开发模式或直接运行 app\\MindMuxApp.exe 时无法应用更新，请通过 MindMux.exe 启动器运行")
        progress("正在将更新交给启动器")
        _op["applying"] = True
        pending["apply"] = True
        pending["taskId"] = current_task_id() or ""
        pending["phase"] = "applying"
        pending["transactionId"] = str(pending.get("transactionId") or uuid.uuid4().hex)
        pending["appliedAt"] = _now()
        # 发布 apply=true 前清理旧标记，避免另一个启动器已经读到新事务并写回确认。
        try:
            (updates_dir() / _APPLIED).unlink(missing_ok=True)
        except OSError:
            pass
        try:
            _write_json(_PENDING, pending)
        except OSError:
            _op["applying"] = False
            raise UpdateError("update_prepare_failed", "写入更新状态失败，请检查磁盘空间后重试")
        # 应用态一旦写入就交给启动器；随后进程会被关闭。保持 applying=True 直到进程结束，
        # 避免准备流程在切换窗口期插入新的下载。
        return {"ok": True, "accepted": True, "version": version, "restarting": True,
                "transactionId": pending["transactionId"], "taskId": pending["taskId"]}
