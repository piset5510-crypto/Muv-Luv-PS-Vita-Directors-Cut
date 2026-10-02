#!/usr/bin/env python3
"""Map PC project-tree items to Vita tree items by aligning the two trees
(depth + class sequence, LCS via bdiff). System objects (CProcessOcean,
CBoxOcean, UI boxes, folders) are mostly reached through the tree, not via
script references, so objmap misses them. Output: out/treemap.tsv"""
import csv
from bdiff import opcodes

def load(f):
    return [(int(r['depth']), r['class'], int(r['offset'], 16)) for r in csv.DictReader(open(f), delimiter='\t')]

if __name__ == '__main__':
    pc = load('out/tree_drcruo1.tsv'); vi = load('out/tree_vita.tsv')
    vocab = {}
    def enc(items):
        out = bytearray()
        for d, c, _ in items:
            out += vocab.setdefault((d, c), len(vocab)).to_bytes(3, 'big')
        return bytes(out)
    pairs = []
    for t, i1, i2, j1, j2 in opcodes(enc(pc), enc(vi)):
        if t == 'equal':
            for k in range((i2 - i1) // 3):
                pairs.append((pc[i1 // 3 + k], vi[j1 // 3 + k]))
    with open('out/treemap.tsv', 'w') as f:
        f.write('pc_offset\tvita_offset\tclass\tdepth\n')
        for (d, c, po), (_, _, vo) in pairs:
            if po & 0xC0000000 != 0xC0000000:   # main-archive items only
                f.write(f'{po:#x}\t{vo:#x}\t{c}\t{d}\n')
    print(len(pairs), 'tree items aligned')
