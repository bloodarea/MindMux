# -*- coding: utf-8 -*-
"""多开助手 —— 应用适配器（adapter）模型。

适配器目录布局（项目根 / exe 同目录）::

    adapters/
      chatgpt/
        adapter.json
        launcher.ps1
      <adapter-id>/
        adapter.json
        <backend>

adapter.json（v1 契约，必填）：schema=1, id, name, backend
可选：subtitle, description, accent, itemNoun, order

规则：
  * 只扫描 adapters/<dir>/adapter.json；以 "_" 开头的目录直接忽略（如 _template）。
  * schema 必须为整数 1；id 必须匹配 ^[a-z0-9][a-z0-9_-]{0,31}$ 且与目录名一致；
  * name / backend 非空；backend 必须是适配器目录内的相对路径、不得越界、且文件存在；
  * 加载失败（或重复 id）的适配器被跳过并记入 errors，由界面在“环境/适配器”区域提示。
"""

from __future__ import annotations

import json
import os
import re
import sys
from dataclasses import dataclass

ADAPTER_SCHEMA = 1
ADAPTER_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
ADAPTER_MANIFEST_NAME = "adapter.json"
ADAPTERS_DIR_NAME = "adapters"

ADAPTERS_DIR_ENV = "MULTIOPEN_ADAPTERS_DIR"
PROFILES_ROOT_ENV = "MULTIOPEN_ROOT"
LEGACY_CHATGPT_ROOT_ENV = "CHATGPT_MULTI_ROOT"
MINIMIZE_ENV = "MULTIOPEN_TEST_MINIMIZE"
LEGACY_MINIMIZE_ENV = "CHATGPT_MULTI_TEST_MINIMIZE"

DEFAULT_ACCENT = "#0F9D76"
DEFAULT_ITEM_NOUN = "实例"
DEFAULT_ORDER = 100
LEGACY_ADAPTER_ID = "chatgpt"
DEFAULT_PROFILES_DIR_PARTS = ("MultiOpen", "profiles")

_ACCENT_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")


@dataclass(frozen=True)
class Adapter:
    """一个应用适配器的不可变描述。"""

    id: str
    name: str
    subtitle: str
    description: str
    backend: str        # 绝对路径（位于 adapter.dir 内）
    accent: str
    item_noun: str
    order: int
    dir: str
    manifest_path: str


def default_project_root():
    """src/adapter_model.py 的上一级（项目根）。"""
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def adapters_dir(env=None, frozen=None, executable=None, project_root=None):
    """解析适配器根目录：环境变量 > frozen(exe 同目录/adapters) > 项目根/adapters。"""
    env = os.environ if env is None else env
    override = env.get(ADAPTERS_DIR_ENV)
    if override is not None and str(override).strip():
        return os.path.abspath(os.path.expanduser(str(override).strip()))
    if frozen is None:
        frozen = bool(getattr(sys, "frozen", False))
    if frozen:
        exe = executable if executable is not None else sys.executable
        return os.path.join(os.path.dirname(os.path.abspath(exe)), ADAPTERS_DIR_NAME)
    root = project_root or default_project_root()
    return os.path.join(os.path.abspath(root), ADAPTERS_DIR_NAME)


def validate_manifest(data, adapter_dir):
    """校验 manifest 字典。返回 (Adapter | None, 中文错误消息 | None)。"""
    directory = os.path.abspath(str(adapter_dir))
    dir_name = os.path.basename(directory.rstrip("\\/"))
    if not isinstance(data, dict):
        return None, "adapter.json 顶层必须是 JSON 对象"
    schema = data.get("schema")
    if isinstance(schema, bool) or schema != ADAPTER_SCHEMA:
        return None, "schema 必须为 1（当前 %r）" % (schema,)

    aid = data.get("id")
    if not isinstance(aid, str) or not ADAPTER_ID_RE.match(aid):
        return None, "id 不合法（需匹配 ^[a-z0-9][a-z0-9_-]{0,31}$）：%r" % (aid,)
    if aid != dir_name:
        return None, "id（%s）必须与目录名（%s）一致" % (aid, dir_name)

    name = data.get("name")
    if not isinstance(name, str) or not name.strip():
        return None, "name 不能为空"
    name = name.strip()

    backend = data.get("backend")
    if not isinstance(backend, str) or not backend.strip():
        return None, "backend 不能为空"
    backend = backend.strip()
    if (os.path.isabs(backend) or re.match(r"^[A-Za-z]:", backend)
            or backend.startswith(("/", "\\"))):
        return None, "backend 必须是适配器目录内的相对路径：%r" % (backend,)
    full = os.path.abspath(os.path.join(directory, backend))
    real_dir = os.path.realpath(directory)
    real_full = os.path.realpath(full)
    try:
        inside = os.path.commonpath([real_dir, real_full]) == real_dir and real_full != real_dir
    except ValueError:
        inside = False
    if not inside:
        return None, "backend 越界：必须位于适配器目录内（%s）" % (backend,)
    if not os.path.isfile(full):
        return None, "backend 不存在：%s" % (backend,)

    subtitle = data.get("subtitle")
    subtitle = subtitle.strip() if isinstance(subtitle, str) else ""
    description = data.get("description")
    description = description.strip() if isinstance(description, str) else ""
    accent = data.get("accent")
    if not isinstance(accent, str) or not _ACCENT_RE.match(accent.strip()):
        accent = DEFAULT_ACCENT
    else:
        accent = accent.strip()
    noun = data.get("itemNoun")
    item_noun = noun.strip() if isinstance(noun, str) and noun.strip() else DEFAULT_ITEM_NOUN
    order = data.get("order")
    if isinstance(order, bool) or not isinstance(order, int):
        order = DEFAULT_ORDER

    return Adapter(
        id=aid,
        name=name,
        subtitle=subtitle,
        description=description,
        backend=full,
        accent=accent,
        item_noun=item_noun,
        order=order,
        dir=directory,
        manifest_path=os.path.join(directory, ADAPTER_MANIFEST_NAME),
    ), None


def load_adapter_dir(adapter_dir):
    """读取并校验一个适配器目录。返回 (Adapter | None, 错误 | None)。"""
    manifest = os.path.join(adapter_dir, ADAPTER_MANIFEST_NAME)
    if not os.path.isfile(manifest):
        return None, "缺少 adapter.json"
    try:
        with open(manifest, "r", encoding="utf-8-sig") as fh:
            data = json.load(fh)
    except (OSError, ValueError) as exc:
        return None, "adapter.json 无法解析：%s" % exc
    return validate_manifest(data, adapter_dir)


def scan_adapters(adapters_dir_path):
    """扫描适配器目录。

    返回 dict: {dir, exists, adapters:[Adapter 按 (order, name, id) 排序],
               errors:[{dir, message}], ignored:[目录名]}
    """
    result = {"dir": adapters_dir_path, "exists": False, "adapters": [], "errors": [],
              "ignored": []}
    if not adapters_dir_path or not os.path.isdir(adapters_dir_path):
        return result
    result["exists"] = True
    try:
        entries = list(os.scandir(adapters_dir_path))
    except OSError as exc:
        result["errors"].append({"dir": adapters_dir_path, "message": "无法读取适配器目录：%s" % exc})
        return result

    candidates = []
    for entry in entries:
        try:
            is_dir = entry.is_dir()
        except OSError:
            is_dir = False
        if not is_dir:
            continue
        if entry.name.startswith("_"):
            result["ignored"].append(entry.name)
            continue
        if not os.path.isfile(os.path.join(entry.path, ADAPTER_MANIFEST_NAME)):
            result["ignored"].append(entry.name)
            continue
        candidates.append(entry)

    seen = set()
    adapters = []
    for entry in sorted(candidates, key=lambda e: e.name.lower()):
        adapter, err = load_adapter_dir(entry.path)
        if adapter is None:
            result["errors"].append({"dir": entry.name, "message": err})
            continue
        if adapter.id in seen:
            result["errors"].append({"dir": entry.name, "message": "重复的适配器 id：%s" % adapter.id})
            continue
        seen.add(adapter.id)
        adapters.append(adapter)

    adapters.sort(key=lambda a: (a.order, a.name.lower(), a.id))
    result["adapters"] = adapters
    return result


def resolve_adapter_root(adapter_id, env=None):
    """每个适配器的 profile 根目录。

    * MULTIOPEN_ROOT 设置时：<MULTIOPEN_ROOT>\\<adapter.id>
    * 否则旧 CHATGPT_MULTI_ROOT 仅映射到 chatgpt（其值直接作为 chatgpt 的 root，测试兼容）
    * 否则 %LOCALAPPDATA%\\MultiOpen\\profiles\\<adapter.id>
    """
    env = os.environ if env is None else env
    aid = str(adapter_id or "").strip()
    if not aid:
        raise ValueError("adapter_id 不能为空")
    base = env.get(PROFILES_ROOT_ENV)
    if base is not None and str(base).strip():
        text = str(base).strip()
        if env is os.environ:
            text = os.path.expandvars(text)
        return os.path.abspath(os.path.join(os.path.expanduser(text), aid))
    if aid == LEGACY_ADAPTER_ID:
        legacy = env.get(LEGACY_CHATGPT_ROOT_ENV)
        if legacy is not None and str(legacy).strip():
            text = str(legacy).strip()
            if env is os.environ:
                text = os.path.expandvars(text)
            return os.path.abspath(os.path.expanduser(text))
    local = env.get("LOCALAPPDATA")
    if not local:
        home = env.get("USERPROFILE") or os.path.expanduser("~")
        local = os.path.join(home, "AppData", "Local")
    return os.path.abspath(os.path.join(local, *DEFAULT_PROFILES_DIR_PARTS, aid))


def minimize_flag(env=None):
    """测试环境是否要求后台最小化启动（新变量优先，兼容旧变量）。"""
    env = os.environ if env is None else env
    for key in (MINIMIZE_ENV, LEGACY_MINIMIZE_ENV):
        if str(env.get(key, "") or "").strip() == "1":
            return True
    return False


def adapters_summary(count):
    """底部“已加载 N 个应用适配器”文案。"""
    return "已加载 %d 个应用适配器" % int(count)
