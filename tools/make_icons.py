"""Draw the app icons with the standard library only: a tunnel of rings, violet at the rim fading to cyan
deep inside, on the app's dark background. Run: python tools/make_icons.py"""
from __future__ import annotations

import math
import struct
import zlib
from pathlib import Path

BG = (11, 13, 18)
RIM = (167, 139, 250)   # violet
CORE = (34, 211, 238)   # cyan
OUT = Path(__file__).resolve().parent.parent / "app" / "icons"


def rings(size: int) -> list[tuple[float, float, tuple[float, float, float], float]]:
    out = []
    r, k = 0.37 * size, 0
    while r > 0.035 * size:
        t = min(1.0, k / 7)
        color = tuple(RIM[i] + (CORE[i] - RIM[i]) * t for i in range(3))
        width = max(1.1, 0.03 * size * (0.84 ** k))
        alpha = 1.0 - 0.62 * t
        out.append((r, width, color, alpha))
        r *= 0.76  # rings crowd together toward the center: depth
        k += 1
    return out


def render(size: int) -> bytes:
    c = (size - 1) / 2
    rs = rings(size)
    raw = bytearray()
    for y in range(size):
        raw.append(0)  # PNG filter: none
        for x in range(size):
            d = math.hypot(x - c, y - c)
            px = list(BG)
            for r, w, col, a in rs:
                cov = w / 2 - abs(d - r) + 0.5  # analytic anti-aliasing
                if cov > 0:
                    cov = min(1.0, cov) * a
                    px = [px[i] + (col[i] - px[i]) * cov for i in range(3)]
            raw += bytes(int(round(v)) for v in px)
    return bytes(raw)


def png(size: int, raw: bytes) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    header = struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0)  # 8-bit RGB, opaque (iOS wants no alpha)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for size in (180, 192, 512):
        (OUT / f"icon-{size}.png").write_bytes(png(size, render(size)))
        print(f"wrote {OUT / f'icon-{size}.png'}")


if __name__ == "__main__":
    main()
