#!/usr/bin/env python3
"""List objects referenced by DC override scripts that the objmap can't resolve,
and try content matching for images against all Vita image thumbnails.
Writes out/unmapped.tsv and out/thumbs_pc_unmapped.json."""
import csv, json, collections, sys
from crawl import Space, find_crypted, scan_refs
from imgmap import cached, TW, TH

def main():
    dcs = Space('input/dc/muvluv16.rio.drcruo1', 'input/pc/muvluv16.rio')
    M = {int(r['pc_offset'], 16) for r in csv.DictReader(open('out/objmap.tsv'), delimiter='\t')}
    D = {int(r['main_offset'], 16): (int(r['ovl_offset'], 16), int(r['size'], 16)) for r in csv.DictReader(open('out/ovl_drcruo1.tsv'), delimiter='\t')}
    refs = collections.Counter(); sizes = {}
    for x, (o, s) in D.items():
        b = dcs.ovl.read(o * 2, s)
        if not b.startswith(bytes.fromhex('00056e')):
            continue
        for _, dec in find_crypted(b):
            for p, f, off, size in scan_refs(dec, dcs):
                if off & 0xC0000000 != 0xC0000000 and off not in M:
                    refs[off] += 1; sizes[off] = size
    heads = {o: (dcs.read(o, 6) or b'').hex() for o in refs}
    imgs = [(hex(o), o, sizes[o]) for o in refs if heads[o].startswith('000445') and o not in D]
    pt = cached('out/thumbs_pc_unmapped.json', imgs, 'input/pc/muvluv16.rio')
    vt = json.load(open('out/thumbs_vita.json'))
    vk = [k for k, v in vt.items() if 't' in v]
    with open('out/unmapped.tsv', 'w') as f:
        f.write('pc_offset\tsize\trefs\thead\toverridden\tvita_match\tdist\tpc_w\tpc_h\tvita_w\tvita_h\n')
        for o, n in refs.most_common():
            row = [hex(o), hex(sizes[o]), str(n), heads[o], str(int(o in D))]
            t = pt.get(hex(o))
            if t and 't' in t:
                d, k = min((sum(abs(a - b) for a, b in zip(t['t'], vt[k]['t'])) / (TW * TH), k) for k in vk)
                row += [k, f'{d:.2f}', str(t['w']), str(t['h']), str(vt[k]['w']), str(vt[k]['h'])]
            else:
                row += ['', '', '', '', '', '']
            f.write('\t'.join(row) + '\n')

if __name__ == '__main__':
    main()
