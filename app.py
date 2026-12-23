"""万能视频下载器 —— 桌面界面（tkinter）。"""
from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import engine
import ui_widgets as uiw
from engine import Downloader, Options, Task

APP_NAME = "万能视频下载器"
APP_VERSION = "1.8.1-links"
UI_FONT = "Microsoft YaHei UI"
# 与 Sun Valley 主题（Windows 11 Fluent 风格）相配的颜色
PALETTE = {
    "light": {"card": "#ffffff", "field": "#ffffff", "border": "#d1d1d1", "text": "#1c1c1c", "sub": "#6b6b6b",
              "hint": "#9a9a9a", "accent": "#005fb8", "ok": "#0f7b0f", "err": "#c42b1c", "warn": "#9d5d00"},
    "dark": {"card": "#2b2b2b", "field": "#1f1f1f", "border": "#454545", "text": "#ffffff", "sub": "#a6a6a6",
             "hint": "#7a7a7a", "accent": "#4cc2ff", "ok": "#6ccb5f", "err": "#ff99a4", "warn": "#fce100"},
}
STATUS_ICON = {"等待中": "…", "获取清晰度": "⟳", "等你选择": "☰", "解析中": "⟳", "下载中": "⬇", "处理中": "⚙", "转码中": "⚙",
               "完成": "✓", "失败": "✕", "已取消": "⊘"}
try:
    CONFIG = Path(engine.data_dir()) / "config.json"
except OSError:
    CONFIG = Path(engine.app_dir()) / "config.json"
QUALITIES = [("每次选择", "best"), ("最高画质", "best"), ("1080p", "1080"), ("720p", "720"),
             ("480p", "480"), ("仅音频 MP3", "audio")]
BROWSERS = [("不使用", ""), ("Firefox", "firefox"), ("Edge", "edge"), ("Chrome", "chrome")]


def load_config() -> dict:
    # 默认保存位置一定不能放在程序目录里（升级/重新打包会清空程序目录）
    out = None
    for cand in (Path.home() / "Downloads" / "视频下载", Path.home() / "Videos" / "视频下载",
                 Path(engine.app_dir()).parent / "视频下载"):
        if engine._writable(str(cand)):
            out = cand
            break
    out = out or (Path(engine.app_dir()) / "下载")
    cfg = {"out_dir": str(out), "quality": "best",
           "proxy": "", "cookies_browser": "", "cookies_file": "", "playlist": False,
           "watch_clipboard": False, "workers": 2}
    try:
        cfg.update(json.loads(CONFIG.read_text(encoding="utf-8")))
    except Exception:
        pass
    # 旧版本把默认保存位置放在程序目录里，重新打包/升级会被清空：改回安全的默认位置
    try:
        saved = os.path.normcase(os.path.abspath(cfg["out_dir"]))
        appd = os.path.normcase(os.path.abspath(engine.app_dir()))
        if saved == appd or saved.startswith(appd + os.sep):
            cfg["out_dir"] = str(out)
    except Exception:
        cfg["out_dir"] = str(out)
    return cfg


def save_config(cfg: dict) -> None:
    try:
        CONFIG.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


def open_path(p: str, select: bool = True) -> None:
    """文件：select=True 在资源管理器里选中它，False 直接用默认程序打开；文件夹：打开。"""
    if os.path.isfile(p) and not select:
        os.startfile(p)
    elif os.path.isfile(p):
        subprocess.Popen(["explorer", "/select,", os.path.normpath(p)])
    elif os.path.isdir(p):
        os.startfile(p)


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.cfg = load_config()
        self.events: queue.Queue = queue.Queue()
        self.tasks: dict[int, Task] = {}
        self.next_id = 1
        self.pool = ThreadPoolExecutor(max_workers=max(1, int(self.cfg.get("workers", 2))))
        self.last_clip = ""
        self._pick_queue: list = []        # 等着弹“选择画质”的任务
        self._picking = False

        root.title(f"{APP_NAME} {APP_VERSION}")
        root.geometry("1120x760")
        root.minsize(1000, 640)
        try:
            root.iconbitmap(os.path.join(getattr(sys, "_MEIPASS", engine.app_dir()), "icon.ico"))
        except Exception:
            pass
        self._style()
        self._build()
        self.root.after(100, self._pump)
        self.root.after(800, self._watch_clipboard)
        root.protocol("WM_DELETE_WINDOW", self._on_close)

        if not engine.find_ffmpeg():
            self.log("⚠ 没找到 ffmpeg（软件文件夹里的 ffmpeg 子文件夹可能被删了）：B站、YouTube 只能下载较低画质，请重新解压软件。")
        self.log("复制视频的分享链接，点「粘贴并下载」就能下载。")

    # ---------- 界面 ----------
    def _style(self):
        """Windows 11 风格（Sun Valley 主题），浅色/深色跟随系统或设置。"""
        mode = self.cfg.get("theme", "auto")
        if mode == "auto":
            try:
                import darkdetect
                mode = "dark" if darkdetect.isDark() else "light"
            except Exception:
                mode = "light"
        self.dark = mode == "dark"
        try:
            import sv_ttk
            sv_ttk.set_theme(mode, self.root)
            # 主题切换后会异步重刷所有控件的颜色（tk_setPalette），先让它跑完，免得把后面自己设的颜色盖掉
            self.root.update()
        except Exception:
            try:
                ttk.Style().theme_use("vista")
            except tk.TclError:
                pass
        self.pal = PALETTE["dark" if self.dark else "light"]
        self.t = dict(uiw.THEME["dark" if self.dark else "light"])
        st = ttk.Style()
        self.t["bg"] = "#1c1c1c" if self.dark else "#fafafa"  # Sun Valley 主题的页面底色，自绘部分跟它一致
        self.pal["accent"] = self.t["accent"]
        # 中文用微软雅黑，大小沿用主题的字号
        import tkinter.font as tkfont
        for name in tkfont.names(self.root):
            if name.startswith("SunValley") or name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont"):
                try:
                    tkfont.nametofont(name, self.root).configure(family=UI_FONT)
                except tk.TclError:
                    pass
        st.configure("Treeview", rowheight=34)
        st.configure("Sub.TLabel", foreground=self.t["sub"])
        # 主题会覆盖样式里的字体，标题类字体直接设在控件上
        self.f_title = tkfont.Font(self.root, family=UI_FONT, size=17, weight="bold")
        self.f_section = tkfont.Font(self.root, family=UI_FONT, size=11, weight="bold")
        st.configure("Big.TButton", font=(UI_FONT, 10, "bold"), padding=(20, 8))
        st.configure("Accent.TButton", font=(UI_FONT, 10, "bold"), padding=(20, 8))
        self.root.option_add("*Font", (UI_FONT, 10))
        self.root.configure(bg=self.t["bg"])
        self._dark_titlebar(self.root)

    def _dark_titlebar(self, win):
        """深色模式下把 Windows 标题栏也变成深色。"""
        if not getattr(self, "dark", False):
            return
        try:
            from ctypes import byref, c_int, sizeof, windll
            win.update_idletasks()
            hwnd = windll.user32.GetParent(win.winfo_id())
            for attr in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE（新 / 旧版 Windows）
                if windll.dwmapi.DwmSetWindowAttribute(hwnd, attr, byref(c_int(1)), sizeof(c_int)) == 0:
                    break
        except Exception:
            pass

    def _themed_text(self, parent, bg_key="card", **kw) -> tk.Text:
        p = self.pal
        return tk.Text(parent, relief="flat", bd=0, highlightthickness=0, bg=p[bg_key], fg=self.t["text"],
                       insertbackground=self.t["text"], selectbackground=self.t["accent"], selectforeground="#ffffff", **kw)

    def _title(self, parent, text):
        return ttk.Label(parent, text=text, font=self.f_title)

    def _section(self, parent, text):
        return ttk.Label(parent, text=text, font=self.f_section)

    def _page_head(self, page, title, lead):
        self._title(page, title).pack(anchor="w")
        ttk.Label(page, text=lead, style="Sub.TLabel").pack(anchor="w", pady=(2, 16))

    def _build(self):
        r = self.root
        t = self.t
        shell = tk.Frame(r, bg=t["bg"])
        shell.pack(fill="both", expand=True)

        # —— 左侧导航栏 ——
        side = tk.Frame(shell, bg=t["side"], width=212)
        side.pack(side="left", fill="y")
        side.pack_propagate(False)
        brand = tk.Frame(side, bg=t["side"])
        brand.pack(fill="x", padx=16, pady=(20, 22))
        uiw.draw_logo(brand, t, 36).pack(side="left")
        names = tk.Frame(brand, bg=t["side"])
        names.pack(side="left", padx=(10, 0))
        tk.Label(names, text=APP_NAME, bg=t["side"], fg=t["text"], font=(UI_FONT, 11, "bold")).pack(anchor="w")
        tk.Label(names, text=f"v{APP_VERSION}", bg=t["side"], fg=t["sub"], font=(UI_FONT, 8)).pack(anchor="w")
        self.nav: dict[str, uiw.NavItem] = {}
        for key, icon, text in (("download", "download", "下载"),
                                ("log", "log", "运行日志"), ("settings", "settings", "设置")):
            item = uiw.NavItem(side, t, icon, text, lambda k=key: self.show_page(k))
            item.pack(fill="x", padx=10, pady=1)
            self.nav[key] = item
        self.account = tk.Frame(side, bg=t["card"], highlightthickness=1, highlightbackground=t["line"], cursor="hand2")
        self.account.pack(side="bottom", fill="x", padx=12, pady=14)
        guide = tk.Label(side, text=uiw.ICONS["help"] + "  使用说明", bg=t["side"], fg=t["sub"], font=(UI_FONT, 9),
                         cursor="hand2", anchor="w")
        guide.pack(side="bottom", fill="x", padx=22, pady=(0, 2))
        guide.bind("<Button-1>", lambda e: self._open_guide())
        guide.bind("<Enter>", lambda e: guide.config(fg=t["accent"]))
        guide.bind("<Leave>", lambda e: guide.config(fg=t["sub"]))
        self.acc_icon = tk.Label(self.account, text=uiw.ICONS["user"], font=uiw.icon_font(r, 13), bg=t["card"], fg="#fb7299")
        self.acc_icon.pack(side="left", padx=(10, 8), pady=10)
        acc_txt = tk.Frame(self.account, bg=t["card"])
        acc_txt.pack(side="left", fill="x", expand=True)
        self.acc_name = tk.Label(acc_txt, text="网站账号：未登录", bg=t["card"], fg=t["text"], font=(UI_FONT, 9, "bold"), anchor="w")
        self.acc_name.pack(anchor="w")
        self.acc_sub = tk.Label(acc_txt, text="B站大会员登录后可下 4K", bg=t["card"], fg=t["sub"], font=(UI_FONT, 8), anchor="w")
        self.acc_sub.pack(anchor="w")
        for w in (self.account, self.acc_icon, acc_txt, self.acc_name, self.acc_sub):
            w.bind("<Button-1>", lambda e: self.show_page("settings"))

        # —— 右侧页面 ——
        self.content = tk.Frame(shell, bg=t["bg"])
        self.content.pack(side="left", fill="both", expand=True)
        self.pages = {k: ttk.Frame(self.content, padding=(28, 22, 28, 18)) for k in ("download", "log", "settings")}
        self._build_download(self.pages["download"])
        self._build_log(self.pages["log"])
        self.show_page("download")
        self._refresh_account()

    def _open_guide(self):
        """打开软件文件夹里的使用说明（发布包里是 .txt，开发时是 .md）。"""
        for name in ("使用说明.txt", "使用说明.md"):
            p = os.path.join(engine.app_dir(), name)
            if os.path.isfile(p):
                try:
                    os.startfile(p)
                except OSError:
                    subprocess.Popen(["notepad", p])
                return
        messagebox.showinfo(APP_NAME, "没找到使用说明文件，可能被删除了。请重新解压软件。")

    def show_page(self, key: str):
        if key == "settings":
            self.open_settings()
        for k, pg in self.pages.items():
            if k != key:
                pg.pack_forget()
        self.pages[key].pack(fill="both", expand=True)
        for k, item in self.nav.items():
            item.set_on(k == key)
        self.current_page = key

    def _build_download(self, page):
        t = self.t
        self._page_head(page, "下载视频", "复制视频的分享链接，粘贴到下面就能下载")

        # —— 粘贴区：一个按钮。框里没内容 → 直接从剪贴板粘贴并下载；有内容 → 下载框里的链接 ——
        card = tk.Frame(page, bg=t["card"], highlightthickness=1, highlightbackground=t["line"])
        card.pack(fill="x")
        btns = tk.Frame(card, bg=t["card"])
        btns.pack(side="right", fill="y", padx=14, pady=14)
        self.go_btn = ttk.Button(btns, text="粘贴并下载", style="Accent.TButton", width=10, command=self.go)
        self.go_btn.pack(fill="x")
        tk.Label(btns, text="Ctrl + Enter", bg=t["card"], fg=t["hint"], font=(UI_FONT, 8)).pack(pady=(6, 0))
        inbox = tk.Frame(card, bg=t["card"], highlightthickness=1, highlightbackground=t["line"],
                         highlightcolor=t["accent"])
        inbox.pack(side="left", fill="both", expand=True, padx=(14, 0), pady=14)
        self.input = tk.Text(inbox, relief="flat", bd=0, highlightthickness=0, bg=t["card"], fg=t["text"],
                             insertbackground=t["text"], selectbackground=t["accent"], selectforeground="#ffffff",
                             height=3, wrap="word", font=(UI_FONT, 11), padx=10, pady=8)
        self.input.pack(fill="both", expand=True)
        self.input.bind("<Control-Return>", lambda e: (self.go(), "break")[1])
        self.input.bind("<FocusIn>", lambda e: inbox.config(highlightbackground=t["accent"]), add="+")
        self.input.bind("<FocusOut>", lambda e: inbox.config(highlightbackground=t["line"]), add="+")
        self._hint = tk.Label(inbox, text="粘贴视频链接或整段分享文字，可以一次粘贴多条\n"
                                          "支持小红书、抖音、B站、微博、快手、YouTube（需要代理）等网站",
                              bg=t["card"], fg=t["hint"], font=(UI_FONT, 10), justify="left", anchor="nw")
        self._hint.place(x=12, y=8)
        self._hint.bind("<Button-1>", lambda e: self.input.focus_set())
        for ev in ("<FocusIn>", "<FocusOut>", "<KeyRelease>", "<<Paste>>"):
            self.input.bind(ev, lambda e: self.root.after(1, self._update_hint), add="+")

        # —— 下载选项：画质 / 两个开关 / 保存位置 ——
        opts = ttk.Frame(page, padding=(0, 14, 0, 0))
        opts.pack(fill="x")
        row1 = ttk.Frame(opts)
        row1.pack(fill="x")
        ttk.Label(row1, text="画质").pack(side="left")
        names = [k for k, _ in QUALITIES]
        start = "每次选择" if self.cfg.get("ask_quality", True) else \
            dict((v, k) for k, v in QUALITIES if k != "每次选择").get(self.cfg["quality"], "最高画质")
        self.q_var = tk.StringVar(value=start)
        qbox = ttk.Combobox(row1, textvariable=self.q_var, values=names, width=11, state="readonly")
        qbox.pack(side="left", padx=(8, 24))
        uiw.Tooltip(qbox, "每次选择：每个视频下载前列出能选的画质\n最高画质：直接下载最清晰的版本\n1080p/720p/480p：不超过这个清晰度")
        # “每次选择”就是以前的“下载前选择画质”开关；ask_var 留给其他代码和测试用，和下拉框保持同步
        self.ask_var = tk.BooleanVar(value=start == "每次选择")
        self.q_var.trace_add("write", lambda *a: self.ask_var.get() != (self.q_var.get() == "每次选择")
                             and self.ask_var.set(self.q_var.get() == "每次选择"))
        self.ask_var.trace_add("write", lambda *a: self._sync_ask())
        self.clip_var = tk.BooleanVar(value=self.cfg.get("watch_clipboard", False))
        sw = ttk.Checkbutton(row1, text="复制链接自动下载", variable=self.clip_var, style="Switch.TCheckbutton")
        sw.pack(side="left", padx=(0, 20))
        uiw.Tooltip(sw, "软件开着的时候，只要复制了视频链接就自动开始下载，不用回来点按钮")
        self.pl_var = tk.BooleanVar(value=self.cfg.get("playlist", False))
        sw = ttk.Checkbutton(row1, text="下载整个合集", variable=self.pl_var, style="Switch.TCheckbutton")
        sw.pack(side="left")
        uiw.Tooltip(sw, "链接是 B站合集、YouTube 播放列表时，下载里面的全部视频；\n关掉时只下载链接对应的那一个")
        row2 = ttk.Frame(opts, padding=(0, 10, 0, 0))
        row2.pack(fill="x")
        ttk.Label(row2, text="保存到").pack(side="left")
        self.out_var = tk.StringVar(value=self.cfg["out_dir"])
        ttk.Entry(row2, textvariable=self.out_var, state="readonly").pack(side="left", fill="x", expand=True, padx=(8, 6))
        ttk.Button(row2, text="更改…", command=self.choose_dir).pack(side="left")
        ttk.Button(row2, text="打开", command=lambda: self._open_out()).pack(side="left", padx=(6, 0))
        for v in (self.q_var, self.clip_var, self.pl_var):  # 选项一改就记住，不用另外保存
            v.trace_add("write", lambda *a: self.root.after_idle(self._persist))

        # —— 任务列表 ——
        sec = ttk.Frame(page, padding=(0, 20, 0, 8))
        sec.pack(fill="x")
        self._section(sec, "下载任务").pack(side="left")
        self.summary = ttk.Label(sec, text="", style="Sub.TLabel")
        self.summary.pack(side="left", padx=12)
        # 这两个按钮只在有失败 / 已完成的任务时出现
        self.retry_btn = ttk.Button(sec, text="重试失败的", command=self._retry_failed)
        self.clear_btn = ttk.Button(sec, text="清除已完成", command=self._clear_done)

        actions = {"select": self._card_select, "open": self._card_open, "menu": self._card_menu,
                   "folder": lambda iid, e: self._card_folder(iid),
                   "play": lambda iid, e: self._card_open(iid),
                   "cancel": lambda iid, e: self._card_do(iid, self._cancel_selected),
                   "retry": lambda iid, e: self._card_do(iid, self._retry_selected),
                   "more": self._card_menu}
        self.tree = uiw.CardList(page, t, self._view, actions,
                                 "还没有下载任务\n复制视频链接后点「粘贴并下载」")
        self.tree.pack(fill="both", expand=True)
        self.menu = tk.Menu(self.root, tearoff=0)

    def _sync_ask(self):
        """代码里关掉“每次选择”（比如弹窗里勾了“以后不再询问”）时，下拉框改回“最高画质”。"""
        if not self.ask_var.get() and self.q_var.get() == "每次选择":
            self.q_var.set("最高画质")
        elif self.ask_var.get() and self.q_var.get() != "每次选择":
            self.q_var.set("每次选择")

    def go(self):
        """唯一的下载按钮：输入框有链接就下载它们，空着就从剪贴板粘贴。"""
        if engine.extract_urls(self.input.get("1.0", "end")):
            self.start()
        else:
            self.paste_and_start()

    def _update_go(self):
        has = bool(self.input.get("1.0", "end").strip())
        self.go_btn.config(text="下载" if has else "粘贴并下载")

    def _popup_menu(self, e, ts: list):
        """右键菜单：只列出对这些任务有用的操作。"""
        m = self.menu
        m.delete(0, "end")
        busy = [x for x in ts if x.status not in ("完成", "失败", "已取消")]
        if any(x.files for x in ts):
            m.add_command(label="打开文件", command=lambda: self._card_open(str(ts[0].id)))
            m.add_command(label="打开文件位置", command=self._open_selected)
        if busy:
            m.add_command(label="取消", command=self._cancel_selected)
        if any(x.status in ("完成", "失败", "已取消") for x in ts):
            m.add_command(label="重新下载", command=self._retry_selected)
        if len(ts) == 1 and not busy and ts[0].platform != "weixin":
            m.add_command(label="换个画质重新下载…", command=self._pick_quality_selected)
        m.add_command(label="复制链接", command=self._copy_selected)
        m.add_separator()
        m.add_command(label="从列表移除", command=self._remove_selected)
        m.tk_popup(e.x_root, e.y_root)

    def _build_log(self, page):
        t = self.t
        head = ttk.Frame(page)
        head.pack(fill="x")
        self._title(head, "运行日志").pack(side="left")
        ttk.Button(head, text="清空", command=self._clear_log).pack(side="right")
        ttk.Button(head, text="复制全部", command=self._copy_log).pack(side="right", padx=8)
        ttk.Label(page, text="下载出错时，这里会写出详细原因。分享日志前请删去私人链接、登录信息和本机路径。", style="Sub.TLabel").pack(anchor="w", pady=(2, 14))
        box = tk.Frame(page, bg=t["card"], highlightthickness=1, highlightbackground=t["line"])
        box.pack(fill="both", expand=True)
        self.logbox = tk.Text(box, relief="flat", bd=0, highlightthickness=0, bg=t["card"], fg=t["sub"],
                              selectbackground=t["accent"], wrap="word", state="disabled", font=("Consolas", 9),
                              padx=12, pady=10)
        sb = ttk.Scrollbar(box, orient="vertical", command=self.logbox.yview)
        self.logbox.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.logbox.pack(fill="both", expand=True)

    def _clear_log(self):
        self.logbox.config(state="normal")
        self.logbox.delete("1.0", "end")
        self.logbox.config(state="disabled")

    def _copy_log(self):
        self.root.clipboard_clear()
        self.root.clipboard_append(self.logbox.get("1.0", "end"))

    def _refresh_account(self):
        """左下角显示 B站登录状态（后台查，不卡界面）。"""
        def work():
            try:
                import bilibili_login as bl
                info = bl.account_info() if bl.cookie_file() else {"login": False}
            except Exception:
                info = {"login": False}
            self.events.put(("call", lambda: self._show_account(info)))
        threading.Thread(target=work, daemon=True).start()

    def _show_account(self, info: dict):
        """左下角：B站账号 + 其他已登录的网站。"""
        import site_login
        others = [v["name"] for k, v in site_login.SITES.items() if site_login.status(k)["login"]]
        if info.get("login"):
            names = ["B站"] + others
            self.acc_name.config(text=info.get("name") or "B站已登录")
            self.acc_sub.config(text=(f"{info.get('vip_label') or '大会员'} · " if info.get("vip") else "") +
                                f"已登录 {len(names)} 个网站", fg="#fb7299" if info.get("vip") else self.t["sub"])
        elif others:
            self.acc_name.config(text="已登录：" + "、".join(others[:3]) + ("…" if len(others) > 3 else ""))
            self.acc_sub.config(text="在“设置 → 网站账号”里管理", fg=self.t["sub"])
        else:
            self.acc_name.config(text="网站账号：未登录")
            self.acc_sub.config(text="B站大会员登录后可下 4K", fg=self.t["sub"])

    # ---------- 网站账号 ----------
    def _refresh_accounts(self):
        """设置页“网站账号”每一行的状态和按钮；左下角的账号卡也一起更新。"""
        import site_login
        widgets = getattr(self, "_acct_widgets", {})
        for key, (st, btn) in widgets.items():
            if key == "bilibili" or not st.winfo_exists():
                continue
            info = site_login.status(key)
            st.config(text=f"已登录（{info['since']}）" if info["login"] else "未登录",
                      fg=self.t["ok"] if info["login"] else self.t["sub"])
            btn.config(text="退出登录" if info["login"] else "扫码登录",
                       command=(lambda k=key: self._site_logout(k)) if info["login"] else (lambda k=key: self._site_login(k)))
        if "bilibili" in widgets:
            st, btn = widgets["bilibili"]

            def work():
                import bilibili_login as bl
                info = bl.account_info() if bl.cookie_file() else {"login": False}
                if info.get("login"):
                    text = info.get("name", "") + (f"（{info['vip_label']}）" if info.get("vip") else "（非大会员）")
                else:
                    text = "登录已过期，请重新扫码" if info.get("expired") else "未登录"

                def show():
                    if st.winfo_exists():
                        st.config(text=text, fg=self.t["ok"] if info.get("login") else self.t["sub"])
                        btn.config(text="退出登录" if info.get("login") else "扫码登录",
                                   command=self._bili_logout if info.get("login") else
                                   (lambda: self._bili_login(on_done=self._refresh_accounts)))
                    self._show_account(info)
                self.events.put(("call", show))
            threading.Thread(target=work, daemon=True).start()
        else:
            self._refresh_account()

    def _bili_logout(self):
        import bilibili_login as bl
        if messagebox.askyesno("退出B站登录", "退出后，下载 B站视频将不再使用你的账号（最高约 1080P）。确定吗？"):
            bl.logout()
            self.log("[B站] 已退出登录")
            self._refresh_accounts()

    def _site_logout(self, site: str):
        import site_login
        name = site_login.SITES[site]["name"]
        if messagebox.askyesno(f"退出{name}登录", f"退出后，下载{name}视频将不再使用你的账号。确定吗？"):
            site_login.logout(site)
            self.log(f"[{name}] 已退出登录")
            self._refresh_accounts()

    def _site_login(self, site: str, on_done=None, on_cancel=None):
        """打开独立的 Edge 登录窗口，等用户扫码；同时弹一个小窗口说明怎么做。"""
        import site_login
        cfg = site_login.SITES[site]
        name = cfg["name"]
        if site == "youtube" and not (self.cfg.get("proxy") or engine.system_proxy()):
            if not messagebox.askyesno("登录 YouTube", "登录谷歌账号需要代理（Clash 等开着“系统代理”）。现在好像没开代理，仍然继续吗？"):
                return
        bl = site_login.BrowserLogin(site)
        try:
            bl.start()
        except Exception as e:
            messagebox.showerror(f"登录{name}", str(e))
            return
        win = tk.Toplevel(self.root)
        win.title(f"登录{name}")
        win.transient(self.root)
        win.resizable(False, False)
        self._dark_titlebar(win)
        f = ttk.Frame(win, padding=(22, 18, 22, 18))
        f.pack(fill="both", expand=True)
        self._section(f, f"登录{name}").pack(anchor="w")
        tip = (cfg["tip"] + "，然后") if cfg.get("tip") else ""
        ttk.Label(f, text=f"已经打开了一个{name}的窗口。请在那个窗口里登录：\n{tip}用{cfg['app']}扫码（也可以用手机号）。\n\n"
                          "登录成功后会自动保存，并关掉那个窗口。\n注意：要在这个弹出的窗口里登录，在你平时的浏览器里登录软件是读不到的。",
                  justify="left").pack(anchor="w", pady=(8, 10))
        status = ttk.Label(f, text="等待登录…", style="Sub.TLabel")
        status.pack(anchor="w")
        bar = ttk.Frame(f, padding=(0, 14, 0, 0))
        bar.pack(fill="x")
        state = {"stop": False, "manual": False}

        def finish(result: str):
            if win.winfo_exists():
                win.destroy()
            if result == "done":
                self.log(f"[{name}] 登录成功，以后下载{name}视频会用你的账号")
                messagebox.showinfo(f"登录{name}", f"登录成功！以后下载{name}视频会用你的账号。")
            elif result == "nocookie":
                messagebox.showwarning(f"登录{name}", "没读到登录信息，请重新试一次。")
            self._refresh_accounts()
            if result == "done" and on_done:
                on_done()
            elif result != "done" and on_cancel:
                on_cancel()

        def work():
            result = "closed"
            try:
                while True:
                    if state["stop"]:
                        result = "stopped"
                        break
                    if state["manual"]:
                        result = "done" if bl.finish() else "nocookie"
                        break
                    st = bl.poll()
                    if st != "waiting":
                        result = st
                        break
                    time.sleep(1.5)
            finally:
                bl.close()
            self.events.put(("call", lambda: finish(result)))

        ttk.Button(bar, text="我已经登录了", style="Accent.TButton",
                   command=lambda: (state.update(manual=True), status.config(text="正在保存…"))).pack(side="left")
        ttk.Button(bar, text="取消", command=lambda: state.update(stop=True)).pack(side="left", padx=8)
        win.protocol("WM_DELETE_WINDOW", lambda: state.update(stop=True))
        threading.Thread(target=work, daemon=True).start()

    def _update_hint(self):
        empty = not self.input.get("1.0", "end").strip()
        if empty and self.root.focus_get() is not self.input:
            self._hint.place(x=12, y=8)
        else:
            self._hint.place_forget()
        self._update_go()

    # ---------- 任务卡片 ----------
    def _view(self, iid: str) -> dict:
        """把任务转成卡片要显示的内容。"""
        t = self.tasks.get(int(iid))
        if t is None:
            return {"title": "", "platform": "other", "platform_label": "", "meta": "", "percent": 0, "state": "",
                    "state_kind": "wait", "sub": "", "error": "", "buttons": []}
        meta = []
        if t.choice.get("label"):
            meta.append(t.choice["label"])
        size = t.total or t.choice.get("size")
        if size:
            meta.append(engine.fmt_size(size))
        if t.duration:
            d = int(t.duration)
            meta.append(f"{d // 60}:{d % 60:02d}")
        s = t.status
        if s == "完成":
            kind, state, sub, buttons = "ok", "已完成", "", ["play", "folder", "more"]
        elif s in ("失败", "已取消"):
            kind, state, sub, buttons = "err", s, "", ["retry", "more"]
        elif s in ("等待中",):
            kind, state, sub, buttons = "wait", "排队中", "", ["cancel", "more"]
        elif s == "等你选择":
            kind, state, sub, buttons = "busy", "请选择画质", "", ["cancel", "more"]
        else:
            kind = "busy"
            state = f"{t.percent:.0f}%" if s.startswith("下载中") and t.percent else s
            sub = t.speed or ""
            if s == "转码中":
                state, sub = f"转码中 {t.percent:.0f}%", "转成 H.264"
            buttons = ["cancel", "more"]
        err = ""
        if s == "失败" and t.error:
            lines = [x.strip() for x in t.error.splitlines() if x.strip()]
            tip = next((x for x in lines if x.startswith("提示")), "")
            err = (tip.replace("提示：", "") if tip else lines[0])[:160]
        elif s == "已取消":
            err = "已取消"
        return {"title": t.title or t.url, "platform": t.platform, "platform_label": engine.platform_label(t.platform),
                "meta": " · ".join(meta), "percent": 100 if s == "完成" else (t.percent or 0), "state": state,
                "state_kind": kind, "sub": sub, "error": err, "buttons": buttons}

    def _card_select(self, iid, e):
        additive = bool(e.state & 0x0004)  # 按住 Ctrl 多选
        self.tree.toggle(iid, additive)

    def _card_open(self, iid, e=None):
        t = self.tasks.get(int(iid))
        if not t:
            return
        if t.files:
            open_path(t.files[0], select=False)  # 双击 = 播放
        elif t.error:
            messagebox.showinfo(APP_NAME, t.error)

    def _card_menu(self, iid, e):
        if iid not in self.tree.selection():
            self.tree.selection_set(iid)
        ts = self._selected()
        if ts:
            self._popup_menu(e, ts)

    def _card_folder(self, iid):
        t = self.tasks.get(int(iid))
        if t:
            open_path(t.files[0] if t.files else self.out_var.get(), select=bool(t.files))

    def _card_do(self, iid, fn):
        self.tree.selection_set(iid)
        fn()

    # ---------- 动作 ----------
    def options(self) -> Options:
        return Options(out_dir=self.out_var.get().strip() or self.cfg["out_dir"],
                       quality=dict(QUALITIES).get(self.q_var.get(), "best"),
                       proxy=self.cfg.get("proxy", "").strip(),
                       cookies_browser=self.cfg.get("cookies_browser", ""),
                       cookies_file=self.cfg.get("cookies_file", ""),
                       playlist=self.pl_var.get(), compat=self.cfg.get("compat", "auto"))

    def paste_and_start(self):
        try:
            text = self.root.clipboard_get()
        except tk.TclError:
            text = ""
        if not engine.extract_urls(text):
            messagebox.showinfo(APP_NAME, "剪贴板里没有找到链接。")
            return
        self.input.delete("1.0", "end")
        self.input.insert("1.0", text)
        self.start()

    def start(self):
        text = self.input.get("1.0", "end")
        urls = engine.extract_urls(text)
        if not urls:
            messagebox.showinfo(APP_NAME, "没有识别到链接，请粘贴以 http 开头的视频链接或分享文字。")
            return
        self.input.delete("1.0", "end")
        self._persist()
        for u in urls:
            self.add_task(u)

    def add_task(self, url: str, title: str = "", ask: bool | None = None):
        t = Task(id=self.next_id, url=url, platform=engine.detect_platform(url), title=title)
        self.next_id += 1
        self.tasks[t.id] = t
        self.tree.insert("", "end", iid=str(t.id), values=self._row(t))
        if (self.ask_var.get() if ask is None else ask) and self.q_var.get() != "仅音频 MP3":
            self._probe(t)
        else:
            self._submit(t)

    # ---------- 选择画质 ----------
    def _probe(self, t: Task):
        """先在后台查这个视频有哪些清晰度，查到后弹窗让用户选。"""
        t.status, t.choice = "获取清晰度", {}
        self.events.put(("upd", t.id))
        dl = Downloader(self.options(), on_update=lambda task: self.events.put(("upd", task.id)),
                        on_log=lambda m: self.events.put(("log", m)))

        def work():
            try:
                self.events.put(("choices", (t.id, dl.probe(t), "")))
            except Exception as e:
                self.events.put(("choices", (t.id, [], engine._explain(e, t.platform) if not isinstance(
                    e, engine.FriendlyError) else str(e))))

        self.pool.submit(work)
        self._refresh_summary()

    def _on_choices(self, tid: int, choices: list, err: str):
        t = self.tasks.get(tid)
        if not t or t.cancelled:
            return
        if err:
            self.log(f"⚠ 获取清晰度失败，按默认画质下载：{err.splitlines()[0][:120]}")
        if len(choices) <= 1:
            if not err:
                self.log(f"“{(t.title or t.url)[:40]}” 只有一种清晰度，直接下载")
            t.choice = choices[0] if choices else {}
            self._submit(t)
            return
        t.status = "等你选择"
        self.events.put(("upd", t.id))
        self._pick_queue.append((tid, choices))
        if not self._picking:
            self._next_pick()

    def _next_pick(self):
        while self._pick_queue:
            tid, choices = self._pick_queue.pop(0)
            t = self.tasks.get(tid)
            if t and not t.cancelled:
                self._picking = True
                self._show_picker(t, choices)
                return
        self._picking = False

    def _default_index(self, choices: list) -> int:
        """按主界面“画质”下拉框预先选好一项：最高画质 → 第一项；1080p/720p/480p → 不超过它的最高一项。"""
        q = dict(QUALITIES).get(self.q_var.get(), "best")
        if q in ("best", "audio"):
            return 0
        limit = int(q)
        for i, c in enumerate(choices):
            if 0 < (c.get("height") or 0) <= limit:
                return i
        return 0

    def _show_picker(self, t: Task, choices: list):
        win = tk.Toplevel(self.root)
        win.title("选择画质")
        win.transient(self.root)
        win.resizable(False, False)
        self._dark_titlebar(win)
        f = ttk.Frame(win, padding=(22, 18, 22, 18))
        f.pack(fill="both", expand=True)
        self._section(f, "选择画质").pack(anchor="w")
        ttk.Label(f, text=(t.title or t.url)[:60], style="Sub.TLabel", wraplength=460).pack(anchor="w", pady=(2, 12))
        card = ttk.Frame(f, padding=(4, 0))
        card.pack(fill="x")
        var = tk.IntVar(value=self._default_index(choices))
        # 画质名称那一列按最长的名称算宽度（中文按两个字符），免得“1080p 高码率”被截掉
        label_w = max([8] + [sum(2 if ord(ch) > 0x2e80 else 1 for ch in c["label"]) + 2 for c in choices])
        for i, c in enumerate(choices):
            if i:
                ttk.Separator(card).pack(fill="x")
            row = ttk.Frame(card, padding=(0, 6))
            row.pack(fill="x")
            ttk.Radiobutton(row, text=c["label"], variable=var, value=i, width=label_w).pack(side="left")
            ttk.Label(row, text=c.get("detail", ""), style="Sub.TLabel").pack(side="left", padx=(8, 0))
            size = engine.fmt_size(c.get("size"))
            ttk.Label(row, text=("约 " if c.get("approx") and c.get("size") else "") + size).pack(side="right")
        bili_hint = False
        if t.platform == "bilibili":
            try:
                import bilibili_login
                bili_hint = not bilibili_login.cookie_file()
            except Exception:
                bili_hint = False
        if bili_hint:
            hint = ttk.Frame(f, padding=(0, 10, 0, 0))
            hint.pack(fill="x")
            ttk.Label(hint, text="没登录 B站，最高只能下到 1080P。大会员登录后可下 4K / 1080P高码率。",
                      style="Sub.TLabel", wraplength=330, justify="left").pack(side="left")

            def relogin():
                win.destroy()
                self._picking = False  # 登录成功后会重新查清晰度、重新弹窗

                def cancelled():  # 没登录就关了：回到原来的选择
                    self._picking = True
                    self._show_picker(t, choices)

                self._bili_login(on_done=lambda: self._probe(t), on_cancel=cancelled)

            ttk.Button(hint, text="扫码登录B站", command=relogin).pack(side="right")
        if any(c.get("codec") == "H.265" for c in choices):
            ttk.Label(f, text="提示：H.265 文件更小。如果这台电脑播放不了，软件会在下载后自动转成 H.264（可在“设置 → 播放兼容”里改）。",
                      style="Sub.TLabel", wraplength=460, justify="left").pack(anchor="w", pady=(10, 0))
        never = tk.BooleanVar(value=False)
        ttk.Checkbutton(f, text="以后不再询问（下载页的画质改成“最高画质”，想再弹出时改回“每次选择”）", variable=never).pack(anchor="w", pady=(12, 0))
        bar = ttk.Frame(f, padding=(0, 14, 0, 0))
        bar.pack(fill="x")

        def done(ok: bool):
            if never.get():
                self.ask_var.set(False)
                self._persist()
            win.destroy()
            if ok:
                c = choices[var.get()]
                t.choice = c
                self.log(f"画质：{c['label']} {c.get('detail', '')} → {(t.title or t.url)[:40]}")
                self._submit(t)
            else:
                t.cancelled = True
                t.status = "已取消"
                self.events.put(("upd", t.id))
            self.root.after(50, self._next_pick)

        ttk.Button(bar, text="下载", style="Accent.TButton", command=lambda: done(True)).pack(side="right")
        ttk.Button(bar, text="不下载了", command=lambda: done(False)).pack(side="right", padx=8)
        win.protocol("WM_DELETE_WINDOW", lambda: done(False))
        win.bind("<Return>", lambda e: done(True))
        win.bind("<Escape>", lambda e: done(False))
        win.update_idletasks()
        x = self.root.winfo_rootx() + (self.root.winfo_width() - win.winfo_width()) // 2
        y = self.root.winfo_rooty() + 120
        win.geometry(f"+{max(x, 0)}+{max(y, 0)}")
        win.lift()
        win.focus_force()

    # ---------- B站扫码登录 ----------
    def _bili_login(self, on_done=None, parent=None, on_cancel=None):
        """弹出二维码，用 B站 App 扫码登录；成功后下载 B站视频就用这个账号（大会员可下 4K）。"""
        import threading

        import bilibili_login as bl
        p = self.pal
        win = tk.Toplevel(self.root)  # 设置页会被重建，登录窗口挂在主窗口下
        win.title("登录B站")
        win.transient(self.root)
        win.resizable(False, False)
        self._dark_titlebar(win)
        f = ttk.Frame(win, padding=(24, 18, 24, 18))
        f.pack(fill="both", expand=True)
        self._section(f, "用 B站 App 扫码登录").pack(anchor="w")
        ttk.Label(f, text="打开手机上的哔哩哔哩 App → 右上角扫一扫 → 确认登录。\n"
                          "登录后，下载 B站视频就能用你账号可以看的最高画质（大会员可下载 4K）。",
                  style="Sub.TLabel", justify="left").pack(anchor="w", pady=(4, 12))
        size = 236
        canvas = tk.Canvas(f, width=size, height=size, bg="#ffffff", highlightthickness=0)
        canvas.pack()
        status = ttk.Label(f, text="正在生成二维码…")
        status.pack(pady=(12, 0))
        ttk.Label(f, text="登录信息只保存在本机，本软件不会接触你的账号密码。", style="Sub.TLabel").pack(pady=(6, 0))
        bar = ttk.Frame(f, padding=(0, 12, 0, 0))
        bar.pack(fill="x")
        state = {"alive": True, "gen": 0}

        def draw(url):
            import qrcode
            qr = qrcode.QRCode(border=2)
            qr.add_data(url)
            qr.make(fit=True)
            m = qr.get_matrix()
            cell = size / len(m)
            canvas.delete("all")
            for y, row in enumerate(m):
                for x, on in enumerate(row):
                    if on:
                        canvas.create_rectangle(x * cell, y * cell, (x + 1) * cell, (y + 1) * cell,
                                                fill="#000000", outline="#000000")

        def ui(fn):  # 后台线程不能直接动界面：交给主线程的事件队列
            if state["alive"]:
                self.events.put(("call", lambda: state["alive"] and fn()))

        def run(gen):
            import time as _t
            q = bl.QrLogin()
            try:
                url = q.start()
            except Exception as e:
                msg = f"生成二维码失败：{e}"  # e 在 except 结束后会被清掉，先存下来
                ui(lambda: status.config(text=msg, foreground=p["err"]))
                return
            ui(lambda: (draw(url), status.config(text="请用 B站 App 扫码", foreground=p["text"])))
            while state["alive"] and state["gen"] == gen:
                _t.sleep(1.5)
                try:
                    st, msg = q.poll()
                except Exception as e:
                    st, msg = "waiting", f"网络不太稳定，重试中…（{str(e)[:40]}）"
                if st == "ok":
                    info = bl.account_info()
                    text = f"登录成功：{info.get('name', '')}" + (f"（{info['vip_label']}）" if info.get("vip") else "（不是大会员，最高约 1080P）")
                    ui(lambda: status.config(text=text, foreground=p["ok"]))
                    self.events.put(("log", f"[B站] {text}"))
                    _t.sleep(1.2)
                    ui(lambda: close(True))
                    return
                color = p["warn"] if st == "scanned" else p["err"] if st in ("expired", "error") else p["text"]
                ui(lambda m=msg, c=color: status.config(text=m, foreground=c))
                if st in ("expired", "error"):
                    return

        def refresh():
            state["gen"] += 1
            canvas.delete("all")
            status.config(text="正在生成二维码…", foreground=p["text"])
            threading.Thread(target=run, args=(state["gen"],), daemon=True).start()

        def close(ok=False):
            if not state["alive"]:
                return
            state["alive"] = False
            win.destroy()
            if ok and on_done:
                on_done()
            elif not ok and on_cancel:
                on_cancel()

        ttk.Button(bar, text="刷新二维码", command=refresh).pack(side="left")
        ttk.Button(bar, text="关闭", command=close).pack(side="right")
        win.protocol("WM_DELETE_WINDOW", close)
        win.update_idletasks()
        x = self.root.winfo_rootx() + (self.root.winfo_width() - win.winfo_width()) // 2
        win.geometry(f"+{max(x, 0)}+{self.root.winfo_rooty() + 80}")
        refresh()
        return win

    def _pick_quality_selected(self):
        """右键：选择画质重新下载。"""
        for t in self._selected():
            if t.status in ("获取清晰度", "等你选择") or t.status.startswith("下载中") or t.status in ("解析中", "处理中"):
                continue
            t.status, t.percent, t.speed, t.error, t.cancelled = "等待中", 0, "", "", False
            t.files.clear()
            self.tree.item(str(t.id), values=self._row(t), tags=())
            self._probe(t)

    def _submit(self, t: Task):
        dl = Downloader(self.options(), on_update=lambda task: self.events.put(("upd", task.id)),
                        on_log=lambda m: self.events.put(("log", m)))
        self.pool.submit(dl.run, t)
        self._refresh_summary()

    def _row(self, t: Task):
        if t.status == "完成":
            bar = "━" * 10 + "  100%"
        elif t.percent:
            n = int(t.percent / 100 * 10)
            bar = "━" * n + "┄" * (10 - n) + f"  {t.percent:.0f}%"
        else:
            bar = ""
        key = t.status.split(" ")[0]
        status = f"{STATUS_ICON.get(key, '')} {t.status}".strip()
        return (engine.platform_label(t.platform), t.title or t.url, bar, status, t.speed)

    @staticmethod
    def _tag_for(t: Task) -> tuple:
        if t.status == "完成":
            return ("done",)
        if t.status in ("失败", "已取消"):
            return ("fail",)
        if t.status != "等待中":
            return ("busy",)
        return ()

    def _update_empty(self):
        """侧边栏“下载”上显示进行中的任务数。"""
        busy = sum(t.status not in ("完成", "失败", "已取消") for t in self.tasks.values())
        self.nav["download"].set_badge(str(busy) if busy else "")

    def _pump(self):
        changed = set()
        try:
            while True:
                kind, val = self.events.get_nowait()
                if kind == "log":
                    self.log(val)
                elif kind == "choices":
                    self._on_choices(*val)
                elif kind == "call":  # 后台线程要求在主线程里执行的界面更新
                    try:
                        val()
                    except tk.TclError:
                        pass
                else:
                    changed.add(val)
        except queue.Empty:
            pass
        for tid in changed:
            t = self.tasks.get(tid)
            if t and self.tree.exists(str(tid)):
                self.tree.item(str(tid), values=self._row(t), tags=self._tag_for(t))
        if changed:
            self._refresh_summary()
        self.root.after(150, self._pump)

    def _refresh_summary(self):
        ts = list(self.tasks.values())
        done = sum(t.status == "完成" for t in ts)
        fail = sum(t.status in ("失败", "已取消") for t in ts)
        self.summary.config(text=(f"{len(ts)} 个 · 完成 {done} · 失败 {fail} · 进行中 {len(ts) - done - fail}"
                                  if ts else ""))
        for btn, show in ((self.retry_btn, fail), (self.clear_btn, done)):
            if show and not btn.winfo_manager():
                btn.pack(side="right", padx=(8, 0))
            elif not show and btn.winfo_manager():
                btn.pack_forget()
        self._update_empty()

    def log(self, msg: str):
        self.logbox.config(state="normal")
        self.logbox.insert("end", msg + "\n")
        self.logbox.see("end")
        self.logbox.config(state="disabled")

    def _watch_clipboard(self):
        if self.clip_var.get():
            try:
                text = self.root.clipboard_get()
            except tk.TclError:
                text = ""
            if text and text != self.last_clip:
                self.last_clip = text
                known = {t.url for t in self.tasks.values()}
                for u in engine.extract_urls(text):
                    if u not in known and engine.detect_platform(u) != "other":
                        self.log(f"📋 检测到复制的链接，自动下载：{u}")
                        self.add_task(u)
        else:
            try:
                self.last_clip = self.root.clipboard_get()
            except tk.TclError:
                pass
        self.root.after(1000, self._watch_clipboard)

    def choose_dir(self):
        d = filedialog.askdirectory(initialdir=self.out_var.get())
        if d:
            self.out_var.set(d)
            self._persist()

    def _open_out(self):
        d = self.out_var.get()
        os.makedirs(d, exist_ok=True)
        open_path(d)

    def _selected(self) -> list[Task]:
        return [self.tasks[int(i)] for i in self.tree.selection() if int(i) in self.tasks]

    def _open_selected(self):
        for t in self._selected()[:1]:
            open_path(t.files[0] if t.files else self.out_var.get())

    def _retry(self, t: Task):
        if t.status not in ("失败", "已取消", "完成"):
            return
        t.status, t.percent, t.speed, t.error, t.cancelled = "等待中", 0, "", "", False
        t.files.clear()
        self.tree.item(str(t.id), values=self._row(t), tags=())
        self._submit(t)

    def _retry_selected(self):
        for t in self._selected():
            self._retry(t)

    def _retry_failed(self):
        for t in list(self.tasks.values()):
            if t.status in ("失败", "已取消"):
                self._retry(t)

    def _cancel_selected(self):
        for t in self._selected():
            t.cancelled = True

    def _copy_selected(self):
        self.root.clipboard_clear()
        self.root.clipboard_append("\n".join(t.url for t in self._selected()))
        self.last_clip = self.root.clipboard_get()

    def _remove_selected(self):
        for t in self._selected():
            t.cancelled = True
            self.tree.delete(str(t.id))
            self.tasks.pop(t.id, None)
        self._refresh_summary()

    def _clear_done(self):
        for t in list(self.tasks.values()):
            if t.status == "完成":
                self.tree.delete(str(t.id))
                self.tasks.pop(t.id)
        self._refresh_summary()

    def open_settings(self):
        """设置页（每次打开都重新读取当前设置）。"""
        f = self.pages["settings"]
        for w in f.winfo_children():
            w.destroy()
        head = ttk.Frame(f)
        head.pack(fill="x", pady=(0, 10))
        self._title(head, "设置").pack(side="left")
        ttk.Label(head, text="改动会自动保存", style="Sub.TLabel").pack(side="left", padx=12, pady=(8, 0))

        proxy = tk.StringVar(value=self.cfg.get("proxy", ""))
        browser = tk.StringVar(value=dict((v, k) for k, v in BROWSERS).get(self.cfg.get("cookies_browser", ""), "不使用"))
        cfile = tk.StringVar(value=self.cfg.get("cookies_file", ""))
        workers = tk.IntVar(value=int(self.cfg.get("workers", 2)))
        themes = [("跟随系统", "auto"), ("浅色", "light"), ("深色", "dark")]
        theme = tk.StringVar(value=dict((v, k) for k, v in themes).get(self.cfg.get("theme", "auto"), "跟随系统"))

        area = uiw.ScrollArea(f, self.t)
        area.pack(fill="both", expand=True)
        f = area.inner  # 下面各节都放进可以滚动的区域

        def section(title, note=""):
            box = ttk.Frame(f, padding=(0, 2, 0, 10))
            box.pack(fill="x")
            self._section(box, title).pack(anchor="w")
            if note:
                lab = ttk.Label(box, text=note, style="Sub.TLabel", wraplength=700, justify="left")
                lab.pack(anchor="w", fill="x", pady=(1, 0))
                lab.bind("<Configure>", lambda e, w=lab: w.configure(wraplength=max(300, e.width - 8)))
            body = ttk.Frame(box, padding=(0, 6, 0, 0))
            body.pack(fill="x")
            return body

        # —— 网站账号：B站 用自己的扫码登录；其他网站在独立的 Edge 窗口里扫码 ——
        import site_login
        body = section("网站账号", "用你自己的账号下载：B站大会员可下 4K；需要登录才能看的视频也能下载。"
                                   "登录信息只保存在这台电脑的软件文件夹里（data 文件夹）。不要把 data 文件夹发给别人，别人拿到就能登录你的账号。")
        box = tk.Frame(body, bg=self.t["card"], highlightthickness=1, highlightbackground=self.t["line"])
        box.pack(fill="x", expand=True)
        rows = [("bilibili", "B站", "大会员登录后可下 4K / 1080P 高码率；不登录最高约 1080P")] + \
               [(k, v["name"], v["gain"]) for k, v in site_login.SITES.items()]
        self._acct_widgets = {}
        for i, (key, name, gain) in enumerate(rows):
            if i:
                tk.Frame(box, bg=self.t["line"], height=1).pack(fill="x", padx=12)
            row = tk.Frame(box, bg=self.t["card"])
            row.pack(fill="x", padx=12, pady=8)
            tk.Label(row, text="●", fg=uiw.PLATFORM_COLORS.get(key, self.t["sub"]) if key not in ("douyin",)
                     else self.t["text"], bg=self.t["card"], font=(UI_FONT, 11)).pack(side="left")
            mid = tk.Frame(row, bg=self.t["card"])
            mid.pack(side="left", fill="x", expand=True, padx=(8, 0))
            top = tk.Frame(mid, bg=self.t["card"])
            top.pack(fill="x")
            tk.Label(top, text=name, bg=self.t["card"], fg=self.t["text"], font=(UI_FONT, 10, "bold")).pack(side="left")
            st = tk.Label(top, text="检查中…", bg=self.t["card"], fg=self.t["sub"], font=(UI_FONT, 9))
            st.pack(side="left", padx=10)
            tk.Label(mid, text=gain, bg=self.t["card"], fg=self.t["hint"], font=(UI_FONT, 8),
                     anchor="w").pack(fill="x")
            btn = ttk.Button(row, text="扫码登录", width=9)
            btn.pack(side="right")
            self._acct_widgets[key] = (st, btn)
        self._refresh_accounts()

        # —— 网络 ——
        body = section("代理", "YouTube、TikTok、X（推特）在国内需要代理。代理软件（如 Clash）开着“系统代理”时会自动使用，一般不用填。")
        ttk.Entry(body, textvariable=proxy, width=44).pack(side="left")
        ttk.Label(body, text="例如 http://127.0.0.1:7890", style="Sub.TLabel").pack(side="left", padx=10)

        # —— 其他网站的登录 ——
        body = section("其他网站的登录（高级）", "一般用不到：只有上面没列出的网站，下载需要登录的视频时才需要。新版 Chrome 读不出来，推荐 Firefox（读取前先关闭浏览器）。")
        row1 = ttk.Frame(body)
        row1.pack(fill="x")
        ttk.Label(row1, text="读取浏览器", width=10).pack(side="left")
        ttk.Combobox(row1, textvariable=browser, values=[k for k, _ in BROWSERS], state="readonly",
                     width=12).pack(side="left")
        row2 = ttk.Frame(body, padding=(0, 8, 0, 0))
        row2.pack(fill="x")
        ttk.Label(row2, text="cookies 文件", width=10).pack(side="left")
        ttk.Entry(row2, textvariable=cfile, width=40).pack(side="left")
        ttk.Button(row2, text="选择…", command=lambda: cfile.set(
            filedialog.askopenfilename(filetypes=[("cookies", "*.txt"), ("全部", "*.*")]) or cfile.get())
                   ).pack(side="left", padx=8)

        # —— 播放兼容 ——
        compats = [("自动（推荐）", "auto"), ("总是转成 H.264", "always"), ("从不转换", "never")]
        compat = tk.StringVar(value=dict((v, k) for k, v in compats).get(self.cfg.get("compat", "auto"), "自动（推荐）"))
        body = section("播放兼容", "最高画质有时是 H.265 / VP9 / AV1 编码，Windows 自带播放器要装扩展才能播。"
                                   "“自动”：这台电脑播放不了时，下载后转成 H.264。")
        ttk.Combobox(body, textvariable=compat, values=[k for k, _ in compats], state="readonly",
                     width=16).pack(side="left")

        # —— 下载与外观 ——
        body = section("下载与外观（重启软件后生效）")
        ttk.Label(body, text="同时下载").pack(side="left")
        ttk.Spinbox(body, from_=1, to=5, textvariable=workers, width=4).pack(side="left", padx=(8, 4))
        ttk.Label(body, text="个").pack(side="left", padx=(0, 28))
        ttk.Label(body, text="外观").pack(side="left")
        ttk.Combobox(body, textvariable=theme, values=[k for k, _ in themes], state="readonly",
                     width=10).pack(side="left", padx=8)

        ttk.Label(f, text=f"版本 {APP_VERSION}   ·   ffmpeg：{'已找到' if engine.find_ffmpeg() else '未找到（合并音视频需要它）'}",
                  style="Sub.TLabel").pack(anchor="w", pady=(4, 0))

        # 改了就自动保存（输入框停止输入半秒后保存），右上角提示一下
        saved = ttk.Label(head, text="", foreground=self.t["ok"])
        saved.pack(side="right")
        state = {"job": None}

        def save():
            state["job"] = None
            try:
                n = max(1, min(5, int(workers.get())))
            except (tk.TclError, ValueError):
                n = int(self.cfg.get("workers", 2))
            self.cfg.update(proxy=proxy.get().strip(), cookies_browser=dict(BROWSERS).get(browser.get(), ""),
                            cookies_file=cfile.get().strip(), workers=n,
                            theme=dict(themes).get(theme.get(), "auto"), compat=dict(compats).get(compat.get(), "auto"))
            self._persist()
            if saved.winfo_exists():
                saved.config(text="✓ 已自动保存")
                self.root.after(2000, lambda: saved.winfo_exists() and saved.config(text=""))

        def later(*_):
            if state["job"]:
                self.root.after_cancel(state["job"])
            state["job"] = self.root.after(600, save)

        for v in (proxy, browser, cfile, workers, theme, compat):
            v.trace_add("write", later)

    def _persist(self):
        self.cfg.update(out_dir=self.out_var.get().strip(), quality=dict(QUALITIES).get(self.q_var.get(), "best"),
                        playlist=self.pl_var.get(), watch_clipboard=self.clip_var.get(),
                        ask_quality=self.ask_var.get())
        save_config(self.cfg)

    def _on_close(self):
        busy = [t for t in self.tasks.values() if t.status not in ("完成", "失败", "已取消")]
        if busy and not messagebox.askyesno(APP_NAME, f"还有 {len(busy)} 个任务没下完，确定退出吗？"):
            return
        for t in busy:
            t.cancelled = True
        self._persist()
        self.root.destroy()
        os._exit(0)


def selftest(out_dir: str, report: str, urls: list[str]) -> None:
    """打包后自检：不开窗口，直接下载，把结果写到 report 文件（--windowed 程序没有控制台）。"""
    lines = [f"ffmpeg={engine.find_ffmpeg()}"]
    for i, u in enumerate(urls, 1):
        t = Task(id=i, url=u)
        Downloader(Options(out_dir=out_dir, quality="720"), lambda _t: None, lines.append).run(t)
        lines.append(f"RESULT {t.status} {t.files} {t.error}")
    Path(report).write_text("\n".join(lines), encoding="utf-8")


def main():
    if len(sys.argv) > 3 and sys.argv[1] == "--selftest":
        selftest(sys.argv[2], sys.argv[3], sys.argv[4:])
        return
    try:
        from ctypes import windll
        windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
