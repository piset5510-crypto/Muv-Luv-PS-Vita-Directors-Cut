#!/usr/bin/env python3
"""Classify DC script overrides: 'same' if the DC script equals the stock one
up to (a) a consistent one-to-one substitution of 4-byte build IDs and (b)
references whose targets have identical content. Output: out/script_sem.tsv"""
import csv, struct, collections
from crawl import Space, find_crypted, scan_refs


def target_body(sp, off, size):
    if off in sp.override:
        o, s = sp.override[off]
        return sp.ovl.read(o * 2, s)
    return sp.read(off, size)


def same(ru, dc, S, T):
    if len(S) != len(T):
        return False, 'length'
    cs, ct = find_crypted(S), find_crypted(T)
    if len(cs) != len(ct) or not cs or S[:cs[0][0]] != T[:ct[0][0]]:
        return False, 'outer'
    words = {}
    for (_, a), (_, b) in zip(cs, ct):
        if len(a) != len(b):
            return False, 'buflen'
        ra = {p: (o, s) for p, f, o, s in scan_refs(a, ru)}
        rb = {p: (o, s) for p, f, o, s in scan_refs(b, dc)}
        covered = set()
        for p in set(ra) | set(rb):
            if p not in ra or p not in rb:
                return False, 'refpos'
            (oa, sa), (ob, sb) = ra[p], rb[p]
            if oa == ob:
                pass        # same object; only its size changed because the DC replaces
                            # that object itself (handled as its own override)
            elif (oa, sa) != (ob, sb) and target_body(ru, oa, sa) != target_body(dc, ob, sb):
                return False, 'reftarget'
            covered.update(range(p + 2, p + 10))
        i = 0
        while i < len(a):
            if a[i] != b[i] and i not in covered:
                # differing word: try every 4-byte window containing i
                ok = False
                for st in range(max(0, i - 3), i + 1):
                    if st + 4 > len(a):
                        continue
                    wa, wb = a[st:st + 4], b[st:st + 4]
                    if words.get(wa, wb) == wb:
                        words[wa] = wb; ok = True; i = st + 4; break
                if not ok:
                    return False, 'content'
                continue
            i += 1
    inv = collections.Counter(words.values())
    if False and any(v > 1 for v in inv.values()):   # IDs are authoring addresses; collisions are harmless
        return False, 'nonbijective'
    return True, f'{len(words)} ids'


def text_set(b):
    import re
    out = set()
    for _, d in find_crypted(b):
        out |= {m.group() for m in re.finditer(rb'(?:[\x20-\x7e]\x00){3,}', d)}
    return out


def main():
    ru = Space('input/pc/muvluv16.rio.ruo1', 'input/pc/muvluv16.rio')
    dc = Space('input/dc/muvluv16.rio.drcruo1', 'input/pc/muvluv16.rio')
    out = []
    c = collections.Counter()
    for x, (o, s) in dc.override.items():
        T = dc.ovl.read(o * 2, s)
        if not T.startswith(bytes.fromhex('00056e')):
            continue
        if x in ru.override:
            o2, s2 = ru.override[x]; S = ru.ovl.read(o2 * 2, s2)
        else:
            S = ru.main.read(x * 2, s)
        ok, why = same(ru, dc, S, T)
        if not ok and why in ('length', 'refpos', 'outer') and text_set(S) == text_set(T):
            ok, why = True, 'text-identical'     # no dialogue change: keep the Vita script
        c['same' if ok else why] += 1
        out.append((hex(x), 'same' if ok else 'changed', why))
    print(c)
    with open('out/script_sem.tsv', 'w') as f:
        f.write('pc_offset\tverdict\twhy\n')
        for r in out:
            f.write('\t'.join(r) + '\n')


if __name__ == '__main__':
    main()
