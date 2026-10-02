#!/usr/bin/env python3
"""CBg2d (background) objects: inline Cr6Ti images + 0.75x Vita layout.

Verified layout (PC vs Vita pairs): u16 width @6, u16 height @8, u32 @18 and
u32 @22 (origin) are scaled by 0.75 on the Vita. Each inline image is a Cr6Ti
serialized inline (class word 0x8005, flag 0xC040) that starts with the bytes
'45 00 00 00' (= a normal Cr6Ti object minus its 2-byte '00 04' prefix); its
length is 42 + even(datasize) + 2. The Vita stores the inline images as
8-bit palette RLE (depth 0x0811).
"""
import struct
from r6ti import parse_header, decode

MARK = bytes.fromhex('40c045000000')


def inline_images(body):
    """-> list of (start, length) of inline images (start at the '45 00 00 00')."""
    out = []
    i = body.find(MARK)
    while i != -1 and i < len(body):
        st = i + 2
        H = parse_header(b'\x00\x04' + body[st:st + 64], inline=True)
        ln = (H['data'] - 2) + ((H['datasize'] + 1) // 2 * 2) + 2
        out.append((st, ln))
        i = body.find(MARK, st + ln)
    return out


def decode_inline(body, st, ln):
    return decode(b'\x00\x04' + body[st:st + ln], inline=True)


def convert(body, vita_template_inline_hdr, scale=0.75):
    """PC CBg2d -> Vita-style CBg2d (fields scaled, inline images re-encoded
    as palette RLE at scaled size). vita_template_inline_hdr: 42 header bytes of
    a Vita inline image (from '45 00 00 00' up to the data; see template_header)."""
    from PIL import Image
    from r6ti import encode_vita_pal_rle
    imgs = inline_images(body)
    if not imgs:
        raise ValueError('no inline image')
    out = bytearray(body[:imgs[0][0]])
    sc = lambda v: int(v * scale)
    w, h = struct.unpack_from('<HH', out, 6)
    struct.pack_into('<HH', out, 6, sc(w), sc(h))
    for o in (18, 22):
        v, = struct.unpack_from('<I', out, o)
        struct.pack_into('<I', out, o, sc(v))
    for k, (st, ln) in enumerate(imgs):
        H, px, _ = decode_inline(body, st, ln)
        vw, vh = max(1, sc(H['w'])), max(1, sc(H['h']))
        im = Image.frombytes('RGBA', (H['w'], H['h']), px).resize((vw, vh), Image.LANCZOS)
        data = encode_vita_pal_rle(im.tobytes(), vw, vh)
        hdr = bytearray(vita_template_inline_hdr)
        # inline header = object header minus 2 and without the class-cache
        # count byte: cw,ch @4, unk4 @8, w,h @12, datasize @len(hdr)-12
        struct.pack_into('<HH', hdr, 4, sc(H['cw']), sc(H['ch']))
        ux, uy = struct.unpack_from('<HH', body, st + 8)
        struct.pack_into('<HH', hdr, 8, sc(ux), sc(uy))
        struct.pack_into('<HH', hdr, 12, vw, vh)
        struct.pack_into('<I', hdr, len(hdr) - 12, len(data))
        out += hdr + data + (b'\0' if len(data) % 2 else b'') + b'\0\0'
        nxt = imgs[k + 1][0] if k + 1 < len(imgs) else len(body)
        out += body[st + ln:nxt]
    return bytes(out)


def template_header(body):
    """Header bytes (from '45 00 00 00' up to the pixel data) of the first inline image."""
    st, ln = inline_images(body)[0]
    H = parse_header(b'\x00\x04' + body[st:st + 64], inline=True)
    return body[st:st + H['data'] - 2]
