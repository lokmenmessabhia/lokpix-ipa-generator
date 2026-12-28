"""Draw the LokPix logo files (needs Pillow): python packaging/make_icon.py

The logo is kept here as curves, so it is sharp at every size.
"""

import os

from PIL import Image, ImageDraw

ASSETS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "assets")
SKY, OCEAN, DEEP = (58, 188, 238), (31, 116, 192), (27, 70, 160)

# Each shape: a start point, then lines (2 numbers) and Bezier curves (6 numbers).
SHAPES = [
    [(67, 19.6), (67, 98), (67, 105, 70, 107.8, 76, 109.8), (83, 111.9, 90, 113.6, 98.5, 115.3),
     (90, 115.8, 78, 115.9, 71, 115.1), (63, 114, 58, 107, 58, 98), (58, 31.5),
     (58, 27, 62, 22.5, 67, 19.6)],
    [(44.2, 50.6), (56, 40.4), (56, 52.4), (44.2, 61.8)],
    [(69.2, 30.8), (75, 24, 81, 20, 88, 20), (98, 20, 104.8, 28, 104.8, 37.5),
     (104.8, 52, 88, 65.3, 71, 65.3), (69.2, 65.3), (69.2, 56.2), (72, 56.2),
     (86, 56.2, 95, 45, 95, 36.5), (95, 32, 92, 29.3, 87, 29.3), (80, 29.3, 75.5, 34.7, 69.2, 40.2)],
]
LOOP = SHAPES[2]
LEFT, TOP, RIGHT, BOTTOM = 44.2, 19.6, 104.8, 115.9


def outline(shape):
    points = [shape[0]]
    for step in shape[1:]:
        if len(step) == 2:
            points.append(step)
            continue
        (x0, y0), (x1, y1, x2, y2, x3, y3) = points[-1], step
        for i in range(1, 41):
            t = i / 40
            a, b, c, d = (1 - t) ** 3, 3 * t * (1 - t) ** 2, 3 * t * t * (1 - t), t ** 3
            points.append((a * x0 + b * x1 + c * x2 + d * x3, a * y0 + b * y1 + c * y2 + d * y3))
    return points


def color_at(x):
    def mix(a, b, t):
        t = min(1, max(0, t))
        return tuple(round(p + (q - p) * t) for p, q in zip(a, b))

    return mix(SKY, OCEAN, (x - 70) / 17) if x < 87 else mix(OCEAN, DEEP, (x - 87) / 14)


def mark(height, white=False):
    """The bare logo on a transparent background."""
    scale = height * 4 / (BOTTOM - TOP)
    size = (round((RIGHT - LEFT) * scale), height * 4)
    row = Image.new("RGB", (size[0], 1))
    row.putdata([color_at(LEFT + x / scale) for x in range(size[0])])
    whole = Image.new("L", size, 0)
    fill = Image.new("RGB", size, "white" if white else SKY)
    for shape in SHAPES:
        mask = Image.new("L", size, 0)
        points = [((x - LEFT) * scale, (y - TOP) * scale) for x, y in outline(shape)]
        ImageDraw.Draw(mask).polygon(points, fill=255)
        whole.paste(255, (0, 0), mask)
        if shape is LOOP and not white:  # only the loop turns dark
            fill.paste(row.resize(size), (0, 0), mask)
    fill.putalpha(whole)
    small = (round(size[0] / 4), height)
    return fill.resize(small, Image.LANCZOS)


def icon(size):
    """The logo on a white rounded tile."""
    big = Image.new("L", (size * 8, size * 8), 0)
    ImageDraw.Draw(big).rounded_rectangle((0, 0, size * 8 - 1, size * 8 - 1), size * 1.8, fill=255)
    tile = Image.new("RGBA", (size, size), "white")
    logo = mark(round(size * (0.74 if size > 32 else 0.88)))
    tile.alpha_composite(logo, ((size - logo.width) // 2, (size - logo.height) // 2))
    tile.putalpha(big.resize((size, size), Image.LANCZOS))
    return tile


if __name__ == "__main__":
    os.makedirs(ASSETS, exist_ok=True)
    sizes = [16, 20, 24, 32, 40, 48, 64, 128, 256]
    images = [icon(n) for n in sizes]
    images[-1].save(
        os.path.join(ASSETS, "lokpix.ico"), sizes=[(n, n) for n in sizes], append_images=images[:-1]
    )
    images[-1].save(os.path.join(ASSETS, "logo.png"), optimize=True)
    mark(720, white=True).save(os.path.join(ASSETS, "mark-white.png"), optimize=True)
    mark(360).save(os.path.join(ASSETS, "mark.png"), optimize=True)
