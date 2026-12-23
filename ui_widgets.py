"""新界面用到的控件：侧边栏、标志、任务卡片、进度条。都是 tkinter 自己画的，颜色完全可控。"""
from __future__ import annotations

import tkinter as tk
import tkinter.font as tkfont
from typing import Callable

# Windows 自带的图标字体（Win11：Segoe Fluent Icons；Win10：Segoe MDL2 Assets）
ICONS = {"download": "", "video": "", "log": "", "settings": "", "folder": "",
         "cancel": "", "retry": "", "more": "", "paste": "", "play": "",
         "check": "", "error": "", "user": "", "help": ""}

PLATFORM_COLORS = {"xiaohongshu": "#ff2442", "douyin": "#2b2b33", "bilibili": "#fb7299", "youtube": "#ff1f3d",
                   "weixin": "#f59a23", "weibo": "#e6162d", "kuaishou": "#ff4906", "tiktok": "#25252b",
                   "twitter": "#1d9bf0", "other": "#7c8594"}

# 界面配色（浅色 / 深色）
THEME = {
    "light": {"bg": "#f6f7f9", "side": "#eceef2", "card": "#ffffff", "line": "#e3e6eb", "line_hi": "#c9ced6",
              "text": "#1d1f23", "sub": "#6b7280", "hint": "#a0a6b0", "accent": "#3b6cf6", "accent2": "#6a4df4",
              "accent_soft": "#eef2ff", "ok": "#15803d", "err": "#dc2626", "warn": "#b45309", "track": "#e8eaef",
              "hover": "#e2e5ea", "nav_on": "#ffffff"},
    "dark": {"bg": "#1b1c1f", "side": "#222327", "card": "#2a2b30", "line": "#36383e", "line_hi": "#4a4d55",
             "text": "#eceef2", "sub": "#9ca3af", "hint": "#6b7280", "accent": "#6b8cff", "accent2": "#8f7bff",
             "accent_soft": "#262c40", "ok": "#4ade80", "err": "#f87171", "warn": "#fbbf24", "track": "#3a3c43",
             "hover": "#2c2d32", "nav_on": "#2f3036"},
}

_icon_family: str | None = None


def icon_font(root, size=12) -> tuple:
    global _icon_family
    if _icon_family is None:
        fams = set(tkfont.families(root))
        _icon_family = next((f for f in ("Segoe Fluent Icons", "Segoe MDL2 Assets") if f in fams), "")
    return (_icon_family, size) if _icon_family else ("Segoe UI Symbol", size)


def mix(c1: str, c2: str, t: float) -> str:
    """两种颜色按比例混合（t=0 → c1，t=1 → c2）。"""
    a = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * t):02x}" for x, y in zip(a, b))


def round_rect(cv: tk.Canvas, x1, y1, x2, y2, r, **kw):
    pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
           x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
    return cv.create_polygon(pts, smooth=True, **kw)


def draw_logo(parent, t: dict, size=36) -> tk.Canvas:
    """软件标志：圆角方块 + 渐变 + 下载箭头。"""
    cv = tk.Canvas(parent, width=size, height=size, bg=parent["bg"], highlightthickness=0)
    gradient_tile(cv, 0, 0, size, size, size * 0.28, t["accent"], t["accent2"])
    cv.create_text(size / 2, size / 2 + 1, text=ICONS["download"], fill="#ffffff", font=icon_font(parent, int(size * .42)))
    return cv


def gradient_tile(cv: tk.Canvas, x1, y1, x2, y2, r, c1: str, c2: str, bands=10):
    """圆角渐变块：从大到小叠几层圆角多边形，边缘平滑、没有锯齿状的角。"""
    w, h = x2 - x1, y2 - y1
    round_rect(cv, x1, y1, x2, y2, r, fill=c1, outline="")
    for i in range(1, bands):  # 从左上到右下逐渐变成 c2
        k = i / bands
        round_rect(cv, x1 + w * k * 0.5, y1 + h * k * 0.5, x2, y2, max(2, r * (1 - k * 0.5)),
                   fill=mix(c1, c2, k), outline="")


class Tooltip:
    """鼠标停在控件上一会儿，显示一行说明。"""

    def __init__(self, widget, text: str):
        self.w, self.text, self.tip, self.job = widget, text, None, None
        widget.bind("<Enter>", self._schedule, add="+")
        widget.bind("<Leave>", self._hide, add="+")
        widget.bind("<Button-1>", self._hide, add="+")

    def _schedule(self, e=None):
        self._hide()
        self.job = self.w.after(450, self._show)

    def _show(self):
        if not self.w.winfo_exists():
            return
        self.tip = tk.Toplevel(self.w)
        self.tip.wm_overrideredirect(True)
        self.tip.attributes("-topmost", True)
        tk.Label(self.tip, text=self.text, bg="#2b2b2b", fg="#ffffff", font=("Microsoft YaHei UI", 9), justify="left",
                 padx=8, pady=3).pack()
        self.tip.update_idletasks()
        x = self.w.winfo_rootx() + self.w.winfo_width() // 2 - self.tip.winfo_width() // 2
        self.tip.geometry(f"+{x}+{self.w.winfo_rooty() + self.w.winfo_height() + 4}")

    def _hide(self, e=None):
        if self.job:
            self.w.after_cancel(self.job)
            self.job = None
        if self.tip:
            self.tip.destroy()
            self.tip = None


class NavItem(tk.Frame):
    def __init__(self, parent, t: dict, icon: str, text: str, on_click: Callable[[], None]):
        super().__init__(parent, bg=t["side"], cursor="hand2")
        self.t, self.on = t, False
        self.bar = tk.Frame(self, width=3, bg=t["side"])
        self.bar.pack(side="left", fill="y", pady=8)
        self.ic = tk.Label(self, text=ICONS[icon], font=icon_font(parent, 13), bg=t["side"], fg=t["sub"])
        self.ic.pack(side="left", padx=(10, 10), pady=9)
        self.lb = tk.Label(self, text=text, font=("Microsoft YaHei UI", 10), bg=t["side"], fg=t["sub"])
        self.lb.pack(side="left")
        self.badge = tk.Label(self, text="", font=("Microsoft YaHei UI", 8, "bold"), bg=t["side"], fg="#ffffff")
        self.badge.pack(side="right", padx=10)
        for w in (self, self.ic, self.lb, self.badge, self.bar):
            w.bind("<Button-1>", lambda e: on_click())
            w.bind("<Enter>", lambda e: self._paint(hover=True))
            w.bind("<Leave>", lambda e: self._paint(hover=False))
        self._paint()

    def set_on(self, on: bool):
        self.on = on
        self._paint()

    def set_badge(self, text: str = "", color: str | None = None):
        self._badge_text, self._badge_color = text, color
        self._paint()

    def _paint(self, hover=False):
        t = self.t
        bg = t["nav_on"] if self.on else (t["hover"] if hover else t["side"])
        fg = t["text"] if (self.on or hover) else t["sub"]
        for w in (self, self.lb):
            w.configure(bg=bg)
        self.lb.configure(fg=fg, font=("Microsoft YaHei UI", 10, "bold" if self.on else "normal"))
        self.ic.configure(bg=bg, fg=t["accent"] if self.on else fg)
        self.bar.configure(bg=t["accent"] if self.on else bg)
        txt, col = getattr(self, "_badge_text", ""), getattr(self, "_badge_color", None)
        self.badge.configure(text=f" {txt} " if txt else "", bg=(col or t["accent"]) if txt else bg)


class ProgressBar(tk.Canvas):
    """圆角进度条（自己画，跟卡片背景一致）。"""

    def __init__(self, parent, t: dict, height=6):
        super().__init__(parent, height=height, bg=parent["bg"], highlightthickness=0)
        self.t, self.h, self.value, self.color = t, height, 0.0, t["accent"]
        self.bind("<Configure>", lambda e: self._draw())

    def set(self, value: float, color: str | None = None):
        self.value = max(0.0, min(100.0, value))
        self.color = color or self.t["accent"]
        self._draw()

    def _draw(self):
        self.delete("all")
        w, h = self.winfo_width(), self.h
        if w <= 2:
            return
        r = h / 2
        round_rect(self, 0, 0, w, h, r, fill=self.t["track"], outline="")
        fw = w * self.value / 100
        if fw >= h:
            round_rect(self, 0, 0, fw, h, r, fill=self.color, outline="")


class TaskCard(tk.Frame):
    """一个下载任务：平台色块 | 标题、平台标签、画质大小、进度条 | 状态 | 操作按钮。"""

    def __init__(self, parent, t: dict, iid: str, actions: dict[str, Callable[[str], None]]):
        super().__init__(parent, bg=t["card"], highlightthickness=1, highlightbackground=t["line"],
                         highlightcolor=t["line"])
        self.t, self.iid, self.actions, self.selected = t, iid, actions, False
        f_title = ("Microsoft YaHei UI", 10, "bold")
        self.tile = tk.Canvas(self, width=64, height=44, bg=t["card"], highlightthickness=0)
        self.tile.grid(row=0, column=0, rowspan=3, padx=(12, 12), pady=12, sticky="n")
        self.title = tk.Label(self, text="", font=f_title, bg=t["card"], fg=t["text"], anchor="w")
        self.title.grid(row=0, column=1, sticky="ew", pady=(11, 0))
        meta = tk.Frame(self, bg=t["card"])
        meta.grid(row=1, column=1, sticky="ew", pady=(2, 0))
        self.badge = tk.Label(meta, text="", font=("Microsoft YaHei UI", 8, "bold"), bg=t["card"], padx=6)
        self.badge.pack(side="left")
        self.meta = tk.Label(meta, text="", font=("Microsoft YaHei UI", 9), bg=t["card"], fg=t["sub"])
        self.meta.pack(side="left", padx=(8, 0))
        self.bar = ProgressBar(self, t)
        self.bar.grid(row=2, column=1, sticky="ew", pady=(8, 12))
        self.err = tk.Label(self, text="", font=("Microsoft YaHei UI", 9), bg=t["card"], fg=t["err"],
                            anchor="w", justify="left")
        side = tk.Frame(self, bg=t["card"])
        side.grid(row=0, column=2, rowspan=3, padx=(12, 4), sticky="e")
        self.state = tk.Label(side, text="", font=("Microsoft YaHei UI", 10, "bold"), bg=t["card"], fg=t["text"], anchor="e")
        self.state.pack(anchor="e")
        self.sub = tk.Label(side, text="", font=("Microsoft YaHei UI", 8), bg=t["card"], fg=t["sub"], anchor="e")
        self.sub.pack(anchor="e")
        self.tools = tk.Frame(self, bg=t["card"])
        self.tools.grid(row=0, column=3, rowspan=3, padx=(4, 10))
        self.columnconfigure(1, weight=1)
        self._buttons: dict[str, tk.Label] = {}
        for name, icon, tip in (("play", "play", "播放"), ("folder", "folder", "打开文件位置"), ("cancel", "cancel", "取消"),
                                ("retry", "retry", "重新下载"), ("more", "more", "更多")):
            b = tk.Label(self.tools, text=ICONS[icon], font=icon_font(self, 11), bg=t["card"], fg=t["sub"],
                         width=3, height=1, cursor="hand2")
            b.bind("<Enter>", lambda e, w=b: w.configure(bg=t["hover"], fg=t["text"]))
            b.bind("<Leave>", lambda e, w=b: w.configure(bg=self._bg(), fg=t["sub"]))
            b.bind("<Button-1>", lambda e, n=name: self.actions[n](self.iid, e))
            Tooltip(b, tip)
            self._buttons[name] = b
        self._all_bg = [self, self.title, meta, self.meta, self.bar, self.err, side, self.state, self.sub,
                        self.tools, self.tile] + list(self._buttons.values())
        for w in self._all_bg:
            if w not in self._buttons.values():
                w.bind("<Button-1>", lambda e: self.actions["select"](self.iid, e))
                w.bind("<Double-1>", lambda e: self.actions["open"](self.iid, e))
                w.bind("<Button-3>", lambda e: self.actions["menu"](self.iid, e))
        self.bind("<Configure>", lambda e: self._fit_title())
        self._full_title = ""

    def _bg(self):
        return self.t["accent_soft"] if self.selected else self.t["card"]

    def set_selected(self, on: bool):
        self.selected = on
        bg = self._bg()
        for w in self._all_bg:
            try:
                w.configure(bg=bg)
            except tk.TclError:
                pass
        self.configure(highlightbackground=self.t["accent"] if on else self.t["line"])
        self.badge.configure(bg=self._badge_bg)
        self.bar.configure(bg=bg)
        self.bar._draw()
        self._draw_tile(self._tile_color, self._tile_text)

    def _draw_tile(self, color: str, text: str):
        self._tile_color, self._tile_text = color, text
        cv = self.tile
        cv.delete("all")
        cv.configure(bg=self._bg())
        round_rect(cv, 0, 0, 64, 44, 10, fill=color, outline="")
        size = 10 if len(text) <= 3 else 8  # 长名字（YouTube）用小一号字，不截断
        cv.create_text(32, 22, text=text, fill="#ffffff", font=("Microsoft YaHei UI", size, "bold"))

    def _fit_title(self):
        """标题太长时截断加省略号（tkinter 的 Label 不会自己省略）。"""
        avail = self.title.winfo_width()
        if avail > 10:
            self.err.configure(wraplength=avail)  # 错误说明跟着卡片宽度换行
        if avail <= 10 or not self._full_title:
            return
        f = tkfont.Font(font=self.title.cget("font"))
        s = self._full_title
        if f.measure(s) <= avail:
            self.title.configure(text=s)
            return
        lo, hi = 0, len(s)
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if f.measure(s[:mid] + "…") <= avail:
                lo = mid
            else:
                hi = mid - 1
        self.title.configure(text=s[:lo] + "…")

    def update_view(self, v: dict):
        """v：title / platform / platform_label / meta / percent / state / state_kind / sub / error / buttons"""
        t = self.t
        color = PLATFORM_COLORS.get(v["platform"], PLATFORM_COLORS["other"])
        if v["platform"] in ("douyin", "tiktok") and t["card"] < "#808080":  # 深色模式里黑色块看不见，换成灰色
            color = "#4a4b55"
        self._draw_tile(color, v["platform_label"][:7])
        self._full_title = v["title"]
        self.title.configure(text=v["title"])
        self.after_idle(self._fit_title)
        self._badge_bg = mix(color, t["card"], 0.86)
        self.badge.configure(text=v["platform_label"], fg=color if v["platform"] not in ("douyin", "tiktok") else t["text"],
                             bg=self._badge_bg)
        self.meta.configure(text=v["meta"])
        kind = v["state_kind"]
        color_state = {"ok": t["ok"], "err": t["err"], "busy": t["accent"], "wait": t["sub"]}.get(kind, t["text"])
        self.state.configure(text=v["state"], fg=color_state)
        self.sub.configure(text=v["sub"])
        if v.get("error"):
            self.bar.grid_remove()
            self.err.configure(text=v["error"], wraplength=max(300, self.title.winfo_width()))
            self.err.grid(row=2, column=1, sticky="ew", pady=(6, 12))
        else:
            self.err.grid_remove()
            self.bar.grid()
            self.bar.set(v["percent"], t["ok"] if kind == "ok" else None)
        for b in self._buttons.values():  # 先全部拿掉再按固定顺序放回，顺序才不会乱
            b.pack_forget()
        for name, b in self._buttons.items():
            if name in v["buttons"]:
                b.pack(side="left")


class CardList(tk.Frame):
    """可滚动的任务卡片列表。对外提供和 ttk.Treeview 相同的几个方法（insert/item/delete/selection…），
    这样原来操作表格的代码基本不用改。"""

    def __init__(self, parent, t: dict, render: Callable[[str], dict], actions: dict, empty_text: str):
        super().__init__(parent, bg=t["bg"])
        self.t, self.render, self.actions = t, render, actions
        self.cv = tk.Canvas(self, bg=t["bg"], highlightthickness=0)
        from tkinter import ttk
        self.sb = ttk.Scrollbar(self, orient="vertical", command=self.cv.yview)
        self.inner = tk.Frame(self.cv, bg=t["bg"])
        self.win = self.cv.create_window(0, 0, window=self.inner, anchor="nw")
        self.cv.configure(yscrollcommand=self._on_scroll)
        self.cv.pack(side="left", fill="both", expand=True)
        self.inner.bind("<Configure>", lambda e: self.cv.configure(scrollregion=self.cv.bbox("all")))
        self.cv.bind("<Configure>", lambda e: self.cv.itemconfigure(self.win, width=e.width))
        self.cards: dict[str, TaskCard] = {}
        self.order: list[str] = []
        self.sel: set[str] = set()
        self.empty = tk.Label(self, text=empty_text, bg=t["bg"], fg=t["sub"], font=("Microsoft YaHei UI", 10),
                              justify="center")
        self.empty.place(relx=0.5, rely=0.45, anchor="center")
        self.bind_all("<MouseWheel>", self._wheel, add="+")

    def _on_scroll(self, a, b):
        self.sb.set(a, b)
        if float(a) <= 0 and float(b) >= 1:
            self.sb.pack_forget()
        elif not self.sb.winfo_ismapped():
            self.sb.pack(side="right", fill="y")

    def _wheel(self, e):
        w = self.winfo_containing(e.x_root, e.y_root)
        while w is not None and w is not self:
            w = w.master
        if w is self:
            self.cv.yview_scroll(int(-e.delta / 120) * 3, "units")

    # ---- Treeview 兼容接口 ----
    def insert(self, parent, index, iid=None, values=None, **kw):
        iid = str(iid)
        card = TaskCard(self.inner, self.t, iid, self.actions)
        card.pack(fill="x", pady=(0, 8), padx=(0, 4))
        self.cards[iid] = card
        self.order.append(iid)
        card.update_view(self.render(iid))
        self.empty.place_forget()
        return iid

    def item(self, iid, values=None, tags=None, **kw):
        iid = str(iid)
        if iid in self.cards:
            self.cards[iid].update_view(self.render(iid))

    def delete(self, *iids):
        for iid in iids:
            iid = str(iid)
            card = self.cards.pop(iid, None)
            if card:
                card.destroy()
            if iid in self.order:
                self.order.remove(iid)
            self.sel.discard(iid)
        if not self.order:
            self.empty.place(relx=0.5, rely=0.45, anchor="center")

    def exists(self, iid) -> bool:
        return str(iid) in self.cards

    def get_children(self, *a) -> tuple:
        return tuple(self.order)

    def selection(self) -> tuple:
        return tuple(i for i in self.order if i in self.sel)

    def selection_set(self, iids):
        if isinstance(iids, str):
            iids = (iids,)
        self.sel = {str(i) for i in iids}
        for i, c in self.cards.items():
            c.set_selected(i in self.sel)

    def toggle(self, iid: str, additive: bool):
        if additive:
            self.sel ^= {iid}
        else:
            self.sel = set() if self.sel == {iid} else {iid}
        for i, c in self.cards.items():
            c.set_selected(i in self.sel)


class ScrollArea(tk.Frame):
    """可以上下滚动的区域（设置页用）：控件放在 .inner 里。"""

    def __init__(self, parent, t: dict):
        super().__init__(parent, bg=t["bg"])
        from tkinter import ttk
        self.cv = tk.Canvas(self, bg=t["bg"], highlightthickness=0)
        self.sb = ttk.Scrollbar(self, orient="vertical", command=self.cv.yview)
        self.inner = ttk.Frame(self.cv)
        self.win = self.cv.create_window(0, 0, window=self.inner, anchor="nw")
        self.cv.configure(yscrollcommand=self._on_scroll)
        self.cv.pack(side="left", fill="both", expand=True)
        self.inner.bind("<Configure>", lambda e: self.cv.configure(scrollregion=self.cv.bbox("all")))
        self.cv.bind("<Configure>", lambda e: self.cv.itemconfigure(self.win, width=e.width - 4))
        self.bind_all("<MouseWheel>", self._wheel, add="+")

    _on_scroll = CardList._on_scroll

    def _wheel(self, e):
        w = self.winfo_containing(e.x_root, e.y_root)
        while w is not None and w is not self:
            w = w.master
        if w is self and self.sb.winfo_ismapped():
            self.cv.yview_scroll(int(-e.delta / 120) * 3, "units")
