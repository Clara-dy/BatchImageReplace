"""Generate muted sage-green app icon for 图片快速替换."""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent


def draw_icon(size: int) -> Image.Image:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    m = max(1, size // 32)
    radius = max(4, size // 5)
    sage = (210, 217, 198, 255)
    dark = (40, 55, 42, 255)
    mid = (120, 140, 115, 255)
    cream = (247, 248, 242, 255)

    d.rounded_rectangle([m, m, size - m - 1, size - m], radius=radius, fill=sage)

    x0, y0 = int(size * 0.18), int(size * 0.20)
    x1, y1 = int(size * 0.68), int(size * 0.72)
    d.rounded_rectangle(
        [x0, y0, x1, y1],
        radius=max(3, size // 16),
        fill=cream,
        outline=dark,
        width=max(2, size // 40),
    )
    d.polygon(
        [
            (int(size * 0.28), int(size * 0.62)),
            (int(size * 0.42), int(size * 0.38)),
            (int(size * 0.60), int(size * 0.62)),
        ],
        fill=mid,
    )
    sr = max(2, size // 16)
    sx, sy = int(size * 0.50), int(size * 0.30)
    d.ellipse([sx, sy, sx + sr, sy + sr], fill=dark)

    ax = int(size * 0.74)
    d.polygon(
        [
            (ax, int(size * 0.36)),
            (int(size * 0.90), int(size * 0.50)),
            (ax, int(size * 0.64)),
        ],
        fill=(60, 80, 55, 255),
    )
    return img


def main() -> None:
    master = draw_icon(256)
    master.save(ROOT / "app_icon.png")
    master.save(
        ROOT / "app_icon.ico",
        format="ICO",
        sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    print("wrote", ROOT / "app_icon.ico", (ROOT / "app_icon.ico").stat().st_size)


if __name__ == "__main__":
    main()
