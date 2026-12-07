"""The sand show's timeline (#1719 part C1): the route order, sleep as the reverse, solo play and the face."""

import pytest

from arvex.skills._sand_model import SandModel, catmull
from arvex.skills._sand_route import load_route, show_model

ALL = {"LAP", "LEN", "BOT", "DLAP", "ACER", "TOP"}


@pytest.fixture
def cfg():
    loaded = load_route()
    assert loaded is not None
    return loaded


def screens(model):
    return [s["screen"] for s in model.segs]


def test_wake_runs_from_lap_to_the_face_on_top(cfg):
    m = SandModel(cfg, "wake", "TOP", ALL)
    assert screens(m) == ["LAP", "LEN", "BOT", "DLAP", "ACER", "TOP"]
    assert m.head(0.01)[0] == "LAP" and m.head(m.t_travel1 - 0.01)[0] == "TOP"
    assert m.face_at == pytest.approx(9.8)  # the sum of the steps' durations
    assert m.k(m.face_at - 0.1) == 0.0 and m.k(m.face_at + m.gather) == 1.0
    assert m.total > m.t_flash > m.face_at


def test_sleep_is_the_exact_reverse_and_ends_on_lap(cfg):
    wake, sleep = SandModel(cfg, "wake", "TOP", ALL), SandModel(cfg, "sleep", "TOP", ALL)
    assert screens(sleep) == list(reversed(screens(wake)))
    assert sleep.segs[-1]["pts"][-1] == wake.segs[0]["pts"][0]  # ends where the wake begins
    assert sleep.head(sleep.t_travel1 - 0.01)[0] == "LAP"
    assert sleep.k(0.0) == 1.0 and sleep.k(sleep.t_travel0) == 0.0  # the face breaks up, then the sand leaves
    assert sleep.face_at == 0.0  # nothing to time on sleep
    assert sleep.t_travel1 - sleep.t_travel0 == pytest.approx(9.8 / 1.9)  # faster, as approved


def test_solo_on_dilshan_skips_the_private_screens_and_keeps_the_face_on_top(cfg):
    m = SandModel(cfg, "wake", "TOP", {"BOT", "TOP", "ACER", "DLAP"})
    assert screens(m) == ["BOT", "DLAP", "ACER", "TOP"]
    assert m.face_at == pytest.approx(6.7)


def test_solo_on_private_forms_the_face_on_lap(cfg):
    m = SandModel(cfg, "wake", "LAP", {"LAP", "LEN"})
    assert screens(m) == ["LAP", "LEN", "LAP"]
    assert m.segs[-1]["pts"] == cfg["shows"]["wake"]["path"][-1]["pts"]  # the face step, moved to LAP


def test_no_face_on_this_pc_drops_the_face_step(cfg):
    m = SandModel(cfg, "wake", None, {"BOT", "ACER"})
    assert screens(m) == ["BOT", "ACER"]
    assert m.face_at == 0.0 and m.k(100.0) == 0.0 and m.flash(m.total - 0.01) == 0.0
    assert m.total == pytest.approx(m.t_travel1 + m.tail)


def test_the_route_file_is_not_changed_by_a_model(cfg):
    before = repr(cfg)
    SandModel(cfg, "sleep", "LAP", {"LAP", "LEN"})
    assert repr(cfg) == before


def first_last(model, sid):
    times = [(s["t0"], s["t1"]) for s in model.segs if s["screen"] == sid]
    return times[0][0], times[-1][1]


def test_joined_wake_takes_lap_and_len_down_once_the_sand_has_left(cfg):
    m = show_model(cfg, "wake", (), True)
    assert m.span("LAP") == (pytest.approx(-0.3), pytest.approx(first_last(m, "LAP")[1] + 1.0))
    assert m.span("LEN")[1] == pytest.approx(4.1)  # LEN's sand ends at 3.1 s, its grains a second later
    bot_on, _ = m.span("BOT")
    assert bot_on == pytest.approx(3.1 - 0.3)  # DILSHAN's first window comes up just before its sand
    assert m.span("TOP") == (pytest.approx(first_last(m, "TOP")[0] - 0.3), m.total)  # the face stays to the end


def test_joined_sleep_keeps_lap_and_len_hidden_until_the_sand_is_near(cfg):
    m = show_model(cfg, "sleep", (), True)
    for sid in ("LEN", "LAP"):
        first, last = first_last(m, sid)
        assert m.span(sid) == (pytest.approx(first - 0.3), pytest.approx(last + 1.0))
        assert first > 3.0  # hidden for seconds while the sand is on DILSHAN
    top_last = first_last(m, "TOP")[1]
    assert m.span("TOP") == (0.0, pytest.approx(top_last + 1.0))  # the face from the start, down once its sand left
    assert top_last + 1.0 < m.total - 3.0  # TOP isn't left black while the sand runs on to LAP


def test_a_screen_without_sand_never_shows(cfg):
    m = SandModel(cfg, "wake", None, {"BOT", "ACER"})
    assert m.span("TOP") is None and m.span("LAP") is None


def test_solo_face_on_lap_stays_up_to_the_end(cfg):
    m = SandModel(cfg, "wake", "LAP", {"LAP", "LEN"})
    assert m.span("LAP") == (pytest.approx(-0.3), m.total)


def test_catmull_passes_through_the_ends():
    pts = [[0.0, 0.0], [0.5, 1.0], [1.0, 0.0]]
    assert catmull(pts, 0.0) == pytest.approx((0.0, 0.0))
    assert catmull(pts, 1.0) == pytest.approx((1.0, 0.0))
    assert catmull([[0.2, 0.3]], 0.5) == (0.2, 0.3)
