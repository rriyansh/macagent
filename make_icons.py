import math
import struct
import zlib


def png(size: int, path: str) -> None:
    c = size / 2
    rows = []
    for y in range(size):
        row = bytearray([0])
        for x in range(size):
            d = math.hypot(x - c, y - c)
            if d < size * 0.26:
                a = max(0.0, min(1.0, size * 0.26 - d))
                px = (int(11 + 63 * a), int(13 + 211 * a), int(16 + 117 * a))
            else:
                px = (11, 13, 16)
            row += bytes(px)
        rows.append(bytes(row))
    raw = b"".join(rows)

    def chunk(t: bytes, d: bytes) -> bytes:
        b = struct.pack(">I", len(d)) + t + d
        return b + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)

    data = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw, 9))
        + chunk(b"IEND", b"")
    )
    with open(path, "wb") as f:
        f.write(data)


for s in (180, 192, 512):
    png(s, f"web/icon-{s}.png")
