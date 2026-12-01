"""把 1024px 母版 PNG 打包成 Windows 兼容性最好的多尺寸 ICO。

规则：<=128px 使用 32 位 BMP(DIB) 条目，256px 使用 PNG 条目。
Windows 外壳对「全部尺寸都用 PNG 压缩」的 ICO 兼容性差，会显示空白图标。
"""
from __future__ import annotations

import struct
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
MASTER = ROOT / ".cache" / "brand" / "icon-1024.png"
BRAND = ROOT / "static" / "brand"
SIZES = [16, 20, 24, 32, 40, 48, 64, 96, 128, 256]
PNG_FROM = 128  # 该尺寸及以下用 BMP，以上用 PNG


def bmp_entry(img: Image.Image) -> bytes:
    """32bpp 图标位图：BITMAPINFOHEADER + 自下而上的 BGRA + AND 掩码。"""
    w, h = img.size
    px = img.convert("RGBA").load()

    header = struct.pack(
        "<IiiHHIIiiII",
        40, w, h * 2, 1, 32, 0, w * h * 4 + ((w + 31) // 32) * 4 * h, 0, 0, 0, 0,
    )

    xor = bytearray()
    for y in range(h - 1, -1, -1):
        for x in range(w):
            r, g, b, a = px[x, y]
            xor += bytes((b, g, r, a))

    row_bytes = ((w + 31) // 32) * 4
    mask = bytearray()
    for y in range(h - 1, -1, -1):
        row = bytearray(row_bytes)
        for x in range(w):
            if px[x, y][3] == 0:
                row[x // 8] |= 1 << (7 - (x % 8))
        mask += row

    return header + bytes(xor) + bytes(mask)


def png_entry(img: Image.Image) -> bytes:
    import io

    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def build(master: Image.Image, sizes: list[int], png_from: int) -> bytes:
    entries, blobs = [], []
    offset = 6 + 16 * len(sizes)
    for size in sizes:
        im = master.resize((size, size), Image.LANCZOS)
        blob = png_entry(im) if size > png_from else bmp_entry(im)
        entries.append((size, blob, offset))
        blobs.append(blob)
        offset += len(blob)

    out = bytearray(struct.pack("<HHH", 0, 1, len(sizes)))
    for size, blob, off in entries:
        out += struct.pack(
            "<BBBBHHII",
            size if size < 256 else 0,
            size if size < 256 else 0,
            0, 0, 1, 32, len(blob), off,
        )
    for blob in blobs:
        out += blob
    return bytes(out)


def main() -> None:
    master = Image.open(MASTER).convert("RGBA")
    data = build(master, SIZES, PNG_FROM)

    targets = [BRAND / "markowitz-egg.ico"]
    # 桌面快捷方式引用纯英文路径的副本，避免中文路径在部分外壳代码里解析失败
    shortcut_icon = Path(r"C:\Users\Public\BrandIcons\markowitz-egg.ico")
    if shortcut_icon.parent.exists():
        targets.append(shortcut_icon)

    for path in targets:
        path.write_bytes(data)
        print(f"{path}: {len(data) / 1024:.1f} KB")


if __name__ == "__main__":
    main()
