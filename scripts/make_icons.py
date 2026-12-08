"""Сгенерировать PNG-иконки PWA без сторонних библиотек.

Запуск из папки cases/03-habits:
    python scripts/make_icons.py
"""

import math
import os
import struct
import zlib

CENTER = 0.5
CORNER_RATIO = 112 / 512


def lerp(a, b, t):
    return a + (b - a) * t


def color_at(t):
    return (
        int(lerp(52, 13, t)),
        int(lerp(211, 148, t)),
        int(lerp(153, 136, t)),
    )


def inside_rounded_rect(x, y, radius):
    if radius <= x <= 1 - radius or radius <= y <= 1 - radius:
        return True
    cx = radius if x < radius else 1 - radius
    cy = radius if y < radius else 1 - radius
    return (x - cx) ** 2 + (y - cy) ** 2 <= radius ** 2


def segment_distance(px, py, ax, ay, bx, by):
    dx, dy = bx - ax, by - ay
    length = dx * dx + dy * dy
    if length == 0:
        return math.hypot(px - ax, py - ay)
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / length))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def stroke_alpha(distance, width):
    edge = distance - width / 2
    if edge <= -0.004:
        return 1.0
    if edge >= 0.004:
        return 0.0
    return (0.004 - edge) / 0.008


def make_icon(path, size, maskable=False):
    scale = 0.74 if maskable else 1.0

    # Координаты галочки в долях стороны, сжимаются для maskable.
    def point(x, y):
        return (CENTER + (x - CENTER) * scale, CENTER + (y - CENTER) * scale)

    p1 = point(0.29, 0.53)
    p2 = point(0.44, 0.68)
    p3 = point(0.72, 0.36)
    width = 0.085 * scale

    rows = []
    for y in range(size):
        row = bytearray([0])
        for x in range(size):
            px = (x + 0.5) / size
            py = (y + 0.5) / size

            if not inside_rounded_rect(px, py, CORNER_RATIO):
                row.extend((0, 0, 0, 0))
                continue

            r, g, blue = color_at((px + py) / 2)
            alpha = max(
                stroke_alpha(segment_distance(px, py, p1[0], p1[1], p2[0], p2[1]), width),
                stroke_alpha(segment_distance(px, py, p2[0], p2[1], p3[0], p3[1]), width),
            )
            if alpha > 0:
                r = int(lerp(r, 255, alpha))
                g = int(lerp(g, 255, alpha))
                blue = int(lerp(blue, 255, alpha))
            row.extend((r, g, blue, 255))
        rows.append(bytes(row))

    raw = b"".join(rows)

    def chunk(tag, data):
        payload = tag + data
        return (
            struct.pack(">I", len(data))
            + payload
            + struct.pack(">I", zlib.crc32(payload) & 0xFFFFFFFF)
        )

    png = b"\x89PNG\r\n\x1a\n"
    png += chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(raw, 9))
    png += chunk(b"IEND", b"")

    with open(path, "wb") as handle:
        handle.write(png)
    print("saved", os.path.basename(path), f"{size}x{size}", len(png), "bytes")


if __name__ == "__main__":
    target = os.path.abspath(
        os.path.join(os.path.dirname(__file__), "..", "app", "static", "img")
    )
    os.makedirs(target, exist_ok=True)
    make_icon(os.path.join(target, "icon-192.png"), 192)
    make_icon(os.path.join(target, "icon-512.png"), 512)
    make_icon(os.path.join(target, "icon-maskable-512.png"), 512, maskable=True)
