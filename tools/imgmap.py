#!/usr/bin/env python3
"""Match PC images to Vita images by content (thumbnail distance).

For each image override in the stock PC overlay (ruo1), decode the *censored*
replacement (what the Vita build should contain, downscaled), make a 32x18
grayscale thumbnail, and find the nearest Vita Cr6Ti by mean absolute
difference. Also records the uncensored PC original at the same main offset.

Thumbnails are cached in out/thumbs_*.json so reruns are cheap.

Usage: imgmap.py OUT.tsv
"""
import csv, json, os, sys
from PIL import Image
from rio import Ocean
from r6ti import decode
from ovltable import read_table

TW, TH = 32, 18
IMG = '000445'


def thumb(d):
    H, px, _ = decode(d)
    im = Image.frombytes('RGBA', (H['w'], H['h']), px).convert('L').resize((TW, TH), Image.BILINEAR)
    return list(im.tobytes()), H['w'], H['h']


_OCEANS = {}

def _work(job):
    arc, key, off, size = job
    if arc not in _OCEANS:
        _OCEANS[arc] = Ocean(arc)
    try:
        t, w, h = thumb(_OCEANS[arc].read(off * 2, size))
        return key, dict(t=t, w=w, h=h)
    except Exception as e:
        return key, dict(err=str(e))


def cached(path, items, arc):
    """items: (key, unit offset, size) in archive `arc`; decoded in parallel."""
    from multiprocessing import Pool
    cache = json.load(open(path)) if os.path.exists(path) else {}
    jobs = [(arc, k, o, s) for k, o, s in items if k not in cache]
    with Pool() as pool:
        for i, (k, v) in enumerate(pool.imap_unordered(_work, jobs, chunksize=4)):
            cache[k] = v
            if i % 200 == 0:
                print(f'  {path}: {i}/{len(jobs)}', file=sys.stderr, flush=True)
                json.dump(cache, open(path, 'w'))
    json.dump(cache, open(path, 'w'))
    return cache


def main():
    out = sys.argv[1]
    pc = Ocean('input/pc/muvluv16.rio')
    ru = Ocean('input/pc/muvluv16.rio.ruo1')
    vi = Ocean('input/vita/muvluv17.rio')
    ents, _, _ = read_table('input/pc/muvluv16.rio.ruo1')
    img_ents = [(x, o, s) for x, o, s in ents if ru.read(o * 2, 3).hex() == IMG]
    cens = cached('out/thumbs_pc_censored.json',
                  [(hex(x), o, s) for x, o, s in img_ents], 'input/pc/muvluv16.rio.ruo1')
    vrows = [r for r in csv.DictReader(open('out/crawl_vita.tsv'), delimiter='\t') if r['head'].startswith(IMG)]
    vit = cached('out/thumbs_vita.json',
                 [(r['offset'], int(r['offset'], 16), int(r['size'], 16)) for r in vrows],
                 'input/vita/muvluv17.rio')
    vkeys = [k for k, v in vit.items() if 't' in v]
    with open(out, 'w') as f:
        f.write('pc_main_offset\tpc_censored_ovl\tpc_w\tpc_h\tvita_offset\tvita_w\tvita_h\tdist\tsecond_dist\n')
        for x, o, s in img_ents:
            c = cens[hex(x)]
            if 't' not in c:
                f.write(f'{x:#x}\t{o:#x}\t\t\t\t\t\terr:{c["err"]}\t\n'); continue
            ds = sorted((sum(abs(a - b) for a, b in zip(c['t'], vit[k]['t'])) / (TW * TH), k) for k in vkeys)
            (d1, k1), (d2, _) = ds[0], ds[1]
            f.write(f'{x:#x}\t{o:#x}\t{c["w"]}\t{c["h"]}\t{k1}\t{vit[k1]["w"]}\t{vit[k1]["h"]}\t{d1:.2f}\t{d2:.2f}\n')


if __name__ == '__main__':
    main()
