#!/usr/bin/env python3
"""Uncensor other Vita copies (e.g. CG gallery versions) of DC-overridden CGs.

The Vita often holds a second copy of a CG with different framing (gallery).
For each DC image override X (uncensored body U) we look for Vita images whose
thumbnail is close to X's *stock* (censored) content but which are not the
scene slot, locate that copy inside U by multi-scale template matching, and
render U into the copy's framing at the copy's size.

Output: out/reframe.tsv (+ cached bodies in out/port_cache/reframe_<vita>.bin)
"""
import csv, json, os
import numpy as np
import cv2
from PIL import Image
from rio import Ocean
from r6ti import decode, parse_header
from ovltable import read_table

MIN_CORR = 0.90


def rgba(oc, off, size):
    H, px, _ = decode(oc.read(off * 2, size))
    return np.array(Image.frombytes('RGBA', (H['w'], H['h']), px).convert('RGB'))


def locate(U, V):
    """Find V inside U. Returns (corr, x0, y0, x1, y1) in U pixel coords."""
    ug = cv2.cvtColor(U, cv2.COLOR_RGB2GRAY).astype(np.float32)
    vg = cv2.cvtColor(V, cv2.COLOR_RGB2GRAY).astype(np.float32)
    k = 240.0 / max(U.shape[1], U.shape[0])          # work at ~240px for U
    us = cv2.resize(ug, (max(1, int(U.shape[1] * k)), max(1, int(U.shape[0] * k))), interpolation=cv2.INTER_AREA)
    best = (-1, None)
    for frac in np.arange(0.30, 1.001, 0.01):          # V width as a fraction of U width
        tw = int(us.shape[1] * frac)
        th = int(round(tw * V.shape[0] / V.shape[1]))
        if tw < 16 or th < 16 or th > us.shape[0]:
            continue
        t = cv2.resize(vg, (tw, th), interpolation=cv2.INTER_AREA)
        r = cv2.matchTemplate(us, t, cv2.TM_CCOEFF_NORMED)
        _, mx, _, loc = cv2.minMaxLoc(r)
        if mx > best[0]:
            best = (mx, (loc[0], loc[1], tw, th))
    corr, (x, y, tw, th) = best
    return corr, x / k, y / k, (x + tw) / k, (y + th) / k


def main():
    from port import encode_for
    dc = Ocean('input/dc/muvluv16.rio.drcruo1'); vi = Ocean('input/vita/muvluv17.rio')
    vsz = {int(r['offset'], 16): int(r['size'], 16) for r in csv.DictReader(open('out/crawl_vita.tsv'), delimiter='\t')}
    D = {x: (o, s) for x, o, s in read_table('input/dc/muvluv16.rio.drcruo1')[0]}
    st = json.load(open('out/thumbs_dcstock_main.json')); st.update(json.load(open('out/thumbs_dcstock_ovl.json')))
    vt = json.load(open('out/thumbs_vita.json')); vk = [k for k, v in vt.items() if 't' in v]
    V = np.array([vt[k]['t'] for k in vk], dtype=np.float32)
    scene = {}
    for f in ('out/dcimg_match_main.tsv', 'out/dcimg_match_ovl.tsv'):
        for r in csv.DictReader(open(f), delimiter='\t'):
            scene[r['pc_offset']] = r['vita_match']
    scene_slots = set(scene.values())
    rows = []
    os.makedirs('out/port_cache', exist_ok=True)
    R = {x: (o, s) for x, o, s in read_table('input/pc/muvluv16.rio.ruo1')[0]}
    ru = Ocean('input/pc/muvluv16.rio.ruo1'); pc = Ocean('input/pc/muvluv16.rio')
    best_for_v = {}                     # vita slot -> (residual, row, body)
    for k, t in st.items():
        if 't' not in t:
            continue
        x = int(k, 16)
        o, s = D[x]
        if dc.read(o * 2, 3).hex() != '000445':
            continue
        # stock (pre-DC) version of the same object
        if x in R:
            if R[x][1] == s and ru.read(R[x][0] * 2, s) == dc.read(o * 2, s):
                continue                # DC keeps the stock overlay image: nothing to uncensor
            S_img = rgba(ru, *R[x])
        else:
            H = parse_header(pc.read(x * 2, 4096))
            S_img = rgba(pc, x, H['data'] + H['datasize'] + 2)
        d = np.abs(V - np.array(t['t'], dtype=np.float32)).mean(axis=1)
        # never touch a slot that is the scene slot of any DC image (variants of a
        # CG series look alike and would otherwise be cross-assigned)
        cands = [vk[i] for i in np.argsort(d)[:8] if d[i] < 12 and vk[i] not in scene_slots]
        if not cands:
            continue
        U = rgba(dc, o, s)
        # U and the stock image may differ in resolution: map the box found in S to U
        sx, sy = U.shape[1] / S_img.shape[1], U.shape[0] / S_img.shape[0]
        for c in cands:
            v = int(c, 16)
            Vimg = rgba(vi, v, vsz[v])
            corr, x0, y0, x1, y1 = locate(S_img, Vimg)
            # residual: stock image rendered into V's frame vs V (256px wide, grey)
            box = (max(0, int(x0)), max(0, int(y0)), min(S_img.shape[1], int(x1)), min(S_img.shape[0], int(y1)))
            x0, y0, x1, y1 = box
            ren = np.array(Image.fromarray(S_img).crop(box).resize((256, max(1, 256 * Vimg.shape[0] // Vimg.shape[1]))).convert('L'), np.float32)
            ref = np.array(Image.fromarray(Vimg).resize((256, ren.shape[0])).convert('L'), np.float32)
            resid = float(np.abs(ren - ref).mean())
            ok = corr >= 0.95 and resid < 8.0
            row = (k, c, f'{corr:.3f}', f'{resid:.2f}', *box, Vimg.shape[1], Vimg.shape[0], int(ok))
            rows.append(row)
            if not ok:
                continue
            if c in best_for_v and best_for_v[c][0] <= resid:
                continue
            ubox = (int(x0 * sx), int(y0 * sy), int(x1 * sx), int(y1 * sy))
            best_for_v[c] = (resid, row, U, ubox)
    for c, (resid, row, U, ubox) in best_for_v.items():
        v = int(c, 16)
        crop = Image.fromarray(U).crop(ubox)
        hv = vi.read(v * 2, vsz[v])
        Hs = parse_header(hv)
        img = crop.resize((Hs['w'], Hs['h']), Image.LANCZOS).convert('RGBA')
        body = encode_for(bytes(hv[:44]), img.tobytes(), Hs['w'], Hs['h'], vsz[v])
        open(f'out/port_cache/reframe_{c}.bin', 'wb').write(body)
    with open('out/reframe.tsv', 'w') as f:
        f.write('dc_x\tvita\tcorr\tresid\tx0\ty0\tx1\ty1\tvw\tvh\tok\n')
        for r in rows:
            f.write('\t'.join(map(str, r)) + '\n')
    with open('out/reframe_chosen.tsv', 'w') as f:
        f.write('vita\tdc_x\tresid\n')
        for c, (resid, row, U, ubox) in best_for_v.items():
            f.write(f'{c}\t{row[0]}\t{resid:.2f}\n')
    print(f'{len(best_for_v)} Vita slots reframed ({len(rows)} candidates checked)')


if __name__ == '__main__':
    main()
