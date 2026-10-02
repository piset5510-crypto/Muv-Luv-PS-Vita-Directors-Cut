#!/usr/bin/env python3
"""Check every object the port wrote (out/port_final.json) in an installed build:
each crypted buffer must decrypt with all checksums valid (including the final
partial block), and every converted sound must decode.

Usage: verify_build.py DEST_DIR
"""
import csv, json, os, re, struct, sys
from rio import decode_size
from rio import Ocean
from crawl import find_crypted
from rugp_crypt import decrypt


def main():
    dest = sys.argv[1]
    oc = Ocean(os.path.join(dest, 'muvluv17.rio'))
    final = json.load(open('out/port_final.json'))
    plan = {f"{r['kind']}:{r['off']}": r for r in csv.DictReader(open('out/port_plan.tsv'), delimiter='\t')}
    bad = []; n_crypt = n_snd = 0; n_badref = [0]; badref_by = {}
    for key, (off, size) in final.items():
        r = plan.get(key)
        if not r or r['action'] == 'mapped':
            continue
        body = oc.read(off * 2, size)
        if body is None or len(body) != size:
            bad.append((key, 'unreadable')); continue
        if body[:1] in (b'\x08', b'\x48'):
            from oorcodec import decode
            try:
                decode(body); n_snd += 1
            except Exception as e:
                bad.append((key, f'sound: {e}'))
            continue
        bufs = [body]
        for q, _ in find_crypted(body):
            try:
                dec, _, used = decrypt(body, 0x7E6B8CE2, q, verify=True)
                n_crypt += 1; bufs.append(dec)
            except ValueError as e:
                bad.append((key, f'crypt@{q}: {e}'))
        # every reference-shaped field must point at the start of an object
        for b in bufs:
            for m in re.finditer(rb'[\x08\x09][\xc0-\xff]', b):
                q = m.start()
                if q + 10 > len(b):
                    continue
                t = (struct.unpack_from('<I', b, q + 2)[0] - 0xA2FB6AD1) & 0xFFFFFFFF
                sz = decode_size(struct.unpack_from('<I', b, q + 6)[0])
                if not (2 <= sz <= (16 << 20)) or t * 2 + sz > oc.size or t >> 31 or (b is body and r["head"][:6] in ("000445", "000604")):
                    continue
                h = oc.read(t * 2, 1)
                if h and h[0] not in (0x00, 0x80, 0x08, 0x48):
                    n_badref[0] += 1
                    badref_by[key] = badref_by.get(key, 0) + 1
                    if n_badref[0] <= 10:
                        bad.append((key, f'ref @{q} -> {t:#x} (size {sz:#x}) is not an object start'))
    # stock Vita scripts edited in place (references repointed by the build)
    for r in csv.DictReader(open('out/crawl_vita.tsv'), delimiter='\t'):
        if not r['head'].startswith('00056e'):
            continue
        body = oc.read(int(r['offset'], 16) * 2, int(r['size'], 16))
        for q, _ in find_crypted(body):
            try:
                decrypt(body, 0x7E6B8CE2, q, verify=True); n_crypt += 1
            except ValueError as e:
                bad.append((r['offset'], f'vita script crypt@{q}: {e}'))
    print(f'{n_crypt} crypted buffers ok, {n_snd} sounds ok, {len(bad)} problems, {n_badref[0]} bad references')
    for k, n in sorted(badref_by.items(), key=lambda t: -t[1])[:15]:
        print(f'   bad refs in {k} ({plan[k]["head"]} {plan[k]["action"]}): {n}')
    for b in bad[:20]:
        print('  ', *b)
    sys.exit(1 if bad else 0)


if __name__ == '__main__':
    main()
