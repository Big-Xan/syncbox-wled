import asyncio
from types import SimpleNamespace
from unittest.mock import patch

from custom_components.syncbox_wled.hue_output import HueOutput


async def test_hue_stopped_while_connecting_does_not_keep_streaming():
    """Unloading during the connection left the stream open and the area in use on the bridge."""
    actions, streams = [], []
    asked, answer = asyncio.Event(), asyncio.Event()

    class Stream:
        def __init__(self, *args):
            self.sock = SimpleNamespace(setblocking=lambda flag: None)
            self.closed = False
            streams.append(self)

        def connect(self):
            pass

        def close(self):
            self.closed = True

    async def api(method, body=None):
        if method == "PUT":
            actions.append(body["action"])
            return {}
        asked.set()
        await answer.wait()
        return {"data": [{"channels": [{"channel_id": 0, "position": {"x": 0, "z": 0}}]}]}

    output = HueOutput("entry", "Hue", None, "192.0.2.1", "key", "00", "area")
    output._api = api
    with patch("custom_components.syncbox_wled.hue_output.HueStream", Stream):
        output.update([[0, 0, 0]] * 24, 6, 4, 1.0, True)
        await asyncio.wait_for(asked.wait(), 1)  # the bridge has been asked, but hasn't answered yet
        stopping = asyncio.create_task(output.stop())
        await asyncio.sleep(0)
        answer.set()
        await asyncio.wait_for(stopping, 1)
        for _ in range(100):  # let a connection that nobody waited for finish as well
            if streams:
                break
            await asyncio.sleep(0.01)
        await asyncio.sleep(0.05)

    assert not output.active
    assert all(stream.closed for stream in streams)
    assert actions == ["start", "stop"]
