#!/usr/bin/env python3
"""Process the supplied CKraft artwork into TeleDrive logo files.

Sources (white + purple CKraft artwork on black, supplied by CKraft):
    ckraft-source-wordmark.png  full wordmark + tagline
    ckraft-source-mark.png      CK monogram
Outputs:
    ckraft-wordmark.png  transparent, trimmed
    ckraft-mark.png      transparent, trimmed
    logo.png             512x512 black rounded square + CK monogram
    logo.ico             multi-size exe/tray icon (16-256)
If the sources are absent, the existing transparent PNGs are reused
to rebuild logo.png / logo.ico. Run: python make_logo.py
"""
from pathlib import Path

from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent


def transparent_crop(path, pad_ratio=0.04):
    """Trim black margins; unmultiply artwork from black to alpha."""
    im = Image.open(path).convert("RGB")
    bbox = im.convert("L").point(lambda v: 255 if v > 18 else 0).getbbox()
    pad = int(max(bbox[2] - bbox[0], bbox[3] - bbox[1]) * pad_ratio)
    box = (max(0, bbox[0] - pad), max(0, bbox[1] - pad),
           min(im.width, bbox[2] + pad), min(im.height, bbox[3] + pad))
    im = im.crop(box)
    px, res = im.load(), Image.new("RGBA", im.size)
    rp = res.load()
    for y in range(im.height):
        for x in range(im.width):
            r, g, b = px[x, y]
            a = max(r, g, b)
            rp[x, y] = (0, 0, 0, 0) if a < 8 else (
                min(255, r * 255 // a), min(255, g * 255 // a),
                min(255, b * 255 // a), a)
    return res


def main():
    for src_name, out_name in (
            ("ckraft-source-mark.png", "ckraft-mark.png"),
            ("ckraft-source-wordmark.png", "ckraft-wordmark.png")):
        src = HERE / src_name
        if src.exists():
            transparent_crop(src).save(HERE / out_name)
            print(f"{src_name} -> {out_name}")
    mark = Image.open(HERE / "ckraft-mark.png").convert("RGBA")
    size = 1024
    logo = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        [0, 0, size - 1, size - 1], radius=int(size * 0.22), fill=255)
    logo.paste(Image.new("RGBA", (size, size), (5, 5, 8, 255)),
               (0, 0), mask)
    w = int(size * 0.84)
    h = int(mark.height * w / mark.width)
    logo.alpha_composite(mark.resize((w, h), Image.LANCZOS),
                         ((size - w) // 2, (size - h) // 2))
    logo = logo.resize((512, 512), Image.LANCZOS)
    logo.save(HERE / "logo.png")
    logo.save(HERE / "logo.ico",
              sizes=[(16, 16), (24, 24), (32, 32), (48, 48),
                     (64, 64), (128, 128), (256, 256)])
    print("wrote logo.png (512x512) and logo.ico (16-256)")


if __name__ == "__main__":
    main()
