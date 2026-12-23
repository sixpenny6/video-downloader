"""界面冒烟测试：真实打开窗口，粘贴分享文案，点开始下载，等任务结束后读列表。

用法： .venv\\Scripts\\python.exe tests\\gui_smoke.py <链接或分享文案>
不会改动用户配置（把配置文件指到临时位置）。
"""
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
_OUT = ROOT / "test-output"
_OUT.mkdir(exist_ok=True)
_PROFILE = tempfile.TemporaryDirectory(dir=_OUT)
os.environ["VDL_DATA_DIR"] = _PROFILE.name
import app  # noqa: E402

OUT = str(Path(__file__).resolve().parent.parent / "test-output" / "gui")


def main():
    text = " ".join(sys.argv[1:])
    root = app.tk.Tk()
    a = app.App(root)
    a.ask_var.set(False)  # 测试里不弹选择画质
    a.out_var.set(OUT)
    a.q_var.set("720p")
    a.input.insert("1.0", text)
    a.start()
    t0 = time.time()
    while time.time() - t0 < 240:
        root.update()
        sts = [t.status for t in a.tasks.values()]
        if sts and all(s in ("完成", "失败", "已取消") for s in sts):
            break
        time.sleep(0.05)
    for _ in range(10):
        root.update()
        time.sleep(0.05)
    for iid in a.tree.get_children():
        v = a._view(iid); print("ROW", v["platform_label"], v["title"], v["state"], v["meta"])
    print("SUMMARY", a.summary.cget("text"))
    for t in a.tasks.values():
        if t.error:
            print("ERROR", t.url[:60], "\n ", t.error)
        for f in t.files:
            print("FILE", os.path.getsize(f), f)
    root.destroy()


if __name__ == "__main__":
    main()
