# Protocol

The box's Wi-Fi sync is a UDP **broadcast to port 19875**. It was reverse-engineered from a FancyLEDs
"HDMI 2.1 Fancy Sync Box" in December 2026; the decoder is
[`protocol.py`](../custom_components/syncbox_wled/protocol.py), with no Home Assistant code in it.

## Packet

```
55 AA 5A  T  00  seq  len   payload...
```

| Bytes | Meaning |
|---|---|
| `55 AA 5A` | Magic |
| `T` | `0x51`–`0x58`; the key length is `L = T − 0x4E` |
| `00` | Always zero so far |
| `seq` | Counter |
| `len` | Payload length |

The payload is XOR'd with a rolling key of `L` bytes, and the key is the first `L` payload bytes themselves
(their plaintext is zero). Drop those after decoding.

## Decoded payload

```
00 <cols> <rows> <?>  then cols × rows RGB triplets
```

Row-major, row 0 = top of the screen, column 0 = left. The tested box sends `00 06 04 06` and 24 zones: a 6 × 4 grid,
about 15 frames a second.

## Other boxes

If your box broadcasts something different, open a "new box" issue with a capture:

```bash
sudo tcpdump -i any -w box.pcap udp port 19875
```

`tests/pcap.py` reads captures, and `tests/test_protocol.py` shows how a capture becomes a test.
