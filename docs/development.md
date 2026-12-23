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
  room.py          websocket API, trials and applying a room, card registration
  layout_store.py  one verified file per box: live room, presets and recovery copies
  repairs.py       asks before using a box's new address
  select.py        active Hue area and saved layout selector
  discovery.py     WLED controller names from the Home Assistant registry
  switch.py        sync switches, optional TV links and relative brightness
  frontend/syncbox-room-card.js   the dashboard card (no build step)
```

## Tests

```bash
python -m pytest tests/test_protocol.py tests/test_layout.py   # pure tests, any Python 3.12+
pip install pytest-homeassistant-custom-component              # needs Python 3.14
python -m pytest                                               # everything
node --check custom_components/syncbox_wled/frontend/syncbox-room-card.js
node --test tests/test_card.cjs                                # no npm dependencies
```

CI runs hassfest, the HACS check, Python tests and a JavaScript syntax check on pushes and pull requests.
Run the Node tests locally to check card behaviour.

`roommap.py` and the card both implement the mapping. Change them together and check both
`tests/test_layout.py` and `tests/test_card.cjs`.

## Card

The card is plain JavaScript served from the integration. To try it without Home Assistant, load it in a page with a
fake `hass` object. Implement `callWS` for the `syncbox_wled/room/` endpoints you exercise
(`get`, `layout`, `save`, `segments`, `trial`, `identify` and `add_output`). Provide
`connection.subscribeMessage` for status and live colours. The advanced controls read
`hass.states` and call `number.set_value` for the number entities returned by `room/get`.

## Releasing

1. Bump `version` in `manifest.json`, match the card resource version in `room.py` and update `CHANGELOG.md`.
2. Commit, push, and create a GitHub release named `vX.Y.Z`.
3. The release workflow checks that the tag matches the manifest and attaches `syncbox_wled.zip`.
