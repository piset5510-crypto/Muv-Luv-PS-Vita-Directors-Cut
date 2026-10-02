#!/usr/bin/env python3
"""Map CRsa script objects between two oceans (e.g. PC stock -> Vita).

Each script is decrypted and every object reference (flag u16 + enc offset +
enc size, as found by crawl.scan_refs) has its 8 offset/size bytes zeroed, so
scripts that differ only in where their targets live compare equal.

Matching: exact masked-hash first, then best Jaccard similarity of 8-byte shingles.

Usage: scriptmap.py OUT.tsv
Paths are fixed to this project's inputs (see bottom).
"""
import csv, hashlib, sys
from crawl import Space, find_crypted, scan_refs

CRSA = '00056e'


def scripts(sp, crawl_tsv):
    out = {}
    for r in csv.DictReader(open(crawl_tsv), delimiter='\t'):
        if not r['head'].startswith(CRSA):
            continue
        off = int(r['offset'], 16); size = int(r['size'], 16)
        if off in sp.override:
            size = sp.override[off][1]
        d = sp.read(off, size)
        bufs = [dec for _, dec in find_crypted(d)]
        if not bufs:
            continue
        masked = []
        refs = []
        for b in bufs:
            m = bytearray(b)
            for p, f, roff, rsize in scan_refs(b, sp):
                m[p + 2:p + 10] = b'\0' * 8
                refs.append((p, roff, rsize))
            masked.append(bytes(m))
        mb = b''.join(masked)
        out[off] = dict(masked=mb, hash=hashlib.sha1(mb).hexdigest(), refs=refs, size=size)
    return out


def shingles(m, k=8):
    return {hash(m[i:i + k]) for i in range(0, max(len(m) - k + 1, 1))}


def match(a, b, log=sys.stderr):
    """Exact masked-hash match first, then best Jaccard similarity of 8-byte shingles."""
    byhash = {}
    for off, s in b.items():
        byhash.setdefault(s['hash'], []).append(off)
    res = {}
    rest = []
    for off, s in a.items():
        hits = byhash.get(s['hash'])
        if hits and len(hits) == 1:
            res[off] = (hits[0], 1.0, 'exact')
        else:
            rest.append(off)
    sb = {o: shingles(v['masked']) for o, v in b.items()}
    for i, off in enumerate(rest):
        sa = shingles(a[off]['masked'])
        best = (None, 0.0)
        for o, so in sb.items():
            j = len(sa & so) / max(len(sa | so), 1)
            if j > best[1]:
                best = (o, j)
        res[off] = (best[0], best[1], 'fuzzy')
    return res


if __name__ == '__main__':
    out = sys.argv[1]
    pc = Space('input/pc/muvluv16.rio.ruo1', 'input/pc/muvluv16.rio')
    vi = Space('input/vita/muvluv17.rio')
    a = scripts(pc, 'out/crawl_ruo1.tsv')
    b = scripts(vi, 'out/crawl_vita.tsv')
    print(f'pc scripts {len(a)}, vita scripts {len(b)}', file=sys.stderr)
    res = match(a, b)
    with open(out, 'w') as o:
        o.write('pc_offset\tvita_offset\tscore\tkind\tpc_len\tvita_len\n')
        for off, (v, r, k) in sorted(res.items()):
            o.write(f'{off:#x}\t{v:#x}\t{r:.3f}\t{k}\t{len(a[off]["masked"])}\t{len(b[v]["masked"]) if v is not None else 0}\n'
                    if v is not None else f'{off:#x}\t\t0\tnone\t{len(a[off]["masked"])}\t0\n')
