"""在独立临时目录验证窗口、导航和任务列表，不调用外部网站。"""
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    output = ROOT / "test-output"
    output.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output) as tmp, patch.dict(os.environ, {"VDL_DATA_DIR": tmp}):
        import app

        root = app.tk.Tk()
        root.withdraw()
        errors = []
        root.report_callback_exception = lambda typ, err, tb: errors.append(err)
        with patch.object(Path, "home", return_value=Path(tmp)):
            gui = app.App(root)
        try:
            assert set(gui.nav) == set(gui.pages) == {"download", "settings", "log"}
            for page in ("log", "settings", "download"):
                gui.show_page(page)
                root.update()
                assert gui.pages[page].winfo_manager() == "pack"
            with patch.object(gui, "_submit") as submit:
                gui.add_task("https://example.org/demo.mp4", ask=False)
                submit.assert_called_once_with(gui.tasks[1])
                assert gui.tree.get_children() == ("1",)
                root.update()
            assert not errors, errors
            print("PASS gui_offline")
        finally:
            gui.pool.shutdown(wait=True)
            root.destroy()


if __name__ == "__main__":
    main()
