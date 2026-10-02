#!/usr/bin/env python3
"""rUGP 'oor' (COptimizedObs) sound stream: compact Ogg-Vorbis pages.

Page header (eboot FUN_81140200, ogg_sync_pageseek replacement):
  byte0: 0x40|0x80 = granule present (8 bytes BE follow byte0, header resumes at +9)
         0x08 = single tiny packet (2-3 bytes, Vorbis header shorthand)
         0x10 = last packet continues on the next page, 0x04 = end of stream
  otherwise a bit-packed header gives: lacing bit width w, packet count n,
  base length b; packet i length = b + read(w bits).
Usage: oor.py FILE|rio:OFFSET  -> page listing
"""
import struct, sys


class Bits:
    def __init__(self, d, pos=0):
        self.d, self.pos = d, pos

    def read(self, n):
        v = 0
        for _ in range(n):
            v = (v << 1) | ((self.d[self.pos >> 3] >> (7 - (self.pos & 7))) & 1)
            self.pos += 1
        return v


def page(d, at):
    """Parse one page at d[at:]; returns dict or None."""
    p = d[at:]
    if len(p) < 3:
        return None
    b0 = p[0]
    gran = None
    if (b0 & 0xC0) < 0x40:
        q = 0; b1 = p[1]
    else:
        if len(p) < 12:
            return None
        gran = int.from_bytes(p[1:9], 'big')
        q = 9; b1 = p[10]
    if b0 & 8 == 0:
        w = (b1 >> 6) | (p[q] & 3) << 2
        n = (p[q + 2] >> 5) | (b1 & 0x1F) << 3
        mode = (p[q + 2] & 0x1F) >> 3
        if mode == 0:
            base, hb = 0, 0x15
        elif mode == 1:
            base, hb = (p[q + 3] >> 3) | (p[q + 2] & 7) << 5, 0x1D
        elif mode == 2:
            base, hb = p[q + 3] | (p[q + 2] & 7) << 8, 0x20
        else:
            raise ValueError(f'bad page mode at {at:#x}')
    else:
        w, n, hb = 0, 1, 6
        base = 3 if (b1 & 7) >> 1 == 3 else 2
        if gran is not None:
            base += 10
    if gran is not None:
        hb += 0x48
    br = Bits(p, hb)
    lens = [base + (br.read(w) if w else 0) for _ in range(n)]
    hlen = (w * n + hb + 7) >> 3
    return dict(at=at, flags=b0, gran=gran, w=w, n=n, base=base, hbits=hb,
                hlen=hlen, lens=lens, size=hlen + sum(lens))


def pages(d):
    at = 0; out = []
    while at < len(d):
        pg = page(d, at)
        if pg is None or pg['size'] <= 0:
            break
        out.append(pg); at += pg['size']
    return out, at


def main():
    src = sys.argv[1]
    if src.startswith('rio:'):
        from rio import Ocean
        import csv
        oc = Ocean(sys.argv[2]); off = int(src[4:], 16)
        size = int(sys.argv[3], 16)
        d = oc.read(off * 2, size)
    else:
        d = open(src, 'rb').read()
    ps, end = pages(d)
    for pg in ps[:12]:
        print(f"{pg['at']:#8x} fl={pg['flags']:#04x} gran={pg['gran']} n={pg['n']} w={pg['w']} base={pg['base']} hlen={pg['hlen']} size={pg['size']}")
    print(f'... {len(ps)} pages, parsed {end:#x} of {len(d):#x}')
    for pg in ps[-3:]:
        print(f"{pg['at']:#8x} fl={pg['flags']:#04x} gran={pg['gran']} n={pg['n']} size={pg['size']}")


if __name__ == '__main__':
    main()
