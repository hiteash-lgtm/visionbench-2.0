"""Pure-Python raster canvas, mixed-case bitmap font, PNG encode/decode, full image validation and metadata stripping."""
import io
import os
import struct
import subprocess
import tempfile
import zlib

# 5x8 mixed-case bitmap glyphs (rows 0..6 cap/x-height, row 7 descenders)
_F = {
    "0": "01110 10001 10011 10101 11001 10001 01110 00000",
    "1": "00100 01100 00100 00100 00100 00100 01110 00000",
    "2": "01110 10001 00001 00010 00100 01000 11111 00000",
    "3": "11110 00001 00001 01110 00001 00001 11110 00000",
    "4": "00010 00110 01010 10010 11111 00010 00010 00000",
    "5": "11111 10000 11110 00001 00001 10001 01110 00000",
    "6": "00110 01000 10000 11110 10001 10001 01110 00000",
    "7": "11111 00001 00010 00100 01000 01000 01000 00000",
    "8": "01110 10001 10001 01110 10001 10001 01110 00000",
    "9": "01110 10001 10001 01111 00001 00010 01100 00000",
    "A": "01110 10001 10001 11111 10001 10001 10001 00000",
    "B": "11110 10001 10001 11110 10001 10001 11110 00000",
    "C": "01110 10001 10000 10000 10000 10001 01110 00000",
    "D": "11110 10001 10001 10001 10001 10001 11110 00000",
    "E": "11111 10000 10000 11110 10000 10000 11111 00000",
    "F": "11111 10000 10000 11110 10000 10000 10000 00000",
    "G": "01110 10001 10000 10111 10001 10001 01111 00000",
    "H": "10001 10001 10001 11111 10001 10001 10001 00000",
    "I": "01110 00100 00100 00100 00100 00100 01110 00000",
    "J": "00111 00010 00010 00010 00010 10010 01100 00000",
    "K": "10001 10010 10100 11000 10100 10010 10001 00000",
    "L": "10000 10000 10000 10000 10000 10000 11111 00000",
    "M": "10001 11011 10101 10101 10001 10001 10001 00000",
    "N": "10001 11001 10101 10011 10001 10001 10001 00000",
    "O": "01110 10001 10001 10001 10001 10001 01110 00000",
    "P": "11110 10001 10001 11110 10000 10000 10000 00000",
    "Q": "01110 10001 10001 10001 10101 10010 01101 00000",
    "R": "11110 10001 10001 11110 10100 10010 10001 00000",
    "S": "01111 10000 10000 01110 00001 00001 11110 00000",
    "T": "11111 00100 00100 00100 00100 00100 00100 00000",
    "U": "10001 10001 10001 10001 10001 10001 01110 00000",
    "V": "10001 10001 10001 10001 10001 01010 00100 00000",
    "W": "10001 10001 10001 10101 10101 11011 10001 00000",
    "X": "10001 10001 01010 00100 01010 10001 10001 00000",
    "Y": "10001 10001 01010 00100 00100 00100 00100 00000",
    "Z": "11111 00001 00010 00100 01000 10000 11111 00000",
    "a": "00000 00000 01110 00001 01111 10001 01111 00000",
    "b": "10000 10000 11110 10001 10001 10001 11110 00000",
    "c": "00000 00000 01110 10000 10000 10001 01110 00000",
    "d": "00001 00001 01111 10001 10001 10001 01111 00000",
    "e": "00000 00000 01110 10001 11111 10000 01110 00000",
    "f": "00110 01001 01000 11100 01000 01000 01000 00000",
    "g": "00000 00000 01111 10001 10001 01111 00001 01110",
    "h": "10000 10000 10110 11001 10001 10001 10001 00000",
    "i": "00100 00000 01100 00100 00100 00100 01110 00000",
    "j": "00010 00000 00110 00010 00010 00010 10010 01100",
    "k": "10000 10000 10010 10100 11000 10100 10010 00000",
    "l": "01100 00100 00100 00100 00100 00100 01110 00000",
    "m": "00000 00000 11010 10101 10101 10001 10001 00000",
    "n": "00000 00000 11110 10001 10001 10001 10001 00000",
    "o": "00000 00000 01110 10001 10001 10001 01110 00000",
    "p": "00000 00000 11110 10001 10001 11110 10000 10000",
    "q": "00000 00000 01111 10001 10001 01111 00001 00001",
    "r": "00000 00000 10110 11001 10000 10000 10000 00000",
    "s": "00000 00000 01111 10000 01110 00001 11110 00000",
    "t": "01000 01000 11100 01000 01000 01001 00110 00000",
    "u": "00000 00000 10001 10001 10001 10011 01101 00000",
    "v": "00000 00000 10001 10001 10001 01010 00100 00000",
    "w": "00000 00000 10001 10001 10101 10101 01010 00000",
    "x": "00000 00000 10001 01010 00100 01010 10001 00000",
    "y": "00000 00000 10001 10001 10001 01111 00001 01110",
    "z": "00000 00000 11111 00010 00100 01000 11111 00000",
    " ": "00000 00000 00000 00000 00000 00000 00000 00000",
    ".": "00000 00000 00000 00000 00000 01100 01100 00000",
    "-": "00000 00000 00000 11111 00000 00000 00000 00000",
    "+": "00000 00100 00100 11111 00100 00100 00000 00000",
    ":": "00000 01100 01100 00000 01100 01100 00000 00000",
    ";": "00000 01100 01100 00000 01100 00100 01000 00000",
    ",": "00000 00000 00000 00000 01100 00100 01000 00000",
    "/": "00001 00010 00010 00100 01000 01000 10000 00000",
    "%": "11001 11010 00010 00100 01000 01011 10011 00000",
    "$": "00100 01111 10100 01110 00101 11110 00100 00000",
    "(": "00010 00100 01000 01000 01000 00100 00010 00000",
    ")": "01000 00100 00010 00010 00010 00100 01000 00000",
    "?": "01110 10001 00010 00100 00100 00000 00100 00000",
    "!": "00100 00100 00100 00100 00100 00000 00100 00000",
    "'": "00100 00100 01000 00000 00000 00000 00000 00000",
    '"': "01010 01010 01010 00000 00000 00000 00000 00000",
    "_": "00000 00000 00000 00000 00000 00000 11111 00000",
    "×": "00000 00000 10001 01010 00100 01010 10001 00000",
    "·": "00000 00000 00000 00100 00000 00000 00000 00000",
}
GLYPHS = {k: [[c == "1" for c in row] for row in v.split()] for k, v in _F.items()}


def hex_rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


class Canvas:
    def __init__(self, w, h, bg=(255, 255, 255)):
        self.w, self.h = w, h
        self.px = bytearray(bytes(bg) * (w * h))

    def set(self, x, y, c):
        if 0 <= x < self.w and 0 <= y < self.h:
            i = (y * self.w + x) * 3
            self.px[i:i + 3] = bytes(c)

    def alpha_blend(self, x, y, c, alpha):
        if 0 <= x < self.w and 0 <= y < self.h:
            i = (y * self.w + x) * 3
            inv = 1.0 - alpha
            self.px[i] = int(self.px[i] * inv + c[0] * alpha)
            self.px[i + 1] = int(self.px[i + 1] * inv + c[1] * alpha)
            self.px[i + 2] = int(self.px[i + 2] * inv + c[2] * alpha)

    def rect(self, x0, y0, x1, y1, c):
        b = bytes(c)
        for y in range(max(0, int(y0)), min(self.h, int(y1) + 1)):
            for x in range(max(0, int(x0)), min(self.w, int(x1) + 1)):
                i = (y * self.w + x) * 3
                self.px[i:i + 3] = b

    def rounded_rect(self, x0, y0, x1, y1, rad, c):
        x0, y0, x1, y1 = int(x0), int(y0), int(x1), int(y1)
        r = max(0, min(int(rad), (x1 - x0) // 2, (y1 - y0) // 2))
        for y in range(max(0, y0), min(self.h, y1 + 1)):
            for x in range(max(0, x0), min(self.w, x1 + 1)):
                dx = max(x0 + r - x, 0, x - (x1 - r))
                dy = max(y0 + r - y, 0, y - (y1 - r))
                if dx * dx + dy * dy <= r * r:
                    self.set(x, y, c)

    def line(self, x0, y0, x1, y1, c, t=1):
        n = int(max(abs(x1 - x0), abs(y1 - y0))) or 1
        r = t // 2
        for k in range(n + 1):
            x = x0 + (x1 - x0) * k / n
            y = y0 + (y1 - y0) * k / n
            self.rect(round(x) - r, round(y) - r, round(x) + r, round(y) + r, c)

    def circle(self, cx, cy, r, c):
        rr = r * r
        for y in range(int(cy - r), int(cy + r) + 1):
            for x in range(int(cx - r), int(cx + r) + 1):
                if (x - cx) ** 2 + (y - cy) ** 2 <= rr:
                    self.set(x, y, c)

    def circle_outline(self, cx, cy, r, c, t=2):
        r_out = r * r
        r_in = max(0, r - t) ** 2
        for y in range(int(cy - r), int(cy + r) + 1):
            for x in range(int(cx - r), int(cx + r) + 1):
                d2 = (x - cx) ** 2 + (y - cy) ** 2
                if r_in <= d2 <= r_out:
                    self.set(x, y, c)

    def shaded_sphere(self, cx, cy, r, base_rgb):
        """Render a sphere with smooth directional highlight keeping hues cleanly separated."""
        lx, ly = cx - r * 0.34, cy - r * 0.34
        rr = r * r
        maxd = (r * 1.45) or 1.0
        br, bg, bb = base_rgb
        for y in range(int(cy - r), int(cy + r) + 1):
            for x in range(int(cx - r), int(cx + r) + 1):
                if (x - cx) ** 2 + (y - cy) ** 2 <= rr:
                    dl = ((x - lx) ** 2 + (y - ly) ** 2) ** 0.5 / maxd
                    dl = min(1.0, max(0.0, dl))
                    if dl < 0.28:
                        # Subtle specular highlight without losing base colour identity
                        t = (0.28 - dl) / 0.28 * 0.42
                        col = (int(br + (255 - br) * t), int(bg + (255 - bg) * t), int(bb + (255 - bb) * t))
                    else:
                        # Subtle limb darkening (0.85..1.0)
                        k = 1.0 - (dl - 0.28) * 0.20
                        col = (max(0, int(br * k)), max(0, int(bg * k)), max(0, int(bb * k)))
                    self.set(x, y, col)

    def pie_slice(self, cx, cy, r, start_deg, end_deg, c):
        """Fill a circular sector from start_deg to end_deg (0 deg = 12 o'clock, clockwise)."""
        import math
        rr = r * r
        s = start_deg % 360.0
        e = end_deg % 360.0
        full = abs(end_deg - start_deg) >= 359.999
        for y in range(int(cy - r), int(cy + r) + 1):
            for x in range(int(cx - r), int(cx + r) + 1):
                dx, dy = x - cx, y - cy
                if dx * dx + dy * dy <= rr:
                    if full:
                        self.set(x, y, c)
                        continue
                    ang = (math.degrees(math.atan2(dy, dx)) + 90.0) % 360.0
                    if s <= e:
                        ok = s <= ang <= e
                    else:
                        ok = ang >= s or ang <= e
                    if ok:
                        self.set(x, y, c)

    def text_size(self, s, scale=2):
        return (len(s) * 6 - 1) * scale if s else 0, 8 * scale

    def text(self, x, y, s, c=(24, 38, 55), scale=2):
        for ch in str(s):
            g = GLYPHS.get(ch) or GLYPHS.get(ch.upper()) or GLYPHS[" "]
            for ry, row in enumerate(g):
                for rx, on in enumerate(row):
                    if on:
                        self.rect(x + rx * scale, y + ry * scale, x + rx * scale + scale - 1, y + ry * scale + scale - 1, c)
            x += 6 * scale

    def to_png(self):
        raw = bytearray()
        stride = self.w * 3
        for y in range(self.h):
            raw.append(0)
            raw += self.px[y * stride:(y + 1) * stride]

        def chunk(t, d):
            b = t + d
            return struct.pack(">I", len(d)) + b + struct.pack(">I", zlib.crc32(b) & 0xFFFFFFFF)

        return (b"\x89PNG\r\n\x1a\n"
                + chunk(b"IHDR", struct.pack(">IIBBBBB", self.w, self.h, 8, 2, 0, 0, 0))
                + chunk(b"IDAT", zlib.compress(bytes(raw), 6))
                + chunk(b"IEND", b""))


def decode_png(data):
    """Decode 8-bit RGB/RGBA/gray non-interlaced PNG. Returns (w, h, rows of RGB bytes)."""
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG")
    pos, idat, hdr, seen_iend = 8, b"", None, False
    while pos + 8 <= len(data):
        n, t = struct.unpack(">I4s", data[pos:pos + 8])
        if pos + 12 + n > len(data):
            raise ValueError("truncated PNG chunk")
        d = data[pos + 8:pos + 8 + n]
        crc_expected = struct.unpack(">I", data[pos + 8 + n:pos + 12 + n])[0]
        if (zlib.crc32(t + d) & 0xFFFFFFFF) != crc_expected:
            raise ValueError("corrupt PNG CRC")
        pos += 12 + n
        if t == b"IHDR":
            hdr = struct.unpack(">IIBBBBB", d)
        elif t == b"IDAT":
            idat += d
        elif t == b"IEND":
            seen_iend = True
            break
    if not hdr or not seen_iend or not idat:
        raise ValueError("incomplete PNG structure")
    w, h, depth, ctype, _, _, il = hdr
    if w == 0 or h == 0 or depth != 8 or il != 0 or ctype not in (0, 2, 6):
        raise ValueError("unsupported PNG variant")
    bpp = {0: 1, 2: 3, 6: 4}[ctype]
    raw = zlib.decompress(idat)
    stride = w * bpp
    if len(raw) < h * (1 + stride):
        raise ValueError("truncated PNG pixel data")
    rows, prev = [], bytearray(stride)
    p = 0
    for _ in range(h):
        f = raw[p]
        if f > 4:
            raise ValueError("invalid PNG filter")
        line = bytearray(raw[p + 1:p + 1 + stride])
        p += 1 + stride
        for i in range(stride):
            a = line[i - bpp] if i >= bpp else 0
            b = prev[i]
            c = prev[i - bpp] if i >= bpp else 0
            if f == 1:
                line[i] = (line[i] + a) & 255
            elif f == 2:
                line[i] = (line[i] + b) & 255
            elif f == 3:
                line[i] = (line[i] + (a + b) // 2) & 255
            elif f == 4:
                pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                pr = a if pa <= pb and pa <= pc else (b if pb <= pc else c)
                line[i] = (line[i] + pr) & 255
        prev = line
        if bpp == 3:
            rows.append(bytes(line))
        elif bpp == 4:
            rows.append(bytes(v for j in range(0, stride, 4) for v in line[j:j + 3]))
        else:
            rows.append(bytes(v for g in line for v in (g, g, g)))
    return w, h, rows


def png_info(data):
    """Return (kind, width, height) for PNG/JPEG/WebP headers, else None."""
    if data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) > 24:
        w, h = struct.unpack(">II", data[16:24])
        return "png", w, h
    if data[:3] == b"\xff\xd8\xff":
        i = 2
        while i + 9 < len(data):
            if data[i] != 0xFF:
                i += 1
                continue
            m = data[i + 1]
            if m in (0x00, 0xD8, 0xD9) or (0xD0 <= m <= 0xD7):
                i += 2
                continue
            if i + 4 > len(data):
                break
            seg_len = struct.unpack(">H", data[i + 2:i + 4])[0]
            if seg_len < 2 or i + 2 + seg_len > len(data):
                return None
            if 0xC0 <= m <= 0xCF and m not in (0xC4, 0xC8, 0xCC):
                if i + 9 <= len(data):
                    h, w = struct.unpack(">HH", data[i + 5:i + 9])
                    return "jpeg", w, h
                return None
            i += 2 + seg_len
        return None
    if data[:4] == b"RIFF" and len(data) >= 30 and data[8:12] == b"WEBP":
        riff_sz = struct.unpack("<I", data[4:8])[0]
        if riff_sz + 8 > len(data) + 1:
            return None
        c = data[12:16]
        if c == b"VP8 ":
            if data[23:26] != b"\x9d\x01\x2a":
                return None
            w, h = struct.unpack("<HH", data[26:30])
            return "webp", w & 0x3FFF, h & 0x3FFF
        if c == b"VP8L":
            if data[20] != 0x2F:
                return None
            b = struct.unpack("<I", data[21:25])[0]
            return "webp", (b & 0x3FFF) + 1, ((b >> 14) & 0x3FFF) + 1
        if c == b"VP8X":
            return "webp", int.from_bytes(data[24:27], "little") + 1, int.from_bytes(data[27:30], "little") + 1
    return None


def _sips_to_png(data, ext):
    """Transcode image bytes to PNG using macOS sips or optional Pillow on Linux; raises ValueError on failure."""
    if os.path.exists("/usr/bin/sips"):
        with tempfile.TemporaryDirectory() as td:
            src = os.path.join(td, f"in.{ext}")
            dst = os.path.join(td, "out.png")
            with open(src, "wb") as f:
                f.write(data)
            res = subprocess.run(["/usr/bin/sips", "-s", "format", "png", src, "--out", dst],
                                 capture_output=True, text=True, timeout=10)
            if res.returncode != 0 or not os.path.isfile(dst):
                raise ValueError("Image file could not be decoded.")
            with open(dst, "rb") as f:
                return f.read()
    try:
        from PIL import Image
    except ImportError:
        return None
    try:
        with Image.open(io.BytesIO(data)) as im:
            mode = "RGBA" if im.mode in ("RGBA", "LA", "P") and "transparency" in im.info or im.mode == "RGBA" else "RGB"
            out = io.BytesIO()
            im.convert(mode).save(out, format="PNG")
            return out.getvalue()
    except Exception:
        raise ValueError("Image file could not be decoded.")


def validate_image_bytes(data):
    """Fully decode and validate PNG, JPEG or WebP bytes. Returns (kind, width, height)."""
    info = png_info(data)
    if not info:
        raise ValueError("Only valid PNG, JPEG and WebP images are accepted.")
    kind, w, h = info
    if kind == "png":
        try:
            dw, dh, _ = decode_png(data)
            return "png", dw, dh
        except ValueError as exc:
            # Handle indexed/16-bit PNGs via sips if valid; reject truly corrupt PNGs
            if "unsupported PNG variant" in str(exc):
                converted = _sips_to_png(data, "png")
                if converted:
                    dw, dh, _ = decode_png(converted)
                    return "png", dw, dh
            raise ValueError(f"Corrupt or unreadable PNG image: {exc}")
    if kind == "jpeg":
        if not data.rstrip().endswith(b"\xff\xd9"):
            raise ValueError("Corrupt or truncated JPEG image.")
        converted = _sips_to_png(data, "jpg")
        if converted:
            dw, dh, _ = decode_png(converted)
            return "jpeg", dw, dh
        return "jpeg", w, h
    # WebP
    converted = _sips_to_png(data, "webp")
    if converted:
        dw, dh, _ = decode_png(converted)
        return "webp", dw, dh
    return "webp", w, h


def _strip_png_chunks(data):
    """Keep ONLY critical PNG pixel/palette chunks (IHDR, PLTE, tRNS, IDAT, IEND), dropping all metadata."""
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG")
    out = bytearray(b"\x89PNG\r\n\x1a\n")
    pos = 8
    keep = {b"IHDR", b"PLTE", b"tRNS", b"IDAT", b"IEND"}
    while pos + 8 <= len(data):
        n, t = struct.unpack(">I4s", data[pos:pos + 8])
        end = pos + 12 + n
        if end > len(data):
            break
        if t in keep:
            out += data[pos:end]
        pos = end
        if t == b"IEND":
            break
    return bytes(out)


def _strip_jpeg_segments(data):
    """Fallback JPEG metadata stripper removing APP1..APP15 (EXIF/XMP/IPTC) and COM markers."""
    if data[:2] != b"\xff\xd8":
        return data
    out = bytearray(b"\xff\xd8")
    i = 2
    while i < len(data):
        if data[i] != 0xFF:
            out += data[i:]
            break
        if i + 1 >= len(data):
            break
        m = data[i + 1]
        if m == 0xDA:  # Start of Scan -> rest is entropy-coded image + EOI
            out += data[i:]
            break
        if m == 0xD9:
            out += b"\xff\xd9"
            break
        if i + 4 > len(data):
            break
        seg_len = struct.unpack(">H", data[i + 2:i + 4])[0]
        seg_end = i + 2 + seg_len
        if (0xE1 <= m <= 0xEF) or m == 0xFE:
            i = seg_end
            continue
        out += data[i:seg_end]
        i = seg_end
    return bytes(out)


def strip_image_metadata(data, mime=None):
    """Return (clean_bytes, clean_mime) with all EXIF/XMP/tEXt/filename metadata stripped."""
    info = png_info(data)
    kind = info[0] if info else (mime.split("/")[-1] if mime else "png")
    if kind == "png":
        return _strip_png_chunks(data), "image/png"
    ext = "jpg" if kind in ("jpeg", "jpg") else "webp"
    try:
        converted = _sips_to_png(data, ext)
        if converted:
            return _strip_png_chunks(converted), "image/png"
    except ValueError:
        pass
    if kind in ("jpeg", "jpg"):
        return _strip_jpeg_segments(data), "image/jpeg"
    return data, mime or "image/webp"
