"""引擎的纯函数测试：python tests\\test_engine.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import engine  # noqa: E402


def test_share_text():
    first = "https://www.bilibili.com/video/demo"
    second = "https://example.org/video.mp4"
    assert engine.extract_urls(f"分享【{first}】还有 {second}。重复：{first}") == [first, second]
    assert engine.detect_platform(first) == "bilibili"


def test_unsupported_link():
    import tempfile
    from unittest.mock import patch
    output = Path(__file__).resolve().parents[1] / "test-output"
    output.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output) as tmp:
        downloader = engine.Downloader(engine.Options(out_dir=tmp), lambda t: None, lambda s: None)
        task = engine.Task(id=1, url="https://channels.weixin.qq.com/demo")
        with patch.object(downloader, "_ytdlp") as fallback:
            try:
                downloader.probe(task)
            except engine.FriendlyError as error:
                assert "不支持" in str(error)
            else:
                raise AssertionError("Unsupported link accepted")
            downloader.run(task)
            assert task.status == "失败" and "不支持" in task.error
            fallback.assert_not_called()


def test_res_label():
    assert engine.res_label(3840, 1740) == "4K"      # 宽银幕 4K，以前会显示成 1740p
    assert engine.res_label(3840, 2160) == "4K"
    assert engine.res_label(2160, 3840) == "4K"      # 竖屏 4K
    assert engine.res_label(2560, 1440) == "2K"
    assert engine.res_label(1920, 1080) == "1080p"
    assert engine.res_label(1080, 1920) == "1080p"   # 竖屏按短边
    assert engine.res_label(1920, 870) == "1080p"    # 宽银幕 1080P，以前会显示成 870p
    assert engine.res_label(720, 1280) == "720p"
    assert engine.res_label(1080, 1352) == "1080p"   # 视频号竖屏
    assert engine.res_label(852, 480) == "480p"
    assert engine.res_label(640, 360) == "360p"


def test_ytdlp_choices_bilibili_like():
    info = {"duration": 100, "formats": [
        {"format_id": "30120", "vcodec": "avc1.640034", "acodec": "none", "width": 3840, "height": 1740,
         "tbr": 9000, "format_note": "超清 4K"},
        {"format_id": "30126", "vcodec": "hev1.2.4", "acodec": "none", "width": 3840, "height": 1740, "tbr": 7000},
        {"format_id": "30112", "vcodec": "avc1.640032", "acodec": "none", "width": 1920, "height": 870,
         "tbr": 6000, "format_note": "高清 1080P+"},
        {"format_id": "30080", "vcodec": "avc1.640032", "acodec": "none", "width": 1920, "height": 870,
         "tbr": 2500, "format_note": "高清 1080P"},
        {"format_id": "30280", "vcodec": "none", "acodec": "mp4a.40.2", "abr": 192},
    ]}
    ch = engine.ytdlp_choices(info, has_ffmpeg=True)
    labels = [c["label"] for c in ch]
    assert labels == ["4K", "1080p", "仅音频"], labels
    assert ch[0]["value"] == "30120+30280"                 # 同分辨率优先 H.264
    assert "超清 4K" in ch[0]["detail"] and "3840×1740" in ch[0]["detail"]
    assert ch[1]["value"] == "30112+30280"                 # 1080P+ 高码率优先
    assert "1080P+" in ch[1]["detail"] and "高码率" in ch[1]["detail"]
    assert "高码率" not in ch[0]["detail"]  # 4K 那两个码率差不多，不算


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("PASS", name)
