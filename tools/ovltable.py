#!/usr/bin/env python3
"""Parse the override table at the end of an rUGP overlay (.ruo1 / .drcruo1).

Layout (verified on muvluv16.rio.ruo1 / .drcruo1):
    ... [u32 ?] [count x {enc main_offset, enc overlay_offset, enc size}] [u32 count]
Overlay offsets are in 2-byte units into the overlay file itself.

Usage: ovltable.py OVERLAY [OUT.tsv]
"""
import struct, sys
from rio import decode_offset, decode_size

def read_table(path):
    d = open(path, 'rb').read()
    n = struct.unpack_from('<I', d, len(d) - 4)[0]
    start = len(d) - 4 - 12 * n
    ents = []
    for i in range(n):
        a, b, c = struct.unpack_from('<III', d, start + 12 * i)
        ents.append((decode_offset(a), decode_offset(b), decode_size(c)))
    pre = struct.unpack_from('<I', d, start - 4)[0]
    return ents, start, pre

if __name__ == '__main__':
    ents, start, pre = read_table(sys.argv[1])
    print(f'{len(ents)} entries, table at {start:#x}, preceding u32 {pre:#x}', file=sys.stderr)
    out = open(sys.argv[2], 'w') if len(sys.argv) > 2 else sys.stdout
    out.write('main_offset\tovl_offset\tsize\n')
    for x, o, s in ents:
        out.write(f'{x:#x}\t{o:#x}\t{s:#x}\n')
