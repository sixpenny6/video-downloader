"""把打包进程序的第三方组件的许可证收集到一个文件夹（发布时附带）。

用法：python tools\\collect_licenses.py <输出文件夹>
"""
import importlib.metadata as md
import shutil
import sys
from pathlib import Path

# 只在打包时用、不会进入程序的工具
BUILD_ONLY = {"pyinstaller", "pyinstaller-hooks-contrib", "altgraph", "pefile", "pywin32-ctypes", "pip",
              "setuptools", "wheel", "packaging",
              "mutagen",  # GPL；打包时用 --exclude-module 排除（本程序用不到）
              "pillow"}   # 打包时已排除
ROOT = Path(__file__).resolve().parent.parent


def license_files(dist) -> list[Path]:
    files = []
    for f in dist.files or []:
        name = f.name.upper()
        if any(k in name for k in ("LICENSE", "LICENCE", "COPYING", "NOTICE", "AUTHORS")) and \
                ".dist-info" in str(f):
            p = Path(dist.locate_file(f))
            if p.is_file():
                files.append(p)
    return files


def main(out_dir: str) -> None:
    out = Path(out_dir)
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    index = ["本程序打包了以下第三方组件，它们各自的许可证见本文件夹。", ""]

    for dist in sorted(md.distributions(), key=lambda d: d.metadata["Name"].lower()):
        name = dist.metadata["Name"]
        if name.lower() in BUILD_ONLY:
            continue
        lic = dist.metadata.get("License-Expression") or dist.metadata.get("License") or ""
        if not lic or len(lic) > 80:
            cls = [c.split("::")[-1].strip() for c in dist.metadata.get_all("Classifier") or [] if c.startswith("License ::")]
            lic = ", ".join(cls) or (lic[:80] + "…" if lic else "见许可证文件")
        files = license_files(dist)
        index.append(f"{name} {dist.version}  —  {lic}")
        if files:
            text = "\n\n".join(f"===== {p.name} =====\n" + p.read_text(encoding="utf-8", errors="replace") for p in files)
            (out / f"{name}.txt").write_text(f"{name} {dist.version}\nLicense: {lic}\n\n{text}", encoding="utf-8")

    # Python 本身和 Tcl/Tk（tkinter）
    base = Path(sys.base_prefix)
    for src, dst, title in ((base / "LICENSE.txt", "Python.txt", f"Python {sys.version.split()[0]}  —  PSF License"),
                            (base / "tcl" / "tk8.6" / "license.terms", "Tcl-Tk.txt", "Tcl/Tk  —  Tcl/Tk License")):
        if src.is_file():
            shutil.copyfile(src, out / dst)
            index.append(title)

    ff = ROOT / "vendor" / "ffmpeg"
    if (ff / "LICENSE.txt").is_file():
        shutil.copyfile(ff / "LICENSE.txt", out / "FFmpeg-LICENSE.txt")
        shutil.copyfile(ff / "SOURCE.txt", out / "FFmpeg-SOURCE.txt")
        index.append("FFmpeg 9.1 (LGPL-2.1-or-later 构建，动态链接)  —  源码获取方式见 FFmpeg-SOURCE.txt")

    (out / "_清单.txt").write_text("\n".join(index) + "\n", encoding="utf-8")
    print(f"{len(index) - 2} components -> {out}")


if __name__ == "__main__":
    main(sys.argv[1])
