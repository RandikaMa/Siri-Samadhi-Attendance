#!/usr/bin/env python3
"""Generate the application icon (PNG + Windows ICO) with only the stdlib.

Produces desktop/assets/icon.png (256px) and desktop/assets/icon.ico with
16, 32, 48, 64, 128 and 256 pixel PNG-compressed frames.
"""

from __future__ import annotations

import math
import struct
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ASSETS_DIR = ROOT / "desktop" / "assets"


def _lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def _sample(x: float, y: float) -> tuple[int, int, int, int]:
    """Return RGBA (0-255) for a point in a 0..256 design space."""
    # Rounded square mask.
    radius = 54.0
    cx = min(max(x, radius), 256.0 - radius)
    cy = min(max(y, radius), 256.0 - radius)
    if (x - cx) ** 2 + (y - cy) ** 2 > radius**2:
        return (0, 0, 0, 0)

    # Vertical navy gradient background.
    t = min(max(y / 256.0, 0.0), 1.0)
    r = _lerp(33, 10, t)
    g = _lerp(66, 26, t)
    b = _lerp(102, 43, t)

    # Gold border just inside the rounded edge.
    dx_edge = 256.0 - 2 * radius
    inside_x = min(x, 256.0 - x)
    inside_y = min(y, 256.0 - y)
    edge_dist = min(inside_x, inside_y)
    if edge_dist < 10:
        k = max(0.0, 1.0 - abs(edge_dist - 5.0) / 5.5)
        r, g, b = (_lerp(r, 201, k), _lerp(g, 162, k), _lerp(b, 39, k))
    # Outer rounded corner ring approximation.
    if edge_dist >= 10:
        corner_dist = (x - cx) ** 2 + (y - cy) ** 2
        if corner_dist > (radius - 5) ** 2 and (
            (x < radius or x > 256 - radius) and (y < radius or y > 256 - radius)
        ):
            r, g, b = 201, 162, 39

    # Dhamma wheel emblem.
    wx, wy = x - 128.0, y - 130.0
    dist = math.hypot(wx, wy)
    angle = math.atan2(wy, wx)

    def blend_to_gold(amount: float, light: float = 0.0) -> None:
        nonlocal r, g, b
        amount = max(0.0, min(1.0, amount))
        gr = _lerp(201, 236, light)
        gg = _lerp(162, 205, light)
        gb = _lerp(39, 100, light)
        r = _lerp(r, gr, amount)
        g = _lerp(g, gg, amount)
        b = _lerp(b, gb, amount)

    # Outer ring.
    ring = abs(dist - 76.0)
    if ring < 7.0:
        blend_to_gold(1.0 - max(0.0, ring - 4.5) / 2.5, light=0.55)
    # Inner hub.
    if dist < 22.0:
        blend_to_gold(1.0 - max(0.0, dist - 18.0) / 4.0, light=0.5)
    # 8 spokes.
    if 16.0 <= dist <= 74.0:
        nearest = round(angle / (math.pi / 4.0)) * (math.pi / 4.0)
        perp = abs(math.sin(angle - nearest)) * dist
        if perp < 4.2:
            blend_to_gold(1.0 - max(0.0, perp - 2.6) / 1.6, light=0.35)
    return (int(round(r)), int(round(g)), int(round(b)), 255)


def render(size: int, supersample: int = 3) -> bytes:
    """Return raw RGBA bytes for a square size x size image."""
    big = size * supersample
    samples: list[list[tuple[int, int, int, int]]] = []
    scale = 256.0 / big
    for py in range(big):
        row = []
        for px in range(big):
            x = (px + 0.5) * scale
            y = (py + 0.5) * scale
            row.append(_sample(x, y))
        samples.append(row)
    out = bytearray()
    total = supersample * supersample
    for y in range(size):
        for x in range(size):
            r = g = b = a = 0
            for sy in range(supersample):
                for sx in range(supersample):
                    pr, pg, pb, pa = samples[y * supersample + sy][
                        x * supersample + sx
                    ]
                    r += pr * pa
                    g += pg * pa
                    b += pb * pa
                    a += pa
            if a == 0:
                out.extend((0, 0, 0, 0))
            else:
                out.extend(
                    (
                        min(255, round(r / a)),
                        min(255, round(g / a)),
                        min(255, round(b / a)),
                        min(255, round(a / total)),
                    )
                )
    return bytes(out)


def encode_png(size: int, rgba: bytes) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(kind + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", crc)

    raw = bytearray()
    stride = size * 4
    for y in range(size):
        raw.append(0)  # filter: none
        raw.extend(rgba[y * stride : (y + 1) * stride])
    header = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
        + chunk(b"IEND", b"")
    )


def build_ico(frames: list[tuple[int, bytes]]) -> bytes:
    header = struct.pack("<HHH", 0, 1, len(frames))
    directory = bytearray()
    payload = bytearray()
    offset = 6 + 16 * len(frames)
    for size, png in frames:
        dim = 0 if size >= 256 else size
        directory.extend(
            struct.pack(
                "<BBBBHHII",
                dim,
                dim,
                0,
                0,
                1,
                32,
                len(png),
                offset,
            )
        )
        payload.extend(png)
        offset += len(png)
    return header + bytes(directory) + bytes(payload)


def main() -> int:
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    png_256 = encode_png(256, render(256))
    (ASSETS_DIR / "icon.png").write_bytes(png_256)
    frames = []
    for size in (16, 32, 48, 64, 128, 256):
        rgba = render(size, supersample=3 if size <= 64 else 2)
        frames.append((size, encode_png(size, rgba)))
    (ASSETS_DIR / "icon.ico").write_bytes(build_ico(frames))
    print(f"Wrote {ASSETS_DIR / 'icon.png'} and {ASSETS_DIR / 'icon.ico'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
