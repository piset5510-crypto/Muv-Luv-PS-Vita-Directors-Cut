#!/usr/bin/env python3
"""Build a PC-main -> Vita object map by aligning reference sequences.

For every stock PC script S (effective PC graph, i.e. main + ruo1 overrides)
and its matched Vita script V (out/scriptmap_pc_vita.tsv), the ordered lists of
object references are aligned with an LCS over a type token (first bytes of
the target object, size bucket). Aligned pairs vote PC offset -> Vita offset.
Votes are accumulated over all scripts; the majority target wins.

Output: out/objmap.tsv  (pc_offset, vita_offset, votes, total_votes, pc_head, vita_head)
"""
import csv, collections, sys
from crawl import Space, find_crypted, scan_refs
from bdiff import opcodes


def ref_seq(sp, body):
    seq = []
    for _, dec in find_crypted(body):
        for p, f, off, size in scan_refs(dec, sp):
            head = sp.read(off, min(size, 6)) or b''
            seq.append((off, size, head))
    return seq


def token(off, size, head):
    # target class signature only: Vita assets are re-encoded/downscaled, so
    # sizes differ between PC and Vita (a size bucket broke CRmt sprite matching)
    if head[:1] in (b'\x08', b'\x48'):
        return b'AUD'          # sound (oor) objects: PC and Vita encodings differ
    if head[:2] == b'\x00\x05' and head[2:3] != b'\x6e':
        return b'VID'          # CPmVideoRef: 3rd byte is data (varies), PC/Vita payloads differ
    return head[:3]


def align(a, b):
    """LCS alignment of two token lists (via byte-encoded diff)."""
    ta = [token(*x) for x in a]; tb = [token(*x) for x in b]
    vocab = {}
    def enc(ts):
        out = bytearray()
        for t in ts:
            i = vocab.setdefault(t, len(vocab))
            out += i.to_bytes(3, 'big')
        return bytes(out)
    ea, eb = enc(ta), enc(tb)
    pairs = []
    for tag, i1, i2, j1, j2 in opcodes(ea, eb):
        if tag == 'equal' and i1 % 3 == 0 and j1 % 3 == 0:
            for k in range((i2 - i1) // 3):
                pairs.append((a[i1 // 3 + k], b[j1 // 3 + k]))
        elif tag == 'replace' and (i2 - i1) == (j2 - j1) and i1 % 3 == 0:
            # same count, different token (e.g. size bucket changed): pair if heads match
            for k in range((i2 - i1) // 3):
                x, y = a[i1 // 3 + k], b[j1 // 3 + k]
                if x[2][:3] == y[2][:3]:
                    pairs.append((x, y))
    return pairs


def main():
    pc = Space('input/pc/muvluv16.rio.ruo1', 'input/pc/muvluv16.rio')
    vi = Space('input/vita/muvluv17.rio')
    vsz = {int(r['offset'], 16): int(r['size'], 16) for r in csv.DictReader(open('out/crawl_vita.tsv'), delimiter='\t')}
    psz = {int(r['offset'], 16): int(r['size'], 16) for r in csv.DictReader(open('out/crawl_ruo1.tsv'), delimiter='\t')}
    votes = collections.defaultdict(collections.Counter)
    heads = {}
    audio_mismatch = []
    rows = list(csv.DictReader(open('out/scriptmap_pc_vita.tsv'), delimiter='\t'))
    for n, r in enumerate(rows):
        if not r['vita_offset'] or float(r['score']) < 0.2:
            continue
        x = int(r['pc_offset'], 16); v = int(r['vita_offset'], 16)
        sz = pc.override[x][1] if x in pc.override else psz[x]
        S = ref_seq(pc, pc.read(x, sz)); V = ref_seq(vi, vi.read(v, vsz[v]))
        votes[x][v] += 5          # the script pair itself
        # sounds are aligned on their own: the Vita voices more lines than the PC,
        # and interleaving them breaks the alignment of everything else
        isa = lambda x: x[2][:1] in (b'\x08', b'\x48')
        pairs = align([x for x in S if not isa(x)], [x for x in V if not isa(x)])
        SA = [x for x in S if isa(x)]; VA = [x for x in V if isa(x)]
        if len(SA) == len(VA):
            pairs += list(zip(SA, VA))      # same voiced lines in the same order
        else:
            audio_mismatch.append((x, v, len(SA), len(VA)))
        for (po, ps, ph), (vo, vs_, vh) in pairs:
            votes[po][vo] += 1
            heads[po] = ph; heads.setdefault(('v', vo), vh)
        if n % 20 == 0:
            print(f'  {n}/{len(rows)}', file=sys.stderr, flush=True)
    with open('out/objmap.tsv', 'w') as f:
        f.write('pc_offset\tvita_offset\tvotes\ttotal\tpc_head\tvita_head\n')
        for po, c in sorted(votes.items()):
            vo, k = c.most_common(1)[0]
            f.write(f'{po:#x}\t{vo:#x}\t{k}\t{sum(c.values())}\t{heads.get(po, b"").hex()}\t{heads.get(("v", vo), b"").hex()}\n')
    print(f'{len(votes)} PC objects mapped', file=sys.stderr)
    print(f'{len(audio_mismatch)} script pairs with different sound counts (audio left unmapped):', file=sys.stderr)
    for m in audio_mismatch:
        print('   %#x %#x pc=%d vita=%d' % m, file=sys.stderr)


if __name__ == '__main__':
    main()
