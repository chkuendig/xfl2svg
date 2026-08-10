"""Extract bitmaps embedded in an XFL project's ``bin/*.dat`` files.

Animate stores imported bitmaps in a proprietary format under ``bin/``:

    u16  magic (0x0503)
    u16  row bytes (width * 4)
    u16  width
    u16  height
    ...  (unidentified header fields up to offset 0x1A)
    then a sequence of chunks, each ``u16 length`` followed by that many
    bytes, which concatenate into a single zlib stream of ARGB rows.

Designers sometimes paste full-screen mockups into a project as reference
bitmaps, so this can recover artwork that exists nowhere else. The PNG
encoder is hand-rolled to keep xfl2svg dependency-free.
"""

import os
import struct
import zlib

CHUNKS_OFFSET = 0x1A
MAGIC = b"\x03\x05"


def decode_dat(data):
    """Decode one ``bin/*.dat`` bitmap. Returns (width, height, rgba_bytes).

    Raises ValueError if the data does not look like a bitmap .dat.
    """
    if data[:2] != MAGIC:
        raise ValueError("not a bitmap .dat (bad magic)")
    row_bytes, width, height = struct.unpack("<HHH", data[2:8])
    if row_bytes != width * 4:
        raise ValueError("unsupported pixel format (row bytes != width * 4)")

    pos = CHUNKS_OFFSET
    chunks = []
    while pos + 2 <= len(data):
        (length,) = struct.unpack("<H", data[pos : pos + 2])
        pos += 2
        if length == 0:
            break
        chunks.append(data[pos : pos + length])
        pos += length
    argb = zlib.decompress(b"".join(chunks))

    expected = row_bytes * height
    if len(argb) < expected:
        raise ValueError(f"short pixel data: {len(argb)} < {expected}")

    # ARGB -> RGBA
    argb = argb[:expected]
    rgba = bytearray(expected)
    rgba[0::4] = argb[1::4]
    rgba[1::4] = argb[2::4]
    rgba[2::4] = argb[3::4]
    rgba[3::4] = argb[0::4]
    return width, height, bytes(rgba)


def write_png(path, width, height, rgba):
    """Write RGBA pixels as a PNG (filter 0), no dependencies needed."""

    def chunk(tag, payload):
        data = tag + payload
        return (
            struct.pack(">I", len(payload))
            + data
            + struct.pack(">I", zlib.crc32(data) & 0xFFFFFFFF)
        )

    raw = b"".join(
        b"\x00" + rgba[y * width * 4 : (y + 1) * width * 4] for y in range(height)
    )
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n")
        f.write(chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)))
        f.write(chunk(b"IDAT", zlib.compress(raw, 9)))
        f.write(chunk(b"IEND", b""))


def extract_bitmaps(zip_file, output_dir, sanitize):
    """Extract every decodable ``bin/*.dat`` bitmap to ``output_dir``.

    Args:
        zip_file: the opened .fla ZipFile
        output_dir: directory to write PNGs into (created if needed)
        sanitize: filename sanitizer, e.g. ``__main__.sanitize_filename``

    Returns the number of bitmaps written.
    """
    os.makedirs(output_dir, exist_ok=True)
    count = 0
    for name in sorted(zip_file.namelist()):
        base = os.path.basename(name)
        if not (name.startswith("bin/") and base.endswith(".dat")):
            continue
        data = zip_file.read(name)
        try:
            width, height, rgba = decode_dat(data)
        except (ValueError, zlib.error, struct.error) as exc:
            print(f"Skipping {name}: {exc}")
            continue
        count += 1
        out = os.path.join(output_dir, sanitize(os.path.splitext(base)[0], ".png"))
        write_png(out, width, height, rgba)
        print(f"Wrote {out} ({width}x{height})")
    return count
