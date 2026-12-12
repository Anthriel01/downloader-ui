"""Android launcher icons and splash screens from assets/app-icon.* (the PNGs are generated, not committed).

Run with any Python that has Pillow, e.g. the backend venv: backend\\.venv\\Scripts\\python mobile\\make-icons.py
"""
from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent
RES = ROOT / "android" / "app" / "src" / "main" / "res"
SIZES = {"mdpi": 48, "hdpi": 72, "xhdpi": 96, "xxhdpi": 144, "xxxhdpi": 192}


def source() -> Path:
    for name in ("app-icon.png", "app-icon.jpeg", "app-icon.jpg"):
        p = ROOT.parent / "assets" / name
        if p.is_file():
            return p
    sys.exit("assets/app-icon.(png|jpeg|jpg) not found")


def main() -> None:
    src = Image.open(source()).convert("RGB")
    bg = src.getpixel((4, 4))
    for density, n in SIZES.items():
        folder = RES / f"mipmap-{density}"
        folder.mkdir(parents=True, exist_ok=True)
        square = src.resize((n, n), Image.LANCZOS)
        square.save(folder / "ic_launcher.png")
        mask = Image.new("L", (n, n), 0)
        ImageDraw.Draw(mask).ellipse((0, 0, n - 1, n - 1), fill=255)
        rnd = Image.new("RGBA", (n, n), (0, 0, 0, 0))
        rnd.paste(square, (0, 0), mask)
        rnd.save(folder / "ic_launcher_round.png")
        # Adaptive icon: 108dp canvas, the art inside the 72dp safe zone.
        f = round(n * 108 / 48)
        art = round(f * 0.72)
        fg = Image.new("RGB", (f, f), bg)
        fg.paste(src.resize((art, art), Image.LANCZOS), ((f - art) // 2, (f - art) // 2))
        fg.save(folder / "ic_launcher_foreground.png")
    for splash in RES.glob("drawable*/splash.png"):
        w, h = Image.open(splash).size
        s = round(min(w, h) * 0.4)
        out = Image.new("RGB", (w, h), bg)
        out.paste(src.resize((s, s), Image.LANCZOS), ((w - s) // 2, (h - s) // 2))
        out.save(splash)
    (RES / "values" / "ic_launcher_background.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n<resources>\n'
        f'    <color name="ic_launcher_background">#{bg[0]:02X}{bg[1]:02X}{bg[2]:02X}</color>\n</resources>\n',
        encoding="utf-8")
    print(f"icons from {source().name}, background #{bg[0]:02X}{bg[1]:02X}{bg[2]:02X}")


if __name__ == "__main__":
    main()
