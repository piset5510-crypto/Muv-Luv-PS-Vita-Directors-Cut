#!/usr/bin/env python3
"""rUGP .ici (CObjectArcMan "install configuration") codec.

File = rUGP crypted buffer (key 0xB29D5A0C) whose payload is byte-scrambled
by eboot FUN_81026f8e (interleave 6 / delta+xor 0xA5 / interleave 5 /
reverse delta / deinterleave 3 with xor 18,3F,E2). descramble() is a direct
port; scramble() is its exact inverse (verified by round trip).

Usage: ici.py decode IN.ici OUT.bin   |   ici.py encode IN.bin TEMPLATE.ici OUT.ici
"""
import sys
from rugp_crypt import decrypt, encrypt

KEY = 0xB29D5A0C


def descramble(src):
    n = len(src); s = bytearray(src); d = bytearray(n)
    q = n // 6
    for k in range(q):
        for j in range(6):
            d[6 * k + j] = s[j * q + k]
    r = n % 6
    for i in range(r):
        d[6 * q + i] = s[n - r + i]
    prev = 0
    for i in range(n):
        b = d[i]; d[i] = ((b - prev) & 0xFF) ^ 0xA5; prev = b
    q5 = n // 5
    for k in range(q5):
        for j in range(5):
            s[5 * k + j] = d[j * q5 + k]
    r5 = n - 5 * q5
    for i in range(r5):
        s[5 * q5 + i] = d[n - r5 + i]
    prev = 0
    for i in range(n - 1, -1, -1):
        b = s[i]; s[i] = (b - prev) & 0xFF; prev = b
    t = n // 3; r3 = n % 3
    for k in range(t):
        d[3 * k] = s[k] ^ 0x18
        d[3 * k + 1] = s[t + k] ^ 0x3F
        d[3 * k + 2] = s[2 * t + k] ^ 0xE2
    for i in range(r3):
        d[3 * t + i] = s[n - r3 + i]
    return bytes(d)


def scramble(plain):
    n = len(plain); d = bytearray(plain); s = bytearray(n)
    t = n // 3; r3 = n % 3
    for k in range(t):
        s[k] = d[3 * k] ^ 0x18
        s[t + k] = d[3 * k + 1] ^ 0x3F
        s[2 * t + k] = d[3 * k + 2] ^ 0xE2
    for i in range(r3):
        s[n - r3 + i] = d[3 * t + i]
    # undo reverse delta: s[i] = b[i] - b[i+1]  ->  b[i] = s[i] + b[i+1]
    nxt = 0
    for i in range(n - 1, -1, -1):
        s[i] = (s[i] + nxt) & 0xFF; nxt = s[i]
    q5 = n // 5; r5 = n - 5 * q5
    for k in range(q5):
        for j in range(5):
            d[j * q5 + k] = s[5 * k + j]
    for i in range(r5):
        d[n - r5 + i] = s[5 * q5 + i]
    # undo forward delta+xor: out[i] = (b[i] - b[i-1]) ^ 0xA5  ->  b[i] = (out ^ 0xA5) + b[i-1]
    prev = 0
    for i in range(n):
        prev = ((d[i] ^ 0xA5) + prev) & 0xFF; d[i] = prev
    q = n // 6; r = n % 6
    for k in range(q):
        for j in range(6):
            s[j * q + k] = d[6 * k + j]
    for i in range(r):
        s[n - r + i] = d[6 * q + i]
    return bytes(s)


def read(path):
    payload, size1, _ = decrypt(open(path, 'rb').read(), KEY)
    return descramble(payload), size1


def write(path, plain, size1=None):
    open(path, 'wb').write(encrypt(scramble(plain), KEY, len(plain) if size1 is None else size1))


def set_source_length(plain, old_len, new_len):
    """Rewrite every install-source (start u64, length u64) pair whose length is
    old_len (CInstallSource +0x58/+0x60 and its copy +0x78/+0x80) to new_len.
    Verified on the Vita .ici: muvluv17.rio.002 has (0x3FFD8C0E, 115949370) twice."""
    import struct
    d = bytearray(plain)
    hits = []
    for k in range(0, len(d) - 15):
        st, ln = struct.unpack_from('<QQ', d, k)
        if ln == old_len and 0 < st < (1 << 32):
            struct.pack_into('<Q', d, k + 8, new_len); hits.append((k, st))
    return bytes(d), hits


if __name__ == '__main__':
    if sys.argv[1] == 'decode':
        p, _ = read(sys.argv[2]); open(sys.argv[3], 'wb').write(p)
    elif sys.argv[1] == 'encode':
        write(sys.argv[4], open(sys.argv[2], 'rb').read())
