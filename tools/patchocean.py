#!/usr/bin/env python3
"""Relocate/replace objects in an rUGP ocean without rebuilding it.

Mechanism (references are fixed-width, so everything is patched in place):
  * New object bodies are appended to the end of the last split file
    (<archive>.002 for the Vita build), 2-byte aligned, so they get offsets
    beyond the current end of the ocean. (A new .003 is NOT picked up by the
    Vita eboot: verified, it throws NotSupportedException.)
  * Every reference to an old object (enc offset + enc size, 8 bytes) is found
    and rewritten to point at the new body. References are searched
      - raw, over all ocean files (mmap find of the 8-byte pattern), and
      - inside crypted sub-buffers of the objects listed in a crawl TSV
        (scripts); those buffers are decrypted, patched and re-encrypted with
        the same key, so their size does not change.

Target files are modified IN PLACE: point it at a scratch copy (APFS clone),
never at the original dump.

Usage (library):  p = Patcher(main_archive, crawl_tsv); p.replace(old_off, new_bytes); p.commit()
"""
import csv, mmap, os, struct, sys
from rio import Ocean, decode_offset, decode_size
from rugp_crypt import decrypt, encrypt
from crawl import find_crypted

M = 0xFFFFFFFF


def enc_offset(off):
    return (off + 0xA2FB6AD1) & M


def enc_size(size):
    """Inverse of rio.decode_size (verified by round trip in selftest())."""
    # decode: a = y - E; c = a >> 13; a -= c & 0xFFF; x = (a << 19) | c
    # x = size: low 19 bits of x = c's low 19 bits... solve by brute structure:
    c = size & 0x7FFFF           # c = x & ((1<<19)-1) when a<<19 doesn't overlap
    # a' = a - (c & 0xFFF); a' << 19 gives the high 13 bits of x
    hi = size >> 19              # a' & 0x1FFF
    # a = a' + (c & 0xFFF) and c = a >> 13  -> a = (c << 13) | (a & 0x1FFF)
    for low in range(0x2000):
        a = ((c << 13) | low) & M
        if ((a - (c & 0xFFF)) & 0x1FFF) == hi and (a >> 13) == c:
            y = (a + 0xE7B5D9F8) & M
            if decode_size(y) == size:
                return y
    raise ValueError(f'cannot encode size {size:#x}')


def selftest():
    for s in (2, 3, 0x10f2, 0x62b08, 0x5cbd, 0x27385 + 48, 0x123456, 0x3FFFFFF):
        assert decode_size(enc_size(s)) == s, hex(s)
    for o in (0, 0x1234, 0x5EAF8525, 0x7FFFFFFF):
        assert decode_offset(enc_offset(o)) == o


def ref_bytes(off, size):
    return struct.pack('<II', enc_offset(off), enc_size(size))


class Patcher:
    def __init__(self, archive, crawl_tsv, script_heads=('00056e',), append_to_last=True,
                 last_file_base=None):
        self.archive = archive
        self.crawl_tsv = crawl_tsv
        self.script_heads = script_heads
        oc = Ocean(archive)
        self.ocean_size = oc.size
        self.files = [archive] + [f'{archive}.{i:03d}' for i in range(2, 1000) if os.path.exists(f'{archive}.{i:03d}')]
        self.next_index = len(self.files) + 1
        # The Vita eboot does not discover new split files (it throws
        # NotSupportedException for offsets past the files it knows), so by
        # default new bodies are appended to the existing last split file.
        self.append_to_last = append_to_last
        self.pad = 0x10000
        # Virtual byte address where the last split file starts. Default: plain
        # concatenation. Vita build: pass 1 << 31 (see NOTES).
        sizes = [os.path.getsize(f) for f in self.files]
        self.last_base = sum(sizes[:-1]) if last_file_base is None else last_file_base
        self.last_size = sizes[-1]
        self.new_path = self.files[-1] if append_to_last else f'{archive}.{self.next_index:03d}'
        self.appended = bytearray()
        self.moves = []          # (old_off, old_size, new_off, new_size)
        self.inplace = []        # (off, old_size, body)

    def add_object(self, body):
        """Append a new object body; return its unit offset in the ocean."""
        if self.append_to_last:
            virt = self.last_base + self.last_size + len(self.appended)
        else:
            virt = self.ocean_size + len(self.appended)
        if virt % 2:
            raise AssertionError('virtual address must be even')
        off = virt // 2
        self.appended += body
        if len(self.appended) % 2:
            self.appended += b'\0'
        return off

    def replace(self, old_off, old_size, body):
        new_off = self.add_object(body)
        self.moves.append((old_off, old_size, new_off, len(body)))
        return new_off

    def replace_inplace(self, old_off, old_size, body):
        """Overwrite an object where it is (body must not be larger) and repoint
        its references to the new size. Needs no new address space, which the
        Vita eboot does not accept (see NOTES)."""
        if len(body) > old_size:
            raise ValueError(f'{old_off:#x}: new body {len(body)} > slot {old_size}')
        self.inplace.append((old_off, old_size, body))
        self.moves.append((old_off, old_size, old_off, len(body)))

    def place_at(self, unit_off, old_off, old_size, body):
        """Write body at a chosen unit offset inside the existing files (e.g. slack
        freed by shrinking another object) and repoint old_off's references."""
        self.inplace.append((unit_off, 0, body))
        self.moves.append((old_off, old_size, unit_off, len(body)))

    def _raw_hits(self, pat):
        hits = []
        base = 0
        for f in self.files:
            with open(f, 'rb') as fh:
                m = mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ)
                i = m.find(pat)
                while i != -1:
                    hits.append((f, i))
                    i = m.find(pat, i + 1)
                m.close()
        return hits

    def commit(self, log=sys.stderr):
        report = []
        # 0. in-place bodies (written before reference search so the search
        #    never matches inside the old body)
        for off, old_size, body in self.inplace:
            self._write_ocean(off * 2, body)
        # 1. raw references
        for old_off, old_size, new_off, new_size in self.moves:
            pat = ref_bytes(old_off, old_size)
            hits = self._raw_hits(pat)
            for f, i in hits:
                with open(f, 'r+b') as fh:
                    fh.seek(i); fh.write(ref_bytes(new_off, new_size))
            report.append(('raw', old_off, new_off, len(hits)))
            print(f'  {old_off:#x} -> {new_off:#x}: {len(hits)} raw refs', file=log)
        # 2. references inside crypted sub-buffers: the root object's crypted
        #    section (its 9 class lists reference e.g. CProcessOcean/CBoxOcean)
        #    and every non-image object found by the crawl (scripts and others).
        oc = Ocean(self.archive)
        pats = {ref_bytes(o, s): ref_bytes(n, ns) for o, s, n, ns in self.moves}
        nfix = 0
        from rio import read_root
        r = read_root(oc)
        regions = [(r['root'], r['tree_end'] - r['root'] + 0x10000)]     # bytes
        for row in csv.DictReader(open(self.crawl_tsv), delimiter='\t'):
            if row['head'].startswith('000445'):
                continue
            off = int(row['offset'], 16); size = int(row['size'], 16)
            if off >> 31 or size <= 8 or size > (16 << 20) or off * 2 + size > self.ocean_size:
                continue
            regions.append((off * 2, size))
        moved_old = {o * 2 for o, _, _, _ in self.moves}
        for pos, size in regions:
            if pos in moved_old:
                continue               # old bodies are left untouched
            body = oc.read(pos, size)
            nb = bytearray(body); changed = False
            for q, dec in find_crypted(body):
                dd = bytearray(dec); hit = False
                for a, b in pats.items():
                    i = dd.find(a)
                    while i != -1:
                        dd[i:i + 8] = b; hit = True; nfix += 1
                        i = dd.find(a, i + 1)
                if hit:
                    _, size1, used = decrypt(body, 0x7E6B8CE2, q)
                    enc = encrypt(bytes(dd), 0x7E6B8CE2, size1)
                    assert len(enc) == used
                    nb[q:q + used] = enc; changed = True
            if changed:
                self._write_ocean(pos, bytes(nb))
        print(f'  crypted-buffer refs patched: {nfix}', file=log)
        # 3. new bodies: append to the last split file (or write a new one).
        # NOTE: the Vita eboot rejects objects outside the original files
        # (EOF / NotSupported exceptions), so appending is only for experiments.
        if not self.appended:
            return report, nfix
        with open(self.new_path, 'ab' if self.append_to_last else 'wb') as fh:
            fh.write(self.appended + b'\0' * self.pad)
        print(f'  wrote {self.new_path} ({len(self.appended)} bytes)', file=log)
        return report, nfix

    def _write_ocean(self, pos, data):
        base = 0
        for f in self.files:
            sz = os.path.getsize(f)
            if pos < base + sz:
                with open(f, 'r+b') as fh:
                    fh.seek(pos - base)
                    n = min(len(data), base + sz - pos)
                    fh.write(data[:n])
                data = data[n:]; pos += n
                if not data: return
            base += sz
        raise ValueError('write beyond ocean')


if __name__ == '__main__':
    selftest(); print('selftest ok')
