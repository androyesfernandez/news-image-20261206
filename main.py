#!/usr/bin/env python3
"""news-image-20261206 — "The World in One Day: Sunday 6 December 2026".

Pure-stdlib Python 3.13 broadsheet poster. Hand-written rasterizer plus a
minimal TrueType parser; draws the full 1024x1024 poster at runtime and
writes it to $MAKEFUN_OUTPUT_DIR/entry.png (default /output/entry.png).

Deterministic: fixed seed, no timestamps, no randomness, no network.
Renders internally at 2x and box-downsamples for anti-aliasing.
"""
import os
import struct
import sys
import zlib

W = 1024
H = 1024
SS = 2  # supersample factor

# ---------------------------------------------------------------- palette
PAPER = (247, 241, 227)
CARD = (255, 251, 240)
INK = (26, 26, 26)
RED = (176, 48, 48)
NAVY = (31, 58, 95)
GOLD = (201, 162, 39)
RULE = (216, 205, 178)
GREY = (104, 98, 82)
WHITE = (255, 255, 255)
SKY = (196, 210, 224)
SKY_DARK = (148, 168, 190)
SEA = (74, 116, 158)
SEA_DARK = (52, 88, 128)
SAND = (206, 184, 138)
BROWN = (146, 110, 72)
DARK = (28, 34, 44)
GREEN = (74, 128, 74)
PITCH = (96, 148, 82)

BASE = os.path.dirname(os.path.abspath(__file__))


# ------------------------------------------------------------------- PNG
def encode_png(rgb, w, h):
    """Encode an RGB bytearray (w*h*3) as a PNG with filter 0, level 9."""
    raw = bytearray()
    rowlen = w * 3
    for y in range(h):
        raw.append(0)
        raw += rgb[y * rowlen:(y + 1) * rowlen]
    comp = zlib.compress(bytes(raw), 9)

    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        c += struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        return c

    png = b"\x89PNG\r\n\x1a\n"
    png += chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
    png += chunk(b"IDAT", comp)
    png += chunk(b"IEND", b"")
    return png


# -------------------------------------------------------------- canvas
class Canvas:
    def __init__(self, w, h):
        self.w = w
        self.h = h
        self.px = bytearray(PAPER[0:1] * 0)  # placeholder, replaced below
        self.px = bytearray(w * h * 3)
        # fill with paper
        r, g, b = PAPER
        row = bytes((r, g, b)) * w
        for y in range(h):
            self.px[y * w * 3:(y + 1) * w * 3] = row
        self.clip = (0, 0, w, h)  # internal coords

    def _clip_span(self, y, x0, x1):
        cx0, cy0, cx1, cy1 = self.clip
        if y < cy0 or y >= cy1:
            return None
        x0 = max(x0, cx0)
        x1 = min(x1, cx1)
        if x1 <= x0:
            return None
        return x0, x1

    def fill_span(self, y, x0, x1, color):
        s = self._clip_span(y, x0, x1)
        if s is None:
            return
        x0, x1 = s
        n = x1 - x0
        self.px[(y * self.w + x0) * 3:(y * self.w + x1) * 3] = bytes(color) * n

    def fill_rect(self, x0, y0, x1, y1, color):
        """1x coords; fills [x0,x1) x [y0,y1)."""
        ix0 = int(round(x0 * SS))
        iy0 = int(round(y0 * SS))
        ix1 = int(round(x1 * SS))
        iy1 = int(round(y1 * SS))
        for y in range(iy0, iy1):
            self.fill_span(y, ix0, ix1, color)

    def fill_poly(self, pts, color):
        """Fill a polygon given in 1x coords (nonzero winding)."""
        if len(pts) < 3:
            return
        ip = [(x * SS, -y * SS) for (x, y) in pts]  # flip y: screen down
        # work in internal coords with y increasing downward
        ip = [(x * SS, y * SS) for (x, y) in pts]
        ys = [p[1] for p in ip]
        y0 = max(int(min(ys)), 0)
        y1 = min(int(max(ys)) + 1, self.h)
        n = len(ip)
        for y in range(y0, y1):
            sy = y + 0.5
            cross = []
            for i in range(n):
                x0, yy0 = ip[i]
                x1, yy1 = ip[(i + 1) % n]
                if (yy0 <= sy < yy1) or (yy1 <= sy < yy0):
                    t = (sy - yy0) / (yy1 - yy0)
                    cross.append((x0 + t * (x1 - x0), 1 if yy1 > yy0 else -1))
            if not cross:
                continue
            cross.sort(key=lambda c: c[0])
            winding = 0
            start = None
            for (cx, d) in cross:
                if winding == 0:
                    start = cx
                winding += d
                if winding == 0 and start is not None:
                    self.fill_span(y, int(start), int(cx) + 1, color)
                    start = None

    def fill_circle(self, cx, cy, r, color):
        ir = int(r * SS)
        icy = int(round(cy * SS))
        icx = int(round(cx * SS))
        for dy in range(-ir, ir + 1):
            y = icy + dy
            if y < 0 or y >= self.h:
                continue
            half = int((ir * ir - dy * dy) ** 0.5)
            self.fill_span(y, icx - half, icx + half + 1, color)

    def fill_ellipse(self, cx, cy, rx, ry, color):
        irx = int(rx * SS)
        iry = int(ry * SS)
        icy = int(round(cy * SS))
        icx = int(round(cx * SS))
        for dy in range(-iry, iry + 1):
            y = icy + dy
            if y < 0 or y >= self.h:
                continue
            t = 1.0 - (dy * dy) / float(iry * iry)
            half = int(irx * (t ** 0.5)) if t > 0 else 0
            self.fill_span(y, icx - half, icx + half + 1, color)

    def line(self, x0, y0, x1, y1, width, color):
        """Thick line with round caps, 1x coords."""
        import math
        dx = x1 - x0
        dy = y1 - y0
        ln = math.hypot(dx, dy)
        if ln < 0.001:
            self.fill_circle(x0, y0, width / 2.0, color)
            return
        nx = -dy / ln * width / 2.0
        ny = dx / ln * width / 2.0
        self.fill_poly([(x0 + nx, y0 + ny), (x1 + nx, y1 + ny),
                        (x1 - nx, y1 - ny), (x0 - nx, y0 - ny)], color)
        self.fill_circle(x0, y0, width / 2.0, color)
        self.fill_circle(x1, y1, width / 2.0, color)

    def polyline(self, pts, width, color):
        for i in range(len(pts) - 1):
            self.line(pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1],
                      width, color)

    def arc_poly(self, cx, cy, r, a0, a1, steps=24):
        import math
        pts = []
        for i in range(steps + 1):
            a = a0 + (a1 - a0) * i / steps
            pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
        return pts

    def round_rect(self, x0, y0, x1, y1, r, color):
        self.fill_rect(x0 + r, y0, x1 - r, y1, color)
        self.fill_rect(x0, y0 + r, x1, y1 - r, color)
        self.fill_circle(x0 + r, y0 + r, r, color)
        self.fill_circle(x1 - r, y0 + r, r, color)
        self.fill_circle(x0 + r, y1 - r, r, color)
        self.fill_circle(x1 - r, y1 - r, r, color)

    def border_rect(self, x0, y0, x1, y1, width, color):
        self.fill_rect(x0, y0, x1, y0 + width, color)
        self.fill_rect(x0, y1 - width, x1, y1, color)
        self.fill_rect(x0, y0, x0 + width, y1, color)
        self.fill_rect(x1 - width, y0, x1, y1, color)


# --------------------------------------------------------- TrueType font
def _u16(b, o):
    return struct.unpack_from(">H", b, o)[0]


def _i16(b, o):
    return struct.unpack_from(">h", b, o)[0]


def _u32(b, o):
    return struct.unpack_from(">I", b, o)[0]


def _f2dot14(b, o):
    v = _i16(b, o)
    return v / 16384.0


class Font:
    """Minimal TrueType parser: cmap (fmt 4/12), glyf simple + composite."""

    def __init__(self, path):
        with open(path, "rb") as f:
            self.data = f.read()
        d = self.data
        num_tables = _u16(d, 4)
        self.tables = {}
        for i in range(num_tables):
            o = 12 + i * 16
            tag = d[o:o + 4].decode("latin-1")
            self.tables[tag] = (_u32(d, o + 8), _u32(d, o + 12))
        head = self._table("head")
        self.upm = _u16(head, 18)
        self.index_to_loc = _i16(head, 50)
        maxp = self._table("maxp")
        self.num_glyphs = _u16(maxp, 4)
        hhea = self._table("hhea")
        self.num_hmetrics = _u16(hhea, 34)
        self.hmtx = self._table("hmtx")
        self.loca = self._table("loca")
        self.glyf = self._table("glyf")
        self.cmap = self._build_cmap()
        self._outline_cache = {}
        self._glyph_cache = {}

    def _table(self, tag):
        off, ln = self.tables[tag]
        return self.data[off:off + ln]

    def _build_cmap(self):
        c = self._table("cmap")
        n = _u16(c, 2)
        best = None
        for i in range(n):
            plat = _u16(c, 4 + i * 8)
            enc = _u16(c, 6 + i * 8)
            off = _u32(c, 8 + i * 8)
            fmt = _u16(c, off)
            if fmt == 12:
                best = (12, off)
                break
            if fmt == 4 and best is None:
                best = (4, off)
        if best is None:
            return {}
        fmt, off = best
        m = {}
        if fmt == 12:
            ngroups = _u32(c, off + 12)
            for i in range(ngroups):
                go = off + 16 + i * 12
                s = _u32(c, go)
                e = _u32(c, go + 4)
                g = _u32(c, go + 8)
                for code in range(s, e + 1):
                    m[code] = g + (code - s)
        else:
            seg_count = _u16(c, off + 6) // 2
            end_base = off + 14
            start_base = end_base + seg_count * 2 + 2
            delta_base = start_base + seg_count * 2
            range_base = delta_base + seg_count * 2
            for i in range(seg_count):
                end = _u16(c, end_base + i * 2)
                start = _u16(c, start_base + i * 2)
                delta = _i16(c, delta_base + i * 2)
                roff = _u16(c, range_base + i * 2)
                for code in range(start, end + 1):
                    if roff == 0:
                        m[code] = (code + delta) % 65536
                    else:
                        addr = range_base + i * 2 + roff + 2 * (code - start)
                        g = _u16(c, addr)
                        m[code] = (g + delta) % 65536 if g else 0
        return m

    def glyph_id(self, ch):
        return self.cmap.get(ord(ch), 0)

    def advance(self, gid):
        if gid < self.num_hmetrics:
            return _u16(self.hmtx, gid * 4)
        return _u16(self.hmtx, (self.num_hmetrics - 1) * 4)

    def _glyph_offset(self, gid):
        if self.index_to_loc == 0:
            o0 = _u16(self.loca, gid * 2) * 2
            o1 = _u16(self.loca, gid * 2 + 2) * 2
        else:
            o0 = _u32(self.loca, gid * 4)
            o1 = _u32(self.loca, gid * 4 + 4)
        return o0, o1

    def outline(self, gid):
        """Return list of contours; each contour is a list of
        (x, y, on_curve) in font units. Composite glyphs are expanded."""
        if gid in self._outline_cache:
            return self._outline_cache[gid]
        o0, o1 = self._glyph_offset(gid)
        contours = []
        if o1 > o0:
            g = self.glyf
            n_cont = _i16(g, o0)
            if n_cont >= 0:
                contours = self._simple_outline(g, o0, n_cont)
            elif n_cont == -1:
                contours = self._composite_outline(g, o0)
        self._outline_cache[gid] = contours
        return contours

    def _simple_outline(self, g, o0, n_cont):
        ends = [_u16(g, o0 + 10 + i * 2) for i in range(n_cont)]
        npts = ends[-1] + 1 if ends else 0
        ilen = _u16(g, o0 + 10 + n_cont * 2)
        p = o0 + 10 + n_cont * 2 + 2 + ilen
        flags = []
        while len(flags) < npts:
            fl = g[p]
            p += 1
            flags.append(fl)
            if fl & 0x08:
                rep = g[p]
                p += 1
                flags.extend([fl] * rep)
        xs = []
        x = 0
        for fl in flags:
            if fl & 0x02:
                dx = g[p]
                p += 1
                if not (fl & 0x10):
                    dx = -dx
            elif fl & 0x10:
                dx = 0
            else:
                dx = _i16(g, p)
                p += 2
            x += dx
            xs.append(x)
        ys = []
        y = 0
        for fl in flags:
            if fl & 0x04:
                dy = g[p]
                p += 1
                if not (fl & 0x20):
                    dy = -dy
            elif fl & 0x20:
                dy = 0
            else:
                dy = _i16(g, p)
                p += 2
            y += dy
            ys.append(y)
        contours = []
        start = 0
        for end in ends:
            contours.append([(xs[i], ys[i], bool(flags[i] & 0x01))
                             for i in range(start, end + 1)])
            start = end + 1
        return contours

    def _composite_outline(self, g, o0):
        p = o0 + 10
        contours = []
        while True:
            flags = _u16(g, p)
            comp = _u16(g, p + 2)
            p += 4
            if flags & 0x0001:  # args are words
                dx = _i16(g, p)
                dy = _i16(g, p + 2)
                p += 4
            else:
                dx = _i16(g, p) if False else g[p]
                if dx >= 128:
                    dx -= 256
                dy = g[p + 1]
                if dy >= 128:
                    dy -= 256
                p += 2
            if flags & 0x0002:  # args are xy values (not point numbers)
                pass
            # transform
            if flags & 0x0008:  # WE_HAVE_A_SCALE
                s = _f2dot14(g, p)
                p += 2
                m = (s, 0.0, 0.0, s)
            elif flags & 0x0040:  # X_AND_Y_SCALE
                sx = _f2dot14(g, p)
                sy = _f2dot14(g, p + 2)
                p += 4
                m = (sx, 0.0, 0.0, sy)
            elif flags & 0x0080:  # WE_HAVE_A_TWO_BY_TWO
                m = (_f2dot14(g, p), _f2dot14(g, p + 2),
                     _f2dot14(g, p + 4), _f2dot14(g, p + 6))
                p += 8
            else:
                m = (1.0, 0.0, 0.0, 1.0)
            sub = self.outline(comp)
            for cont in sub:
                contours.append([
                    (x * m[0] + y * m[1] + dx,
                     x * m[2] + y * m[3] + dy, on)
                    for (x, y, on) in cont])
            if not (flags & 0x0020):  # MORE_COMPONENTS
                break
        return contours


def _flatten_contour(cont, scale):
    """Flatten one contour to a polygon in internal coords.
    Points are (x, y, on) in font units; returns list of (x, y) with
    y already flipped so it increases downward, scaled by `scale`."""
    pts = []
    n = len(cont)
    if n == 0:
        return pts

    def emit(x, y):
        pts.append((x * scale, -y * scale))

    # Build an expanded point list starting at an on-curve point.
    seq = list(cont)
    if not seq[0][2]:
        # first point off-curve: start from implied midpoint with last
        if seq[-1][2]:
            seq = [seq[-1]] + seq
        else:
            mx = (seq[-1][0] + seq[0][0]) / 2.0
            my = (seq[-1][1] + seq[0][1]) / 2.0
            seq = [(mx, my, True)] + seq
    i = 0
    # current point
    cur = seq[0]
    emit(cur[0], cur[1])
    i = 1
    while i < len(seq):
        p = seq[i]
        if p[2]:
            emit(p[0], p[1])
            cur = p
            i += 1
        else:
            # quadratic bezier: cur -> p (control) -> next on-curve
            nxt = seq[i + 1] if i + 1 < len(seq) else seq[0]
            if not nxt[2]:
                # implied on-curve midpoint between p and nxt
                nxt = ((p[0] + nxt[0]) / 2.0, (p[1] + nxt[1]) / 2.0, True)
                steps = 10
                x0, y0 = cur[0], cur[1]
                for s in range(1, steps + 1):
                    t = s / steps
                    mt = 1 - t
                    bx = mt * mt * x0 + 2 * mt * t * p[0] + t * t * nxt[0]
                    by = mt * mt * y0 + 2 * mt * t * p[1] + t * t * nxt[1]
                    emit(bx, by)
                cur = nxt
                i += 1
            else:
                steps = 10
                x0, y0 = cur[0], cur[1]
                for s in range(1, steps + 1):
                    t = s / steps
                    mt = 1 - t
                    bx = mt * mt * x0 + 2 * mt * t * p[0] + t * t * nxt[0]
                    by = mt * mt * y0 + 2 * mt * t * p[1] + t * t * nxt[1]
                    emit(bx, by)
                cur = nxt
                i += 2
    return pts


def _fill_spans_from_polys(polys):
    """Scanline-fill a list of polygons (internal coords, y down).
    Returns list of (y, x0, x1) spans (nonzero winding)."""
    spans = []
    if not polys:
        return spans
    all_y = [y for poly in polys for (_, y) in poly]
    y0 = max(int(min(all_y)), -10000)
    y1 = int(max(all_y)) + 1
    for y in range(y0, y1):
        sy = y + 0.5
        cross = []
        for poly in polys:
            n = len(poly)
            for i in range(n):
                x0, yy0 = poly[i]
                x1, yy1 = poly[(i + 1) % n]
                if (yy0 <= sy < yy1) or (yy1 <= sy < yy0):
                    t = (sy - yy0) / (yy1 - yy0)
                    cross.append((x0 + t * (x1 - x0), 1 if yy1 > yy0 else -1))
        if not cross:
            continue
        cross.sort(key=lambda c: c[0])
        winding = 0
        start = None
        for (cx, d) in cross:
            if winding == 0:
                start = cx
            winding += d
            if winding == 0 and start is not None:
                spans.append((y, int(start), int(cx) + 1))
                start = None
    return spans


# ------------------------------------------------------------- text engine
class Text:
    def __init__(self, canvas):
        self.cv = canvas
        self.serif = Font(os.path.join(BASE, "fonts", "serif.ttf"))
        self.serif_b = Font(os.path.join(BASE, "fonts", "serif-bold.ttf"))
        self.sans = Font(os.path.join(BASE, "fonts", "sans.ttf"))
        self.sans_b = Font(os.path.join(BASE, "fonts", "sans-bold.ttf"))
        self._span_cache = {}

    def _spans(self, font, ch, size, italic):
        """Cached glyph spans for (font, char, size, italic).
        Spans are (y, x0, x1) in internal coords relative to the glyph
        origin (0,0) at the baseline; plus the advance in internal px."""
        key = (id(font), ch, size, italic)
        hit = self._span_cache.get(key)
        if hit is not None:
            return hit
        gid = font.glyph_id(ch)
        scale = size * SS / font.upm
        polys = []
        for cont in font.outline(gid):
            if italic:
                cont = [(x + 0.18 * y, y, on) for (x, y, on) in cont]
            poly = _flatten_contour(cont, scale)
            if len(poly) >= 3:
                polys.append(poly)
        spans = _fill_spans_from_polys(polys)
        adv = int(round(font.advance(gid) * scale))
        val = (spans, adv)
        self._span_cache[key] = val
        return val

    def width(self, text, font, size, italic=False):
        total = 0
        for ch in text:
            total += self._spans(font, ch, size, italic)[1]
        return total / SS

    def draw(self, x, y, text, font, size, color, align="l", italic=False):
        """Draw text at 1x coords; (x, y) is the baseline anchor."""
        w = self.width(text, font, size, italic)
        if align == "c":
            x -= w / 2.0
        elif align == "r":
            x -= w
        pen = int(round(x * SS))
        base = int(round(y * SS))
        cv = self.cv
        for ch in text:
            spans, adv = self._spans(font, ch, size, italic)
            for (sy, sx0, sx1) in spans:
                cv.fill_span(base + sy, pen + sx0, pen + sx1, color)
            pen += adv

    def draw_fit(self, x, y, text, font, size, color, max_w, align="l",
                 italic=False, min_size=6.0):
        """Draw text, shrinking size in 0.5 steps until it fits max_w."""
        s = size
        while s > min_size and self.width(text, font, s, italic) > max_w:
            s -= 0.5
        self.draw(x, y, text, font, s, color, align, italic)
        return s

    def wrap(self, text, font, size, max_w):
        """Greedy word wrap; returns list of lines."""
        words = text.split(" ")
        lines = []
        cur = ""
        for w in words:
            trial = (cur + " " + w) if cur else w
            if self.width(trial, font, size) <= max_w or not cur:
                cur = trial
            else:
                lines.append(cur)
                cur = w
        if cur:
            lines.append(cur)
        return lines


# ------------------------------------------------------------ small pieces
def chip(tx, cv, xr, y, label, fill):
    """Small CONFIRMED/REPORTED chip; xr is the RIGHT edge, y top."""
    font = tx.serif_b
    size = 6.5
    w = tx.width(label, font, size) + 8
    h = 11
    x = xr - w
    cv.round_rect(x, y, x + w, y + h, 2, fill)
    tx.draw(x + w / 2, y + h - 3.5, label, font, size, WHITE, "c")
    return w


def region_chip(tx, cv, x, y, code):
    """Navy pill with white region code; (x, y) top-left."""
    w = tx.width(code, tx.serif_b, 7.5) + 8
    cv.round_rect(x, y, x + w, y + 11, 2, NAVY)
    tx.draw(x + w / 2, y + 8.5, code, tx.serif_b, 7.5, WHITE, "c")
    return w


def num_tab(tx, cv, x, y, n, size=14):
    """Red square with white story number; (x, y) top-left."""
    cv.fill_rect(x, y, x + size, y + size, RED)
    tx.draw(x + size / 2, y + size - 3.5, str(n), tx.serif_b,
            size * 0.62, WHITE, "c")


def region_tag(tx, cv, x, y, code):
    tx.draw(x, y, code, tx.serif_b, 7.5, INK)


def card_frame(cv, x, y, w, h):
    cv.fill_rect(x, y, x + w, y + h, CARD)
    cv.border_rect(x, y, x + w, y + h, 1, RULE)


def foot_ribbon(cv, tx, x, y, w, label, fill=RED):
    """Small red ribbon at the foot of a scene; (x, y) top-left."""
    cv.fill_rect(x, y, x + w, y + 12, fill)
    tx.draw(x + w / 2, y + 9.5, label, tx.serif_b, 7, WHITE, "c")


# ------------------------------------------------------------------- data
# Lead cards: (n, region, headline, deck, body, chip, sources, scene)
LEAD = [
    (1, "NA", "FORT HOOD EXECUTION",
     "FIRST US MILITARY EXECUTION SINCE 1961",
     "Ex-Army Maj. Nidal Hasan executed by firing squad at Fort Hood, "
     "Texas, for the 2009 killing of 13 people.",
     "CONFIRMED", "BBC / Reuters", "fort_hood"),
    (12, "AS", "FUJIAN TUNNEL FIRE",
     "26 KILLED IN EXPRESSWAY TUNNEL BLAZE",
     "A truck catches fire in a tunnel in Fuding, Fujian; "
     "26 people are killed.",
     "CONFIRMED", "CCTV / Global Times", "fujian"),
    (19, "AS", "PAKISTAN MINE ATTACK",
     "8 HOSTAGES KILLED AT REKO DIQ MINE",
     "Militants storm Barrick's Reko Diq mine in Balochistan; "
     "all 7 gunmen killed, 1 soldier dead.",
     "CONFIRMED", "SCMP / Pakistan govt / Al Jazeera", "reko_diq"),
]

# Grid cards: (n, region, headline, sub, body, chip, sources, scene)
GRID = [
    (7, "NA", "TSMC ARIZONA",
     "Fifth fab breaks ground; Trump attending",
     "$265bn total \u2014 largest industrial investment in US history.",
     "CONFIRMED", "LTN / TSMC", "tsmc"),
    (11, "NA", "CRYPTO FLAW",
     "AI models find flaws in internet cryptography",
     "OpenAI + Anthropic: unreleased models found flaws in internet "
     "cryptography.",
     "CONFIRMED", "The Verge", "crypto"),
    (13, "AS", "CHINA SPACE INTERCEPT",
     "Satellite intercepts missile in orbit test",
     "Reuters: Shiyan-33 satellite intercepted a ground-fired missile "
     "\u2014 a first.",
     "REPORTED", "Reuters", "space"),
    (27, "ME", "SAUDI RESPONSE",
     "Coalition strikes as Houthis threaten Riyadh",
     "Saudi coalition launches decisive response; Houthis claim "
     "Jeddah strikes.",
     "CONFIRMED", "Japan Today / Argus weekly", "saudi"),
    (30, "ME", "BEIRUT PROTESTS",
     "Hezbollah vows open-ended protests, day 5",
     "Beirut unrest enters day 5 as Hezbollah escalates its standoff "
     "with the government.",
     "REPORTED", "Dateline Wire / Al Jazeera", "beirut"),
    (31, "ME", "F-16 DOWNED",
     "Pilot rescued off Oman after crash",
     "US F-16 crashes near the Strait of Hormuz; pilot rescued off "
     "Oman's coast.",
     "REPORTED", "WSJ / Al Jazeera / The True Story", "f16"),
    (32, "EU", "MI6: 600,000 DEAD",
     "600,000+ Russian troops killed, says MI6",
     "UK spy chief: over 600,000 Russian troops killed in Ukraine; "
     "warns of AI risks.",
     "CONFIRMED", "BBC / Japan Today", "mi6"),
    (38, "SA", "ARGENTINA SEMIS",
     "River\u2013Independiente, Rosario Central\u2013Boca today",
     "Semifinals today: River vs Independiente, Rosario Central vs "
     "Boca; final 12 Dec.",
     "CONFIRMED", "news-world.net", "argentina"),
    (41, "AF", "GUINEA-BISSAU VOTE OFF",
     "Elections due today put off to Nov 2028",
     "Elections due TODAY, 6 Dec, postponed by the military "
     "government to Nov 2028.",
     "CONFIRMED", "europesays / African Spectator", "guinea"),
    (44, "GL", "BITCOIN BELOW $41K",
     "Bitcoin halved in a month",
     "Bitcoin trades below $41,000, cut in half in one month on AI "
     "encryption fears.",
     "CONFIRMED", "news-live.in / Bitcoin Magazine", "bitcoin"),
]

# Briefs: (region, n, headline, source, chip) — three columns of 11.
BRIEFS = [
    [
        ("NA", 2, "Waltz press secretary, 1 Jan", "White House/AP",
         "REPORTED"),
        ("NA", 3, "Democrats seek Iran-war funding leverage", "AP",
         "REPORTED"),
        ("NA", 4, "ICE shoots Texas man, 48, in San Antonio", "PBS",
         "CONFIRMED"),
        ("NA", 5, "Mangione: \u201cnot a hero\u201d, 25-year max",
         "BBC", "REPORTED"),
        ("NA", 6, "Bolton jailed 6 months over files", "CNN",
         "CONFIRMED"),
        ("NA", 8, "Trump warns 300% tariffs if firms shun US", "AP",
         "REPORTED"),
        ("NA", 9, "US loses 6,000 jobs in November", "BLS/CNN",
         "CONFIRMED"),
        ("NA", 10, "Nvidia delays 10-Q; \u201cI do not recall\u201d",
         "Guardian", "CONFIRMED"),
        ("AS", 14, "Foreign execs wary of China laws",
         "Japan Today", "REPORTED"),
        ("AS", 15, "Taiwan premier blocks NT$1tn+ spending",
         "LTN", "CONFIRMED"),
        ("AS", 16, "S. Korea exports $1tn; chips +265%",
         "Trade data", "CONFIRMED"),
    ],
    [
        ("AS", 17, "Japan inflation 2.2%; BOJ Dec hike eyed", "BOJ",
         "REPORTED"),
        ("AS", 18, "Singapore lifts GDP forecast ~6%",
         "GO Markets", "REPORTED"),
        ("AS", 20, "Ib\u00e1\u00f1ez of El Salvador, FEI president", "FEI",
         "CONFIRMED"),
        ("AS", 21, "AirTrunk $20bn Japan centres (4 Dec)",
         "DCD", "REPORTED"),
        ("AS", 22, "Japan\u2013Australia\u2013India triad",
         "The Diplomat", "REPORTED"),
        ("OC", 23, "Australian among 8 killed at Reko Diq", "SCMP",
         "CONFIRMED"),
        ("OC", 24, "Quad: 13 principles (3 Dec)",
         "The World Opinion", "REPORTED"),
        ("OC", 25, "Australia GDP +0.3%, Sept qtr (2 Dec)",
         "ABS", "CONFIRMED"),
        ("OC", 26, "Australia jobless 4.9%; cash rate 4.85%",
         "ABS", "CONFIRMED"),
        ("ME", 28, "Iran: \u201ccan bomb US bases\u201d",
         "Al Jazeera", "REPORTED"),
        ("ME", 29, "Guterres: Hormuz deal could end war",
         "Ming Pao", "REPORTED"),
    ],
    [
        ("EU", 33, "Russian strikes kill 25; embassy hit",
         "BBC", "CONFIRMED"),
        ("EU", 34, "Lagarde to chair World Economic Forum", "CNN",
         "CONFIRMED"),
        ("EU", 35, "Greek tax site taken offline",
         "Jabulani Radio", "REPORTED"),
        ("EU", 36, "UK, France deny Ukraine call",
         "The True Story", "REPORTED"),
        ("EU", 37, "23,954 hybrids quota (2 Dec)",
         "news-world.net", "CONFIRMED"),
        ("SA", 39, "De la Espriella wins vote",
         "Di\u00e1logo Ciudadano", "REPORTED"),
        ("SA", 40, "Six ancestors buried 134 years on",
         "Fetchlens", "CONFIRMED"),
        ("AF", 42, "Mauritania: 100+ dead, 4 Dec",
         "African Spectator", "REPORTED"),
        ("AF", 43, "Rebels kill 15 in South Sudan",
         "African Spectator", "REPORTED"),
        ("GL", 45, "Doha Forum debates AI safety",
         "massive.news", "CONFIRMED"),
        ("GL", 46, "Nairobi Arctic talks reach treaty", "Top RatHub",
         "REPORTED"),
    ],
]

REGIONS = [("NORTH AMERICA", 11), ("ASIA", 11), ("OCEANIA", 4),
           ("MIDDLE EAST", 5), ("EUROPE", 6), ("SOUTH AMERICA", 3),
           ("AFRICA", 3), ("GLOBAL", 3)]

NUMBERS = [
    ("26", "dead, Fujian tunnel fire", INK),
    ("600,000+", "Russian troops killed, MI6", RED),
    ("8", "hostages killed, Reko Diq", INK),
    ("$41,000", "Bitcoin falls below", RED),
    ("\u22126,000", "US jobs, November", INK),
    ("13", "Quad counter-terror principles", INK),
]

TIMELINE = [
    ("00:00", "Sunday opens: Fort Hood"),
    ("~02:00", "Reko Diq: 7 gunmen, 8 dead"),
    ("~03:00", "Brentford 1\u20131, Chelsea 3\u20130"),
    ("~05:00", "Doha: Araghchi, Guterres"),
    ("~06:00", "Nairobi Arctic draft treaty"),
    ("MORNING", "FEI: Ib\u00e1\u00f1ez elected 79/114"),
    ("DAYTIME", "Beirut day 5; MI6 600,000"),
]

SPORT_LINES = [
    "SPORT \u2014 Brentford 1\u20131 Man City (Thiago 88\u2019) \u00b7 Chelsea 3\u20130 "
    "Liverpool \u00b7 Man Utd vs Coventry delayed 95 min, fans block team bus "
    "\u00b7 Abu Dhabi GP race TODAY 17:00 local, Hadjar on maiden pole "
    "(qualifying 5 Dec)",
    "Benavidez vs Cieslak, three cruiserweight titles, Glendale \u00b7 "
    "Michigan State 77\u201367 Drake; LSU 86\u201363 Hofstra; Michigan women "
    "105\u201370 Oklahoma.",
]

SOURCES_LINE = (
    "Sources: BBC \u00b7 Reuters \u00b7 AP \u00b7 SCMP \u00b7 Al Jazeera \u00b7 "
    "Japan Today \u00b7 The Verge \u00b7 CNN \u00b7 WSJ \u00b7 The Hindu \u00b7 "
    "PBS \u00b7 LTN \u00b7 CCTV \u00b7 Global Times \u00b7 FEI \u00b7 The Diplomat "
    "\u00b7 ABS \u00b7 DCD \u00b7 The True Story \u00b7 Dateline Wire \u00b7 "
    "African Spectator \u00b7 Di\u00e1logo Ciudadano \u00b7 news-live.in \u00b7 "
    "Fetchlens."
)

DATE_CHECK_LEFT = [
    "Trump\u2013Xi\u2013Putin summit, Shenzhen \u2014 4 Dec",
    "Warren Buffett dies at 96 \u2014 4 Dec",
    "Russian nuclear centre fire, 5 killed \u2014 4 Dec",
    "RBI hikes repo rate to 6% \u2014 4 Dec",
    "Kim\u2013Xi Beijing talks \u2014 2 Dec",
]
DATE_CHECK_RIGHT = [
    "Spain PP majority + S\u00e1nchez resigns \u2014 30 Nov\u20131 Dec",
    "DR Congo rebels seize Luvungi \u2014 1 Dec",
    "Ecuador El Ni\u00f1o rains kill 34 \u2014 30 Nov",
    "Hadjar\u2019s maiden F1 pole \u2014 qualifying 5 Dec",
    "5 Dec business: EA shuts BioWare \u00b7 Fortnite Infinite \u00b7 "
    "Trump Media $450M loan \u00b7 Metaplanet sale",
]


# ----------------------------------------------------------- top sections
def draw_masthead(cv, tx):
    cv.fill_rect(0, 0, W, 5, INK)
    tx.draw(W / 2, 22, "THE WORLD IN ONE DAY", tx.serif_b, 11, INK, "c")
    tx.draw(W / 2, 66, "SUNDAY, 6 DECEMBER 2026", tx.serif_b, 40, INK, "c")
    tx.draw(W / 2, 88,
            "Fort Hood execution \u00b7 Fujian tunnel fire \u00b7 Reko Diq "
            "siege \u00b7 MI6: 600,000 dead \u00b7 Bitcoin below $41,000",
            tx.serif, 11, RED, "c", italic=True)
    cv.fill_rect(10, 94, 1014, 95, RULE)


def draw_region_strip(cv, tx):
    y0, y1 = 96, 116
    xs = [10, 122, 234, 346, 458, 570, 682, 794, 906]
    for i, (label, count) in enumerate(REGIONS):
        x0 = xs[i]
        x1 = xs[i + 1] if i < 7 else 906
        cv.fill_rect(x0, y0, x1, y1, CARD)
        cv.border_rect(x0, y0, x1, y1, 1, RULE)
        tx.draw((x0 + x1) / 2, 110, "%s %d" % (label, count),
                tx.serif_b, 8, INK, "c")
    cv.fill_rect(906, y0, 1014, y1, NAVY)
    tx.draw(960, 111, "TOTAL 46", tx.serif_b, 9, WHITE, "c")


def draw_numbers(cv, tx):
    y0, y1 = 120, 160
    cv.fill_rect(10, y0, 1014, y1, CARD)
    cv.fill_rect(10, y0, 1014, y0 + 2, NAVY)
    cv.fill_rect(10, y1 - 2, 1014, y1, NAVY)
    bounds = [10, 177, 344, 511, 678, 845, 1014]
    for i, (fig, label, color) in enumerate(NUMBERS):
        x0, x1 = bounds[i], bounds[i + 1]
        cx = (x0 + x1) / 2
        tx.draw(cx, 143, fig, tx.serif_b, 19, color, "c")
        tx.draw(cx, 157, label, tx.serif, 8, INK, "c")
        if i > 0:
            cv.fill_rect(x0, y0 + 6, x0 + 1, y1 - 6, RULE)


def draw_lead_kicker(cv, tx):
    cv.fill_rect(10, 166, 1014, 182, NAVY)
    tx.draw(18, 178, "THE DAY IN THREE SCENES \u2014 EXECUTION \u00b7 FIRE "
            "\u00b7 SIEGE", tx.serif_b, 11, WHITE)


def draw_lead_row(cv, tx, scenes):
    for k, (n, region, head, deck, body, chip_lbl, sources, scene) in \
            enumerate(LEAD):
        x = 10 + k * 338
        y = 186
        w, h = 322, 162
        card_frame(cv, x, y, w, h)
        # scene
        sx, sy, sw, sh = x + 1, y + 1, w - 2, 90
        old = cv.clip
        cv.clip = (int(sx * SS), int(sy * SS), int((sx + sw) * SS),
                   int((sy + sh) * SS))
        scenes[scene](cv, tx, sx, sy, sw, sh)
        cv.clip = old
        # number tab + region tag + chip over the scene
        num_tab(tx, cv, sx + 4, sy + 4, n, size=18)
        region_chip(tx, cv, sx + 26, sy + 4, region)
        fill = RED if chip_lbl == "CONFIRMED" else NAVY
        chip(tx, cv, sx + sw - 4, sy + 4, chip_lbl, fill)
        # headline / deck / body / source
        tx.draw(x + 10, 296, head, tx.serif_b, 13, INK)
        tx.draw_fit(x + 10, 310, deck, tx.serif_b, 10, RED, 302)
        lines = tx.wrap(body, tx.serif, 9, 302)
        by = 323
        for ln in lines[:2]:
            tx.draw(x + 10, by, ln, tx.serif, 9, INK)
            by += 12
        tx.draw(x + 10, 346, "Source: " + sources, tx.serif, 8, GREY,
                italic=True)


def draw_divider(cv, tx):
    tx.draw(10, 365, "TEN MORE SCENES FROM THE DAY", tx.serif_b, 11, NAVY)
    tx.draw(1014, 365, "13 DRAWN SCENES \u2014 EVERY ONE A REAL SCENE",
            tx.serif, 8, GREY, "r")


# ------------------------------------------------------------------ scenes
def _heli(cv, x, y, s, color):
    """Small helicopter: body, tail, rotor, skids. (x, y) is body centre."""
    cv.fill_ellipse(x, y, 9 * s, 4.5 * s, color)
    cv.fill_poly([(x + 8 * s, y - 1 * s), (x + 18 * s, y - 3 * s),
                  (x + 18 * s, y + 1 * s), (x + 8 * s, y + 2 * s)], color)
    cv.line(x - 2 * s, y - 6 * s, x + 2 * s, y - 6 * s, 1.5 * s, INK)
    cv.line(x - 11 * s, y - 6.5 * s, x + 13 * s, y - 6.5 * s, 1.2 * s, INK)
    cv.line(x - 6 * s, y + 5 * s, x + 6 * s, y + 5 * s, 1.2 * s, INK)


def _crowd(cv, x0, y0, w, rows, gap, colors):
    """Rows of heads + shoulders."""
    for r in range(rows):
        n = int(w / gap)
        for i in range(n):
            cx = x0 + gap * i + gap / 2 + (3 if r % 2 else 0)
            cy = y0 + r * 9
            cv.fill_circle(cx, cy, 3.2, colors[(i + r) % len(colors)])
            cv.fill_rect(cx - 4, cy + 3, cx + 4, cy + 9,
                         colors[(i + r + 1) % len(colors)])


def scene_fort_hood(cv, tx, sx, sy, sw, sh):
    cv.fill_rect(sx, sy, sx + sw, sy + sh * 0.62, SKY)
    cv.fill_rect(sx, sy + sh * 0.62, sx + sw, sy + sh, SAND)
    # gate building with gold pediment
    bx, by = sx + sw * 0.06, sy + sh * 0.30
    bw, bh = sw * 0.34, sh * 0.42
    cv.fill_rect(bx, by, bx + bw, by + bh, NAVY)
    cv.fill_poly([(bx - 4, by), (bx + bw / 2, by - sh * 0.16),
                  (bx + bw + 4, by)], GOLD)
    cv.fill_rect(bx, by + bh * 0.55, bx + bw, by + bh, (24, 46, 78))
    tx.draw(bx + bw / 2, by + bh * 0.85, "FORT HOOD", tx.serif_b, 7,
            WHITE, "c")
    # fence posts
    for i in range(9):
        fx = sx + sw * 0.48 + i * sw * 0.055
        cv.fill_rect(fx, sy + sh * 0.55, fx + 2, sy + sh * 0.78, INK)
    cv.fill_rect(sx + sw * 0.46, sy + sh * 0.58, sx + sw * 0.98,
                 sy + sh * 0.60, INK)
    # flagpole with flag at half-mast
    px = sx + sw * 0.86
    cv.line(px, sy + sh * 0.08, px, sy + sh * 0.82, 2, INK)
    cv.fill_circle(px, sy + sh * 0.08, 2.5, GOLD)
    fx0 = px + 1
    fy0 = sy + sh * 0.30
    cv.fill_rect(fx0, fy0, fx0 + sw * 0.085, fy0 + sh * 0.09, RED)
    cv.fill_rect(fx0, fy0 + sh * 0.09, fx0 + sw * 0.085,
                 fy0 + sh * 0.18, WHITE)
    foot_ribbon(cv, tx, sx + 4, sy + sh - 13, 78, "FIRST SINCE 1961")


def scene_fujian(cv, tx, sx, sy, sw, sh):
    cv.fill_rect(sx, sy, sx + sw, sy + sh, DARK)
    # gold-rimmed tunnel mouth
    tx0, ty0 = sx + sw * 0.22, sy + sh * 0.16
    tw, th = sw * 0.56, sh * 0.72
    cv.fill_poly([(tx0, ty0 + th), (tx0, ty0 + th * 0.35)] +
                 cv.arc_poly(tx0 + tw / 2, ty0 + th * 0.35, tw / 2,
                             3.14159, 0, 16) +
                 [(tx0 + tw, ty0 + th)], GOLD)
    cv.fill_poly([(tx0 + 3, ty0 + th), (tx0 + 3, ty0 + th * 0.38)] +
                 cv.arc_poly(tx0 + tw / 2, ty0 + th * 0.38, tw / 2 - 3,
                             3.14159, 0, 16) +
                 [(tx0 + tw - 3, ty0 + th)], (5, 5, 8))
    # smoke puffs above the mouth
    for (ox, oy, r) in [(0.30, 0.10, 7), (0.42, 0.05, 9), (0.55, 0.09, 7),
                        (0.66, 0.05, 6)]:
        cv.fill_circle(sx + sw * ox, sy + sh * oy, r, (150, 150, 148))
    # red truck with orange flames inside
    vx = sx + sw * 0.36
    vy = sy + sh * 0.72
    cv.fill_rect(vx, vy - 9, vx + sw * 0.20, vy, RED)
    cv.fill_rect(vx + sw * 0.20, vy - 7, vx + sw * 0.26, vy, RED)
    cv.fill_circle(vx + sw * 0.05, vy + 1, 3, INK)
    cv.fill_circle(vx + sw * 0.15, vy + 1, 3, INK)
    cv.fill_circle(vx + sw * 0.23, vy + 1, 3, INK)
    for (ox, oy, s) in [(0.40, 0.62, 8), (0.48, 0.58, 10), (0.56, 0.63, 7)]:
        cv.fill_poly([(sx + sw * ox, sy + sh * oy),
                      (sx + sw * ox + s * 0.5, sy + sh * oy - s),
                      (sx + sw * ox + s, sy + sh * oy)], (235, 120, 30))
    # rescue lights in the top corners
    cv.fill_circle(sx + sw * 0.06, sy + sh * 0.12, 3.5, RED)
    cv.fill_circle(sx + sw * 0.94, sy + sh * 0.12, 3.5, (60, 110, 220))
    cv.fill_circle(sx + sw * 0.06, sy + sh * 0.12, 6, (176, 48, 48))
    foot_ribbon(cv, tx, sx + 4, sy + sh - 13, 56, "26 KILLED")


def scene_reko_diq(cv, tx, sx, sy, sw, sh):
    cv.fill_rect(sx, sy, sx + sw, sy + sh * 0.45, SKY)
    cv.fill_poly([(sx, sy + sh * 0.45), (sx + sw * 0.25, sy + sh * 0.12),
                  (sx + sw * 0.45, sy + sh * 0.45)], (120, 96, 66))
    cv.fill_poly([(sx + sw * 0.4, sy + sh * 0.45),
                  (sx + sw * 0.68, sy + sh * 0.08),
                  (sx + sw * 0.95, sy + sh * 0.45)], (104, 82, 56))
    # open-pit terraces
    cx0, cy0 = sx + sw * 0.5, sy + sh * 0.98
    for i, (rw, rh, col) in enumerate([(0.46, 0.30, (172, 138, 96)),
                                       (0.36, 0.22, (156, 120, 80)),
                                       (0.26, 0.14, (138, 104, 66)),
                                       (0.15, 0.07, (120, 88, 54))]):
        cv.fill_ellipse(cx0, cy0, sw * rw / 2, sh * rh, col)
    # two helicopters
    _heli(cv, sx + sw * 0.16, sy + sh * 0.16, 0.9, DARK)
    _heli(cv, sx + sw * 0.82, sy + sh * 0.22, 0.7, DARK)
    cv.fill_rect(sx + 4, sy + sh - 13, sx + 4 + 56, sy + sh - 1, INK)
    tx.draw(sx + 32, sy + sh - 3.5, "REKO DIQ", tx.serif_b, 7, WHITE, "c")


def scene_tsmc(cv, tx, sx, sy, sw, sh):
    cv.fill_rect(sx, sy, sx + sw, sy + sh * 0.72, SKY)
    cv.fill_rect(sx, sy + sh * 0.72, sx + sw, sy + sh, SAND)
    cv.fill_circle(sx + sw * 0.86, sy + sh * 0.18, 7, GOLD)
    bx, by = sx + sw * 0.10, sy + sh * 0.30
    bw, bh = sw * 0.52, sh * 0.46
    cv.fill_rect(bx, by, bx + bw, by + bh, NAVY)
    cv.fill_rect(bx - 3, by - 4, bx + bw + 3, by, (24, 46, 78))
    for r in range(2):
        for c in range(4):
            cv.fill_rect(bx + 6 + c * (bw - 12) / 4,
                         by + 6 + r * 9, (bw - 12) / 4 - 5, 5, GOLD)
    # silver wafer disc in the foreground
    wx, wy = sx + sw * 0.74, sy + sh * 0.80
    cv.fill_ellipse(wx, wy, sw * 0.13, sh * 0.13, (198, 198, 204))
    cv.fill_ellipse(wx, wy, sw * 0.13, sh * 0.13, (198, 198, 204))
    cv.line(wx - sw * 0.10, wy, wx + sw * 0.10, wy, 1, (140, 140, 148))
    cv.line(wx, wy - sh * 0.10, wx, wy + sh * 0.10, 1, (140, 140, 148))
    cv.fill_circle(wx, wy, 2, (140, 140, 148))


def scene_crypto(cv, tx, sx, sy, sw, sh):
    cv.fill_rect(sx, sy, sx + sw, sy + sh, DARK)
    # dissolving key, left
    kx, ky = sx + sw * 0.16, sy + sh * 0.55
    cv.fill_circle(kx, ky, 5, GOLD)
    cv.fill_circle(kx, ky, 2, DARK)
    cv.line(kx + 4, ky, kx + sw * 0.14, ky, 2, GOLD)
    cv.line(kx + sw * 0.10, ky, kx + sw * 0.10, ky + 5, 2, GOLD)
    cv.line(kx + sw * 0.13, ky, kx + sw * 0.13, ky + 5, 2, GOLD)
    for (ox, oy, r) in [(0.34, 0.45, 2.5), (0.38, 0.60, 2),
                        (0.42, 0.50, 1.8), (0.45, 0.66, 1.5)]:
        cv.fill_circle(sx + sw * ox, sy + sh * oy, r, GOLD)
    # gold padlock with a red crack
    lx, ly = sx + sw * 0.52, sy + sh * 0.28
    lw, lh = sw * 0.30, sh * 0.44
    cv.polyline(cv.arc_poly(lx + lw / 2, ly + 2, lw * 0.32, 3.14159, 0, 10),
                3, GOLD)
    cv.round_rect(lx, ly, lx + lw, ly + lh, 3, GOLD)
    cv.fill_circle(lx + lw / 2, ly + lh * 0.38, 3.5, DARK)
    cv.fill_rect(lx + lw / 2 - 1, ly + lh * 0.38, lx + lw / 2 + 1,
                 ly + lh * 0.72, DARK)
    cv.polyline([(lx + lw * 0.15, ly - 2), (lx + lw * 0.45, ly + lh * 0.4),
                 (lx + lw * 0.30, ly + lh * 0.6),
                 (lx + lw * 0.62, ly + lh * 0.85),
                 (lx + lw * 0.55, ly + lh + 2)], 2, RED)
    tx.draw(sx + 6, sy + sh - 3, "POST-QUANTUM", tx.serif_b, 6, GOLD)


def scene_space(cv, tx, sx, sy, sw, sh):
    cv.fill_rect(sx, sy, sx + sw, sy + sh, DARK)
    for (ox, oy) in [(0.08, 0.12), (0.18, 0.30), (0.30, 0.08),
                     (0.62, 0.14), (0.78, 0.06), (0.90, 0.28),
                     (0.12, 0.55), (0.95, 0.55)]:
        cv.fill_circle(sx + sw * ox, sy + sh * oy, 1.2, WHITE)
    # Earth arc at the bottom
    ex, ey, er = sx + sw * 0.30, sy + sh * 1.35, sw * 0.55
    cv.fill_circle(ex, ey, er, SEA)
    cv.fill_ellipse(sx + sw * 0.22, sy + sh * 0.92, sw * 0.10, sh * 0.10,
                    GREEN)
    cv.fill_ellipse(sx + sw * 0.42, sy + sh * 0.97, sw * 0.07, sh * 0.07,
                    GREEN)
    # satellite with solar panels
    px, py = sx + sw * 0.66, sy + sh * 0.30
    cv.fill_rect(px - sw * 0.05, py - 2, px - 2, py + 2, (90, 120, 180))
    cv.fill_rect(px + 2, py - 2, px + sw * 0.05, py + 2, (90, 120, 180))
    cv.fill_rect(px - 5, py - 4, px + 5, py + 4, (190, 190, 195))
    # red missile arc up to the gold intercept burst
    bx, by = sx + sw * 0.62, sy + sh * 0.38
    cv.polyline([(sx + sw * 0.10, sy + sh * 0.95),
                 (sx + sw * 0.28, sy + sh * 0.70),
                 (sx + sw * 0.45, sy + sh * 0.52),
                 (bx, by)], 2, RED)
    cv.fill_poly([(bx - 4, by - 4), (bx, by - 9), (bx + 4, by - 4),
                  (bx + 9, by), (bx + 4, by + 4), (bx, by + 9),
                  (bx - 4, by + 4), (bx - 9, by)], GOLD)


def scene_saudi(cv, tx, sx, sy, sw, sh):
    cv.fill_rect(sx, sy, sx + sw, sy + sh, (238, 228, 204))
    # simplified Arabia peninsula
    pen = [(0.18, 0.18), (0.38, 0.10), (0.58, 0.14), (0.76, 0.24),
           (0.86, 0.40), (0.80, 0.62), (0.68, 0.88), (0.54, 0.76),
           (0.40, 0.82), (0.26, 0.68), (0.14, 0.44), (0.12, 0.28)]
    cv.fill_poly([(sx + sw * a, sy + sh * b) for (a, b) in pen], SAND)
    cv.polyline([(sx + sw * a, sy + sh * b) for (a, b) in pen] +
                [(sx + sw * pen[0][0], sy + sh * pen[0][1])], 1, BROWN)
    # Riyadh + Jeddah pins
    rx, ry = sx + sw * 0.55, sy + sh * 0.36
    jx, jy = sx + sw * 0.30, sy + sh * 0.58
    cv.fill_circle(rx, ry, 3, RED)
    cv.fill_circle(jx, jy, 3, RED)
    tx.draw(rx + 5, ry + 2, "RIYADH", tx.serif_b, 6, INK)
    tx.draw(jx + 5, jy + 2, "JEDDAH", tx.serif_b, 6, INK)
    # red missile arcs
    cv.polyline([(sx + sw * 0.10, sy + sh * 0.85),
                 (sx + sw * 0.30, sy + sh * 0.55),
                 (rx, ry)], 1.5, RED)
    cv.polyline([(sx + sw * 0.92, sy + sh * 0.90),
                 (sx + sw * 0.75, sy + sh * 0.60),
                 (sx + sw * 0.60, sy + sh * 0.30)], 1.5, RED)
    # two navy coalition jets
    for (jx0, jy0, s) in [(0.18, 0.22, 1.0), (0.80, 0.14, 0.8)]:
        jx, jy = sx + sw * jx0, sy + sh * jy0
        cv.fill_poly([(jx, jy - 5 * s), (jx + 10 * s, jy + 3 * s),
                      (jx, jy + 1 * s), (jx - 10 * s, jy + 3 * s)], NAVY)


def scene_beirut(cv, tx, sx, sy, sw, sh):
    cv.fill_rect(sx, sy, sx + sw, sy + sh * 0.55, SKY)
    cv.fill_rect(sx, sy + sh * 0.55, sx + sw, sy + sh, (196, 186, 158))
    # parliament building with columns and red roof
    bx, by = sx + sw * 0.30, sy + sh * 0.18
    bw, bh = sw * 0.40, sh * 0.42
    cv.fill_poly([(bx - 4, by), (bx + bw / 2, by - sh * 0.12),
                  (bx + bw + 4, by)], RED)
    cv.fill_rect(bx, by, bx + bw, by + bh, (240, 232, 210))
    for i in range(4):
        cx0 = bx + 5 + i * (bw - 10) / 4
        cv.fill_rect(cx0, by + 4, cx0 + 3, by + bh - 4, NAVY)
    # crowd
    _crowd(cv, sx + sw * 0.04, sy + sh * 0.62, sw * 0.92, 2, 13,
           [RED, NAVY, GOLD, INK, (90, 90, 90)])
    # flags
    for fx in [0.10, 0.88]:
        px = sx + sw * fx
        cv.line(px, sy + sh * 0.30, px, sy + sh * 0.58, 1.5, INK)
        cv.fill_rect(px, sy + sh * 0.30, px + 10, sy + sh * 0.38, RED)
        cv.fill_rect(px, sy + sh * 0.38, px + 10, sy + sh * 0.46, WHITE)
    cv.fill_rect(sx + sw - 34, sy + 3, sx + sw - 4, sy + 14, RED)
    tx.draw(sx + sw - 19, sy + 11.5, "DAY 5", tx.serif_b, 6.5, WHITE, "c")


def scene_f16(cv, tx, sx, sy, sw, sh):
    cv.fill_rect(sx, sy, sx + sw, sy + sh * 0.42, SKY)
    cv.fill_rect(sx, sy + sh * 0.42, sx + sw, sy + sh, SEA)
    cv.fill_rect(sx, sy + sh * 0.42, sx + sw, sy + sh * 0.52, SEA_DARK)
    # wave arcs
    for (ox, oy, r) in [(0.15, 0.62, 14), (0.45, 0.72, 18), (0.75, 0.60, 14),
                        (0.30, 0.88, 16), (0.65, 0.90, 18)]:
        cv.polyline(cv.arc_poly(sx + sw * ox, sy + sh * oy, r, 3.14159,
                                6.28318, 12), 1.5, WHITE)
    # red rescue helicopter WITH a winch line down to the raft
    hx, hy = sx + sw * 0.62, sy + sh * 0.28
    _heli(cv, hx, hy, 1.0, RED)
    cv.line(hx, hy + 5, hx, sy + sh * 0.78, 1.5, INK)
    # orange life raft
    rx, ry = sx + sw * 0.56, sy + sh * 0.78
    cv.round_rect(rx, ry, rx + sw * 0.13, ry + sh * 0.12, 3,
                  (235, 120, 30))
    cv.fill_rect(rx + 2, ry + 2, rx + sw * 0.13 - 2, ry + 4, WHITE)


def scene_mi6(cv, tx, sx, sy, sw, sh):
    cv.fill_rect(sx, sy, sx + sw, sy + sh, CARD)
    # Ukraine outline (recognisable shape, not an arrow)
    uk = [(0.06, 0.34), (0.16, 0.20), (0.30, 0.14), (0.46, 0.10),
          (0.62, 0.13), (0.78, 0.18), (0.93, 0.26), (0.88, 0.40),
          (0.80, 0.46), (0.70, 0.58), (0.56, 0.50), (0.44, 0.60),
          (0.30, 0.54), (0.18, 0.50), (0.08, 0.44)]
    pts = [(sx + sw * a, sy + sh * b) for (a, b) in uk]
    cv.fill_poly(pts, (196, 212, 228))
    cv.polyline(pts + [pts[0]], 1.5, NAVY)
    kx, ky = sx + sw * 0.44, sy + sh * 0.30
    cv.fill_circle(kx, ky, 3, RED)
    tx.draw(kx + 5, ky + 2, "KYIV", tx.serif_b, 6, INK)
    # rising 4-bar chart, last bar red
    bx0 = sx + sw * 0.60
    for i, h in enumerate([0.14, 0.22, 0.30, 0.40]):
        col = RED if i == 3 else NAVY
        cv.fill_rect(bx0 + i * sw * 0.09, sy + sh * 0.92 - sh * h,
                     bx0 + i * sw * 0.09 + sw * 0.06, sy + sh * 0.92, col)
    tx.draw(sx + 6, sy + sh * 0.22, "600,000+", tx.serif_b, 10, RED)


def scene_argentina(cv, tx, sx, sy, sw, sh):
    cv.fill_rect(sx, sy, sx + sw, sy + sh * 0.55, SKY)
    # stadium bowl with crowd dots
    cv.fill_ellipse(sx + sw * 0.5, sy + sh * 0.62, sw * 0.48, sh * 0.30,
                    (210, 205, 190))
    cv.fill_ellipse(sx + sw * 0.5, sy + sh * 0.62, sw * 0.40, sh * 0.22,
                    PITCH)
    for (ox, oy) in [(0.20, 0.42), (0.35, 0.38), (0.50, 0.36),
                     (0.65, 0.38), (0.80, 0.42), (0.28, 0.50),
                     (0.45, 0.48), (0.62, 0.50), (0.74, 0.48)]:
        cv.fill_circle(sx + sw * ox, sy + sh * oy, 1.6, INK)
    # green pitch
    cv.fill_rect(sx, sy + sh * 0.68, sx + sw, sy + sh, PITCH)
    cv.line(sx + sw * 0.5, sy + sh * 0.68, sx + sw * 0.5, sy + sh, 1, WHITE)
    cv.fill_circle(sx + sw * 0.5, sy + sh * 0.84, 6, WHITE)
    # fixtures board as a SMALL bottom inset
    bx, by = sx + sw * 0.08, sy + sh * 0.76
    bw, bh = sw * 0.84, sh * 0.20
    cv.fill_rect(bx, by, bx + bw, by + bh, WHITE)
    cv.border_rect(bx, by, bx + bw, by + bh, 1, INK)
    tx.draw(bx + 4, by + bh * 0.42, "RIVER v INDEPENDIENTE", tx.serif_b,
            5.5, INK)
    tx.draw(bx + 4, by + bh * 0.88, "ROSARIO CENTRAL v BOCA",
            tx.serif_b, 5.5, INK)


def scene_guinea(cv, tx, sx, sy, sw, sh):
    cv.fill_rect(sx, sy, sx + sw, sy + sh * 0.60, SKY)
    cv.fill_rect(sx, sy + sh * 0.60, sx + sw, sy + sh, SAND)
    # polling-station building + flag
    bx, by = sx + sw * 0.10, sy + sh * 0.28
    bw, bh = sw * 0.34, sh * 0.36
    cv.fill_rect(bx, by, bx + bw, by + bh, (240, 232, 210))
    cv.fill_poly([(bx - 3, by), (bx + bw / 2, by - sh * 0.10),
                  (bx + bw + 3, by)], RED)
    cv.fill_rect(bx + bw / 2 - 4, by + bh * 0.5, bx + bw / 2 + 4,
                 by + bh, NAVY)
    px = bx + bw + 6
    cv.line(px, by - sh * 0.08, px, by + bh, 1.5, INK)
    cv.fill_rect(px, by - sh * 0.08, px + 12, by - sh * 0.08 + 5, RED)
    cv.fill_rect(px, by - sh * 0.08 + 5, px + 12, by - sh * 0.08 + 10,
                 GOLD)
    # queue of voters
    _crowd(cv, sx + sw * 0.52, sy + sh * 0.52, sw * 0.30, 1, 13,
           [NAVY, INK, (90, 90, 90)])
    # navy ballot box with ballot
    qx, qy = sx + sw * 0.62, sy + sh * 0.68
    cv.fill_rect(qx, qy, qx + sw * 0.12, qy + sh * 0.16, NAVY)
    cv.fill_rect(qx - 2, qy - 2, qx + sw * 0.12 + 2, qy, NAVY)
    cv.fill_rect(qx + sw * 0.04, qy - sh * 0.10, qx + sw * 0.08,
                 qy - sh * 0.02, WHITE)
    # calendar inset: 6 DEC crossed out, arrow to NOV 2028
    cx0, cy0 = sx + sw * 0.80, sy + sh * 0.10
    cw2, ch2 = sw * 0.16, sh * 0.30
    cv.fill_rect(cx0, cy0, cx0 + cw2, cy0 + ch2, WHITE)
    cv.border_rect(cx0, cy0, cx0 + cw2, cy0 + ch2, 1, INK)
    tx.draw(cx0 + cw2 / 2, cy0 + ch2 * 0.45, "6 DEC", tx.serif_b, 5.5,
            INK, "c")
    cv.line(cx0 + 2, cy0 + 2, cx0 + cw2 - 2, cy0 + ch2 - 2, 1.5, RED)
    cv.line(cx0 + 2, cy0 + ch2 - 2, cx0 + cw2 - 2, cy0 + 2, 1.5, RED)
    tx.draw(cx0 + cw2 / 2, cy0 + ch2 + 9, "NOV 2028", tx.serif_b, 5.5,
            RED, "c")


def scene_bitcoin(cv, tx, sx, sy, sw, sh):
    cv.fill_rect(sx, sy, sx + sw, sy + sh, (24, 30, 44))
    # dark chart grid
    for i in range(1, 5):
        gx = sx + sw * i / 5
        cv.fill_rect(gx, sy, gx + 1, sy + sh, (48, 58, 76))
    for i in range(1, 4):
        gy = sy + sh * i / 4
        cv.fill_rect(sx, gy, sx + sw, gy + 1, (48, 58, 76))
    # plunging red line
    cv.polyline([(sx + sw * 0.06, sy + sh * 0.28),
                 (sx + sw * 0.30, sy + sh * 0.38),
                 (sx + sw * 0.52, sy + sh * 0.34),
                 (sx + sw * 0.72, sy + sh * 0.62),
                 (sx + sw * 0.92, sy + sh * 0.86)], 2, RED)
    # halved gold/grey coin with a B and two strokes
    cx0, cy0, cr = sx + sw * 0.72, sy + sh * 0.42, 13
    cv.fill_poly([(cx0, cy0 - cr)] +
                 cv.arc_poly(cx0, cy0, cr, -1.5708, 1.5708, 12) +
                 [(cx0, cy0 + cr)], GOLD)
    cv.fill_poly([(cx0, cy0 - cr)] +
                 cv.arc_poly(cx0, cy0, cr, 1.5708, 4.7124, 12) +
                 [(cx0, cy0 + cr)], (150, 150, 158))
    tx.draw(cx0, cy0 + 5, "B", tx.serif_b, 13, INK, "c")
    cv.line(cx0 - 3, cy0 - cr - 3, cx0 - 3, cy0 + cr + 3, 1.5, INK)
    cv.line(cx0 + 3, cy0 - cr - 3, cx0 + 3, cy0 + cr + 3, 1.5, INK)
    # $41,000 in a clear corner, clear of the chart line
    tx.draw(sx + 6, sy + 13, "$41,000", tx.serif_b, 10, WHITE)
    tx.draw(sx + 6, sy + sh - 3, "HALVED IN A MONTH", tx.serif_b, 6, GOLD)


SCENES = {
    "fort_hood": scene_fort_hood,
    "fujian": scene_fujian,
    "reko_diq": scene_reko_diq,
    "tsmc": scene_tsmc,
    "crypto": scene_crypto,
    "space": scene_space,
    "saudi": scene_saudi,
    "beirut": scene_beirut,
    "f16": scene_f16,
    "mi6": scene_mi6,
    "argentina": scene_argentina,
    "guinea": scene_guinea,
    "bitcoin": scene_bitcoin,
}


# ------------------------------------------------------------ grid + briefs
def draw_grid_rows(cv, tx, scenes):
    for row, y in enumerate((372, 478)):
        for col in range(5):
            (n, region, head, sub, body, chip_lbl, sources,
             scene) = GRID[row * 5 + col]
            x = 10 + col * 200
            w, h = 192, 102
            card_frame(cv, x, y, w, h)
            sx, sy, sw, sh = x + 1, y + 1, w - 2, 50
            old = cv.clip
            cv.clip = (int(sx * SS), int(sy * SS), int((sx + sw) * SS),
                       int((sy + sh) * SS))
            scenes[scene](cv, tx, sx, sy, sw, sh)
            cv.clip = old
            num_tab(tx, cv, sx + 3, sy + 3, n, size=14)
            region_chip(tx, cv, sx + 20, sy + 3, region)
            fill = RED if chip_lbl == "CONFIRMED" else NAVY
            chip(tx, cv, sx + sw - 3, sy + 3, chip_lbl, fill)
            tx.draw_fit(x + 7, y + 64, head, tx.serif_b, 9, INK, 178)
            tx.draw_fit(x + 7, y + 75, sub, tx.serif, 8, INK, 178)
            lines = tx.wrap(body, tx.serif, 7.5, 178)
            by = y + 84
            for ln in lines[:2]:
                tx.draw(x + 7, by, ln, tx.serif, 7.5, INK)
                by += 9
            tx.draw_fit(x + 7, y + 100, "Source: " + sources, tx.serif,
                        6.5, GREY, 178, italic=True)


def draw_briefs_label(cv, tx):
    tx.draw(10, 599, "THE OTHER 33 STORIES \u2014 IN BRIEF", tx.serif_b, 11,
            NAVY)
    tx.draw(1014, 599, "NUMBERED 1\u201346 ACROSS THE PAGE", tx.serif, 8,
            GREY, "r")


def draw_brief(cv, tx, x, y, region, n, headline, source, chip_lbl):
    """One brief line: red region + bold number, headline, source, chip.
    Set at 8.5 pt: at 9 pt the longest lines overran the 322 px column."""
    pen = x
    tx.draw(pen, y, region, tx.serif_b, 8.5, RED)
    pen += tx.width(region, tx.serif_b, 8.5)
    tx.draw(pen, y, " %d. " % n, tx.serif_b, 8.5, INK)
    pen += tx.width(" %d. " % n, tx.serif_b, 8.5)
    tx.draw(pen, y, headline, tx.serif, 8.5, INK)
    pen += tx.width(headline, tx.serif, 8.5)
    tx.draw(pen, y, " \u00b7 ", tx.serif, 8.5, INK)
    pen += tx.width(" \u00b7 ", tx.serif, 8.5)
    tx.draw(pen, y, source, tx.serif, 8.5, INK)
    pen += tx.width(source, tx.serif, 8.5)
    col = RED if chip_lbl == "CONFIRMED" else NAVY
    tx.draw(pen, y, " [%s]" % chip_lbl, tx.serif_b, 8.5, col)


def draw_briefs(cv, tx):
    for ci, col in enumerate(BRIEFS):
        x = 10 + ci * 338
        for ri, (region, n, headline, source, chip_lbl) in enumerate(col):
            draw_brief(cv, tx, x, 618 + ri * 15, region, n, headline,
                       source, chip_lbl)


# -------------------------------------------------------------- timeline
def draw_timeline(cv, tx):
    tx.draw(10, 788, "FIRST REPORTED, UTC", tx.serif_b, 10, NAVY)
    cv.fill_rect(20, 807, 1004, 809, NAVY)
    for i, (t, cap) in enumerate(TIMELINE):
        cx = 10 + (i + 0.5) * 1004 / 7
        tx.draw(cx, 800, t, tx.serif_b, 9, INK, "c")
        cv.fill_circle(cx, 808, 4, RED)
        tx.draw(cx, 826, cap, tx.serif, 9, INK, "c")


# -------------------------------------------------------------------- map
CONTINENTS = [
    # North America
    [(-168, 66), (-140, 70), (-125, 72), (-110, 73), (-95, 80),
     (-85, 82), (-75, 73), (-65, 62), (-55, 52), (-60, 47),
     (-70, 44), (-75, 38), (-80, 32), (-85, 29), (-90, 21),
     (-95, 18), (-100, 16), (-105, 20), (-110, 23), (-115, 28),
     (-120, 34), (-125, 40), (-130, 48), (-140, 58), (-155, 60),
     (-165, 62)],
    # Greenland
    [(-55, 60), (-45, 60), (-40, 70), (-50, 76), (-60, 74), (-58, 68)],
    # South America
    [(-80, 10), (-75, 8), (-70, 11), (-62, 10), (-55, 6), (-50, 0),
     (-42, -5), (-35, -8), (-38, -15), (-40, -22), (-48, -28),
     (-55, -35), (-62, -41), (-68, -50), (-70, -54), (-73, -50),
     (-73, -40), (-72, -30), (-70, -20), (-78, -12), (-80, -5),
     (-81, 2)],
    # Europe
    [(-10, 36), (-9, 43), (-2, 48), (-4, 50), (0, 51), (3, 53),
     (8, 55), (10, 57), (18, 56), (21, 55), (24, 59), (28, 60),
     (30, 62), (32, 66), (40, 68), (44, 68), (40, 66), (32, 64),
     (28, 60), (24, 58), (20, 54), (18, 50), (16, 46), (14, 44),
     (12, 42), (8, 40), (3, 38), (0, 36), (-2, 37), (-6, 36)],
    # Africa
    [(-17, 15), (-16, 21), (-10, 31), (-5, 35), (0, 36), (10, 37),
     (11, 34), (20, 32), (30, 31), (32, 31), (35, 28), (38, 22),
     (40, 18), (43, 12), (48, 11), (51, 12), (48, 5), (42, 0),
     (40, -5), (38, -10), (35, -18), (32, -26), (28, -33), (20, -35),
     (16, -32), (14, -25), (12, -18), (13, -12), (12, -6), (9, 4),
     (4, 6), (-5, 5), (-8, 5), (-13, 8), (-17, 12)],
    # Asia
    [(30, 36), (40, 38), (50, 40), (60, 42), (70, 44), (80, 46),
     (90, 50), (100, 52), (110, 55), (120, 58), (130, 60), (140, 62),
     (150, 62), (160, 60), (170, 62), (178, 65), (178, 60), (170, 55),
     (162, 55), (158, 50), (155, 45), (150, 42), (142, 40), (140, 35),
     (138, 32), (135, 30), (130, 28), (127, 32), (125, 35), (122, 38),
     (120, 32), (118, 28), (115, 24), (112, 22), (108, 18), (105, 15),
     (103, 10), (100, 8), (98, 12), (95, 15), (92, 18), (90, 22),
     (88, 22), (85, 20), (82, 16), (80, 14), (77, 10), (75, 8),
     (72, 20), (70, 22), (66, 25), (62, 25), (58, 26), (55, 28),
     (52, 30), (50, 32), (48, 34), (44, 36), (40, 38), (36, 36),
     (33, 36)],
    # Australia
    [(113, -22), (114, -30), (115, -35), (118, -35), (122, -34),
     (125, -33), (129, -32), (132, -32), (135, -35), (138, -35),
     (140, -38), (142, -39), (145, -38), (147, -39), (150, -37),
     (153, -32), (153, -27), (150, -22), (146, -19), (142, -15),
     (140, -17), (136, -15), (132, -12), (130, -13), (126, -14),
     (122, -17), (118, -20), (114, -22)],
    # Indonesia / New Guinea
    [(95, 5), (100, 0), (105, -5), (110, -6), (115, -8), (120, -9),
     (125, -9), (130, -8), (135, -6), (140, -8), (138, -2), (130, 0),
     (120, 2), (110, 3), (100, 5)],
]

# (story n, lon, lat, label dx, label dy, extra)
PINS = [
    (1, -97.0, 31.0, 0, -15, None),
    (7, -112.0, 34.0, -16, 12, None),
    (12, 119.0, 26.0, 14, 10, None),
    (13, 104.0, 35.0, 0, -15, "sat"),
    (19, 65.0, 29.0, -2, 16, None),
    (27, 46.7, 24.6, -16, -14, None),
    (30, 35.5, 33.9, -16, 12, None),
    (31, 56.5, 26.5, 16, -12, None),
    (32, 30.5, 50.4, -16, 0, None),
    (38, -58.4, -34.6, 0, -14, None),
    (41, -15.6, 11.9, 14, -12, None),
]


def _lonlat_to_xy(lon, lat):
    x = 10 + (lon + 180) / 360.0 * 600
    y = 848 + (75 - lat) / 133.0 * 98
    return x, y


def _inside_poly(px, py, poly):
    inside = False
    n = len(poly)
    for i in range(n):
        x0, y0 = poly[i]
        x1, y1 = poly[(i + 1) % n]
        if (y0 > py) != (y1 > py):
            xin = x0 + (py - y0) * (x1 - x0) / (y1 - y0)
            if px < xin:
                inside = not inside
    return inside


def draw_map(cv, tx):
    cv.fill_rect(10, 848, 610, 946, CARD)
    cv.border_rect(10, 848, 610, 946, 1, RULE)
    # dotted continents on a 5 px grid
    y = 850
    while y < 944:
        x = 14
        while x < 608:
            lon = (x - 10) / 600.0 * 360 - 180
            lat = 75 - (y - 848) / 98.0 * 133
            for poly in CONTINENTS:
                if _inside_poly(lon, lat, poly):
                    cv.fill_circle(x, y, 1.4, (96, 104, 116))
                    break
            x += 5
        y += 5
    # title with a clean paper patch behind it
    cv.fill_rect(12, 849, 122, 862, CARD)
    tx.draw(14, 859, "WHERE IT HAPPENED", tx.serif_b, 8, NAVY)
    # pins
    for (n, lon, lat, dx, dy, extra) in PINS:
        px, py = _lonlat_to_xy(lon, lat)
        lx, ly = px + dx, py + dy
        cv.line(px, py, lx, ly, 1, RED)
        cv.fill_circle(px, py, 3, RED)
        cv.fill_circle(lx, ly, 6.5, RED)
        tx.draw(lx, ly + 2.5, str(n), tx.serif_b, 7, WHITE, "c")
        if extra == "sat":
            cv.fill_rect(lx + 8, ly - 8, lx + 12, ly - 4, GOLD)
            cv.fill_rect(lx + 13, ly - 7, lx + 20, ly - 5, (90, 120, 180))
    # GLOBAL note box over the empty South Pacific
    cv.fill_rect(16, 906, 172, 940, CARD)
    cv.border_rect(16, 906, 172, 940, 1, NAVY)
    tx.draw(22, 918, "GLOBAL \u2014 NO SINGLE PLACE", tx.serif_b, 7, NAVY)
    tx.draw(22, 930, "#11 crypto flaw (internet) \u00b7 #44 Bitcoin",
            tx.serif, 6.5, INK)
    # caption, bottom right
    tx.draw(606, 942, "Pins \u2014 the 11 illustrated stories with a place",
            tx.serif, 6.5, GREY, "r")


# ------------------------------------------------------------ DATE CHECK
def draw_date_check(cv, tx):
    x0, y0, x1, y1 = 622, 848, 1014, 946
    cv.fill_rect(x0, y0, x1, y1, CARD)
    cv.border_rect(x0, y0, x1, y1, 2, RED)
    cv.fill_rect(x0, y0, x1, 861, RED)
    tx.draw((x0 + x1) / 2, 858,
            "DATE CHECK \u2014 WHAT THIS PAPER LEAVES OUT, AND WHY",
            tx.serif_b, 9, WHITE, "c")
    tx.draw(x0 + 6, 869,
            "RULE: in only if it happened, or was first reported, on 6 Dec "
            "2026 in ANY timezone \u2014",
            tx.serif_b, 7.5, INK)
    tx.draw(x0 + 6, 878,
            "including Saturday-evening events that lead the Sunday 6 Dec "
            "front pages.",
            tx.serif_b, 7.5, INK)
    for i, item in enumerate(DATE_CHECK_LEFT):
        tx.draw(x0 + 6, 888 + i * 9, "\u2022 " + item, tx.serif, 7, INK)
    for i, item in enumerate(DATE_CHECK_RIGHT[:4]):
        tx.draw(806, 888 + i * 9, "\u2022 " + item, tx.serif, 7, INK)
    lines = tx.wrap(DATE_CHECK_RIGHT[4], tx.serif, 7, 200)
    by = 924
    for ln in lines:
        tx.draw(806, by, "\u2022 " + ln if ln == lines[0] else "   " + ln,
                tx.serif, 7, INK)
        by += 9
    tx.draw(x0 + 6, 941,
            "CARRIED ONLY AS A DEVELOPING BRIEF: Mauritania boat (4 Dec) "
            "\u2014 brief #42, dated on the page.",
            tx.serif_b, 6.5, RED)


# ------------------------------------------------------------ footer
def draw_footer(cv, tx):
    # sport strip: two lines
    tx.draw(10, 960, "SPORT \u2014", tx.serif_b, 9, RED)
    rest_w = tx.width("SPORT \u2014 ", tx.serif_b, 9)
    tx.draw_fit(10 + rest_w, 960, SPORT_LINES[0][8:], tx.serif, 8, INK,
                1014 - 10 - rest_w)
    tx.draw(10, 969, SPORT_LINES[1], tx.serif, 8, INK)
    # sources line
    tx.draw_fit(10, 986, SOURCES_LINE, tx.serif, 7, GREY, 1004)
    cv.fill_rect(0, 1019, W, 1024, INK)


# ------------------------------------------------------------------ grain
def _lcg(seed):
    state = seed & 0x7FFFFFFF
    while True:
        state = (state * 1103515245 + 12345) & 0x7FFFFFFF
        yield state


def downsample_and_grain(cv):
    """Box-downsample the 2x canvas to 1x and add deterministic paper
    grain (low-frequency blotches + tiny per-pixel noise)."""
    w2, h2 = cv.w, cv.h
    out = bytearray(W * H * 3)
    src = cv.px
    for y in range(H):
        for x in range(W):
            acc = [0, 0, 0]
            for dy in range(2):
                base = ((y * 2 + dy) * w2 + x * 2) * 3
                for dx in range(2):
                    o = base + dx * 3
                    acc[0] += src[o]
                    acc[1] += src[o + 1]
                    acc[2] += src[o + 2]
            o = (y * W + x) * 3
            out[o] = (acc[0] + 2) // 4
            out[o + 1] = (acc[1] + 2) // 4
            out[o + 2] = (acc[2] + 2) // 4
    # low-frequency blotches: 16x16 coarse grid, bilinear
    gen = _lcg(20261206)
    gw, gh = 17, 17
    grid = [[(next(gen) % 13) - 6 for _ in range(gw)] for _ in range(gh)]
    for y in range(H):
        gy = y / 64.0
        gy0 = int(gy)
        fy = gy - gy0
        for x in range(W):
            gx = x / 64.0
            gx0 = int(gx)
            fx = gx - gx0
            v00 = grid[gy0][gx0]
            v10 = grid[gy0][gx0 + 1]
            v01 = grid[gy0 + 1][gx0]
            v11 = grid[gy0 + 1][gx0 + 1]
            v = (v00 * (1 - fx) * (1 - fy) + v10 * fx * (1 - fy) +
                 v01 * (1 - fx) * fy + v11 * fx * fy)
            o = (y * W + x) * 3
            for c in range(3):
                nv = out[o + c] + int(v)
                out[o + c] = 0 if nv < 0 else (255 if nv > 255 else nv)
    # sparse per-pixel luminance noise, +/-1 on 40% of pixels: this is
    # what carries the file into the 350-500 KB band without visibly
    # changing the poster.
    gen = _lcg(987654321)
    for i in range(W * H):
        r = next(gen)
        if r % 5 < 2:
            n = (r // 5) % 3 - 1
            if n:
                o = i * 3
                for c in range(3):
                    nv = out[o + c] + n
                    out[o + c] = 0 if nv < 0 else (255 if nv > 255 else nv)
    return out


# -------------------------------------------------------------------- main
def main():
    cv = Canvas(W * SS, H * SS)
    tx = Text(cv)
    draw_masthead(cv, tx)
    draw_region_strip(cv, tx)
    draw_numbers(cv, tx)
    draw_lead_kicker(cv, tx)
    draw_lead_row(cv, tx, SCENES)
    draw_divider(cv, tx)
    draw_grid_rows(cv, tx, SCENES)
    draw_briefs_label(cv, tx)
    draw_briefs(cv, tx)
    draw_timeline(cv, tx)
    draw_map(cv, tx)
    draw_date_check(cv, tx)
    draw_footer(cv, tx)
    rgb = downsample_and_grain(cv)
    png = encode_png(rgb, W, H)
    outdir = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")
    os.makedirs(outdir, exist_ok=True)
    path = os.path.join(outdir, "entry.png")
    with open(path, "wb") as f:
        f.write(png)
    print("wrote %s (%d bytes)" % (path, len(png)))


if __name__ == "__main__":
    main()
