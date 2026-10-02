#!/usr/bin/env python3
"""Cr6Ti image codec (rUGP). Decoder ported from rugptools Cr6Ti (RugpObject.cs).

Object layout (verified against PC/Vita data; byte 0 = 0x00, byte 1 = schema):
  +2  u32 unk1 (0x45)      +6  u16 canvas w   +8  u16 canvas h
  +10 u32 unk4             +14 u16 width      +16 u16 height
  +18 u32 flags (low byte 2 = opaque, 3 = transparent)
  +22 u32 depth (opaque: bit 2 set -> Opaque1, else Opaque2 with per-channel bit depths)
  +26 u8 unk5  +27 u16 unk6  +29 u8 class-cache count (5) +30 u16 class ref (0 = none)
  +32 u32 datasize, +36 u32 unk7, +40 u32 unk8, +44 packed bitstream (datasize bytes),
  then a 2-byte trailer.

Usage: r6ti.py decode ARCHIVE UNIT_OFFSET SIZE OUT.png
"""
import struct, sys

class Bits:
    def __init__(self, d, p):
        self.d = d; self.p = p; self.n = 0; self.t = 0
    def bit(self):
        if self.n == 0:
            self.t = self.d[self.p]; self.p += 1
        b = self.t & 1; self.t >>= 1; self.n = (self.n + 1) & 7
        return b
    def unsigned(self):
        if not self.bit(): return 0
        t = 1
        while True:
            t = (t << 1) | self.bit()
            if not self.bit(): break
        return t - 1
    def signed(self):
        if not self.bit(): return 0
        s = 1 - self.bit() * 2
        t = 1; i = 0
        while i < 6 and self.bit():
            t = (t << 1) | self.bit(); i += 1
        return s * t

def cu(x): return 0 if x < 0 else 255 if x > 255 else x
def ci(x): return -128 if x < -128 else 127 if x > 127 else x

def _skip_class_list(d, p):
    """Skip one alterdec ReadClassList (recursive, non-inline refs only).
    Returns (p, first class word)."""
    w, = struct.unpack_from('<H', d, p); p += 2
    if w == 0xFFFF:
        p += 2                            # schema
        n = d[p]; p += 1 + n              # encoded class name
    elif not (w & 0x8000):
        return p, w                       # no class: end
    flag, = struct.unpack_from('<H', d, p); p += 2
    if flag & 0x40:
        raise ValueError('inline object in image class list not handled')
    p += 8                                # enc offset + enc size
    p, _ = _skip_class_list(d, p)         # rest of the list
    p += 4 if (flag & 7) == 1 else (1 if flag & 0x8000 else 2)
    return p, w


def parse_header(d, inline=False):
    unk1, = struct.unpack_from('<I', d, 2)
    cw, ch = struct.unpack_from('<HH', d, 6)
    unk4, = struct.unpack_from('<I', d, 10)
    w, h = struct.unpack_from('<HH', d, 14)
    flags, depth = struct.unpack_from('<II', d, 18)
    unk5 = d[26]; unk6, = struct.unpack_from('<H', d, 27)
    p = 29
    if unk5 in (3, 4):
        # variant seen on PC overlay/UI images: no class list; datasize at +29,
        # data at +41, no 2-byte trailer (verified: 41 + datasize == object size)
        ref = None
    else:
        if not inline:
            ncache = d[p]; p += 1         # alterdec ReadClassList: first read pushes n empty classes
        p, ref = _skip_class_list(d, p)   # (inline objects: the containing stream already read it)
    datasize, unk7, unk8 = struct.unpack_from('<III', d, p)
    p += 12
    return dict(unk1=unk1, cw=cw, ch=ch, unk4=unk4, w=w, h=h, flags=flags, depth=depth,
                unk5=unk5, unk6=unk6, ref=ref, datasize=datasize, unk7=unk7, unk8=unk8, data=p)

def _vlen(d, p, base=0, first=None):
    """0xFF-continuation length (Vita FUN_81065a84)."""
    if first is None:
        v = d[p]; p += 1
    else:
        v = first
    if v != 0xFF and first is None:
        return v, p
    tot = 0xFF if first is None else base
    b = d[p]; p += 1
    while b == 0xFF:
        tot += 0xFF; b = d[p]; p += 1
    return tot + b, p


def decode_vita_pal(d, H):
    """Vita 8-bit paletted Cr6Ti: 256 x BGRA palette, then indices.
    depth 0x0811: row-coded (eboot FUN_81065a84); depth 0x0810: raw (FUN_81065f06)."""
    w, h = H['w'], H['h']
    p = H['data']
    pal = d[p:p + 1024]; p += 1024
    idx = bytearray(w * h)
    row = bytearray(w)
    y = 0
    if not H['depth'] & 1:
        # depth 0x0810: raw indices, row stride rounded up to 8 (eboot FUN_81065f06)
        stride = (w + 7) // 8 * 8
        for yy in range(h):
            idx[yy * w:(yy + 1) * w] = d[p + yy * stride:p + yy * stride + w]
        p += stride * h
        y = h
    while y < h:
        t = d[p]; p += 1
        if t == 0:
            n, p = _vlen(d, p)
            row = bytearray(w)
            for _ in range(n + 1):
                if y >= h: break
                idx[y * w:(y + 1) * w] = row; y += 1
            continue
        if t == 1:
            row = bytearray(w); x = 0
            n, p = _vlen(d, p)
            while True:
                x += n                        # gap (index 0)
                m, p = _vlen(d, p)
                row[x:x + m] = d[p:p + m]; p += m; x += m
                n, p = _vlen(d, p)
                if n == 0: break
        elif t == 2:
            row = bytearray(w)
            n, p = _vlen(d, p); x = n
            while True:
                m, p = _vlen(d, p)
                if m == 0: break
                v = d[p]; p += 1
                row[x:x + m] = bytes([v]) * m; x += m
        elif t == 3:
            row = bytearray(d[p:p + w]); p += w
        elif t == 4:
            x = 0
            while True:
                b = d[p]; p += 1
                cnt = b & 0x7F
                if cnt == 0: break
                if cnt == 0x7F:
                    cnt, p = _vlen(d, p, base=0x7F, first=0x7F)
                if b & 0x80:
                    v = row[x]                # value already in the row buffer here
                else:
                    v = d[p]; p += 1
                row[x:x + cnt] = bytes([v]) * cnt; x += cnt
        # t >= 5: row buffer unchanged (repeat previous row)
        idx[y * w:(y + 1) * w] = row[:w]; y += 1
    px = bytearray(w * h * 4)
    for i, c in enumerate(idx):
        b, g, r = pal[c * 4], pal[c * 4 + 1], pal[c * 4 + 2]
        px[i * 4:i * 4 + 4] = bytes((r, g, b, 0 if c == 0 and H.get('masked') else 255))
    return H, bytes(px), p


def is_vita_pal(H):
    return (H['depth'] & 0xFFFE) == 0x0810


def decode(d, inline=False):
    H = parse_header(d, inline)
    if is_vita_pal(H):
        return decode_vita_pal(d, H)
    w, h = H['w'], H['h']
    c = Bits(d, H['data'])
    px = bytearray(w * h * 4)
    sr = [0] * w; sg = [0] * w; sb = [0] * w
    mode = H['flags'] & 0xFF
    def put(x, y, r, g, b, a):
        if x >= w: return
        sr[x] = r; sg[x] = g; sb[x] = b
        i = (y * w + x) * 4; px[i] = b; px[i+1] = g; px[i+2] = r; px[i+3] = a   # stored BGR
    if mode == 2 and H['depth'] & 4:
        for y in range(h):
            count = -1; r = g = b = 0; dg = 0; x = 0
            while x < w:
                if count == -1: count = c.unsigned()
                if c.bit():
                    r, g, b = sr[x], sg[x], sb[x]; dg = 0
                else:
                    t = cu(g + dg * 2) - g
                    dg = ci(c.signed() + int(t / 2))
                    r = cu(r + dg * 2); g = cu(g + dg * 2); b = cu(b + dg * 2)
                    r = cu(r + c.signed() * 2); b = cu(b + c.signed() * 2)
                put(x, y, r, g, b, 255); x += 1; count -= 1
                if count == -1 and x < w:
                    n = c.unsigned() + 1
                    for _ in range(n):
                        put(x, y, r, g, b, 255); x += 1
                    dg = 0
    elif mode == 2:
        dep = H['depth']
        rd, gd, bd = (dep >> 8) & 0xFF, (dep >> 16) & 0xFF, (dep >> 24) & 0xFF
        for y in range(h):
            count = -1; r = g = b = 0; x = 0
            while x < w:
                if count < 0: count = c.unsigned()
                if c.bit():
                    r, g, b = sr[x], sg[x], sb[x]
                else:
                    dd = c.signed() << (8 - gd)
                    r = cu(r + dd); g = cu(g + dd); b = cu(b + dd)
                    r = cu(r + (c.signed() << (8 - rd))) & (0x100 - (1 << (8 - rd)))
                    g = g & (0x100 - (1 << (8 - gd)))
                    b = cu(b + (c.signed() << (8 - bd))) & (0x100 - (1 << (8 - bd)))
                put(x, y, r, g, b, 255); x += 1; count -= 1
                if count < 0 and x < w:
                    n = c.unsigned() + 1
                    for _ in range(n):
                        put(x, y, r, g, b, 255); x += 1
    elif mode == 3:
        for y in range(h):
            x = 0; ta = 0; dg = 0; r = g = b = 0; samea = 0; samef = 0; f = True; a = 0
            while x < w:
                samea -= 1
                if samea < 0:
                    ta += c.signed()
                    if ta == 0:
                        n = c.unsigned()
                        for _ in range(n + 1):
                            put(x, y, 0, 0, 0, 0); x += 1
                        continue
                    if ta == 32: samea = c.unsigned()
                    a = cu(ta * 8)
                samef -= 1
                if samef < 0:
                    f = not f; samef = c.unsigned(); dg = 0
                if f:
                    if samea < samef:
                        put(x, y, r, g, b, a); x += 1
                    else:
                        if samef > 0: samea -= samef
                        for _ in range(samef + 1):
                            put(x, y, r, g, b, a); x += 1
                        samef = 0
                else:
                    if c.bit():
                        if x < w:
                            r, g, b = sr[x], sg[x], sb[x]; put(x, y, r, g, b, a)
                        x += 1; dg = 0
                    else:
                        tg = cu(g + dg * 2) - g
                        if tg < -128: tg += 256
                        if tg > 127: tg -= 256
                        dg = ci(int(tg / 2) + c.signed())
                        r = cu(r + dg * 2 + c.signed() * 2)
                        g = cu(g + dg * 2)
                        b = cu(b + dg * 2 + c.signed() * 2)
                        r &= 0xFE; g &= 0xFE; b &= 0xFE
                        put(x, y, r, g, b, a); x += 1
    else:
        raise ValueError(f'unknown image mode {mode}')
    return H, bytes(px), c.p

if __name__ == '__main__':
    from rio import Ocean
    from PIL import Image
    cmd, arc, off, size, out = sys.argv[1:6]
    d = Ocean(arc).read(int(off, 0) * 2, int(size, 0))
    H, px, end = decode(d)
    print({k: (hex(v) if isinstance(v, int) else v) for k, v in H.items()}, 'bitstream end', end, 'of', len(d), file=sys.stderr)
    Image.frombytes('RGBA', (H['w'], H['h']), px).save(out)


# ---------------------------------------------------------------- encoders

class BitWriter:
    def __init__(self):
        self.out = bytearray(); self.cur = 0; self.n = 0
    def bit(self, b):
        if b: self.cur |= 1 << self.n
        self.n += 1
        if self.n == 8:
            self.out.append(self.cur); self.cur = 0; self.n = 0
    def unsigned(self, u):
        if u == 0:
            self.bit(0); return
        self.bit(1)
        v = u + 1
        bits = bin(v)[3:]                 # after the implicit leading 1
        for i, c in enumerate(bits):
            self.bit(int(c))
            self.bit(1 if i < len(bits) - 1 else 0)
    def signed(self, v):
        if v == 0:
            self.bit(0); return
        self.bit(1); self.bit(1 if v < 0 else 0)
        bits = bin(abs(v))[3:]
        assert len(bits) <= 6, v
        for c in bits:
            self.bit(1); self.bit(int(c))
        if len(bits) < 6:
            self.bit(0)
    def getvalue(self):
        return bytes(self.out) + (bytes([self.cur]) if self.n else b'')


def encode_opaque1(rgb, w, h, tol=0):
    """Encode an RGB image (bytes, w*h*3) with the Opaque1 scheme.

    Mirrors decode() exactly (prediction slope, above-bit, runs), so the
    decoder reproduces the encoder's internal reconstruction. tol > 0 lets a
    pixel reuse 'above' or extend a run when every channel is within tol,
    trading quality for size.
    """
    bw = BitWriter()
    above = [(0, 0, 0)] * w
    for y in range(h):
        row = rgb[y * w * 3:(y + 1) * w * 3]
        # stream channel order is B,G,R (decode() swaps on output)
        tgt = [(row[i + 2] & 0xFE, row[i + 1] & 0xFE, row[i] & 0xFE) for i in range(0, w * 3, 3)]
        r = g = b = 0; dg = 0; x = 0
        newrow = [None] * w
        def close(p, q):
            return abs(p[0] - q[0]) <= tol and abs(p[1] - q[1]) <= tol and abs(p[2] - q[2]) <= tol
        while x < w:
            # plan an explicit block of k pixels starting at x, then a run
            k = 0; xx = x
            # explicit pixels until a repeat opportunity (next pixel ~ this one)
            while True:
                k += 1; xx += 1
                if xx >= w: break
                if close(tgt[xx], tgt[xx - 1]): break
            bw.unsigned(k - 1)
            for i in range(x, x + k):
                t = tgt[i]
                if close(t, above[i]):
                    bw.bit(1)
                    r, g, b = above[i]; dg = 0
                else:
                    bw.bit(0)
                    pt = cu(g + dg * 2) - g
                    want = (t[1] - g) // 2
                    sd = want - int(pt / 2)
                    sd = max(-127, min(127, sd))
                    dg = ci(sd + int(pt / 2))
                    bw.signed(sd)
                    r = cu(r + dg * 2); g = cu(g + dg * 2); b = cu(b + dg * 2)
                    sr = max(-127, min(127, (t[0] - r) // 2)); bw.signed(sr); r = cu(r + sr * 2)
                    sb = max(-127, min(127, (t[2] - b) // 2)); bw.signed(sb); b = cu(b + sb * 2)
                newrow[i] = (r, g, b)
            x += k
            if x < w:
                # run of repeats of the current pixel (at least 1)
                n = 1
                while x + n < w and close(tgt[x + n], (r, g, b)):
                    n += 1
                bw.unsigned(n - 1)
                for i in range(x, x + n):
                    newrow[i] = (r, g, b)
                x += n
                dg = 0
        above = newrow
    return bw.getvalue()


def build_object(template, data):
    """New Cr6Ti object: template's 44-byte header with datasize replaced, the
    bitstream, then the template's 2-byte trailer."""
    hdr = bytearray(template[:44])
    struct.pack_into('<I', hdr, 32, len(data))
    return bytes(hdr) + data + template[-2:]


def encode_transparent(rgba, w, h, tol=0):
    """Encode RGBA (w*h*4 bytes) with the Transparent (mode 3) scheme.

    Simple valid stream mirroring decode(): every row toggles once into
    literal colour mode with a count larger than the row, so colour runs are
    not used; alpha is re-read per pixel (ta in 0..32, a = min(255, ta*8));
    fully transparent pixels are coded as runs. Pixel colours are stored with
    7-bit precision (decoder masks to & 0xFE). Channel order in the stream is
    B,G,R like the opaque modes.
    """
    bw = BitWriter()
    above = [(0, 0, 0)] * w
    for y in range(h):
        row = rgba[y * w * 4:(y + 1) * w * 4]
        px = [(row[i + 2], row[i + 1], row[i], row[i + 3]) for i in range(0, w * 4, 4)]
        tas = [min(32, (p[3] + 4) // 8) for p in px]
        x = 0; ta = 0; dg = 0; r = g = b = 0
        samef = 0; f = True
        newrow = [None] * w
        while x < w:
            # alpha (samea is always -1 here: re-read every pixel)
            t = tas[x]
            bw.signed(t - ta); ta = t
            if ta == 0:
                n = 1
                while x + n < w and tas[x + n] == 0:
                    n += 1
                bw.unsigned(n - 1)
                for i in range(x, x + n):
                    newrow[i] = (0, 0, 0)
                x += n
                continue
            if ta == 32:
                bw.unsigned(0)            # samea = 0 -> re-read next pixel
            samef -= 1
            if samef < 0:
                f = not f
                if f:                     # never leave literal mode within a row
                    raise AssertionError('unexpected repeat mode')
                # literal run covering exactly the remaining visible pixels of
                # this row (as the original encoder does; no counts past the row end)
                k = sum(1 for i in range(x, w) if tas[i] > 0)
                bw.unsigned(k - 1)
                samef = k - 1
                dg = 0
            tb_, tg_, tr_ = px[x][0] & 0xFE, px[x][1] & 0xFE, px[x][2] & 0xFE
            ab = above[x]
            if abs(ab[0] - tb_) <= tol and abs(ab[1] - tg_) <= tol and abs(ab[2] - tr_) <= tol:
                bw.bit(1)
                r, g, b = ab; dg = 0
            else:
                bw.bit(0)
                tg = cu(g + dg * 2) - g
                if tg < -128: tg += 256
                if tg > 127: tg -= 256
                want = (tg_ - g) // 2
                sd = max(-127, min(127, want - int(tg / 2)))
                dg = ci(int(tg / 2) + sd)
                bw.signed(sd)
                # decoder clamps once: r = cu(r + dg*2 + sr*2)
                sr = max(-127, min(127, (tb_ - (r + dg * 2)) // 2)); bw.signed(sr)
                r = cu(r + dg * 2 + sr * 2)
                g = cu(g + dg * 2)
                sb = max(-127, min(127, (tr_ - (b + dg * 2)) // 2)); bw.signed(sb)
                b = cu(b + dg * 2 + sb * 2)
                r &= 0xFE; g &= 0xFE; b &= 0xFE
            newrow[x] = (r, g, b)
            x += 1
        above = newrow
    return bw.getvalue()


def quantize256(rgba, w, h):
    """-> (palette bytes 1024 [B,G,R,0]*256, index bytes w*h). Index 0 is kept
    for fully transparent pixels when present."""
    from PIL import Image
    im = Image.frombytes('RGBA', (w, h), rgba)
    q = im.convert('RGB').quantize(colors=256, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
    pal = q.getpalette()[:768] + [0] * (768 - len(q.getpalette()[:768]))
    out = bytearray()
    for i in range(256):
        out += bytes((pal[i * 3 + 2], pal[i * 3 + 1], pal[i * 3], 0))
    return bytes(out), q.tobytes()


def encode_vita_pal_raw(rgba, w, h):
    """depth 0x0810: palette + raw indices, row stride rounded up to 8."""
    pal, idx = quantize256(rgba, w, h)
    stride = (w + 7) // 8 * 8
    body = bytearray(pal)
    for y in range(h):
        body += idx[y * w:(y + 1) * w] + b'\0' * (stride - w)
    return bytes(body)


def encode_vita_pal_rle(rgba, w, h):
    """depth 0x0811: palette + per-row coding; uses row types 3 (raw), 4 (runs)
    and 5 (repeat previous row), whichever is smallest."""
    pal, idx = quantize256(rgba, w, h)
    body = bytearray(pal)
    prev = None
    for y in range(h):
        row = idx[y * w:(y + 1) * w]
        if prev is not None and row == prev:
            body.append(5); continue
        # type 4: runs of literal values (cnt <= 126 per token; 0x7f extends)
        t4 = bytearray([4]); x = 0
        while x < w:
            v = row[x]; n = 1
            while x + n < w and row[x + n] == v:
                n += 1
            x += n
            while n:
                k = min(n, 126); n -= k
                t4 += bytes((k, v))
        t4.append(0)
        t3 = bytes([3]) + row
        body += t4 if len(t4) < len(t3) else t3
        prev = row
    return bytes(body)
