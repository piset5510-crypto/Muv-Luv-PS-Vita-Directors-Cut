#!/usr/bin/env python3
"""rUGP crypted-buffer codec (format from rugptools RugpUtils.ReadCryptedBuffer).

Layout: u32 (~size1 ^ 0xC92E568B), u32 (size2*8 ^ 0xC92E568F), then size2 bytes
XORed with a rolling key byte, with a u16 checksum after every 32 data bytes and after the final partial block
(weights 0x20-i for full blocks, k-i for a final block of k bytes).
"""
import struct, sys

M = 0xFFFFFFFF

def next_key(key):
    return (~(key * 2 + 0xA3B376C9 + ((key >> 15) & 1))) & M

def decrypt(buf, key, off=0, verify=True):
    w1, w2 = struct.unpack_from('<II', buf, off)
    size1 = (~(w1 ^ 0xC92E568B)) & M
    size2 = ((w2 ^ 0xC92E568F) & M) // 8
    p = off + 8
    out = bytearray(size2)
    cc = 0
    for i in range(size2):
        b = buf[p] ^ (key & 0xFF); p += 1
        out[i] = b
        cc = (cc + b * (0x20 - i % 0x20)) & 0xFFFF
        key = next_key(key)
        if i % 0x20 == 0x1F:
            chk = struct.unpack_from('<H', buf, p)[0]; p += 2
            if verify and chk != cc:
                raise ValueError(f'checksum mismatch at data byte {i}')
            cc = 0
    k = size2 % 0x20
    if k and p + 2 <= len(buf):
        # the final partial block has its own checksum, weighted by the bytes left
        # in that block (k - i), e.g. the last 2 bytes of every CRsa object
        cc = sum(out[size2 - k + i] * (k - i) for i in range(k)) & 0xFFFF
        chk = struct.unpack_from('<H', buf, p)[0]; p += 2
        if verify and chk != cc:
            raise ValueError('checksum mismatch in final partial block')
    return bytes(out), size1, p - off

def encrypt(data, key, size1=None):
    size1 = len(data) if size1 is None else size1
    # NB: the game writes the 2nd word with the same XOR as the 1st (0xC92E568B);
    # readers XOR with ...8F and divide by 8, which hides the difference.
    out = bytearray(struct.pack('<II', (~size1 & M) ^ 0xC92E568B, (len(data) * 8) ^ 0xC92E568B))
    cc = 0
    for i, b in enumerate(data):
        out.append(b ^ (key & 0xFF))
        cc = (cc + b * (0x20 - i % 0x20)) & 0xFFFF
        key = next_key(key)
        if i % 0x20 == 0x1F:
            out += struct.pack('<H', cc); cc = 0
    k = len(data) % 0x20
    if k:
        tail = data[len(data) - k:]
        out += struct.pack('<H', sum(b * (k - i) for i, b in enumerate(tail)) & 0xFFFF)
    return bytes(out)

if __name__ == '__main__':
    buf = open(sys.argv[1], 'rb').read()
    key = int(sys.argv[2], 0) if len(sys.argv) > 2 else 0x7E6B8CE2
    data, s1, n = decrypt(buf, key)
    print(f'size1={s1} size2={len(data)} consumed={n}/{len(buf)}', file=sys.stderr)
    if len(sys.argv) > 3:
        open(sys.argv[3], 'wb').write(data)
