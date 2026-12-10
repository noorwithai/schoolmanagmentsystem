"""Draw the app icon (frontend/public/favicon.svg) into installer/sms.ico and the phone-app icons in
frontend/public/icons, without an image library.

The logo is a few simple shapes, so each icon size is rasterised directly from their distance
functions with 4x4 supersampling, and stored as PNG images inside the .ico file.
"""
from __future__ import annotations

import math
import struct
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "installer" / "sms.ico"
PWA = ROOT / "frontend" / "public" / "icons"
TEAL, SUN, WHITE = (0x0F, 0x76, 0x6E), (0xFD, 0xE6, 0x8A), (0xFF, 0xFF, 0xFF)
RAYS = [((32, 12), (32, 17)), ((32, 43), (32, 48)), ((14, 30), (19, 30)), ((45, 30), (50, 30)),
        ((19.5, 17.5), (23, 21)), ((41, 39), (44.5, 42.5)), ((19.5, 42.5), (23, 39)), ((41, 21), (44.5, 17.5))]


def seg_dist(px, py, a, b):
    (ax, ay), (bx, by) = a, b
    dx, dy = bx - ax, by - ay
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
    return math.hypot(px - ax - t * dx, py - ay - t * dy)


def in_round_rect(x, y, r=14):
    cx, cy = min(max(x, r), 64 - r), min(max(y, r), 64 - r)
    return 0 <= x <= 64 and 0 <= y <= 64 and math.hypot(x - cx, y - cy) <= r


def sample(x, y):
    """Colour (with alpha) of the 64x64 logo at a point, painted in SVG order."""
    if not in_round_rect(x, y):
        return None
    c = TEAL
    if math.hypot(x - 32, y - 30) <= 10 or any(seg_dist(x, y, a, b) <= 1.5 for a, b in RAYS):
        c = SUN
    if seg_dist(x, y, (16, 54), (48, 54)) <= 1.5:
        c = WHITE
    return c


def sample_maskable(x, y):
    """Full-bleed square for Android's maskable icons: the logo shrunk into the 80% safe zone."""
    c = sample(32 + (x - 32) / 0.8, 32 + (y - 32) / 0.8)
    return c or TEAL


def render(n: int, fn=sample) -> bytes:
    ss = 4
    sample_at = fn
    rows = []
    for j in range(n):
        row = bytearray([0])  # PNG filter: none
        for i in range(n):
            acc, hits = [0, 0, 0], 0
            for sj in range(ss):
                for si in range(ss):
                    c = sample_at((i + (si + 0.5) / ss) * 64 / n, (j + (sj + 0.5) / ss) * 64 / n)
                    if c:
                        hits += 1
                        for k in range(3):
                            acc[k] += c[k]
            if hits:
                row += bytes([acc[0] // hits, acc[1] // hits, acc[2] // hits, 255 * hits // (ss * ss)])
            else:
                row += b"\0\0\0\0"
        rows.append(bytes(row))

    def chunk(tag, body):
        return struct.pack(">I", len(body)) + tag + body + struct.pack(">I", zlib.crc32(tag + body) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", n, n, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"".join(rows), 9)) + chunk(b"IEND", b""))


def main() -> None:
    sizes = [16, 24, 32, 48, 64, 128, 256]
    images = [render(n) for n in sizes]
    head = struct.pack("<HHH", 0, 1, len(sizes))
    offset = 6 + 16 * len(sizes)
    entries = b""
    for n, img in zip(sizes, images):
        entries += struct.pack("<BBBBHHII", n % 256, n % 256, 0, 0, 1, 32, len(img), offset)
        offset += len(img)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_bytes(head + entries + b"".join(images))
    print(f"wrote {OUT} ({OUT.stat().st_size // 1024} KB)")
    PWA.mkdir(parents=True, exist_ok=True)
    for name, n, fn in (("icon-192.png", 192, sample), ("icon-512.png", 512, sample),
                        ("maskable-512.png", 512, sample_maskable), ("apple-touch-icon.png", 180, sample_maskable)):
        (PWA / name).write_bytes(render(n, fn))
        print(f"wrote {PWA / name}")


if __name__ == "__main__":
    main()
