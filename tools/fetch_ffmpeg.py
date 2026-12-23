"""下载发布包用的精简版 ffmpeg（LGPL、shared 版，来自 FFmpeg-Builds 的 GitHub Releases），解压到 vendor\\ffmpeg。

用法：.venv\\Scripts\\python.exe -I tools\\fetch_ffmpeg.py
"""
import hashlib
import shutil
import sys
import zipfile
from pathlib import Path

import requests

NAME = "ffmpeg-n9.1-latest-win64-lgpl-shared-9.1"
URL = f"https://github.com/FFmpeg-Builds/FFmpeg-Builds/releases/download/latest/{NAME}.zip"
ROOT = Path(__file__).resolve().parent.parent
DL = ROOT / "vendor-download"
OUT = ROOT / "vendor" / "ffmpeg"


def main():
    DL.mkdir(exist_ok=True)
    zpath = DL / f"{NAME}.zip"
    if not zpath.exists():
        s = requests.Session()
        s.trust_env = False
        with s.get(URL, stream=True, timeout=60) as r:
            r.raise_for_status()
            tmp = zpath.with_suffix(".part")
            with open(tmp, "wb") as f:
                for chunk in r.iter_content(1 << 20):
                    f.write(chunk)
            tmp.replace(zpath)
    print("zip", zpath.stat().st_size, "sha256", hashlib.sha256(zpath.read_bytes()).hexdigest())
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)
    with zipfile.ZipFile(zpath) as z:
        for info in z.infolist():
            parts = Path(info.filename).parts
            # 只要 bin\ 下的 exe/dll 和许可证
            if len(parts) >= 3 and parts[1] == "bin" and parts[-1].lower().endswith((".exe", ".dll")):
                if parts[-1].lower() == "ffplay.exe":
                    continue
                target = OUT / parts[-1]
            elif len(parts) == 2 and parts[1].upper().startswith("LICENSE"):
                target = OUT / "LICENSE.txt"
            else:
                continue
            with z.open(info) as src, open(target, "wb") as dst:
                shutil.copyfileobj(src, dst)
    (OUT / "SOURCE.txt").write_text(
        f"FFmpeg 9.1 LGPL shared build: {NAME}\nDownloaded from: {URL}\n"
        "FFmpeg source code: https://ffmpeg.org/download.html  (git: https://git.ffmpeg.org/ffmpeg.git)\n"
        "Build scripts: https://github.com/FFmpeg-Builds/FFmpeg-Builds\n", encoding="utf-8")
    total = sum(p.stat().st_size for p in OUT.iterdir())
    print("extracted", len(list(OUT.iterdir())), "files,", round(total / 1048576, 1), "MB ->", OUT)


if __name__ == "__main__":
    sys.exit(main())
