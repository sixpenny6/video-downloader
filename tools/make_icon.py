"""用 tkinter 画一个下载图标并保存为 icon.ico（无第三方依赖）。"""
import struct
import zlib
from pathlib import Path


def png(size: int) -> bytes:
    px = []
    c = size / 2
    for y in range(size):
        row = bytearray([0])
        for x in range(size):
            dx, dy = (x + .5 - c) / c, (y + .5 - c) / c
            inside = dx * dx + dy * dy <= 1
            # 圆形渐变底
            t = (y / size)
            r, g, b = int(255 - 40 * t), int(70 + 20 * t), int(90 + 60 * t)
            a = 255 if inside else 0
            # 白色下载箭头：竖杆 + 三角 + 底横
            ax, ay = dx, dy
            shaft = abs(ax) < .13 and -.55 < ay < .1
            head = ay >= .0 and ay < .38 and abs(ax) < (.38 - ay) * 1.2
            base = .5 < ay < .64 and abs(ax) < .48
            if inside and (shaft or head or base):
                r = g = b = 255
            row += bytes([r, g, b, a])
        px.append(bytes(row))
    raw = b"".join(px)

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def main():
    sizes = [16, 32, 48, 64, 128, 256]
    imgs = [png(s) for s in sizes]
    header = struct.pack("<HHH", 0, 1, len(sizes))
    off = 6 + 16 * len(sizes)
    entries = b""
    for s, d in zip(sizes, imgs):
        entries += struct.pack("<BBBBHHII", s % 256, s % 256, 0, 0, 1, 32, len(d), off)
        off += len(d)
    out = Path(__file__).resolve().parent.parent / "icon.ico"
    out.write_bytes(header + entries + b"".join(imgs))
    print(out)


if __name__ == "__main__":
    main()
