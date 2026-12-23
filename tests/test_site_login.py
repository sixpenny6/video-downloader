"""网站扫码登录：登录判断、保存的 cookies 文件格式、下载时是否用上对应网站的登录状态。不联网、不开浏览器。"""
import os
import sys
import tempfile
from http.cookiejar import MozillaCookieJar
from pathlib import Path

# 放在项目的 test-output 里（已被 git 忽略）：系统临时文件夹不可写时，mkdtemp 会退回到当前文件夹
_OUT = Path(__file__).resolve().parent.parent / "test-output"
_OUT.mkdir(exist_ok=True)
TMP = tempfile.mkdtemp(prefix="vdl-site-login-", dir=str(_OUT))
os.environ["VDL_DATA_DIR"] = TMP
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import engine  # noqa: E402
import site_login as sl  # noqa: E402


def ck(name, domain, value="v", expires=-1, session=True):
    return {"name": name, "value": value, "domain": domain, "path": "/", "expires": expires,
            "secure": True, "session": session}


def test_is_logged_in():
    guest = [ck("__ac_nonce", ".douyin.com"), ck("ttwid", ".douyin.com")]
    assert not sl.is_logged_in("douyin", guest)
    assert sl.is_logged_in("douyin", guest + [ck("sessionid_ss", ".douyin.com")])
    assert not sl.is_logged_in("douyin", [ck("sessionid_ss", ".example.com")])  # 别的网站的同名 cookie 不算
    # YouTube：谷歌域名上的 SID 还不算，要等跳回 youtube.com 才算登录完成
    assert not sl.is_logged_in("youtube", [ck("SID", ".google.com")])
    assert sl.is_logged_in("youtube", [ck("SID", ".google.com"), ck("SID", ".youtube.com")])
    assert sl.is_logged_in("weibo", [ck("SUB", ".weibo.com"), ck("SSOLoginState", ".weibo.com")])
    assert not sl.is_logged_in("weibo", [ck("SUB", ".weibo.com")])  # 游客也有 SUB
    assert not sl.is_logged_in("xiaohongshu", [ck("web_session", ".xiaohongshu.com")])  # 靠页面状态判断
    print("PASS test_is_logged_in")


def test_write_and_use():
    cookies = [ck("sessionid_ss", ".douyin.com", "secret1"), ck("other", ".bytedance.com", "x"),
               ck("ttwid", "www.douyin.com", "t", expires=2_000_000_000, session=False)]
    path = sl.write_cookies("douyin", cookies)
    assert Path(path).parent == Path(TMP) / "cookies"
    text = Path(path).read_text(encoding="utf-8")
    assert "bytedance" not in text  # 只保存这个网站自己的
    jar = MozillaCookieJar(path)
    jar.load()  # 不加 ignore_discard 也能读到：会话 cookie 已经给了有效期
    names = {c.name: c for c in jar}
    assert set(names) == {"sessionid_ss", "ttwid"}, names
    assert names["ttwid"].expires == 2_000_000_000
    assert sl.status("douyin")["login"] and not sl.status("kuaishou")["login"]

    d = engine.Downloader(engine.Options(out_dir=TMP), lambda t: None, lambda m: None)
    s = d._session(engine.MOBILE_UA, "douyin")
    assert s.cookies.get("sessionid_ss") == "secret1"
    assert d._session(platform="xiaohongshu").cookies.get("sessionid_ss") is None  # 不串到别的网站
    assert d._ydl_base_opts("douyin").get("cookiefile") == path
    assert "cookiefile" not in d._ydl_base_opts("youtube")

    import yt_dlp
    with yt_dlp.YoutubeDL({"cookiefile": path, "quiet": True}) as y:
        got = {c.name for c in y.cookiejar}
    assert "sessionid_ss" in got, got

    sl.logout("douyin")
    assert not sl.status("douyin")["login"] and engine.site_cookie("douyin") is None
    print("PASS test_write_and_use")


def test_readonly_cookie_copy_reused():
    """cookies 文件不可写时用副本：同一个来源每次都是同一个副本文件，不会越积越多。"""
    p = Path(TMP) / "ro.txt"
    p.write_text("# Netscape HTTP Cookie File\n", encoding="utf-8")
    os.chmod(p, 0o444)
    try:
        a, b = engine._writable_cookiefile(str(p)), engine._writable_cookiefile(str(p))
        assert a == b and a != str(p), (a, b)
        os.remove(a)
    finally:
        os.chmod(p, 0o666)
    print("PASS test_readonly_cookie_copy_reused")


def test_xhs_session_change():
    """小红书：web_session 换了新值 = 登录成功，并且会保存。"""
    b = sl.BrowserLogin("xiaohongshu")
    seq = [[ck("web_session", ".xiaohongshu.com", "guest")], [ck("web_session", ".xiaohongshu.com", "guest")],
           [ck("web_session", ".xiaohongshu.com", "user1"), ck("a1", ".xiaohongshu.com", "x")]]
    b.running = lambda: True
    b.page_eval = lambda expr: None
    b.read_cookies = lambda: seq.pop(0)
    assert b.poll() == "waiting" and b.poll() == "waiting"
    assert b.poll() == "done"
    assert sl.status("xiaohongshu")["login"]
    sl.logout("xiaohongshu")
    print("PASS test_xhs_session_change")


if __name__ == "__main__":
    test_is_logged_in()
    test_xhs_session_change()
    test_write_and_use()
    test_readonly_cookie_copy_reused()
    import shutil
    shutil.rmtree(TMP, ignore_errors=True)
