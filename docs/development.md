# Development

```
custom_components/syncbox_wled/
  protocol.py      decoder for the box's broadcast (no HA imports)
  layout.py        rectangle loop → LED mapping
  regions.py       screen regions, paths and WLED segments
  roommap.py       room placement → screen position (mirrored in the card's JS)
  engine.py        receive, smooth and feed every output
  outputs.py       WLED (DDP) and colour-light outputs
  hue_output.py    Hue Entertainment output, hue_stream.py the DTLS client
  room.py          room storage, websocket API, card registration
  frontend/syncbox-room-card.js   the dashboard card (no build step)
```

## Tests

```bash
python -m pytest tests/test_protocol.py tests/test_layout.py   # pure tests, any Python 3.12+
pip install pytest-homeassistant-custom-component              # needs Python 3.14
python -m pytest                                               # everything
```

CI runs hassfest, the HACS check and the full test suite on every push.

`roommap.py` and the card both implement the mapping. Change them together; `tests/test_layout.py` covers the Python side.

## Card

The card is plain JavaScript served from the integration. To try it without Home Assistant, load it in a page with a
fake `hass` object whose `callWS` answers `syncbox_wled/room/get`, `room/save` and `room/add_output`.

## Releasing

1. Bump `version` in `manifest.json` and add the entry to `CHANGELOG.md`.
2. Commit, push, and create a GitHub release named `vX.Y.Z`.
3. The release workflow checks that the tag matches the manifest and attaches `syncbox_wled.zip`.
