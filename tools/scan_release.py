"""发布前扫描：程序文件（含 PyInstaller 压缩包内部）里有没有本机用户名、项目路径等个人信息。

用法：python tools\\scan_release.py <发布文件夹> <要找的字符串>...
"""
import sys
import zlib
from pathlib import Path


def scan_bytes(data: bytes, needles: list[bytes]) -> list[bytes]:
    return [n for n in needles if n in data]


def main(folder: str, *words: str) -> int:
    needles = []
    for w in words:
        needles += [w.encode("utf-8"), w.encode("utf-16-le")]
    hits = 0
    for p in Path(folder).rglob("*"):
        if not p.is_file():
            continue
        data = p.read_bytes()
        found = scan_bytes(data, needles)
        # PyInstaller 的 PYZ / exe 里的模块是 zlib 压缩的：把能解开的块都解开再找
        if p.suffix.lower() in (".exe", ".pyz") or p.name == "base_library.zip":
            i = 0
            while True:
                i = data.find(b"\x78\xda", i)  # zlib 最高压缩率头
                if i < 0:
                    break
                try:
                    chunk = zlib.decompressobj().decompress(data[i:i + 4_000_000])
                    found += scan_bytes(chunk, needles)
                except zlib.error:
                    pass
                i += 2
        if found:
            hits += 1
            print("HIT", p, sorted({f.decode("utf-8", "ignore") or f.decode("utf-16-le", "ignore") for f in found}))
    print("files with hits:", hits)
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], *sys.argv[2:]))
