import struct
def udp_payloads(fn):
    d = open(fn, "rb").read(); off = 24; lt = struct.unpack("<I", d[20:24])[0]
    while off + 16 <= len(d):
        _, _, il, _ = struct.unpack("<IIII", d[off:off + 16]); f = d[off + 16:off + 16 + il]; off += 16 + il
        e = 14 if lt == 1 else 16; ihl = (f[e] & 15) * 4
        yield f[e + ihl + 8:]
