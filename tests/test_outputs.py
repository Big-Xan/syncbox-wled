import struct
from unittest.mock import patch

from custom_components.syncbox_wled.outputs import WledOutput


def test_wled_output_chunks_ddp_payload_at_480_rgb_leds():
    data = bytes(i % 256 for i in range(677 * 3))

    class Mapper:
        def render(self, *args):
            return data

    with patch("custom_components.syncbox_wled.outputs.socket.socket") as make_socket:
        output = WledOutput("entry", "Tree", "127.0.0.1", 677, Mapper())
        output.update([], 6, 4, 1.0, True)
        output.close()

    packets = [call.args[0] for call in make_socket.return_value.sendto.call_args_list]
    headers = [struct.unpack(">BBBBIH", packet[:10]) for packet in packets]
    assert [(h[0], h[1], h[4], h[5]) for h in headers] == [
        (0x40, 1, 0, 1440),
        (0x41, 2, 1440, 591),
    ]
    assert all(h[2:4] == (0x01, 0x01) for h in headers)
    assert packets[0][10:] + packets[1][10:] == data
    assert output._seq == 2
