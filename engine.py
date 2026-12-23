"""下载引擎：识别链接所属平台，分派给专用解析器或 yt-dlp。

与界面无关，界面只通过回调 (on_update, on_log) 拿进度。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Callable
from urllib.parse import urlparse, parse_qs

import requests

URL_RE = re.compile(r"https?://[^\s<>\"'，。！？、；（）()【】\[\]{}]+", re.I)

DESKTOP_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
MOBILE_UA = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/17.5 Mobile/15E148 Safari/604.1"
)

PLATFORMS = {
    "youtube": ("YouTube", ("youtube.com", "youtu.be")),
    "bilibili": ("B站", ("bilibili.com", "b23.tv")),
    "xiaohongshu": ("小红书", ("xiaohongshu.com", "xhslink.com")),
    "douyin": ("抖音", ("douyin.com", "iesdouyin.com")),
    "weixin": ("视频号", ("channels.weixin.qq.com", "weixin.qq.com/sph")),
    "weibo": ("微博", ("weibo.com", "weibo.cn")),
    "kuaishou": ("快手", ("kuaishou.com", "chenzhongtech.com")),
    "tiktok": ("TikTok", ("tiktok.com",)),
    "twitter": ("X/推特", ("twitter.com", "x.com")),
}

WEIXIN_HELP = "此版本不支持微信视频号链接。"


class FriendlyError(Exception):
    """给用户看的错误（不打印堆栈）。"""


def extract_urls(text: str) -> list[str]:
    """从分享文案里把链接抠出来（小红书/抖音分享文本里夹着中文）。"""
    seen, out = set(), []
    for m in URL_RE.finditer(text or ""):
        u = m.group(0).rstrip(".,;:!?…")
        if u not in seen:
            seen.add(u)
            out.append(u)
    return out


def detect_platform(url: str) -> str:
    low = url.lower()
    for key, (_, hosts) in PLATFORMS.items():
        if any(h in low for h in hosts):
            return key
    return "other"


def platform_label(key: str) -> str:
    return PLATFORMS.get(key, ("其他网站",))[0]


def safe_name(name: str, limit: int = 80) -> str:
    name = re.sub(r"[\\/:*?\"<>|\r\n\t]+", " ", name or "").strip(" .")
    name = re.sub(r"\s+", " ", name)
    return (name[:limit].rstrip(" .") or "未命名")


def app_dir() -> str:
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


_DATA_DIR: str | None = None


def _writable(d: str) -> bool:
    try:
        os.makedirs(d, exist_ok=True)
        probe = os.path.join(d, ".write_test")
        with open(probe, "w") as f:
            f.write("ok")
        os.remove(probe)
        return True
    except OSError:
        return False


def data_dir() -> str:
    """存设置和登录状态的文件夹：优先程序旁边的 data\\，写不进去再换别的位置。"""
    global _DATA_DIR
    if _DATA_DIR:
        return _DATA_DIR
    import tempfile
    cands = [os.environ.get("VDL_DATA_DIR") or "", os.path.join(app_dir(), "data")]
    if os.environ.get("LOCALAPPDATA"):
        cands.append(os.path.join(os.environ["LOCALAPPDATA"], "WannengVideoDownloader"))
    cands += [os.path.join(os.path.expanduser("~"), ".wanneng_video_downloader"),
              os.path.join(tempfile.gettempdir(), "WannengVideoDownloader")]
    for d in cands:
        if d and _writable(d):
            _DATA_DIR = d
            return d
    raise OSError("找不到可以写入的文件夹来保存设置和登录状态")


def find_ffmpeg() -> str | None:
    for base in (os.path.join(app_dir(), "ffmpeg"), app_dir(), os.path.join(app_dir(), "bin"),
                 getattr(sys, "_MEIPASS", "")):
        if base:
            p = os.path.join(base, "ffmpeg.exe")
            if os.path.isfile(p):
                return p
    return shutil.which("ffmpeg")


def system_proxy() -> str:
    """读取 Windows“设置 → 代理”里开启的手动代理（Clash 等开系统代理时会写这里）。"""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Internet Settings") as k:
            if not winreg.QueryValueEx(k, "ProxyEnable")[0]:
                return ""
            server = str(winreg.QueryValueEx(k, "ProxyServer")[0]).strip()
    except OSError:
        return ""
    if "=" in server:  # 形如 http=127.0.0.1:7890;https=127.0.0.1:7890
        parts = dict(p.split("=", 1) for p in server.split(";") if "=" in p)
        server = parts.get("https") or parts.get("http") or ""
    if server and "://" not in server:
        server = "http://" + server
    return server


@dataclass
class Options:
    out_dir: str
    quality: str = "best"          # best / 1080 / 720 / 480 / audio
    proxy: str = ""
    cookies_browser: str = ""      # "" / firefox / edge / chrome
    cookies_file: str = ""
    playlist: bool = False
    compat: str = "auto"           # 播放兼容：auto（这台电脑播不了才转 H.264）/ always / never


@dataclass
class Task:
    id: int
    url: str
    platform: str = "other"
    title: str = ""
    status: str = "等待中"
    percent: float = 0.0
    speed: str = ""
    files: list = field(default_factory=list)
    error: str = ""
    cancelled: bool = False
    choice: dict = field(default_factory=dict)  # 用户选的清晰度（probe() 返回的某一项）；空 = 按默认画质
    thumb: str = ""        # 封面图地址（界面显示用）
    duration: float = 0    # 时长（秒）
    total: int = 0         # 文件大小（字节，下载时才知道）


UpdateCB = Callable[[Task], None]
LogCB = Callable[[str], None]


def _fmt_speed(bps: float | None) -> str:
    if not bps:
        return ""
    for unit in ("B/s", "KB/s", "MB/s", "GB/s"):
        if bps < 1024:
            return f"{bps:.1f} {unit}"
        bps /= 1024
    return f"{bps:.1f} TB/s"


class Downloader:
    def __init__(self, opts: Options, on_update: UpdateCB, on_log: LogCB):
        self.opts = opts
        if not opts.proxy:
            opts.proxy = system_proxy()
        self.on_update = on_update
        self.log = on_log
        self.ffmpeg = find_ffmpeg()

    # ---------- 公共入口 ----------
    def run(self, task: Task) -> None:
        task.platform = detect_platform(task.url)
        try:
            try:
                os.makedirs(self.opts.out_dir, exist_ok=True)
            except OSError as e:
                raise FriendlyError(f"无法创建保存目录 {self.opts.out_dir}：{e}")
            task.status = "解析中"
            self.on_update(task)
            if task.platform == "weixin":
                raise FriendlyError(WEIXIN_HELP)
            special = {"xiaohongshu": self._xiaohongshu, "douyin": self._douyin}.get(task.platform)
            if special and self.opts.quality != "audio":
                first_err = None
                for attempt in range(2):  # 小红书/抖音偶尔会拒绝一次，重试一下
                    try:
                        special(task)
                        first_err = None
                        break
                    except FriendlyError:
                        raise
                    except Exception as e:
                        first_err = e
                        task.files.clear()
                        if task.cancelled:
                            raise
                        time.sleep(1.5)
                if first_err is not None:  # 专用解析失败 -> 回退 yt-dlp
                    self.log(f"[{platform_label(task.platform)}] 第一种方式没下成（{str(first_err)[:120]}），换备用方式再试")
                    try:
                        self._ytdlp(task)
                    except Exception as e2:
                        if task.cancelled:
                            raise
                        raise FriendlyError(_special_hint(task, first_err, e2))
            else:
                self._ytdlp(task)
            self._ensure_compatible(task)
            task.status, task.percent, task.speed = "完成", 100.0, ""
            self.log(f"✔ 完成：{task.title or task.url}")
            for f in task.files:
                self.log(f"   → {f}")
        except Exception as e:
            task.status = "已取消" if task.cancelled else "失败"
            task.error = str(e) if isinstance(e, FriendlyError) else _explain(e, task.platform)
            task.speed = ""
            self.log(f"✘ {task.status}：{task.url}\n   {task.error}")
        self.on_update(task)

    # ---------- HTTP ----------
    def _session(self, ua: str = DESKTOP_UA, platform: str = "") -> requests.Session:
        s = requests.Session()
        s.headers.update({"User-Agent": ua, "Accept-Language": "zh-CN,zh;q=0.9"})
        if self.opts.proxy:
            s.proxies = {"http": self.opts.proxy, "https": self.opts.proxy}
        login = site_cookie(platform)  # 用户在“设置 → 网站账号”里扫码登录过这个网站
        if login or (self.opts.cookies_file and os.path.isfile(self.opts.cookies_file)):
            from http.cookiejar import MozillaCookieJar
            jar = MozillaCookieJar(login or self.opts.cookies_file)
            try:
                jar.load(ignore_discard=True, ignore_expires=True)
                s.cookies.update(jar)
            except Exception:
                pass
        elif self.opts.cookies_browser:
            try:
                from yt_dlp.cookies import load_cookies
                for c in load_cookies(None, (self.opts.cookies_browser,), None):
                    s.cookies.set_cookie(c)
            except Exception as e:
                self.log(f"   ⚠ 读取 {self.opts.cookies_browser} cookies 失败：{e}")
        return s

    def _fetch_file(self, s: requests.Session, url: str, path: str, task: Task,
                    referer: str, part: tuple[int, int] = (1, 1)) -> str:
        idx, total_parts = part
        with s.get(url, stream=True, timeout=30, headers={"Referer": referer}) as r:
            r.raise_for_status()
            if not os.path.splitext(path)[1]:
                ctype = r.headers.get("Content-Type", "")
                ext = ".mp4" if "video" in ctype else ".webp" if "webp" in ctype else \
                      ".png" if "png" in ctype else ".jpg"
                path += ext
            path = _unique(path)
            total = int(r.headers.get("Content-Length") or 0)
            if total and total_parts == 1:
                task.total = total
            done, t0, last = 0, time.time(), 0.0
            tmp = path + ".part"
            with open(tmp, "wb") as f:
                for chunk in r.iter_content(256 * 1024):
                    if task.cancelled:
                        f.close()
                        os.remove(tmp)
                        raise FriendlyError("已取消")
                    f.write(chunk)
                    done += len(chunk)
                    now = time.time()
                    if now - last > 0.3:
                        last = now
                        frac = done / total if total else 0
                        task.percent = ((idx - 1) + frac) / total_parts * 100
                        task.speed = _fmt_speed(done / max(now - t0, 1e-3))
                        task.status = "下载中" if total_parts == 1 else f"下载中 {idx}/{total_parts}"
                        self.on_update(task)
            os.replace(tmp, path)
        task.files.append(path)
        return path

    # ---------- 小红书 ----------
    def _xhs_note(self, s, url: str) -> dict:
        r = s.get(url, timeout=20, allow_redirects=True)
        r.raise_for_status()
        m = re.search(r"window\.__INITIAL_STATE__\s*=\s*(\{.*?\})\s*</script>", r.text, re.S)
        if not m:
            if "login" in r.url or "website-login" in r.url:
                raise FriendlyError("小红书要求登录：请在“设置 → 网站账号”里扫码登录小红书后重试")
            raise RuntimeError("页面里没找到笔记数据")
        data = _loads_js(m.group(1))
        for v in (data.get("note", {}).get("noteDetailMap") or {}).values():
            if isinstance(v, dict) and v.get("note"):
                return v["note"]
        raise RuntimeError("笔记不存在或需要登录")

    @staticmethod
    def _xhs_title(note: dict) -> str:
        title = note.get("title") or (note.get("desc") or "")[:40] or note.get("noteId", "小红书笔记")
        author = (note.get("user") or {}).get("nickname", "")
        return safe_name(f"{title}" + (f" - {author}" if author else ""))

    @staticmethod
    def _xhs_streams(note: dict) -> list[tuple]:
        """(编码, 宽, 高, 大小, fps, [地址…])，分辨率从高到低；同一分辨率 h264 优先（兼容性最好）。"""
        stream = ((note.get("video") or {}).get("media") or {}).get("stream") or {}
        out = []
        for codec in ("h264", "h265", "av1", "h266"):
            for item in stream.get(codec) or []:
                urls = [u for u in [item.get("masterUrl")] + list(item.get("backupUrls") or []) if u]
                if urls:
                    out.append((codec, item.get("width") or 0, item.get("height") or 0, item.get("size") or 0,
                                item.get("fps") or 0, urls))
        order = {"h264": 0, "h265": 1, "av1": 2, "h266": 3}
        out.sort(key=lambda c: (-(min(c[1], c[2]) if c[1] and c[2] else c[2]), order[c[0]], -c[3]))
        return out

    def _xiaohongshu(self, task: Task) -> None:
        s = self._session(platform="xiaohongshu")
        note = self._xhs_note(s, task.url)
        task.title = self._xhs_title(note)
        self.on_update(task)
        base = os.path.join(self.opts.out_dir, task.title)

        if note.get("type") == "video" or note.get("video"):
            streams = self._xhs_streams(note)
            q = self.opts.quality
            if q.isdigit():  # 主界面选了 1080p/720p…：不超过它的排前面
                side = lambda c: min(c[1], c[2]) if c[1] and c[2] else c[2]  # noqa: E731
                streams.sort(key=lambda c: 0 < side(c) <= int(q), reverse=True)
            if streams and task.choice.get("kind") != "urls":
                c = streams[0]
                task.choice = {"label": res_label(c[1], c[2])}
                self.log(f"   小红书画质：{res_label(c[1], c[2])}（{c[1]}×{c[2]} · {c[0].upper()}）")
            cands = [(c[0], c[2], u) for c in streams for u in c[5]]
            if task.choice.get("kind") == "urls":  # 用户选了某个清晰度：先试它
                cands = [("chosen", 0, u) for u in task.choice["value"]] + cands
            if not cands:
                raise RuntimeError("没找到视频地址")
            err = None
            for _, _, u in cands[:6]:
                try:
                    self._fetch_file(s, u, base + ".mp4", task, "https://www.xiaohongshu.com/")
                    return
                except FriendlyError:
                    raise
                except Exception as e:
                    err = e
            raise RuntimeError(f"视频下载失败：{err}")

        images = note.get("imageList") or []
        if not images:
            raise RuntimeError("笔记里没有视频也没有图片")
        n = len(images)
        for i, img in enumerate(images, 1):
            u = img.get("urlDefault") or img.get("url") or ""
            for info in img.get("infoList") or []:
                if info.get("imageScene") in ("WB_DFT", "CRD_WM_WEBP") and info.get("url"):
                    u = u or info["url"]
            if u.startswith("//"):
                u = "https:" + u
            self._fetch_file(s, u, f"{base}_{i:02d}", task, "https://www.xiaohongshu.com/", (i, n))

    # ---------- 抖音 ----------
    def _douyin_item(self, s, url: str) -> tuple[dict, str, str]:
        vid = _douyin_id(url)
        if not vid:
            r = s.get(url, timeout=20, allow_redirects=True)
            vid = _douyin_id(r.url)
        if not vid:
            raise RuntimeError("链接里找不到作品 ID")
        page = f"https://www.iesdouyin.com/share/video/{vid}/"
        r = s.get(page, timeout=20)
        r.raise_for_status()
        m = re.search(r"window\._ROUTER_DATA\s*=\s*(\{.*?\})\s*</script>", r.text, re.S)
        if not m:
            raise RuntimeError("分享页里没找到作品数据")
        data = json.loads(m.group(1))
        for v in (data.get("loaderData") or {}).values():
            items = ((v or {}).get("videoInfoRes") or {}).get("item_list") if isinstance(v, dict) else None
            if items:
                return items[0], page, vid
        raise RuntimeError("作品不存在、已删除或仅自己可见")

    @staticmethod
    def _douyin_title(item: dict, vid: str) -> str:
        author = (item.get("author") or {}).get("nickname", "")
        return safe_name((item.get("desc") or vid) + (f" - {author}" if author else ""))

    # ---------- 播放兼容：H.265/VP9/AV1 → H.264 ----------
    def _ensure_compatible(self, task: Task) -> None:
        if self.opts.compat == "never" or not self.ffmpeg or task.cancelled:
            return
        for i, path in enumerate(list(task.files)):
            if not path.lower().endswith((".mp4", ".mkv", ".webm", ".mov")) or not os.path.isfile(path):
                continue
            info = media_info(path, self.ffmpeg)
            codec = _codec_name(info.get("codec", ""))
            if not codec or codec == "H.264":
                continue
            if self.opts.compat == "auto" and system_can_play(codec):
                continue
            why = "这台电脑没装它的解码扩展" if self.opts.compat == "auto" else "设置里选了总是转换"
            self.log(f"   视频是 {codec} 编码，{why}，正在转成 H.264（画质基本不变，需要一点时间）…")
            try:
                task.files[i] = self._to_h264(task, path, info)
                self.log("   已转成 H.264，所有播放器都能打开")
            except Exception as e:
                if task.cancelled:
                    raise
                self.log(f"   ⚠ 转码没成功，保留原文件（{codec}，可以用 PotPlayer / VLC 播放）：{str(e)[:150]}")

    def _to_h264(self, task: Task, path: str, info: dict) -> str:
        enc = h264_encoder(self.ffmpeg)
        if not enc:
            raise RuntimeError("没有可用的 H.264 编码器")
        # 换编码会损失一点点画质，码率给到原来的 2 倍左右来弥补（H.264 压缩效率比 H.265/AV1 低）
        side = min(info.get("width") or 0, info.get("height") or 0)
        floor = 20000 if side >= 2000 else 10000 if side >= 1400 else 6000 if side >= 1000 else 3500
        kbps = max(floor, int((info.get("kbps") or 0) * 2))
        out = os.path.splitext(path)[0] + ".h264-tmp.mp4"
        audio = ["-c:a", "copy"] if info.get("audio") in ("aac", "mp3") else ["-c:a", "aac", "-b:a", "192k"]
        cmd = [self.ffmpeg, "-hide_banner", "-y", "-i", path, "-map", "0:v:0", "-map", "0:a?",
               "-c:v", enc, "-b:v", f"{kbps}k", "-maxrate", f"{int(kbps * 1.5)}k", "-bufsize", f"{kbps * 2}k",
               "-pix_fmt", "yuv420p", *audio, "-movflags", "+faststart", "-progress", "pipe:1", "-nostats", out]
        task.status, task.percent, task.speed = "转码中", 0.0, ""
        self.on_update(task)
        dur = info.get("duration") or task.duration or 0
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=_NO_WINDOW)
        import threading
        errbuf = []
        threading.Thread(target=lambda: errbuf.append(p.stderr.read()), daemon=True).start()
        for line in p.stdout:
            if task.cancelled:
                p.kill()
                break
            if line.startswith(b"out_time_us=") and dur:
                try:
                    task.percent = min(99.0, int(line.split(b"=")[1]) / 1e6 / dur * 100)
                    self.on_update(task)
                except ValueError:
                    pass
        p.wait()
        if task.cancelled or p.returncode != 0 or not os.path.isfile(out):
            try:
                os.remove(out)
            except OSError:
                pass
            if task.cancelled:
                raise RuntimeError("已取消")
            tail = (errbuf[0] if errbuf else b"").decode("utf-8", "replace").strip().splitlines()[-1:]
            raise RuntimeError(tail[0] if tail else f"ffmpeg 退出码 {p.returncode}")
        final = os.path.splitext(path)[0] + ".mp4"
        os.replace(out, final)
        if final != path:
            os.remove(path)
        task.total = os.path.getsize(final)
        return final

    def _douyin_web_variants(self, vid: str) -> list[dict]:
        """登录后：在屏幕外用登录过的 Edge 打开网页版视频页，读出网页版播放器的全部档位。"""
        try:
            import site_login
            self.log("   抖音（已登录）：分享链接给的画质比作者上传的低，正在后台打开网页版查更高画质…")
            data = site_login.browser_fetch_json("douyin", f"https://www.douyin.com/video/{vid}",
                                                 "/aweme/v1/web/aweme/detail/",
                                                 log=lambda m: self.log(f"   抖音网页版：{m}"))
        except Exception as e:
            self.log(f"   抖音网页版：出错 {e}")
            data = None
        video = ((data or {}).get("aweme_detail") or {}).get("video") or {}
        dur = (video.get("duration") or 0) / 1000
        out = []
        for b in video.get("bit_rate") or []:
            pa = b.get("play_addr") or {}
            urls = [u for u in pa.get("url_list") or [] if u]
            w, h = pa.get("width") or 0, pa.get("height") or 0
            if not urls or not h:
                continue
            codec = "H.265" if b.get("is_h265") or b.get("is_bytevc1") else "H.264"
            size = pa.get("data_size") or 0
            kbps = (b.get("bit_rate") or 0) // 1000 or (int(size * 8 / dur / 1000) if dur and size else 0)
            out.append({"label": res_label(w, h), "detail": f"{w}×{h} · {codec}" + (f" · {kbps} kbps" if kbps else ""),
                        "size": size or None, "height": min(w, h), "codec": codec, "kind": "urls", "value": urls,
                        "referer": "https://www.douyin.com/"})
        out.sort(key=lambda c: (c["height"], c["size"] or 0), reverse=True)
        if data:
            self.log(f"   抖音网页版：共 {len(out)} 档" + (f"，最高 {out[0]['label']}（{out[0]['detail']}）" if out else
                                                    "（数据里没有画质列表）"))
        return out

    def _douyin_gap(self, item: dict, best: dict | None) -> bool:
        """分享接口给的最高档，比作者上传的分辨率低。"""
        v = item.get("video") or {}
        w, h = v.get("width") or 0, v.get("height") or 0
        side = min(w, h) if w and h else 0
        return bool(side) and ((best or {}).get("height") or 0) < side

    def _douyin_variants(self, s, uri: str, page: str, duration: float = 0) -> list[dict]:
        """抖音播放接口的几档：default（接近原画，常是 H.265 高码率）、1080p、720p、540p。
        每档只下载开头一小段，读出大小、分辨率、编码；同一个文件只留一份。"""
        def one(ratio):
            url = f"https://aweme.snssdk.com/aweme/v1/play/?video_id={uri}&ratio={ratio}&line=0"
            for attempt in range(3):  # 抖音 CDN 偶尔拒绝同时来的请求（403），稍等重试
                if attempt:
                    time.sleep(0.8 * attempt)
                try:
                    r = s.get(url, headers={"Referer": page, "Range": "bytes=0-393215"}, timeout=12)
                    total = int((r.headers.get("Content-Range") or "/0").rsplit("/", 1)[-1] or 0)
                    if r.status_code not in (200, 206) or not total:
                        continue
                    head = r.content
                    need = _mp4_moov_end(head)
                    if need and len(head) < need <= 8 << 20:  # 索引在开头但比读到的长：按它的长度重新读
                        r = s.get(url, headers={"Referer": page, "Range": f"bytes=0-{need - 1}"}, timeout=15)
                        head = r.content
                    info = media_info(head, self.ffmpeg)
                    tail = _mp4_moov_offset(head) if not info else None
                    if tail and tail < total:  # 索引在文件末尾：只补下载索引那一段
                        r2 = s.get(r.url or url, headers={"Referer": page, "Range": f"bytes={tail}-{total - 1}"},
                                   timeout=12)
                        if r2.status_code == 206 and len(r2.content) < 8 << 20:
                            info = media_info(_mp4_head(head) + r2.content, self.ffmpeg)
                    return {"ratio": ratio, "url": r.url or url, "size": total, **info}
                except Exception:
                    continue
            return None

        with ThreadPoolExecutor(4) as ex:
            found = [v for v in ex.map(one, ("default", "1080p", "720p", "540p")) if v]
        out, seen = [], set()
        for v in found:
            if v["size"] in seen:  # 不同档位指向同一个文件（比如 1080p 和 2160p）
                continue
            seen.add(v["size"])
            w, h = v.get("width") or 0, v.get("height") or 0
            side = min(w, h) if w and h else int(v["ratio"][:-1]) if v["ratio"][:-1].isdigit() else 0
            kbps = v["size"] * 8 / duration / 1000 if duration else 0
            out.append({"label": res_label(w, h) if w and h else (f"{side}p" if side else "原画"),
                        "detail": " · ".join(x for x in (f"{w}×{h}" if w and h else "", _codec_name(v.get("codec", "")),
                                                         f"{kbps:.0f} kbps" if kbps else "") if x),
                        "size": v["size"], "height": side, "codec": _codec_name(v.get("codec", "")),
                        "kind": "urls", "value": [v["url"]]})
        out.sort(key=lambda c: (c["height"], c["size"]), reverse=True)
        heights = [c["height"] for c in out]
        for c in out:  # 同一分辨率有两档时，大的那档标“高码率”
            if heights.count(c["height"]) > 1 and c is next(x for x in out if x["height"] == c["height"]):
                c["label"] += " 高码率"
        return out

    def _douyin(self, task: Task) -> None:
        s = self._session(MOBILE_UA, "douyin")
        item, page, vid = self._douyin_item(s, task.url)
        task.title = self._douyin_title(item, vid)
        task.duration = task.duration or (((item.get("video") or {}).get("duration") or 0) / 1000)
        self.on_update(task)
        base = os.path.join(self.opts.out_dir, task.title)

        images = item.get("images") or []
        if images:
            n = len(images)
            for i, img in enumerate(images, 1):
                urls = img.get("url_list") or []
                if urls:
                    self._fetch_file(s, urls[-1], f"{base}_{i:02d}", task, page, (i, n))
            return
        addr = (item.get("video") or {}).get("play_addr") or {}
        cands = [u.replace("playwm", "play") for u in addr.get("url_list") or []]  # 去水印
        if task.choice.get("kind") == "urls":
            cands = list(task.choice["value"]) + cands
            page = task.choice.get("referer") or page  # 网页版的地址要带网页版的来源
        elif addr.get("uri"):  # 没手动选：在各档里挑最高的（分享页给的地址通常只有 720p）
            variants = self._douyin_variants(s, addr["uri"], page, task.duration)
            best = _pick_variant(variants, self.opts.quality)
            if DOUYIN_WEB_TIERS and site_cookie("douyin") and self.opts.quality == "best" and self._douyin_gap(item, best):
                web = self._douyin_web_variants(vid)
                if web and web[0]["height"] > ((best or {}).get("height") or 0):
                    self.log(f"   抖音（已登录）：网页版有 {web[0]['label']}（{web[0]['detail']}），比分享接口的更高")
                    best = web[0]
                    page = best["referer"]
            if best:
                others = "、".join(v["label"] for v in variants if v is not best)
                self.log(f"   抖音画质：{best['label']}（{best['detail']}）" + (f"；另有 {others}" if others else ""))
                task.choice = {"label": best["label"]}
                cands = [best["value"][0]] + cands
        if addr.get("uri"):
            cands.append(f"https://aweme.snssdk.com/aweme/v1/play/?video_id={addr['uri']}&ratio=1080p&line=0")
        if not cands:
            raise RuntimeError("没找到视频地址")
        err = None
        for u in dict.fromkeys(cands):
            try:
                self._fetch_file(s, u, base + ".mp4", task, page)
                return
            except FriendlyError:
                raise
            except Exception as e:
                err = e
        raise RuntimeError(f"视频地址都下载失败：{str(err)[:150]}")

    # ---------- 列出可选清晰度 ----------
    def probe(self, task: Task) -> list[dict]:
        """列出这个视频能下载的清晰度，每项：label（如“1080p”）、detail、size（字节，可能是估计值）、
        kind / value（下载时用）。失败或只有一种时由调用方决定直接下载。"""
        task.platform = detect_platform(task.url)
        if task.platform == "weixin":
            raise FriendlyError(WEIXIN_HELP)
        if task.platform == "xiaohongshu":
            try:
                note = self._xhs_note(self._session(platform="xiaohongshu"), task.url)
                task.title = self._xhs_title(note)
                return [{"label": res_label(w, h), "detail": f"{w}×{h} · {codec.upper()}" + (f" · {fps}fps" if fps else ""),
                         "size": size or None, "height": min(w, h) if w and h else h, "kind": "urls", "value": urls}
                        for codec, w, h, size, fps, urls in self._xhs_streams(note)]
            except FriendlyError:
                raise
            except Exception:
                pass  # 专用解析失败：交给 yt-dlp 试试
        if task.platform == "douyin":
            try:
                s = self._session(MOBILE_UA, "douyin")
                item, _, vid = self._douyin_item(s, task.url)
                task.title = self._douyin_title(item, vid)
                out = []
                for b in (item.get("video") or {}).get("bit_rate") or []:
                    pa = b.get("play_addr") or {}
                    urls = [u.replace("playwm", "play") for u in pa.get("url_list") or []]
                    if urls:
                        out.append({"label": _p_label(pa.get("width") or 0, pa.get("height") or 0) if pa.get("height")
                                    else (b.get("gear_name") or "视频"),
                                    "detail": f"{(b.get('bit_rate') or 0) // 1000} kbps", "size": pa.get("data_size"),
                                    "height": pa.get("height") or 0, "kind": "urls", "value": urls})
                uri = ((item.get("video") or {}).get("play_addr") or {}).get("uri")
                if not out and uri:  # 分享页没给清晰度列表：到播放接口里问各档
                    dur = ((item.get("video") or {}).get("duration") or 0) / 1000
                    out = self._douyin_variants(s, uri, "https://www.douyin.com/", dur)
                top = max([c.get("height") or 0 for c in out] or [0])
                if DOUYIN_WEB_TIERS and site_cookie("douyin") and self._douyin_gap(item, {"height": top}):
                    # 登录后网页版可能有更高的档位：比分享接口高的放在最前面
                    out = [c for c in self._douyin_web_variants(vid) if c["height"] > top] + out
                return out
            except Exception:
                return []
        return self._ytdlp_choices(task)

    def _ydl_base_opts(self, platform: str = "") -> dict:
        o = self.opts
        opts = {"retries": 5, "socket_timeout": 15, "extractor_retries": 1, "noprogress": True,
                "quiet": True, "no_warnings": True}
        if self.ffmpeg:
            opts["ffmpeg_location"] = self.ffmpeg
        if o.proxy:
            opts["proxy"] = o.proxy
        # 用户扫码登录过这个网站（B站大会员能下 4K，小红书/抖音等能拿到更高画质）：优先用它
        login = site_cookie(platform)
        if login:
            opts["cookiefile"] = _writable_cookiefile(login)
        elif o.cookies_file and os.path.isfile(o.cookies_file):
            opts["cookiefile"] = _writable_cookiefile(o.cookies_file)
        elif o.cookies_browser:
            opts["cookiesfrombrowser"] = (o.cookies_browser,)
        return opts

    def _ytdlp_choices(self, task: Task) -> list[dict]:
        import yt_dlp
        opts = self._ydl_base_opts(task.platform)
        opts["noplaylist"] = True
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(task.url, download=False)
        if info.get("entries"):  # 合集：按第一个视频列清晰度
            info = next((e for e in info["entries"] if e), info)
        task.title = task.title or safe_name(info.get("title") or task.url)
        return ytdlp_choices(info, has_ffmpeg=bool(self.ffmpeg))

    # ---------- yt-dlp（YouTube、B站及其他上千网站） ----------
    def _ytdlp(self, task: Task) -> None:
        import yt_dlp

        o = self.opts
        dl_log = self.log

        class _Logger:
            def debug(self, msg):
                if msg.startswith("[download] Destination") or msg.startswith("[Merger]"):
                    dl_log("   " + msg)

            def info(self, msg):
                pass

            def warning(self, msg):
                low = msg.lower()
                if any(k in low for k in ("ffmpeg", "cookies", "javascript", "js runtime", "sign in")):
                    dl_log("   ⚠ " + msg)

            def error(self, msg):
                pass

        def hook(d):
            if task.cancelled:
                raise FriendlyError("已取消")
            info = d.get("info_dict") or {}
            if info.get("title") and not task.title:
                task.title = safe_name(info["title"])
            if info.get("thumbnail") and not task.thumb:
                task.thumb = info["thumbnail"]
            if info.get("duration") and not task.duration:
                task.duration = float(info["duration"])
            if d["status"] == "downloading":
                total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
                if total and not task.total:
                    task.total = int(total)
                if total:
                    task.percent = d.get("downloaded_bytes", 0) / total * 100
                elif d.get("fragment_count"):
                    task.percent = (d.get("fragment_index") or 0) / d["fragment_count"] * 100
                task.speed = _fmt_speed(d.get("speed"))
                task.status = "下载中"
                self.on_update(task)
            elif d["status"] == "finished":
                task.status = "处理中"
                task.speed = ""
                self.on_update(task)

        def pp_hook(d):
            if d.get("status") == "finished":
                fp = (d.get("info_dict") or {}).get("filepath")
                if fp and fp not in task.files:
                    task.files.append(fp)

        ydl_opts = self._ydl_base_opts(task.platform)
        ydl_opts.update({
            "outtmpl": os.path.join(o.out_dir, "%(title).80B [%(id)s].%(ext)s"),
            "windowsfilenames": True,
            "noplaylist": not o.playlist,
            "progress_hooks": [hook],
            "postprocessor_hooks": [pp_hook],
            "logger": _Logger(),
            "fragment_retries": 5,
            "concurrent_fragment_downloads": 4,
        })

        chosen = task.choice.get("value") if task.choice.get("kind") == "ytdlp" else None
        if chosen and chosen != "audio":  # 用户在弹窗里选了具体的清晰度
            ydl_opts["format"] = chosen
            if self.ffmpeg:
                ydl_opts["merge_output_format"] = "mp4"
        elif o.quality == "audio" or chosen == "audio":
            ydl_opts["format"] = "bestaudio/best"
            if self.ffmpeg:
                ydl_opts["postprocessors"] = [{
                    "key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": "192"}]
        elif self.ffmpeg:
            ydl_opts["format"] = "bv*+ba/b"
            ydl_opts["merge_output_format"] = "mp4"
            # 先比分辨率、帧率，同一档里才优先兼容性最好的 H.264（YouTube 的 H.264 最高只有 1080p，
            # 2K/4K 只有 VP9/AV1）；HDR 只在没有普通版本时才用，避免普通屏幕上颜色发灰
            sort = ["res", "fps", "hdr:sdr", "vcodec:h264", "acodec:aac"]
            if o.quality != "best":
                sort[0] = f"res:{o.quality}"
            ydl_opts["format_sort"] = sort
        else:  # 没有 ffmpeg 就只能下已经合并好的单文件
            ydl_opts["format"] = "b" if o.quality == "best" else f"b[height<={o.quality}]/b"

        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(task.url, download=True)
            if info and not task.title:
                task.title = safe_name(info.get("title") or task.url)
            if not task.files and info:
                for e in (info.get("entries") or [info]):
                    if e and e.get("requested_downloads"):
                        for rd in e["requested_downloads"]:
                            if rd.get("filepath"):
                                task.files.append(rd["filepath"])


def site_cookie(platform: str) -> str | None:
    """扫码登录保存的 cookies：data\\cookies\\<平台>.txt（B站、抖音、小红书、快手、微博、YouTube）。"""
    if not platform:
        return None
    try:
        p = os.path.join(data_dir(), "cookies", f"{platform}.txt")
    except OSError:
        return None
    return p if os.path.isfile(p) else None


def _writable_cookiefile(path: str) -> str:
    """yt-dlp 用完会把 cookies 写回文件；文件不可写（只读文件夹等）会让整次下载失败。
    不可写就用一份副本：每个来源固定一个副本文件（每次覆盖），不会越积越多。"""
    try:
        with open(path, "a", encoding="utf-8"):
            pass
        return path
    except OSError:
        import hashlib
        import shutil
        import tempfile
        name = "vdl-cookies-" + hashlib.md5(os.path.abspath(path).encode()).hexdigest()[:10] + ".txt"
        tmp = os.path.join(tempfile.gettempdir(), name)
        shutil.copyfile(path, tmp)
        return tmp


# 登录抖音后，分享链接画质偏低时用后台浏览器查网页版档位。没能在用户电脑上验证成功、还会让下载多等几十秒，
# 先关掉；以后要继续调试时改成 True（运行日志会写出每一步）。
DOUYIN_WEB_TIERS = False

# ======================= 清晰度列表 =======================
_NO_WINDOW = 0x08000000 if os.name == "nt" else 0  # 调用 ffmpeg 时不弹黑色命令行窗口


def media_info(data_or_path, ffmpeg: str | None) -> dict:
    """用 ffmpeg 读视频的编码和分辨率。可以传文件路径，也可以传文件开头的一段字节。"""
    if not ffmpeg:
        return {}
    tmp = None
    try:
        path = data_or_path
        if isinstance(data_or_path, (bytes, bytearray)):
            fd, tmp = tempfile.mkstemp(suffix=".mp4", prefix="vdl-probe-")
            with os.fdopen(fd, "wb") as fh:
                fh.write(data_or_path)
            path = tmp
        r = subprocess.run([ffmpeg, "-hide_banner", "-i", path], capture_output=True, timeout=20,
                           creationflags=_NO_WINDOW)
        err = r.stderr.decode("utf-8", "replace")
        m = re.search(r"Video: (\w+).*?, (\d{2,5})x(\d{2,5})", err)
        if not m:
            return {}
        br = re.search(r"bitrate: (\d+) kb/s", err)
        du = re.search(r"Duration: (\d+):(\d+):([\d.]+)", err)
        au = re.search(r"Audio: (\w+)", err)
        return {"codec": m.group(1), "width": int(m.group(2)), "height": int(m.group(3)),
                "kbps": int(br.group(1)) if br else 0, "audio": au.group(1) if au else "",
                "duration": int(du.group(1)) * 3600 + int(du.group(2)) * 60 + float(du.group(3)) if du else 0}
    except Exception:
        return {}
    finally:
        if tmp:
            try:
                os.remove(tmp)
            except OSError:
                pass


def _mp4_boxes(data: bytes):
    """逐个列出 MP4 顶层盒子：(类型, 起点, 长度)。"""
    pos = 0
    while pos + 8 <= len(data):
        size = int.from_bytes(data[pos:pos + 4], "big")
        kind = data[pos + 4:pos + 8].decode("latin-1")
        if size == 1 and pos + 16 <= len(data):
            size = int.from_bytes(data[pos + 8:pos + 16], "big")
        if size < 8:
            return
        yield kind, pos, size
        pos += size


def _mp4_moov_end(head: bytes) -> int | None:
    """moov 在文件开头时，返回它结束的位置（读到这里为止就够 ffmpeg 读出视频信息）。"""
    for kind, pos, size in _mp4_boxes(head):
        if kind == "moov":
            return pos + size
        if kind == "mdat":
            return None
    return None


def _mp4_moov_offset(head: bytes) -> int | None:
    """文件开头没有 moov 时，根据 mdat 的长度算出 moov 在哪里开始。"""
    for kind, pos, size in _mp4_boxes(head):
        if kind == "moov":
            return None
        if kind == "mdat":
            return pos + size
    return None


def _mp4_head(head: bytes) -> bytes:
    """mdat 之前的盒子（ftyp 等），和末尾的 moov 拼起来就能让 ffmpeg 读出视频信息。"""
    for kind, pos, size in _mp4_boxes(head):
        if kind == "mdat":
            return head[:pos]
    return head[:0]


def _pick_variant(variants: list[dict], quality: str) -> dict | None:
    """按主界面“画质”挑一档：最高画质 → 第一档（已按分辨率、码率从高到低排好）；
    1080/720/480 → 不超过它的最高一档。"""
    if not variants:
        return None
    if quality.isdigit():
        ok = [v for v in variants if 0 < v["height"] <= int(quality)]
        if ok:
            return ok[0]
        return variants[-1]
    return variants[0]


_codec_support: dict[str, bool] = {}


def _appx_installed(prefix: str) -> bool:
    """当前用户有没有装某个微软商店应用（读注册表，不需要管理员权限）。查不到时当作装了，免得白白转码。"""
    try:
        import winreg
        key = (r"Software\Classes\Local Settings\Software\Microsoft\Windows\CurrentVersion"
               r"\AppModel\Repository\Packages")
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
            i = 0
            while True:
                try:
                    if winreg.EnumKey(k, i).startswith("Microsoft." + prefix):
                        return True
                except OSError:
                    return False
                i += 1
    except OSError:
        return True


def system_can_play(codec: str) -> bool:
    """这台电脑的 Windows 自带播放器能不能播这种编码（H.265/VP9/AV1 需要微软商店的扩展）。"""
    codec = _codec_name(codec)
    if codec in ("H.264", ""):
        return True
    pkg = {"H.265": "HEVCVideoExtension", "VP9": "VP9VideoExtensions", "AV1": "AV1VideoExtension"}.get(codec)
    if not pkg or os.name != "nt":
        return True
    if pkg not in _codec_support:
        _codec_support[pkg] = _appx_installed(pkg)
    return _codec_support[pkg]


_h264_enc: list = []


def h264_encoder(ffmpeg: str) -> str:
    """找一个这台电脑真的能用的 H.264 编码器：先用显卡（NVIDIA/Intel/AMD），再用 Windows 自带的，最后用软件编码。"""
    if _h264_enc:
        return _h264_enc[0]
    for enc in ("h264_nvenc", "h264_qsv", "h264_amf", "h264_mf", "libopenh264"):
        try:
            r = subprocess.run([ffmpeg, "-hide_banner", "-v", "error", "-f", "lavfi", "-i", "color=black:s=256x256:d=0.2",
                                "-c:v", enc, "-pix_fmt", "yuv420p", "-f", "null", "-"],
                               capture_output=True, timeout=30, creationflags=_NO_WINDOW)
            if r.returncode == 0:
                _h264_enc.append(enc)
                return enc
        except Exception:
            continue
    _h264_enc.append("")
    return ""


def _p_label(w: int, h: int) -> str:
    """按短边算“720p/1080p”（竖屏视频 720x1280 也是 720p）。"""
    side = min(w, h) if w and h else (h or w)
    return f"{side}p" if side else "视频"


def res_label(w: int, h: int) -> str:
    """平台通用叫法：4K / 2K / 1080p / 720p…。
    宽银幕视频（3840×1740、1920×870）按短边算会变成“1740p”“870p”，容易误会；
    这里按 16:9 折算：取 max(短边, 长边×9/16)，所以 1920 宽就是 1080p、3840 宽就是 4K（竖屏同理）。"""
    long_, short = max(w or 0, h or 0), min(w or 0, h or 0)
    if not long_:
        return "视频"
    eff = max(short, round(long_ * 9 / 16))
    for limit, name in ((2000, "4K"), (1300, "2K"), (1000, "1080p"), (700, "720p"), (460, "480p"), (340, "360p")):
        if eff >= limit:
            return name
    return f"{eff}p"


def _codec_name(vcodec: str) -> str:
    v = (vcodec or "").lower()
    for k, name in (("avc", "H.264"), ("h264", "H.264"), ("hev", "H.265"), ("hvc", "H.265"), ("h265", "H.265"),
                    ("vp09", "VP9"), ("vp9", "VP9"), ("av01", "AV1"), ("av1", "AV1")):
        if v.startswith(k):
            return name
    return v.split(".")[0].upper() if v else ""


def ytdlp_choices(info: dict, has_ffmpeg: bool) -> list[dict]:
    """把 yt-dlp 的格式表整理成“每个分辨率一项”（同分辨率优先 H.264，兼容性最好）+“仅音频”。"""
    fmts = info.get("formats") or []
    dur = info.get("duration") or 0

    def size(f):
        if not f:
            return 0
        return f.get("filesize") or f.get("filesize_approx") or (int(f["tbr"] * dur * 125) if f.get("tbr") and dur else 0)

    has_a = lambda f: f.get("acodec") not in (None, "none")  # noqa: E731
    has_v = lambda f: f.get("vcodec") not in (None, "none") and (f.get("height") or f.get("width"))  # noqa: E731
    audios = [f for f in fmts if has_a(f) and f.get("vcodec") in (None, "none")]
    best_a = max(audios, key=lambda f: f.get("abr") or f.get("tbr") or 0, default=None)
    vids = [f for f in fmts if has_v(f) and (has_ffmpeg or has_a(f))]
    pref = {"H.264": 2, "H.265": 1}
    best: dict[int, dict] = {}
    for f in vids:
        side = min(f.get("width") or 0, f.get("height") or 0) or f.get("height") or f.get("width")
        score = (pref.get(_codec_name(f.get("vcodec")), 0), f.get("fps") or 0, f.get("tbr") or 0)
        if side not in best or score > best[side][0]:
            best[side] = (score, f)
    out = []
    for side in sorted(best, reverse=True):
        f = best[side][1]
        need_a = not has_a(f) and best_a is not None
        fps = f.get("fps") or 0
        w, h = f.get("width") or 0, f.get("height") or 0
        note = (f.get("format_note") or "").strip()  # 有的网站会给“4K 超清”这类名字
        # 同分辨率还有码率低得多的版本 → 这是“高码率”（例如 B站大会员的 1080P+）
        same = [g for g in vids if g is not f and _codec_name(g.get("vcodec")) == _codec_name(f.get("vcodec"))
                and (min(g.get("width") or 0, g.get("height") or 0) or g.get("height")) == side]  # 同编码才比码率
        hi = bool(f.get("tbr")) and any(g.get("tbr") and g["tbr"] < f["tbr"] * 0.67 for g in same)
        parts = [note if note and not note.isdigit() else "", "高码率" if hi and "高码率" not in note else "",
                 f"{w}×{h}" if w and h else "", _codec_name(f.get("vcodec")), f"{int(fps)}fps" if fps and fps > 30 else ""]
        out.append({"label": res_label(w, h) if w and h else f"{side}p", "height": side,
                    "codec": _codec_name(f.get("vcodec")),
                    "detail": " · ".join(p for p in parts if p),
                    "size": (size(f) + (size(best_a) if need_a else 0)) or None,
                    "approx": not f.get("filesize"),
                    "kind": "ytdlp", "value": f"{f['format_id']}+{best_a['format_id']}" if need_a else f["format_id"]})
    if best_a:
        out.append({"label": "仅音频", "detail": "MP3" if has_ffmpeg else (best_a.get("ext") or "").upper(),
                    "size": size(best_a) or None, "approx": not best_a.get("filesize"), "height": 0,
                    "kind": "ytdlp", "value": "audio"})
    return out


def fmt_size(n) -> str:
    if not n:
        return "大小未知"
    n = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.1f} {unit}" if unit != "B" else f"{int(n)} B"
        n /= 1024
    return f"{n:.1f} GB"


_JS_TOKEN = re.compile(r'("(?:\\.|[^"\\])*")|\bundefined\b|\bnew\s+(?:Set|Map)\(\s*(\[[^()]*?\])?\s*\)')


def _loads_js(text: str):
    """解析网页里的 JS 对象字面量：字符串外面的 undefined → null，new Set([..]) → [..]。"""
    def fix(m):
        if m.group(1):
            return m.group(1)
        if m.group(0).startswith("new"):
            return m.group(2) or "[]"
        return "null"
    return json.loads(_JS_TOKEN.sub(fix, text))


def _douyin_id(url: str) -> str | None:
    m = re.search(r"/(?:video|note|slides)/(\d{8,})", url)
    if m:
        return m.group(1)
    q = parse_qs(urlparse(url).query)
    for k in ("modal_id", "aweme_id", "vid"):
        if q.get(k) and q[k][0].isdigit():
            return q[k][0]
    return None


def _special_hint(task: Task, err: Exception, err2: Exception) -> str:
    msg = f"{err}"
    if task.platform == "xiaohongshu":
        tips = []
        if "xhslink.com" not in task.url and "xsec_token" not in task.url:
            tips.append("这个小红书链接不完整：请在小红书 App 里点“分享 → 复制链接”，"
                        "或复制浏览器地址栏里的完整链接（后面带 ?xsec_token= 的那种）")
        tips.append("如果仍然失败，笔记可能已删除、仅作者可见，或需要登录才能看（可在“设置 → 网站账号”里扫码登录小红书）")
        return msg + "\n   提示：" + "；".join(tips)
    if task.platform == "douyin":
        return msg + "\n   提示：作品可能已删除或设为私密，请在抖音 App 里确认还能打开"
    return _explain(err2, task.platform)


def _unique(path: str) -> str:
    if not os.path.exists(path):
        return path
    root, ext = os.path.splitext(path)
    i = 2
    while os.path.exists(f"{root} ({i}){ext}"):
        i += 1
    return f"{root} ({i}){ext}"


def _explain(e: Exception, platform: str) -> str:
    msg = re.sub(r"\x1b\[[0-9;]*m", "", str(e)).replace("ERROR: ", "")
    low = msg.lower()
    tips = []
    if any(k in low for k in ("timed out", "connection", "unable to download webpage", "getaddrinfo", "10060", "10054")):
        if platform in ("youtube", "tiktok", "twitter"):
            tips.append("这个网站在国内需要代理：请打开代理软件（如 Clash）的“系统代理”，或在“设置 → 代理”里填写代理地址，例如 http://127.0.0.1:7890")
        else:
            tips.append("网络连接失败，请检查网络或代理设置")
    if "sign in" in low or "login" in low or "cookies" in low or "fresh cookies" in low:
        tips.append("这个视频需要登录才能下载：请在“设置 → 网站账号”里扫码登录这个网站")
    if "could not copy chrome cookie" in low or "failed to decrypt" in low:
        tips.append("新版 Chrome 的 cookies 无法读取，请改用 Firefox，或用浏览器插件导出 cookies.txt")
    if "unsupported url" in low:
        tips.append("暂不支持这个网站或这种链接：请换成视频播放页的链接再试")
    if "ffmpeg" in low:
        tips.append("缺少 ffmpeg，无法合并音视频：请重新解压软件，不要删除软件文件夹里的 ffmpeg 子文件夹")
    return msg + ("\n   提示：" + "；".join(tips) if tips else "")
