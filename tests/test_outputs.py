import struct
from unittest.mock import patch

from custom_components.syncbox_wled.outputs import LightOutput, WledOutput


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


class LampRecorder(LightOutput):
    """A colour light that records its service calls instead of sending them."""

    def __init__(self):
        super().__init__(None, "entry", "Lamp", ["light.lamp"], "all", 1000, 0, False)
        self.calls = []

    def _has_colour(self, entity_id):
        return True

    def _call(self, domain, service, data):
        self.calls.append(data)


def test_colour_light_dims_below_the_floor_for_dark_scenes():
    lamp = LampRecorder()
    white, black = [[255, 255, 255]] * 24, [[0, 0, 0]] * 24

    lamp.update(white, 6, 4, 0.02, True)  # brightness slider at 2%
    assert lamp.calls[-1]["brightness"] == 5

    lamp._last_sent, lamp._last_send = None, 0
    lamp.update(black, 6, 4, 1.0, True)  # a black screen still leaves a faint glow at full brightness
    assert lamp.calls[-1]["brightness"] == 10

    lamp._last_sent, lamp._last_send = None, 0
    lamp.update(black, 6, 4, 0.0, True)  # never 0: that would turn the light off
    assert lamp.calls[-1]["brightness"] == 1


async def test_colour_light_gets_its_colour_again_after_a_quick_restart():
    lamp = LampRecorder()
    red = [[255, 0, 0]] * 24
    lamp.update(red, 6, 4, 1.0, True)
    await lamp.stop()
    lamp._last_send -= 1  # one second later: past the rate limit, before the 5 s refresh
    lamp.update(red, 6, 4, 1.0, True)
    assert len(lamp.calls) == 2
