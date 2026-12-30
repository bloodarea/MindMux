# -*- coding: utf-8 -*-
"""MindMux—— 纯逻辑层。

本模块不依赖 tkinter，也不依赖 Pillow，便于单元测试。
包含：路径解析（数据根 / launcher.ps1 / PowerShell）、BackendClient、
实例标识与显示名校验、profile.json 元数据读写、受管实例过滤、
doctor 结果分类、错误码到中文提示的映射等。
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import re
import secrets
import shutil
import subprocess
import sys

import adapter_model
import task_store

# ---------------------------------------------------------------------------
# 常量
# ---------------------------------------------------------------------------

APP_TITLE = "MindMux"
APP_SUBTITLE = "多应用 · 多实例 · 各自独立的数据与登录状态"

ROOT_ENV = "MINDMUX_CHATGPT_ROOT"
BACKEND_ENV = "MINDMUX_BACKEND"
MINIMIZE_ENV = "MINDMUX_TEST_MINIMIZE"

LAUNCHER_NAME = "launcher.ps1"
PROFILE_META_NAME = "profile.json"

PROFILE_ID_RE = re.compile(r"^acc-[0-9a-f]{6}$")
LABEL_MAX_LEN = 40

LAUNCH_VERIFY_SECONDS = 50
TIMEOUT_LAUNCH = 75.0
TIMEOUT_DEFAULT = 30.0
POLL_INTERVAL_MS = 2500

ACTIONS = ("doctor", "list", "prepare", "launch", "stop", "remove", "default")
NAME_ACTIONS = ("prepare", "launch", "stop", "remove")

DEFAULT_ROOT_PARTS = ("MindMux", "profiles")

AVATAR_COLORS = (
    "#10A37F",
    "#3B82F6",
    "#8B5CF6",
    "#F59E0B",
    "#EC4899",
    "#6366F1",
    "#0EA5E9",
    "#F97316",
)


# ---------------------------------------------------------------------------
# 路径
# ---------------------------------------------------------------------------

def is_ascii_text(text):
    """是否全部为 ASCII 字符。"""
    try:
        return all(ord(ch) < 128 for ch in str(text))
    except Exception:
        return False


def is_ascii_abs_path(path):
    """是否为纯 ASCII 的绝对路径（后台要求的 root 形态）。"""
    if not path or not isinstance(path, str):
        return False
    return os.path.isabs(path) and is_ascii_text(path)


def default_root(env=None):
    """单 ChatGPT 直连兼容入口的默认数据根：%LOCALAPPDATA%\\MindMux\\profiles\\chatgpt。

    多适配器界面使用 adapter_model.resolve_adapter_root(<id>)，实际默认根是
    %LOCALAPPDATA%\\MindMux\\profiles\\<adapter-id>。
    """
    env = os.environ if env is None else env
    local = env.get("LOCALAPPDATA")
    if not local:
        home = env.get("USERPROFILE") or os.path.expanduser("~")
        local = os.path.join(home, "AppData", "Local")
    return os.path.join(local, *DEFAULT_ROOT_PARTS, "chatgpt")


def resolve_root(root=None, env=None):
    """解析数据根：显式参数 > MINDMUX_CHATGPT_ROOT > 默认值；总是返回绝对路径。"""
    env = os.environ if env is None else env
    raw = root if root not in (None, "") else env.get(ROOT_ENV)
    if raw is not None and str(raw).strip():
        text = str(raw).strip()
        if env is os.environ:
            text = os.path.expandvars(text)
        text = os.path.expanduser(text)
        return os.path.abspath(text)
    return os.path.abspath(default_root(env))


def is_frozen():
    return bool(getattr(sys, "frozen", False))


def project_root():
    """项目根目录：src/ui_model.py 的上一级。"""
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def resolve_backend_path(backend=None, env=None, frozen=None, executable=None):
    """旧兼容入口的后台发现顺序。

    显式参数 > MINDMUX_BACKEND >
    frozen: exe 同目录\\adapters\\chatgpt\\launcher.ps1；
    源码: 项目根\\adapters\\chatgpt\\launcher.ps1。
    实际多适配器界面通过 Adapter.backend 传入路径，不依赖本兼容函数。
    """
    env = os.environ if env is None else env
    if backend not in (None, ""):
        return os.path.abspath(str(backend))
    raw = env.get(BACKEND_ENV)
    if raw is not None and str(raw).strip():
        return os.path.abspath(os.path.expanduser(str(raw).strip()))
    if frozen is None:
        frozen = is_frozen()
    if frozen:
        exe = executable if executable is not None else sys.executable
        return os.path.join(os.path.dirname(os.path.abspath(exe)), "adapters", "chatgpt", LAUNCHER_NAME)
    return os.path.join(project_root(), "adapters", "chatgpt", LAUNCHER_NAME)


def find_powershell(which=None):
    """优先 pwsh，回退 Windows PowerShell。"""
    which = shutil.which if which is None else which
    found = which("pwsh")
    if found:
        return found
    found = which("powershell.exe")
    if found:
        return found
    found = which("powershell")
    if found:
        return found
    return "powershell.exe"


def resource_path(rel, meipass=None, module_file=None):
    """兼容 PyInstaller onefile 的资源路径（sys._MEIPASS）与源码运行。"""
    base = meipass if meipass is not None else getattr(sys, "_MEIPASS", None)
    if base:
        return os.path.join(base, *str(rel).replace("\\", "/").split("/"))
    mod = module_file or os.path.abspath(__file__)
    return os.path.join(os.path.dirname(mod), *str(rel).replace("\\", "/").split("/"))


# ---------------------------------------------------------------------------
# 实例标识 / 显示名
# ---------------------------------------------------------------------------

class InvalidProfileId(ValueError):
    """实例标识不合法。"""


class LabelError(ValueError):
    """显示名不合法（消息为可直接展示的中文）。"""


def is_valid_profile_id(pid):
    """合法实例 id：acc-<6 位小写十六进制>（同时也是安全的目录名）。"""
    return isinstance(pid, str) and bool(PROFILE_ID_RE.match(pid))


def generate_profile_id(existing=(), token_source=None, attempts=100):
    """生成 acc-<6 位 hex> 标识，与 existing 冲突时重试。"""
    existing_set = set(existing or ())
    source = token_source or (lambda: secrets.token_hex(3))
    for _ in range(int(attempts)):
        token = source()
        if not isinstance(token, str):
            token = str(token)
        token = token.strip().lower()
        pid = "acc-" + token
        if not is_valid_profile_id(pid):
            raise ValueError("token_source 返回了非法令牌：%r" % (token,))
        if pid not in existing_set:
            return pid
    raise RuntimeError("无法生成不冲突的实例标识，请重试。")


def collect_existing_ids(root, profiles=()):
    """收集所有已占用标识：列表中的 name + root 下已存在的目录名。"""
    ids = set()
    for p in profiles or ():
        if isinstance(p, dict):
            name = p.get("name")
            if isinstance(name, str) and name:
                ids.add(name)
    try:
        with os.scandir(root) as it:
            for entry in it:
                try:
                    if entry.is_dir():
                        ids.add(entry.name)
                except OSError:
                    continue
    except OSError:
        pass
    return ids


def clean_label(text):
    """去首尾空白并把连续空白折叠为单个空格。"""
    if text is None:
        text = ""
    if not isinstance(text, str):
        text = str(text)
    return re.sub(r"\s+", " ", text).strip()


def validate_label(text):
    """校验并返回规范化后的显示名；不合法时抛 LabelError（中文提示）。"""
    cleaned = clean_label(text)
    if not cleaned:
        raise LabelError("实例名称不能为空。")
    if len(cleaned) > LABEL_MAX_LEN:
        raise LabelError(
            "实例名称最多 %d 个字符（当前 %d 个）。" % (LABEL_MAX_LEN, len(cleaned))
        )
    return cleaned


def next_label(existing_labels=(), prefix="账号"):
    """默认显示名：最小的未被占用的“账号 N”。"""
    used = set()
    for item in existing_labels or ():
        if item is None:
            continue
        used.add(clean_label(item))
    n = 1
    while ("%s %d" % (prefix, n)) in used:
        n += 1
    return "%s %d" % (prefix, n)


# ---------------------------------------------------------------------------
# profile.json 元数据（每个受管实例目录内一份；只由本工具维护）
# ---------------------------------------------------------------------------

def profile_dir(root, pid):
    if not is_valid_profile_id(pid):
        raise InvalidProfileId("实例标识不合法：%r" % (pid,))
    return os.path.join(root, pid)


def meta_path(root, pid):
    return os.path.join(profile_dir(root, pid), PROFILE_META_NAME)


def now_iso():
    return _dt.datetime.now().astimezone().isoformat(timespec="seconds")


def new_profile_meta(label, created=None):
    return {"label": label, "created": created or now_iso()}


def read_profile_meta(root, pid):
    """读取 profile.json；不存在或损坏时返回 None。label 缺失时回退为 id。"""
    try:
        with open(meta_path(root, pid), "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError, InvalidProfileId):
        return None
    if not isinstance(data, dict):
        return None
    out = dict(data)
    label = data.get("label")
    if not isinstance(label, str) or not label.strip():
        out["label"] = pid
    else:
        out["label"] = clean_label(label) or pid
    return out


def write_profile_meta(root, pid, meta):
    """原子写入 profile.json（要求目录已由后台 prepare 建好）。"""
    directory = profile_dir(root, pid)
    if not os.path.isdir(directory):
        raise FileNotFoundError("实例目录不存在：%s" % directory)
    path = os.path.join(directory, PROFILE_META_NAME)
    tmp = path + ".tmp"
    payload = dict(meta or {})
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)
    os.replace(tmp, path)
    return path


def remove_profile_meta(root, pid):
    """删除本工具写入的 profile.json（回滚 / 删除后清理）。"""
    try:
        os.remove(meta_path(root, pid))
        return True
    except (OSError, InvalidProfileId):
        return False


def rename_profile_meta(root, pid, new_label):
    """只改 profile.json 的 label，保留 created 等字段；不移动数据目录。"""
    cleaned = validate_label(new_label)
    meta = read_profile_meta(root, pid) or {}
    updated = dict(meta)
    updated["label"] = cleaned
    if not updated.get("created"):
        updated["created"] = now_iso()
    write_profile_meta(root, pid, updated)
    return updated


# ---------------------------------------------------------------------------
# 列表数据（受管实例过滤 / 规范化 / 排序 / 卡片模型）
# ---------------------------------------------------------------------------

def normalize_profile(raw):
    """把后台 list 的一项规范化为一致的类型。"""
    raw = raw if isinstance(raw, dict) else {}
    pid = raw.get("pid")
    try:
        pid = int(pid) if pid is not None else None
    except (TypeError, ValueError):
        pid = None
    return {
        "name": raw.get("name") if isinstance(raw.get("name"), str) else "",
        "running": bool(raw.get("running")),
        "pid": pid,
        "loggedIn": bool(raw.get("loggedIn")),
    }


def filter_managed_profiles(root, profiles):
    """仅保留受管 root 下「合法 ASCII id + 存在 profile.json」的目录。

    不收养、不展示没有 profile.json 的目录；不接受路径分隔符等非法 id。
    """
    out = []
    seen = set()
    root_real = None
    try:
        root_real = os.path.realpath(root)
    except OSError:
        root_real = None
    for raw in profiles or ():
        if not isinstance(raw, dict):
            continue
        name = raw.get("name")
        if not is_valid_profile_id(name) or name in seen:
            continue
        pdir = os.path.join(root, name)
        if not os.path.isfile(os.path.join(pdir, PROFILE_META_NAME)):
            continue
        if root_real is not None:
            try:
                real = os.path.realpath(pdir)
                if os.path.commonpath([root_real, real]) != root_real:
                    continue
            except (OSError, ValueError):
                continue
        seen.add(name)
        out.append(normalize_profile(raw))
    return out


def sort_profiles(profiles, metas=None):
    """按 created（缺失排前）再按 id 排序，保证卡片顺序稳定。"""
    metas = metas or {}

    def key(item):
        meta = metas.get(item.get("name")) or {}
        return (str(meta.get("created") or ""), str(item.get("name") or ""))

    return sorted(profiles, key=key)


def load_managed_profiles(root, raw_profiles):
    """list 结果 -> (排序后的受管 profiles, {id: meta})。"""
    profiles = filter_managed_profiles(root, raw_profiles)
    metas = {}
    for p in profiles:
        meta = read_profile_meta(root, p["name"])
        metas[p["name"]] = meta if meta else {"label": p["name"]}
    return sort_profiles(profiles, metas), metas


def avatar_color(index):
    return AVATAR_COLORS[int(index) % len(AVATAR_COLORS)]


def initial_of(label):
    for ch in (label or "").strip():
        if not ch.isspace():
            return ch.upper()
    return "?"


def logged_text(logged_in):
    """凭据徽标文案（仅根据本地文件判断，不代表真实登录态）。"""
    return "已有本地凭据" if logged_in else "暂无本地凭据"


def running_text(running):
    return "运行中" if running else "未运行"


def primary_action_text(running):
    return "显示窗口" if running else "打开"


def build_card_model(profile, index, meta=None):
    """卡片视图模型（纯数据）。"""
    pid = profile.get("name") or ""
    label = (meta or {}).get("label") or pid
    running = bool(profile.get("running"))
    logged = bool(profile.get("loggedIn"))
    return {
        "id": pid,
        "label": label,
        "initial": initial_of(label),
        "color": avatar_color(index),
        "index": int(index),
        "running": running,
        "logged_in": logged,
        "running_text": running_text(running),
        "logged_text": logged_text(logged),
        "primary_text": primary_action_text(running),
        "pid": profile.get("pid"),
    }


def summarize_profiles(profiles):
    total = len(profiles or [])
    running = sum(1 for p in (profiles or []) if p.get("running"))
    return "%d 个实例 · %d 个运行中" % (total, running)


# ---------------------------------------------------------------------------
# 错误码 -> 中文提示
# ---------------------------------------------------------------------------

ERROR_MESSAGES = {
    "package_not_installed": "未检测到 ChatGPT 桌面应用。请先从 Microsoft Store 安装官方 ChatGPT 应用，然后重试。",
    "profile_not_found": "找不到该实例的数据目录，可能已被删除或移动。请刷新列表后重试。",
    "profile_running": "该实例正在运行，请先关闭它再执行此操作。",
    "profile_data_not_isolated": (
        "未检测到独立数据写入，为保护主账号已中止该实例；可能是 ChatGPT 更新导致，请先运行环境检查。"
    ),
    "unsupported_path": "数据目录路径不受支持（需为纯 ASCII 的绝对路径）。请把环境变量 MINDMUX_ROOT 设为纯英文的 profiles 根目录后重试。",
    "unsupported_version": (
        "本次启动失败：后台提示此 ChatGPT 版本尚未验证并拒绝了启动。请点击「刷新」或「检查环境」后重试；这不是永久限制。"
    ),
    "invalid_name": "实例名称或标识不合法。名称最多 40 个字符，且不能为空。",
    "launch_failed": "启动 ChatGPT 窗口失败。请先运行环境检查，确认应用已正确安装后重试。",
    "launch_default_failed": "无法打开系统默认的 ChatGPT 窗口。请确认应用已正确安装后重试。",
    "empty": "后台没有返回任何结果。请确认 launcher.ps1 可正常运行后重试。",
    "timeout": "后台响应超时。请稍候重试，或检查是否有安全软件拦截了后台脚本。",
    "backend_not_found": "找不到后台脚本 launcher.ps1。请确认它与本程序位于同一目录，或设置环境变量 MINDMUX_BACKEND。",
    "powershell_not_found": "找不到 PowerShell（pwsh / powershell.exe），无法调用后台脚本。",
    "invalid_response": "后台返回了无法识别的内容，请确认 launcher.ps1 的版本与界面匹配。",
    "metadata_failed": "写入实例元数据失败，已回滚本次创建。请检查数据目录的写入权限。",
    "unknown": "操作失败，请稍后重试。",
}
# 兼容旧错误码
ERROR_MESSAGES["profile_not_isolated"] = ERROR_MESSAGES["profile_data_not_isolated"]

ACTION_TITLES = {
    "doctor": "环境检查",
    "list": "读取实例列表",
    "prepare": "创建实例",
    "create": "创建实例",
    "launch": "打开实例",
    "stop": "关闭实例",
    "remove": "删除实例",
    "rename": "重命名实例",
}


def friendly_error(code, app_name=""):
    """错误码 -> 面向用户的中文说明。app_name 用于把通用文案落到具体应用。"""
    key = str(code or "")
    name = str(app_name or "").strip()
    if key == "package_not_installed" and name:
        return "未检测到 %s 桌面应用。请先安装后再重试。" % name
    return ERROR_MESSAGES.get(key, ERROR_MESSAGES["unknown"])


def summarize_raw(text, limit=300):
    """把原始错误信息压缩成一行摘要。"""
    if text is None:
        return ""
    text = re.sub(r"\s+", " ", str(text)).strip()
    if not text:
        return ""
    if limit and len(text) > limit:
        return text[:limit].rstrip() + "…"
    return text


def error_detail(code, message=""):
    """一行错误详情：错误码 + 原始信息摘要。"""
    parts = []
    if code:
        parts.append("错误码：%s" % code)
    digest = summarize_raw(message)
    if digest:
        parts.append("原始信息：%s" % digest)
    return " · ".join(parts)


def format_error_for_user(code, message="", app_name=""):
    """完整中文错误文本（友好说明 + 原始摘要）。"""
    text = friendly_error(code, app_name)
    detail = error_detail(code, message)
    return "%s\n\n%s" % (text, detail) if detail else text


def action_title(action):
    return ACTION_TITLES.get(str(action or ""), "操作")


class BackendError(Exception):
    """后台调用失败。code 为后台 errorCode（或客户端定义的等价码）。"""

    def __init__(self, code="unknown", message="", action=None, raw="", exit_code=None):
        self.code = str(code or "unknown")
        self.message = str(message or "")
        self.action = action
        self.raw = str(raw or "")
        self.exit_code = exit_code
        super().__init__(self.message or self.code)

    def user_message(self, app_name=""):
        return friendly_error(self.code, app_name)

    def detail(self):
        return error_detail(self.code, self.message or self.raw)

    def __repr__(self):  # pragma: no cover - 调试用
        return "BackendError(code=%r, message=%r, action=%r)" % (
            self.code,
            self.message,
            self.action,
        )


# ---------------------------------------------------------------------------
# doctor 结果分类（头部胶囊 / 提示 / 是否允许操作）
# ---------------------------------------------------------------------------

PILL_PENDING = "环境检查中…"
PILL_ERROR = "环境检查失败"
PILL_NOT_INSTALLED = "未检测到 ChatGPT"

NOTICE_NOT_INSTALLED_TEMPLATE = "未检测到 %s。请先安装后点击「重新检查」。"
NOTICE_ROOT_ASCII = (
    "数据目录包含非 ASCII 字符，后台无法安全使用该路径。请把环境变量 MINDMUX_ROOT 设为纯英文的 profiles 根目录"
    "（例如 D:\\MindMuxData\\profiles），然后点击「重新检查」。"
)
NOTICE_IN_PACKAGE_LAUNCH = (
    "当前环境不支持从安装包内启动 ChatGPT（inPackageLaunchAvailable=false），因此暂时无法打开实例。"
)
NOTICE_HOOKS_DIAGNOSTIC = (
    "诊断信息：未检测到隔离钩子（isolationHooksFound=false）。这不阻止多开；如启动后出现异常，请先运行环境检查。"
)


def _notice(level, text):
    return {"level": level, "text": text}


def classify_doctor(doctor=None, error=None, pending=False, app_name="ChatGPT"):
    """把 doctor 结果（或错误）归为界面状态。

    返回 dict: state / pill_text / pill_level / can_open / can_create / notices。
    可启动：packageInstalled && rootAscii && inPackageLaunchAvailable。
    supportedVersion / isolationHooksFound 不参与阻断（仅作诊断；supportedVersion 忽略）。
    app_name 来自当前适配器（头部胶囊显示“<名称> 已安装 · vX”/“未检测到 <名称>”）。
    """
    name = str(app_name or "").strip() or "应用"
    if pending:
        return {
            "state": "pending",
            "pill_text": PILL_PENDING,
            "pill_level": "pending",
            "can_open": False,
            "can_create": False,
            "notices": [],
        }
    if error is not None:
        code = getattr(error, "code", "") or "unknown"
        message = getattr(error, "message", "") or getattr(error, "raw", "")
        text = "环境检查失败：%s" % friendly_error(code, name)
        detail = error_detail(code, message)
        if detail:
            text = "%s（%s）" % (text, detail)
        return {
            "state": "error",
            "pill_text": PILL_ERROR,
            "pill_level": "error",
            "can_open": False,
            "can_create": False,
            "notices": [_notice("error", text)],
        }
    if not isinstance(doctor, dict):
        return classify_doctor(pending=True)

    installed = bool(doctor.get("packageInstalled"))
    in_package = bool(doctor.get("inPackageLaunchAvailable"))
    root_ascii = bool(doctor.get("rootAscii", True))
    hooks = bool(doctor.get("isolationHooksFound"))
    version = str(doctor.get("packageVersion") or "").strip()
    if version[:1] in ("v", "V"):
        version = version[1:]

    notices = []
    if not installed:
        pill_text = "未检测到 %s" % name
        pill_level = "error"
        notices.append(_notice("error", NOTICE_NOT_INSTALLED_TEMPLATE % name))
    else:
        pill_text = ("%s 已安装 · v%s" % (name, version)) if version else ("%s 已安装" % name)
        pill_level = "ok"
        if not root_ascii:
            notices.append(_notice("error", NOTICE_ROOT_ASCII))
        if not in_package:
            notices.append(_notice("warning", NOTICE_IN_PACKAGE_LAUNCH))
        if not hooks:
            notices.append(_notice("info", NOTICE_HOOKS_DIAGNOSTIC))
        extra = doctor.get("warnings")
        if isinstance(extra, list):
            for item in extra:
                text = str(item).strip() if item is not None else ""
                if text:
                    notices.append(_notice("warning", text))

    can_open = bool(installed and root_ascii and in_package)
    can_create = bool(installed and root_ascii)
    if installed and can_open:
        pill_level = "ok"
    elif installed:
        pill_level = "warn"
    state = "ok" if can_open else "blocked"
    return {
        "state": state,
        "pill_text": pill_text,
        "pill_level": pill_level,
        "can_open": can_open,
        "can_create": can_create,
        "notices": notices,
    }


# ---------------------------------------------------------------------------
# 成功/状态文案
# ---------------------------------------------------------------------------

def launch_success_message(name, noun="账号"):
    return (
        "已打开「%s」。首次使用请在新窗口内登录对应%s，登录数据会保存在此实例。" % (name, noun)
    )


def already_running_message(name):
    return "「%s」已在运行，已将其窗口调到前台。" % (name,)


def launch_message(name, payload, noun="账号"):
    """根据 launch 返回构造提示文案。"""
    status = ""
    if isinstance(payload, dict):
        status = str(payload.get("status") or "")
    if status == "already-running":
        return already_running_message(name)
    return launch_success_message(name, noun)


def delete_warning_text(noun="账号"):
    """删除确认里的提醒（itemNoun 来自当前适配器，ChatGPT 默认为“账号”）。"""
    return ("该实例的本地登录、缓存和配置将被移到回收站，%s本身不受影响。" % noun)


def stop_message(name, payload):
    status = ""
    if isinstance(payload, dict):
        status = str(payload.get("status") or "")
    if status == "stopped":
        return "已关闭「%s」的实例窗口。" % (name,)
    return "「%s」当前没有在运行。" % (name,)


def delete_message(name):
    return "已将「%s」移到回收站。" % (name,)


def rename_message(name):
    return "已将实例重命名为「%s」。" % (name,)


# ---------------------------------------------------------------------------
# 输出解析
# ---------------------------------------------------------------------------

def parse_backend_output(stdout_text):
    """解析后台 stdout。

    规则：按 UTF-8 文本取最后一个非空行解析 JSON；整段就是一个 JSON 时也接受。
    返回 (payload_dict_or_None, error_code_or_None)。
    """
    if stdout_text is None:
        return None, "empty"
    text = str(stdout_text).lstrip("\ufeff").strip()
    if not text:
        return None, "empty"
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    candidates = []
    if lines:
        candidates.append(lines[-1])
    candidates.append(text)
    for candidate in candidates:
        try:
            payload = json.loads(candidate)
        except (ValueError, TypeError):
            continue
        if isinstance(payload, dict):
            return payload, None
    return None, "invalid_response"


def _decode_bytes(data):
    if data is None:
        return ""
    if isinstance(data, bytes):
        return data.decode("utf-8", errors="replace")
    return str(data)


# ---------------------------------------------------------------------------
# BackendClient
# ---------------------------------------------------------------------------

class BackendClient:
    """调用 launcher.ps1 的客户端（可注入 env / pwsh / backend 便于测试与 mock）。

    env 为 None 时继承当前进程环境；传入 dict 时作为子进程的完整环境。
    """

    def __init__(
        self,
        root=None,
        backend=None,
        pwsh=None,
        env=None,
        timeout_launch=TIMEOUT_LAUNCH,
        timeout_default=TIMEOUT_DEFAULT,
        adapter=None,
    ):
        self.env = env
        self._env = os.environ if env is None else env
        self.adapter = adapter
        if adapter is not None:
            # 多适配器模式：root = 该适配器专属目录；backend = 适配器清单内声明的脚本。
            self.root = (os.path.abspath(root) if root is not None
                         else adapter_model.resolve_adapter_root(adapter.id, self._env))
            self.backend = os.path.abspath(backend) if backend is not None else adapter.backend
        else:
            # 兼容模式（旧测试 / 单 ChatGPT 直连）：旧环境变量与项目根 launcher.ps1。
            self.root = resolve_root(root, self._env)
            self.backend = resolve_backend_path(backend, self._env)
        self.pwsh = pwsh or find_powershell()
        self.timeout_launch = float(timeout_launch)
        self.timeout_default = float(timeout_default)

    # -- 状态 ---------------------------------------------------------------
    @property
    def root_ascii(self):
        return is_ascii_abs_path(self.root)

    @property
    def backend_exists(self):
        return os.path.isfile(self.backend)

    @property
    def minimize_for_test(self):
        return adapter_model.minimize_flag(self._env)

    # -- 命令 / 超时 ---------------------------------------------------------
    def timeout_for(self, action):
        return self.timeout_launch if action == "launch" else self.timeout_default

    def build_command(self, action, name=None):
        """构造命令行：
        pwsh -NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass
             -File <launcher.ps1> -Action <action> -Root <root> [-Name <id>]
             [-VerifySeconds 50] [-Minimized(仅 launch 且测试环境变量开启)]
        """
        if action not in ACTIONS:
            raise ValueError("未知后台动作：%r" % (action,))
        cmd = [
            self.pwsh,
            "-NoProfile",
            "-NonInteractive",
            "-WindowStyle",
            "Hidden",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            self.backend,
            "-Action",
            action,
            "-Root",
            self.root,
        ]
        if name is not None:
            if action not in NAME_ACTIONS:
                raise ValueError("动作 %s 不接受 -Name" % action)
            cmd.extend(["-Name", str(name)])
        if action == "launch":
            cmd.extend(["-VerifySeconds", str(LAUNCH_VERIFY_SECONDS)])
            if self.minimize_for_test:
                cmd.append("-Minimized")
        return cmd

    # -- 调用 ---------------------------------------------------------------
    def invoke(self, action, name=None):
        cmd = self.build_command(action, name)
        if not self.backend_exists:
            raise BackendError(
                "backend_not_found", "找不到后台脚本：%s" % self.backend, action
            )
        kwargs = {
            "capture_output": True,
            "timeout": self.timeout_for(action),
            "creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0),
        }
        if self.env is not None:
            kwargs["env"] = dict(self.env)
        task_id = task_store.current_task_id()
        if task_id:
            kwargs['env'] = dict(self._env, MINDMUX_TASK_ID=task_id)
        try:
            proc = subprocess.run(cmd, **kwargs)
        except subprocess.TimeoutExpired:
            raise BackendError(
                "timeout",
                "后台动作 %s 超过 %.0f 秒未返回" % (action, self.timeout_for(action)),
                action,
            )
        except FileNotFoundError:
            raise BackendError("powershell_not_found", "无法启动 PowerShell：%s" % self.pwsh, action)
        except OSError as exc:
            raise BackendError("unknown", str(exc), action)

        out = _decode_bytes(getattr(proc, "stdout", ""))
        err = _decode_bytes(getattr(proc, "stderr", ""))
        payload, perr = parse_backend_output(out)
        if task_id and isinstance(payload, dict):
            adapter_pid = payload.pop('adapterPid', None)
            if type(adapter_pid) is int and 0 < adapter_pid <= 0xFFFFFFFF:
                status = '完成' if payload.get('ok') is True else '失败'
                task_store.progress(f'适配器 {action} {status}', pid=adapter_pid, source='adapter')
        if payload is not None and payload.get("ok") is True:
            return payload
        if payload is not None and payload.get("ok") is False:
            raise BackendError(
                str(payload.get("errorCode") or "unknown"),
                str(payload.get("error") or ""),
                payload.get("action") or action,
                raw=out.strip(),
                exit_code=getattr(proc, "returncode", None),
            )
        code = perr or "invalid_response"
        if code == "empty":
            message = summarize_raw(err) or "后台没有返回任何内容"
        elif payload is not None:
            code = "invalid_response"
            message = "后台返回的 JSON 缺少 ok 字段"
        else:
            message = summarize_raw(out) or summarize_raw(err) or "后台输出无法解析为 JSON"
        raise BackendError(
            code, message, action, raw=out.strip(), exit_code=getattr(proc, "returncode", None)
        )

    # -- 便捷方法 -----------------------------------------------------------
    def doctor(self):
        return self.invoke("doctor")

    def list_profiles(self):
        return self.invoke("list")

    def prepare(self, name):
        return self.invoke("prepare", name)

    def launch(self, name):
        return self.invoke("launch", name)

    def stop(self, name):
        return self.invoke("stop", name)

    def remove(self, name):
        return self.invoke("remove", name)

    def launch_default(self):
        """打开/唤起系统原版 ChatGPT（不进入隔离目录，也不改动其数据）。"""
        return self.invoke("default")
