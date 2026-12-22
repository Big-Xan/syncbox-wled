"""Following one sync box when several broadcast."""
from syncbox_wled.sources import MAX_SOURCES, TAKEOVER_AFTER, SourceFilter

A, B = "10.0.0.1", "10.0.0.2"


def test_first_box_is_kept_while_two_interleave():
    f = SourceFilter()
    assert [f.accept(ip, i / 30) for i, ip in enumerate([A, B] * 50)] == [True, False] * 50


def test_short_dropout_keeps_the_box_long_silence_switches():
    f = SourceFilter()
    assert f.accept(A, 0)
    assert not f.accept(B, 25)  # the box's own ~20 s reconnect
    assert f.accept(A, 26)
    assert not f.accept(B, 26 + TAKEOVER_AFTER)
    assert f.accept(B, 26 + TAKEOVER_AFTER + 1)
    assert not f.accept(A, 26 + TAKEOVER_AFTER + 2)


def test_box_ip_setting_never_switches():
    f = SourceFilter(B)
    assert not f.accept(A, 0) and not f.accept(A, 1000) and f.accept(B, 1001)


def test_rates_and_bounded_memory():
    f = SourceFilter(A)
    for i in range(30):
        f.accept(A, i / 30)
    f.accept(B, 1)
    f.update_rates(1.0)
    assert [(s["ip"], s["followed"], s["rate_per_s"]) for s in f.describe(1)] == [(A, True, 30.0), (B, False, 1.0)]
    for i in range(100):
        f.accept(f"10.1.0.{i}", 2 + i)
    assert len(f.describe(200)) <= MAX_SOURCES
