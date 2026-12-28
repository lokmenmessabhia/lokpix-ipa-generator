"""Draw the LokPix icon (needs Pillow): python packaging/make_icon.py

An "L" built from square pixels, with one loose pixel in the corner.
"""

import os

from PIL import Image, ImageDraw

ASSETS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "assets")
INK = "#12302B"
MINT = "#EAF4EF"
AMBER = "#FFB52E"
CELLS = [(0, 0, MINT), (0, 1, MINT), (0, 2, MINT), (1, 2, MINT), (2, 2, MINT), (2, 0, AMBER)]


def draw(size):
    # Small sizes get exact whole-pixel squares; big ones are smoothed.
    scale = 1 if size <= 32 else 4
    s = size * scale
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    big = Image.new("L", (s * 8, s * 8), 0)
    ImageDraw.Draw(big).rounded_rectangle((0, 0, s * 8 - 1, s * 8 - 1), s * 8 * 0.22, fill=255)
    img.paste(Image.new("RGBA", (s, s), INK), (0, 0), big.resize((s, s), Image.LANCZOS))
    gap = max(1, round(s * 0.035))
    cell = round((s * 0.60 - 2 * gap) / 3)
    start = (s - 3 * cell - 2 * gap) // 2
    for col, row, color in CELLS:
        x, y = start + col * (cell + gap), start + row * (cell + gap)
        d.rounded_rectangle((x, y, x + cell - 1, y + cell - 1), cell * 0.12 if size > 32 else 0, fill=color)
    return img.resize((size, size), Image.LANCZOS) if scale > 1 else img


if __name__ == "__main__":
    os.makedirs(ASSETS, exist_ok=True)
    sizes = [16, 20, 24, 32, 40, 48, 64, 128, 256]
    images = [draw(n) for n in sizes]
    images[-1].save(
        os.path.join(ASSETS, "lokpix.ico"),
        sizes=[(n, n) for n in sizes],
        append_images=images[:-1],
    )
    images[-1].save(os.path.join(ASSETS, "logo.png"), optimize=True)
