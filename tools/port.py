#!/usr/bin/env python3
"""Port the Director's Cut overlay onto the Vita archive (planner + builder).

Graph walk starting from the DC override table and the 98 "un-censor"
images (stock ruo1 overrides that the DC drops). Every PC object the new
content needs is resolved to a Vita location:

  * mapped   - an equivalent Vita object already exists (objmap / image match)
               and the DC does not change it: reference it as is.
  * replace  - the DC changes the object (or un-censors it) and a Vita
               equivalent exists: the Vita object's content is replaced.
  * new      - no Vita equivalent: the PC object is transplanted.

Bodies are copied from the PC side with every object reference (raw and in
crypted sub-buffers) translated. Images are re-encoded for the Vita
(see image_target()). Usage:  port.py plan  |  port.py build DEST_DIR
"""
import csv, collections, json, os, struct, sys
from crawl import Space, find_crypted, scan_refs
from rugp_crypt import decrypt, encrypt
from patchocean import ref_bytes

IMG = bytes.fromhex('000445')
OVL = 0xC0000000


def load_tsv(p):
    return list(csv.DictReader(open(p), delimiter='\t'))


class Porter:
    def __init__(self):
        self.pc = Space('input/dc/muvluv16.rio.drcruo1', 'input/pc/muvluv16.rio')  # DC view
        self.vi = Space('input/vita/muvluv17.rio')
        self.D = {int(r['main_offset'], 16): (int(r['ovl_offset'], 16), int(r['size'], 16)) for r in load_tsv('out/ovl_drcruo1.tsv')}
        self.R = {int(r['main_offset'], 16): (int(r['ovl_offset'], 16), int(r['size'], 16)) for r in load_tsv('out/ovl_ruo1.tsv')}
        self.vsize = {int(r['offset'], 16): int(r['size'], 16) for r in load_tsv('out/crawl_vita.tsv')}
        # PC main object sizes (from all crawls + tree)
        self.psize = {}
        for f in ('out/crawl_ruo1.tsv', 'out/crawl_drc.tsv'):
            for r in load_tsv(f):
                o = int(r['offset'], 16)
                if o & 0xC0000000 != 0xC0000000:   # main archive (incl. .002 >= 0x40000000)
                    self.psize.setdefault(o, int(r['size'], 16))
        # PC -> Vita map
        self.map = {}
        for r in load_tsv('out/objmap.tsv'):
            if int(r['votes']) * 2 > int(r['total']):
                self.map[int(r['pc_offset'], 16)] = int(r['vita_offset'], 16)
        if os.path.exists('out/treemap.tsv'):      # project-tree alignment (system objects)
            for r in load_tsv('out/treemap.tsv'):
                self.map.setdefault(int(r['pc_offset'], 16), int(r['vita_offset'], 16))
        for r in load_tsv('out/unmapped.tsv'):
            if r['dist'] and float(r['dist']) < 4:
                self.map.setdefault(int(r['pc_offset'], 16), int(r['vita_match'], 16))
        for f in ('out/newimg_match_main.tsv',):
            if os.path.exists(f):
                for r in load_tsv(f):
                    if float(r['dist']) < 4:
                        self.map.setdefault(int(r['pc_offset'], 16), int(r['vita_match'], 16))
        if os.path.exists('out/bg2d_match.tsv'):
            for r in load_tsv('out/bg2d_match.tsv'):
                if float(r['dist']) < 4:
                    (self.map if r['kind'] == 'main' else {}).setdefault(int(r['off'], 16), int(r['vita'], 16))
        self.map_ovl = {}
        if os.path.exists('out/newimg_match_ovl.tsv'):
            for r in load_tsv('out/newimg_match_ovl.tsv'):
                if float(r['dist']) < 4:
                    self.map_ovl[int(r['pc_offset'], 16)] = int(r['vita_match'], 16)
        # Stock ruo1 image overrides that the DC drops. Checked visually
        # (tools/uncensor_check.py, out/cmp_uncensor.png): the PC main originals are
        # the same pictures with different framing, NOT uncensored versions, so they
        # are not ported (the Vita keeps its framing). Kept for reference only.
        self.uncensor = {}
        self.apply_uncensor_set = False
        for r in load_tsv('out/imgmap_censored_vita.tsv'):
            x = int(r['pc_main_offset'], 16)
            if self.apply_uncensor_set and x not in self.D and r['dist'] and float(r['dist']) < 4:
                self.uncensor[x] = int(r['vita_offset'], 16)
                self.map[x] = int(r['vita_offset'], 16)
        # DC-overridden images: Vita slot found by matching their *stock* content.
        # The DC version takes precedence over the un-censor mapping for that slot.
        dcimg = {}
        for f in ('out/dcimg_match_main.tsv', 'out/dcimg_match_ovl.tsv'):
            if os.path.exists(f):
                for r in load_tsv(f):
                    d, d2 = float(r['dist']), float(r['second'])
                    # clear winner, or a runner-up that is itself near-identical
                    # (the Vita keeps duplicate copies of some CGs, e.g. in .002)
                    if d < 1.0 and (d2 - d > 0.5 or d2 < 1.0):
                        dcimg[int(r['pc_offset'], 16)] = int(r['vita_match'], 16)
        claimed = collections.Counter(dcimg.values())
        for x, v in dcimg.items():
            if claimed[v] > 1:
                continue
            self.map[x] = v
            for u, uv in list(self.uncensor.items()):
                if uv == v:
                    del self.uncensor[u]          # DC override wins this slot
                    self.map.pop(u, None)
        self.sem_same = set()
        if os.path.exists('out/script_sem.tsv'):
            self.sem_same = {int(r['pc_offset'], 16) for r in load_tsv('out/script_sem.tsv') if r['verdict'] == 'same'}
        if os.path.exists('tools/keep_vita_scripts.tsv'):
            for line in open('tools/keep_vita_scripts.tsv'):
                if line.strip() and not line.startswith('#'):
                    self.sem_same.add(int(line.split()[0], 16))
        self.nodes = {}       # key -> dict(kind, src, size, head, vita, action)
        self.order = []

    # ---------------------------------------------------------------- source
    def source(self, key):
        """key = ('main', X) or ('ovl', O): returns PC body bytes."""
        kind, off = key
        if kind == 'main' and off in self.D:
            o, s = self.D[off]
            return self.pc.ovl.read(o * 2, s)
        if kind == 'ovl':
            return None
        return None

    def body_of(self, key, size):
        kind, off = key
        if kind == 'main':
            if off in self.D:
                o, s = self.D[off]; return self.pc.ovl.read(o * 2, s)
            return self.pc.main.read(off * 2, size)
        return self.pc.ovl.read((off & 0x3FFFFFFF) * 2, size)

    # ---------------------------------------------------------------- walk
    def visit(self, key, size):
        if key in self.nodes:
            return
        kind, off = key
        if kind == 'main' and off in self.D:
            size = self.D[off][1]
        body = self.body_of(key, size)
        head = body[:3] if body else b''
        changed = (kind == 'main' and (off in self.D or off in self.uncensor)) or kind == 'ovl'
        if kind == 'main' and off in self.D and off in self.R and self._same_as_stock(off):
            changed = False                 # DC keeps the stock overlay's version: Vita already has it
        if kind == 'main' and off in self.sem_same:
            changed = False                 # DC script == stock up to build IDs (tools/semdiff.py)
        vita = self.map.get(off) if kind == 'main' else None
        if kind == 'ovl' and off in self.map_ovl:
            vita = self.map_ovl[off]; changed = False
        if head[:1] in (b'\x08', b'\x48') and vita is not None:
            changed = False                 # sound with a Vita counterpart: keep the Vita's own encoding
        if not changed and vita is not None:
            action = 'mapped'
        elif vita is not None:
            action = 'replace'
        else:
            action = 'new'
        n = dict(kind=kind, off=off, size=len(body), head=head.hex(), vita=vita, action=action)
        self.nodes[key] = n
        self.order.append(key)
        if action == 'mapped':
            return                      # existing Vita object: its own refs are already Vita's
        if head == IMG or head[:1] in (b'\x08', b'\x48'):
            return                      # images and sounds are leaves
        for ref_off, ref_size in self.refs(body):
            self.visit(('ovl' if ref_off & OVL == OVL else 'main', ref_off), ref_size)

    def refs(self, body):
        out = []
        for p, f, o, s in scan_refs(body, self.pc):
            out.append((o, s))
        for _, dec in find_crypted(body):
            for p, f, o, s in scan_refs(dec, self.pc):
                out.append((o, s))
        return out

    def plan(self):
        for x, (o, s) in self.D.items():
            self.visit(('main', x), s)
        for x in self.uncensor:
            self.visit(('main', x), self.psize.get(x, 0) or self._img_size(self.pc.main, x))
        return self.nodes

    def _same_as_stock(self, x):
        o1, s1 = self.D[x]; o2, s2 = self.R[x]
        if s1 != s2:
            return False
        ru = getattr(self, '_ru', None)
        if ru is None:
            from rio import Ocean
            ru = self._ru = Ocean('input/pc/muvluv16.rio.ruo1')
        return self.pc.ovl.read(o1 * 2, s1) == ru.read(o2 * 2, s2)

    def _vita_size(self, v):
        from r6ti import parse_header
        b = self.vi.main.read(v * 2, 64)
        if b[:3] == IMG:
            H = parse_header(b); return H['data'] + H['datasize'] + 2
        raise KeyError(f'unknown Vita object size {v:#x}')

    def _img_size(self, oc, off):
        from r6ti import parse_header
        H = parse_header(oc.read(off * 2, 64))
        return H['data'] + H['datasize'] + 2


# ------------------------------------------------------------------ build

VITA_TEMPLATE_PAIRS = None


def image_conventions(p):
    """PC (w,h) -> (vita w, vita h, unk7 dword, depth, template header) from matched pairs."""
    import struct as _s
    from r6ti import parse_header
    conv = collections.defaultdict(collections.Counter)
    tmpl = {}
    for r in load_tsv('out/imgmap_censored_vita.tsv') + load_tsv('out/newimg_match_main.tsv') + load_tsv('out/unmapped.tsv'):
        vk = r.get('vita_offset') or r.get('vita_match')
        if not vk or not r.get('dist') or float(r['dist']) >= 4 or not r.get('pc_w'):
            continue
        hv = p.vi.main.read(int(vk, 16) * 2, 64)
        try:
            H = parse_header(hv)
        except Exception:
            continue
        key = (int(r['pc_w']), int(r['pc_h']))
        val = (H['w'], H['h'], H['unk7'], H['depth'] & 0xFFFF0000 | (H['depth'] & 0xFFFF))
        conv[key][val] += 1
        tmpl[val] = hv[:44]
    return conv, tmpl


def new_image_target(conv, tmpl, w, h, mode):
    """Vita (w, h, header) for a new PC image of size w x h."""
    import struct as _s
    c = conv.get((w, h))
    if c:
        (vw, vh, unk7, depth), _ = c.most_common(1)[0]
        hdr = bytearray(tmpl[(vw, vh, unk7, depth)])
    else:
        vw, vh = max(1, round(w * 0.75)), max(1, round(h * 0.75))
        unk7 = 0x3FAAAAAB
        # generic PC-codec Vita header template
        base = next(v for k, v in tmpl.items() if (k[3] & 0xFFFF) == 0x070F)
        hdr = bytearray(base)
        _s.pack_into('<I', hdr, 36, unk7)
    _s.pack_into('<HH', hdr, 6, vw, vh)
    _s.pack_into('<I', hdr, 10, 0)
    _s.pack_into('<HH', hdr, 14, vw, vh)
    flags = _s.unpack_from('<I', hdr, 18)[0]
    _s.pack_into('<I', hdr, 18, (flags & ~0xFF) | mode)
    return vw, vh, bytes(hdr)


def encode_for(header, rgba, w, h, max_size=None):
    """Encode RGBA (already w x h) for a Vita header; tries tolerances to fit."""
    import struct as _s
    from r6ti import (encode_opaque1, encode_transparent, encode_vita_pal_raw,
                      encode_vita_pal_rle, build_object)
    depth = _s.unpack_from('<I', header, 22)[0]
    mode = _s.unpack_from('<I', header, 18)[0] & 0xFF
    trailer = b'\x00\x00'
    if (depth & 0xFFFE) == 0x0810:
        data = encode_vita_pal_raw(rgba, w, h) if not depth & 1 else encode_vita_pal_rle(rgba, w, h)
        return build_object(header + trailer, data)
    if mode == 3:
        return build_object(header + trailer, encode_transparent(rgba, w, h))
    rgb = bytes(b for i, b in enumerate(rgba) if i % 4 != 3)
    for tol in (0, 2, 4, 6, 8, 12):
        obj = build_object(header + trailer, encode_opaque1(rgb, w, h, tol=tol))
        if max_size is None or len(obj) <= max_size:
            return obj
    return obj


def convert_image(p, key, body, conv, tmpl, slot=None):
    """PC image body -> Vita image object (bytes)."""
    from PIL import Image
    from r6ti import decode, parse_header
    H, px, _ = decode(body)
    mode = H['flags'] & 0xFF
    im = Image.frombytes('RGBA', (H['w'], H['h']), px)
    if slot is not None:
        sv = p.vi.main.read(slot * 2, p.vsize.get(slot, 0) or 64)
        Hs = parse_header(sv)
        vw, vh, hdr = Hs['w'], Hs['h'], bytearray(sv[:44])
        max_size = p.vsize.get(slot)
    else:
        vw, vh, hdr = new_image_target(conv, tmpl, H['w'], H['h'], mode)
        max_size = None
    im = im.resize((vw, vh), Image.LANCZOS)
    return encode_for(bytes(hdr), im.tobytes(), vw, vh, max_size)


def build(p, dest):
    import shutil
    from patchocean import Patcher
    from ici import read as ici_read, write as ici_write, set_source_length
    conv, tmpl = image_conventions(p)
    from bg2d import template_header
    bg_tmpl = None
    for r in load_tsv('out/crawl_vita.tsv'):
        if r['head'].startswith('000604'):
            b = p.vi.main.read(int(r['offset'], 16) * 2, int(r['size'], 16))
            try:
                h = template_header(b)
            except Exception:
                continue
            if h[20:22] == b'\x11\x08':      # palette RLE inline image (depth at inline+20)
                bg_tmpl = h; break
    vmain = os.path.join(dest, 'muvluv17.rio')
    v002 = vmain + '.002'
    last_base = os.path.getsize(vmain)
    old002 = os.path.getsize(v002)
    # ---- pass A: bodies (converted image/background bodies cached on disk)
    import hashlib, pickle
    cache_dir = 'out/port_cache'; os.makedirs(cache_dir, exist_ok=True)
    only = os.environ.get('PORT_ONLY')          # e.g. 'img_replace' for bisecting
    bodies = {}; skipped = collections.Counter()
    for key in p.order:
        n = p.nodes[key]
        if n['action'] == 'mapped':
            continue
        if only == 'img_replace' and not (n['action'] == 'replace' and n['head'] == '000445'):
            continue
        body = p.body_of(key, n['size'])
        ck = os.path.join(cache_dir, hashlib.sha1(repr((key, n['action'], n['vita'])).encode() + body).hexdigest())
        if body[:3] in (IMG, bytes.fromhex('000604')) and os.path.exists(ck):
            bodies[key] = open(ck, 'rb').read(); continue
        # sounds without a Vita counterpart (DC-only voices): re-encode into the Vita
        # voice profile (48 kHz, version-1 ident with length, granules), tools/oorcodec.py
        if body[:1] in (b'\x08', b'\x48'):
            if os.path.exists(ck):
                bodies[key] = open(ck, 'rb').read(); continue
            try:
                from oorcodec import to_vita
                body = to_vita(body)
                open(ck, 'wb').write(body)
            except Exception as e:
                skipped['sound:' + str(e)[:40]] += 1
            bodies[key] = body
            continue
        if body[:3] == bytes.fromhex('000604'):
            try:
                from bg2d import convert as bg_convert
                body = bg_convert(body, bg_tmpl)
            except Exception as e:
                skipped['bg2d:' + str(e)[:30]] += 1
            bodies[key] = body
            open(ck, 'wb').write(body)
            continue
        if body[:3] == IMG:
            try:
                slot = n['vita'] if n['action'] == 'replace' else None
                body = convert_image(p, key, body, conv, tmpl, slot)
            except Exception as e:
                skipped['image:' + str(e)[:40]] += 1
                bodies[key] = body                    # transplant PC bytes unchanged
                continue
            open(ck, 'wb').write(body)
        bodies[key] = body
    print('bodies', len(bodies), 'skipped', dict(skipped), file=sys.stderr)
    # ---- pass B: allocation
    final = {}             # key -> (vita unit offset, size)
    inplace = []           # (vita_off, old_size, key)
    blob_keys = []
    cursor = last_base + old002
    for key in p.order:
        n = p.nodes[key]
        if n['action'] == 'mapped':
            v = n['vita']; final[key] = (v, p.vsize.get(v) or p._vita_size(v)); continue
        if key not in bodies:
            continue
        b = bodies[key]
        if n['action'] == 'replace':
            v = n['vita']; vs = p.vsize.get(v) or p._vita_size(v)
            if len(b) <= vs:
                final[key] = (v, len(b)); inplace.append((v, vs, key)); continue
        if cursor % 2: cursor += 1
        final[key] = (cursor // 2, len(b)); blob_keys.append((key, cursor)); cursor += len(b)
    # ---- pass C: translate references
    def loc(off, size):
        k = ('ovl' if off & OVL == OVL else 'main', off)
        if k in final:
            return final[k]
        if k[0] == 'main' and off in p.map:
            v = p.map[off]; return (v, p.vsize.get(v) or p._vita_size(v))
        if k[0] == 'ovl' and off in p.map_ovl:
            v = p.map_ovl[off]; return (v, p.vsize.get(v) or p._vita_size(v))
        return None
    unresolved = collections.Counter()
    def translate(buf):
        out = bytearray(buf)
        for pos, f, o, s in scan_refs(buf, p.pc):
            t = loc(o, s)
            if t is None:
                unresolved[(p.pc.read(o, 3) or b'').hex()] += 1; continue
            out[pos + 2:pos + 10] = ref_bytes(*t)
        return out
    for key, b in list(bodies.items()):
        if b[:3] == IMG or b[:1] in (b'\x08', b'\x48'):
            # converted images carry no references (template header has none); sounds are raw data
            continue
        nb = translate(b)
        for q, dec in find_crypted(b):
            _, size1, used = decrypt(b, 0x7E6B8CE2, q)
            nb[q:q + used] = encrypt(bytes(translate(dec)), 0x7E6B8CE2, size1)
        bodies[key] = bytes(nb)
    print('unresolved refs', sum(unresolved.values()), unresolved.most_common(8), file=sys.stderr)
    if unresolved:
        raise SystemExit('unresolved references would leave PC offsets in Vita data; aborting')
    # ---- write
    pt = Patcher(vmain, 'out/crawl_vita.tsv')
    for v, vs, key in inplace:
        pt.replace_inplace(v, vs, bodies[key])
    # extra copies of DC-uncensored CGs (e.g. CG gallery), see tools/reframe.py
    if os.path.exists('out/reframe_chosen.tsv') and not only:
        for r in load_tsv('out/reframe_chosen.tsv'):
            v = int(r['vita'], 16); vs = p.vsize.get(v) or p._vita_size(v)
            body = open(f"out/port_cache/reframe_{r['vita']}.bin", 'rb').read()
            if len(body) <= vs:
                pt.replace_inplace(v, vs, body)
            else:
                print('  reframe body too large for slot', r['vita'], file=sys.stderr)
    blob = bytearray()
    for key, at in blob_keys:
        rel = at - (last_base + old002)
        if len(blob) < rel: blob += b'\0' * (rel - len(blob))
        blob += bodies[key]
        n = p.nodes[key]
        if n['action'] == 'replace':
            v = n['vita']; pt.moves.append((v, p.vsize.get(v) or p._vita_size(v), *final[key]))
    pt.appended = blob
    pt.commit()
    new002 = os.path.getsize(v002)
    plain, s1 = ici_read(vmain + '.ici')
    plain2, hits = set_source_length(plain, old002, new002)
    os.remove(vmain + '.ici'); ici_write(vmain + '.ici', plain2, s1)
    print(f'.002 {old002} -> {new002}, ici fields patched: {len(hits)}', file=sys.stderr)
    json.dump({f'{k[0]}:{k[1]:#x}': list(v) for k, v in final.items()}, open('out/port_final.json', 'w'))


def main():
    cmd = sys.argv[1]
    p = Porter()
    p.plan()
    if cmd == 'build':
        build(p, sys.argv[2])
        return
    c = collections.Counter((n['action'], n['head']) for n in p.nodes.values())
    print('nodes', len(p.nodes))
    for k, v in sorted(c.items(), key=lambda x: -x[1])[:25]:
        print(f'  {v:6d} {k}')
    by = collections.defaultdict(int)
    for n in p.nodes.values():
        if n['action'] != 'mapped':
            by[n['action']] += n['size']
    print('bytes', dict(by))
    with open('out/port_plan.tsv', 'w') as f:
        f.write('kind\toff\tsize\thead\taction\tvita\n')
        for k in p.order:
            n = p.nodes[k]
            f.write(f"{n['kind']}\t{n['off']:#x}\t{n['size']:#x}\t{n['head']}\t{n['action']}\t{'' if n['vita'] is None else hex(n['vita'])}\n")


if __name__ == '__main__':
    main()
