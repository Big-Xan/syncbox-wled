from pathlib import Path
from syncbox_wled.protocol import decode, average
from pcap import udp_payloads

FIX = Path(__file__).parent / "fixtures"

def frames(name):
    return [f for f in map(decode, udp_payloads(FIX / name)) if f]

def test_every_packet_decodes():
    pkts = list(udp_payloads(FIX / "solid.pcap"))
    fr = [decode(p) for p in pkts]
    assert len(pkts) > 900 and all(fr)
    assert {(f.cols, f.rows) for f in fr} == {(6, 4)}

def test_solid_presets_are_uniform():
    seen = {f.zones[0] for f in frames("solid.pcap") if len(set(f.zones)) == 1}
    assert {(0xff, 0x53, 0x47), (0xb6, 0xff, 0x9e), (0x31, 0x9b, 0xff)} <= seen

def test_all_key_lengths_seen():
    assert {p[3] for p in udp_payloads(FIX / "solid.pcap")} == set(range(0x51, 0x59))

def test_garbage_rejected():
    assert decode(b"") is None
    assert decode(b"\x00" * 90) is None
    assert decode(b"\x55\xaa\x5a\x40" + b"\x00" * 80) is None

def test_average():
    assert average([(0, 0, 0), (100, 50, 10)]) == (50, 25, 5)
