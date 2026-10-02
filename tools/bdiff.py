#!/usr/bin/env python3
"""Fast byte-sequence diff using git's xdiff (one byte per line).

opcodes(a, b) returns difflib-style opcodes [(tag, i1, i2, j1, j2)] covering
both sequences ('equal', 'replace', 'delete', 'insert').
"""
import os, re, subprocess, tempfile

_HUNK = re.compile(rb'^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@', re.M)


def _write(path, data):
    with open(path, 'wb') as f:
        f.write(b''.join(b'%02x\n' % c for c in data))


def opcodes(a, b, algo='histogram'):
    with tempfile.TemporaryDirectory() as td:
        pa, pb = os.path.join(td, 'a'), os.path.join(td, 'b')
        _write(pa, a); _write(pb, b)
        r = subprocess.run(['git', 'diff', '--no-index', '--no-color', f'--diff-algorithm={algo}', '-U0', pa, pb],
                           capture_output=True)
        out = r.stdout
    hunks = []
    for m in _HUNK.finditer(out):
        s1, c1, s2, c2 = m.groups()
        c1 = 1 if c1 is None else int(c1); c2 = 1 if c2 is None else int(c2)
        s1 = int(s1); s2 = int(s2)
        # git: for zero-length side, start is the line *before* the change
        i1 = s1 - 1 if c1 else s1
        j1 = s2 - 1 if c2 else s2
        hunks.append((i1, i1 + c1, j1, j1 + c2))
    ops = []
    pa = pb = 0
    for i1, i2, j1, j2 in hunks:
        if i1 > pa or j1 > pb:
            ops.append(('equal', pa, i1, pb, j1))
        tag = 'replace' if (i2 > i1 and j2 > j1) else ('delete' if i2 > i1 else 'insert')
        ops.append((tag, i1, i2, j1, j2))
        pa, pb = i2, j2
    if pa < len(a) or pb < len(b):
        ops.append(('equal', pa, len(a), pb, len(b)))
    return ops


def selftest():
    import random
    rnd = random.Random(1)
    for _ in range(20):
        a = bytes(rnd.randrange(256) for _ in range(rnd.randrange(0, 300)))
        b = bytearray(a)
        for _ in range(rnd.randrange(0, 5)):
            p = rnd.randrange(len(b) + 1)
            b[p:p + rnd.randrange(0, 4)] = bytes(rnd.randrange(256) for _ in range(rnd.randrange(0, 6)))
        b = bytes(b)
        # rebuild b from a + ops
        out = bytearray()
        for tag, i1, i2, j1, j2 in opcodes(a, b):
            if tag == 'equal':
                assert a[i1:i2] == b[j1:j2]
                out += a[i1:i2]
            else:
                out += b[j1:j2]
        assert bytes(out) == b


if __name__ == '__main__':
    selftest(); print('bdiff selftest ok')
