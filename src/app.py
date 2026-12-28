# -*- coding: utf-8 -*-
"""多开助手 —— Tkinter 图形界面（中文，多应用适配器工作台）。

* 应用适配器来自 adapters/<id>/adapter.json（见 adapter_model.py）；首版内置 ChatGPT。
* 每个适配器拥有独立的 profile 根目录、BackendClient、doctor/list 缓存与进行中操作。
* 后台调用全部在守护线程中执行，完成后经 root.after 回到 Tk 主线程更新界面。

运行时只依赖 Python 标准库 + Tkinter；图标由 src/make_icon.py 用 Pillow 预先生成。
"""

from __future__ import annotations

import os
import sys
import threading
import traceback

import tkinter as tk
from tkinter import font as tkfont

import adapter_model
import ui_model as model
from ui_model import BackendClient, BackendError

# ---------------------------------------------------------------------------
# 配色 / 字体
# ---------------------------------------------------------------------------

C = {
    "bg": "#F4F6F8",
    "surface": "#FFFFFF",
    "border": "#E3E6EB",
    "border_strong": "#D5DAE1",
    "ink": "#12243A",
    "ink_soft": "#5A6B7E",
    "ink_mute": "#8A97A6",
    "header": "#0F2137",
    "chip": "#1C3854",
    "teal": "#10A37F",
    "teal_hover": "#0E8F70",
    "teal_dark": "#0B6B53",
    "teal_soft": "#E6F4EF",
    "danger": "#D64545",
    "danger_hover": "#BF3A3A",
    "footer": "#EBEEF2",
}

FONT_FAMILY = None
_FONT_CANDIDATES = ("Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI", "TkDefaultFont")

_BUTTON_KINDS = {
    "primary": {
        "fill": "#10A37F",
        "hover": "#0E8F70",
        "fg": "#FFFFFF",
        "border": "",
        "disabled_fill": "#A9D8CB",
        "disabled_fg": "#F4FAF8",
    },
    "secondary": {
        "fill": "#FFFFFF",
        "hover": "#F1F4F7",
        "fg": "#12243A",
        "border": "#D5DAE1",
        "disabled_fill": "#F5F6F8",
        "disabled_fg": "#A9B3BF",
    },
    "ghost-dark": {
        "fill": "#1C3854",
        "hover": "#27486A",
        "fg": "#E8F0F8",
        "border": "#2F5375",
        "disabled_fill": "#1C3854",
        "disabled_fg": "#7E93A8",
    },
    "danger": {
        "fill": "#D64545",
        "hover": "#BF3A3A",
        "fg": "#FFFFFF",
        "border": "",
        "disabled_fill": "#E8B4B4",
        "disabled_fg": "#FBF0F0",
    },
    "link": {
        "fill": "#FFFFFF",
        "hover": "#EEF1F4",
        "fg": "#5A6B7E",
        "border": "",
        "disabled_fill": "#FFFFFF",
        "disabled_fg": "#B4BEC9",
    },
}

_NOTICE_PALETTE = {
    "error": ("#FDECEC", "#A12626", "#F3C4C4", "✕"),
    "warning": ("#FFF6E5", "#8A5A00", "#F0D9A8", "!"),
    "success": ("#E8F5F0", "#0B6B53", "#BEE3D5", "✓"),
    "info": ("#EAF2FB", "#1D4F86", "#C6DAF1", "i"),
}


def init_font_family(root):
    global FONT_FAMILY
    if FONT_FAMILY:
        return FONT_FAMILY
    try:
        families = set(tkfont.families(root))
    except tk.TclError:
        families = set()
    for name in _FONT_CANDIDATES:
        if name in families:
            FONT_FAMILY = name
            break
    if not FONT_FAMILY:
        FONT_FAMILY = "Segoe UI"
    return FONT_FAMILY


def F(size=10, bold=False):
    return (FONT_FAMILY or "Microsoft YaHei UI", int(size), "bold" if bold else "normal")


def _widget_bg(master, fallback=None):
    try:
        return master.cget("bg")
    except (tk.TclError, AttributeError):
        return fallback or C["bg"]


# ---------------------------------------------------------------------------
# 自绘控件：圆角按钮 / 状态胶囊 / 适配器 chip
# ---------------------------------------------------------------------------

def _round_rect(canvas, x1, y1, x2, y2, r, **kwargs):
    r = max(0.0, min(float(r), (x2 - x1) / 2.0, (y2 - y1) / 2.0))
    pts = [
        x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r,
        x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
        x1, y2, x1, y2 - r, x1, y1 + r, x1, y1,
    ]
    return canvas.create_polygon(pts, smooth=True, **kwargs)


class RoundButton(tk.Canvas):
    """圆角按钮（Canvas 自绘），支持悬停/禁用/动态文案。"""

    def __init__(self, master, text="", command=None, kind="primary", font=None,
                 padx=16, height=36, radius=None, min_width=None, bg=None):
        self._parent_bg = bg or _widget_bg(master)
        super().__init__(master, bg=self._parent_bg, highlightthickness=0, bd=0,
                         width=8, height=height, cursor="hand2", takefocus=1)
        self._kind = kind
        self._text = text
        self._command = command
        self._padx = int(padx)
        self._height = int(height)
        self._radius = radius
        self._min_width = int(min_width or 0)
        self._font_obj = tkfont.Font(root=self, font=font or F(10))
        self._enabled = True
        self._hover = False
        self._pressed = False
        self._palette = _BUTTON_KINDS.get(kind, _BUTTON_KINDS["secondary"])
        self.bind("<Button-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<KeyPress-space>", self._on_key)
        self.bind("<KeyPress-Return>", self._on_key)
        self._redraw()

    def _state_colors(self):
        pal = self._palette
        if not self._enabled:
            return pal["disabled_fill"], pal["disabled_fg"]
        if self._hover or self._pressed:
            return pal["hover"], pal["fg"]
        return pal["fill"], pal["fg"]

    def _redraw(self):
        self.delete("all")
        width = max(self._font_obj.measure(self._text) + 2 * self._padx, self._min_width, 8)
        height = self._height
        self.configure(width=width, height=height)
        fill, fg = self._state_colors()
        radius = (height / 2.0) if self._radius is None else min(float(self._radius), height / 2.0)
        border = self._palette["border"]
        if border and self._enabled:
            _round_rect(self, 1, 1, width - 1, height - 1, max(1.0, radius - 1),
                        fill=fill, outline=border)
        else:
            _round_rect(self, 0, 0, width, height, radius, fill=fill, outline=fill)
        self.create_text(width / 2.0, height / 2.0, text=self._text, fill=fg, font=self._font_obj)
        self.configure(cursor="hand2" if self._enabled else "")

    def _on_press(self, _event=None):
        if not self._enabled:
            return "break"
        self._pressed = True
        self._redraw()
        try:
            self.focus_set()
        except tk.TclError:
            pass
        return "break"

    def _on_release(self, event=None):
        if not self._enabled:
            self._pressed = False
            return "break"
        was_pressed = self._pressed
        self._pressed = False
        inside = True
        if event is not None:
            try:
                inside = 0 <= event.x <= self.winfo_width() and 0 <= event.y <= self.winfo_height()
            except tk.TclError:
                inside = False
        self._redraw()
        if was_pressed and inside:
            self.invoke()
        return "break"

    def _on_enter(self, _event=None):
        self._hover = True
        if self._enabled:
            self._redraw()

    def _on_leave(self, _event=None):
        self._hover = False
        self._pressed = False
        self._redraw()

    def _on_key(self, _event=None):
        if self._enabled:
            self.invoke()
        return "break"

    def invoke(self):
        if not self._enabled:
            return
        cmd = self._command
        if cmd is not None:
            cmd()

    def set_enabled(self, enabled):
        enabled = bool(enabled)
        if enabled == self._enabled:
            return
        self._enabled = enabled
        self._hover = False
        self._pressed = False
        self._redraw()

    def is_enabled(self):
        return self._enabled

    def set_text(self, text):
        if text == self._text:
            return
        self._text = text
        self._redraw()

    def set_command(self, command):
        self._command = command


class StatusPill(tk.Canvas):
    """头部包状态胶囊（圆点 + 文案：<应用名> 已安装 · vX / 未检测到 <应用名>）。"""

    LEVELS = {
        "pending": ("#1C3854", "#BFD9EE", "#8BB4D8"),
        "ok": ("#113A2E", "#7FE0BE", "#2ED3A3"),
        "warn": ("#3D3116", "#F3C56B", "#F5B942"),
        "error": ("#402020", "#F4A0A0", "#EF6B6B"),
    }

    def __init__(self, master, text="", level="pending", bg=None, font=None):
        super().__init__(master, bg=bg or _widget_bg(master), highlightthickness=0, bd=0,
                         width=8, height=32)
        self._font = tkfont.Font(root=self, font=font or F(9))
        self._text = text
        self._level = level
        self._redraw()

    def set(self, text, level):
        if text == self._text and level == self._level:
            return
        self._text = text
        self._level = level
        self._redraw()

    def _redraw(self):
        self.delete("all")
        fill, fg, dot = self.LEVELS.get(self._level, self.LEVELS["pending"])
        tw = self._font.measure(self._text)
        height = 32
        width = 12 + 8 + 6 + tw + 14
        _round_rect(self, 0, 0, width, height, height / 2.0, fill=fill, outline=fill)
        self.create_oval(12, height / 2.0 - 4, 20, height / 2.0 + 4, fill=dot, outline=dot)
        self.create_text(26, height / 2.0, text=self._text, fill=fg, font=self._font, anchor="w")
        self.configure(width=width, height=height)


class AdapterChip(tk.Canvas):
    """应用切换 chip：选中时用该适配器的 accent 色填充。"""

    def __init__(self, master, text, command=None, accent="#10A37F", selected=False,
                 bg=None, font=None):
        super().__init__(master, bg=bg or _widget_bg(master), highlightthickness=0, bd=0,
                         width=8, height=32, cursor="hand2", takefocus=1)
        self._text = text
        self._command = command
        self._accent = accent or "#10A37F"
        self._selected = bool(selected)
        self._hover = False
        self._font = tkfont.Font(root=self, font=font or F(9))
        self.bind("<Button-1>", self._on_click)
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self._redraw()

    def set_selected(self, selected):
        selected = bool(selected)
        if selected == self._selected:
            return
        self._selected = selected
        self._redraw()

    def is_selected(self):
        return self._selected

    def _on_click(self, _event=None):
        if self._command is not None:
            self._command()
        return "break"

    def _on_enter(self, _event=None):
        self._hover = True
        self._redraw()

    def _on_leave(self, _event=None):
        self._hover = False
        self._redraw()

    def _redraw(self):
        self.delete("all")
        tw = self._font.measure(self._text)
        height = 32
        width = 14 + 8 + 7 + tw + 16
        if self._selected:
            fill, fg, dot, border = self._accent, "#FFFFFF", "#FFFFFF", self._accent
        else:
            fill = "#F1F4F7" if self._hover else "#FFFFFF"
            fg, dot, border = C["ink"], self._accent, C["border_strong"]
        _round_rect(self, 0.5, 0.5, width - 0.5, height - 0.5, height / 2.0,
                    fill=fill, outline=border)
        self.create_oval(14, height / 2.0 - 4, 22, height / 2.0 + 4, fill=dot, outline=dot)
        self.create_text(29, height / 2.0, text=self._text, fill=fg, font=self._font, anchor="w")
        self.configure(width=width, height=height)


# ---------------------------------------------------------------------------
# 对话框
# ---------------------------------------------------------------------------

class AppDialog(tk.Toplevel):
    """对话框基类：模态、相对主窗口居中、登记到 app.dialogs。"""

    def __init__(self, app, title):
        super().__init__(app.root)
        self.app = app
        self._closed = False
        self.on_closed = None
        self.session = None
        self.withdraw()
        self.title(title)
        self.configure(bg=C["surface"])
        self.resizable(False, False)
        try:
            self.transient(app.root)
        except tk.TclError:
            pass
        self.protocol("WM_DELETE_WINDOW", self._attempt_close)
        self.bind("<Escape>", self._on_escape)
        app.dialogs.append(self)

    def _present(self):
        self.update_idletasks()
        w = self.winfo_reqwidth()
        h = self.winfo_reqheight()
        root = self.app.root
        try:
            px, py = root.winfo_rootx(), root.winfo_rooty()
            pw, ph = root.winfo_width(), root.winfo_height()
        except tk.TclError:
            px = py = pw = ph = 0
        x = px + max(0, (pw - w) // 2)
        y = py + max(0, (ph - h) // 2)
        try:
            sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
            x = max(8, min(x, sw - w - 8))
            y = max(8, min(y, sh - h - 48))
        except tk.TclError:
            pass
        self.geometry("+%d+%d" % (x, y))
        self.deiconify()
        self.lift()
        try:
            self.update()
            self.grab_set()
        except tk.TclError:
            pass
        try:
            self.focus_set()
        except tk.TclError:
            pass

    def _alive(self):
        if self._closed:
            return False
        try:
            return bool(self.winfo_exists())
        except tk.TclError:
            return False

    def _on_escape(self, _event=None):
        self._attempt_close()
        return "break"

    def _attempt_close(self):
        self.close()

    def close(self):
        if self._closed:
            return
        self._closed = True
        try:
            self.grab_release()
        except tk.TclError:
            pass
        try:
            self.destroy()
        except tk.TclError:
            pass
        try:
            self.app.dialogs.remove(self)
        except ValueError:
            pass
        cb = self.on_closed
        if cb is not None:
            try:
                cb()
            except Exception:
                traceback.print_exc()


class InputDialog(AppDialog):
    """新建 / 重命名 输入框对话框。"""

    def __init__(self, app, title, heading, hint, initial="", submit_text="确定",
                 submit2_text=None, on_submit=None):
        super().__init__(app, title)
        self.on_submit = on_submit
        self.pid = None
        self._busy = False

        outer = tk.Frame(self, bg=C["surface"])
        outer.pack(fill="both", expand=True, padx=24, pady=20)

        tk.Label(outer, text=heading, font=F(15, True), fg=C["ink"], bg=C["surface"]).pack(anchor="w")
        tk.Label(outer, text=hint, font=F(9), fg=C["ink_soft"], bg=C["surface"],
                 wraplength=430, justify="left").pack(anchor="w", pady=(6, 14))

        row = tk.Frame(outer, bg=C["surface"])
        row.pack(fill="x")
        tk.Label(row, text="显示名称", font=F(9), fg=C["ink_soft"], bg=C["surface"]).pack(side="left")
        self.counter = tk.Label(row, text="0/%d" % model.LABEL_MAX_LEN, font=F(8),
                                fg=C["ink_mute"], bg=C["surface"])
        self.counter.pack(side="right")

        self.entry_wrap = tk.Frame(outer, bg="#FFFFFF", highlightthickness=1,
                                   highlightbackground=C["border_strong"],
                                   highlightcolor=C["teal"], bd=0)
        self.entry_wrap.pack(fill="x", pady=(6, 0))
        self.var = tk.StringVar(master=self, value=initial)
        vcmd = (self.register(self._validate_len), "%P")
        self.entry = tk.Entry(self.entry_wrap, textvariable=self.var, relief="flat", bd=0,
                              bg="#FFFFFF", fg=C["ink"], insertbackground=C["ink"],
                              font=F(11), highlightthickness=0, width=36,
                              validate="key", validatecommand=vcmd)
        self.entry.pack(fill="x", padx=10, pady=8)
        self.entry.bind("<FocusIn>", lambda e: self.entry_wrap.configure(highlightbackground=C["teal"]))
        self.entry.bind("<FocusOut>", lambda e: self.entry_wrap.configure(highlightbackground=C["border_strong"]))
        self.var.trace_add("write", self._on_var_change)

        self.err = tk.Label(outer, text="", font=F(9), fg=C["danger"], bg=C["surface"],
                            wraplength=430, justify="left")
        self.err.pack(anchor="w", pady=(6, 0))
        self._on_var_change()

        btn_row = tk.Frame(outer, bg=C["surface"])
        btn_row.pack(fill="x", pady=(14, 0))
        self.status = tk.Label(btn_row, text="", font=F(9), fg=C["ink_soft"], bg=C["surface"])
        self.status.pack(side="left")

        self.btn_cancel = RoundButton(btn_row, text="取消", kind="link", command=self._cancel,
                                      padx=14, height=34)
        self.btn_cancel.pack(side="right")
        self.btn_submit = RoundButton(btn_row, text=submit_text, kind="primary",
                                      command=lambda: self._submit(True), padx=18, height=34,
                                      font=F(10, True))
        self.btn_submit.pack(side="right", padx=(0, 8))
        self.btn_submit2 = None
        if submit2_text:
            self.btn_submit2 = RoundButton(btn_row, text=submit2_text, kind="secondary",
                                           command=lambda: self._submit(False), padx=16, height=34)
            self.btn_submit2.pack(side="right", padx=(0, 8))

        self.bind("<Return>", self._on_enter)
        self.bind("<KP_Enter>", self._on_enter)

        self._present()
        try:
            self.entry.focus_set()
            self.entry.selection_range(0, "end")
            self.entry.icursor("end")
        except tk.TclError:
            pass

    def _validate_len(self, proposed):
        return len(proposed) <= model.LABEL_MAX_LEN

    def _on_var_change(self, *_args):
        try:
            self.counter.configure(text="%d/%d" % (len(self.var.get()), model.LABEL_MAX_LEN))
        except tk.TclError:
            pass

    def show_error(self, text):
        try:
            self.err.configure(text=text or "")
        except tk.TclError:
            pass

    def set_busy(self, text="正在处理…"):
        if self._busy:
            return
        self._busy = True
        try:
            self.entry.configure(state="disabled")
            self.status.configure(text=text or "")
            self.btn_submit.set_enabled(False)
            if self.btn_submit2 is not None:
                self.btn_submit2.set_enabled(False)
            self.btn_cancel.set_enabled(False)
            self.configure(cursor="watch")
        except tk.TclError:
            pass

    def clear_busy(self):
        if not self._busy:
            return
        self._busy = False
        try:
            self.entry.configure(state="normal")
            self.status.configure(text="")
            self.btn_submit.set_enabled(True)
            if self.btn_submit2 is not None:
                self.btn_submit2.set_enabled(True)
            self.btn_cancel.set_enabled(True)
            self.configure(cursor="")
        except tk.TclError:
            pass

    def _on_enter(self, _event=None):
        if not self._busy:
            self._submit(True)
        return "break"

    def _submit(self, then_launch=True):
        if self._busy or self._closed:
            return
        try:
            label = model.validate_label(self.var.get())
        except model.LabelError as exc:
            self.show_error(str(exc))
            return
        self.show_error("")
        if self.on_submit is not None:
            self.on_submit(self, label, bool(then_launch))

    def _cancel(self):
        if self._busy:
            return
        self.close()

    def _attempt_close(self):
        if self._busy:
            return
        self.close()


class ConfirmDialog(AppDialog):
    def __init__(self, app, title, heading, body_lines, confirm_text="确定",
                 cancel_text="取消", on_confirm=None, kind="primary", accent=None):
        super().__init__(app, title)
        self.on_confirm = on_confirm
        self._done = False
        accent_color = accent or (C["danger"] if kind == "danger" else C["teal"])
        tk.Frame(self, bg=accent_color, height=4).pack(fill="x")
        outer = tk.Frame(self, bg=C["surface"])
        outer.pack(fill="both", expand=True, padx=24, pady=18)
        tk.Label(outer, text=heading, font=F(15, True), fg=C["ink"], bg=C["surface"],
                 wraplength=430, justify="left").pack(anchor="w")
        for i, line in enumerate(body_lines or []):
            tk.Label(outer, text=line, font=F(10), fg=C["ink"] if i == 0 else C["ink_soft"],
                     bg=C["surface"], wraplength=430, justify="left").pack(
                anchor="w", pady=(10 if i == 0 else 6, 0))
        row = tk.Frame(outer, bg=C["surface"])
        row.pack(fill="x", pady=(18, 0))
        self.btn_cancel = RoundButton(row, text=cancel_text, kind="link", command=self._cancel,
                                      padx=14, height=34)
        self.btn_cancel.pack(side="right")
        self.btn_confirm = RoundButton(row, text=confirm_text, kind=kind,
                                       command=self._confirm, padx=18, height=34, font=F(10, True))
        self.btn_confirm.pack(side="right", padx=(0, 8))
        self.bind("<Return>", self._on_enter)
        self.bind("<KP_Enter>", self._on_enter)
        self._present()
        try:
            self.btn_confirm.focus_set()
        except tk.TclError:
            pass

    def _on_enter(self, _event=None):
        self._confirm()
        return "break"

    def _confirm(self):
        if self._done or self._closed:
            return
        self._done = True
        cb = self.on_confirm
        self.close()
        if cb is not None:
            cb()

    def _cancel(self):
        self.close()


class MessageDialog(AppDialog):
    def __init__(self, app, title, heading, message="", detail="", level="error",
                 button_text="确定"):
        super().__init__(app, title)
        accent = {"error": C["danger"], "warning": "#E8A317", "success": C["teal"],
                  "info": "#3B82F6"}.get(level, C["teal"])
        tk.Frame(self, bg=accent, height=4).pack(fill="x")
        outer = tk.Frame(self, bg=C["surface"])
        outer.pack(fill="both", expand=True, padx=24, pady=18)
        tk.Label(outer, text=heading, font=F(14, True), fg=C["ink"], bg=C["surface"],
                 wraplength=440, justify="left").pack(anchor="w")
        if message:
            tk.Label(outer, text=message, font=F(10), fg=C["ink"], bg=C["surface"],
                     wraplength=440, justify="left").pack(anchor="w", pady=(10, 0))
        if detail:
            box = tk.Frame(outer, bg="#F5F7FA")
            box.pack(fill="x", pady=(12, 0))
            tk.Label(box, text=detail, font=F(8), fg=C["ink_soft"], bg="#F5F7FA",
                     wraplength=420, justify="left").pack(anchor="w", padx=10, pady=8)
        row = tk.Frame(outer, bg=C["surface"])
        row.pack(fill="x", pady=(16, 0))
        self.btn_ok = RoundButton(row, text=button_text, kind="primary", command=self._ok,
                                  padx=22, height=34)
        self.btn_ok.pack(side="right")
        self.bind("<Return>", self._on_ok)
        self.bind("<KP_Enter>", self._on_ok)
        self._present()
        try:
            self.btn_ok.focus_set()
        except tk.TclError:
            pass

    def _on_ok(self, _event=None):
        self._ok()
        return "break"

    def _ok(self):
        self.close()


# ---------------------------------------------------------------------------
# 每个适配器的会话状态（互相独立，切换时保留缓存）
# ---------------------------------------------------------------------------

class AdapterSession:
    def __init__(self, adapter, client):
        self.adapter = adapter
        self.client = client
        self.doctor = None
        self.doctor_error = None
        self.doctor_pending = False
        self.doctor_loaded = False
        self.profiles = []
        self.metas = {}
        self.list_error = None
        self.list_loaded = False
        self.flash = None
        self.ops = {}
        self.rendered_state = None
        self.poll_inflight = False
        self.initial_started = False


# ---------------------------------------------------------------------------
# 主应用
# ---------------------------------------------------------------------------

class MultiOpenApp:
    def __init__(self, root, client=None, env=None, start_polling=True,
                 adapters_dir=None):
        self.root = root
        self._raw_env = env
        self._env = os.environ if env is None else env
        self._client_env = None if env is None else dict(env)
        init_font_family(root)

        root.title(model.APP_TITLE)
        root.configure(bg=C["bg"])
        root.minsize(860, 590)
        try:
            root.update_idletasks()
            sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
            w, h = 980, 690
            x = max(0, (sw - w) // 2)
            y = max(0, (sh - h) // 2 - 20)
            root.geometry("%dx%d+%d+%d" % (w, h, x, y))
        except tk.TclError:
            root.geometry("980x690")

        self._icon_photo = None
        self._apply_icon(root)

        # ---- 适配器 / 会话 ----
        self.adapters_dir = (os.path.abspath(adapters_dir) if adapters_dir
                             else adapter_model.adapters_dir(self._env))
        self.adapters = []
        self.adapter_errors = []
        self._adapters_missing = False
        self.sessions = {}
        self.session = None
        self._legacy_client_override = client
        self._adapter_chips = {}

        # ---- 通用状态 ----
        self.dialogs = []
        self._new_dialog = None
        self._rename_dialog = None
        self._closing = False
        self._cards = {}
        self._poll_after_id = None
        self._empty_btn = None
        self._overlay = None
        self._notice_labels = []
        self._notice_sig = None
        self._scrollbar_shown = False
        self._after_ids = set()
        self._menu = None
        self._rendered_no_session = None

        self._build_ui()
        self._scan_adapters_initial()
        self._refresh_all()

        root.protocol("WM_DELETE_WINDOW", self.on_close)
        try:
            root.bind_all("<MouseWheel>", self._on_mousewheel, add="+")
        except tk.TclError:
            pass

        if start_polling:
            self._schedule(60, self.start_initial_load)

    # ---- 只读便捷属性（当前会话） -----------------------------------------
    @property
    def profiles(self):
        return self.session.profiles if self.session is not None else []

    @property
    def metas(self):
        return self.session.metas if self.session is not None else {}

    @property
    def list_loaded(self):
        return bool(self.session.list_loaded) if self.session is not None else False

    @property
    def list_error(self):
        return self.session.list_error if self.session is not None else None

    @property
    def doctor(self):
        return self.session.doctor if self.session is not None else None

    @property
    def doctor_pending(self):
        return bool(self.session.doctor_pending) if self.session is not None else False

    @property
    def doctor_error(self):
        return self.session.doctor_error if self.session is not None else None

    @property
    def ops(self):
        return self.session.ops if self.session is not None else {}

    @property
    def _ops(self):
        return self.ops

    @property
    def flash(self):
        return self.session.flash if self.session is not None else None

    # ------------------------------------------------------------------ 图标
    def _apply_icon(self, win):
        try:
            ico = model.resource_path("assets/icon.ico")
            if os.path.isfile(ico):
                win.iconbitmap(default=ico)
        except tk.TclError:
            pass
        try:
            png = model.resource_path("assets/icon.png")
            if os.path.isfile(png):
                if self._icon_photo is None:
                    self._icon_photo = tk.PhotoImage(file=png)
                win.iconphoto(True, self._icon_photo)
        except tk.TclError:
            pass

    # ------------------------------------------------------------------ 构建 UI
    def _build_ui(self):
        self._build_header()
        self._build_adapter_bar()
        self._build_toolbar()
        self.notice_area = tk.Frame(self.root, bg=C["bg"])
        self.notice_area.pack(fill="x", padx=28)
        self.notice_area.bind("<Configure>", self._on_notice_configure)
        self._build_footer()
        self._build_list_area()

    def _build_header(self):
        header = tk.Frame(self.root, bg=C["header"], height=102)
        header.pack(fill="x", side="top")
        header.pack_propagate(False)
        inner = tk.Frame(header, bg=C["header"])
        inner.pack(fill="both", expand=True, padx=28, pady=(16, 14))
        left = tk.Frame(inner, bg=C["header"])
        left.pack(side="left", anchor="w")
        tk.Label(left, text=model.APP_TITLE, font=F(20, True), fg="#FFFFFF",
                 bg=C["header"]).pack(anchor="w")
        sub_row = tk.Frame(left, bg=C["header"])
        sub_row.pack(anchor="w", pady=(4, 0))
        tk.Label(sub_row, text=model.APP_SUBTITLE, font=F(10), fg="#A9BDD1",
                 bg=C["header"]).pack(side="left")
        tk.Label(sub_row, text=" 非官方本地工具 ", font=F(8), fg="#BFD9EE",
                 bg=C["chip"]).pack(side="left", padx=(12, 0))
        right = tk.Frame(inner, bg=C["header"])
        right.pack(side="right", anchor="e")
        self.pill = StatusPill(right, text=model.PILL_PENDING, level="pending", bg=C["header"])
        self.pill.pack(side="left", padx=(0, 10))
        self.btn_doctor = RoundButton(right, text="检查环境", kind="ghost-dark",
                                      command=self.check_doctor, padx=14, height=32,
                                      bg=C["header"])
        self.btn_doctor.pack(side="left")

    def _build_adapter_bar(self):
        bar = tk.Frame(self.root, bg="#FFFFFF", highlightbackground=C["border"],
                       highlightthickness=1, bd=0)
        bar.pack(fill="x", padx=28, pady=(12, 0))
        inner = tk.Frame(bar, bg="#FFFFFF")
        inner.pack(fill="x", padx=12, pady=8)
        tk.Label(inner, text="应用", font=F(9), fg=C["ink_mute"], bg="#FFFFFF").pack(
            side="left", padx=(2, 10))
        self.chips_frame = tk.Frame(inner, bg="#FFFFFF")
        self.chips_frame.pack(side="left")
        right = tk.Frame(inner, bg="#FFFFFF")
        right.pack(side="right")
        self.btn_adapters_dir = RoundButton(right, text="适配器目录", kind="secondary",
                                            command=self.open_adapters_dir, padx=10,
                                            height=30, font=F(9), bg="#FFFFFF")
        self.btn_adapters_dir.pack(side="right")
        self.btn_add_adapter = RoundButton(right, text="接入新应用", kind="secondary",
                                           command=self.show_add_adapter_hint, padx=10,
                                           height=30, font=F(9), bg="#FFFFFF")
        self.btn_add_adapter.pack(side="right", padx=(0, 6))
        self.btn_rescan = RoundButton(right, text="重新扫描", kind="secondary",
                                      command=self.rescan_adapters, padx=10, height=30,
                                      font=F(9), bg="#FFFFFF")
        self.btn_rescan.pack(side="right", padx=(0, 6))

    def _build_toolbar(self):
        bar = tk.Frame(self.root, bg=C["bg"])
        bar.pack(fill="x", padx=28, pady=(14, 10))
        left = tk.Frame(bar, bg=C["bg"])
        left.pack(side="left")
        self.lbl_stats = tk.Label(left, text="正在读取实例…", font=F(13, True), fg=C["ink"],
                                  bg=C["bg"])
        self.lbl_stats.pack(anchor="w")
        self.lbl_note = tk.Label(left, text="", font=F(8), fg=C["ink_mute"], bg=C["bg"])
        self.lbl_note.pack(anchor="w", pady=(3, 0))
        right = tk.Frame(bar, bg=C["bg"])
        right.pack(side="right")
        self.btn_new = RoundButton(right, text="＋ 新建实例", kind="primary",
                                   command=self.open_new_dialog, padx=18, height=38,
                                   font=F(10, True))
        self.btn_new.pack(side="right")
        self.btn_refresh = RoundButton(right, text="刷新", kind="secondary",
                                       command=self.manual_refresh, padx=16, height=38)
        self.btn_refresh.pack(side="right", padx=(0, 10))

    def _build_footer(self):
        footer_bg = C["footer"]
        footer = tk.Frame(self.root, bg=footer_bg, height=34)
        footer.pack(side="bottom", fill="x")
        footer.pack_propagate(False)
        tk.Frame(self.root, bg=C["border"], height=1).pack(side="bottom", fill="x")
        self.lbl_root = tk.Label(footer, text="数据目录：—", font=F(9), fg=C["ink_soft"],
                                 bg=footer_bg, anchor="w")
        self.lbl_root.pack(side="left", fill="x", expand=True, padx=(28, 8))
        self.lbl_activity = tk.Label(footer, text="就绪", font=F(9), fg=C["ink_soft"],
                                     bg=footer_bg, anchor="e")
        self.lbl_activity.pack(side="right", padx=(8, 28))
        self.lbl_adapters = tk.Label(footer, text=adapter_model.adapters_summary(0), font=F(9),
                                     fg=C["ink_soft"], bg=footer_bg, anchor="e")
        self.lbl_adapters.pack(side="right", padx=(8, 14))

    def _build_list_area(self):
        wrap = tk.Frame(self.root, bg=C["bg"])
        wrap.pack(fill="both", expand=True, padx=28, pady=(0, 10))
        self.list_wrap = wrap
        self.list_canvas = tk.Canvas(wrap, bg=C["bg"], highlightthickness=0, bd=0)
        self.list_scroll = tk.Scrollbar(wrap, orient="vertical", command=self.list_canvas.yview)
        self.list_canvas.configure(yscrollcommand=self.list_scroll.set)
        self.list_canvas.pack(side="left", fill="both", expand=True)
        self.items_inner = tk.Frame(self.list_canvas, bg=C["bg"])
        self._win_id = self.list_canvas.create_window((0, 0), window=self.items_inner, anchor="nw")
        self.items_inner.bind("<Configure>", self._on_inner_configure)
        self.list_canvas.bind("<Configure>", self._on_canvas_configure)

    # ------------------------------------------------------------------ after / 线程
    def _schedule(self, ms, fn):
        box = {}

        def run():
            self._after_ids.discard(box.get("id"))
            if self._closing:
                return
            try:
                fn()
            except Exception:
                traceback.print_exc()

        aid = self.root.after(int(ms), run)
        box["id"] = aid
        self._after_ids.add(aid)
        return aid

    def _post(self, fn):
        try:
            self.root.after(0, fn)
        except Exception:
            pass

    # ------------------------------------------------------------------ 滚动区
    def _on_canvas_configure(self, event):
        try:
            self.list_canvas.itemconfigure(self._win_id, width=event.width)
        except tk.TclError:
            return
        self._update_scrollbar()

    def _on_inner_configure(self, event):
        try:
            self.list_canvas.configure(scrollregion=(0, 0, event.width, event.height))
        except tk.TclError:
            return
        self._update_scrollbar()

    def _update_scrollbar(self):
        if self._closing:
            return
        try:
            need = self.items_inner.winfo_reqheight() > self.list_canvas.winfo_height() + 1
        except tk.TclError:
            return
        try:
            if need and not self._scrollbar_shown:
                self.list_scroll.pack(side="right", fill="y", before=self.list_canvas)
                self._scrollbar_shown = True
            elif not need and self._scrollbar_shown:
                self.list_scroll.pack_forget()
                self._scrollbar_shown = False
                self.list_canvas.yview_moveto(0)
        except tk.TclError:
            pass

    def _on_mousewheel(self, event):
        if self._closing or not self._scrollbar_shown:
            return
        try:
            w = self.root.winfo_containing(event.x_root, event.y_root)
        except Exception:
            w = None
        inside = False
        cur = w
        while cur is not None:
            if cur is self.list_wrap:
                inside = True
                break
            cur = getattr(cur, "master", None)
        if not inside:
            return
        delta = getattr(event, "delta", 0) or 0
        if delta == 0:
            return
        units = int(-delta / 120)
        if units == 0:
            units = -1 if delta > 0 else 1
        try:
            self.list_canvas.yview_scroll(units, "units")
        except tk.TclError:
            pass

    # ------------------------------------------------------------------ 适配器管理
    def _new_session(self, adapter):
        if self._legacy_client_override is not None:
            client = self._legacy_client_override
        else:
            client = BackendClient(adapter=adapter, env=self._client_env)
        return AdapterSession(adapter, client)

    def _ensure_session(self, adapter):
        s = self.sessions.get(adapter.id)
        if s is not None and s.adapter == adapter:
            return s
        s = self._new_session(adapter)
        self.sessions[adapter.id] = s
        return s

    def _scan_adapters_initial(self):
        scan = adapter_model.scan_adapters(self.adapters_dir)
        self.adapters = scan["adapters"]
        self.adapter_errors = scan["errors"]
        self._adapters_missing = not scan["exists"]
        self._rebuild_chips()
        if self.adapters:
            self.select_adapter(self.adapters[0].id, kick=False)
        else:
            self.session = None
            self._cards = {}

    def _rebuild_chips(self):
        for child in self.chips_frame.winfo_children():
            child.destroy()
        self._adapter_chips = {}
        if not self.adapters:
            tk.Label(self.chips_frame, text="（未发现适配器）", font=F(9), fg=C["ink_mute"],
                     bg="#FFFFFF").pack(side="left")
            return
        current_id = self.session.adapter.id if self.session is not None else None
        for adapter in self.adapters:
            chip = AdapterChip(self.chips_frame, text=adapter.name, accent=adapter.accent,
                               selected=(adapter.id == current_id),
                               command=lambda aid=adapter.id: self.select_adapter(aid))
            chip.pack(side="left", padx=(0, 8))
            self._adapter_chips[adapter.id] = chip

    def _sync_chips(self):
        current_id = self.session.adapter.id if self.session is not None else None
        for aid, chip in self._adapter_chips.items():
            try:
                chip.set_selected(aid == current_id)
            except tk.TclError:
                pass

    def select_adapter(self, adapter_id, kick=True):
        if self._closing:
            return
        adapter = None
        for item in self.adapters:
            if item.id == adapter_id:
                adapter = item
                break
        if adapter is None:
            return
        s = self._ensure_session(adapter)
        if s is self.session:
            if kick:
                self.refresh_list_op("正在刷新列表…")
            return
        self.session = s
        s.rendered_state = None
        self._cards = {}
        self._sync_chips()
        self._apply_adapter_texts()
        self._refresh_doctor_ui()
        self._render_profiles(force=True)
        self._refresh_toolbar()
        self._refresh_footer()
        self._refresh_buttons()
        if kick:
            self._begin_session_work(s)

    def _begin_session_work(self, s):
        if self._closing or s is not self.session:
            return
        s.initial_started = True
        self.check_doctor()
        if self._poll_after_id is None:
            self._schedule_poll(900)

    def start_initial_load(self):
        if self._closing:
            return
        s = self.session
        if s is None:
            return
        self._begin_session_work(s)

    def rescan_adapters(self):
        if self._closing:
            return
        scan = adapter_model.scan_adapters(self.adapters_dir)
        self.adapters = scan["adapters"]
        self.adapter_errors = scan["errors"]
        self._adapters_missing = not scan["exists"]
        old_sessions = self.sessions
        new_sessions = {}
        for a in self.adapters:
            prev = old_sessions.get(a.id)
            if prev is not None and prev.adapter == a:
                new_sessions[a.id] = prev
            else:
                new_sessions[a.id] = self._new_session(a)
        self.sessions = new_sessions
        current = self.session
        kept = current is not None and self.sessions.get(current.adapter.id) is current
        if not kept:
            self.session = None
        self._rebuild_chips()
        if self.session is not None:
            s = self.session
            s.rendered_state = None
            self._cards = {}
            self._sync_chips()
            self._apply_adapter_texts()
            self._refresh_doctor_ui()
            self._render_profiles(force=True)
            self._refresh_toolbar()
            self._refresh_footer()
            self._refresh_buttons()
            self._begin_session_work(s)
        elif self.adapters:
            self.select_adapter(self.adapters[0].id, kick=True)
        else:
            self.session = None
            self._cards = {}
            self._sync_chips()
            self._apply_adapter_texts()
            self._refresh_doctor_ui()
            self._render_profiles(force=True)
            self._refresh_toolbar()
            self._refresh_footer()
            self._refresh_buttons()

    def open_adapters_dir(self):
        if self._closing:
            return
        if not os.path.isdir(self.adapters_dir):
            MessageDialog(self, title="适配器目录", heading="未找到适配器目录",
                          message="路径：%s\n\n请确认 adapters 目录与程序（或项目根）位于同一位置，"
                                  "也可用环境变量 MULTIOPEN_ADAPTERS_DIR 指定。" % self.adapters_dir,
                          detail="", level="warning", button_text="知道了")
            return
        try:
            os.startfile(self.adapters_dir)  # type: ignore[attr-defined]
        except AttributeError:
            MessageDialog(self, title="适配器目录", heading="适配器目录",
                          message=self.adapters_dir, detail="", level="info", button_text="知道了")
        except OSError as exc:
            MessageDialog(self, title="适配器目录", heading="无法打开适配器目录",
                          message=str(exc), detail=self.adapters_dir, level="warning",
                          button_text="知道了")

    def show_add_adapter_hint(self):
        if self._closing:
            return
        message = (
            "在适配器目录中新建一个子目录（目录名即 adapter id，例如 myapp），"
            "放入 adapter.json 与后台脚本（backend），然后回到主界面点击「重新扫描」。\n\n"
            "adapter.json 必填：schema(=1)、id、name、backend；"
            "可选：subtitle、description、accent、itemNoun、order。\n"
            "backend 必须是该适配器目录内的相对路径且文件存在；以 _ 开头的目录会被忽略。\n\n"
            "适配器目录：\n%s" % self.adapters_dir
        )
        MessageDialog(self, title="接入新应用", heading="接入新应用",
                      message=message, detail="可参考 adapters\\_template\\adapter.json 示例。",
                      level="info", button_text="知道了")

    # ------------------------------------------------------------------ 渲染
    def _render_state_key(self):
        s = self.session
        if s is None:
            return ("no-adapters", len(self.adapters),
                    tuple((e.get("dir"), e.get("message")) for e in self.adapter_errors),
                    self._adapters_missing)
        if s.list_error is not None:
            return ("error", getattr(s.list_error, "code", ""),
                    getattr(s.list_error, "message", ""))
        if not s.list_loaded:
            return ("loading",)
        if not s.profiles:
            return ("empty",)
        sig = []
        for p in s.profiles:
            meta = s.metas.get(p.get("name")) or {}
            sig.append((p.get("name"), p.get("running"), p.get("pid"), p.get("loggedIn"),
                        meta.get("label")))
        return ("list", tuple(sig))

    def _render_profiles(self, force=False):
        s = self.session
        key = self._render_state_key()
        if s is None:
            if not force and key == self._rendered_no_session:
                return
            self._rendered_no_session = key
        else:
            if not force and key == s.rendered_state:
                return
            s.rendered_state = key
        for child in self.items_inner.winfo_children():
            child.destroy()
        self._cards = {}
        kind = key[0]
        if kind == "no-adapters":
            self._overlay_no_adapters()
        elif kind == "loading":
            self._overlay_loading()
        elif kind == "empty":
            self._overlay_empty(s)
        elif kind == "error":
            self._overlay_error(s.list_error, s)
        else:
            self._clear_overlay()
            for index, profile in enumerate(s.profiles):
                self._build_card(index, profile, s.metas.get(profile.get("name")))
        try:
            self.items_inner.update_idletasks()
            self.list_canvas.configure(scrollregion=(0, 0, self.items_inner.winfo_reqwidth(),
                                                     self.items_inner.winfo_reqheight()))
        except tk.TclError:
            pass
        self._update_scrollbar()
        self._refresh_toolbar()
        self._refresh_buttons()

    def _clear_overlay(self):
        self._empty_btn = None
        if self._overlay is not None:
            try:
                self._overlay.destroy()
            except tk.TclError:
                pass
            self._overlay = None

    def _new_overlay(self):
        self._clear_overlay()
        frame = tk.Frame(self.list_wrap, bg=C["bg"])
        frame.place(relx=0.5, rely=0.46, anchor="center")
        self._overlay = frame
        return frame

    def _overlay_loading(self):
        frame = self._new_overlay()
        tk.Label(frame, text="正在读取实例列表…", font=F(11), fg=C["ink_soft"],
                 bg=C["bg"]).pack()

    def _overlay_empty(self, s):
        frame = self._new_overlay()
        noun = s.adapter.item_noun or "实例"
        name = s.adapter.name
        icon = tk.Canvas(frame, width=76, height=76, bg=C["bg"], highlightthickness=0)
        icon.pack()
        icon.create_oval(2, 2, 74, 74, fill=C["teal_soft"], outline=C["teal_soft"])
        icon.create_text(38, 37, text="＋", fill=C["teal"], font=F(22, True))
        tk.Label(frame, text="还没有%s" % noun, font=F(17, True), fg=C["ink"],
                 bg=C["bg"]).pack(pady=(12, 0))
        tk.Label(frame, text="每个%s使用独立的本地数据，可同时打开多个 %s 窗口" % (noun, name),
                 font=F(10), fg=C["ink_soft"], bg=C["bg"]).pack(pady=(8, 0))
        self._empty_btn = RoundButton(frame, text="新建第一个%s" % noun, kind="primary",
                                      command=self.open_new_dialog, padx=22, height=40,
                                      font=F(10, True))
        self._empty_btn.pack(pady=(18, 0))

    def _overlay_error(self, err, s):
        frame = self._new_overlay()
        icon = tk.Canvas(frame, width=64, height=64, bg=C["bg"], highlightthickness=0)
        icon.pack()
        icon.create_oval(2, 2, 62, 62, fill="#FDECEC", outline="#FDECEC")
        icon.create_text(32, 31, text="!", fill=C["danger"], font=F(20, True))
        code = getattr(err, "code", "") or ""
        app_name = s.adapter.name if s is not None else ""
        tk.Label(frame, text="暂时无法读取实例列表", font=F(15, True), fg=C["ink"],
                 bg=C["bg"]).pack(pady=(10, 0))
        tk.Label(frame, text=model.friendly_error(code, app_name), font=F(10),
                 fg=C["ink_soft"], bg=C["bg"], wraplength=580, justify="center").pack(pady=(8, 0))
        detail = model.error_detail(code, getattr(err, "message", "") or getattr(err, "raw", ""))
        if detail:
            tk.Label(frame, text=detail, font=F(9), fg=C["ink_mute"], bg=C["bg"],
                     wraplength=580, justify="center").pack(pady=(4, 0))
        row = tk.Frame(frame, bg=C["bg"])
        row.pack(pady=(16, 0))
        RoundButton(row, text="重试", kind="primary", command=self.retry_all, padx=22,
                    height=38).pack(side="left", padx=(0, 10))
        RoundButton(row, text="检查环境", kind="secondary", command=self.check_doctor,
                    padx=18, height=38).pack(side="left")

    def _overlay_no_adapters(self):
        frame = self._new_overlay()
        icon = tk.Canvas(frame, width=64, height=64, bg=C["bg"], highlightthickness=0)
        icon.pack()
        icon.create_oval(2, 2, 62, 62, fill="#FDECEC", outline="#FDECEC")
        icon.create_text(32, 31, text="!", fill=C["danger"], font=F(20, True))
        tk.Label(frame, text="未找到可用的应用适配器", font=F(15, True), fg=C["ink"],
                 bg=C["bg"]).pack(pady=(10, 0))
        tk.Label(frame, text="请确认适配器目录中存在 <id>\\adapter.json 与对应的后台脚本：\n%s"
                 % self.adapters_dir, font=F(10), fg=C["ink_soft"], bg=C["bg"],
                 wraplength=620, justify="center").pack(pady=(8, 0))
        for err in self.adapter_errors[:4]:
            tk.Label(frame, text="· %s：%s" % (err.get("dir"), err.get("message")),
                     font=F(9), fg=C["danger"], bg=C["bg"], wraplength=620,
                     justify="center").pack(pady=(2, 0))
        row = tk.Frame(frame, bg=C["bg"])
        row.pack(pady=(16, 0))
        RoundButton(row, text="重新扫描", kind="primary", command=self.rescan_adapters,
                    padx=22, height=38).pack(side="left", padx=(0, 10))
        RoundButton(row, text="适配器目录", kind="secondary", command=self.open_adapters_dir,
                    padx=18, height=38).pack(side="left")

    def _build_card(self, index, profile, meta):
        m = model.build_card_model(profile, index, meta)
        pid = m["id"]
        card = tk.Frame(self.items_inner, bg=C["surface"], highlightbackground=C["border"],
                        highlightthickness=1, bd=0)
        card.pack(fill="x", padx=(0, 2), pady=(0, 10))
        body = tk.Frame(card, bg=C["surface"])
        body.pack(fill="x", padx=16, pady=13)

        avatar = tk.Canvas(body, width=46, height=46, bg=C["surface"], highlightthickness=0, bd=0)
        avatar.pack(side="left", padx=(0, 14))
        avatar.create_oval(1, 1, 45, 45, fill=m["color"], outline=m["color"])
        avatar.create_text(23, 23, text=m["initial"], fill="#FFFFFF", font=F(15, True))

        mid = tk.Frame(body, bg=C["surface"])
        mid.pack(side="left", fill="x", expand=True)
        tk.Label(mid, text=m["label"], font=F(13, True), fg=C["ink"], bg=C["surface"],
                 anchor="w").pack(anchor="w")
        tags = tk.Frame(mid, bg=C["surface"])
        tags.pack(anchor="w", pady=(7, 0))
        if m["running"]:
            run_bg, run_fg = "#E6F4EF", C["teal_dark"]
        else:
            run_bg, run_fg = "#EEF1F4", "#6B7A8C"
        tk.Label(tags, text="● " + m["running_text"], font=F(8), fg=run_fg, bg=run_bg,
                 padx=8, pady=2).pack(side="left")
        if m["logged_in"]:
            log_bg, log_fg = "#EAF2FB", "#1D4F86"
        else:
            log_bg, log_fg = "#EEF1F4", "#6B7A8C"
        tk.Label(tags, text=m["logged_text"], font=F(8), fg=log_fg, bg=log_bg,
                 padx=8, pady=2).pack(side="left", padx=(6, 0))
        tk.Label(tags, text=pid, font=F(8), fg=C["ink_mute"], bg=C["surface"]).pack(
            side="left", padx=(10, 0))

        btns = tk.Frame(body, bg=C["surface"])
        btns.pack(side="right", anchor="e")
        btn_more = RoundButton(btns, text="更多 ▾", kind="secondary",
                               command=lambda p=pid: self._show_card_menu(p),
                               padx=12, height=34, min_width=78)
        btn_more.pack(side="right")
        btn_dir = RoundButton(btns, text="打开目录", kind="secondary",
                              command=lambda p=pid: self.open_profile_dir(p), padx=12, height=34)
        btn_dir.pack(side="right", padx=(0, 8))
        btn_primary = RoundButton(btns, text=m["primary_text"], kind="primary",
                                  command=lambda p=pid: self.open_profile(p), padx=16,
                                  height=34, min_width=88, font=F(10, True))
        btn_primary.pack(side="right", padx=(0, 8))
        self._cards[pid] = {"primary": btn_primary, "dir": btn_dir, "more": btn_more,
                            "model": m}

    def _show_card_menu(self, pid):
        s = self.session
        if self._closing or s is None:
            return
        if any(k in s.ops for k in ("open:" + pid, "stop:" + pid, "remove:" + pid)):
            return
        profile = self._find_profile(pid)
        if profile is None:
            return
        menu = tk.Menu(self.root, tearoff=0, bg=C["surface"], fg=C["ink"],
                       activebackground=C["teal_soft"], activeforeground=C["teal_dark"],
                       bd=0, font=F(10))
        menu.add_command(label="重命名", command=lambda: self.ask_rename(pid))
        if profile.get("running"):
            menu.add_command(label="关闭实例", command=lambda: self.ask_stop(pid))
        menu.add_separator()
        menu.add_command(label="删除", command=lambda: self.ask_delete(pid))
        refs = self._cards.get(pid)
        btn = refs["more"] if refs else None
        self._menu = menu
        try:
            if btn is not None:
                x = btn.winfo_rootx()
                y = btn.winfo_rooty() + btn.winfo_height() + 2
            else:
                x = self.root.winfo_pointerx()
                y = self.root.winfo_pointery()
            menu.tk_popup(x, y)
        finally:
            try:
                menu.grab_release()
            except tk.TclError:
                pass

    # ------------------------------------------------------------------ 顶部状态 / 通知
    def _doctor_view(self, s=None):
        s = self.session if s is None else s
        if s is None:
            return model.classify_doctor(pending=True)
        name = s.adapter.name
        if s.doctor_pending:
            return model.classify_doctor(pending=True, app_name=name)
        if s.doctor_error is not None:
            return model.classify_doctor(error=s.doctor_error, app_name=name)
        if s.doctor is not None:
            return model.classify_doctor(s.doctor, app_name=name)
        return model.classify_doctor(pending=True, app_name=name)

    def _refresh_all(self):
        self._sync_chips()
        self._apply_adapter_texts()
        self._refresh_doctor_ui()
        self._render_profiles(force=True)
        self._refresh_toolbar()
        self._refresh_footer()
        self._refresh_buttons()

    def _apply_adapter_texts(self):
        s = self.session
        try:
            if s is None:
                self.btn_new.set_text("＋ 新建实例")
                self.lbl_note.configure(text="未加载任何应用适配器")
                return
            a = s.adapter
            noun = a.item_noun or "实例"
            self.btn_new.set_text("＋ 新建%s" % noun)
            parts = [p for p in (a.name, a.subtitle) if p]
            note = " · ".join(parts) + (" · 凭据状态仅根据本地文件判断，实际登录状态以 %s 窗口为准"
                                        % a.name)
            self.lbl_note.configure(text=note)
        except tk.TclError:
            pass

    def _refresh_doctor_ui(self):
        s = self.session
        try:
            if s is None:
                self.pill.set("未找到应用适配器", "error")
            else:
                view = self._doctor_view(s)
                self.pill.set(view["pill_text"], view["pill_level"])
        except tk.TclError:
            pass
        self._refresh_notices()
        self._refresh_buttons()

    def _blocked_text(self, view):
        if view.get("state") == "pending":
            return "环境检查尚未完成，请稍候再试。"
        for item in view.get("notices") or []:
            if item.get("level") in ("error", "warning"):
                return item["text"]
        return "当前环境不满足启动条件，请先点击「检查环境」并处理提示的问题。"

    def _set_flash(self, s, level, text):
        s.flash = {"level": level, "text": text}
        if self.session is s:
            self._refresh_notices()

    def _clear_flash(self, s=None):
        s = self.session if s is None else s
        if s is None or s.flash is None:
            return
        s.flash = None
        if self.session is s:
            self._refresh_notices()

    def _global_notices(self):
        rows = []
        for err in self.adapter_errors:
            rows.append({"level": "warning",
                         "text": "适配器加载失败：%s —— %s（已跳过）"
                                 % (err.get("dir"), err.get("message"))})
        if self._adapters_missing:
            rows.append({"level": "warning",
                         "text": "未找到适配器目录：%s。请确认 adapters 目录与程序位于同一位置，"
                                 "或设置环境变量 MULTIOPEN_ADAPTERS_DIR。" % self.adapters_dir})
        if self.session is None:
            rows.append({"level": "error",
                         "text": "没有可用的应用适配器。请在适配器目录中放入 <id>\\adapter.json "
                                 "与后台脚本，然后点击「重新扫描」。"})
        return rows

    def _refresh_notices(self):
        rows = self._global_notices()
        s = self.session
        if s is not None:
            rows.extend(dict(item, check=True)
                        for item in (self._doctor_view(s).get("notices") or []))
            if s.flash:
                rows.append({"level": s.flash["level"], "text": s.flash["text"], "flash": True})
        sig = tuple((r["level"], r["text"], bool(r.get("flash"))) for r in rows)
        if sig == self._notice_sig:
            return
        self._notice_sig = sig
        for child in self.notice_area.winfo_children():
            child.destroy()
        self._notice_labels = []
        for item in rows:
            bg, fg, border, mark = _NOTICE_PALETTE.get(item["level"], _NOTICE_PALETTE["info"])
            row = tk.Frame(self.notice_area, bg=bg, highlightbackground=border, highlightthickness=1)
            row.pack(fill="x", pady=(0, 6))
            tk.Label(row, text=mark, font=F(9, True), fg=fg, bg=bg).pack(side="left", padx=(10, 6), pady=6)
            label = tk.Label(row, text=item["text"], font=F(9), fg=fg, bg=bg, anchor="w",
                             justify="left", wraplength=720)
            label.pack(side="left", fill="x", expand=True, pady=6)
            self._notice_labels.append(label)
            if item.get("flash"):
                closer = tk.Label(row, text="✕", font=F(9, True), fg=fg, bg=bg, cursor="hand2")
                closer.pack(side="right", padx=(6, 10))
                closer.bind("<Button-1>", lambda e: self._clear_flash())
            elif item.get("check"):
                btn = tk.Label(row, text="重新检查", font=F(9, True), fg=fg, bg=bg, cursor="hand2")
                btn.pack(side="right", padx=(6, 10))
                btn.bind("<Button-1>", lambda e: self.check_doctor())
        self._on_notice_configure(None)

    def _on_notice_configure(self, event):
        width = event.width if event is not None and hasattr(event, "width") else None
        if width is None:
            try:
                width = self.notice_area.winfo_width()
            except tk.TclError:
                width = 800
        wrap = max(240, int(width) - 150)
        for label in self._notice_labels:
            try:
                label.configure(wraplength=wrap)
            except tk.TclError:
                pass

    def _refresh_toolbar(self):
        s = self.session
        try:
            if s is None:
                text = "未加载任何应用适配器"
            elif s.list_error is not None:
                text = model.summarize_profiles([])
            elif s.list_loaded:
                text = model.summarize_profiles(s.profiles)
            else:
                text = "正在读取实例…"
            self.lbl_stats.configure(text=text)
        except tk.TclError:
            pass

    def _refresh_footer(self):
        if self._closing:
            return
        s = self.session
        try:
            if s is None:
                activity = "就绪"
                root_text = "数据目录：—　·　本地数据仅保存在此电脑"
            else:
                activity = list(s.ops.values())[-1] if s.ops else "就绪"
                root_text = "数据目录：%s　·　本地数据仅保存在此电脑" % s.client.root
            self.lbl_activity.configure(text=activity)
            self.lbl_root.configure(text=root_text)
            self.lbl_adapters.configure(text=adapter_model.adapters_summary(len(self.adapters)))
        except tk.TclError:
            pass

    def _refresh_buttons(self):
        if self._closing:
            return
        s = self.session
        view = self._doctor_view(s)
        allow_open = bool(view["can_open"])
        allow_create = bool(view["can_create"])
        for pid, refs in self._cards.items():
            busy = bool(s is not None and any(
                k in s.ops for k in ("open:" + pid, "stop:" + pid, "remove:" + pid)))
            try:
                refs["primary"].set_enabled(allow_open and not busy)
                refs["dir"].set_enabled(not busy)
                refs["more"].set_enabled(not busy)
            except tk.TclError:
                pass
        creating = bool(s is not None and "create" in s.ops)
        try:
            self.btn_new.set_enabled(bool(allow_create) and not creating and s is not None)
        except tk.TclError:
            pass
        if self._empty_btn is not None:
            try:
                self._empty_btn.set_enabled(bool(allow_create) and not creating)
            except tk.TclError:
                pass
        busy_global = bool(s is not None and (("list" in s.ops) or ("doctor" in s.ops)))
        try:
            self.btn_refresh.set_enabled(s is not None and not busy_global)
            self.btn_doctor.set_enabled(s is not None and "doctor" not in s.ops)
        except tk.TclError:
            pass

    # ------------------------------------------------------------------ 后台操作
    def _start_op(self, s, key, label, work, on_ok, on_err):
        if self._closing or s is None or key in s.ops:
            return False
        s.ops[key] = label
        if self.session is s:
            self._refresh_footer()
            self._refresh_buttons()

        def runner():
            result = None
            err = None
            ok = False
            try:
                result = work()
                ok = True
            except BackendError as exc:
                err = exc
            except Exception as exc:  # noqa: BLE001
                err = BackendError("unknown", "%s: %s" % (type(exc).__name__, exc))

            def finish():
                s.ops.pop(key, None)
                if self._closing:
                    return
                try:
                    if ok:
                        on_ok(result)
                    else:
                        on_err(err)
                except Exception:
                    traceback.print_exc()
                finally:
                    if self.session is s:
                        self._refresh_footer()
                        self._refresh_buttons()

            self._post(finish)

        threading.Thread(target=runner, daemon=True).start()
        return True

    def check_doctor(self):
        s = self.session
        if s is None or self._closing or "doctor" in s.ops:
            return
        s.doctor_pending = True
        s.doctor_error = None
        self._refresh_doctor_ui()
        started = self._start_op(s, "doctor", "正在检查环境…", s.client.doctor,
                                 lambda payload: self._on_doctor_ok(s, payload),
                                 lambda err: self._on_doctor_err(s, err))
        if not started:
            s.doctor_pending = False
            self._refresh_doctor_ui()

    def _on_doctor_ok(self, s, payload):
        if self._closing:
            return
        s.doctor_pending = False
        s.doctor_error = None
        s.doctor = payload
        s.doctor_loaded = True
        if self.session is s:
            self._refresh_doctor_ui()
            self.refresh_list_op("正在读取实例…")
            if self._poll_after_id is None:
                self._schedule_poll(900)

    def _on_doctor_err(self, s, err):
        if self._closing:
            return
        s.doctor_pending = False
        s.doctor = None
        s.doctor_error = err
        s.doctor_loaded = True
        if self.session is s:
            self._refresh_doctor_ui()
            self.refresh_list_op("正在读取实例…")
            if self._poll_after_id is None:
                self._schedule_poll(900)

    def manual_refresh(self):
        self.refresh_list_op("正在刷新列表…")

    def retry_all(self):
        s = self.session
        if s is None:
            self.rescan_adapters()
            return
        if "doctor" in s.ops or "list" in s.ops:
            return
        self.check_doctor()

    def refresh_list_op(self, label="正在刷新列表…"):
        s = self.session
        if s is None or self._closing or "list" in s.ops or "doctor" in s.ops:
            return
        self._start_op(s, "list", label, s.client.list_profiles,
                       lambda payload: self._on_list_ok(s, payload),
                       lambda err: self._on_list_err(s, err))

    def _on_list_ok(self, s, payload):
        if self._closing:
            return
        self._apply_list_payload(s, payload)

    def _on_list_err(self, s, err):
        if self._closing:
            return
        self._apply_list_error(s, err)

    def _apply_list_payload(self, s, payload):
        raw = payload.get("profiles") if isinstance(payload, dict) else None
        profiles, metas = model.load_managed_profiles(
            s.client.root, raw if isinstance(raw, list) else [])
        s.profiles = profiles
        s.metas = metas
        s.list_error = None
        s.list_loaded = True
        if self.session is s:
            self._render_profiles()
            self._refresh_toolbar()
            self._refresh_buttons()

    def _apply_list_error(self, s, err):
        s.profiles = []
        s.metas = {}
        s.list_error = err
        s.list_loaded = True
        if self.session is s:
            self._render_profiles()
            self._refresh_toolbar()
            self._refresh_buttons()

    # ------------------------------------------------------------------ 轮询
    def _schedule_poll(self, delay=None):
        if self._closing or self._poll_after_id is not None:
            return

        def tick():
            self._poll_after_id = None
            try:
                self._poll_tick()
            except Exception:
                traceback.print_exc()

        interval = model.POLL_INTERVAL_MS if delay is None else int(delay)
        try:
            self._poll_after_id = self.root.after(interval, tick)
        except tk.TclError:
            self._poll_after_id = None

    def _poll_tick(self):
        if self._closing:
            return
        s = self.session
        if s is None:
            self._schedule_poll()
            return
        if s.poll_inflight or any(k in s.ops for k in ("doctor", "list", "create")):
            self._schedule_poll()
            return
        s.poll_inflight = True

        def worker():
            payload = None
            err = None
            try:
                payload = s.client.list_profiles()
            except BackendError as exc:
                err = exc
            except Exception as exc:  # noqa: BLE001
                err = BackendError("unknown", "%s: %s" % (type(exc).__name__, exc), "list")
            try:
                self.root.after(0, lambda: self._poll_done(s, payload, err))
            except Exception:
                pass

        threading.Thread(target=worker, daemon=True).start()

    def _poll_done(self, s, payload, err):
        s.poll_inflight = False
        if self._closing:
            return
        try:
            if err is not None:
                self._apply_list_error(s, err)
            else:
                self._apply_list_payload(s, payload)
        except Exception:
            traceback.print_exc()
        self._schedule_poll()

    # ------------------------------------------------------------------ 实例动作
    def _find_profile(self, pid):
        s = self.session
        if s is None:
            return None
        for item in s.profiles:
            if item.get("name") == pid:
                return item
        return None

    def _label_of(self, s, pid):
        meta = s.metas.get(pid) or {}
        return meta.get("label") or pid

    def open_profile(self, pid, s=None):
        s = self.session if s is None else s
        if self._closing or s is None:
            return
        key = "open:" + pid
        if key in s.ops:
            return
        view = self._doctor_view(s)
        if not view["can_open"]:
            self._set_flash(s, "warning", self._blocked_text(view))
            return
        label = self._label_of(s, pid)
        self._start_op(s, key, "正在打开「%s」…" % label, lambda: s.client.launch(pid),
                       lambda payload: self._on_launch_ok(s, pid, label, payload),
                       lambda err: self._on_action_error(s, err, "launch", label))

    def _on_launch_ok(self, s, pid, label, payload):
        if self._closing:
            return
        status = str((payload or {}).get("status") or "started")
        level = "success" if status != "already-running" else "info"
        noun = s.adapter.item_noun or "账号"
        self._set_flash(s, level, model.launch_message(label, payload, noun))
        if self.session is s:
            self.refresh_list_op("正在更新状态…")

    def _on_action_error(self, s, err, action, label):
        if self._closing:
            return
        head = model.action_title(action)
        title = "%s失败" % head
        heading = "%s「%s」失败" % (head, label) if label else title
        detail = model.error_detail(err.code, err.message or err.raw)
        app_name = s.adapter.name if s is not None else ""
        MessageDialog(self, title=title, heading=heading,
                      message=model.friendly_error(err.code, app_name), detail=detail,
                      level="error", button_text="知道了")
        if s is not None and self.session is s:
            self.refresh_list_op("正在更新状态…")

    def open_profile_dir(self, pid):
        s = self.session
        if self._closing or s is None:
            return
        if not model.is_valid_profile_id(pid):
            return
        pdir = os.path.join(s.client.root, pid)
        if not os.path.isdir(pdir):
            self._set_flash(s, "warning", "找不到该实例的数据目录：%s。请点击「刷新」后再试。" % pdir)
            return
        try:
            os.startfile(pdir)  # type: ignore[attr-defined]
        except AttributeError:
            self._set_flash(s, "warning", "当前系统不支持直接打开目录：%s" % pdir)
        except OSError as exc:
            self._set_flash(s, "error", "无法打开数据目录：%s" % exc)

    # ------------------------------------------------------------------ 新建
    def open_new_dialog(self):
        s = self.session
        if self._closing or s is None:
            return
        dlg = self._new_dialog
        if dlg is not None:
            try:
                if dlg.winfo_exists():
                    dlg.lift()
                    return
            except tk.TclError:
                pass
            self._new_dialog = None
        view = self._doctor_view(s)
        if not view["can_create"]:
            self._set_flash(s, "warning", self._blocked_text(view))
            return
        noun = s.adapter.item_noun or "实例"
        name = s.adapter.name
        existing_labels = [m.get("label") for m in s.metas.values() if m.get("label")]
        default = model.next_label(existing_labels, prefix=noun)
        dlg = InputDialog(
            self, title="新建%s" % noun, heading="新建%s" % noun,
            hint="每个%s从空的独立数据目录开始，拥有独立的本地数据；不会读取或迁移 %s 的主账号数据。"
                 % (noun, name),
            initial=default, submit_text="创建并打开", submit2_text="仅创建",
            on_submit=self._on_new_submit)
        dlg.session = s
        dlg.on_closed = self._on_new_closed
        self._new_dialog = dlg

    def _on_new_closed(self):
        self._new_dialog = None

    def _rollback_created(self, pid, session=None):
        """创建失败时的回滚：只清理本工具刚刚建出的 profile.json / 目录。"""
        s = session if session is not None else getattr(self, "session", None)
        if s is None:
            return
        client = getattr(s, "client", None)
        if client is None:
            return
        try:
            model.remove_profile_meta(client.root, pid)
        except Exception:
            pass
        try:
            client.remove(pid)
        except Exception:
            pass

    def _on_new_submit(self, dlg, label, then_launch):
        s = dlg.session if dlg.session is not None else self.session
        if s is None or self._closing or "create" in s.ops:
            return
        existing = model.collect_existing_ids(s.client.root, s.profiles)
        try:
            pid = model.generate_profile_id(existing)
        except Exception as exc:  # noqa: BLE001
            dlg.show_error("无法生成实例标识：%s" % exc)
            return
        dlg.set_busy("正在创建…")
        client = s.client
        root = client.root

        def work():
            client.prepare(pid)
            try:
                model.write_profile_meta(root, pid, model.new_profile_meta(label))
            except Exception as exc:  # noqa: BLE001
                self._rollback_created(pid, s)
                raise BackendError("metadata_failed", str(exc), "prepare")
            listed = None
            try:
                listed = client.list_profiles()
            except BackendError:
                listed = None
            return {"pid": pid, "label": label, "list": listed}

        self._start_op(s, "create", "正在创建「%s」…" % label, work,
                       lambda res: self._on_created(s, dlg, res, then_launch),
                       lambda err: self._on_create_failed(dlg, err))

    def _on_created(self, s, dlg, res, then_launch):
        if self._closing:
            return
        try:
            dlg.close()
        except Exception:
            pass
        pid = res["pid"]
        label = res["label"]
        listed = res.get("list")
        if listed is not None:
            self._apply_list_payload(s, listed)
        else:
            meta = model.read_profile_meta(s.client.root, pid) or {"label": label}
            s.metas[pid] = meta
            fresh = {"name": pid, "running": False, "pid": None, "loggedIn": False}
            s.profiles = model.sort_profiles(list(s.profiles) + [fresh], s.metas)
            if self.session is s:
                self._render_profiles()
                self._refresh_toolbar()
                self._refresh_buttons()
                self.refresh_list_op("正在更新状态…")
        if then_launch:
            view = self._doctor_view(s)
            if view["can_open"]:
                self.open_profile(pid, s)
                return
            self._set_flash(s, "warning", "已创建「%s」，但当前环境不满足启动条件：%s"
                            % (label, self._blocked_text(view)))
        else:
            self._set_flash(s, "success", "已创建「%s」。" % label)

    def _on_create_failed(self, dlg, err):
        if self._closing:
            return
        s = dlg.session if dlg.session is not None else self.session
        app_name = s.adapter.name if s is not None else ""
        try:
            dlg.clear_busy()
            dlg.show_error(model.format_error_for_user(err.code, err.message or err.raw, app_name))
        except tk.TclError:
            pass

    # ------------------------------------------------------------------ 重命名
    def ask_rename(self, pid):
        s = self.session
        if self._closing or s is None or self._find_profile(pid) is None:
            return
        dlg = self._rename_dialog
        if dlg is not None:
            try:
                if dlg.winfo_exists():
                    dlg.lift()
                    return
            except tk.TclError:
                pass
            self._rename_dialog = None
        label = self._label_of(s, pid)
        dlg = InputDialog(
            self, title="重命名实例", heading="重命名实例",
            hint="只修改显示名称，不会移动或改动该实例的数据目录。",
            initial=label, submit_text="保存", submit2_text=None,
            on_submit=self._on_rename_submit)
        dlg.pid = pid
        dlg.session = s
        dlg.on_closed = self._on_rename_closed
        self._rename_dialog = dlg

    def _on_rename_closed(self):
        self._rename_dialog = None

    def _on_rename_submit(self, dlg, new_label, _flag):
        pid = dlg.pid
        s = dlg.session if dlg.session is not None else self.session
        if not pid or s is None or self._closing:
            return
        dlg.set_busy("正在保存…")
        try:
            meta = model.rename_profile_meta(s.client.root, pid, new_label)
        except model.LabelError as exc:
            dlg.clear_busy()
            dlg.show_error(str(exc))
            return
        except Exception as exc:  # noqa: BLE001
            dlg.clear_busy()
            dlg.show_error("保存失败：%s" % exc)
            return
        s.metas[pid] = meta
        dlg.clear_busy()
        dlg.close()
        self._set_flash(s, "success", model.rename_message(new_label))
        if self.session is s:
            self._render_profiles()
            self._refresh_toolbar()
            self._refresh_buttons()

    # ------------------------------------------------------------------ 关闭 / 删除
    def ask_stop(self, pid):
        s = self.session
        if self._closing or s is None or self._find_profile(pid) is None:
            return
        label = self._label_of(s, pid)
        lines = [
            "要关闭「%s」这个实例吗？" % label,
            "该实例的窗口会被强制结束（窗口会隐藏到系统托盘或直接关闭，相关进程会被终止）；其他实例不受影响。",
        ]
        ConfirmDialog(self, title="关闭实例", heading="关闭这个实例？", body_lines=lines,
                      confirm_text="关闭实例", cancel_text="取消", kind="danger",
                      on_confirm=lambda: self.stop_profile(s, pid))

    def stop_profile(self, s, pid):
        if self._closing or s is None:
            return
        key = "stop:" + pid
        if key in s.ops:
            return
        label = self._label_of(s, pid)
        self._start_op(s, key, "正在关闭「%s」…" % label, lambda: s.client.stop(pid),
                       lambda res: self._on_stopped(s, pid, label, res),
                       lambda err: self._on_action_error(s, err, "stop", label))

    def _on_stopped(self, s, pid, label, payload):
        if self._closing:
            return
        status = str((payload or {}).get("status") or "")
        self._set_flash(s, "success" if status == "stopped" else "info",
                        model.stop_message(label, payload))
        if self.session is s:
            self.refresh_list_op("正在更新状态…")

    def ask_delete(self, pid):
        s = self.session
        if self._closing or s is None:
            return
        profile = self._find_profile(pid)
        if profile is None:
            return
        label = self._label_of(s, pid)
        if profile.get("running"):
            MessageDialog(
                self, title="暂时无法删除", heading="「%s」正在运行" % label,
                message="请先关闭该实例，再执行删除，以免误删正在使用的数据。\n可在卡片的「更多 → 关闭实例」中关闭它。",
                detail="", level="warning", button_text="知道了")
            return
        lines = [
            "确定要删除「%s」吗？" % label,
            model.delete_warning_text(s.adapter.item_noun or "账号"),
        ]
        ConfirmDialog(self, title="删除实例", heading="删除这个实例？", body_lines=lines,
                      confirm_text="移到回收站", cancel_text="取消", kind="danger",
                      on_confirm=lambda: self.delete_profile(s, pid))

    def delete_profile(self, s, pid):
        if self._closing or s is None:
            return
        key = "remove:" + pid
        if key in s.ops:
            return
        label = self._label_of(s, pid)
        client = s.client
        root = client.root

        def work():
            res = client.remove(pid)
            try:
                model.remove_profile_meta(root, pid)
            except Exception:
                pass
            listed = None
            try:
                listed = client.list_profiles()
            except BackendError:
                listed = None
            return {"pid": pid, "label": label, "list": listed, "res": res}

        self._start_op(s, key, "正在删除「%s」…" % label, work,
                       lambda res: self._on_deleted(s, res),
                       lambda err: self._on_action_error(s, err, "remove", label))

    def _on_deleted(self, s, res):
        if self._closing:
            return
        pid = res["pid"]
        label = res["label"]
        s.metas.pop(pid, None)
        listed = res.get("list")
        if listed is not None:
            self._apply_list_payload(s, listed)
        else:
            s.profiles = [p for p in s.profiles if p.get("name") != pid]
            if self.session is s:
                self._render_profiles()
                self._refresh_toolbar()
                self._refresh_buttons()
                self.refresh_list_op("正在更新状态…")
        self._set_flash(s, "success", model.delete_message(label))

    # ------------------------------------------------------------------ 关闭窗口
    def on_close(self):
        if self._closing:
            return
        self._closing = True
        for aid in list(self._after_ids):
            try:
                self.root.after_cancel(aid)
            except Exception:
                pass
        self._after_ids.clear()
        if self._poll_after_id is not None:
            try:
                self.root.after_cancel(self._poll_after_id)
            except Exception:
                pass
            self._poll_after_id = None
        for dlg in list(self.dialogs):
            try:
                dlg.close()
            except Exception:
                pass
        try:
            self.root.quit()
        except Exception:
            pass
        try:
            self.root.destroy()
        except Exception:
            pass


# 兼容旧名字（内部/测试使用）
ChatGptMultiApp = MultiOpenApp


# ---------------------------------------------------------------------------
# 入口
# ---------------------------------------------------------------------------

def main(argv=None):
    root = tk.Tk()
    MultiOpenApp(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:  # noqa: BLE001
        try:
            from tkinter import messagebox
            messagebox.showerror(model.APP_TITLE, "程序启动失败：\n" + traceback.format_exc(limit=4))
        except Exception:
            pass
        raise
