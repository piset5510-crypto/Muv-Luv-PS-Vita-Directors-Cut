#!/usr/bin/env python3
"""Heuristic full-graph crawl of an rUGP ocean.

Starts from the project tree (rio.py) and follows object references found inside
object bodies. A reference is   <flag u16> <enc offset u32> <enc size u32>
(alterdec ReadClassList). Crypted sub-buffers (header xx xx d1 36 xx xx 2e c9)
are decrypted with key 0x7E6B8CE2 and scanned too.

A candidate reference is accepted only if:
  * flag low byte is 0x08/0x09 and its top two bits are set (observed: c108,
    c109, c308, c509, d108, e108)
  * offset decodes inside this ocean (main, or overlay range 0xC0000000|x)
  * size decodes to 2 .. 64 MiB and fits
  * the target starts with 0x00 or 0x80, and (if larger than 2 bytes) a version byte 1..0x1f

Usage: crawl.py ARCHIVE OUT.tsv [--main MAIN_ARCHIVE]
  For an overlay (.ruo1/.drcruo1) pass --main so main-ocean references validate.
Output columns: offset (raw units), size, parent offset, via (tree|ref|cref),
first 8 bytes of the object.
"""
import struct, sys, collections, time
from rio import Ocean, read_root, decode_offset, decode_size
from rugp_crypt import decrypt

OVL = 0xC0000000
IMG_SIG = bytes.fromhex('00 04 45 00 00 00')


class Space:
    def __init__(self, path, main=None):
        self.ovl = None
        self.override = {}
        if main:
            self.main = Ocean(main); self.ovl = Ocean(path)
            from ovltable import read_table
            ents, _, _ = read_table(path)
            # main offset -> (overlay unit offset, size); applied like the engine does
            self.override = {x: (o, s) for x, o, s in ents}
        else:
            self.main = Ocean(path)

    def locate(self, off, size):
        """raw offset -> (ocean, byte pos) or None"""
        if off & OVL == OVL:
            if not self.ovl: return None
            pos = (off & 0x3FFFFFFF) * 2; oc = self.ovl
        elif off >> 31:
            return None                     # 0x80000000-0xBFFFFFFF: not a valid reference
        else:
            pos = off * 2; oc = self.main
        if pos + size > oc.size: return None
        return oc, pos

    def read(self, off, size):
        if off in self.override:
            o, s = self.override[off]
            return self.ovl.read(o * 2, min(size, s))
        loc = self.locate(off, size)
        return loc[0].read(loc[1], size) if loc else None


def find_crypted(d):
    """Crypted buffer header: u32 ~size^0xC92E568B, u32 (size*8)^0xC92E568F.
    For sizes < 16 MiB byte 3 of both words is fixed (0x36 and 0xC9)."""
    out = []
    p = 0                                   # next candidate position of byte 3 of the header
    n = len(d)
    while True:
        i = d.find(b'\x36', max(p, 3))
        if i < 0 or i + 5 > n: break
        q = i - 3
        if d[q + 7] == 0xC9:
            w1, w2 = struct.unpack_from('<II', d, q)
            s1 = (~(w1 ^ 0xC92E568B)) & 0xFFFFFFFF
            s2 = ((w2 ^ 0xC92E568F) & 0xFFFFFFFF) // 8
            if 0 < s2 and s1 == s2 and q + 8 + s2 + ((s2 + 31) // 32) * 2 <= n:
                try:
                    dec, _, used = decrypt(d, 0x7E6B8CE2, q)
                    out.append((q, dec)); p = q + used + 3; continue
                except ValueError:
                    pass
        p = i + 1
    return out


def scan_refs(d, sp, chunk=1 << 24):
    """Vectorised candidate search (numpy), then exact checks in Python."""
    import numpy as np
    refs = []
    n = len(d)
    main_units = sp.main.size // 2
    ovl_units = sp.ovl.size // 2 if sp.ovl else 0
    for start in range(0, max(n - 10, 0), chunk):
        end = min(start + chunk + 10, n)
        a = np.frombuffer(d, dtype=np.uint8, count=end - start, offset=start).astype(np.uint32)
        m = len(a) - 10
        if m <= 0: break
        lo = a[:m]
        hi = a[1:m+1]
        mask = ((lo & 0xFE) == 0x08) & ((hi & 0xC0) == 0xC0)
        x = a[2:m+2] | (a[3:m+3] << 8) | (a[4:m+4] << 16) | (a[5:m+5] << 24)
        y = a[6:m+6] | (a[7:m+7] << 8) | (a[8:m+8] << 16) | (a[9:m+9] << 24)
        off = (x - np.uint32(0xA2FB6AD1)).astype(np.uint32)
        aa = (y - np.uint32(0xE7B5D9F8)).astype(np.uint32)
        c = aa >> 13
        aa = (aa - (c & 0xFFF)).astype(np.uint32)
        sz = ((aa << 19) | c).astype(np.uint32)
        ok = mask & (sz >= 2) & (sz <= (64 << 20))
        inmain = (off < main_units)
        inovl = ((off & 0xC0000000) == 0xC0000000) & ((off & 0x3FFFFFFF) < ovl_units)
        ok &= inmain | inovl
        for p in np.nonzero(ok)[0].tolist():
            roff = int(off[p]); rsize = int(sz[p])
            head = sp.read(roff, min(rsize, 2))
            if head is None or head[0] not in (0x00, 0x80, 0x08, 0x48):
                # 0x80: flagged objects (CRmt...); 0x08/0x48: COptimizedObs sound data
                # (oor page header, no object prefix): PC voices 08 0d 17.., Vita 08 0e.. / 48 00..
                continue
            if head[0] in (0x00, 0x80) and rsize > 2 and not (1 <= head[1] < 0x20) and \
                    not (head[1] == 0 and rsize <= 64):
                # schema 0 is valid for tiny objects (e.g. 3/6-byte menu/label items, '00 00 ..')
                continue
            refs.append((start + p, int(lo[p]) | (int(a[p + 1]) << 8), roff, rsize))
    return refs


def crawl(sp, roots, log=sys.stderr):
    seen = {}
    q = collections.deque()
    for off, size in roots:
        if off not in seen:
            seen[off] = (size, None, 'tree'); q.append(off)
    n = 0
    while q:
        off = q.popleft(); size = seen[off][0]
        n += 1
        if n % 500 == 0:
            print(f'  visited {n}, known {len(seen)}, queue {len(q)}', file=log, flush=True)
        if off in sp.override:
            size = sp.override[off][1]
        if size <= 2: continue
        d = sp.read(off, size)
        if d is None: continue
        if d.startswith(IMG_SIG):
            continue                      # image pixel data: leaf
        if d[:1] in (b'\x08', b'\x48'):
            continue                      # sound (oor) data: leaf
        t0 = time.time()
        bufs = [('ref', d)] + [('cref', dec) for _, dec in find_crypted(d)]
        nref = 0
        for via, buf in bufs:
            for p, f, roff, rsize in scan_refs(buf, sp):
                nref += 1
                if roff not in seen:
                    seen[roff] = (rsize, off, via); q.append(roff)
        dt = time.time() - t0
        if dt > 2:
            print(f'  slow object {off:#x} size {size:#x} head {d[:8].hex()} crypted {len(bufs)-1} refs {nref} {dt:.1f}s', file=log)
    return seen


def main():
    path, out = sys.argv[1], sys.argv[2]
    main_path = sys.argv[sys.argv.index('--main') + 1] if '--main' in sys.argv else None
    sp = Space(path, main_path)
    r = read_root(sp.ovl or sp.main)
    roots = [(it.offset, it.size) for it in r['items']]
    seen = crawl(sp, roots)
    with open(out, 'w') as o:
        o.write('offset\tsize\tparent\tvia\thead\n')
        for off, (size, parent, via) in sorted(seen.items()):
            h = sp.read(off, min(size, 8))
            o.write(f'{off:#x}\t{size:#x}\t{parent:#x}\t{via}\t{h.hex() if h else ""}\n' if parent is not None
                    else f'{off:#x}\t{size:#x}\t\t{via}\t{h.hex() if h else ""}\n')
    print(f'{len(seen)} objects', file=sys.stderr)

if __name__ == '__main__':
    main()
