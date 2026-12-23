"""B站扫码登录：让下载使用用户自己的账号（大会员才能下 4K / 1080P 高码率 / HDR）。

流程和在 B站网页上扫码登录一样：生成二维码 → 用户用 B站 App 扫码并确认 → 拿到登录 cookies，
保存在本机 data\\cookies\\bilibili.txt（只在本机，不会上传；发布包也不会带这个文件）。
本软件不经手账号密码。
"""
from __future__ import annotations

import os
from http.cookiejar import MozillaCookieJar
from pathlib import Path

import requests

from engine import DESKTOP_UA, data_dir

COOKIE_FILE = Path(data_dir()) / "cookies" / "bilibili.txt"
_GEN = "https://passport.bilibili.com/x/passport-login/web/qrcode/generate"
_POLL = "https://passport.bilibili.com/x/passport-login/web/qrcode/poll"
_NAV = "https://api.bilibili.com/x/web-interface/nav"


def _session(proxy: str = "") -> requests.Session:
    s = requests.Session()
    s.trust_env = False  # B站在国内，直连
    s.headers.update({"User-Agent": DESKTOP_UA, "Referer": "https://www.bilibili.com/"})
    if proxy:
        s.proxies = {"http": proxy, "https": proxy}
    return s


def cookie_file() -> str | None:
    return str(COOKIE_FILE) if COOKIE_FILE.is_file() else None


def _load_jar() -> MozillaCookieJar | None:
    if not COOKIE_FILE.is_file():
        return None
    jar = MozillaCookieJar(str(COOKIE_FILE))
    jar.load(ignore_discard=True, ignore_expires=True)
    return jar


def account_info() -> dict:
    """{"login": bool, "name": 昵称, "vip": 是否大会员, "vip_label": "年度大会员"…}；查不到返回 login=False。"""
    jar = _load_jar()
    if jar is None:
        return {"login": False}
    s = _session()
    s.cookies.update(jar)
    try:
        d = s.get(_NAV, timeout=10).json()
    except Exception as e:
        return {"login": False, "error": f"网络错误：{e}"}
    data = d.get("data") or {}
    if not data.get("isLogin"):
        return {"login": False, "expired": True}
    vip = (data.get("vipStatus") == 1) or ((data.get("vip") or {}).get("status") == 1)
    label = ((data.get("vip_label") or {}).get("text") or (data.get("vip") or {}).get("label", {}).get("text") or "")
    return {"login": True, "name": data.get("uname", ""), "vip": bool(vip), "vip_label": label or ("大会员" if vip else "")}


def logout() -> None:
    try:
        COOKIE_FILE.unlink()
    except FileNotFoundError:
        pass


class QrLogin:
    """用法：url = q.start() → 把 url 画成二维码 → 每 1~2 秒 q.poll() 直到返回 "ok" / "expired" / "error"。"""

    def __init__(self):
        self.s = _session()
        self.key = ""

    def start(self) -> str:
        d = self.s.get(_GEN, timeout=10).json()
        if d.get("code") != 0:
            raise RuntimeError(d.get("message") or "生成二维码失败")
        self.key = d["data"]["qrcode_key"]
        return d["data"]["url"]

    def poll(self) -> tuple[str, str]:
        """返回 (状态, 说明)：waiting 未扫码 / scanned 已扫码待确认 / expired 二维码过期 / ok 登录成功 / error。"""
        d = self.s.get(_POLL, params={"qrcode_key": self.key}, timeout=10).json()
        data = d.get("data") or {}
        code = data.get("code")
        if code == 0:
            self._save()
            return "ok", "登录成功"
        if code == 86101:
            return "waiting", "请用 B站 App 扫码"
        if code == 86090:
            return "scanned", "已扫码，请在手机上点“确认登录”"
        if code == 86038:
            return "expired", "二维码已过期，请刷新"
        return "error", data.get("message") or d.get("message") or f"未知状态 {code}"

    def _save(self) -> None:
        COOKIE_FILE.parent.mkdir(parents=True, exist_ok=True)
        jar = MozillaCookieJar(str(COOKIE_FILE))
        for c in self.s.cookies:
            jar.set_cookie(c)
        jar.save(ignore_discard=True, ignore_expires=True)
        try:  # 只让当前用户能读（尽力而为）
            os.chmod(COOKIE_FILE, 0o600)
        except OSError:
            pass
