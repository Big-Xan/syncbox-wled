from syncbox_wled.layout import LoopLayout, Mapper, keyframes

def test_reference_ceiling_layout():
    # Reference 300-LED ceiling tray: FR=0, FL=94, BL=138, BR=233, end=276
    kf = keyframes(LoopLayout(), 6, 4)
    at = {round(p): z for p, z in kf}
    assert at[0] == 5 and at[94] in (0, 6) and at[138] in (18,) and at[233] in (23, 17) and at[276] == 5
    zones = [(i * 10, 0, 0) for i in range(24)]
    out = Mapper(LoopLayout(), 300).render(zones, 6, 4)
    red = [out[i * 3] for i in (0, 94, 138, 233, 276, 277, 299)]
    assert red == [50, 0, 180, 230, 50, 0, 0]

def test_directions_and_corners():
    for start in ("front_right", "front_left", "back_left", "back_right"):
        for d in ("toward_front", "toward_side"):
            path = LoopLayout(start_corner=start, direction=d).corner_path()
            assert path[0] == path[-1] == start and len(set(path[:4])) == 4
            second = path[1]
            same_wall = start.split("_")[0] == second.split("_")[0]
            assert same_wall == (d == "toward_front")

def test_offset_leaves_leading_leds_dark():
    out = Mapper(LoopLayout(offset=10, side_lengths=(10, 5, 10, 5)), 50).render([(200, 200, 200)] * 24, 6, 4)
    assert out[:30] == bytes(30) and out[30] == 200


def test_hue_channel_zone():
    import importlib.util, pathlib, sys, types
    # hue_output imports aiohttp + package-relative modules; test the pure function only
    src = (pathlib.Path(__file__).parents[1] / "custom_components/syncbox_wled/hue_output.py").read_text()
    fn = src[src.index("def channel_zone"):src.index("class HueOutput")]
    ns: dict = {}
    exec("from __future__ import annotations\n" + fn, ns)
    cz = ns["channel_zone"]
    assert cz(-1, 1, 6, 4) == (0, 0)      # top-left
    assert cz(1, -1, 6, 4) == (3, 5)      # bottom-right
    assert cz(0.9, 0, 6, 4)[1] == 5       # right-hand lamp -> right column
    assert cz(-0.9, 0, 6, 4)[1] == 0


def test_regions_and_segments():
    import pytest
    from syncbox_wled.regions import LayoutError, SegmentMapper, parse_segments, path_cells, region_cells
    assert region_cells("left", 6, 4) == [0, 6, 12, 18]
    assert region_cells("c4-5 r0-1", 6, 4) == [4, 5, 10, 11]
    assert region_cells("top_right", 6, 4) == [4, 5, 10, 11]
    assert path_cells("top R>L", 6, 4) == [5, 4, 3, 2, 1, 0]
    assert path_cells("right B>T", 6, 4) == [23, 17, 11, 5]
    with pytest.raises(LayoutError):
        region_cells("middle", 6, 4)
    with pytest.raises(LayoutError):
        parse_segments("0-10 top T>B", 50)
    with pytest.raises(LayoutError):
        parse_segments("0-60 top L>R", 50)
    segs = parse_segments("# behind the TV\n0-5 top L>R\n6-9 center  # solid", 10)
    zones = [(c * 40, 0, 0) for r in range(4) for c in range(6)]  # red ramps left->right
    out = SegmentMapper(segs, 10).render(zones, 6, 4)
    reds = [out[i * 3] for i in range(10)]
    assert reds[0] == 0 and reds[5] == 200 and reds[0:6] == sorted(reds[0:6])
    assert reds[6] == reds[9] == 100  # centre = columns 2-3 -> (80+120)/2


def test_room_mapping_matches_ceiling_layout():
    from syncbox_wled.layout import LoopLayout, Mapper
    from syncbox_wled.roommap import RoomRenderer, loop_points, path_leds, sample, to_uv
    room = {"width": 5, "depth": 4, "height": 2.5}
    assert to_uv({"x": 5, "y": 0, "z": 2.5}, room) == (1.0, 0.0)     # front-right ceiling -> top right
    assert to_uv({"x": 0, "y": 4, "z": 2.5}, room) == (0.0, 1.0)     # back-left ceiling -> bottom left
    assert to_uv({"x": 0, "y": 2, "z": 0}, room) == (0.0, 1.0)       # floor lamp on the left -> bottom left
    assert to_uv({"x": 2.5, "y": 1, "z": 1.25}, room) == (0.5, 0.5)
    zones = [(c * 50.0, r * 80.0, 0.0) for r in range(4) for c in range(6)]
    assert sample(zones, 6, 4, 0.0, 0.0) == zones[0] and sample(zones, 6, 4, 1.0, 1.0) == zones[23]
    # seeding the room from the hand-tuned loop gives (nearly) the same strip as the loop mapper
    lay = LoopLayout()
    leds = path_leds(loop_points(lay, room), room)
    assert leds[0][0] == 0 and leds[-1][0] == 276
    a = Mapper(lay, 300).render(zones, 6, 4)
    b = RoomRenderer(leds, 300).render(zones, 6, 4)
    for i in (0, 47, 94, 116, 138, 185, 233, 255):
        assert max(abs(a[i * 3 + k] - b[i * 3 + k]) for k in range(3)) <= 40, i


def test_closed_loop_and_tv_position():
    from syncbox_wled.layout import LoopLayout
    from syncbox_wled.roommap import loop_object, path_leds, path_points, to_uv
    room = {"width": 5, "depth": 4, "height": 2.5}
    obj = loop_object(LoopLayout(), room)
    assert obj["closed"] and len(obj["points"]) == 4 and obj["close_led"] == 276
    leds = path_leds(path_points(obj), room)
    assert leds[0][0] == 0 and leds[-1][0] == 276 and len(leds) == 277
    assert leds[-1][1:] == leds[0][1:]  # loop ends back at corner 1
    # TV moved 1 m left of centre: a lamp right in front of it now samples the middle of the screen
    room_tv = {**room, "tv": {"x": 1.5, "width": 1.2}}
    assert to_uv({"x": 1.5, "y": 1, "z": 1.25}, room_tv) == (0.5, 0.5)
    assert to_uv({"x": 5, "y": 1, "z": 1.25}, room_tv) == (1.0, 0.5)      # far right wall = right edge
    assert 0.25 < to_uv({"x": 0, "y": 1, "z": 1.25}, room_tv)[0] < 0.3   # left wall is closer to the TV


def test_tv_on_any_wall():
    import pytest
    from syncbox_wled.roommap import to_uv
    room = {"width": 5, "depth": 4, "height": 2.5}
    ceil = 2.5
    # TV on the left wall, centred: facing it, the front (plan top) is on your right
    left = {**room, "tv": {"wall": "left", "pos": 2, "width": 1.5}}
    assert to_uv({"x": 0, "y": 0, "z": ceil}, left) == pytest.approx((1.0, 0.0))     # TV wall, front end -> top right
    assert to_uv({"x": 5, "y": 4, "z": ceil}, left) == pytest.approx((0.0, 1.0))     # opposite wall, back end -> bottom left
    # TV on the back wall: mirror image of the front
    back = {**room, "tv": {"wall": "back", "pos": 2.5, "width": 1.5}}
    assert to_uv({"x": 0, "y": 4, "z": ceil}, back) == pytest.approx((1.0, 0.0))
    assert to_uv({"x": 5, "y": 0, "z": 1.25}, back) == pytest.approx((0.0, 0.5))
    # right wall
    right = {**room, "tv": {"wall": "right", "pos": 2, "width": 1.5}}
    assert to_uv({"x": 5, "y": 4, "z": ceil}, right) == pytest.approx((1.0, 0.0))
    # v0.4.2 format still means "front wall at x"
    assert to_uv({"x": 1.5, "y": 1, "z": 1.25}, {**room, "tv": {"x": 1.5, "width": 1}}) == pytest.approx((0.5, 0.5))


def test_tv_angled_in_corner():
    import pytest
    from syncbox_wled.roommap import to_uv
    room = {"width": 4, "depth": 4, "height": 2.5,
            "tv": {"x": 0.5, "y": 0.5, "angle": 135 - 90, "width": 1.2}}  # front-left corner, facing diagonally in
    # straight in front of the TV (along the diagonal) -> centre column; far corner on the ceiling -> bottom
    assert to_uv({"x": 2, "y": 2, "z": 1.25}, room) == pytest.approx((0.5, 0.5))
    assert to_uv({"x": 4, "y": 4, "z": 2.5}, room)[1] == pytest.approx(1.0)
    # the corners either side of the TV mirror each other; facing the TV, front-right is on your right
    ul = to_uv({"x": 4, "y": 0, "z": 1.25}, room)[0]
    ur = to_uv({"x": 0, "y": 4, "z": 1.25}, room)[0]
    assert ul == pytest.approx(1 - ur) and ul > 0.5


def test_tv_guide_matches_parser():
    import json
    from pathlib import Path
    from xml.etree import ElementTree
    from syncbox_wled.regions import parse_segments

    component = Path(__file__).parents[1] / "custom_components" / "syncbox_wled"
    strings = json.loads((component / "strings.json").read_text(encoding="utf8"))
    assert strings == json.loads((component / "translations/en.json").read_text(encoding="utf8"))
    guide = strings["config_subentries"]["wled"]["step"]["segments"]["description"]
    segments = parse_segments(guide.split(chr(96) * 3)[1], 300)
    assert [s.target for s in segments] == ["left B>T", "top L>R", "right T>B", "bottom R>L"]
    assert [i for s in segments for i in range(s.first, s.last + 1)] == list(range(300))
    diagram = " ".join(ElementTree.parse(component / "frontend/segments.svg").getroot().itertext())
    assert all(f"{s.first}-{s.last} {s.target}" in diagram for s in segments)


def test_viewer_and_outline():
    from syncbox_wled.roommap import to_uv, validate_plan, gradient
    room={"width":6,"depth":5,"height":3,"viewer":{"x":4,"y":3},
          "walls":[{"x":0,"y":0},{"x":6,"y":0},{"x":6,"y":3},{"x":0,"y":3}]}
    validate_plan(room)
    assert to_uv({"x":4,"y":3,"z":3}, room) == (0.5,1.0)
    assert to_uv({"x":3,"y":0,"z":1.5},room) == (0.5,0.5)
    assert gradient([1,2,3,4],1,2).cells == (3,4)


def test_closed_ring_and_sampling():
    from syncbox_wled.roommap import ring_source, sample_source, choose_colour
    zones = [(0,0,0), (240,120,60)] + [(0,0,0)]*22
    ring = dict(start=270, reverse=False, axis="horizontal")
    def rgb(i):
        return sample_source(zones, 6, 4, ring_source([0,1], i, 530, ring))
    assert rgb(0) == zones[0] and rgb(265) == zones[1]
    assert abs(rgb(529)[0]-rgb(1)[0]) < .001
    ring.update(axis="around", start=0)
    assert rgb(0)==zones[0] and rgb(265)==zones[1]
    ring.update(axis="vertical", reverse=True)
    assert rgb(0)==zones[0] and rgb(265)==zones[1]
    values = [(80,30,30), (85,30,30), (250,250,250), (255,0,0)]
    assert choose_colour(values, "brightest") == values[2]
    assert choose_colour(values, "vibrant") == values[3]
    assert choose_colour(values, "dominant") == values[1]


def test_frame_calibration_uses_exact_boundaries():
    from syncbox_wled.roommap import ring_source, sample_source
    ring=dict(frame=True, width=2,depth=1,start=0,reverse=False,axis="horizontal",
              breaks=[10,40,70,120])
    zones=[(200,0,0),(0,200,0)]+[(0,0,0)]*22
    def colour(i):
        return sample_source(zones,6,4,ring_source([0,1],i,150,ring))
    assert colour(0)==zones[0] and colour(30)==zones[1]
    assert colour(60)==zones[1] and colour(110)==zones[0]
    ring["reverse"]=True
    assert colour(30)==zones[0] and colour(60)==zones[1]
