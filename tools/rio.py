#!/usr/bin/env python3
"""rUGP .rio archive ("object ocean") reader for Muv-Luv build 16 (PC) / 17 (Vita).

Ported from alterdec (regomne/chinesize, Rugp/alterdec/src2, RUGP_VERSION 1 =
rUGP 6.10.09D) with these verified facts for this game:
  * The root object (CrelicUnitedGameProject) starts at the dword 0x1EDB927C.
  * Offsets in the project tree are byte offsets into the concatenated
    name, name.002, name.003 ... address space.

Usage:
  rio.py tree ARCHIVE [--tsv OUT]      dump the project-item tree
"""
import mmap, os, struct, sys
from rugp_crypt import decrypt

ROOT_MAGIC = struct.pack('<I', 0x1EDB927C)
M = 0xFFFFFFFF


class Ocean:
    """Concatenation of ARCHIVE, ARCHIVE.002, ... as one byte space."""
    def __init__(self, path):
        self.parts = []
        names = [path] + [f'{path}.{i:03d}' for i in range(2, 1000)]
        base = 0
        for n in names:
            if not os.path.exists(n):
                break
            f = open(n, 'rb')
            m = mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ)
            self.parts.append((base, len(m), m))
            base += len(m)
        self.size = base

    def read(self, off, n):
        out = b''
        for base, ln, m in self.parts:
            if off < base + ln and n > 0 and off >= base:
                take = min(n, base + ln - off)
                out += m[off - base: off - base + take]
                off += take; n -= take
        return out

    def find_root(self):
        return self.parts[0][2].find(ROOT_MAGIC)


class Stream:
    def __init__(self, data, pos=0):
        self.d = data; self.p = pos; self.readclasslist = False
    def byte(self):
        v = self.d[self.p]; self.p += 1; return v
    def word(self):
        v = struct.unpack_from('<H', self.d, self.p)[0]; self.p += 2; return v
    def dword(self):
        v = struct.unpack_from('<I', self.d, self.p)[0]; self.p += 4; return v
    def bytes(self, n):
        v = self.d[self.p:self.p + n]; self.p += n; return v


def decode_offset(x):
    return (x - 0xA2FB6AD1) & M

def decode_size(x):
    a = (x - 0xE7B5D9F8) & M
    c = a >> 13
    d = c & 0xFFF
    a = (a - d) & M
    return ((a << 19) | c) & M


def decode_class_name(buf):
    bits = len(buf) * 8
    bit = lambda s: (buf[s // 8] >> (s % 8)) & 1
    def take(s, n):
        t = 0
        for i in range(n):
            t |= bit(s + i) << i
        return t
    s = 0
    name = ''
    if bit(0) == 0:
        name += 'C'
    s = 1
    while s < bits:
        if bit(s) == 0:
            s += 1
            if s + 3 >= bits: break
            name += 'eaitrosducmnSglR'[take(s, 4)]; s += 4
        else:
            s += 1
            if s >= bits: break
            if bit(s) == 0:
                s += 1
                if s + 3 >= bits: break
                t = take(s, 4); s += 4
                if t:
                    name += '_COFLfBMxphyAVbI'[t]
                else:
                    if s + 7 >= bits: break
                    name += chr(take(s, 8)); s += 8
            else:
                s += 1
                if s + 4 >= bits: break
                name += 'EHTDPWXkqvNjwGz02U_K15JQZ467839\0'[take(s, 5)]; s += 5
    return name.split('\0')[0]


def read_class(s, cache):
    w = s.word()
    if w == 0x7FFF:
        raise ValueError('32-bit class index not supported')
    if w == 0xFFFF:
        schema = s.word()
        n = s.byte()
        cls = (decode_class_name(s.bytes(n)), schema)
        cache.append(cls)
        return cls
    if w & 0x8000:
        return cache[w & 0x7FFF]
    return None


class Item:
    __slots__ = ('cls', 'schema', 'offset', 'size', 'flag', 'depth', 'tag', 'path')
    def __init__(self, **kw):
        for k, v in kw.items(): setattr(self, k, v)


def read_tree(s, cache, items, flag, depth):
    if flag & 0x0200:
        return
    n = s.word()
    for _ in range(n):
        f = s.word()
        kind = f & 7
        if kind == 0:
            tag = s.byte() if f & 0x8000 else s.word()
            cls = read_class(s, cache)
            off = decode_offset(s.dword()); size = decode_size(s.dword())
            items.append(Item(cls=cls[0], schema=cls[1], offset=off, size=size, flag=f, depth=depth, tag=tag, path=None))
            read_tree(s, cache, items, f, depth + 1)
        elif kind == 1:
            tag = s.dword()
            w = s.word()
            if w == 0x2D6B:
                schema = s.word(); ln = s.word()
                cls = (s.bytes(ln).decode('latin1'), schema)
            elif w == 0x1E57:
                cls = read_class(s, cache)
            else:
                raise ValueError(f'unknown kind-1 marker {w:#x} at {s.p:#x}')
            off = decode_offset(s.dword()); size = decode_size(s.dword())
            items.append(Item(cls=cls[0], schema=cls[1], offset=off, size=size, flag=f, depth=depth, tag=tag, path=None))
            read_tree(s, cache, items, 0, depth + 1)
        else:
            raise ValueError(f'unknown item kind {kind} (flag {f:#x}) at {s.p:#x}')


def read_root(oc):
    root = oc.find_root()
    data = oc.read(root, 16 << 20)
    s = Stream(data)
    cache = [None, None]
    magic, w1, w2 = s.dword(), s.word(), s.word()
    cls = read_class(s, cache)
    cache.append(cls)  # alterdec pushes the root class a second time
    items = []
    read_tree(s, cache, items, 0, 0)
    end = s.p
    return dict(root=root, cls=cls, w1=w1, w2=w2, items=items, tree_end=root + end, data=data, stream=s, cache=cache)


def main():
    cmd, path = sys.argv[1], sys.argv[2]
    oc = Ocean(path)
    if cmd == 'tree':
        r = read_root(oc)
        print(f'archive size {oc.size:#x}, root at {r["root"]:#x}, class {r["cls"]}, items {len(r["items"])}, tree ends {r["tree_end"]:#x}', file=sys.stderr)
        out = open(sys.argv[4], 'w') if len(sys.argv) > 4 and sys.argv[3] == '--tsv' else sys.stdout
        out.write('idx\tdepth\tflag\ttag\tclass\tschema\toffset\tsize\n')
        for i, it in enumerate(r['items']):
            out.write(f'{i}\t{it.depth}\t{it.flag:#06x}\t{it.tag:#x}\t{it.cls}\t{it.schema}\t{it.offset:#x}\t{it.size:#x}\n')

if __name__ == '__main__':
    main()
