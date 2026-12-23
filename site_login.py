"""各网站扫码登录：打开一个独立的 Edge 窗口（单独的配置文件夹，不碰用户平时的浏览器），
用户在里面用手机 App 扫码登录，软件通过 Edge 的调试接口读出登录后的 cookies，存成 cookies.txt 给下载用。

登录状态只保存在本机 data\\cookies\\<网站>.txt 和 data\\browser\\<网站>\\，打包发布时不会带上。
"""
from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import time
from pathlib import Path
from typing import Callable

import requests

import engine

# 每个网站：登录页、cookie 所属域名、登录后才会出现的 cookie（出现任意一个就算登录成功）
SITES: dict[str, dict] = {
    "douyin": {"name": "抖音", "app": "抖音 App", "url": "https://www.douyin.com/", "tip": "先点窗口右上角的「登录」",
               "domains": ["douyin.com"], "login": ["sessionid_ss", "sessionid"],
               "gain": "一般不需要登录：4K 视频不登录也能下到 4K"},
    "xiaohongshu": {"name": "小红书", "app": "小红书 App", "url": "https://www.xiaohongshu.com/explore",
                    "tip": "登录框没有自动弹出的话，点左侧的「登录」",
                    "domains": ["xiaohongshu.com"], "login": [],
                    # 登录时会换一个新的 web_session（游客也有一个）：值变了就算登录成功
                    "changes": ["web_session"], "save_on_close": True,
                    # 小红书没有“登录后才有”的 cookie，读页面自己的登录状态
                    "js_check": "(()=>{try{const v=window.__INITIAL_STATE__.user.loggedIn;"
                                "return !!(v&&(v._value!==undefined?v._value:(v.value!==undefined?v.value:v)))}"
                                "catch(e){return false}})()",
                    "gain": "登录后可以下载需要登录才能看的笔记"},
    "kuaishou": {"name": "快手", "app": "快手 App", "url": "https://www.kuaishou.com/", "tip": "先点窗口右上角的「登录」",
                 "domains": ["kuaishou.com"], "login": ["userId"],
                 "gain": "登录后可以下载需要登录才能看的视频"},
    "weibo": {"name": "微博", "app": "微博 App", "url": "https://passport.weibo.com/sso/signin?entry=miniblog&source=miniblog",
              "domains": ["weibo.com", "weibo.cn", "sina.com.cn"], "login": ["SSOLoginState", "ALF"],
              "gain": "登录后可以下载需要登录才能看的视频"},
    "youtube": {"name": "YouTube", "app": "谷歌账号（需要代理）",
                "url": "https://accounts.google.com/ServiceLogin?service=youtube&continue=https://www.youtube.com/",
                "domains": ["youtube.com", "google.com"], "login": [],
                "login_on": ("youtube.com", ["SID", "__Secure-3PSID"]),
                "gain": "需要代理。登录后可以下载会员、年龄限制的视频；普通 4K 视频不用登录"},
}


def cookie_dir() -> Path:
    p = Path(engine.data_dir()) / "cookies"
    p.mkdir(parents=True, exist_ok=True)
    return p


def cookie_file(site: str) -> str | None:
    p = cookie_dir() / f"{site}.txt"
    return str(p) if p.is_file() else None


def _profile_dir(site: str) -> Path:
    return Path(engine.data_dir()) / "browser" / site


def status(site: str) -> dict:
    """{"login": bool, "since": "2026-12-17"}"""
    p = cookie_file(site)
    if not p:
        return {"login": False}
    return {"login": True, "since": time.strftime("%Y-%m-%d", time.localtime(os.path.getmtime(p)))}


def logout(site: str) -> None:
    """删掉保存的登录状态和这个网站专用的浏览器文件夹。"""
    p = cookie_file(site)
    if p:
        os.remove(p)
    shutil.rmtree(_profile_dir(site), ignore_errors=True)


def find_edge() -> str | None:
    """Windows 10/11 自带 Edge；没有的话用 Chrome。"""
    cands = []
    for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles"), os.environ.get("LOCALAPPDATA")):
        if base:
            cands += [os.path.join(base, "Microsoft", "Edge", "Application", "msedge.exe"),
                      os.path.join(base, "Google", "Chrome", "Application", "chrome.exe")]
    try:
        import winreg
        for name in ("msedge.exe", "chrome.exe"):
            for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
                try:
                    with winreg.OpenKey(root, rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{name}") as k:
                        cands.append(winreg.QueryValue(k, None))
                except OSError:
                    pass
    except ImportError:
        pass
    return next((c for c in cands if c and os.path.isfile(c)), None)


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _domain_ok(cookie_domain: str, domains: list[str]) -> bool:
    d = cookie_domain.lstrip(".").lower()
    return any(d == x or d.endswith("." + x) for x in domains)


def is_logged_in(site: str, cookies: list[dict]) -> bool:
    cfg = SITES[site]
    if cfg.get("login_on"):
        dom, names = cfg["login_on"]
        return any(c["name"] in names and _domain_ok(c["domain"], [dom]) for c in cookies)
    names = cfg["login"]
    return bool(names) and any(c["name"] in names and _domain_ok(c["domain"], cfg["domains"]) for c in cookies)


def write_cookies(site: str, cookies: list[dict]) -> str:
    """存成 yt-dlp / requests 都能读的 Netscape cookies.txt。会话 cookie 给 30 天有效期，免得读取时被丢掉。"""
    cfg = SITES[site]
    keep = [c for c in cookies if c.get("name") and _domain_ok(c["domain"], cfg["domains"])]
    soon = int(time.time()) + 30 * 86400
    # 注释只用英文：Python 自带的读取器在中文 Windows 上按 GBK 打开文件，中文会读出错
    lines = ["# Netscape HTTP Cookie File", f"# {site} login saved by the video downloader. Do not share this file.", ""]
    for c in keep:
        dom = c["domain"]
        exp = int(c.get("expires") or 0)
        if exp <= 0 or c.get("session"):
            exp = soon
        lines.append("\t".join([dom, "TRUE" if dom.startswith(".") else "FALSE", c.get("path") or "/",
                                "TRUE" if c.get("secure") else "FALSE", str(exp), c["name"], c["value"]]))
    path = cookie_dir() / f"{site}.txt"
    tmp = path.with_suffix(".tmp")
    tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.replace(tmp, path)
    return str(path)


class BrowserLogin:
    """开一个登录窗口，等用户登录。用法：
        bl = BrowserLogin("douyin"); bl.start()
        while True: state = bl.poll()   # "waiting" / "done" / "closed"
        bl.finish()  # 用户点“我已登录”时：不管有没有检测到，都把当前 cookies 存下来
    """

    def __init__(self, site: str, headless: bool = False):
        self.site, self.headless = site, headless
        self.port = _free_port()
        self.proc: subprocess.Popen | None = None
        self.cookies: list[dict] = []
        self.first: dict[str, str] = {}  # 打开窗口时这些 cookie 的值（用来判断“登录后换了新值”）
        self.changed = False

    def start(self) -> None:
        edge = find_edge()
        if not edge:
            raise RuntimeError("没找到 Microsoft Edge 浏览器（Windows 10/11 自带，可能被卸载了）。请先安装 Edge 再登录。")
        prof = _profile_dir(self.site)
        prof.mkdir(parents=True, exist_ok=True)
        args = [edge, f"--user-data-dir={prof}", f"--remote-debugging-port={self.port}",
                "--remote-allow-origins=http://127.0.0.1", "--no-first-run", "--no-default-browser-check",
                "--disable-sync", "--window-size=1000,780"]
        if self.headless:
            args += ["--headless=new", SITES[self.site]["url"]]
        else:
            args.append(f"--app={SITES[self.site]['url']}")
        env = dict(os.environ)
        if self.site == "youtube":  # 谷歌在国内要走代理：沿用系统代理（Clash 等开着时）
            proxy = engine.system_proxy()
            if proxy:
                args.append(f"--proxy-server={proxy}")
        self.proc = subprocess.Popen(args, env=env)

    def _ws_url(self) -> str | None:
        try:
            r = requests.get(f"http://127.0.0.1:{self.port}/json/version", timeout=2,
                             proxies={"http": "", "https": ""})
            return r.json().get("webSocketDebuggerUrl")
        except Exception:
            return None

    def read_cookies(self) -> list[dict] | None:
        url = self._ws_url()
        if not url:
            return None
        from websockets.sync.client import connect
        with connect(url, open_timeout=5, max_size=None, proxy=None) as ws:
            ws.send(json.dumps({"id": 1, "method": "Storage.getCookies"}))
            deadline = time.time() + 5
            while time.time() < deadline:
                msg = json.loads(ws.recv(timeout=5))
                if msg.get("id") == 1:
                    return (msg.get("result") or {}).get("cookies") or []
        return None

    def page_eval(self, expr: str):
        """在登录窗口当前页面里执行一段脚本，返回结果（失败返回 None）。"""
        try:
            pages = requests.get(f"http://127.0.0.1:{self.port}/json/list", timeout=2,
                                 proxies={"http": "", "https": ""}).json()
        except Exception:
            return None
        doms = SITES[self.site]["domains"]
        page = next((p for p in pages if p.get("type") == "page" and any(d in p.get("url", "") for d in doms)), None)
        if not page or not page.get("webSocketDebuggerUrl"):
            return None
        from websockets.sync.client import connect
        try:
            with connect(page["webSocketDebuggerUrl"], open_timeout=5, proxy=None) as ws:
                ws.send(json.dumps({"id": 2, "method": "Runtime.evaluate",
                                    "params": {"expression": expr, "returnByValue": True}}))
                deadline = time.time() + 5
                while time.time() < deadline:
                    msg = json.loads(ws.recv(timeout=5))
                    if msg.get("id") == 2:
                        return ((msg.get("result") or {}).get("result") or {}).get("value")
        except Exception:
            return None
        return None

    def running(self) -> bool:
        return bool(self.proc and self.proc.poll() is None)

    def poll(self) -> str:
        if not self.running():
            # 检测不到登录标记的网站：用户登录后自己关掉了窗口，就把最后读到的 cookies 存下来
            if SITES[self.site].get("save_on_close") and self.changed and self.cookies:
                write_cookies(self.site, self.cookies)
                return "done"
            return "closed"
        try:
            cookies = self.read_cookies()
        except Exception:
            cookies = None
        if cookies is not None:
            self.cookies = cookies
            for name in SITES[self.site].get("changes", []):
                val = next((c["value"] for c in cookies if c["name"] == name
                            and _domain_ok(c["domain"], SITES[self.site]["domains"])), None)
                if val and name not in self.first:
                    self.first[name] = val
                elif val and val != self.first.get(name):
                    self.changed = True
            js = SITES[self.site].get("js_check")
            if is_logged_in(self.site, cookies) or self.changed or (js and self.page_eval(js) is True):
                write_cookies(self.site, cookies)
                return "done"
        return "waiting"

    def finish(self) -> bool:
        """把当前 cookies 存下来（检测不到登录标记的网站，由用户点“我已登录”确认）。"""
        try:
            cookies = self.read_cookies() or self.cookies
        except Exception:
            cookies = self.cookies
        if not cookies:
            return False
        write_cookies(self.site, cookies)
        return True

    def close(self) -> None:
        url = self._ws_url() if self.running() else None
        if url:
            try:
                from websockets.sync.client import connect
                with connect(url, open_timeout=3, proxy=None) as ws:
                    ws.send(json.dumps({"id": 9, "method": "Browser.close"}))
            except Exception:
                pass
        if self.proc:
            try:
                self.proc.wait(timeout=5)
            except Exception:
                self.proc.kill()


def run_login(site: str, on_state: Callable[[str], None], stop: Callable[[], bool]) -> str:
    """后台线程里用：一直等到登录成功、窗口被关掉或 stop() 为真。返回 "done" / "closed" / "stopped"。"""
    bl = BrowserLogin(site)
    bl.start()
    on_state("waiting")
    try:
        while True:
            if stop():
                return "stopped"
            st = bl.poll()
            if st != "waiting":
                return st
            time.sleep(1.5)
    finally:
        bl.close()


EDGE_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
           "Chrome/131.0.0.0 Safari/537.36 Edg/131.0.0.0")


def browser_fetch_json(site: str, page_url: str, match: str, timeout: float = 40,
                       log: Callable[[str], None] | None = None) -> dict | None:
    """用这个网站登录过的 Edge 文件夹，在后台（不显示窗口）打开一个网页，抓下网页自己发出的某个接口的返回内容（JSON）。
    网页的请求签名由浏览器自己完成，软件不用破解任何算法。每一步写进 log，方便排查。"""
    say = log or (lambda m: None)
    if not cookie_file(site):
        say("没有登录")
        return None
    edge = find_edge()
    if not edge:
        say("没找到 Edge")
        return None
    from websockets.sync.client import connect
    port = _free_port()
    prof = _profile_dir(site)
    # 不显示窗口；身份写成普通 Edge（无头浏览器默认的身份会被网站识别出来）
    proc = subprocess.Popen([edge, f"--user-data-dir={prof}", f"--remote-debugging-port={port}",
                             "--remote-allow-origins=http://127.0.0.1", "--no-first-run", "--no-default-browser-check",
                             "--disable-sync", "--mute-audio", "--headless=new", f"--user-agent={EDGE_UA}",
                             "--window-size=1280,800", "about:blank"])
    seen: list[str] = []
    try:
        page = None
        end = time.time() + 20
        while time.time() < end and not page:
            time.sleep(0.4)
            if proc.poll() is not None:
                say(f"Edge 启动后马上退出了（退出码 {proc.returncode}），可能是登录窗口还开着")
                return None
            try:
                pages = requests.get(f"http://127.0.0.1:{port}/json/list", timeout=2,
                                     proxies={"http": "", "https": ""}).json()
                page = next((p for p in pages if p.get("type") == "page" and p.get("webSocketDebuggerUrl")), None)
            except Exception:
                pass
        if not page:
            say("连不上后台 Edge")
            return None
        with connect(page["webSocketDebuggerUrl"], open_timeout=5, max_size=None, proxy=None) as ws:
            ws.send(json.dumps({"id": 1, "method": "Network.enable",
                                "params": {"maxResourceBufferSize": 50_000_000, "maxTotalBufferSize": 200_000_000}}))
            ws.send(json.dumps({"id": 2, "method": "Page.navigate", "params": {"url": page_url}}))
            want, asked = set(), {}
            end = time.time() + timeout
            n = 10
            while time.time() < end:
                try:
                    msg = json.loads(ws.recv(timeout=max(0.5, end - time.time())))
                except TimeoutError:
                    break
                m = msg.get("method")
                if m == "Network.responseReceived":
                    resp = msg["params"]["response"]
                    url = resp.get("url", "")
                    if msg["params"].get("type") == "Document":
                        seen.append(f"页面 {resp.get('status')} {url[:80]}")
                    if match in url:
                        seen.append(f"接口 {resp.get('status')}")
                        want.add(msg["params"]["requestId"])
                elif m == "Network.loadingFinished" and msg["params"]["requestId"] in want:
                    n += 1
                    asked[n] = msg["params"]["requestId"]
                    ws.send(json.dumps({"id": n, "method": "Network.getResponseBody",
                                        "params": {"requestId": msg["params"]["requestId"]}}))
                elif msg.get("id") in asked:
                    if msg.get("error"):
                        seen.append(f"读取失败 {msg['error'].get('message', '')[:60]}")
                        continue
                    res = msg.get("result") or {}
                    body = res.get("body") or ""
                    if res.get("base64Encoded"):
                        import base64
                        body = base64.b64decode(body).decode("utf-8", "replace")
                    try:
                        data = json.loads(body)
                    except ValueError:
                        seen.append(f"内容不是 JSON（{len(body)} 字节）")
                        continue
                    if data:
                        say("拿到了网页版数据")
                        return data
                    seen.append("内容为空")
        say("超时没拿到：" + ("；".join(seen[-6:]) if seen else "页面没有发出这个请求"))
        return None
    except Exception as e:
        say(f"出错：{type(e).__name__} {str(e)[:120]}；" + "；".join(seen[-4:]))
        return None
    finally:
        try:
            ws_url = requests.get(f"http://127.0.0.1:{port}/json/version", timeout=2,
                                  proxies={"http": "", "https": ""}).json()["webSocketDebuggerUrl"]
            with connect(ws_url, open_timeout=3, proxy=None) as bws:
                bws.send(json.dumps({"id": 99, "method": "Browser.close"}))
        except Exception:
            pass
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()
