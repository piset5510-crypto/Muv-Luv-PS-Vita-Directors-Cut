#!/usr/bin/env python3
"""Decode / encode rUGP 'oor' sound streams (see tools/oor.py for the page format).

Packet layer (eboot FUN_8113bc2c / FUN_8113ce7e):
  packet 0 (identification shorthand, MSB-first bits):
      version:2 channels:3 ratecode:2 [rate8 if ratecode==3]
      version 1 only: flagA:1 flagB:1 pad:7 total_samples:64
      blocksize0:4 blocksize1:4 framing:1
      ratecode 0..2 = 11025<<n; rate8 4..8 = 32000/48000/64000/88200/96000
  packet 1 (comment shorthand): 1 byte, low 6 bits = built-in setup index
      (1..7, table at eboot 0x811B4FE4 / PC exe; 0 = setup inline in packet 2)
  packet 2: setup header without the '\\x05vorbis' signature (empty if built-in)
  then ordinary Vorbis audio packets.

PC voices: version 0, 44.1 kHz, setup #5, no granules.
Vita voices: version 1 (with total length), 48 kHz, setup #7, granule on every page.

to_vita(pc_bytes) re-encodes a PC stream into the Vita voice profile.
"""
import ctypes as C, functools, subprocess, struct
import numpy as np
from oor import pages, Bits

def _lib(name):
    import ctypes.util
    for cand in (ctypes.util.find_library(name), f'/opt/homebrew/lib/lib{name}.dylib',
                 f'/usr/local/lib/lib{name}.dylib', f'lib{name}.so.0', f'lib{name}.so'):
        if cand:
            try:
                return C.CDLL(cand)
            except OSError:
                pass
    raise OSError(f'lib{name} not found (install libvorbis, e.g. `brew install libvorbis`)')


vb_ = _lib('vorbis')
ve_ = _lib('vorbisenc')
RATES = {4: 32000, 5: 48000, 6: 64000, 7: 88200, 8: 96000}


class OggPacket(C.Structure):
    _fields_ = [('packet', C.POINTER(C.c_ubyte)), ('bytes', C.c_long), ('b_o_s', C.c_long),
                ('e_o_s', C.c_long), ('granulepos', C.c_int64), ('packetno', C.c_int64)]


def _op(data, no, bos=0, eos=0, gp=-1):
    buf = (C.c_ubyte * max(1, len(data))).from_buffer_copy(data or b'\0')
    p = OggPacket(C.cast(buf, C.POINTER(C.c_ubyte)), len(data), bos, eos, gp, no)
    p._keep = buf
    return p


def _state():
    return C.create_string_buffer(8192)


@functools.lru_cache(None)
def builtin_setups():
    """The 7 built-in Vorbis setup headers (identical blobs and order in the Vita
    eboot table 0x811B4FE4 and the PC exe). Read from the PC exe: a table of
    (length, pointer) pairs at file offset 0x20AFA0."""
    d = open('input/pc/muvluv16.exe', 'rb').read()
    pe = struct.unpack_from('<I', d, 0x3C)[0]
    nsec = struct.unpack_from('<H', d, pe + 6)[0]; opt = struct.unpack_from('<H', d, pe + 20)[0]
    base = struct.unpack_from('<I', d, pe + 24 + 28)[0]
    secs = [struct.unpack_from('<8sIIII', d, pe + 24 + opt + 40 * i) for i in range(nsec)]

    def v2f(v):
        for _, vs, va, rs, ro in secs:
            if base + va <= v < base + va + rs:
                return ro + v - base - va
        raise KeyError(hex(v))
    out = []
    for i in range(7):
        ln, va = struct.unpack_from('<II', d, 0x20AFA0 + 8 * i)
        f = v2f(va); out.append(d[f:f + ln])
    return out


class BitWriter:
    def __init__(self):
        self.bits = []

    def put(self, v, n):
        self.bits += [(v >> (n - 1 - i)) & 1 for i in range(n)]

    def bytes(self):
        b = self.bits + [0] * (-len(self.bits) % 8)
        return bytes(int(''.join(map(str, b[i:i + 8])), 2) for i in range(0, len(b), 8))


# ---------------------------------------------------------------- parsing
def packets(d):
    """oor bytes -> (list of packets, list of page dicts)."""
    ps, end = pages(d)
    if end != len(d):
        raise ValueError(f'oor parse stopped at {end:#x}/{len(d):#x}')
    out = []; carry = None
    for pg in ps:
        at = pg['at'] + pg['hlen']
        for i, ln in enumerate(pg['lens']):
            pk = d[at:at + ln]; at += ln
            if carry is not None:
                pk = carry + pk; carry = None
            if i == len(pg['lens']) - 1 and pg['flags'] & 0x10:
                carry = pk                       # continues on the next page
            else:
                out.append(pk)
    return out, ps


def parse_ident(pk):
    b = Bits(pk)
    ver = b.read(2); ch = b.read(3); rc = b.read(2)
    rate = 11025 << rc if rc < 3 else RATES[b.read(8)]
    info = dict(version=ver, channels=ch, rate=rate)
    if ver == 1:
        info['flags'] = (b.read(1), b.read(1), b.read(7))
        info['total'] = b.read(64)
    info['bs0'] = b.read(4); info['bs1'] = b.read(4)
    return info


def std_headers(pks):
    """Rebuild the three standard Vorbis header packets."""
    info = parse_ident(pks[0])
    ident = b'\x01vorbis' + struct.pack('<IBIiiiBB', 0, info['channels'], info['rate'], 0, 0, 0,
                                        info['bs1'] << 4 | info['bs0'], 1)
    vendor = b'rUGP oor'
    comment = b'\x03vorbis' + struct.pack('<I', len(vendor)) + vendor + struct.pack('<I', 0) + b'\x01'
    idx = pks[1][0] & 0x3F
    setup = b'\x05vorbis' + (pks[2] if idx == 0 else builtin_setups()[idx - 1])
    return info, [ident, comment, setup]


# ---------------------------------------------------------------- decode
def decode(d):
    """oor bytes -> (float32 array [channels, n], rate, info)."""
    pks, ps = packets(d)
    info, hdr = std_headers(pks)
    vi, vc, vd, vb = _state(), _state(), _state(), _state()
    vb_.vorbis_info_init(vi); vb_.vorbis_comment_init(vc)
    for i, h in enumerate(hdr):
        r = vb_.vorbis_synthesis_headerin(vi, vc, C.byref(_op(h, i, bos=int(i == 0))))
        if r != 0:
            raise ValueError(f'header {i} rejected ({r})')
    vb_.vorbis_synthesis_init(vd, vi); vb_.vorbis_block_init(vd, vb)
    ch = info['channels']; chunks = []
    pcm = C.POINTER(C.POINTER(C.c_float))()
    for i, pk in enumerate(pks[3:]):
        op = _op(pk, i + 3, eos=int(i == len(pks) - 4))
        if vb_.vorbis_synthesis(vb, C.byref(op)) == 0:
            vb_.vorbis_synthesis_blockin(vd, vb)
        while True:
            n = vb_.vorbis_synthesis_pcmout(vd, C.byref(pcm))
            if n <= 0:
                break
            chunks.append(np.array([np.ctypeslib.as_array(pcm[c], (n,)) for c in range(ch)]))
            vb_.vorbis_synthesis_read(vd, n)
    vb_.vorbis_block_clear(vb); vb_.vorbis_dsp_clear(vd)
    vb_.vorbis_comment_clear(vc); vb_.vorbis_info_clear(vi)
    out = np.concatenate(chunks, axis=1) if chunks else np.zeros((ch, 0), np.float32)
    if info.get('total'):
        out = out[:, :info['total']]
    return out.astype(np.float32), info['rate'], info


# ---------------------------------------------------------------- encode
def resample(x, src, dst):
    if src == dst:
        return x
    ch = x.shape[0]
    raw = np.ascontiguousarray(x.T).astype('<f4').tobytes()
    r = subprocess.run(['ffmpeg', '-v', 'error', '-f', 'f32le', '-ar', str(src), '-ac', str(ch), '-i', '-',
                        '-af', 'aresample=resampler=swr:filter_size=64:phase_shift=10:cutoff=0.97',
                        '-f', 'f32le', '-ar', str(dst), '-'], input=raw, capture_output=True, check=True)
    return np.frombuffer(r.stdout, '<f4').reshape(-1, ch).T.copy()


def vorbis_encode(x, rate, q):
    """float32 [ch, n] -> (ident, comment, setup, [(packet, granulepos)])."""
    ch, n = x.shape
    vi, vc, vd, vb = _state(), _state(), _state(), _state()
    vb_.vorbis_info_init(vi)
    if ve_.vorbis_encode_init_vbr(vi, C.c_long(ch), C.c_long(rate), C.c_float(q)) != 0:
        raise ValueError('vorbis_encode_init_vbr failed')
    vb_.vorbis_comment_init(vc)
    vb_.vorbis_analysis_init(vd, vi); vb_.vorbis_block_init(vd, vb)
    h = [OggPacket(), OggPacket(), OggPacket()]
    vb_.vorbis_analysis_headerout(vd, vc, C.byref(h[0]), C.byref(h[1]), C.byref(h[2]))
    hdr = [C.string_at(p.packet, p.bytes) for p in h]
    vb_.vorbis_analysis_buffer.restype = C.POINTER(C.POINTER(C.c_float))
    out = []; op = OggPacket()

    def drain():
        while vb_.vorbis_analysis_blockout(vd, vb) == 1:
            vb_.vorbis_analysis(vb, None); vb_.vorbis_bitrate_addblock(vb)
            while vb_.vorbis_bitrate_flushpacket(vd, C.byref(op)):
                out.append((C.string_at(op.packet, op.bytes), op.granulepos))
    step = 4096
    for s in range(0, n, step):
        m = min(step, n - s)
        buf = vb_.vorbis_analysis_buffer(vd, m)
        for c in range(ch):
            C.memmove(buf[c], np.ascontiguousarray(x[c, s:s + m]).ctypes.data, m * 4)
        vb_.vorbis_analysis_wrote(vd, m); drain()
    vb_.vorbis_analysis_wrote(vd, 0); drain()
    vb_.vorbis_block_clear(vb); vb_.vorbis_dsp_clear(vd)
    vb_.vorbis_comment_clear(vc); vb_.vorbis_info_clear(vi)
    return hdr[0], hdr[1], hdr[2], out


def _page(packets, gran, flags):
    """One oor page carrying a granule (Vita style). packets: list of bytes.

    bits: byte0 = flags|0x40, granule:64, p9 (low 2 bits = lacing width >> 2),
          b1 = (w & 3) << 6 | n >> 3, then n & 7 :3, mode:2,
          mode 1: base:8 (3 + 5 bits), mode 2: base:11 (3 + 8 bits); then n lacings of w bits
    """
    lens = [len(p) for p in packets]; n = len(lens)
    assert 0 < n <= 255
    base = min(lens)
    mode = 0 if base == 0 else 1 if base < 256 else 2
    base = min(base, 2047)
    w = max((ln - base).bit_length() for ln in lens)
    assert w <= 15
    bw = BitWriter()
    bw.put(flags | 0x40, 8); bw.put(gran & ((1 << 64) - 1), 64)
    bw.put((w >> 2) & 3, 8)
    bw.put((w & 3) << 6 | (n >> 3) & 0x1F, 8)
    bw.put(n & 7, 3); bw.put(mode, 2)
    if mode == 1:
        bw.put(base, 8)
    elif mode == 2:
        bw.put(base, 11)
    assert len(bw.bits) == (21, 29, 32)[mode] + 72
    for ln in lens:
        if w:
            bw.put(ln - base, w)
    return bw.bytes() + b''.join(packets)


def build_vita(ident_info, setup_idx, setup, audio, page_target=4200):
    """Assemble a Vita-profile oor stream (version-1 ident, granule on every page)."""
    total = audio[-1][1]
    rate = ident_info['rate']; ch = ident_info['channels']
    rcode = {v: k for k, v in RATES.items()}[rate]
    bw = BitWriter()
    bw.put(1, 2); bw.put(ch, 3); bw.put(3, 2); bw.put(rcode, 8)
    bw.put(1, 1); bw.put(1, 1); bw.put(0, 7); bw.put(total, 64)
    bw.put(ident_info['bs0'], 4); bw.put(ident_info['bs1'], 4); bw.put(1, 1)
    ident = bw.bytes()
    assert len(ident) == 13
    p0 = bytes([0x48]) + bytes(8) + b'\0' + ident        # shorthand page, granule 0
    p1 = _page([bytes([0x40 | setup_idx]), setup], 0, 0)
    out = [p0, p1]
    cur = []; size = 0
    for i, (pk, gp) in enumerate(audio):
        cur.append((pk, gp)); size += len(pk)
        last = i == len(audio) - 1
        if size >= page_target or len(cur) == 255 or last:
            out.append(_page([p for p, _ in cur], cur[-1][1], 0x04 if last else 0))
            cur = []; size = 0
    return b''.join(out)


def bs_exp(n):
    return n.bit_length() - 1


def to_vita(pc, q=0.2):
    x, rate, info = decode(pc)
    y = resample(x, rate, 48000)
    ident, comment, setup, audio = vorbis_encode(y, 48000, q)
    bs = ident[28]
    einfo = dict(channels=x.shape[0], rate=48000, bs0=bs & 15, bs1=bs >> 4)
    body = setup[7:]
    idx = next((i + 1 for i, s in enumerate(builtin_setups()) if s == body), 0)
    return build_vita(einfo, idx, b'' if idx else body, audio)
