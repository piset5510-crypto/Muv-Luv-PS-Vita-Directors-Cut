#!/usr/bin/env python3
"""Match planner 'new' CBg2d (background) objects to Vita CBg2d by inline-image
thumbnail. Output: out/bg2d_match.tsv"""
import csv
import numpy as np
from PIL import Image
from rio import Ocean
from bg2d import inline_images, decode_inline

def thumb(b):
    st, ln = inline_images(b)[0]; H, px, _ = decode_inline(b, st, ln)
    return np.array(Image.frombytes('RGBA', (H['w'], H['h']), px).convert('L').resize((32, 18)), dtype=np.float32).ravel()

if __name__ == '__main__':
    import port
    vi = Ocean('input/vita/muvluv17.rio')
    vth = {}
    for r in csv.DictReader(open('out/crawl_vita.tsv'), delimiter='\t'):
        if r['head'].startswith('000604'):
            o = int(r['offset'], 16)
            try:
                vth[o] = thumb(vi.read(o * 2, int(r['size'], 16)))
            except Exception:
                pass
    keys = list(vth); V = np.stack([vth[k] for k in keys])
    p = port.Porter(); p.plan()
    out = []
    for key, n in p.nodes.items():
        if n['action'] != 'new' or n['head'] != '000604':
            continue
        try:
            t = thumb(p.body_of(key, n['size']))
        except Exception:
            continue
        d = np.abs(V - t).mean(axis=1); i = int(d.argmin())
        out.append((key[0], hex(key[1]), hex(keys[i]), f'{d[i]:.2f}'))
    with open('out/bg2d_match.tsv', 'w') as f:
        f.write('kind\toff\tvita\tdist\n')
        for x in out:
            f.write('\t'.join(x) + '\n')
    print(len(out), 'bg2d matched')
