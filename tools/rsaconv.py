#!/usr/bin/env python3
"""Convert a PC CRsa script body (decrypted) to the Vita layout.

Body: 24-byte header (.. version:u32 @8, compiled_size:u32 @12, count:u32 @16, ..)
then `count` instructions, each
  tag (u16 0x80nn, or 0xFFFF schema:u16 len:u8 name[len] for a new class)
  compiled_offset:u32  id:u32 (low 20 bits = running instruction number)  payload...
One instruction class (scrambled name 6a da 31 7d ff; payload starts u32 1,
u16 record version) is version 2 on the PC and 3 on the Vita, with 12 extra
zero bytes at the end of the record. Its compiled (in-memory) size grows by 12,
so every later compiled offset shifts by 12 per such record.

Usage: rsaconv.py check     (convert text-identical PC scripts, diff vs Vita)
"""
import struct, sys

GROW = 12


def instructions(dec):
    """[(pos, header_len, compiled_off, id)] for every instruction, in order.
    Headers are found as the nearest valid tag whose compiled offset continues the
    strictly increasing sequence (first instruction at offset 0x20)."""
    count = struct.unpack_from('<I', dec, 16)[0]
    out = []; pos = 24; n = len(dec); prev = 0
    for k in range(count):
        q = pos
        while True:
            if q >= n - 10:
                return out          # remaining objects are not stream instructions (trailer)
            t = dec[q] | dec[q + 1] << 8
            if t == 0xFFFF:
                hl = 5 + dec[q + 4]
            elif t & 0x8000 and t != 0x8000:
                hl = 2
            else:
                q += 1; continue
            if q + hl + 8 <= n:
                off, ident = struct.unpack_from('<II', dec, q + hl)
                if (prev < off <= prev + 0x800 and (k or 0x10 <= off <= 0x40) and off % 4 == 0) or \
                        (off == 0xFFFFFFFF and k and t == 0xFFFF or off == 0xFFFFFFFF and k and hl == 2 and ident & 0xFFF00000 == 0):
                    break
            q += 1
        out.append((q, hl, off, ident))
        if off != 0xFFFFFFFF:
            prev = off
        pos = q + hl + 8
    return out


def is_grow(dec, q, hl):
    """Growing class: id flags 0x60, payload u32 1 then record version byte 2."""
    p = q + hl + 8
    ident = struct.unpack_from('<I', dec, q + hl + 4)[0]
    return ident >> 24 == 0x60 and dec[p:p + 4] == b'\x01\x00\x00\x00' and dec[p + 4] == 2


def convert(dec):
    """PC body -> (Vita body, {pc_compiled_off: vita_compiled_off})."""
    ins = instructions(dec)
    out = bytearray(dec[:24])
    omap = {}
    shift = 0
    for i, (q, hl, off, ident) in enumerate(ins):
        end = ins[i + 1][0] if i + 1 < len(ins) else None
        rec = bytearray(dec[q:end] if end is not None else dec[q:])
        tail = b''
        if off != 0xFFFFFFFF:
            omap[off] = off + shift
            struct.pack_into('<I', rec, hl, off + shift)
        if is_grow(dec, q, hl):
            rec[hl + 12] = 3                     # record version 2 -> 3
            if end is None:
                raise ValueError('growing record at the end: unknown boundary')
            rec += bytes(GROW)
            shift += GROW
        out += rec
    struct.pack_into('<I', out, 12, struct.unpack_from('<I', dec, 12)[0] + shift)
    return bytes(out), omap


def check():
    import csv
    from crawl import Space, find_crypted, scan_refs
    from bdiff import opcodes
    pc = Space('input/pc/muvluv16.rio.ruo1', 'input/pc/muvluv16.rio')
    vi = Space('input/vita/muvluv17.rio')
    vsz = {int(r['offset'], 16): int(r['size'], 16) for r in csv.DictReader(open('out/crawl_vita.tsv'), delimiter='\t')}
    psz = {int(r['offset'], 16): int(r['size'], 16) for r in csv.DictReader(open('out/crawl_ruo1.tsv'), delimiter='\t')}
    sm = {int(r['pc_offset'], 16): int(r['vita_offset'], 16) for r in csv.DictReader(open('out/scriptmap_pc_vita.tsv'), delimiter='\t') if r['vita_offset']}
    pairs = [(0x4dee8caf, 0x309cc8f1)] + [(int(a, 16), sm[int(a, 16)]) for a in sys.argv[2:]]

    def raw(sp, x, s):
        return [d for _, d in find_crypted(sp.read(x, s))][0]

    def mask(d, sp):
        m = bytearray(d)
        for p, f, o, sz in scan_refs(d, sp):
            m[p + 2:p + 10] = b'\0' * 8
        return bytes(m)
    for x, v in pairs:
        A = raw(pc, x, pc.override[x][1] if x in pc.override else psz[x])
        C, omap = convert(A)
        C = mask(C, pc); A = mask(A, pc)
        B = mask(raw(vi, v, vsz[v]), vi)
        ops = [o for o in opcodes(C, B) if o[0] != 'equal']
        print(f'{x:#x} -> {v:#x}: pc {len(A)} conv {len(C)} vita {len(B)}; {len(ops)} diff hunks')
        for tag, i1, i2, j1, j2 in ops[:12]:
            print('  ', tag, i1, i2, j1, j2, 'C', C[i1:i2][:12].hex(' '), '| V', B[j1:j2][:12].hex(' '),
                  '| ctx', C[max(0, i1 - 10):i1].hex(' '))


if __name__ == '__main__':
    if sys.argv[1:2] == ['check']:
        check()
