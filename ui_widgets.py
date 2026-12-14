# -*- coding: utf-8 -*-
"""魔法骑士 · 通用桌面 UI 组件库与主题规范（支持 Pillow 4x 超采样抗锯齿）"""
import os
import re
import sys
import ctypes
import tkinter as tk
from tkinter import font as tkfont

try:
    from PIL import Image, ImageDraw, ImageTk, ImageFont
    _HAS_PIL = True
except Exception:
    Image = ImageDraw = ImageTk = ImageFont = None
    _HAS_PIL = False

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
        try:
            is_exp = bool(self.pack_info().get("expand"))
        except Exception:
            is_exp = False
        if is_exp:
            self.itemconfigure(
                self._win_id,
                width=max(1, w - 2 * self._padx),
                height=max(1, h - 2 * self._pady - 2),
            )
        else:
            self.body.update_idletasks()
            body_h = max(1, self.body.winfo_reqheight())
            self.itemconfigure(
                self._win_id,
                width=max(1, w - 2 * self._padx),
                height=body_h,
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


