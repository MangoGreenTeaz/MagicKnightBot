# -*- coding: utf-8 -*-
"""魔法骑士 · 挂机助手（桌面 GUI）

用法：
    python knight_gui.py          或双击「启动桌面助手.bat」
"""
import os
import re
import sys
import time
import queue
import ctypes
import datetime
import traceback
import collections
import threading
import tkinter as tk
from tkinter import ttk, messagebox, filedialog, font as tkfont

try:
    from PIL import Image, ImageDraw, ImageTk, ImageFont
    _HAS_PIL = True
except Exception:
    Image = ImageDraw = ImageTk = ImageFont = None
    _HAS_PIL = False

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
import bot as botmod                       # noqa: E402

LOG_Q = queue.Queue()
SUMMARY_Q = queue.Queue()
STATS_Q = queue.Queue()
STATUS_Q = queue.Queue()

# ---------------- 设计规范（统一商业浅色设计系统） ----------------
LIGHT_THEME = {
    "bg":           "#F4F6F9",   # 现代浅冷灰页面背景
    "card":         "#FFFFFF",   # 卡片纯白背景
    "card_hover":   "#F8FAFC",
    "shadow":       "#E2E6EE",   # 轻微弥散投影
    "border":       "#E5E7EB",   # 1px 细边框
    "input_border": "#D1D5DB",   # 输入/下拉/复选框边框
    "border_foc":   "#1677FF",   # Focus 主品牌蓝高亮
    "input_bg":     "#FFFFFF",   # 扁平控件底色
    "log_bg":       "#111827",   # 统一深色终端日志底色
    "term_bg":      "#111827",   # 主界面 & 详细日志深色终端底色
    "term_fg":      "#E5E7EB",   # 深色终端默认文字
    "term_ts":      "#64748B",   # 深色终端时间戳
    "term_win":     "#34D399",   # 深色终端成功高亮
    "term_sys":     "#38BDF8",   # 深色终端系统提示
    "term_err":     "#F87171",   # 深色终端异常报错
    "term_pick":    "#FBBF24",   # 深色终端选卡高亮
    "term_dim":     "#9CA3AF",   # 深色终端辅助文字
    "term_sel_bg":  "#374151",   # 深色终端选中背景
    "text":         "#111827",   # 主文字
    "text_sub":     "#6B7280",   # 次级说明文字
    "text_dim":     "#9CA3AF",   # 暗淡辅助文字
    "primary":      "#1677FF",   # 主品牌色
    "primary_hov":  "#0958D9",
    "primary_fg":   "#FFFFFF",
    "primary_soft": "#E6F4FF",
    "success":      "#10B981",   # 运行中/成功绿
    "success_hov":  "#059669",
    "success_soft": "#ECFDF5",
    "accent":       "#1677FF",
    "accent_hov":   "#0958D9",
    "accent_fg":    "#FFFFFF",
    "danger":       "#EF4444",   # 危险/异常红
    "danger_hov":   "#DC2626",
    "danger_soft":  "#FEF2F2",
    "warn":         "#F59E0B",   # 休息中/警告橙
    "warn_soft":    "#FFFBEB",
    "btn_sec":      "#FFFFFF",   # 次级白底按钮
    "btn_sec_hov":  "#F9FAFB",
    "btn_dis":      "#F3F4F6",
    "btn_dis_fg":   "#9CA3AF",
    "scroll_thumb": "#4B5563",
    "scroll_hov":   "#6B7280",
    "log_fg":       "#E5E7EB",
    "tag_err":      "#F87171",
    "tag_win":      "#34D399",
    "tag_pick":     "#FBBF24",
    "tag_sys":      "#38BDF8",
    "tag_dim":      "#9CA3AF",
}

THEME = dict(LIGHT_THEME)

FONT_TITLE = ("Microsoft YaHei UI", 14, "bold")
FONT_CARD  = ("Microsoft YaHei UI", 10, "bold")
FONT       = ("Microsoft YaHei UI", 10)
FONT_B     = ("Microsoft YaHei UI", 10, "bold")
FONT_SM    = ("Microsoft YaHei UI", 9)
FONT_NUM   = ("Consolas", 11, "bold")
FONT_MONO  = ("Consolas", 10)


def _enable_dpi_awareness():
    """在 Windows 高分屏下启用 DPI 感知（优先 Per-Monitor V2），保证文字与自绘元素清晰锐利"""
    if sys.platform != "win32":
        return
    try:
        # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = -4
        if ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
            return
    except Exception:
        pass
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def _get_dpi_scale():
    """获取当前系统 DPI 缩放倍率（最小 1.0），用于动态乘算超采样目标尺寸"""
    if sys.platform != "win32":
        return 1.0
    try:
        dpi = ctypes.windll.user32.GetDpiForSystem()
        if dpi and dpi > 0:
            return max(1.0, float(dpi) / 96.0)
    except Exception:
        pass
    return 1.0


_AA_IMG_CACHE = {}


def _hex_to_rgba(color, alpha=255):
    """将 #RRGGBB 或 #RGB 颜色转为 (r, g, b, a) 元组"""
    c = (color or "#000000").strip().lstrip("#")
    if len(c) == 3:
        c = "".join(ch * 2 for ch in c)
    if len(c) != 6:
        return (0, 0, 0, alpha)
    return (int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16), int(alpha))


def _load_pil_font(px_size, bold=True):
    """加载适配 Windows 的矢量字体，失败时回退默认字体"""
    if not _HAS_PIL or ImageFont is None:
        return None
    candidates = (
        ["msyhbd.ttc", "seguisb.ttf", "arialbd.ttf", "msyh.ttc", "segoeui.ttf"]
        if bold
        else ["msyh.ttc", "segoeui.ttf", "arial.ttf"]
    )
    for name in candidates:
        try:
            return ImageFont.truetype(name, max(8, int(round(px_size))))
        except Exception:
            continue
    try:
        return ImageFont.load_default()
    except Exception:
        return None


def render_aa_image(size, draw_fn, scale=4):
    """全局 4 倍超采样抗锯齿绘图工具：先在 size*scale*dpi 画布绘制再 LANCZOS 降采样为 PhotoImage"""
    if not _HAS_PIL:
        return None
    w, h = (int(size), int(size)) if isinstance(size, (int, float)) else (int(size[0]), int(size[1]))
    w, h = max(1, w), max(1, h)
    dpi_scale = _get_dpi_scale()
    eff_scale = max(float(scale), float(scale) * dpi_scale)
    ss_w = max(w, int(round(w * eff_scale)))
    ss_h = max(h, int(round(h * eff_scale)))
    img = Image.new("RGBA", (ss_w, ss_h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw_fn(draw, ss_w, ss_h)
    resampling = getattr(getattr(Image, "Resampling", Image), "LANCZOS", Image.LANCZOS)
    out = img.resize((w, h), resampling)
    return ImageTk.PhotoImage(out)


def _round_rect(canvas, x1, y1, x2, y2, r, **kwargs):
    """在 Canvas 上绘制平滑圆角矩形"""
    r = max(1, min(r, (x2 - x1) / 2, (y2 - y1) / 2))
    pts = [
        x1 + r, y1,
        x2 - r, y1,
        x2, y1,
        x2, y1 + r,
        x2, y2 - r,
        x2, y2,
        x2 - r, y2,
        x1 + r, y2,
        x1, y2,
        x1, y2 - r,
        x1, y1 + r,
        x1, y1,
    ]
    return canvas.create_polygon(pts, smooth=True, **kwargs)


class RoundedButton(tk.Canvas):
    """自绘圆角按钮：支持悬停高亮、按下反馈、禁用状态与动态配色"""

    def __init__(self, parent, text, command=None, width=120, height=36, radius=10,
                 bg=THEME["btn_sec"], hover_bg=THEME["btn_sec_hov"], fg=THEME["text"],
                 border=None, font=FONT_B, state="normal", dot_color=None):
        parent_bg = parent.cget("bg") if isinstance(parent, (tk.Frame, tk.Canvas)) else THEME["bg"]
        super().__init__(parent, width=width, height=height, bg=parent_bg,
                         highlightthickness=0, bd=0, cursor="hand2" if state == "normal" else "arrow")
        self._text = text
        self._cmd = command
        self._btn_w = width
        self._btn_h = height
        self._r = radius
        self._bg = bg
        self._hover_bg = hover_bg
        self._fg = fg
        self._border = border
        self._font = font
        self._state = state
        self._dot_color = dot_color
        self._hovered = False
        self._pressed = False

        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<Configure>", self._on_resize)
        self._draw()

    def _on_resize(self, e):
        if e.width > 10 and e.height > 10:
            self._btn_w, self._btn_h = e.width, e.height
            self._draw()

    def _draw(self):
        self.delete("all")
        if self._state == "disabled":
            fill = THEME["btn_dis"]
            fg = THEME["btn_dis_fg"]
            outline = THEME["btn_dis"]
        else:
            fill = self._hover_bg if (self._hovered or self._pressed) else self._bg
            fg = self._fg
            outline = self._border if self._border else fill

        pad = 1 if self._pressed else 0
        _round_rect(self, 1 + pad, 1 + pad, self._btn_w - 1 - pad, self._btn_h - 1 - pad,
                    self._r, fill=fill, outline=outline, width=1)

        if self._dot_color and self._state != "disabled":
            cx, cy = 18, self._btn_h / 2
            if _HAS_PIL:
                key = ("btn_dot", self._dot_color, round(_get_dpi_scale(), 2))
                dot_img = _AA_IMG_CACHE.get(key)
                if dot_img is None:
                    def _draw_dot(d, sw, sh, col=self._dot_color):
                        pad_s = sw * 0.1
                        d.ellipse((pad_s, pad_s, sw - pad_s, sh - pad_s), fill=_hex_to_rgba(col))
                    dot_img = render_aa_image((10, 10), _draw_dot, scale=4)
                    _AA_IMG_CACHE[key] = dot_img
                self._dot_img = dot_img
                if self._dot_img is not None:
                    self.create_image(cx, cy, image=self._dot_img)
                else:
                    self.create_oval(cx - 4, cy - 4, cx + 4, cy + 4, fill=self._dot_color, outline="")
            else:
                self.create_oval(cx - 4, cy - 4, cx + 4, cy + 4, fill=self._dot_color, outline="")
            self.create_text(self._btn_w / 2 + 7, self._btn_h / 2 + pad,
                             text=self._text, fill=fg, font=self._font)
        else:
            self.create_text(self._btn_w / 2 + pad, self._btn_h / 2 + pad,
                             text=self._text, fill=fg, font=self._font)

    def _on_enter(self, _):
        if self._state == "normal":
            self._hovered = True
            self._draw()

    def _on_leave(self, _):
        self._hovered = False
        self._pressed = False
        self._draw()

    def _on_press(self, _):
        if self._state == "normal":
            self._pressed = True
            self._draw()

    def _on_release(self, e):
        was_pressed = self._pressed
        self._pressed = False
        self._draw()
        if was_pressed and self._state == "normal" and 0 <= e.x <= self._btn_w and 0 <= e.y <= self._btn_h:
            if callable(self._cmd):
                self._cmd()

    def config_btn(self, **kw):
        if "text" in kw:
            self._text = kw["text"]
        if "bg" in kw:
            self._bg = kw["bg"]
        if "hover_bg" in kw:
            self._hover_bg = kw["hover_bg"]
        if "fg" in kw:
            self._fg = kw["fg"]
        if "border" in kw:
            self._border = kw["border"]
        if "dot_color" in kw:
            self._dot_color = kw["dot_color"]
        if "state" in kw:
            self._state = kw["state"]
            self.configure(cursor="hand2" if self._state == "normal" else "arrow")
        self._draw()


class RoundedCheckbutton(tk.Frame):
    """现代扁平圆角复选框：消除 Windows 原生 3D 阴影，支持 BooleanVar 双向联动"""

    def __init__(self, parent, text, variable, command=None, font=FONT_SM, bg=None):
        pbg = bg or (parent.cget("bg") if isinstance(parent, (tk.Frame, tk.Canvas)) else THEME["card"])
        super().__init__(parent, bg=pbg, cursor="hand2")
        self._var = variable
        self._cmd = command
        self._bg = pbg
        self._hovered = False

        self._box = tk.Canvas(self, width=18, height=18, bg=pbg, highlightthickness=0, bd=0, cursor="hand2")
        self._box.pack(side="left")
        self._lbl = tk.Label(self, text=text, font=font, bg=pbg, fg=THEME["text"], cursor="hand2")
        self._lbl.pack(side="left", padx=(6, 0))

        for w in (self, self._box, self._lbl):
            w.bind("<Button-1>", self._toggle)
            w.bind("<Enter>", self._on_enter)
            w.bind("<Leave>", self._on_leave)
        self._trace_id = self._var.trace_add("write", lambda *_: self._draw())
        self.bind("<Destroy>", self._on_destroy)
        self._draw()

    def _on_destroy(self, e):
        if e.widget is self and self._trace_id:
            try:
                self._var.trace_remove("write", self._trace_id)
            except Exception:
                pass
            self._trace_id = None

    def _on_enter(self, _):
        self._hovered = True
        self._draw()

    def _on_leave(self, _):
        self._hovered = False
        self._draw()

    def _toggle(self, _=None):
        self._var.set(not bool(self._var.get()))
        if callable(self._cmd):
            self._cmd()

    @staticmethod
    def _get_aa_box_image(checked, hovered):
        if not _HAS_PIL:
            return None
        dpi_k = round(_get_dpi_scale(), 2)
        key = ("chk_box_18", bool(checked), bool(hovered),
               THEME["primary"], THEME["primary_hov"], THEME["input_bg"], THEME["input_border"], THEME["border_foc"], dpi_k)
        img = _AA_IMG_CACHE.get(key)
        if img is not None:
            return img

        def _draw_box(d, sw, sh):
            # 在 18x18 画布中居中绘制 16x16 圆角复选框（留 1px 边距防止抗锯齿描边裁切）
            sx = sw / 18.0
            sy = sh / 18.0
            rect = (1.0 * sx, 1.0 * sy, 17.0 * sx, 17.0 * sy)
            rad = 4.2 * sx
            if checked:
                fill = THEME["primary_hov"] if hovered else THEME["primary"]
                d.rounded_rectangle(rect, radius=rad, fill=_hex_to_rgba(fill))
                pts = [
                    (4.8 * sx, 9.3 * sy),
                    (7.8 * sx, 12.2 * sy),
                    (13.2 * sx, 6.1 * sy),
                ]
                d.line(pts, fill=(255, 255, 255, 255), width=max(2, int(round(2.0 * sx))), joint="curve")
                # 补圆头端点使对勾起止端圆润无棱角
                cap_r = 1.0 * sx
                for px, py in (pts[0], pts[-1]):
                    d.ellipse((px - cap_r, py - cap_r, px + cap_r, py + cap_r), fill=(255, 255, 255, 255))
            else:
                outline = THEME["border_foc"] if hovered else THEME["input_border"]
                d.rounded_rectangle(
                    rect,
                    radius=rad,
                    fill=_hex_to_rgba(THEME["input_bg"]),
                    outline=_hex_to_rgba(outline),
                    width=max(1, int(round(1.5 * sx))),
                )

        img = render_aa_image((18, 18), _draw_box, scale=4)
        _AA_IMG_CACHE[key] = img
        return img

    def _draw(self):
        if not self._box.winfo_exists():
            return
        self._box.delete("all")
        checked = bool(self._var.get())
        aa_img = self._get_aa_box_image(checked, self._hovered)
        if aa_img is not None:
            self._cur_box_img = aa_img
            self._box.create_image(9, 9, image=self._cur_box_img)
            return
        if checked:
            fill = THEME["primary_hov"] if self._hovered else THEME["primary"]
            outline = fill
            _round_rect(self._box, 1.5, 1.5, 16.5, 16.5, 5, fill=fill, outline=outline, width=1)
            self._box.create_line(5, 9.5, 8, 12.5, 13.5, 6, fill="#FFFFFF",
                                  width=2, capstyle="round", joinstyle="round")
        else:
            fill = THEME["input_bg"]
            outline = THEME["border_foc"] if self._hovered else THEME["input_border"]
            _round_rect(self._box, 1.5, 1.5, 16.5, 16.5, 5, fill=fill, outline=outline, width=1.2)


class RoundedScrollbar(tk.Canvas):
    """6px 现代极简滚动条：透明轨道、圆角滑块、无上下箭头"""

    def __init__(self, parent, command=None, bg=None):
        pbg = bg or (parent.cget("bg") if isinstance(parent, (tk.Frame, tk.Canvas)) else THEME["log_bg"])
        super().__init__(parent, width=8, bg=pbg, highlightthickness=0, bd=0)
        self._cmd = command
        self._first = 0.0
        self._last = 1.0
        self._hovered = False
        self._dragging = False
        self._drag_y0 = 0
        self._drag_f0 = 0.0
        self.bind("<Configure>", lambda _: self._draw())
        self.bind("<Enter>", lambda _: self._set_hover(True))
        self.bind("<Leave>", lambda _: self._set_hover(False))
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<B1-Motion>", self._on_drag)
        self.bind("<ButtonRelease-1>", self._on_release)

    def _set_hover(self, v):
        self._hovered = v
        self._draw()

    def set(self, first, last):
        self._first = max(0.0, min(1.0, float(first)))
        self._last = max(self._first, min(1.0, float(last)))
        self._draw()

    def _draw(self):
        self.delete("all")
        if self._last - self._first >= 0.999:
            return
        h = max(20, self.winfo_height())
        w = max(8, self.winfo_width())
        pad_y = 3
        track_h = max(10, h - 2 * pad_y)
        y1 = pad_y + self._first * track_h
        y2 = max(y1 + 22, pad_y + self._last * track_h)
        if y2 > h - pad_y:
            y2 = h - pad_y
            y1 = max(pad_y, y2 - 22)
        color = THEME["scroll_hov"] if (self._hovered or self._dragging) else THEME["scroll_thumb"]
        _round_rect(self, 1, y1, w - 1, y2, 3, fill=color, outline="")

    def _on_press(self, e):
        h = max(20, self.winfo_height())
        self._dragging = True
        self._drag_y0 = e.y
        self._drag_f0 = self._first
        self._draw()

    def _on_drag(self, e):
        if not self._dragging or not callable(self._cmd):
            return
        h = max(20, self.winfo_height() - 6)
        df = (e.y - self._drag_y0) / float(h)
        span = self._last - self._first
        nf = max(0.0, min(1.0 - span, self._drag_f0 + df))
        self._cmd("moveto", nf)

    def _on_release(self, _):
        self._dragging = False
        self._draw()


class RoundedSelect(tk.Canvas):
    """现代扁平圆角下拉选择框：消除原生 ttk.Combobox 割裂感，支持绑定选中回调与禁用态"""

    def __init__(self, parent, textvariable, values, width=165, height=34, font=FONT, bg=None):
        pbg = bg or (parent.cget("bg") if isinstance(parent, (tk.Frame, tk.Canvas)) else THEME["card"])
        super().__init__(parent, width=width, height=height, bg=pbg, highlightthickness=0, bd=0, cursor="hand2")
        self._var = textvariable
        self._values = list(values or [])
        self._box_w = width
        self._box_h = height
        self._font = font
        self._state = "readonly"
        self._hovered = False
        self._focused = False
        self._on_select = None
        self._popup = None

        self.bind("<Enter>", lambda _: self._set_hover(True))
        self.bind("<Leave>", lambda _: self._set_hover(False))
        self.bind("<Button-1>", self._toggle_popup)
        self.bind("<Configure>", self._on_resize)
        self._var.trace_add("write", lambda *_: self._draw())
        self._draw()

    def bind(self, sequence=None, func=None, add=None):
        if sequence == "<<ComboboxSelected>>":
            self._on_select = func
            return None
        return super().bind(sequence, func, add)

    def configure(self, cnf=None, **kw):
        if "state" in kw:
            self._state = kw.pop("state")
            super().configure(cursor="arrow" if self._state == "disabled" else "hand2")
            self._draw()
        if kw:
            super().configure(cnf, **kw)

    def _set_hover(self, v):
        self._hovered = v
        self._draw()

    def _on_resize(self, e):
        if e.width > 20 and e.height > 15:
            self._box_w, self._box_h = e.width, e.height
            self._draw()

    def _draw(self):
        self.delete("all")
        disabled = (self._state == "disabled")
        fill = THEME["btn_dis"] if disabled else THEME["input_bg"]
        outline = THEME["border_foc"] if (self._focused or (self._hovered and not disabled)) else THEME["input_border"]
        fg = THEME["btn_dis_fg"] if disabled else THEME["text"]
        _round_rect(self, 1, 1, self._box_w - 1, self._box_h - 1, 8, fill=fill, outline=outline, width=1.2)
        txt = self._var.get()
        self.create_text(10, self._box_h / 2, text=txt, anchor="w", font=self._font, fill=fg)
        ax = self._box_w - 14
        ay = self._box_h / 2
        self.create_line(ax - 4, ay - 2, ax, ay + 2.5, ax + 4, ay - 2,
                         fill=THEME["text_dim"] if disabled else THEME["text_sub"],
                         width=1.6, capstyle="round", joinstyle="round")

    def _close_popup(self):
        self._focused = False
        if self._popup and self._popup.winfo_exists():
            self._popup.destroy()
        self._popup = None
        self._draw()

    def _pick(self, val):
        self._var.set(val)
        self._close_popup()
        if callable(self._on_select):
            self._on_select(None)

    def _toggle_popup(self, _=None):
        if self._state == "disabled":
            return
        if self._popup and self._popup.winfo_exists():
            self._close_popup()
            return
        self._focused = True
        self._draw()
        pop = tk.Toplevel(self)
        pop.withdraw()
        pop.overrideredirect(True)
        pop.configure(bg=THEME["bg"])
        self._popup = pop

        card = RoundedCard(pop, bg=THEME["card"], border=THEME["input_border"], radius=8, padx=4, pady=4)
        card.pack(fill="both", expand=True)
        cur = self._var.get()
        for v in self._values:
            is_cur = (v == cur)
            row_bg = THEME["primary_soft"] if is_cur else THEME["card"]
            row_fg = THEME["primary"] if is_cur else THEME["text"]
            lbl = tk.Label(card.body, text=v, anchor="w", font=self._font,
                           bg=row_bg, fg=row_fg, padx=10, pady=5, cursor="hand2")
            lbl.pack(fill="x")
            lbl.bind("<Button-1>", lambda _, val=v: self._pick(val))
            lbl.bind("<Enter>", lambda _, w=lbl, c=is_cur: w.config(bg=THEME["primary_soft"], fg=THEME["primary"]))
            lbl.bind("<Leave>", lambda _, w=lbl, c=is_cur: w.config(
                bg=THEME["primary_soft"] if c else THEME["card"],
                fg=THEME["primary"] if c else THEME["text"],
            ))

        card.body.update_idletasks()
        pw = max(self._box_w, card.body.winfo_reqwidth() + 2 * card._padx + 2)
        ph = card.body.winfo_reqheight() + 2 * card._pady + 4
        card.configure(width=pw, height=ph)
        card._redraw(pw, ph)
        pop.update_idletasks()
        px = self.winfo_rootx()
        py = self.winfo_rooty() + self._box_h + 3
        pop.geometry("%dx%d+%d+%d" % (pw, ph, px, py))
        pop.deiconify()
        pop.lift()
        pop.focus_force()
        pop.bind("<FocusOut>", lambda _: pop.after(60, self._close_popup))


class SegmentedControl(tk.Canvas):
    """分段切换按钮：用于主界面二选一模式（限伤 / 无敌），一键切换无下拉步数"""

    def __init__(self, parent, textvariable, values, width=148, height=34, font=FONT_B, bg=None, command=None):
        pbg = bg or (parent.cget("bg") if isinstance(parent, (tk.Frame, tk.Canvas)) else THEME["card"])
        super().__init__(parent, width=width, height=height, bg=pbg, highlightthickness=0, bd=0, cursor="hand2")
        self._var = textvariable
        self._values = list(values or [])
        self._box_w = width
        self._box_h = height
        self._font = font
        self._cmd = command
        self._hover_idx = -1
        self.bind("<Motion>", self._on_motion)
        self.bind("<Leave>", lambda _: self._set_hover(-1))
        self.bind("<Button-1>", self._on_click)
        self.bind("<Configure>", self._on_resize)
        self._var.trace_add("write", lambda *_: self._draw())
        self._draw()

    def _on_resize(self, e):
        if e.width > 20 and e.height > 15:
            self._box_w, self._box_h = e.width, e.height
            self._draw()

    def _set_hover(self, idx):
        if idx != self._hover_idx:
            self._hover_idx = idx
            self._draw()

    def _on_motion(self, e):
        n = max(1, len(self._values))
        idx = min(n - 1, max(0, int(e.x / (self._box_w / n))))
        self._set_hover(idx)

    def _on_click(self, e):
        if not self._values:
            return
        n = len(self._values)
        idx = min(n - 1, max(0, int(e.x / (self._box_w / n))))
        val = self._values[idx]
        if self._var.get() != val:
            self._var.set(val)
            if callable(self._cmd):
                self._cmd()
        self._draw()

    def _draw(self):
        self.delete("all")
        _round_rect(self, 1, 1, self._box_w - 1, self._box_h - 1, 8,
                    fill="#F3F4F6", outline=THEME["border"], width=1)
        n = len(self._values)
        if n <= 0:
            return
        cur = self._var.get()
        seg_w = (self._box_w - 6) / n
        for i, val in enumerate(self._values):
            x0 = 3 + i * seg_w
            x1 = x0 + seg_w
            is_cur = (val == cur)
            if is_cur:
                _round_rect(self, x0, 3, x1, self._box_h - 3, 6,
                            fill=THEME["card"], outline=THEME["border"], width=1)
                fg = THEME["primary"]
            else:
                if i == self._hover_idx:
                    _round_rect(self, x0, 3, x1, self._box_h - 3, 6, fill="#E5E7EB", outline="")
                fg = THEME["text_sub"]
            self.create_text((x0 + x1) / 2, self._box_h / 2, text=val, font=self._font, fill=fg)


class RoundedCard(tk.Canvas):
    """自绘圆角卡片容器：通过 Canvas 绘制弥散投影、平滑圆角底色与边框，内部 .body 为标准 Frame"""

    def __init__(self, parent, bg=THEME["card"], border=THEME["border"], radius=10, padx=16, pady=12):
        parent_bg = parent.cget("bg") if isinstance(parent, (tk.Frame, tk.Canvas)) else THEME["bg"]
        super().__init__(parent, bg=parent_bg, highlightthickness=0, bd=0)
        self._bg = bg
        self._border = border
        self._r = radius
        self._padx = padx
        self._pady = pady
        self._last_size = (0, 0)
        self._last_req = (0, 0)

        self.body = tk.Frame(self, bg=bg)
        self._win_id = self.create_window(padx, pady, window=self.body, anchor="nw")

        self.body.bind("<Configure>", self._on_body_configure)
        self.bind("<Configure>", self._on_canvas_configure)

    def _on_body_configure(self, _):
        req_w = max(20, self.body.winfo_reqwidth() + 2 * self._padx)
        req_h = max(20, self.body.winfo_reqheight() + 2 * self._pady + 2)
        if (req_w, req_h) != self._last_req:
            self._last_req = (req_w, req_h)
            self.configure(width=req_w, height=req_h)

    def _on_canvas_configure(self, e):
        w, h = e.width, e.height
        if w < 12 or h < 12:
            return
        if (w, h) != self._last_size:
            self._last_size = (w, h)
            self._redraw(w, h)
            # 若卡片非纵向拉伸容器，按实际内容高度同步，防止底部按钮被裁切
            try:
                is_exp = bool(self.pack_info().get("expand"))
            except Exception:
                is_exp = False
            if not is_exp:
                self.body.update_idletasks()
                req_h = max(20, self.body.winfo_reqheight() + 2 * self._pady + 2)
                if abs(req_h - h) > 2:
                    self._last_req = (self._last_req[0], req_h)
                    self.configure(height=req_h)

    def _redraw(self, w, h):
        self.delete("card_bg")
        _round_rect(self, 2, 3, w - 1, h - 1, self._r,
                    fill=THEME["shadow"], outline="", tags="card_bg")
        _round_rect(self, 1, 1, w - 2, h - 3, self._r,
                    fill=self._bg, outline=self._border, width=1, tags="card_bg")
        self.tag_lower("card_bg")
        self.itemconfigure(
            self._win_id,
            width=max(1, w - 2 * self._padx),
            height=max(1, h - 2 * self._pady - 2),
        )


class RoundedPill(tk.Canvas):
    """圆角胶囊徽章容器：用于战绩栏与对局明细奖励标签，自适应文字宽度"""

    def __init__(self, parent, bg="#F8FAFC", border="#E2E8F0", radius=6, padx=10, pady=4):
        pbg = parent.cget("bg") if isinstance(parent, (tk.Frame, tk.Canvas)) else THEME["card"]
        super().__init__(parent, width=20, height=20, bg=pbg, highlightthickness=0, bd=0)
        self._bg = bg
        self._border = border
        self._r = radius
        self._padx = padx
        self._pady = pady
        self._last_size = (0, 0)

        self.body = tk.Frame(self, bg=bg)
        self._win_id = self.create_window(padx, pady, window=self.body, anchor="nw")
        self.body.bind("<Configure>", lambda _: self.sync_size())
        self.bind("<Configure>", self._on_canvas_configure)

    def sync_size(self):
        self.body.update_idletasks()
        req_w = max(20, self.body.winfo_reqwidth() + 2 * self._padx + 4)
        req_h = max(20, self.body.winfo_reqheight() + 2 * self._pady + 2)
        if (req_w, req_h) != self._last_size:
            self._last_size = (req_w, req_h)
            self.configure(width=req_w, height=req_h)
            self._redraw(req_w, req_h)

    def _on_canvas_configure(self, e):
        w, h = e.width, e.height
        if w >= 8 and h >= 8:
            self._redraw(w, h)

    def _redraw(self, w, h):
        self.delete("pill_bg")
        _round_rect(self, 0, 0, w - 1, h - 1, self._r,
                    fill=self._bg, outline=self._border, width=1, tags="pill_bg")
        self.tag_lower("pill_bg")
        self.itemconfigure(
            self._win_id,
            width=max(1, w - 2 * self._padx),
            height=max(1, h - 2 * self._pady - 2),
        )


class DarkEntry(tk.Canvas):
    """圆角 6px 现代扁平输入框：带 #CBD5E1 边框、Focus 蓝光高亮、Placeholder 与数字约束"""

    def __init__(self, parent, textvariable=None, width=14, font=FONT,
                 placeholder="", digits_only=False, positive_int=False, px_width=None):
        pbg = parent.cget("bg") if isinstance(parent, (tk.Frame, tk.Canvas)) else THEME["card"]
        px_w = int(px_width) if px_width is not None else max(56, width * 9 + 18)
        super().__init__(parent, width=px_w, height=34, bg=pbg, highlightthickness=0, bd=0)
        self._box_w = px_w
        self._box_h = 34
        self._var = textvariable if textvariable is not None else tk.StringVar()
        self._placeholder = placeholder
        self._positive_int = bool(positive_int)
        self._digits_only = bool(digits_only or positive_int)
        self._showing_ph = False
        self._focused = False
        self._suppress_trace = False
        self._disabled = False

        self.entry = tk.Entry(
            self, textvariable=self._var, width=width, font=font,
            bg=THEME["input_bg"], fg=THEME["text"], insertbackground=THEME["primary"],
            relief="flat", bd=0, highlightthickness=0,
            selectbackground=THEME["primary_soft"], selectforeground=THEME["text"],
            disabledbackground=THEME["btn_dis"], disabledforeground=THEME["text_dim"],
        )
        self._win_id = self.create_window(10, 17, window=self.entry, anchor="w")
        self.bind("<Configure>", self._on_resize)
        self.entry.bind("<FocusIn>", self._on_focus_in)
        self.entry.bind("<FocusOut>", self._on_focus_out)
        if self._digits_only:
            self._var.trace_add("write", self._filter_digits)
        self._show_placeholder_if_empty()
        self._draw_border()

    def _on_resize(self, e):
        if e.width > 20 and e.height > 15:
            self._box_w, self._box_h = e.width, e.height
            self.coords(self._win_id, 10, self._box_h / 2)
            self.itemconfigure(self._win_id, width=max(10, self._box_w - 20))
            self._draw_border()

    def _draw_border(self):
        self.delete("entry_bg")
        fill = THEME["btn_dis"] if self._disabled else THEME["input_bg"]
        outline = THEME["border_foc"] if self._focused else THEME["input_border"]
        _round_rect(self, 1, 1, self._box_w - 1, self._box_h - 1, 8,
                    fill=fill, outline=outline, width=1.4 if self._focused else 1.2, tags="entry_bg")
        self.tag_lower("entry_bg")

    def _clean_text(self, raw):
        s = str(raw or "").strip()
        if self._digits_only:
            s = re.sub(r"\D+", "", s)
        if self._positive_int and s:
            s = s.lstrip("0")
        return s

    def _filter_digits(self, *_):
        if self._suppress_trace or self._showing_ph:
            return
        raw = self._var.get()
        cleaned = self._clean_text(raw)
        if cleaned != raw:
            self._suppress_trace = True
            self._var.set(cleaned)
            self._suppress_trace = False

    def _show_placeholder_if_empty(self):
        if self._placeholder and not self._focused and not self._var.get().strip():
            self._showing_ph = True
            self._suppress_trace = True
            self._var.set(self._placeholder)
            self._suppress_trace = False
            self.entry.configure(fg=THEME["text_dim"])

    def _on_focus_in(self, _):
        self._focused = True
        self._draw_border()
        if self._showing_ph:
            self._showing_ph = False
            self._suppress_trace = True
            self._var.set("")
            self._suppress_trace = False
            self.entry.configure(fg=THEME["text"])

    def _on_focus_out(self, _):
        self._focused = False
        self._draw_border()
        if not self._showing_ph:
            val = self._clean_text(self._var.get())
            if val != self._var.get():
                self._suppress_trace = True
                self._var.set(val)
                self._suppress_trace = False
        self._show_placeholder_if_empty()

    def get_value(self):
        """获取真实输入内容（占位符态返回空串，自动去除前后空格）"""
        if self._showing_ph:
            return ""
        return self._clean_text(self._var.get())

    def set_value(self, val):
        """程序化设置值，空串自动切换回占位符"""
        s = self._clean_text(val)
        self._showing_ph = False
        self._suppress_trace = True
        self._var.set(s)
        self._suppress_trace = False
        self.entry.configure(fg=THEME["text"])
        self._show_placeholder_if_empty()

    def set_enabled(self, enabled):
        """锁定或解锁输入框"""
        self._disabled = not enabled
        if enabled:
            self.entry.configure(state="normal",
                                 fg=THEME["text_dim"] if self._showing_ph else THEME["text"])
        else:
            self.entry.configure(state="disabled",
                                 disabledforeground=THEME["text_dim"] if self._showing_ph else THEME["text_sub"])
        self._draw_border()


class HelpTooltipIcon(tk.Canvas):
    """自绘 ? 问号图标，鼠标悬停时弹出简洁清晰的暗色 Tooltip 浮层"""

    def __init__(self, parent, tooltip_text, size=20):
        parent_bg = parent.cget("bg") if isinstance(parent, (tk.Frame, tk.Canvas)) else THEME["card"]
        super().__init__(parent, width=size, height=size, bg=parent_bg,
                         highlightthickness=0, bd=0, cursor="question_arrow")
        self._tip_text = tooltip_text
        self._size = size
        self._tip_win = None
        self._hovered = False
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self._draw()

    def _get_aa_icon(self, hovered):
        if not _HAS_PIL:
            return None
        s = int(self._size)
        dpi_k = round(_get_dpi_scale(), 2)
        key = ("help_q", s, bool(hovered), THEME["primary"], THEME["btn_sec"], THEME["border"], THEME["text_sub"], dpi_k)
        img = _AA_IMG_CACHE.get(key)
        if img is not None:
            return img

        def _draw_q(d, sw, sh):
            sc = sw / float(s)
            pad = 1.2 * sc
            if hovered:
                fill_col = _hex_to_rgba(THEME["primary"])
                out_col = _hex_to_rgba(THEME["primary"])
                fg_col = (255, 255, 255, 255)
            else:
                fill_col = _hex_to_rgba(THEME["btn_sec"])
                out_col = _hex_to_rgba(THEME["border"])
                fg_col = _hex_to_rgba(THEME["text_sub"])
            d.ellipse((pad, pad, sw - pad, sh - pad), fill=fill_col, outline=out_col, width=max(1, int(round(1.2 * sc))))
            font = _load_pil_font(s * 0.62 * sc, bold=True)
            try:
                d.text((sw / 2.0, sh / 2.0), "?", fill=fg_col, font=font, anchor="mm")
            except Exception:
                d.text((sw * 0.34, sh * 0.16), "?", fill=fg_col, font=font)

        img = render_aa_image((s, s), _draw_q, scale=4)
        _AA_IMG_CACHE[key] = img
        return img

    def _draw(self):
        self.delete("all")
        s = self._size
        aa_img = self._get_aa_icon(self._hovered)
        if aa_img is not None:
            self._cur_icon_img = aa_img
            self.create_image(s / 2.0, s / 2.0, image=self._cur_icon_img)
            return
        fill = THEME["primary"] if self._hovered else THEME["btn_sec"]
        outline = THEME["primary"] if self._hovered else THEME["border"]
        fg = "#FFFFFF" if self._hovered else THEME["text_sub"]
        self.create_oval(2, 2, s - 2, s - 2, fill=fill, outline=outline, width=1)
        self.create_text(s / 2, s / 2, text="?", fill=fg, font=("Microsoft YaHei UI", 9, "bold"))

    def _on_enter(self, _):
        self._hovered = True
        self._draw()
        if self._tip_win:
            return
        win = tk.Toplevel(self)
        win.wm_overrideredirect(True)
        win.attributes("-topmost", True)
        x = self.winfo_rootx() + self._size + 8
        y = self.winfo_rooty() - 4
        win.wm_geometry("+%d+%d" % (x, y))
        box = tk.Frame(win, bg=THEME["input_bg"], highlightbackground=THEME["accent"],
                       highlightthickness=1, padx=10, pady=8)
        box.pack()
        tk.Label(box, text=self._tip_text, justify="left", anchor="w",
                 font=FONT_SM, bg=THEME["input_bg"], fg=THEME["text"], wraplength=320).pack()
        self._tip_win = win

    def _on_leave(self, _):
        self._hovered = False
        self._draw()
        if self._tip_win:
            try:
                self._tip_win.destroy()
            except Exception:
                pass
            self._tip_win = None


class App:
    STRATEGY_LABELS = {
        "default": "默认策略",
        "weekly_achievement": "周成就优先",
    }
    STRATEGY_KEYS = {v: k for k, v in STRATEGY_LABELS.items()}

    HERO_STRATEGY_LABELS = {
        "default": "默认（不切换）",
        "achievement_priority": "成就优先",
    }
    HERO_STRATEGY_KEYS = {v: k for k, v in HERO_STRATEGY_LABELS.items()}

    MODE_LABELS = {
        "limit_dmg": "限伤",
        "god": "无敌",
    }
    MODE_KEYS = {v: k for k, v in MODE_LABELS.items()}

    ROUND_MODE_LABELS = {
        "unlimited_free": "不限局数(耗尽体力)",
        "custom": "自定义",
    }
    ROUND_MODE_KEYS = {v: k for k, v in ROUND_MODE_LABELS.items()}

    def __init__(self, root):
        self.root = root
        self.skill_strategy = botmod.get_saved_skill_strategy()
        self.hero_strategy = botmod.get_saved_hero_strategy()
        self.combat_mode = botmod.get_saved_combat_mode()
        self.auto_claim_daily = botmod.get_saved_auto_claim_daily()
        self.auto_claim_ach = botmod.get_saved_auto_claim_ach()
        self.auto_claim_var = tk.BooleanVar(value=self.auto_claim_daily)
        self.auto_claim_ach_var = tk.BooleanVar(value=self.auto_claim_ach)
        self.auto_claim_hint_var = tk.StringVar(value="")
        self.mode_var = tk.StringVar(value=self.MODE_LABELS[self.combat_mode])
        self.strategy_var = tk.StringVar(value=self.STRATEGY_LABELS[self.skill_strategy])
        self.hero_strategy_var = tk.StringVar(value=self.HERO_STRATEGY_LABELS[self.hero_strategy])
        self.auto_scroll_var = tk.BooleanVar(value=True)
        self._run_start_ts = None
        self._run_state_kind = "idle"
        self._breath_phase = 0
        self._session_rewards_base = None
        self.gap_min_val, self.gap_max_val = botmod.get_saved_gap()
        self.play_min_val, self.play_max_val = botmod.get_saved_play_duration()
        self.rest_min_val, self.rest_max_val = botmod.get_saved_rest_duration()
        self.round_mode = botmod.get_saved_round_mode()
        self.custom_rounds_saved = botmod.get_saved_custom_rounds()
        self.rid_saved = botmod.get_saved_rid()
        self.rid = tk.StringVar(value=self.rid_saved)
        self.rid_entry = None
        self.god = (self.combat_mode == "god")
        self.limit_dmg = (self.combat_mode == "limit_dmg")
        self.running = False
        self.logging_in = False
        self.claiming = False
        self.claiming_ach = False
        self.adv_win = None
        self.hist_win = None
        self.hist_tree = None
        self.claim_btn = None
        self.claim_ach_btn = None
        self.detail_log_win = None
        self.detail_text = None
        self.detail_err_var = None
        self.debug_logs = collections.deque(maxlen=1000)
        self.summary_logs = collections.deque(maxlen=300)
        self.thread = None
        self.bot = None
        self.last_hud = ""
        self.rest_status_override = ""
        self.wrap = None
        self._avatar_img = None

        root.title("魔法骑士 · 自动挂机助手")
        root.geometry("980x680")
        root.minsize(880, 600)
        root.configure(bg=THEME["bg"])
        icon_base = getattr(sys, "_MEIPASS", ROOT)
        icon_path = os.path.join(icon_base, "icon.ico")
        if os.path.isfile(icon_path):
            try:
                root.iconbitmap(icon_path)
            except Exception:
                pass

        self._configure_ttk_styles()
        self._build()
        self._refresh_stats_ui()

        botmod.add_log_sink(LOG_Q.put)
        botmod.add_summary_sink(SUMMARY_Q.put)
        botmod.add_stats_sink(lambda: STATS_Q.put(True))
        botmod.add_status_sink(STATUS_Q.put)
        root.after(150, self._pump)
        root.protocol("WM_DELETE_WINDOW", self.on_close)

        self._log("[系统] 界面就绪。当前模式：%s | 选卡策略：%s"
                  % (self.MODE_LABELS[self.combat_mode], self.STRATEGY_LABELS[self.skill_strategy]), "sys")
        self._log_debug("[系统] 首次使用请先点击右上角「登录斗鱼」完成扫码，登录态将自动保存在本机。", "dim")
        self._log_debug("[系统] 数据目录：%s" % botmod.DATA_DIR, "dim")
        self._refresh_login_badge()

    def _configure_ttk_styles(self):
        style = ttk.Style()
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure(
            "Dark.Vertical.TScrollbar",
            background=THEME["btn_sec"],
            troughcolor=THEME["input_bg"],
            bordercolor=THEME["input_bg"],
            arrowcolor=THEME["text_sub"],
            relief="flat",
            width=10,
        )
        style.map(
            "Dark.Vertical.TScrollbar",
            background=[("active", THEME["btn_sec_hov"]), ("pressed", THEME["accent"])],
        )
        style.configure(
            "Dark.TCombobox",
            fieldbackground=THEME["input_bg"],
            background=THEME["btn_sec"],
            foreground=THEME["text"],
            arrowcolor=THEME["text_sub"],
            bordercolor=THEME["border"],
            lightcolor=THEME["border"],
            darkcolor=THEME["border"],
            selectbackground=THEME["input_bg"],
            selectforeground=THEME["text"],
            padding=(8, 4),
        )
        style.map(
            "Dark.TCombobox",
            fieldbackground=[("readonly", THEME["input_bg"])],
            foreground=[("readonly", THEME["text"])],
            bordercolor=[("focus", THEME["border_foc"]), ("hover", THEME["border_foc"])],
            background=[("active", THEME["btn_sec_hov"])],
        )
        self.root.option_add("*TCombobox*Listbox.background", THEME["card"])
        self.root.option_add("*TCombobox*Listbox.foreground", THEME["text"])
        self.root.option_add("*TCombobox*Listbox.selectBackground", THEME["accent_hov"])
        self.root.option_add("*TCombobox*Listbox.selectForeground", THEME["text"])
        self.root.option_add("*TCombobox*Listbox.font", FONT)
        style.configure(
            "Dark.Treeview",
            background=THEME["input_bg"],
            fieldbackground=THEME["input_bg"],
            foreground=THEME["text"],
            rowheight=28,
            borderwidth=0,
            font=FONT_SM,
        )
        style.configure(
            "Dark.Treeview.Heading",
            background=THEME["btn_sec"],
            foreground=THEME["text"],
            relief="flat",
            font=FONT_B,
        )
        style.map(
            "Dark.Treeview",
            background=[("selected", THEME["accent_hov"])],
            foreground=[("selected", THEME["text"])],
        )

    def _refresh_login_badge(self, log_msg=True):
        if not hasattr(self, "account_box") or not self.account_box.winfo_exists():
            return
        for ch in self.account_box.winfo_children():
            ch.destroy()

        if not botmod.CHROME:
            tk.Label(self.account_box, text="缺少浏览器", font=FONT_SM,
                     bg=THEME["bg"], fg=THEME["warn"]).pack()
            if log_msg:
                self._log("!! 未检测到 Chrome/Edge，请先安装 Google Chrome", "warn")
            return

        acc = botmod.get_login_account_info()
        if acc is None and self.running and self.bot and getattr(self.bot, "uid", None):
            uid_s = str(self.bot.uid)
            acc = {
                "uid": uid_s,
                "nn": str(getattr(self.bot, "nn", "") or ""),
                "avatar": botmod.get_avatar_path(uid_s),
            }

        if acc is None:
            btn = RoundedButton(
                self.account_box, text="登录斗鱼", width=96, height=34, radius=9, font=FONT_SM,
                bg=THEME["accent"], hover_bg=THEME["accent_hov"], fg=THEME["accent_fg"],
                command=self.login,
            )
            btn.pack()
            if log_msg:
                self._log("[系统] 未检测到登录态，建议先点击右上角「登录斗鱼」", "warn")
            return

        uid = acc.get("uid") or ""
        nn = acc.get("nn") or uid or "斗鱼玩家"
        avt_path = acc.get("avatar") or botmod.get_avatar_path(uid)
        disp_nn = (nn[:13] + "…") if len(nn) > 14 else nn

        # 已登录：轻量级账户组件（默认透明，Hover 显示 #EEF2F6，30x30 正圆头像 + 8px 绿点 + 加粗昵称 + ▾）
        acc_pill = RoundedPill(self.account_box, bg=THEME["bg"], border=THEME["bg"], radius=8, padx=8, pady=4)
        avt_canvas = tk.Canvas(acc_pill.body, width=32, height=32, bg=THEME["bg"],
                               highlightthickness=0, bd=0, cursor="hand2")
        avt_canvas.pack(side="left", padx=(0, 8))
        self._avatar_img = None
        has_real_avatar = False

        if _HAS_PIL:
            src_img = None
            if avt_path and os.path.isfile(avt_path):
                try:
                    src_img = Image.open(avt_path).convert("RGBA")
                    has_real_avatar = True
                except Exception:
                    src_img = None

            # 用 4 倍超采样先裁剪头像再叠加描边与状态点
            dpi_scale = _get_dpi_scale()
            eff_scale = max(4.0, 4.0 * dpi_scale)
            ss = max(32, int(round(32 * eff_scale)))
            base_rgba = Image.new("RGBA", (ss, ss), (0, 0, 0, 0))
            sc = ss / 32.0
            ax1, ay1, ax2, ay2 = int(round(1 * sc)), int(round(1 * sc)), int(round(31 * sc)), int(round(31 * sc))
            aw, ah = max(1, ax2 - ax1), max(1, ay2 - ay1)
            resamp = getattr(getattr(Image, "Resampling", Image), "LANCZOS", Image.LANCZOS)
            if src_img is not None:
                w0, h0 = src_img.size
                side = min(w0, h0)
                src_sq = src_img.crop(((w0 - side) // 2, (h0 - side) // 2, (w0 + side) // 2, (h0 + side) // 2)) if (w0 != h0 and side > 0) else src_img
                resized = src_sq.resize((aw, ah), resamp)
                mask = Image.new("L", (aw, ah), 0)
                ImageDraw.Draw(mask).ellipse((0, 0, aw - 1, ah - 1), fill=255)
                base_rgba.paste(resized, (ax1, ay1), mask)
            else:
                ImageDraw.Draw(base_rgba).ellipse((ax1, ay1, ax2, ay2), fill=_hex_to_rgba(THEME["primary_soft"]))
            draw_ov = ImageDraw.Draw(base_rgba)
            draw_ov.ellipse((ax1, ay1, ax2, ay2), outline=_hex_to_rgba(THEME["border"]), width=max(1, int(round(1.0 * sc))))
            if not has_real_avatar:
                ch0 = (nn[:1] or "U").upper()
                fnt = _load_pil_font(14 * sc, bold=True)
                try:
                    draw_ov.text((ss / 2.0, ss / 2.0), ch0, fill=_hex_to_rgba(THEME["accent"]), font=fnt, anchor="mm")
                except Exception:
                    draw_ov.text((ss * 0.34, ss * 0.24), ch0, fill=_hex_to_rgba(THEME["accent"]), font=fnt)
            # 右下角 8px 在线绿点（带白色外描边）
            draw_ov.ellipse((int(round(20.2 * sc)), int(round(20.2 * sc)), int(round(31.6 * sc)), int(round(31.6 * sc))),
                            fill=(255, 255, 255, 255))
            draw_ov.ellipse((int(round(22.0 * sc)), int(round(22.0 * sc)), int(round(29.8 * sc)), int(round(29.8 * sc))),
                            fill=_hex_to_rgba(THEME["success"]))
            self._avatar_img = ImageTk.PhotoImage(base_rgba.resize((32, 32), resamp))
            avt_canvas.create_image(16, 16, image=self._avatar_img)
        else:
            avt_canvas.create_oval(1, 1, 31, 31, fill=THEME["primary_soft"], outline=THEME["border"], width=1)
            if avt_path and os.path.isfile(avt_path):
                try:
                    img = tk.PhotoImage(file=avt_path)
                    sw = max(1, img.width() // 28)
                    if sw > 1:
                        img = img.subsample(sw, sw)
                    self._avatar_img = img
                    avt_canvas.create_image(16, 16, image=self._avatar_img)
                except Exception:
                    self._avatar_img = None
            if self._avatar_img is None:
                ch0 = (nn[:1] or "U").upper()
                avt_canvas.create_text(16, 16, text=ch0, font=("Microsoft YaHei UI", 11, "bold"), fill=THEME["accent"])
            avt_canvas.create_oval(22, 22, 31, 31, fill=THEME["success"], outline="#FFFFFF", width=2)

        nick_lbl = tk.Label(acc_pill.body, text=disp_nn, font=FONT_B,
                            bg=THEME["bg"], fg=THEME["text"], cursor="hand2")
        nick_lbl.pack(side="left")
        caret_lbl = tk.Label(acc_pill.body, text="▾", font=("Microsoft YaHei UI", 8),
                             bg=THEME["bg"], fg=THEME["text_sub"], cursor="hand2")
        caret_lbl.pack(side="left", padx=(4, 0))
        acc_pill.sync_size()
        acc_pill.pack()

        def _set_acc_hover(on):
            bgc = "#EEF2F6" if on else THEME["bg"]
            acc_pill._bg = bgc
            acc_pill._border = bgc
            acc_pill.body.config(bg=bgc)
            avt_canvas.config(bg=bgc)
            nick_lbl.config(bg=bgc)
            caret_lbl.config(bg=bgc)
            acc_pill._redraw(acc_pill.winfo_reqwidth(), acc_pill.winfo_reqheight())

        def _open_acc_menu(_=None):
            if getattr(self, "_acc_pop", None) and self._acc_pop.winfo_exists():
                self._acc_pop.destroy()
                self._acc_pop = None
                return
            pop = tk.Toplevel(self.root)
            pop.withdraw()
            pop.overrideredirect(True)
            pop.configure(bg=THEME["bg"])
            self._acc_pop = pop
            card = RoundedCard(pop, bg=THEME["card"], border=THEME["border"], radius=8, padx=4, pady=4)
            card.pack(fill="both", expand=True)

            def _close_acc():
                if pop.winfo_exists():
                    pop.destroy()
                self._acc_pop = None

            for txt, fn in (("🔄  切换账号", self.login), ("🚪  退出登录", self.logout)):
                lbl = tk.Label(card.body, text=txt, anchor="w", font=FONT_SM,
                               bg=THEME["card"], fg=THEME["text"], padx=12, pady=6, cursor="hand2")
                lbl.pack(fill="x")
                lbl.bind("<Button-1>", lambda _, f=fn: (_close_acc(), f()))
                lbl.bind("<Enter>", lambda _, w=lbl: w.config(bg=THEME["primary_soft"], fg=THEME["primary"]))
                lbl.bind("<Leave>", lambda _, w=lbl: w.config(bg=THEME["card"], fg=THEME["text"]))

            card.body.update_idletasks()
            mw = max(132, card.body.winfo_reqwidth() + 2 * card._padx + 2)
            mh = card.body.winfo_reqheight() + 2 * card._pady + 4
            card.configure(width=mw, height=mh)
            card._redraw(mw, mh)
            pop.update_idletasks()
            btn_r = acc_pill.winfo_rootx() + acc_pill.winfo_width()
            px = max(10, btn_r - mw)
            py = acc_pill.winfo_rooty() + acc_pill.winfo_height() + 4
            pop.geometry("%dx%d+%d+%d" % (mw, mh, px, py))
            pop.deiconify()
            pop.lift()
            pop.focus_force()
            pop.bind("<FocusOut>", lambda _: pop.after(60, _close_acc))

        for w in (acc_pill, acc_pill.body, avt_canvas, nick_lbl, caret_lbl):
            w.bind("<Button-1>", _open_acc_menu)
            w.bind("<Enter>", lambda _: _set_acc_hover(True))
            w.bind("<Leave>", lambda _: _set_acc_hover(False))
        if log_msg:
            self._log("[系统] 已登录：%s" % nn, "dim")

    def logout(self):
        """清除本机保存的斗鱼登录态并刷新右上角账户组件"""
        if self.running:
            messagebox.showwarning("挂机运行中", "请先停止当前挂机后再退出登录。")
            return
        if not messagebox.askyesno("退出登录", "确定退出当前斗鱼账号并清除本机登录态吗？"):
            return
        removed = False
        for rel in ("Default\\Cookies", "Default\\Cookies-wal", "Default\\Cookies-shm",
                    "Default\\Network\\Cookies", "Default\\Network\\Cookies-wal", "Default\\Network\\Cookies-shm"):
            fp = os.path.join(botmod.PROFILE, rel)
            if os.path.isfile(fp):
                try:
                    os.remove(fp)
                    removed = True
                except Exception:
                    pass
        self._avatar_img = None
        self._refresh_login_badge(log_msg=False)
        self._log("[系统] %s" % ("已退出登录并清除登录态" if removed else "已刷新登录状态"), "dim")

    def _open_more_menu(self):
        """右上角二级菜单：8px 圆角浮层，右边缘与「菜单」按钮对齐向左展开，避免遮挡右侧头像昵称"""
        if getattr(self, "_more_pop", None) and self._more_pop.winfo_exists():
            self._more_pop.destroy()
            self._more_pop = None
            return

        pop = tk.Toplevel(self.root)
        pop.withdraw()
        pop.overrideredirect(True)
        pop.configure(bg=THEME["bg"])
        self._more_pop = pop

        def _close():
            if pop.winfo_exists():
                pop.destroy()
            self._more_pop = None

        def _run_cmd(fn):
            _close()
            fn()

        card = RoundedCard(pop, bg=THEME["card"], border=THEME["input_border"], radius=8, padx=6, pady=6)
        card.pack(fill="both", expand=True)

        items = [
            ("⚙  进阶设置", self.open_advanced_settings),
            ("📊  对局明细", self.open_battle_history),
            ("📜  详细日志", self.open_detail_log),
            None,
            ("📁  数据目录", self.open_dir),
            ("🔄  切换 / 登录账号", self.login),
        ]
        for it in items:
            if it is None:
                tk.Frame(card.body, bg=THEME["border"], height=1).pack(fill="x", padx=6, pady=3)
                continue
            label_txt, cb = it
            lbl = tk.Label(card.body, text=label_txt, anchor="w", font=FONT_SM,
                           bg=THEME["card"], fg=THEME["text"], padx=12, pady=6, cursor="hand2")
            lbl.pack(fill="x")
            lbl.bind("<Button-1>", lambda _, f=cb: _run_cmd(f))
            lbl.bind("<Enter>", lambda _, w=lbl: w.config(bg=THEME["primary_soft"], fg=THEME["primary"]))
            lbl.bind("<Leave>", lambda _, w=lbl: w.config(bg=THEME["card"], fg=THEME["text"]))

        card.body.update_idletasks()
        mw = 176
        mh = card.body.winfo_reqheight() + 2 * card._pady + 4
        card.configure(width=mw, height=mh)
        card._redraw(mw, mh)
        pop.update_idletasks()
        # 右对齐：菜单右边缘与 menu_btn 右边缘齐平，向左下方展开
        btn_right = self.menu_btn.winfo_rootx() + self.menu_btn.winfo_width()
        px = max(10, btn_right - mw)
        py = self.menu_btn.winfo_rooty() + self.menu_btn.winfo_height() + 6
        pop.geometry("%dx%d+%d+%d" % (mw, mh, px, py))
        pop.deiconify()
        pop.lift()
        pop.focus_force()
        pop.bind("<FocusOut>", lambda _: pop.after(80, _close))

    # ---------- UI 构建 ----------
    def _build(self):
        wrap = tk.Frame(self.root, bg=THEME["bg"], padx=24, pady=18)
        wrap.pack(fill="both", expand=True)
        self.wrap = wrap

        # 1. 顶部极简商业化 Header Bar
        header = tk.Frame(wrap, bg=THEME["bg"])
        header.pack(fill="x", pady=(0, 20))

        title_box = tk.Frame(header, bg=THEME["bg"])
        title_box.pack(side="left", pady=4)
        self._title_logo_img = None
        logo_base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
        logo_path = os.path.join(logo_base, "logo.png")
        if os.path.isfile(logo_path):
            try:
                self._title_logo_img = tk.PhotoImage(file=logo_path)
                tk.Label(title_box, image=self._title_logo_img, bg=THEME["bg"]).pack(side="left", padx=(0, 10))
            except Exception:
                self._title_logo_img = None
        tk.Label(title_box, text="魔法骑士", font=FONT_TITLE,
                 bg=THEME["bg"], fg=THEME["text"]).pack(side="left")

        actions = tk.Frame(header, bg=THEME["bg"])
        actions.pack(side="right")

        RoundedButton(
            actions, text="⚙ 进阶设置", width=102, height=34, radius=8, font=FONT_SM,
            bg=THEME["btn_sec"], hover_bg=THEME["btn_sec_hov"], fg=THEME["text"],
            border=THEME["border"], command=self.open_advanced_settings,
        ).pack(side="left", padx=(0, 8))

        RoundedButton(
            actions, text="📜 详细日志", width=102, height=34, radius=8, font=FONT_SM,
            bg=THEME["btn_sec"], hover_bg=THEME["btn_sec_hov"], fg=THEME["text"],
            border=THEME["border"], command=self.open_detail_log,
        ).pack(side="left", padx=(0, 10))

        self.account_box = tk.Frame(actions, bg=THEME["bg"])
        self.account_box.pack(side="left")

        # 模块一：极简通栏控制台（左 42% 挂机目标与策略摘要 | 1px 分隔线 | 右 58% 状态与启停控制）
        console_card_wrap = RoundedCard(wrap, bg=THEME["card"], border=THEME["border"],
                                        radius=8, padx=20, pady=18)
        console_card_wrap.pack(fill="x", pady=(0, 16))
        console_card = console_card_wrap.body
        console_card.columnconfigure(0, weight=42, uniform="console_cols")
        console_card.columnconfigure(1, weight=0)
        console_card.columnconfigure(2, weight=58, uniform="console_cols")

        # 左侧：挂机目标与策略摘要（占约 42%）
        left_pane = tk.Frame(console_card, bg=THEME["card"])
        left_pane.grid(row=0, column=0, sticky="nsew")

        rounds_row = tk.Frame(left_pane, bg=THEME["card"])
        rounds_row.pack(fill="x", pady=(0, 12))
        tk.Label(rounds_row, text="挂机局数", font=FONT_CARD,
                 bg=THEME["card"], fg=THEME["text"]).pack(side="left", padx=(0, 10))
        self.round_mode_var = tk.StringVar(value=self.ROUND_MODE_LABELS[self.round_mode])
        self.round_mode_cb = RoundedSelect(
            rounds_row, textvariable=self.round_mode_var, width=172, height=34,
            values=list(self.ROUND_MODE_LABELS.values()), font=FONT, bg=THEME["card"],
        )
        self.round_mode_cb.pack(side="left")
        self.round_mode_cb.bind("<<ComboboxSelected>>", self.on_round_mode_change)

        self.custom_rounds_wrap = tk.Frame(rounds_row, bg=THEME["card"])
        self.rounds = tk.StringVar(value="")
        self.custom_rounds_entry = DarkEntry(
            self.custom_rounds_wrap, textvariable=self.rounds, width=4,
            placeholder="10", positive_int=True, px_width=56,
        )
        self.custom_rounds_entry.pack(side="left")
        if self.custom_rounds_saved:
            self.custom_rounds_entry.set_value(self.custom_rounds_saved)
        tk.Label(self.custom_rounds_wrap, text="局", font=FONT_SM,
                 bg=THEME["card"], fg=THEME["text_sub"]).pack(side="left", padx=(6, 0))
        self._sync_custom_rounds_visibility()

        # 第二行：策略摘要胶囊组（固定 26px 高度 Canvas，防塌陷；悬停高亮，点击打开进阶设置）
        self.adv_summary = tk.StringVar(value="")
        pills_row = tk.Frame(left_pane, bg=THEME["card"])
        pills_row.pack(fill="x", pady=(2, 0))
        self._summary_pills = []
        self._summary_tip_win = None
        _pill_font = tkfont.Font(family="Microsoft YaHei UI", size=9)

        def _show_pill_tip(widget):
            if self._summary_tip_win and self._summary_tip_win.winfo_exists():
                self._summary_tip_win.destroy()
            win = tk.Toplevel(self.root)
            win.wm_overrideredirect(True)
            win.attributes("-topmost", True)
            wx = widget.winfo_rootx()
            wy = widget.winfo_rooty() + widget.winfo_height() + 4
            win.wm_geometry("+%d+%d" % (wx, wy))
            box = tk.Frame(win, bg="#1E293B", padx=8, pady=4)
            box.pack()
            tk.Label(box, text="点击修改策略", font=FONT_SM, bg="#1E293B", fg="#FFFFFF").pack()
            self._summary_tip_win = win

        def _hide_pill_tip():
            if self._summary_tip_win and self._summary_tip_win.winfo_exists():
                try:
                    self._summary_tip_win.destroy()
                except Exception:
                    pass
            self._summary_tip_win = None

        for _idx in range(3):
            pc = tk.Canvas(pills_row, width=64, height=26, bg=THEME["card"],
                           highlightthickness=0, bd=0, cursor="hand2")
            pc.pack(side="left", padx=(0, 8))
            pc._pill_text = ""
            pc._pill_hov = False

            def _redraw_pill(c=pc):
                c.delete("all")
                txt = c._pill_text or ""
                pw = max(48, _pill_font.measure(txt) + 20)
                if int(c.cget("width")) != pw:
                    c.configure(width=pw)
                bgc = THEME["primary_soft"] if c._pill_hov else "#F3F4F6"
                bdc = THEME["primary"] if c._pill_hov else THEME["border"]
                fgc = THEME["primary"] if c._pill_hov else THEME["text_sub"]
                _round_rect(c, 1, 1, pw - 1, 25, 7, fill=bgc, outline=bdc, width=1)
                c.create_text(pw / 2.0, 13.0, text=txt, font=FONT_SM, fill=fgc)

            pc._redraw_pill = _redraw_pill

            def _bind_pill(c=pc):
                def _on_e(_):
                    c._pill_hov = True
                    c._redraw_pill()
                    _show_pill_tip(c)

                def _on_l(_):
                    c._pill_hov = False
                    c._redraw_pill()
                    _hide_pill_tip()

                def _on_c(_):
                    _hide_pill_tip()
                    self.open_advanced_settings()

                c.bind("<Enter>", _on_e)
                c.bind("<Leave>", _on_l)
                c.bind("<Button-1>", _on_c)

            _bind_pill()
            self._summary_pills.append(pc)

        self._refresh_adv_summary()

        # 中间 1px 浅灰竖线分隔
        tk.Frame(console_card, bg=THEME["border"], width=1).grid(row=0, column=1, sticky="ns", padx=18)

        # 右侧：状态与启停控制（占约 58%）
        right_pane = tk.Frame(console_card, bg=THEME["card"])
        right_pane.grid(row=0, column=2, sticky="nsew")

        r_top = tk.Frame(right_pane, bg=THEME["card"])
        r_top.pack(fill="x", pady=(0, 12))

        self.run_badge_pill = RoundedPill(r_top, bg="#F3F4F6", border=THEME["border"], radius=8, padx=10, pady=4)
        self.run_badge_dot = tk.Label(self.run_badge_pill.body, text="●", font=("Microsoft YaHei UI", 9),
                                      bg="#F3F4F6", fg=THEME["text_sub"])
        self.run_badge_dot.pack(side="left", padx=(0, 6))
        self.run_badge_lbl = tk.Label(self.run_badge_pill.body, text="未运行", font=FONT_B,
                                      bg="#F3F4F6", fg=THEME["text_sub"])
        self.run_badge_lbl.pack(side="left")
        self.run_badge_pill.sync_size()
        self.run_badge_pill.pack(side="left")

        self.elapsed_var = tk.StringVar(value="00:00:00")
        tk.Label(r_top, textvariable=self.elapsed_var, font=FONT_NUM,
                 bg=THEME["card"], fg=THEME["text_sub"]).pack(side="right")

        btn_row = tk.Frame(right_pane, bg=THEME["card"])
        btn_row.pack(fill="x", pady=(0, 0))

        self.start_btn = RoundedButton(
            btn_row, text="开始挂机", width=130, height=34, radius=8,
            bg=THEME["primary"], hover_bg=THEME["primary_hov"], fg=THEME["primary_fg"],
            command=self.start,
        )
        self.start_btn.pack(side="left", padx=(0, 8))

        self.stop_after_btn = RoundedButton(
            btn_row, text="本局后停", width=98, height=34, radius=8, font=FONT_SM,
            bg=THEME["btn_sec"], hover_bg=THEME["btn_sec_hov"], fg=THEME["text"],
            border=THEME["input_border"], state="disabled", command=self.stop_after_round,
        )
        self.stop_after_btn.pack(side="left", padx=(0, 8))

        self.stop_btn = RoundedButton(
            btn_row, text="强制停止", width=98, height=34, radius=8, font=FONT_SM,
            bg=THEME["card"], hover_bg=THEME["danger_soft"], fg=THEME["danger"],
            border=THEME["danger"], state="disabled", command=self.stop,
        )
        self.stop_btn.pack(side="left")

        self._console_card_wrap = console_card_wrap
        console_card.update_idletasks()
        console_card_wrap._on_body_configure(None)

        # 模块二：收益看板栏（今日对局 hover 高亮 + 4 核心资源卡片含增量角标，增大内边距提升呼吸感）
        stats_card_wrap = RoundedCard(wrap, bg=THEME["card"], border=THEME["border"],
                                      radius=8, padx=20, pady=15)
        stats_card_wrap.pack(fill="x", pady=(0, 16))
        stats_card = stats_card_wrap.body

        stats_top = tk.Frame(stats_card, bg=THEME["card"])
        stats_top.pack(fill="x")

        self.battle_cnt_pill = RoundedPill(
            stats_top, bg=THEME["primary_soft"], border="#BFDBFE", radius=6, padx=12, pady=6,
        )
        self.battle_cnt_btn = tk.Label(
            self.battle_cnt_pill.body, text="今日对局  0 场  ▸", font=FONT_NUM,
            bg=THEME["primary_soft"], fg=THEME["primary"], cursor="hand2",
        )
        self.battle_cnt_btn.pack()
        self.battle_cnt_pill.sync_size()
        self.battle_cnt_pill.pack(side="left", anchor="nw")
        for _bw in (self.battle_cnt_pill, self.battle_cnt_pill.body, self.battle_cnt_btn):
            _bw.bind("<Button-1>", lambda _: self.open_battle_history())
            _bw.bind("<Enter>", lambda _: self._set_battle_pill_hover(True))
            _bw.bind("<Leave>", lambda _: self._set_battle_pill_hover(False))

        self.rewards_flow = tk.Frame(stats_top, bg=THEME["card"])
        self.rewards_flow.pack(side="right", fill="x", expand=True, padx=(12, 0))

        # 模块三：实时日志面板（工具栏 + #111827 深色终端）
        monitor_card_wrap = RoundedCard(wrap, bg=THEME["card"], border=THEME["border"],
                                        radius=8, padx=14, pady=12)
        monitor_card_wrap.pack(fill="both", expand=True)
        monitor_card = monitor_card_wrap.body

        hud_bar = tk.Frame(monitor_card, bg=THEME["card"], padx=4, pady=2)
        hud_bar.pack(fill="x", pady=(0, 8))

        self.status_dot = tk.Label(hud_bar, text="●", font=("Microsoft YaHei UI", 10),
                                   bg=THEME["card"], fg=THEME["text_dim"])
        self.status_dot.pack(side="left", padx=(0, 8))

        self.status = tk.StringVar(value="实时运行日志 · 共 0 条")
        tk.Label(hud_bar, textvariable=self.status, anchor="w", font=("Consolas", 10, "bold"),
                 bg=THEME["card"], fg=THEME["text"]).pack(side="left", fill="x", expand=True)

        self.clear_btn = RoundedButton(
            hud_bar, text="清空", width=56, height=28, radius=8, font=FONT_SM,
            bg=THEME["btn_sec"], hover_bg=THEME["btn_sec_hov"], fg=THEME["text_sub"],
            border=THEME["input_border"], command=self._clear_log,
        )
        self.clear_btn.pack(side="right", padx=(6, 0))

        self.copy_summary_btn = RoundedButton(
            hud_bar, text="复制日志", width=76, height=28, radius=8, font=FONT_SM,
            bg=THEME["btn_sec"], hover_bg=THEME["btn_sec_hov"], fg=THEME["text_sub"],
            border=THEME["input_border"], command=self._copy_summary_log,
        )
        self.copy_summary_btn.pack(side="right", padx=(6, 0))

        RoundedCheckbutton(
            hud_bar, text="自动滚动", variable=self.auto_scroll_var,
            font=FONT_SM, bg=THEME["card"],
        ).pack(side="right", padx=(0, 8))

        tk.Frame(monitor_card, bg=THEME["border"], height=1).pack(fill="x", pady=(0, 8))

        term_wrap = RoundedCard(monitor_card, bg=THEME["term_bg"], border=THEME["term_bg"],
                                radius=8, padx=8, pady=8)
        term_wrap.pack(fill="both", expand=True)
        log_card = term_wrap.body

        self.text = tk.Text(
            log_card, wrap="none", height=16, font=FONT_MONO,
            bg=THEME["term_bg"], fg=THEME["term_fg"], insertbackground=THEME["term_fg"],
            insertwidth=0, spacing1=3, spacing3=3, relief="flat", bd=4, highlightthickness=0, state="disabled",
            selectbackground=THEME["term_sel_bg"], selectforeground="#FFFFFF",
        )
        sb = RoundedScrollbar(log_card, command=self.text.yview, bg=THEME["term_bg"])
        self.text.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y", padx=(4, 0))
        self.text.pack(side="left", fill="both", expand=True)

        for tag, key in (
            ("ts",   "term_ts"),
            ("god",  "term_err"),
            ("err",  "term_err"),
            ("win",  "term_win"),
            ("pick", "term_pick"),
            ("warn", "term_err"),
            ("sys",  "term_sys"),
            ("dim",  "term_dim"),
        ):
            self.text.tag_config(tag, foreground=THEME[key])

    # ---------- 日志 ----------
    def _clear_text_widget(self, widget):
        widget.configure(state="normal")
        try:
            widget.delete("1.0", "end")
        finally:
            widget.configure(state="disabled")

    def _append_text_line(self, widget, msg, tag=None):
        widget.configure(state="normal")
        try:
            widget.insert("end", msg + "\n", tag)
            widget.see("end")
            if int(widget.index("end-1c").split(".")[0]) > 1000:
                widget.delete("1.0", "200.0")
        finally:
            widget.configure(state="disabled")

    def _copy_summary_log(self):
        if hasattr(self, "text") and self.text.winfo_exists():
            txt = self.text.get("1.0", "end-1c")
            self.root.clipboard_clear()
            self.root.clipboard_append(txt)
            if hasattr(self, "copy_summary_btn") and self.copy_summary_btn.winfo_exists():
                self.copy_summary_btn.config_btn(text="✓ 已复制")
                self.root.after(1500, lambda: self.copy_summary_btn.config_btn(text="复制日志")
                                if self.copy_summary_btn.winfo_exists() else None)

    def _clear_log(self):
        self.summary_logs.clear()
        self._clear_text_widget(self.text)
        self._log_summary("首页日志已清空", "dim")

    def _clear_detail_logs(self):
        self.debug_logs.clear()
        if self.detail_text and self.detail_text.winfo_exists():
            self._clear_text_widget(self.detail_text)

    def _classify_tag(self, line):
        if "异常" in line or "失败" in line or "报错" in line or "不足" in line or "!!" in line:
            return "err"
        if "升级选卡" in line:
            return "pick"
        if "局内 分钟=" in line or line.startswith("[网络"):
            return "dim"
        if ("胜" in line and ("搭配存档" in line or "对局结束" in line)) or "领取" in line or "核验通过" in line:
            return "win"
        if "[系统]" in line or "对局开始" in line or "开始挂机" in line:
            return "sys"
        return None

    def _format_summary_line(self, msg):
        """精简主界面日志：去掉 [系统] 前缀，统一保留 HH:MM:SS 时间戳"""
        s = (msg or "").strip()
        ts = ""
        m = re.match(r"^\[(\d{2}:\d{2}:\d{2})\]\s*(.*)$", s)
        if m:
            ts, s = m.group(1), m.group(2)
        else:
            ts = datetime.datetime.now().strftime("%H:%M:%S")
        if s.startswith("[系统]"):
            s = s[4:].lstrip()
        return ts, s

    def _log_summary(self, msg, tag=None):
        self.summary_logs.append((msg, tag))
        if hasattr(self, "text") and self.text.winfo_exists():
            ts, body = self._format_summary_line(msg)
            self.text.configure(state="normal")
            try:
                self.text.insert("end", ts + "  ", "ts")
                self.text.insert("end", body + "\n", tag)
                if self.auto_scroll_var.get():
                    self.text.see("end")
                if int(self.text.index("end-1c").split(".")[0]) > 1000:
                    self.text.delete("1.0", "200.0")
            finally:
                self.text.configure(state="disabled")
            if not self.running and hasattr(self, "status"):
                self.status.set("实时运行日志 · 共 %d 条" % len(self.summary_logs))

    def _log_debug(self, msg, tag=None):
        self.debug_logs.append((msg, tag))
        if self.detail_text and self.detail_text.winfo_exists():
            if hasattr(self, "_detail_matches") and not self._detail_matches(msg, tag):
                return
            self._append_text_line(self.detail_text, msg, tag)

    def _log(self, msg, tag=None):
        """GUI 核心业务日志：同时写入首页精简日志与详细调试日志"""
        self._log_summary(msg, tag)
        self._log_debug(msg, tag)

    def open_detail_log(self, error_title=None, error_detail=None):
        """打开独立详细调试日志弹窗（#111827 深色终端 + 级别筛选 + 关键词搜索 + Toast 反馈）"""
        if self.detail_log_win and self.detail_log_win.winfo_exists():
            if error_title and self.detail_err_var is not None:
                self.detail_err_var.set("⚠ %s%s" % (error_title, ("：" + error_detail) if error_detail else ""))
                self.detail_log_win.title("运行异常 · 详细日志")
            self.detail_log_win.lift()
            self.detail_log_win.focus_force()
            return

        win = tk.Toplevel(self.root)
        win.withdraw()
        self.detail_log_win = win
        win.title("运行异常 · 详细日志" if error_title else "详细调试日志（最多保留最近 1000 条）")
        win.geometry("900x580")
        win.minsize(720, 420)
        win.configure(bg=THEME["bg"])
        win.transient(self.root)

        icon_base = getattr(sys, "_MEIPASS", ROOT)
        icon_path = os.path.join(icon_base, "icon.ico")
        if os.path.isfile(icon_path):
            try:
                win.iconbitmap(icon_path)
            except Exception:
                pass

        top = tk.Frame(win, bg=THEME["bg"], padx=16, pady=12)
        top.pack(fill="x")
        tk.Label(top, text="详细调试日志", font=FONT_CARD,
                 bg=THEME["bg"], fg=THEME["text"]).pack(side="left")

        filter_box = tk.Frame(top, bg=THEME["bg"])
        filter_box.pack(side="right")
        lvl_var = tk.StringVar(value="全部")
        lvl_cb = RoundedSelect(
            filter_box, textvariable=lvl_var, width=96, height=32,
            values=["全部", "系统", "网络", "异常"], font=FONT_SM, bg=THEME["bg"],
        )
        lvl_cb.pack(side="left", padx=(0, 8))

        kw_var = tk.StringVar(value="")
        kw_entry = DarkEntry(filter_box, textvariable=kw_var, width=18, font=FONT_SM, placeholder="搜索关键词…")
        kw_entry.pack(side="left")

        def _matches(msg, tag):
            lvl = lvl_var.get()
            if lvl == "系统" and not (tag == "sys" or "[系统]" in msg or "对局" in msg):
                return False
            elif lvl == "网络" and "[网络" not in msg:
                return False
            elif lvl == "异常" and not (tag in ("err", "warn", "god") or "异常" in msg or "失败" in msg):
                return False
            kw = kw_entry.get_value().strip().lower()
            if kw and kw not in msg.lower():
                return False
            return True

        self._detail_matches = _matches

        def _short_err(title, detail):
            d = " ".join(str(detail or "").split())
            if len(d) > 180:
                d = d[:180] + "…"
            return "⚠ %s%s" % (title, ("：" + d) if d else "")

        self.detail_err_var = tk.StringVar(
            value=_short_err(error_title, error_detail) if error_title else ""
        )
        if error_title:
            err_bar = tk.Frame(win, bg="#3B1219", highlightbackground=THEME["danger"],
                               highlightthickness=1, padx=12, pady=8)
            err_bar.pack(fill="x", padx=16, pady=(0, 8))
            tk.Label(err_bar, textvariable=self.detail_err_var, font=FONT_B,
                     bg="#3B1219", fg="#FCA5A5", anchor="w", justify="left", wraplength=830).pack(fill="x")

        def on_close():
            self.detail_text = None
            self.detail_err_var = None
            self.detail_log_win = None
            self._detail_matches = None
            self._hide_backdrop()
            win.destroy()

        bottom = tk.Frame(win, bg=THEME["bg"], padx=16, pady=12)
        bottom.pack(side="bottom", fill="x")

        toast_var = tk.StringVar(value="")
        toast_lbl = tk.Label(bottom, textvariable=toast_var, font=FONT_B,
                             bg=THEME["bg"], fg=THEME["success"])
        toast_lbl.pack(side="left")

        def _show_toast(msg_txt):
            toast_var.set(msg_txt)
            win.after(2200, lambda: toast_var.set("") if win.winfo_exists() else None)

        box_wrap = RoundedCard(win, bg=THEME["term_bg"], border=THEME["term_bg"], radius=8, padx=10, pady=10)
        box_wrap.pack(fill="both", expand=True, padx=16, pady=(0, 4))
        box_wrap.pack_propagate(False)
        box = box_wrap.body

        txt = tk.Text(
            box, wrap="word", width=1, height=1, font=FONT_MONO,
            bg=THEME["term_bg"], fg=THEME["term_fg"], insertbackground=THEME["term_fg"],
            insertwidth=0, spacing1=2, spacing3=2, relief="flat", bd=4, highlightthickness=0,
            selectbackground=THEME["term_sel_bg"], selectforeground="#FFFFFF",
        )
        sb = RoundedScrollbar(box, command=txt.yview, bg=THEME["term_bg"])
        txt.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y", padx=(4, 0))
        txt.pack(side="left", fill="both", expand=True)
        for tag, key in (
            ("god",  "term_err"),
            ("err",  "term_err"),
            ("win",  "term_win"),
            ("pick", "term_pick"),
            ("warn", "term_err"),
            ("sys",  "term_sys"),
            ("dim",  "term_dim"),
        ):
            txt.tag_config(tag, foreground=THEME[key])

        def _refill_detail(*_):
            if not txt.winfo_exists():
                return
            txt.configure(state="normal")
            try:
                txt.delete("1.0", "end")
                for line, tag in list(self.debug_logs):
                    if _matches(line, tag):
                        txt.insert("end", line + "\n", tag)
                txt.see("end")
            finally:
                txt.configure(state="disabled")

        _refill_detail()
        lvl_cb.bind("<<ComboboxSelected>>", _refill_detail)
        kw_var.trace_add("write", _refill_detail)
        self.detail_text = txt

        def _collect_log_text():
            parts = []
            err_msg = (self.detail_err_var.get() or "").strip() if self.detail_err_var else ""
            if err_msg:
                parts.append(err_msg)
                parts.append("-" * 60)
            parts.append(txt.get("1.0", "end-1c"))
            return "\n".join(parts)

        def copy_all():
            content = _collect_log_text()
            win.clipboard_clear()
            win.clipboard_append(content)
            _show_toast("✓ 已复制全部日志到剪贴板")

        def save_all():
            default_name = "magic_knight_%s.log" % datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
            path = filedialog.asksaveasfilename(
                parent=win,
                title="保存详细日志",
                defaultextension=".log",
                initialfile=default_name,
                filetypes=[("日志文件 (*.log)", "*.log"), ("文本文件 (*.txt)", "*.txt"), ("所有文件", "*.*")],
            )
            if not path:
                return
            try:
                with open(path, "w", encoding="utf-8") as f:
                    f.write(_collect_log_text() + "\n")
                _show_toast("✓ 日志已导出保存")
            except Exception as exc:
                messagebox.showerror("保存失败", "无法写入日志文件：%s" % exc, parent=win)

        def clear_and_toast():
            self._clear_detail_logs()
            _show_toast("✓ 详细日志已清空")

        RoundedButton(
            bottom, text="复制全部", width=104, height=34, radius=8, font=FONT_B,
            bg=THEME["primary"], hover_bg=THEME["primary_hov"], fg=THEME["primary_fg"],
            command=copy_all,
        ).pack(side="right")
        RoundedButton(
            bottom, text="导出日志", width=100, height=34, radius=8, font=FONT_SM,
            bg=THEME["btn_sec"], hover_bg=THEME["btn_sec_hov"], fg=THEME["text"],
            border=THEME["input_border"], command=save_all,
        ).pack(side="right", padx=(0, 8))
        RoundedButton(
            bottom, text="清空日志", width=96, height=34, radius=8, font=FONT_SM,
            bg=THEME["btn_sec"], hover_bg=THEME["btn_sec_hov"], fg=THEME["text_sub"],
            border=THEME["input_border"], command=clear_and_toast,
        ).pack(side="right", padx=(0, 8))
        RoundedButton(
            bottom, text="关闭", width=80, height=34, radius=8, font=FONT_SM,
            bg=THEME["btn_sec"], hover_bg=THEME["btn_sec_hov"], fg=THEME["text_sub"],
            border=THEME["input_border"], command=on_close,
        ).pack(side="right", padx=(0, 8))

        win.protocol("WM_DELETE_WINDOW", on_close)
        self._center_modal(win, fixed_w=900, fixed_h=580)

    def _show_error_log_popup(self, context, err):
        """记录带堆栈的异常详情并自动弹出详细日志窗口"""
        tb = traceback.format_exc().strip()
        ts_str = datetime.datetime.now().strftime("%H:%M:%S")
        full = "[%s] [异常] %s: %s" % (ts_str, context, err)
        if tb and tb != "NoneType: None":
            full += "\n" + tb
        self._log("[异常] %s：%s" % (context, err), "warn")
        self._log_debug(full, "warn")
        self.root.after(0, lambda: self._set_run_state("error", "运行异常"))
        self.root.after(0, lambda c=context, e=str(err): self.open_detail_log(error_title=c, error_detail=e))

    def _show_backdrop(self, modal_win=None):
        """在主窗口客户区覆盖半透明遮罩 rgba(15,23,42,0.35)，突出二级模态焦点"""
        try:
            self._hide_backdrop()
            self.root.update_idletasks()
            rx, ry = self.root.winfo_rootx(), self.root.winfo_rooty()
            rw, rh = self.root.winfo_width(), self.root.winfo_height()
            if rw < 50 or rh < 50:
                return
            bd = tk.Toplevel(self.root)
            bd.withdraw()
            bd.transient(self.root)
            bd.overrideredirect(True)
            bd.configure(bg="#0F172A")
            try:
                bd.attributes("-alpha", 0.35)
            except Exception:
                pass
            bd.geometry("%dx%d+%d+%d" % (rw, rh, rx, ry))
            if modal_win is not None:
                bd.bind("<Button-1>", lambda _: (modal_win.lift(), modal_win.focus_force()) if modal_win.winfo_exists() else None)
            bd.deiconify()
            bd.lift(self.root)
            self._backdrop_win = bd
        except Exception:
            self._backdrop_win = None

    def _hide_backdrop(self):
        bd = getattr(self, "_backdrop_win", None)
        if bd is not None:
            try:
                if bd.winfo_exists():
                    bd.destroy()
            except Exception:
                pass
            self._backdrop_win = None

    def _center_modal(self, win, fixed_w=None, fixed_h=None):
        """将弹窗居中显示在主窗口中央（先挂载半透明遮罩并隐藏定位，消除左上角闪烁）"""
        self._show_backdrop(modal_win=win)
        win.update_idletasks()
        w = fixed_w or win.winfo_reqwidth() or win.winfo_width()
        h = fixed_h or win.winfo_reqheight() or win.winfo_height()
        px = self.root.winfo_x() + max(20, (self.root.winfo_width() - w) // 2)
        py = self.root.winfo_y() + max(20, (self.root.winfo_height() - h) // 2)
        if fixed_w and fixed_h:
            win.geometry("%dx%d+%d+%d" % (w, h, px, py))
        else:
            win.geometry("+%d+%d" % (px, py))
        win.deiconify()
        if getattr(self, "_backdrop_win", None) and self._backdrop_win.winfo_exists():
            win.lift(self._backdrop_win)
        else:
            win.lift()
        win.focus_force()

    def _refresh_mode_badge(self, god_on=None):
        if not hasattr(self, "mode_badge") or not self.mode_badge.winfo_exists():
            return
        is_god = self.god if god_on is None else bool(god_on)
        if is_god:
            self.mode_badge.config(text="无敌: 开", bg=THEME["warn_soft"], fg=THEME["warn"])
        elif self.limit_dmg:
            self.mode_badge.config(text="限伤: 开", bg=THEME["success_soft"], fg=THEME["success"])
        else:
            self.mode_badge.config(text="无敌: 关", bg="#F1F5F9", fg=THEME["text_sub"])

    def _set_run_state(self, kind, label=None):
        """更新运行控制卡片状态徽章：idle(灰) / running(绿+呼吸) / resting(橙) / error(红)"""
        self._run_state_kind = kind
        if not hasattr(self, "run_badge_pill") or not self.run_badge_pill.winfo_exists():
            return
        palette = {
            "idle":    ("#F3F4F6", THEME["border"], THEME["text_sub"], "未运行"),
            "running": ("#ECFDF5", "#A7F3D0", "#059669", "运行中"),
            "resting": (THEME["warn_soft"], "#FDE68A", THEME["warn"], "休息中"),
            "error":   (THEME["danger_soft"], "#FECACA", THEME["danger"], "运行异常"),
        }
        bg, brd, fg, def_lbl = palette.get(kind, palette["idle"])
        self.run_badge_pill._bg = bg
        self.run_badge_pill._border = brd
        self.run_badge_pill.body.config(bg=bg)
        self.run_badge_dot.config(bg=bg, fg=THEME["success"] if kind == "running" else fg)
        self.run_badge_lbl.config(bg=bg, fg=fg, text=label or def_lbl)
        self.run_badge_pill.sync_size()
        self.run_badge_pill._redraw(self.run_badge_pill.winfo_reqwidth(), self.run_badge_pill.winfo_reqheight())
        if kind == "running" and not getattr(self, "_breathe_job", None):
            self._breathe_on = True
            self._breathe_job = self.root.after(550, self._tick_run_breathe)
        elif kind != "running" and getattr(self, "_breathe_job", None):
            try:
                self.root.after_cancel(self._breathe_job)
            except Exception:
                pass
            self._breathe_job = None

    def _tick_run_breathe(self):
        self._breathe_job = None
        if getattr(self, "_run_state_kind", "") != "running":
            return
        if hasattr(self, "run_badge_dot") and self.run_badge_dot.winfo_exists():
            self._breathe_on = not getattr(self, "_breathe_on", True)
            self.run_badge_dot.config(fg=THEME["success"] if self._breathe_on else "#A7F3D0")
            self._breathe_job = self.root.after(550, self._tick_run_breathe)

    def _pump(self):
        try:
            while True:
                line = LOG_Q.get_nowait()
                self._log_debug(line, self._classify_tag(line))
                m = re.search(r"=== 第 (\d+) 局 ===", line)
                if m:
                    tot_r = getattr(self, "_active_rounds_total", 0)
                    r_tag = ("第 %s/%d 局" % (m.group(1), tot_r)) if tot_r > 0 else ("第 %s 局" % m.group(1))
                    self.last_hud = "%s · 正在进行战斗" % r_tag
                m2 = re.search(r"局内 分钟=(\S+) 击杀=(\S+) (?:金币|骑士币)=(\S+).*血=(\S+) 无敌=(\S+)", line)
                if m2:
                    inv_on = (m2.group(5).lower() == "true")
                    self._refresh_mode_badge(god_on=inv_on)
                    self.last_hud = ("剩余 %s  |  击杀 %s  |  骑士币 %s  |  血量 %s"
                                     % (m2.group(1), m2.group(2), m2.group(3), m2.group(4)))
                m3 = re.search(r"距下一把还有 (\d+) 秒", line)
                if m3:
                    self.last_hud = "等待下一把 · 还有 %s 秒" % m3.group(1)
                else:
                    m3b = re.search(r"距下一把还有 (\S+) 分 (\S+) 秒", line)
                    if m3b:
                        self.last_hud = "等待下一把 · 还有 %s 分 %s 秒" % (m3b.group(1), m3b.group(2))
                if "随机间隔" in line and "本局等待" in line:
                    self.last_hud = line.split("] ")[-1].strip()
                if "立即开下一把" in line:
                    self.last_hud = "立即开下一把"
                if self.running and not self.rest_status_override:
                    self.status.set("运行中 · %s" % (self.last_hud or "启动中"))
                    self._refresh_mode_badge()
        except queue.Empty:
            pass
        try:
            while True:
                st_txt = STATUS_Q.get_nowait()
                self.rest_status_override = str(st_txt or "")
                if self.rest_status_override:
                    self._set_run_state("resting", "休息中")
                    self.status_dot.config(fg=THEME["warn"])
                    self.status.set(self.rest_status_override)
                elif self.running:
                    self._set_run_state("running", "运行中")
                    self.status_dot.config(fg=THEME["success"])
                    self.status.set("运行中 · %s" % (self.last_hud or "恢复中"))
                    self._refresh_mode_badge()
        except queue.Empty:
            pass
        try:
            while True:
                sline = SUMMARY_Q.get_nowait()
                self._log_summary(sline, self._classify_tag(sline))
        except queue.Empty:
            pass
        try:
            dirty = False
            while True:
                STATS_Q.get_nowait()
                dirty = True
        except queue.Empty:
            if dirty:
                self._refresh_stats_ui()

        # 呼吸动画 & 已运行时长实时更新
        if self.running and self._run_start_ts is not None:
            sec = max(0, int(time.time() - self._run_start_ts))
            hh, rem = divmod(sec, 3600)
            mm, ss = divmod(rem, 60)
            if hasattr(self, "elapsed_var"):
                self.elapsed_var.set("%02d:%02d:%02d" % (hh, mm, ss))
            if self._run_state_kind == "running" and hasattr(self, "run_badge_dot") and self.run_badge_dot.winfo_exists():
                self._breath_phase = (self._breath_phase + 1) % 8
                dot_c = THEME["success"] if self._breath_phase < 4 else "#6EE7B7"
                self.run_badge_dot.config(fg=dot_c)
        self.root.after(150, self._pump)

    # ---------- 今日统计与对局明细 ----------
    @staticmethod
    def _fmt_dur(sec):
        s = max(0, int(sec or 0))
        m, ss = divmod(s, 60)
        return ("%d分%02d秒" % (m, ss)) if m > 0 else ("%d秒" % ss)

    def _set_battle_pill_hover(self, on):
        if not hasattr(self, "battle_cnt_pill") or not self.battle_cnt_pill.winfo_exists():
            return
        bgc = "#D1E9FF" if on else THEME["primary_soft"]
        self.battle_cnt_pill._bg = bgc
        self.battle_cnt_pill.body.config(bg=bgc)
        self.battle_cnt_btn.config(bg=bgc)
        self.battle_cnt_pill._redraw(
            self.battle_cnt_pill.winfo_reqwidth(),
            self.battle_cnt_pill.winfo_reqheight(),
        )

    @staticmethod
    def _fmt_num(v):
        f = round(float(v or 0), 2)
        return ("%d" % int(f)) if f.is_integer() else ("%g" % f)

    def _refresh_stats_ui(self):
        st = botmod.get_current_account_stats()
        cnt = int(st.get("battle_count") or 0)
        if hasattr(self, "battle_cnt_btn") and self.battle_cnt_btn.winfo_exists():
            self.battle_cnt_btn.config(text="今日对局  %d 场  ▸" % cnt)
            if hasattr(self, "battle_cnt_pill") and self.battle_cnt_pill.winfo_exists():
                self.battle_cnt_pill.sync_size()

        if hasattr(self, "rewards_flow") and self.rewards_flow.winfo_exists():
            for ch in self.rewards_flow.winfo_children():
                ch.destroy()
            tot_dict = st.get("rewards_total") or {}
            core_order = ("英雄碎片", "装备宝箱", "骑士币", "陪伴印章")
            items = [(k, tot_dict[k]) for k in core_order if float(tot_dict.get(k) or 0) > 0]
            extra_items = [(k, v) for k, v in tot_dict.items() if k not in core_order and float(v or 0) > 0]
            if not items and not extra_items:
                tk.Label(self.rewards_flow, text="今日暂无核心收益", font=FONT_SM,
                         bg=THEME["card"], fg=THEME["text_dim"]).pack(side="right")
            else:
                cur_row = tk.Frame(self.rewards_flow, bg=THEME["card"])
                cur_row.pack(anchor="e")
                base_map = self._session_rewards_base or {}
                for k, v in items:
                    v_num = round(float(v or 0), 2)
                    v_str = self._fmt_num(v_num)
                    delta = round(v_num - float(base_map.get(k) or 0), 2) if self._session_rewards_base is not None else 0
                    pill_bg, pill_border = "#F8FAFC", THEME["border"]
                    val_fg = THEME["primary"] if k == "英雄碎片" else (THEME["success"] if k == "装备宝箱" else THEME["text"])
                    cell = RoundedPill(cur_row, bg=pill_bg, border=pill_border, radius=8, padx=10, pady=5)
                    tk.Label(cell.body, text=k, font=("Microsoft YaHei UI", 9),
                             bg=pill_bg, fg=THEME["text_sub"]).pack(side="left", padx=(0, 6))
                    tk.Label(cell.body, text=v_str, font=("Consolas", 11, "bold"),
                             bg=pill_bg, fg=val_fg).pack(side="left")
                    if delta > 0:
                        tk.Label(cell.body, text="+%s" % self._fmt_num(delta), font=("Consolas", 9, "bold"),
                                 bg=THEME["success_soft"], fg=THEME["success"], padx=4, pady=0).pack(side="left", padx=(6, 0))
                    cell.sync_size()
                    cell.pack(side="left", padx=(8, 0))
                if extra_items:
                    ex_pill = RoundedPill(cur_row, bg="#F8FAFC", border=THEME["border"], radius=8, padx=10, pady=5)
                    ex_lbl = tk.Label(ex_pill.body, text="+其他 %d 项 ▸" % len(extra_items),
                                      font=("Microsoft YaHei UI", 9), bg="#F8FAFC", fg=THEME["primary"], cursor="hand2")
                    ex_lbl.pack()
                    ex_pill.sync_size()
                    ex_pill.pack(side="left", padx=(8, 0))
                    for _ew in (ex_pill, ex_pill.body, ex_lbl):
                        _ew.bind("<Button-1>", lambda _: self.open_battle_history())

        if self.hist_win and self.hist_win.winfo_exists():
            cur_d = getattr(self, "hist_date_var", None)
            if cur_d is None or cur_d.get() == botmod._today_str():
                self._refresh_hist_modal_content(st)
        self._refresh_login_badge(log_msg=False)

    _HIST_COL_SPEC = ((0, 50, "center"), (1, 84, "center"), (2, 86, "center"), (3, 156, "w"))

    @classmethod
    def _apply_hist_grid_cols(cls, frame):
        for ci, mw, _ in cls._HIST_COL_SPEC:
            frame.columnconfigure(ci, minsize=mw, uniform="hist_col_%d" % ci)
        frame.columnconfigure(4, weight=1)

    def _populate_history_tree(self, st):
        body = self.hist_tree
        for ch in body.winfo_children():
            ch.destroy()
        battles = st.get("battles") or []
        total = len(battles)
        if not battles:
            empty_msg = "今日暂无对局记录" if st.get("is_today", True) else "该日暂无对局记录"
            tk.Label(body, text=empty_msg, font=FONT,
                     bg=THEME["card"], fg=THEME["text_dim"], pady=40).pack(fill="x")
            return
        # 按时间倒序排列，无竖线斑马纹 + 细横线，本局奖励自动换行圆角徽章
        for rev_i, b in enumerate(reversed(battles)):
            seq = total - rev_i
            start_t = b.get("start_time") or "-"
            dur_t = self._fmt_dur(b.get("duration_sec"))
            cfg_t = b.get("config") or "默认配置"
            row_bg = THEME["card"] if rev_i % 2 == 0 else "#F8FAFC"

            row = tk.Frame(body, bg=row_bg, padx=10, pady=8)
            row.pack(fill="x")
            self._apply_hist_grid_cols(row)

            tk.Label(row, text=str(seq), font=("Consolas", 10, "bold"), bg=row_bg, fg=THEME["text_sub"], anchor="center").grid(row=0, column=0, sticky="ew")
            tk.Label(row, text=start_t, font=("Consolas", 10), bg=row_bg, fg=THEME["text"], anchor="center").grid(row=0, column=1, sticky="ew")
            tk.Label(row, text=dur_t, font=("Consolas", 10), bg=row_bg, fg=THEME["text"], anchor="center").grid(row=0, column=2, sticky="ew")
            tk.Label(row, text=cfg_t, font=FONT_SM, bg=row_bg, fg=THEME["text_sub"], anchor="w", wraplength=146, justify="left").grid(row=0, column=3, sticky="ew", padx=(0, 8))

            rew_wrap = tk.Frame(row, bg=row_bg)
            rew_wrap.grid(row=0, column=4, sticky="nsew")
            rew_dict = b.get("rewards") or {}
            rew_items = [(rk, rv) for rk, rv in rew_dict.items() if float(rv or 0) > 0]
            if not rew_items:
                tk.Label(rew_wrap, text="无掉落", font=FONT_SM, bg=row_bg, fg=THEME["text_dim"]).pack(anchor="w")
            else:
                # 按实际像素宽度自动换行排布紧凑圆角微徽章，防止右侧文字被截断
                pill_fnt = tkfont.Font(family="Microsoft YaHei UI", size=8)
                win_w = self.hist_win.winfo_width() if (self.hist_win and self.hist_win.winfo_exists()) else 820
                rew_avail_w = max(260, (win_w if win_w > 400 else 820) - 430)
                cur_line = tk.Frame(rew_wrap, bg=row_bg)
                cur_line.pack(fill="x", anchor="w")
                line_w = 0
                for rk, rv in rew_items:
                    txt = "%s ×%s" % (rk, self._fmt_num(rv))
                    est_w = pill_fnt.measure(txt) + 22
                    if line_w > 0 and line_w + est_w > rew_avail_w:
                        cur_line = tk.Frame(rew_wrap, bg=row_bg)
                        cur_line.pack(fill="x", anchor="w", pady=(4, 0))
                        line_w = 0
                    line_w += est_w
                    is_hi = rk in ("英雄碎片", "装备宝箱")
                    if rk == "英雄碎片":
                        tbg, tborder, tfg = THEME["primary_soft"], "#BFDBFE", THEME["primary"]
                    elif rk == "装备宝箱":
                        tbg, tborder, tfg = THEME["success_soft"], "#A7F3D0", THEME["success"]
                    else:
                        tbg, tborder, tfg = "#F8FAFC", THEME["border"], THEME["text"]
                    pill = RoundedPill(cur_line, bg=tbg, border=tborder, radius=5, padx=7, pady=2)
                    tk.Label(pill.body, text=txt, font=("Microsoft YaHei UI", 8, "bold" if is_hi else "normal"),
                             bg=tbg, fg=tfg).pack()
                    pill.sync_size()
                    pill.pack(side="left", padx=(0, 5))

            tk.Frame(body, bg=THEME["border"], height=1).pack(fill="x")

    def open_battle_history(self):
        """打开今日对局明细弹窗（现代无竖线斑马纹表格 + 圆角奖励徽章自动换行）"""
        if self.hist_win and self.hist_win.winfo_exists():
            self.hist_win.lift()
            self.hist_win.focus_force()
            self._refresh_stats_ui()
            return

        st = botmod.get_current_account_stats()
        win = tk.Toplevel(self.root)
        win.withdraw()
        self.hist_win = win
        win.title("今日对局明细")
        win.geometry("820x480")
        win.minsize(700, 360)
        win.configure(bg=THEME["bg"])
        win.transient(self.root)

        icon_base = getattr(sys, "_MEIPASS", ROOT)
        icon_path = os.path.join(icon_base, "icon.ico")
        if os.path.isfile(icon_path):
            try:
                win.iconbitmap(icon_path)
            except Exception:
                pass

        def on_close_hist():
            self.hist_tree = None
            self.hist_win = None
            self.hist_summary_lbl = None
            self.hist_avg_lbl = None
            self.hist_tot_wrap = None
            self._hide_backdrop()
            win.destroy()

        bottom = tk.Frame(win, bg=THEME["bg"], padx=16, pady=10)
        bottom.pack(side="bottom", fill="x")
        RoundedButton(
            bottom, text="关闭", width=96, height=34, radius=8, font=FONT_B,
            bg=THEME["primary"], hover_bg=THEME["primary_hov"], fg=THEME["primary_fg"],
            command=on_close_hist,
        ).pack(side="right")

        wrap = tk.Frame(win, bg=THEME["bg"], padx=16, pady=12)
        wrap.pack(fill="both", expand=True)

        head_card = RoundedCard(wrap, bg=THEME["card"], border=THEME["border"], radius=10, padx=14, pady=10)
        head_card.pack(fill="x", pady=(0, 10))

        head_top = tk.Frame(head_card.body, bg=THEME["card"])
        head_top.pack(fill="x", anchor="w")
        self.hist_summary_lbl = tk.Label(head_top, text="", font=FONT_B, bg=THEME["card"], fg=THEME["text"])
        self.hist_summary_lbl.pack(side="left")
        self.hist_avg_lbl = tk.Label(head_top, text="", font=FONT_SM, bg=THEME["card"], fg=THEME["text_sub"])
        self.hist_avg_lbl.pack(side="left", pady=(1, 0))

        avail_dates = botmod.get_available_stats_dates()
        self.hist_date_var = tk.StringVar(value=avail_dates[0] if avail_dates else botmod._today_str())
        date_sel = RoundedSelect(
            head_top, textvariable=self.hist_date_var, width=124, height=28,
            values=avail_dates, font=FONT_SM, bg=THEME["card"],
        )
        date_sel.pack(side="right")
        date_sel.bind("<<ComboboxSelected>>", lambda _=None: self._on_hist_date_change())
        tk.Label(head_top, text="日期", font=FONT_SM, bg=THEME["card"], fg=THEME["text_sub"]).pack(side="right", padx=(0, 6))

        src_row = tk.Frame(head_card.body, bg=THEME["card"])
        src_row.pack(fill="x", pady=(8, 0))
        tk.Label(src_row, text="收益来源", font=FONT_SM, bg=THEME["card"], fg=THEME["text_sub"]).pack(side="left", padx=(0, 8))
        self.hist_source_var = tk.StringVar(value="全部来源")
        SegmentedControl(
            src_row, textvariable=self.hist_source_var, width=312, height=28,
            values=["全部来源", "对局结算", "每日任务", "成就奖励"],
            font=FONT_SM, bg=THEME["card"],
            command=lambda: self._refresh_hist_modal_content(self._get_selected_hist_stats()),
        ).pack(side="left")

        self.hist_tot_wrap = tk.Frame(head_card.body, bg=THEME["card"])
        self.hist_tot_wrap.pack(fill="x", pady=(8, 0))

        tbl_card = RoundedCard(wrap, bg=THEME["card"], border=THEME["border"], radius=10, padx=1, pady=1)
        tbl_card.pack(fill="both", expand=True)
        box = tbl_card.body

        # 浅灰表头 #F8FAFC（与数据行完全一致的列宽定义，右留滚动条宽度对齐）
        hdr = tk.Frame(box, bg="#F8FAFC", padx=10, pady=8)
        hdr.pack(fill="x", padx=(0, 14))
        self._apply_hist_grid_cols(hdr)
        for ci, ctext, canc in ((0, "序号", "center"), (1, "开始时间", "center"), (2, "对局时长", "center"), (3, "使用配置", "w")):
            px = (0, 8) if ci == 3 else 0
            tk.Label(hdr, text=ctext, font=FONT_B, bg="#F8FAFC", fg=THEME["text_sub"], anchor=canc).grid(row=0, column=ci, sticky="ew", padx=px)
        tk.Label(hdr, text="本局奖励", font=FONT_B, bg="#F8FAFC", fg=THEME["text_sub"], anchor="w").grid(row=0, column=4, sticky="ew")
        tk.Frame(box, bg=THEME["border"], height=1).pack(fill="x")

        scroll_area = tk.Frame(box, bg=THEME["card"])
        scroll_area.pack(fill="both", expand=True)
        cnv = tk.Canvas(scroll_area, bg=THEME["card"], highlightthickness=0, bd=0)
        sb = RoundedScrollbar(scroll_area, command=cnv.yview, bg=THEME["card"])
        cnv.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y", padx=(2, 4))
        cnv.pack(side="left", fill="both", expand=True)

        rows_holder = tk.Frame(cnv, bg=THEME["card"])
        holder_id = cnv.create_window((0, 0), window=rows_holder, anchor="nw")
        rows_holder.bind("<Configure>", lambda _: cnv.configure(scrollregion=cnv.bbox("all")))
        cnv.bind("<Configure>", lambda e: cnv.itemconfigure(holder_id, width=e.width))
        cnv.bind("<MouseWheel>", lambda e: cnv.yview_scroll(int(-1 * (e.delta / 120)), "units"))

        self.hist_tree = rows_holder
        self._refresh_hist_modal_content(st)

        win.protocol("WM_DELETE_WINDOW", on_close_hist)
        self._center_modal(win, fixed_w=820, fixed_h=500)

    def _get_selected_hist_stats(self):
        d_str = self.hist_date_var.get() if hasattr(self, "hist_date_var") else botmod._today_str()
        return botmod.get_account_stats_by_date(d_str)

    def _on_hist_date_change(self):
        st = self._get_selected_hist_stats()
        self._refresh_hist_modal_content(st)

    def _refresh_hist_modal_content(self, st=None):
        if not self.hist_win or not self.hist_win.winfo_exists():
            return
        if st is None:
            st = self._get_selected_hist_stats()
        uid = st.get("uid") or "default"
        nn = st.get("nn") or uid
        battles_list = st.get("battles") or []
        durs = [float(b.get("duration_sec") or 0) for b in battles_list if (b.get("duration_sec") or 0) > 0]
        if getattr(self, "hist_summary_lbl", None) and self.hist_summary_lbl.winfo_exists():
            self.hist_summary_lbl.config(
                text="账号：%s  ·  日期：%s  ·  共 %d 场" % (nn, st.get("date"), st.get("battle_count", 0))
            )
        if getattr(self, "hist_avg_lbl", None) and self.hist_avg_lbl.winfo_exists():
            self.hist_avg_lbl.config(text=("  ·  场均 %s" % self._fmt_dur(sum(durs) / len(durs))) if durs else "")

        if getattr(self, "hist_tot_wrap", None) and self.hist_tot_wrap.winfo_exists():
            for ch in self.hist_tot_wrap.winfo_children():
                ch.destroy()
            src_label = self.hist_source_var.get() if hasattr(self, "hist_source_var") else "全部来源"
            rbs = st.get("rewards_by_source") or {}
            src_map = {
                "全部来源": st.get("rewards_total") or {},
                "对局结算": rbs.get("battle") or {},
                "每日任务": rbs.get("daily_task") or {},
                "成就奖励": rbs.get("achievement") or {},
            }
            tot_dict = src_map.get(src_label, st.get("rewards_total") or {})
            tot_items = [(k, v) for k, v in tot_dict.items() if float(v or 0) > 0]
            priority_order = ("英雄碎片", "装备宝箱", "骑士币", "陪伴印章", "鱼丸")
            tot_items.sort(key=lambda kv: priority_order.index(kv[0]) if kv[0] in priority_order else 99)
            if not tot_items:
                tk.Label(self.hist_tot_wrap, text="%s暂无奖励记录" % src_label, font=FONT_SM,
                         bg=THEME["card"], fg=THEME["text_dim"]).pack(anchor="w")
            else:
                sum_fnt = tkfont.Font(family="Microsoft YaHei UI", size=8)
                sum_line = tk.Frame(self.hist_tot_wrap, bg=THEME["card"])
                sum_line.pack(fill="x", anchor="w")
                sum_w = 0
                for rk, rv in tot_items:
                    txt = "%s ×%s" % (rk, self._fmt_num(rv))
                    est_w = sum_fnt.measure(txt) + 28
                    if sum_w > 0 and sum_w + est_w > 740:
                        sum_line = tk.Frame(self.hist_tot_wrap, bg=THEME["card"])
                        sum_line.pack(fill="x", anchor="w", pady=(4, 0))
                        sum_w = 0
                    sum_w += est_w
                    is_hi = rk in ("英雄碎片", "装备宝箱")
                    if rk == "英雄碎片":
                        tbg, tborder, tfg = THEME["primary_soft"], "#BFDBFE", THEME["primary"]
                    elif rk == "装备宝箱":
                        tbg, tborder, tfg = THEME["success_soft"], "#A7F3D0", THEME["success"]
                    else:
                        tbg, tborder, tfg = "#F8FAFC", THEME["border"], THEME["text"]
                    pill = RoundedPill(sum_line, bg=tbg, border=tborder, radius=5, padx=10, pady=3)
                    tk.Label(pill.body, text=txt, font=("Microsoft YaHei UI", 8, "bold" if is_hi else "normal"),
                             bg=tbg, fg=tfg).pack()
                    pill.sync_size()
                    pill.pack(side="left", padx=(0, 6))

        if self.hist_tree and self.hist_tree.winfo_exists():
            self._populate_history_tree(st)

    # ---------- 控制与进阶设置 ----------
    def _refresh_adv_summary(self):
        mode_txt = self.MODE_LABELS.get(self.combat_mode, "限伤")
        strat_txt = self.STRATEGY_LABELS.get(self.skill_strategy, "默认策略")
        rid_txt = (self.rid.get() or "").strip() or str(botmod.DEFAULT_RID)
        parts = [mode_txt, strat_txt]
        if self.hero_strategy == "achievement_priority":
            parts.append("英雄成就优先")
        parts.append("房间 %s" % rid_txt)
        self.adv_summary.set(" · ".join(parts))
        if hasattr(self, "_summary_pills") and len(self._summary_pills) == 3:
            pill_texts = [mode_txt, strat_txt, "房间 %s" % rid_txt]
            for pc, txt in zip(self._summary_pills, pill_texts):
                if pc.winfo_exists():
                    pc._pill_text = txt
                    pc._redraw_pill()
        if hasattr(self, "auto_claim_hint_var"):
            d_on = bool(self.auto_claim_daily)
            a_on = bool(self.auto_claim_ach)
            if d_on and a_on:
                claim_txt = "任务 + 成就"
            elif d_on:
                claim_txt = "仅任务"
            elif a_on:
                claim_txt = "仅成就"
            else:
                claim_txt = "已关闭"
            self.auto_claim_hint_var.set("房间 %s · 自动领奖：%s（点击前往进阶设置）" % (rid_txt, claim_txt))

    def open_advanced_settings(self):
        """打开进阶设置窗口（紧凑双列布局，高度控制在主窗口 65% 以内）"""
        if self.adv_win and self.adv_win.winfo_exists():
            self.adv_win.lift()
            self.adv_win.focus_force()
            return

        win = tk.Toplevel(self.root)
        win.withdraw()
        self.adv_win = win
        win.title("进阶设置")
        win.configure(bg=THEME["bg"])
        win.resizable(False, False)
        win.transient(self.root)

        icon_base = getattr(sys, "_MEIPASS", ROOT)
        icon_path = os.path.join(icon_base, "icon.ico")
        if os.path.isfile(icon_path):
            try:
                win.iconbitmap(icon_path)
            except Exception:
                pass

        card_wrap = RoundedCard(win, bg=THEME["card"], border=THEME["border"],
                                radius=8, padx=18, pady=12)
        card_wrap.pack(fill="both", expand=True, padx=12, pady=10)
        card = card_wrap.body

        # 分组 1：基础与策略（紧凑 2×2 双列网格：直播间号 | 战斗模式 / 技能策略 | 英雄策略）
        tk.Label(card, text="基础与策略", font=FONT_B, bg=THEME["card"], fg=THEME["primary"]).grid(
            row=0, column=0, columnspan=4, sticky="w", pady=(0, 4))

        rid_lbl_row = tk.Frame(card, bg=THEME["card"])
        rid_lbl_row.grid(row=1, column=0, sticky="w", pady=4)
        tk.Label(rid_lbl_row, text="直播间号", font=FONT, bg=THEME["card"], fg=THEME["text_sub"]).pack(side="left")
        HelpTooltipIcon(
            rid_lbl_row,
            "• 留空默认使用房间号 84452；填入自定义纯数字房间号并点击「保存设置」后持久化记忆。\n"
            "• 点击「开始挂机」前会自动核验房间有效性。",
            size=16,
        ).pack(side="left", padx=(4, 0))

        self.rid = tk.StringVar(value="")
        self.rid_entry = DarkEntry(
            card, textvariable=self.rid, width=16,
            placeholder="默认 84452", digits_only=True, px_width=142,
        )
        self.rid_entry.grid(row=1, column=1, sticky="w", padx=(10, 18), pady=4)
        if self.rid_saved:
            self.rid_entry.set_value(self.rid_saved)

        mode_lbl_row = tk.Frame(card, bg=THEME["card"])
        mode_lbl_row.grid(row=1, column=2, sticky="w", pady=4)
        tk.Label(mode_lbl_row, text="战斗模式", font=FONT, bg=THEME["card"], fg=THEME["text_sub"]).pack(side="left")
        HelpTooltipIcon(
            mode_lbl_row,
            "• 限伤（推荐）：每次受伤仅扣 5%~10% 血量，血量低于 20% 立刻回满。\n"
            "• 无敌：开启全免疫无敌模式，适合高难挂机。",
            size=16,
        ).pack(side="left", padx=(4, 0))

        adv_mode_var = tk.StringVar(value=self.MODE_LABELS.get(self.combat_mode, "限伤"))
        SegmentedControl(
            card, textvariable=adv_mode_var, width=148, height=34,
            values=list(self.MODE_LABELS.values()), font=FONT_B, bg=THEME["card"],
        ).grid(row=1, column=3, sticky="w", padx=(10, 0), pady=4)

        strat_lbl_row = tk.Frame(card, bg=THEME["card"])
        strat_lbl_row.grid(row=2, column=0, sticky="w", pady=4)
        tk.Label(strat_lbl_row, text="技能策略", font=FONT, bg=THEME["card"], fg=THEME["text_sub"]).pack(side="left")
        HelpTooltipIcon(
            strat_lbl_row,
            "• 默认策略：按常规强度评分自动选择技能。\n"
            "• 成就优先：优先补齐周成就尚未完成的技能。",
            size=16,
        ).pack(side="left", padx=(4, 0))

        adv_strat_var = tk.StringVar(value=self.STRATEGY_LABELS.get(self.skill_strategy, "默认策略"))
        RoundedSelect(card, textvariable=adv_strat_var, width=142, height=34,
                      values=list(self.STRATEGY_LABELS.values()), font=FONT, bg=THEME["card"]).grid(
            row=2, column=1, sticky="w", padx=(10, 18), pady=4)

        hero_lbl_row = tk.Frame(card, bg=THEME["card"])
        hero_lbl_row.grid(row=2, column=2, sticky="w", pady=4)
        tk.Label(hero_lbl_row, text="英雄策略", font=FONT, bg=THEME["card"], fg=THEME["text_sub"]).pack(side="left")
        HelpTooltipIcon(
            hero_lbl_row,
            "• 默认（不切换）：保持当前出战英雄不变。\n"
            "• 成就优先：开局前静默切换至本周成就尚未完成（未满 30 次）的已解锁英雄。",
            size=16,
        ).pack(side="left", padx=(4, 0))

        adv_hero_var = tk.StringVar(value=self.HERO_STRATEGY_LABELS[self.hero_strategy])
        RoundedSelect(card, textvariable=adv_hero_var, width=148, height=34,
                      values=list(self.HERO_STRATEGY_LABELS.values()), font=FONT, bg=THEME["card"]).grid(
            row=2, column=3, sticky="w", padx=(10, 0), pady=4)

        # 分组 2：节奏与防检测（3 行紧凑排列，输入框宽 68px）
        tk.Frame(card, bg=THEME["border"], height=1).grid(row=3, column=0, columnspan=4, sticky="ew", pady=(6, 4))
        tk.Label(card, text="节奏与防检测", font=FONT_B, bg=THEME["card"], fg=THEME["primary"]).grid(
            row=4, column=0, columnspan=4, sticky="w", pady=(0, 4))

        gap_min_var = tk.StringVar(value=self.gap_min_val)
        gap_max_var = tk.StringVar(value=self.gap_max_val)
        play_min_var = tk.StringVar(value=self.play_min_val)
        play_max_var = tk.StringVar(value=self.play_max_val)
        rest_min_var = tk.StringVar(value=self.rest_min_val)
        rest_max_var = tk.StringVar(value=self.rest_max_val)

        r = 5
        for lbl_txt, v_lo, v_hi, hint_txt in (
            ("对局间隔", gap_min_var, gap_max_var, "分钟（默认 1~3，0=不等待）"),
            ("连续对局时长", play_min_var, play_max_var, "分钟（默认 40~60，0=不休息）"),
            ("休息时长", rest_min_var, rest_max_var, "分钟（默认 5~20，0=不休息）"),
        ):
            tk.Label(card, text=lbl_txt, font=FONT, bg=THEME["card"], fg=THEME["text_sub"]).grid(
                row=r, column=0, sticky="w", pady=4)
            rng_row = tk.Frame(card, bg=THEME["card"])
            rng_row.grid(row=r, column=1, columnspan=3, sticky="ew", padx=(10, 0), pady=4)
            DarkEntry(rng_row, textvariable=v_lo, width=6, px_width=68).pack(side="left")
            tk.Label(rng_row, text="~", font=FONT, bg=THEME["card"], fg=THEME["text_sub"]).pack(side="left", padx=6)
            DarkEntry(rng_row, textvariable=v_hi, width=6, px_width=68).pack(side="left")
            tk.Label(rng_row, text=hint_txt, font=FONT_SM,
                     bg=THEME["card"], fg=THEME["text_dim"]).pack(side="right", padx=(12, 0))
            r += 1

        # 分组 3：自动化与快捷操作（复选框左右并排一行）
        tk.Frame(card, bg=THEME["border"], height=1).grid(row=r, column=0, columnspan=4, sticky="ew", pady=(6, 4))
        r += 1
        tk.Label(card, text="自动化与快捷操作", font=FONT_B, bg=THEME["card"], fg=THEME["primary"]).grid(
            row=r, column=0, columnspan=4, sticky="w", pady=(0, 4))
        r += 1

        adv_daily_var = tk.BooleanVar(value=bool(self.auto_claim_var.get()))
        adv_ach_var = tk.BooleanVar(value=bool(self.auto_claim_ach_var.get()))
        chk_pair = tk.Frame(card, bg=THEME["card"])
        chk_pair.grid(row=r, column=0, columnspan=4, sticky="w", pady=(0, 6))
        RoundedCheckbutton(
            chk_pair, text="自动领取任务奖励", variable=adv_daily_var, font=FONT, bg=THEME["card"],
        ).pack(side="left", padx=(0, 24))
        RoundedCheckbutton(
            chk_pair, text="自动领取成就奖励", variable=adv_ach_var, font=FONT, bg=THEME["card"],
        ).pack(side="left", padx=(0, 6))
        HelpTooltipIcon(
            chk_pair,
            "勾选后将在每次挂机首局开始前与每局结束后静默检测并自动领取对应奖励。",
        ).pack(side="left")
        r += 1

        adv_claim_row = tk.Frame(card, bg=THEME["card"])
        adv_claim_row.grid(row=r, column=0, columnspan=4, sticky="w", pady=(2, 2))
        self.claim_btn = RoundedButton(
            adv_claim_row,
            text="领取中..." if self.claiming else "🎁 一键领取任务奖励",
            width=168, height=34, radius=8, font=FONT_SM,
            bg=THEME["btn_sec"], hover_bg=THEME["btn_sec_hov"], fg=THEME["primary"],
            border=THEME["primary"],
            state="disabled" if self.claiming else "normal",
            command=self.manual_claim_daily,
        )
        self.claim_btn.pack(side="left", padx=(0, 10))

        self.claim_ach_btn = RoundedButton(
            adv_claim_row,
            text="领取中..." if self.claiming_ach else "🏆 一键领取成就奖励",
            width=168, height=34, radius=8, font=FONT_SM,
            bg=THEME["btn_sec"], hover_bg=THEME["btn_sec_hov"], fg=THEME["primary"],
            border=THEME["primary"],
            state="disabled" if self.claiming_ach else "normal",
            command=self.manual_claim_ach,
        )
        self.claim_ach_btn.pack(side="left")
        r += 1

        def _parse_range(v_min, v_max, name):
            try:
                lo_f = float((v_min.get() or "0").strip() or 0)
                hi_f = float((v_max.get() or "0").strip() or 0)
            except ValueError:
                messagebox.showwarning("输入错误", "%s必须是数字" % name, parent=win)
                return None
            if lo_f < 0 or hi_f < 0:
                messagebox.showwarning("输入错误", "%s不能小于 0" % name, parent=win)
                return None
            if lo_f > hi_f:
                messagebox.showwarning("输入错误", "%s最小值不能大于最大值" % name, parent=win)
                return None
            return ("%g" % lo_f), ("%g" % hi_f), lo_f, hi_f

        def _close_win():
            self.rid_entry = None
            self.claim_btn = None
            self.claim_ach_btn = None
            self._hide_backdrop()
            win.destroy()
            self.adv_win = None

        def save_and_close():
            raw_rid = self.rid_entry.get_value()
            if raw_rid and (not raw_rid.isdigit() or int(raw_rid) <= 0):
                messagebox.showwarning("输入错误", "房间号必须是合法的纯数字", parent=win)
                return
            g_res = _parse_range(gap_min_var, gap_max_var, "对局间隔（分钟）")
            if g_res is None:
                return
            p_res = _parse_range(play_min_var, play_max_var, "连续对局时长（分钟）")
            if p_res is None:
                return
            r_res = _parse_range(rest_min_var, rest_max_var, "休息时长（分钟）")
            if r_res is None:
                return

            self.rid_saved = raw_rid
            botmod.save_rid(raw_rid)
            if adv_mode_var.get() != self.mode_var.get():
                self.mode_var.set(adv_mode_var.get())
                self.on_combat_mode_change()
            if adv_strat_var.get() != self.strategy_var.get():
                self.strategy_var.set(adv_strat_var.get())
                self.on_strategy_change()
            if adv_hero_var.get() != self.hero_strategy_var.get():
                self.hero_strategy_var.set(adv_hero_var.get())
                self.on_hero_strategy_change()
            self.auto_claim_var.set(bool(adv_daily_var.get()))
            self.on_auto_claim_toggle()
            self.auto_claim_ach_var.set(bool(adv_ach_var.get()))
            self.on_auto_claim_ach_toggle()

            self.gap_min_val, self.gap_max_val = g_res[0], g_res[1]
            self.play_min_val, self.play_max_val = p_res[0], p_res[1]
            self.rest_min_val, self.rest_max_val = r_res[0], r_res[1]
            botmod.save_gap(self.gap_min_val, self.gap_max_val)
            botmod.save_play_duration(self.play_min_val, self.play_max_val)
            botmod.save_rest_duration(self.rest_min_val, self.rest_max_val)
            if self.bot:
                self.bot.gap_min, self.bot.gap_max = g_res[2], g_res[3]
                self.bot.play_min, self.bot.play_max = p_res[2], p_res[3]
                self.bot.rest_min, self.bot.rest_max = r_res[2], r_res[3]
            self._refresh_adv_summary()
            _close_win()

        def reset_defaults():
            self.rid_entry.set_value("")
            adv_mode_var.set(self.MODE_LABELS.get(botmod.DEFAULT_COMBAT_MODE, "限伤"))
            adv_strat_var.set(self.STRATEGY_LABELS.get(botmod.DEFAULT_SKILL_STRATEGY, "默认策略"))
            adv_hero_var.set(self.HERO_STRATEGY_LABELS[botmod.DEFAULT_HERO_STRATEGY])
            adv_daily_var.set(botmod.DEFAULT_AUTO_CLAIM_DAILY)
            adv_ach_var.set(botmod.DEFAULT_AUTO_CLAIM_ACH)
            gap_min_var.set(str(int(botmod.DEFAULT_GAP_MIN)))
            gap_max_var.set(str(int(botmod.DEFAULT_GAP_MAX)))
            play_min_var.set(str(int(botmod.DEFAULT_PLAY_MIN)))
            play_max_var.set(str(int(botmod.DEFAULT_PLAY_MAX)))
            rest_min_var.set(str(int(botmod.DEFAULT_REST_MIN)))
            rest_max_var.set(str(int(botmod.DEFAULT_REST_MAX)))

        tk.Frame(card, bg=THEME["border"], height=1).grid(row=r, column=0, columnspan=4, sticky="ew", pady=(8, 8))
        r += 1
        btn_bar = tk.Frame(card, bg=THEME["card"])
        btn_bar.grid(row=r, column=0, columnspan=4, sticky="ew")
        RoundedButton(
            btn_bar, text="恢复默认", width=92, height=34, radius=8, font=FONT_SM,
            bg=THEME["btn_sec"], hover_bg=THEME["btn_sec_hov"], fg=THEME["text_sub"],
            border=THEME["input_border"], command=reset_defaults,
        ).pack(side="left")
        RoundedButton(
            btn_bar, text="保存设置", width=108, height=34, radius=8, font=FONT_B,
            bg=THEME["primary"], hover_bg=THEME["primary_hov"], fg=THEME["primary_fg"],
            command=save_and_close,
        ).pack(side="right")
        RoundedButton(
            btn_bar, text="取消", width=80, height=34, radius=8, font=FONT_SM,
            bg=THEME["btn_sec"], hover_bg=THEME["btn_sec_hov"], fg=THEME["text_sub"],
            border=THEME["input_border"], command=_close_win,
        ).pack(side="right", padx=(0, 8))

        win.protocol("WM_DELETE_WINDOW", _close_win)
        self._center_modal(win)
        win.grab_set()

    def on_hero_strategy_change(self, _=None):
        label = self.hero_strategy_var.get()
        key = self.HERO_STRATEGY_KEYS.get(label, "default")
        self.hero_strategy = key
        botmod.save_hero_strategy(key)
        self._refresh_adv_summary()
        self._log("[系统] 英雄选择策略已切换为：%s（已保存）" % label, "sys")
        if self.bot:
            self.bot.hero_strategy = key

    def on_strategy_change(self, _=None):
        label = self.strategy_var.get()
        key = self.STRATEGY_KEYS.get(label, "default")
        self.skill_strategy = key
        botmod.save_skill_strategy(key)
        self._refresh_adv_summary()
        self._log("[系统] 技能选择策略已切换为：%s（已保存）" % label, "sys")
        if self.bot:
            self.bot.skill_strategy = key
            if key == "default" or self.bot.weekly_skill_counts:
                self.bot.active_skill_strategy = key

    def on_combat_mode_change(self, _=None):
        label = self.mode_var.get()
        key = self.MODE_KEYS.get(label, "limit_dmg")
        self.combat_mode = key
        self.god = (key == "god")
        self.limit_dmg = (key == "limit_dmg")
        botmod.save_combat_mode(key)
        self._refresh_adv_summary()
        self._refresh_mode_badge()
        self._log("[系统] 战斗模式已切换为：%s（已保存）" % label, "sys")
        if self.bot:
            self.bot.god = self.god
            self.bot.limit_dmg = self.limit_dmg
            self._log("[系统] 模式切换将在 1 秒内生效", "sys")

    def on_auto_claim_toggle(self):
        enabled = bool(self.auto_claim_var.get())
        self.auto_claim_daily = enabled
        botmod.save_auto_claim_daily(enabled)
        self._refresh_adv_summary()
        self._log_debug("[系统] 自动领取任务奖励：%s（已保存）" % ("开启" if enabled else "关闭"), "sys")
        if self.bot:
            self.bot.auto_claim_daily = enabled

    def on_auto_claim_ach_toggle(self):
        enabled = bool(self.auto_claim_ach_var.get())
        self.auto_claim_ach = enabled
        botmod.save_auto_claim_ach(enabled)
        self._refresh_adv_summary()
        self._log_debug("[系统] 自动领取成就奖励：%s（已保存）" % ("开启" if enabled else "关闭"), "sys")
        if self.bot:
            self.bot.auto_claim_ach = enabled

    def _get_effective_rid_raw(self):
        if self.adv_win and self.adv_win.winfo_exists() and self.rid_entry is not None:
            return self.rid_entry.get_value()
        return self.rid_saved

    def manual_claim_ach(self):
        """一键领取成就奖励：不依赖挂机状态，带防连点保护"""
        if self.claiming_ach:
            return
        if not botmod.CHROME:
            messagebox.showerror("缺少浏览器",
                                 "未检测到 Chrome/Edge。\n请先安装 Google Chrome，或设置环境变量 CHROME_PATH 指向 chrome.exe")
            return
        if not botmod.has_login():
            self._log("[拦截] 未检测到斗鱼登录态，请先点击右上角「登录斗鱼」完成登录", "warn")
            messagebox.showwarning("未登录", "当前尚未登录斗鱼账号，请先点击右上角「登录斗鱼」完成登录后再开始挂机！")
            return
        if self.running and self.bot:
            self.bot._manual_claim_ach_pending = True
            self._log("[系统] 挂机运行中，已预约在本局结算返回主页后自动执行成就奖励领取", "sys")
            return

        raw_rid = self._get_effective_rid_raw()
        rid = int(raw_rid) if (raw_rid and raw_rid.isdigit() and int(raw_rid) > 0) else botmod.DEFAULT_RID
        self.claiming_ach = True
        if self.claim_ach_btn and self.claim_ach_btn.winfo_exists():
            self.claim_ach_btn.config_btn(text="领取中...", state="disabled")
        self._log_debug("[系统] 开始一键检测并领取成就奖励（房间 %d）…" % rid, "sys")
        threading.Thread(target=self._manual_claim_ach_worker, args=(rid,), daemon=True).start()

    def _manual_claim_ach_worker(self, rid):
        try:
            cnt = botmod.claim_achievement_rewards_standalone(rid=rid)
            if cnt <= 0:
                self.root.after(0, lambda: self._log_debug("[系统] 一键成就检测完成：当前无未领取的成就奖励", "dim"))
        except Exception as e:
            self._show_error_log_popup("一键领取成就奖励失败", e)
        finally:
            def restore():
                self.claiming_ach = False
                if self.claim_ach_btn and self.claim_ach_btn.winfo_exists():
                    self.claim_ach_btn.config_btn(text="一键领取成就奖励", state="normal")
            self.root.after(0, restore)

    def manual_claim_daily(self):
        """一键领取任务奖励：不依赖挂机状态，带防连点保护"""
        if self.claiming:
            return
        if not botmod.CHROME:
            messagebox.showerror("缺少浏览器",
                                 "未检测到 Chrome/Edge。\n请先安装 Google Chrome，或设置环境变量 CHROME_PATH 指向 chrome.exe")
            return
        if not botmod.has_login():
            self._log("[拦截] 未检测到斗鱼登录态，请先点击右上角「登录斗鱼」完成登录", "warn")
            messagebox.showwarning("未登录", "当前尚未登录斗鱼账号，请先点击右上角「登录斗鱼」完成登录后再开始挂机！")
            return
        if self.running and self.bot:
            self.bot._manual_claim_pending = True
            self._log("[系统] 挂机运行中，已预约在本局结算返回主页后自动执行任务奖励领取", "sys")
            return

        raw_rid = self._get_effective_rid_raw()
        rid = int(raw_rid) if (raw_rid and raw_rid.isdigit() and int(raw_rid) > 0) else botmod.DEFAULT_RID
        self.claiming = True
        if self.claim_btn and self.claim_btn.winfo_exists():
            self.claim_btn.config_btn(text="领取中...", state="disabled")
        self._log_debug("[系统] 开始一键检测并领取任务奖励（房间 %d）…" % rid, "sys")
        threading.Thread(target=self._manual_claim_worker, args=(rid,), daemon=True).start()

    def _manual_claim_worker(self, rid):
        try:
            cnt = botmod.claim_daily_rewards_standalone(rid=rid)
            if cnt > 0:
                self.root.after(0, lambda c=cnt: self._log("[系统] 一键领取完成，共领取 %d 项任务奖励" % c, "win"))
            else:
                self.root.after(0, lambda: self._log_debug("[系统] 一键检测完成：当前无未领取的任务奖励", "dim"))
        except Exception as e:
            self._show_error_log_popup("一键领取任务奖励失败", e)
        finally:
            def restore():
                self.claiming = False
                if self.claim_btn and self.claim_btn.winfo_exists():
                    self.claim_btn.config_btn(text="一键领取任务奖励", state="normal")
            self.root.after(0, restore)

    def _sync_custom_rounds_visibility(self):
        if self.round_mode == "custom":
            if not self.custom_rounds_entry.get_value():
                self.custom_rounds_entry.set_value(self.custom_rounds_saved or "10")
            self.custom_rounds_wrap.pack(side="left", padx=(8, 0))
        else:
            self.custom_rounds_wrap.pack_forget()
        if hasattr(self, "_console_card_wrap") and self._console_card_wrap.winfo_exists():
            self._console_card_wrap.body.update_idletasks()
            self._console_card_wrap._on_body_configure(None)

    def _set_round_controls_locked(self, locked):
        self.round_mode_cb.configure(state="disabled" if locked else "readonly")
        self.custom_rounds_entry.set_enabled(not locked)

    def on_round_mode_change(self, _=None):
        label = self.round_mode_var.get()
        key = self.ROUND_MODE_KEYS.get(label, botmod.DEFAULT_ROUND_MODE)
        self.round_mode = key
        botmod.save_round_mode(key)
        self._sync_custom_rounds_visibility()
        self._log("[系统] 局数模式已切换为：%s（已保存）" % label, "sys")

    def save_room_config(self):
        """手动保存房间号配置（清空保存视为恢复默认 84452）"""
        raw = self._get_effective_rid_raw()
        if not raw:
            botmod.save_rid("")
            self._log("[系统] 房间号已清空，已恢复默认房间号 %d" % botmod.DEFAULT_RID, "sys")
            messagebox.showinfo("配置已保存", "未填写自定义房间号，已恢复默认房间号：%d" % botmod.DEFAULT_RID)
            return
        if not raw.isdigit() or int(raw) <= 0:
            messagebox.showwarning("输入错误", "房间号必须是合法的纯数字")
            return
        botmod.save_rid(raw)
        self._log("[系统] 已保存直播间配置：房间号 %s" % raw, "sys")
        messagebox.showinfo("配置已保存", "已记住直播间号：%s" % raw)

    def start(self):
        if self.running:
            return
        if not botmod.CHROME:
            messagebox.showerror("缺少浏览器",
                                 "未检测到 Chrome/Edge。\n请先安装 Google Chrome，或设置环境变量 CHROME_PATH 指向 chrome.exe")
            return
        if not botmod.has_login():
            self._log("[拦截] 未检测到斗鱼登录态，请先点击右上角「登录斗鱼」完成登录", "warn")
            messagebox.showwarning("未登录", "当前尚未登录斗鱼账号，请先点击右上角「登录斗鱼」完成登录后再开始挂机！")
            return
        raw_rid = self._get_effective_rid_raw()
        used_default_rid = False
        if not raw_rid:
            rid = botmod.DEFAULT_RID
            used_default_rid = True
        else:
            if not raw_rid.isdigit() or int(raw_rid) <= 0:
                messagebox.showwarning("输入错误", "房间号必须是合法的纯数字")
                return
            rid = int(raw_rid)
        round_mode = self.round_mode
        if round_mode == "custom":
            raw_rounds = self.custom_rounds_entry.get_value()
            if not raw_rounds:
                rounds = 10
                self.custom_rounds_entry.set_value("10")
                botmod.save_custom_rounds(10)
            else:
                if not raw_rounds.isdigit() or int(raw_rounds) < 1:
                    messagebox.showwarning("输入错误", "自定义局数必须是大于等于 1 的正整数")
                    return
                rounds = int(raw_rounds)
                botmod.save_custom_rounds(rounds)
        else:
            rounds = 0
        def _to_pair(lo_s, hi_s, d_lo, d_hi):
            try:
                lo = max(0.0, float((lo_s or "0").strip() or 0))
                hi = max(0.0, float((hi_s or "0").strip() or 0))
            except ValueError:
                return d_lo, d_hi
            if hi <= 0 and lo > 0:
                hi = lo
            if lo > hi:
                lo, hi = hi, lo
            return lo, hi

        gap_min, gap_max = _to_pair(self.gap_min_val, self.gap_max_val, botmod.DEFAULT_GAP_MIN, botmod.DEFAULT_GAP_MAX)
        play_min, play_max = _to_pair(self.play_min_val, self.play_max_val, botmod.DEFAULT_PLAY_MIN, botmod.DEFAULT_PLAY_MAX)
        rest_min, rest_max = _to_pair(self.rest_min_val, self.rest_max_val, botmod.DEFAULT_REST_MIN, botmod.DEFAULT_REST_MAX)

        self.running = True
        self._active_rounds_total = rounds
        self._run_start_ts = time.time()
        self.elapsed_var.set("00:00:00")
        st_snap = botmod.get_current_account_stats()
        self._session_rewards_base = dict(st_snap.get("rewards_total") or {})
        self._refresh_stats_ui()
        self.last_hud = ""
        self.rest_status_override = ""
        self._set_round_controls_locked(True)
        self.start_btn.config_btn(text="运行中…", state="disabled")
        self.stop_after_btn.config_btn(text="本局后停", state="disabled")
        self.stop_btn.config_btn(state="disabled")
        self._set_run_state("running", "核验中")
        self.status_dot.config(fg=THEME["warn"])
        self.status.set("核验中… 正在检查直播间 %d 有效性" % rid)
        if used_default_rid:
            botmod.save_rid("")
            self._log("[系统] 输入框为空，已回退默认房间号 %d 并更新配置" % rid, "sys")
        self._log("[系统] 正在核验直播间 %d 是否存在…" % rid, "sys")

        threading.Thread(
            target=self._verify_and_start,
            args=(rid, used_default_rid, rounds, round_mode, gap_min, gap_max,
                  play_min, play_max, rest_min, rest_max, self.limit_dmg),
            daemon=True,
        ).start()

    def _verify_and_start(self, rid, used_default_rid, rounds, round_mode, gap_min, gap_max,
                          play_min, play_max, rest_min, rest_max, limit_dmg):
        ok, detail = botmod.verify_room(rid)
        if not ok:
            def on_fail():
                self.running = False
                self._run_start_ts = None
                self._set_round_controls_locked(False)
                self.start_btn.config_btn(text="开始挂机", state="normal")
                self.stop_after_btn.config_btn(text="本局后停", state="disabled")
                self.stop_btn.config_btn(state="disabled")
                self._set_run_state("error", "核验失败")
                self.status_dot.config(fg=THEME["danger"])
                self.status.set("房间核验失败 · 共 %d 条" % len(self.summary_logs))
                self._log("[核验失败] %s" % detail, "warn")
                messagebox.showerror("房间号核验失败", detail)
            self.root.after(0, on_fail)
            return

        if not used_default_rid:
            botmod.save_rid(str(rid))

        def on_pass():
            self.stop_after_btn.config_btn(text="本局后停", state="normal")
            self.stop_btn.config_btn(state="normal")
            self._set_run_state("running", "运行中")
            self.status_dot.config(fg=THEME["success"])
            mode_txt = "无敌 开" if self.god else ("限伤 开" if self.limit_dmg else "常规躲避")
            self.status.set("启动中… 房间 %d  |  %s" % (rid, mode_txt))
            gap_txt = ("立即开下一把" if gap_max <= 0
                       else "随机 %g~%g 分钟" % (gap_min, gap_max))
            room_info = ("（%s）" % detail) if detail else ""
            rounds_txt = ("%d 局（自定义）" % rounds) if round_mode == "custom" else self.ROUND_MODE_LABELS[round_mode]
            self._log("[系统] 直播间核验通过：%d%s" % (rid, room_info), "win")
            self._log("[系统] 开始挂机：房间 %d，局数 %s，模式 %s，间隔 %s，防沉迷 %g~%g分/休%g~%g分"
                      % (rid, rounds_txt, mode_txt, gap_txt, play_min, play_max, rest_min, rest_max),
                      "god" if (self.god or self.limit_dmg) else "sys")

        self.root.after(0, on_pass)
        self._run(rid, rounds, round_mode, gap_min, gap_max, play_min, play_max, rest_min, rest_max, limit_dmg)

    def _run(self, rid, rounds, round_mode, gap_min=1.0, gap_max=3.0,
             play_min=40.0, play_max=60.0, rest_min=5.0, rest_max=20.0, limit_dmg=False):
        try:
            botmod.MagicKnightBot._kill_stale_chrome()
            self.bot = botmod.MagicKnightBot(rid=rid, rounds=rounds, god=self.god,
                                             gap_min=gap_min, gap_max=gap_max,
                                             play_min=play_min, play_max=play_max,
                                             rest_min=rest_min, rest_max=rest_max,
                                             limit_dmg=limit_dmg,
                                             skill_strategy=self.skill_strategy,
                                             hero_strategy=self.hero_strategy,
                                             auto_claim_daily=self.auto_claim_daily,
                                             auto_claim_ach=self.auto_claim_ach,
                                             round_mode=round_mode)
            self.bot.run()
        except Exception as e:
            self._show_error_log_popup("挂机运行异常", e)
        finally:
            self.running = False
            self.rest_status_override = ""
            self.root.after(0, self._on_finished)

    def _on_finished(self):
        self._run_start_ts = None
        self._set_round_controls_locked(False)
        self.start_btn.config_btn(text="开始挂机", state="normal")
        self.stop_after_btn.config_btn(text="本局后停", state="disabled")
        self.stop_btn.config_btn(state="disabled")
        if self._run_state_kind != "error":
            self._set_run_state("idle", "未运行")
        self.status_dot.config(fg=THEME["text_dim"])
        self._log("[系统] 已停止", "sys")
        self.status.set("实时运行日志 · 共 %d 条" % len(self.summary_logs))
        self.bot = None

    def login(self):
        if self.running:
            messagebox.showinfo("提示", "挂机运行中，请先停止再登录")
            return
        if self.logging_in:
            messagebox.showinfo("提示", "登录窗口已打开，请在浏览器中完成登录后关闭窗口")
            return
        self.logging_in = True
        self._log("[系统] 正在打开登录窗口…", "sys")
        threading.Thread(target=self._login_run, daemon=True).start()

    def _login_run(self):
        msg = None
        tag = "dim"
        try:
            botmod.open_login()
            ok = botmod.has_login()
            msg = "[系统] 登录流程结束（%s）" % ("已登录" if ok else "未检测到登录态")
            tag = "win" if ok else "warn"
            self.root.after(0, self._refresh_login_badge)
        except Exception as e:
            self._show_error_log_popup("登录失败", e)
            return
        finally:
            self.logging_in = False
        self.root.after(0, lambda m=msg, t=tag: self._log(m, t))

    def open_dir(self):
        try:
            os.makedirs(botmod.LOGDIR, exist_ok=True)
            os.startfile(botmod.DATA_DIR)
        except Exception as e:
            messagebox.showwarning("打不开", str(e))

    def stop_after_round(self):
        if self.bot:
            self.bot.request_stop_after_round()
            self._log("[系统] 已预约「本局完成后停止」：若正在对局中将打完并结算后退出，局间等待/休息时将立即退出", "sys")
        self.stop_after_btn.config_btn(text="等待本局结束...", state="disabled")

    def stop(self):
        if self.bot:
            self.bot.request_stop()
            self._log("[系统] 正在强制停止挂机…", "warn")
        self.stop_after_btn.config_btn(state="disabled")
        self.stop_btn.config_btn(state="disabled")

    def on_close(self):
        if self.running and self.bot:
            if not messagebox.askokcancel("退出", "挂机还在运行，确定退出？"):
                return
            self.bot.request_stop()
        self.root.destroy()


def selftest():
    """打包自检：验证 Playwright driver 是否随包带上、Chrome 能否拉起。结果写入 selftest.txt"""
    out = []

    def p(s):
        out.append(str(s))
    ok = True
    try:
        p("frozen=%s" % botmod.IS_FROZEN)
        p("app_dir=%s" % botmod.APP_DIR)
        p("data_dir=%s" % botmod.DATA_DIR)
        p("chrome=%s" % (botmod.CHROME or "(none)"))
        cands = botmod.chrome_candidates()
        p("browser_candidates(rank 越小越优先):")
        for c in cands:
            p("  rank=%d prio=%d %s %s" % (c["rank"], c["prio"], c["exe"],
                                           ("[" + "、".join(c["marks"]) + "]") if c["marks"] else ""))
        if not cands:
            raise RuntimeError("未检测到 Chrome/Edge")
        botmod.ensure_playwright_driver()
        from playwright.sync_api import sync_playwright
        pw = sync_playwright().start()
        p("driver=started")
        ctx, exe = botmod.launch_persistent(pw, botmod.PROFILE + "_selftest", headless=False)
        p("launched_with=%s" % exe)
        pg = ctx.pages[0] if ctx.pages else ctx.new_page()
        pg.goto("about:blank", timeout=30000)
        p("page=ok")
        ctx.close()
        pw.stop()
        p("driver=stopped")
    except Exception as e:
        ok = False
        p("FAIL: %r" % e)
    p("SELFTEST %s" % ("OK" if ok else "FAIL"))
    txt = "\n".join(out)
    dest = os.path.join(botmod.APP_DIR, "selftest.txt")
    try:
        with open(dest, "w", encoding="utf-8") as f:
            f.write(txt + "\n")
    except Exception:
        pass
    return ok


def cli_run(argv):
    """无窗口命令行模式：魔法骑士挂机助手.exe --run --god --rounds 1
    输出写入 <数据目录>/run.log（GUI 版无控制台，故落文件）"""
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", action="store_true")
    ap.add_argument("--god", action="store_true")
    ap.add_argument("--limit-dmg", action="store_true", help="限伤模式")
    ap.add_argument("--strategy", choices=["default", "weekly_achievement"], default="default")
    ap.add_argument("--auto-claim-daily", action="store_true")
    ap.add_argument("--rid", type=int, default=84452)
    ap.add_argument("--rounds", type=int, default=0)
    ap.add_argument("--headless", action="store_true")
    ap.add_argument("--gap-min", type=float, default=botmod.DEFAULT_GAP_MIN, help="两局之间随机等待下限（分钟），默认1")
    ap.add_argument("--gap-max", type=float, default=botmod.DEFAULT_GAP_MAX, help="两局之间随机等待上限（分钟），默认3")
    ap.add_argument("--play-min", type=float, default=botmod.DEFAULT_PLAY_MIN, help="连续对局时长下限（分钟），默认40")
    ap.add_argument("--play-max", type=float, default=botmod.DEFAULT_PLAY_MAX, help="连续对局时长上限（分钟），默认60")
    ap.add_argument("--rest-min", type=float, default=botmod.DEFAULT_REST_MIN, help="休息时长下限（分钟），默认5")
    ap.add_argument("--rest-max", type=float, default=botmod.DEFAULT_REST_MAX, help="休息时长上限（分钟），默认20")
    a = ap.parse_args(argv)
    os.makedirs(botmod.DATA_DIR, exist_ok=True)
    logf = os.path.join(botmod.DATA_DIR, "run.log")

    def sink(s):
        try:
            with open(logf, "a", encoding="utf-8") as f:
                f.write(s + "\n")
        except Exception:
            pass

    botmod.add_log_sink(sink)
    botmod.log("=== CLI 启动 rid=%s rounds=%s god=%s limit=%s gap=%s~%ss play=%s~%sm rest=%s~%sm ==="
               % (a.rid, a.rounds, a.god, a.limit_dmg, a.gap_min, a.gap_max,
                  a.play_min, a.play_max, a.rest_min, a.rest_max))
    botmod.MagicKnightBot._kill_stale_chrome()
    botmod.MagicKnightBot(rid=a.rid, rounds=a.rounds, god=a.god,
                          headless=a.headless,
                          gap_min=a.gap_min, gap_max=a.gap_max,
                          play_min=a.play_min, play_max=a.play_max,
                          rest_min=a.rest_min, rest_max=a.rest_max,
                          limit_dmg=a.limit_dmg,
                          skill_strategy=a.strategy,
                          auto_claim_daily=a.auto_claim_daily).run()


def cli_login():
    """命令行登录模式：魔法骑士挂机助手.exe --login（结果写 run.log）"""
    os.makedirs(botmod.DATA_DIR, exist_ok=True)
    logf = os.path.join(botmod.DATA_DIR, "run.log")

    def sink(s):
        try:
            with open(logf, "a", encoding="utf-8") as f:
                f.write(s + "\n")
        except Exception:
            pass

    botmod.add_log_sink(sink)
    botmod.log("=== 登录模式 ===")
    try:
        botmod.open_login()
    except Exception as e:
        botmod.log("登录失败：%s" % e)
        return 1
    botmod.log("登录态：%s" % ("已登录" if botmod.has_login() else "未检测到"))
    return 0


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        sys.exit(0 if selftest() else 1)
    if "--login" in sys.argv:
        sys.exit(cli_login())
    if "--run" in sys.argv:
        cli_run(sys.argv[1:])
        sys.exit(0)
    _enable_dpi_awareness()
    root = tk.Tk()
    App(root)
    root.mainloop()
