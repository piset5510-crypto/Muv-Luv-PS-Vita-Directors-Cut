#!/usr/bin/env python3
"""Nearest-neighbour thumbnail matching (numpy). Usage: nnmatch.py PC_THUMBS.json OUT.tsv"""
import json, sys
import numpy as np

def match(pc_json, out_tsv, vita_json='out/thumbs_vita.json'):
    pt = json.load(open(pc_json)); vt = json.load(open(vita_json))
    vk = [k for k, v in vt.items() if 't' in v]
    V = np.array([vt[k]['t'] for k in vk], dtype=np.float32)
    with open(out_tsv, 'w') as f:
        f.write('pc_offset\tvita_match\tdist\tsecond\tpc_w\tpc_h\tvita_w\tvita_h\n')
        for k, t in pt.items():
            if 't' not in t:
                continue
            d = np.abs(V - np.array(t['t'], dtype=np.float32)).mean(axis=1)
            i = np.argsort(d)[:2]
            v = vk[i[0]]
            f.write(f"{k}\t{v}\t{d[i[0]]:.2f}\t{d[i[1]]:.2f}\t{t['w']}\t{t['h']}\t{vt[v]['w']}\t{vt[v]['h']}\n")

if __name__ == '__main__':
    match(sys.argv[1], sys.argv[2])
