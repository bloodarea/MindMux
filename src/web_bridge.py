# -*- coding: utf-8 -*-
"""MindMux 本地桥接服务（HTTP JSON API），供 React 前端调用。

Tauri 外壳启动本服务（开发时直接跑本脚本；分发时跑 PyInstaller 打出的
``mindmux-bridge.exe``），前端通过 Tauri 命令 ``api_request`` 间接访问，
浏览器里单独调试前端时则走 Vite 代理的 ``/api``。

所有业务逻辑复用 ``ui_model`` / ``adapter_model`` / 适配器的 launcher.ps1，
本文件只做「路由 + JSON 序列化 + 统一错误结构」，不复制校验与安全护栏。

运行：
    python src/web_bridge.py --port 17890
"""

from __future__ import annotations

import argparse
import os
import sys
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import adapter_model  # noqa: E402
import ui_model as model  # noqa: E402
import updater  # noqa: E402
from ui_model import BackendClient, BackendError  # noqa: E402

from flask import Flask, jsonify, request  # noqa: E402


# ---------------------------------------------------------------------------
# 辅助
# ---------------------------------------------------------------------------

def _install_env() -> dict:
    """当前进程环境；MINDMUX_* 变量由外壳或调用方传入。"""
    return os.environ


def _adapters_dir() -> str:
    return adapter_model.adapters_dir(_install_env())


def _scan_adapters():
    return adapter_model.scan_adapters(_adapters_dir())


def _find_adapter(adapter_id: str):
    for item in _scan_adapters()["adapters"]:
        if item.id == adapter_id:
            return item
    return None


def _client(adapter) -> BackendClient:
    return BackendClient(adapter=adapter)


def _error(exc, app_name: str = "") -> dict:
    """把 BackendError / LabelError / 普通异常统一成前端可展示的结构。"""
    if isinstance(exc, BackendError):
        message = exc.message or exc.raw or ""
        return {
            "code": exc.code,
            "message": message,
            "friendly": model.friendly_error(exc.code, app_name),
            "detail": model.error_detail(exc.code, message),
        }
    if isinstance(exc, model.LabelError):
        return {
            "code": "invalid_name",
            "message": str(exc),
            "friendly": str(exc),
            "detail": "",
        }
    if isinstance(exc, model.InvalidProfileId):
        return {
            "code": "invalid_profile_id",
            "message": str(exc),
            "friendly": "实例标识不合法，请刷新列表后重试。",
            "detail": "",
        }
    return {
        "code": "unknown",
        "message": str(exc),
        "friendly": "操作失败，请稍后重试。",
        "detail": str(exc),
    }


def _adapter_payload(adapter) -> dict:
    return {
        "id": adapter.id,
        "name": adapter.name,
        "subtitle": adapter.subtitle,
        "description": adapter.description,
        "accent": adapter.accent,
        "itemNoun": adapter.item_noun,
        "order": adapter.order,
    }


def _view_payload(view: dict) -> dict:
    return {
        "state": view.get("state", "pending"),
        "pillText": view.get("pill_text", ""),
        "pillLevel": view.get("pill_level", "pending"),
        "canOpen": bool(view.get("can_open")),
        "canCreate": bool(view.get("can_create")),
        "notices": [
            {"level": item.get("level", "info"), "text": item.get("text", "")}
            for item in (view.get("notices") or [])
        ],
    }


def _adapter_missing(adapter_id: str) -> dict:
    return {
        "ok": False,
        "error": {
            "code": "adapter_not_found",
            "message": "找不到了适配器：%s" % adapter_id,
            "friendly": "找不到该应用适配器，可能已被移除。请重新扫描适配器目录后重试。",
            "detail": "adapter id: %s" % adapter_id,
        },
    }


# ---------------------------------------------------------------------------
# Flask 应用
# ---------------------------------------------------------------------------

def create_app() -> Flask:
    app = Flask(__name__)
    try:
        app.json.ensure_ascii = False
    except Exception:
        pass

    @app.after_request
    def _cors(resp):
        # 生产路径是 Tauri IPC 转发（同源），不需要 CORS；
        # 只为 Vite 调试页（localhost:3000）保留跨端口访问许可。
        origin = request.headers.get("Origin", "")
        if origin in ("http://localhost:3000", "http://127.0.0.1:3000"):
            resp.headers["Access-Control-Allow-Origin"] = origin
            resp.headers["Access-Control-Allow-Methods"] = "GET,POST,PATCH,DELETE,OPTIONS"
            resp.headers["Access-Control-Allow-Headers"] = "Content-Type"
        resp.headers.setdefault("Cache-Control", "no-store")
        return resp

    def _json_error(code, message, friendly):
        # 与成功响应保持同一约定：HTTP 200 + {ok:false, error}，方便外壳与前端统一处理
        return jsonify({"ok": False, "error": {
            "code": code, "message": message, "friendly": friendly, "detail": "",
        }})

    @app.errorhandler(404)
    def _not_found(_error):
        return _json_error("not_found", "接口不存在", "请求的操作不存在，请刷新界面后重试。")

    @app.errorhandler(405)
    def _method_not_allowed(_error):
        return _json_error("method_not_allowed", "请求方法不允许", "不支持该操作，请刷新界面后重试。")

    @app.errorhandler(500)
    def _internal_error(_error):
        return _json_error("internal_error", "桥接服务内部错误", "后台服务异常，请稍后重试。")

    @app.before_request
    def _check_host():
        # 防 DNS rebinding：只接受本机主机名访问（Rust 与 Vite 代理都用 127.0.0.1）
        host = (request.host or "").split(":")[0].strip().lower()
        if host not in ("127.0.0.1", "localhost"):
            return jsonify({"ok": False, "error": {
                "code": "forbidden_host", "message": "仅允许本机访问",
                "friendly": "该服务仅允许本机访问。", "detail": "",
            }}), 403
        return None

    @app.get("/api/health")
    def health():
        return jsonify({"ok": True, "app": model.APP_TITLE})

    # -- 版本与自助升级（只由用户触发访问外网；替换/回滚在启动器里做） ----------
    def _update_error(exc):
        if isinstance(exc, updater.UpdateError):
            return jsonify({"ok": False, "error": {
                "code": exc.code, "message": exc.message,
                "friendly": exc.message, "detail": "",
            }})
        traceback.print_exc()
        return jsonify({"ok": False, "error": {
            "code": "update_failed", "message": str(exc),
            "friendly": "更新操作失败，请稍后重试。", "detail": str(exc),
        }})

    @app.get("/api/version")
    def version():
        return jsonify({"ok": True, **updater.version_info()})

    @app.get("/api/update/status")
    def update_status():
        return jsonify(updater.update_status())

    @app.get("/api/update/check")
    def update_check():
        force = str(request.args.get("force", "")).strip().lower() in ("1", "true")
        try:
            return jsonify(updater.check_update(force))
        except Exception as exc:  # noqa: BLE001
            return _update_error(exc)

    @app.post("/api/update/prepare")
    def update_prepare():
        try:
            return jsonify(updater.prepare_update())
        except Exception as exc:  # noqa: BLE001
            return _update_error(exc)

    @app.post("/api/update/apply")
    def update_apply():
        try:
            return jsonify(updater.apply_update())
        except Exception as exc:  # noqa: BLE001
            return _update_error(exc)

    # -- 适配器 ------------------------------------------------------------
    @app.get("/api/adapters")
    def adapters():
        try:
            scan = _scan_adapters()
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            return jsonify({
                "ok": False, "adapters": [], "errors": [],
                "adaptersDir": _adapters_dir(), "adaptersMissing": False,
                "error": _error(exc),
            })
        return jsonify({
            "ok": True,
            "adapters": [_adapter_payload(a) for a in scan["adapters"]],
            "errors": scan["errors"],
            "adaptersDir": _adapters_dir(),
            "adaptersMissing": not scan["exists"],
        })

    @app.get("/api/adapters/<adapter_id>/doctor")
    def doctor(adapter_id: str):
        adapter = _find_adapter(adapter_id)
        if adapter is None:
            missing = _adapter_missing(adapter_id)
            pending = model.classify_doctor(pending=True, app_name=adapter_id)
            missing["view"] = _view_payload(pending)
            return jsonify(missing)
        try:
            payload = _client(adapter).doctor()
            view = model.classify_doctor(payload, app_name=adapter.name)
            return jsonify({"ok": True, "view": _view_payload(view)})
        except BackendError as exc:
            view = model.classify_doctor(error=exc, app_name=adapter.name)
            return jsonify({"ok": False, "view": _view_payload(view),
                            "error": _error(exc, adapter.name)})
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            view = model.classify_doctor(error=exc, app_name=adapter.name)
            return jsonify({"ok": False, "view": _view_payload(view),
                            "error": _error(exc, adapter.name)})

    # -- 实例列表 / 操作 ----------------------------------------------------
    @app.get("/api/adapters/<adapter_id>/profiles")
    def profiles(adapter_id: str):
        adapter = _find_adapter(adapter_id)
        if adapter is None:
            payload = _adapter_missing(adapter_id)
            payload.update({"root": "", "profiles": [], "metas": {},
                            "summary": model.summarize_profiles([]),
                            "defaultInstance": None})
            return jsonify(payload)
        client = _client(adapter)
        try:
            listed = client.list_profiles()
        except BackendError as exc:
            return jsonify({"ok": False, "root": client.root, "profiles": [], "metas": {},
                            "summary": model.summarize_profiles([]),
                            "defaultInstance": None,
                            "error": _error(exc, adapter.name)})
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            return jsonify({"ok": False, "root": client.root, "profiles": [], "metas": {},
                            "summary": model.summarize_profiles([]),
                            "defaultInstance": None,
                            "error": _error(exc, adapter.name)})
        raw = listed.get("profiles") if isinstance(listed, dict) else []
        managed, metas = model.load_managed_profiles(client.root, raw if isinstance(raw, list) else [])
        default_raw = listed.get("default") if isinstance(listed, dict) else None
        default_instance = None
        if isinstance(default_raw, dict):
            default_instance = {
                "running": bool(default_raw.get("running")),
                "pid": default_raw.get("pid"),
                "loggedIn": bool(default_raw.get("loggedIn")),
            }
        return jsonify({"ok": True, "root": client.root, "profiles": managed,
                        "metas": metas, "summary": model.summarize_profiles(managed),
                        "defaultInstance": default_instance})

    @app.post("/api/adapters/<adapter_id>/default/open")
    def open_default_instance(adapter_id: str):
        """打开/唤起系统原版 ChatGPT（只走系统 AUMID，不读写它的数据目录）。"""
        adapter = _find_adapter(adapter_id)
        if adapter is None:
            return jsonify(_adapter_missing(adapter_id))
        client = _client(adapter)
        if not hasattr(client, "launch_default"):
            return jsonify({"ok": False, "error": {
                "code": "unsupported_action", "message": "adapter does not support default instance",
                "friendly": "该应用适配器不支持打开系统默认实例。", "detail": "",
            }})
        try:
            result = client.launch_default()
            return jsonify({"ok": True, "status": result.get("status", "launched"),
                            "aumid": result.get("aumid")})
        except BackendError as exc:
            return jsonify({"ok": False, "error": _error(exc, adapter.name)})
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            return jsonify({"ok": False, "error": _error(exc, adapter.name)})

    @app.post("/api/adapters/<adapter_id>/profiles")
    def create_profile(adapter_id: str):
        adapter = _find_adapter(adapter_id)
        if adapter is None:
            return jsonify(_adapter_missing(adapter_id))
        data = request.get_json(silent=True) or {}
        launch = bool(data.get("launch"))
        try:
            label = model.validate_label(data.get("label", ""))
        except model.LabelError as exc:
            return jsonify({"ok": False, "error": _error(exc)})
        client = _client(adapter)
        try:
            listed = client.list_profiles()
        except BackendError as exc:
            return jsonify({"ok": False, "error": _error(exc, adapter.name)})
        raw = listed.get("profiles") if isinstance(listed, dict) else []
        existing = model.collect_existing_ids(client.root, raw if isinstance(raw, list) else [])
        try:
            pid = model.generate_profile_id(existing)
        except Exception as exc:  # noqa: BLE001
            return jsonify({"ok": False, "error": _error(exc)})
        try:
            client.prepare(pid)
        except BackendError as exc:
            return jsonify({"ok": False, "error": _error(exc, adapter.name)})
        try:
            model.write_profile_meta(client.root, pid, model.new_profile_meta(label))
        except Exception as exc:  # noqa: BLE001
            # 与旧界面一致：元数据写入失败必须回滚刚建出的东西
            try:
                model.remove_profile_meta(client.root, pid)
            except Exception:
                pass
            try:
                client.remove(pid)
            except Exception:
                pass
            detail = model.error_detail("metadata_failed", str(exc))
            return jsonify({"ok": False, "error": {
                "code": "metadata_failed",
                "message": str(exc),
                "friendly": model.friendly_error("metadata_failed", adapter.name),
                "detail": detail,
            }})
        launch_result = None
        if launch:
            try:
                result = client.launch(pid)
                launch_result = {
                    "ok": True,
                    "status": result.get("status", "started"),
                    "pid": result.get("pid"),
                    "verified": bool(result.get("verified")),
                    "name": pid,
                }
            except BackendError as exc:
                launch_result = {"ok": False, "error": _error(exc, adapter.name)}
            except Exception as exc:  # noqa: BLE001
                traceback.print_exc()
                launch_result = {"ok": False, "error": _error(exc, adapter.name)}
        return jsonify({"ok": True, "pid": pid, "label": label, "launch": launch_result})

    @app.post("/api/adapters/<adapter_id>/profiles/<pid>/open")
    def open_profile(adapter_id: str, pid: str):
        adapter = _find_adapter(adapter_id)
        if adapter is None:
            return jsonify(_adapter_missing(adapter_id))
        if not model.is_valid_profile_id(pid):
            return jsonify({"ok": False, "error": _error(model.InvalidProfileId(pid))})
        client = _client(adapter)
        try:
            result = client.launch(pid)
            return jsonify({"ok": True, "status": result.get("status", "started"),
                            "pid": result.get("pid"), "verified": bool(result.get("verified")),
                            "name": pid})
        except BackendError as exc:
            return jsonify({"ok": False, "error": _error(exc, adapter.name)})
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            return jsonify({"ok": False, "error": _error(exc, adapter.name)})

    @app.post("/api/adapters/<adapter_id>/profiles/<pid>/stop")
    def stop_profile(adapter_id: str, pid: str):
        adapter = _find_adapter(adapter_id)
        if adapter is None:
            return jsonify(_adapter_missing(adapter_id))
        if not model.is_valid_profile_id(pid):
            return jsonify({"ok": False, "error": _error(model.InvalidProfileId(pid))})
        try:
            result = _client(adapter).stop(pid)
            return jsonify({"ok": True, "status": result.get("status", ""),
                            "stopped": bool(result.get("stopped")), "name": pid})
        except BackendError as exc:
            return jsonify({"ok": False, "error": _error(exc, adapter.name)})
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            return jsonify({"ok": False, "error": _error(exc, adapter.name)})

    @app.delete("/api/adapters/<adapter_id>/profiles/<pid>")
    def remove_profile(adapter_id: str, pid: str):
        adapter = _find_adapter(adapter_id)
        if adapter is None:
            return jsonify(_adapter_missing(adapter_id))
        if not model.is_valid_profile_id(pid):
            return jsonify({"ok": False, "error": _error(model.InvalidProfileId(pid))})
        client = _client(adapter)
        try:
            result = client.remove(pid)
        except BackendError as exc:
            return jsonify({"ok": False, "error": _error(exc, adapter.name)})
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            return jsonify({"ok": False, "error": _error(exc, adapter.name)})
        try:
            model.remove_profile_meta(client.root, pid)
        except Exception:
            pass
        return jsonify({"ok": True, "status": result.get("status", ""), "name": pid})

    @app.patch("/api/adapters/<adapter_id>/profiles/<pid>")
    def rename_profile(adapter_id: str, pid: str):
        adapter = _find_adapter(adapter_id)
        if adapter is None:
            return jsonify(_adapter_missing(adapter_id))
        data = request.get_json(silent=True) or {}
        client = _client(adapter)
        try:
            meta = model.rename_profile_meta(client.root, pid, data.get("label", ""))
            return jsonify({"ok": True, "meta": meta})
        except (model.LabelError, model.InvalidProfileId) as exc:
            return jsonify({"ok": False, "error": _error(exc)})
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            return jsonify({"ok": False, "error": _error(exc, adapter.name)})

    # -- 打开目录 ------------------------------------------------------------
    @app.post("/api/open-dir")
    def open_dir():
        data = request.get_json(silent=True) or {}
        kind = data.get("kind")
        adapter_id = data.get("adapterId")
        path = ""
        try:
            if kind == "adapters":
                path = _adapters_dir()
            else:
                adapter = _find_adapter(str(adapter_id or ""))
                if adapter is None:
                    return jsonify(_adapter_missing(str(adapter_id or "")))
                client = _client(adapter)
                if kind == "root":
                    path = client.root
                elif kind == "profile":
                    pid = str(data.get("pid") or "")
                    if not model.is_valid_profile_id(pid):
                        raise model.InvalidProfileId(pid)
                    path = os.path.join(client.root, pid)
                else:
                    return jsonify({"ok": False, "error": {
                        "code": "invalid_request", "message": "未知目录类型：%r" % (kind,),
                        "friendly": "未知的目录类型。", "detail": "",
                    }})
            if not os.path.isdir(path):
                return jsonify({"ok": False, "error": {
                    "code": "dir_not_found", "message": "目录不存在：%s" % path,
                    "friendly": "找不到该目录，可能已被删除或移动。请刷新列表后重试。",
                    "detail": path,
                }})
            try:
                os.startfile(path)  # type: ignore[attr-defined]
            except AttributeError:
                return jsonify({"ok": True, "path": path})
            except OSError as exc:
                return jsonify({"ok": False, "error": {
                    "code": "open_dir_failed", "message": str(exc),
                    "friendly": "无法打开目录：%s" % exc, "detail": path,
                }})
            return jsonify({"ok": True, "path": path})
        except (model.InvalidProfileId, model.LabelError) as exc:
            return jsonify({"ok": False, "error": _error(exc)})
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            return jsonify({"ok": False, "error": _error(exc)})

    return app


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="MindMux 本地桥接服务")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=17890)
    args = parser.parse_args(argv)
    try:
        updater.record_startup_success()
    except Exception:
        traceback.print_exc()
    app = create_app()
    print("MINDMUX_BRIDGE_READY http://%s:%d" % (args.host, args.port), flush=True)
    app.run(host=args.host, port=args.port, threaded=True, debug=False, use_reloader=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
