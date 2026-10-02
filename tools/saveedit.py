#!/usr/bin/env python3
"""Make old (stock Vita) save slots usable with the Director's Cut port.

Save file VMRnnnnn.UUC (verified): magic u32 0x6CB0FE53 | rUGP crypted buffer
(key 0x0732CE9A) holding the serialized game state | 2 bytes | a second crypted
buffer (project info) | 2 bytes. The state references the running day script
like any object reference, followed by a position record
  <state u32> 02 00 01000000 01000000 36 00 4X 00 00000000 01 4X 00 <pos u32> 01 4X 00 <next u32>
where pos/next are offsets into the compiled script (a fresh day starts low,
e.g. 2079 for DC 11/17) and state is 0xFFFFFFFF in saves made at a day start.

The port moves DC scripts that outgrew their Vita slot; the old slot keeps the
stock script, so an old save would resume the stock day. This tool repoints
such references to the port's copy (out/port_plan.tsv + out/port_final.json)
and, with --restart, resets the position so the day script runs from its top.

Usage: saveedit.py SRC_SLOT DST_SLOT [--restart] [--savedir DIR]
"""
import argparse, csv, json, os, re, struct, sys
from rugp_crypt import decrypt, encrypt
from crawl import Space, scan_refs
from patchocean import ref_bytes

KEY = 0x0732CE9A
# The script reference is followed by a reference to the CObjectOcean (project tree
# idx 1344-1346) that holds it. Objects the port appends live in the last one
# (0x5237724, seen in saves made inside transplanted scripts); stock Extra scripts
# use 0x237C4 and Unlimited 0x226C0.
APPENDED_OCEAN = 0x5237724
SAVEDIR = os.path.expanduser('~/Library/Application Support/Vita3K/Vita3K/fs/ux0/user/00/savedata/PCSE01259/AGESUUC')
VITA = 'input/vita/muvluv17.rio'
POS = re.compile(rb'(....)\x02\x00\x01\x00\x00\x00\x01\x00\x00\x00\x36\x00([\x40-\x4f])\x00\x00\x00\x00\x00'
                 rb'\x01\2\x00(....)\x01\2\x00(....)', re.S)


def oceans():
    """offsets of the CObjectOcean nodes of the Vita project tree"""
    return {int(r['offset'], 16) for r in csv.DictReader(open('out/tree_vita.tsv'), delimiter='\t')
            if r['class'] == 'CObjectOcean'}


def moved_objects():
    final = json.load(open('out/port_final.json'))
    out = {}
    for r in csv.DictReader(open('out/port_plan.tsv'), delimiter='\t'):
        if r['action'] != 'replace' or not r['vita']:
            continue
        v = int(r['vita'], 16)
        f = final.get(f"{r['kind']}:{r['off']}")
        if f and f[0] != v:
            out[v] = tuple(f)
    return out


def dc_by_size():
    """size -> current location of every object the port wrote, for sizes that are
    unique (saves made on an earlier test build reference appended objects that
    have since moved)."""
    final = json.load(open('out/port_final.json'))
    out = {}
    for r in csv.DictReader(open('out/port_plan.tsv'), delimiter='\t'):
        if r['action'] in ('new', 'replace'):
            f = final.get(f"{r['kind']}:{r['off']}")
            if f:
                out.setdefault(f[1], []).append(tuple(f))
    return {k: v[0] for k, v in out.items() if len(v) == 1}


def first_ids(off, size):
    """ids of the first two instructions of the transplanted script now at `off`
    (read from the DC source; ids are unchanged by the transplant)."""
    from crawl import find_crypted
    from rsaconv import instructions
    final = json.load(open('out/port_final.json'))
    key = next(k for k, v in final.items() if v[0] == off)
    x = int(key.split(':')[1], 16)
    dc = Space('input/dc/muvluv16.rio.drcruo1', 'input/pc/muvluv16.rio')
    d = [d for _, d in find_crypted(dc.read(x, dc.override[x][1] if x in dc.override else size))][0]
    ins = instructions(d)
    return ins[0][3] & 0xFFFFF, ins[1][3] & 0xFFFFF


def edit(src, dst, restart, pos=None, state=None, fix_moved=False):
    d = open(src, 'rb').read()
    plain, size1, used = decrypt(d, KEY, 4)
    p = bytearray(plain)
    moves = moved_objects()
    vi = Space(VITA)
    changed = []
    bysize = dc_by_size() if fix_moved else {}
    import re as _re
    if fix_moved:
        # refs to appended objects of an older build: match DC scripts by size
        K = 0xA2FB6AD1
        from rio import decode_size
        for m in _re.finditer(rb'[\x08\x09][\xc0-\xc3]', plain):
            q = m.start()
            off = (struct.unpack_from('<I', plain, q + 2)[0] - K) & 0xFFFFFFFF
            try:
                size = decode_size(struct.unpack_from('<I', plain, q + 6)[0])
            except Exception:
                continue
            if size in bysize and bysize[size][0] != off and off > 0x40000000:
                moves[off] = bysize[size]
    refs = list(scan_refs(plain, vi))
    if fix_moved:
        for q in [k for k in moves if k > 0x40000000]:
            for m in _re.finditer(_re.escape(ref_bytes(q, moves[q][1])[:4]), plain):
                refs.append((m.start() - 2, 0, q, moves[q][1]))
    for pos_r, flag, off, size in refs:
        if off in moves:
            noff, nsize = moves[off]
            p[pos_r + 2:pos_r + 10] = ref_bytes(noff, nsize)
            changed.append((pos_r, off, noff))
            q = pos_r + 10 + 2                          # '04 80' then the ocean reference
            if p[q] in (8, 9) and p[q + 1] & 0xC0 == 0xC0:
                from rio import decode_offset
                old_oc = (struct.unpack_from('<I', p, q + 2)[0] - 0xA2FB6AD1) & 0xFFFFFFFF
                if old_oc in oceans():
                    p[q + 2:q + 10] = ref_bytes(APPENDED_OCEAN, 2)
                    print(f'  ocean ref @{q}: {old_oc:#x} -> {APPENDED_OCEAN:#x}')
            if restart or pos is not None or state is not None:
                m = POS.search(bytes(p), pos_r + 10, pos_r + 400)
                if not m:
                    raise SystemExit(f'no position record after script ref at {pos_r}')
                cur = pos if pos is not None else (first_ids(noff, nsize) if restart else
                       (struct.unpack('<I', m.group(3))[0], struct.unpack('<I', m.group(4))[0]))
                st = state if state is not None else 0
                print(f'  position {struct.unpack("<I", m.group(3))[0]}/{struct.unpack("<I", m.group(4))[0]}'
                      f' state {m.group(1).hex()} -> {cur[0]}/{cur[1]} state {st:#x}')
                p[m.start(1):m.end(1)] = struct.pack('<I', st & 0xFFFFFFFF)
                p[m.start(3):m.end(3)] = struct.pack('<I', cur[0])
                p[m.start(4):m.end(4)] = struct.pack('<I', cur[1])
    for pos, a, b in changed:
        print(f'  ref @{pos}: {a:#x} -> {b:#x}')
    if not changed:
        print('  nothing to repoint (save is not inside a moved script)')
    enc = encrypt(bytes(p), KEY, size1)
    assert len(enc) == used
    enc = d[4:12] + enc[8:]                 # keep the game's own header words
    out = d[:4] + enc + d[4 + used:]
    assert len(out) == len(d)
    open(dst, 'wb').write(out)
    chk, _, _ = decrypt(out, KEY, 4)          # round trip
    assert chk == bytes(p)
    print(f'wrote {dst}')


def retarget(src, dst, script, cur, nxt, state=0):
    """Resume an old save inside another stock Vita script (e.g. at the jump into a
    restored day), keeping its CObjectOcean reference."""
    d = open(src, 'rb').read()
    plain, size1, used = decrypt(d, KEY, 4)
    p = bytearray(plain)
    vi = Space(VITA)
    import csv as _csv
    vsz = {int(r['offset'], 16): int(r['size'], 16) for r in _csv.DictReader(open('out/crawl_vita.tsv'), delimiter='\t')}
    for pos_r, flag, off, size in scan_refs(plain, vi):
        if (vi.read(off, 3) or b'').hex() == '00056e' and size > 0x4000 and off != 0x5A1DC3F:
            m = POS.search(bytes(p), pos_r + 10, pos_r + 400)
            if not m:
                continue
            p[pos_r + 2:pos_r + 10] = ref_bytes(script, vsz[script])
            p[m.start(1):m.end(1)] = struct.pack('<I', state & 0xFFFFFFFF)
            p[m.start(3):m.end(3)] = struct.pack('<I', cur)
            p[m.start(4):m.end(4)] = struct.pack('<I', nxt)
            print(f'  script {off:#x} -> {script:#x}, position -> {cur}/{nxt}, state {state}')
            break
    else:
        raise SystemExit('day script reference not found')
    enc = encrypt(bytes(p), KEY, size1)
    out = d[:4] + d[4:12] + enc[8:] + d[4 + used:]
    assert len(out) == len(d)
    open(dst, 'wb').write(out)
    assert decrypt(out, KEY, 4)[0] == bytes(p)
    print(f'wrote {dst}')


def main():
    a = argparse.ArgumentParser()
    a.add_argument('src', type=int); a.add_argument('dst', type=int)
    a.add_argument('--restart', action='store_true', help='resume at the first instruction of the day script')
    a.add_argument('--pos', type=int, nargs=2, help='resume at instruction ids CUR NEXT')
    a.add_argument('--state', type=lambda v: int(v, 0))
    a.add_argument('--fix-moved', action='store_true', help='repoint DC scripts moved since an older test build')
    a.add_argument('--savedir', default=SAVEDIR)
    a.add_argument('--retarget', type=lambda v: int(v, 0), help='stock script offset to resume in (with --pos)')
    o = a.parse_args()
    src = os.path.join(o.savedir, 'VMR%05d.UUC' % o.src)
    dst = os.path.join(o.savedir, 'VMR%05d.UUC' % o.dst)
    if os.path.exists(dst) and o.dst != o.src:
        raise SystemExit(f'{dst} exists; pick an empty slot')
    if o.retarget:
        return retarget(src, dst, o.retarget, o.pos[0], o.pos[1], o.state or 0)
    edit(src, dst, o.restart, tuple(o.pos) if o.pos else None, o.state, o.fix_moved)


if __name__ == '__main__':
    main()
