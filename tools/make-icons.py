"""Generate fallback PWA icons (Strata Remote's own orange bars).

NOTE: pwa/ currently ships Strata's official artwork (copied from the app's
/icon-192.png, /icon-512.png, /apple-touch-icon.png), which is what the
manifest and the Android launcher icon use. This script is only the fallback
for when the real artwork is unavailable - running it OVERWRITES the official
icons in pwa/.

Generate the Strata Remote PWA icons with the standard library only.

Draws a dark rounded square with three warm "strata" bars (geological layers)
and writes PNGs by hand (zlib + struct, no Pillow):

    pwa/icon-192.png          192x192, rounded, for the manifest
    pwa/icon-512.png          512x512, rounded, for the manifest
    pwa/maskable-512.png      512x512, full-bleed square (safe-zone scaled)
    pwa/apple-touch-icon.png  180x180, rounded, iOS home screen

Run:  python tools/make-icons.py     (paths are relative to the repo root)
"""
import struct
import sys
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "pwa"

BG = (21, 23, 28, 255)        # #15171c - matches the gate page background
BAR = (232, 163, 61, 255)     # #e8a33d - matches the gate button

# Strata layers: width as a fraction of the icon, vertically centered.
BARS = (0.56, 0.40, 0.50)


def _in_rounded_rect(x, y, x0, y0, x1, y1, r):
    """Point-in-rounded-rectangle via clamped-distance test."""
    cx = min(max(x, x0 + r), x1 - r)
    cy = min(max(y, y0 + r), y1 - r)
    dx, dy = x - cx, y - cy
    return dx * dx + dy * dy <= r * r


def render(size: int, maskable: bool = False) -> bytes:
    """Render one RGBA icon; returns raw PNG bytes."""
    k = 3 if size <= 256 else 2           # supersampling factor
    radius = 0.0 if maskable else size * 0.22
    inset = size * 0.125 if maskable else 0.0  # keep art in the safe zone
    bar_scale = 1.0 - (0.25 if maskable else 0.0)

    bar_h = size * 0.115
    gap = size * 0.075
    total_h = len(BARS) * bar_h + (len(BARS) - 1) * gap
    top = (size - total_h) / 2

    bg_x0, bg_y0 = inset, inset
    bg_x1, bg_y1 = size - inset, size - inset

    rows = []
    for py in range(size):
        row = bytearray(b"\x00")  # filter type 0
        for px in range(size):
            # Accumulate subpixel samples: (bar, background, count).
            bar_n = bg_n = 0
            for sy in range(k):
                y = py + (sy + 0.5) / k
                for sx in range(k):
                    x = px + (sx + 0.5) / k
                    hit = False
                    for i, wfrac in enumerate(BARS):
                        w = size * wfrac * bar_scale
                        bx0 = (size - w) / 2
                        by0 = top + i * (bar_h + gap)
                        if _in_rounded_rect(x, y, bx0, by0, bx0 + w, by0 + bar_h, bar_h / 2):
                            bar_n += 1
                            hit = True
                            break
                    if not hit and _in_rounded_rect(x, y, bg_x0, bg_y0, bg_x1, bg_y1, radius):
                        bg_n += 1
            n = k * k
            if bar_n:
                # Average the bar over all covered samples for soft edges.
                mix = bar_n / n
                row += bytes(min(255, int(BG[c] * (1 - mix) + BAR[c] * mix)) for c in range(3))
                row += bytes([int(BG[3] * (1 - mix) + BAR[3] * mix)])
            elif bg_n:
                row += bytes(BG[:3])
                row += bytes([BG[3]])
            else:
                row += b"\x00\x00\x00\x00"
        rows.append(bytes(row))
    return _png(size, size, rows)


def _png(w: int, h: int, rows) -> bytes:
    def chunk(tag: bytes, data: bytes) -> bytes:
        body = tag + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    ihdr = struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)  # 8-bit RGBA
    idat = zlib.compress(b"".join(rows), 9)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", idat) + chunk(b"IEND", b""))


def main() -> None:
    OUT.mkdir(exist_ok=True)
    targets = [
        ("icon-192.png", 192, False),
        ("icon-512.png", 512, False),
        ("maskable-512.png", 512, True),
        ("apple-touch-icon.png", 180, False),
    ]
    for name, size, maskable in targets:
        data = render(size, maskable)
        (OUT / name).write_bytes(data)
        print(f"wrote pwa/{name} ({len(data)} bytes)")


if __name__ == "__main__":
    sys.exit(main())