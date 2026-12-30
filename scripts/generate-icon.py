"""Generate a crisp monochrome multi-resolution Windows .ico and .png icon without extra deps."""

from __future__ import annotations

import struct
import zlib
from pathlib import Path

ICON_SIZES: tuple[int, ...] = (16, 24, 32, 48, 64, 128, 256)


def _encode_png(width: int, height: int, rgba: bytearray) -> bytes:
    """Encode raw top-down RGBA bytes into a PNG byte stream."""

    def chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    raw_rows = bytearray()
    stride = width * 4
    for y in range(height):
        raw_rows.append(0)
        start = y * stride
        raw_rows.extend(rgba[start : start + stride])

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    idat = zlib.compress(bytes(raw_rows), level=9)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", idat)
        + chunk(b"IEND", b"")
    )


def _draw_monochrome_icon(size: int) -> bytearray:
    """Render #111111 dark tile with #333333 subtle border and #FFFFFF PA geometric mark."""
    buf = bytearray(size * size * 4)

    def put_px(x: int, y: int, r: int, g: int, b: int, a: int = 255) -> None:
        if 0 <= x < size and 0 <= y < size:
            idx = (y * size + x) * 4
            buf[idx : idx + 4] = bytes((r, g, b, a))

    def fill_rect(x0: int, y0: int, x1: int, y1: int, r: int, g: int, b: int) -> None:
        for y in range(max(0, y0), min(size, y1)):
            for x in range(max(0, x0), min(size, x1)):
                put_px(x, y, r, g, b)

    # Outer transparent corner clipping for rounded feel at >=24px
    margin = max(1, size // 16)
    border = max(1, size // 24)

    # Fill outer border (#333333)
    fill_rect(0, 0, size, size, 0x33, 0x33, 0x33)
    # Inner primary dark surface (#111111)
    fill_rect(border, border, size - border, size - border, 0x11, 0x11, 0x11)

    # Trim extreme 1px corners to transparent on icons >= 24px
    if size >= 24:
        for cx, cy in ((0, 0), (size - 1, 0), (0, size - 1), (size - 1, size - 1)):
            put_px(cx, cy, 0, 0, 0, 0)

    # Draw crisp white geometric monogram bar emblem inside canvas
    u = size / 32.0
    # Outer white accent bracket frame (subtle minimal emblem: "PA" geometric mark)
    # Left 'P' vertical stem + upper loop
    p_x0 = int(round(7 * u))
    p_x1 = int(round(10 * u))
    p_y0 = int(round(9 * u))
    p_y1 = int(round(23 * u))
    fill_rect(p_x0, p_y0, max(p_x0 + 1, p_x1), p_y1, 0xFF, 0xFF, 0xFF)
    fill_rect(p_x0, p_y0, int(round(15 * u)), int(round(11.5 * u)), 0xFF, 0xFF, 0xFF)
    fill_rect(p_x0, int(round(15 * u)), int(round(15 * u)), int(round(17.5 * u)), 0xFF, 0xFF, 0xFF)
    fill_rect(int(round(12.8 * u)), p_y0, int(round(15.2 * u)), int(round(17.5 * u)), 0xFF, 0xFF, 0xFF)

    # Right 'A' geometric chevron + crossbar
    a_left = int(round(17.5 * u))
    a_right = int(round(25 * u))
    a_stem = max(1, int(round(2.4 * u)))
    fill_rect(a_left, p_y0, a_left + a_stem, p_y1, 0xFF, 0xFF, 0xFF)
    fill_rect(a_right - a_stem, p_y0, a_right, p_y1, 0xFF, 0xFF, 0xFF)
    fill_rect(a_left, p_y0, a_right, int(round(11.5 * u)), 0xFF, 0xFF, 0xFF)
    fill_rect(a_left, int(round(15 * u)), a_right, int(round(17.5 * u)), 0xFF, 0xFF, 0xFF)
    _ = margin
    return buf


def build_ico(output_ico: Path, output_png: Path) -> None:
    """Write multi-resolution PNG-in-ICO file plus 256x256 PNG icon."""
    output_ico.parent.mkdir(parents=True, exist_ok=True)
    frames: list[tuple[int, bytes]] = []
    for sz in ICON_SIZES:
        rgba = _draw_monochrome_icon(sz)
        png_bytes = _encode_png(sz, sz, rgba)
        frames.append((sz, png_bytes))
        if sz == 256:
            output_png.write_bytes(png_bytes)

    header = struct.pack("<HHH", 0, 1, len(frames))
    offset = 6 + 16 * len(frames)
    entries = bytearray()
    payload = bytearray()
    for sz, png_bytes in frames:
        w_byte = 0 if sz >= 256 else sz
        h_byte = 0 if sz >= 256 else sz
        entries.extend(
            struct.pack("<BBBBHHII", w_byte, h_byte, 0, 0, 1, 32, len(png_bytes), offset)
        )
        payload.extend(png_bytes)
        offset += len(png_bytes)

    output_ico.write_bytes(header + bytes(entries) + bytes(payload))


if __name__ == "__main__":
    repo_root = Path(__file__).resolve().parents[1]
    public_dir = repo_root / "desktop" / "public"
    build_ico(public_dir / "icon.ico", public_dir / "icon.png")
    print(f"Generated {public_dir / 'icon.ico'} and {public_dir / 'icon.png'}")
