"""The Flow page driver (#1109) against a fake page: no Chrome, no Playwright, no Flow, no credits."""

import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest

from arvex.youtube import flow
from arvex.youtube.flow_driver import SEL, PlaywrightFlowDriver, flow_url_ok

FLOW = "https://labs.google/fx/tools/flow/project/abc"


class Loc:
    def __init__(self, page, sel):
        self.page, self.sel = page, sel

    @property
    def first(self):
        return self

    async def count(self):
        if self.sel == SEL["video"]:
            return self.page.videos
        return 1 if self.sel in self.page.present else 0

    async def inner_text(self, timeout=None):
        if self.sel not in self.page.present:
            raise TimeoutError("no such element")
        return self.page.texts.get(self.sel, "")

    async def all_inner_texts(self):
        return list(self.page.dialogs) if self.sel == SEL["dialog"] else []

    async def get_attribute(self, name, timeout=None):
        return self.page.labels.get(self.sel)

    async def click(self, timeout=None):
        self.page.clicks.append(self.sel)
        if self.sel == SEL["generate"] and self.page.makes_video:
            self.page.videos += 1

    async def fill(self, text, timeout=None):
        self.page.filled.append(text)

    async def set_input_files(self, path, timeout=None):
        self.page.files.append(path)


class FakePage:
    def __init__(self):
        self.url = "about:blank"
        self.goto_url = FLOW
        self.present = {SEL[k] for k in SEL if k not in ("signin", "download_720", "dialog")} | {SEL["dialog"]}
        self.texts = {SEL["credits"]: "50 credits", SEL["cost"]: "Generate 10", SEL["body"]: "Flow"}
        self.labels: dict = {}
        self.dialogs: list[str] = []
        self.clicks: list[str] = []
        self.filled: list[str] = []
        self.files: list[str] = []
        self.videos = 0
        self.makes_video = True
        self.save_error: Exception | None = None
        self.closed = False

    def is_closed(self):
        return self.closed

    async def goto(self, url, **kwargs):
        self.url = self.goto_url

    def locator(self, sel):
        return Loc(self, sel)

    @asynccontextmanager
    async def expect_download(self, timeout=None):
        async def value():
            async def save_as(path):
                if self.save_error:
                    raise self.save_error
                open(path, "wb").write(b"mp4data")
            return SimpleNamespace(save_as=save_as)
        yield SimpleNamespace(value=value())


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t

    async def sleep(self, seconds):
        self.t += seconds


def driver_for(page):
    clock = Clock()

    async def connect():
        return object(), page

    return PlaywrightFlowDriver(connect, sleep=clock.sleep, clock=clock)


def opened(page=None):
    page = page or FakePage()
    d = driver_for(page)
    asyncio.run(d.open())
    return d, page


def clips(tmp_path):
    c = tmp_path / "short" / "clips"
    c.mkdir(parents=True)
    return c


@pytest.mark.parametrize("url,ok", [
    ("https://labs.google/fx/tools/flow", True),
    ("https://labs.google/fx/tools/flow/project/1", True),
    ("https://labs.google/fx/en/tools/flow/project/1", True),
    ("https://labs.google/fx/tools/flowers", False),
    ("https://labs.google/fx/tools/whisk", False),
    ("http://labs.google/fx/tools/flow", False),
    ("https://labs.google.evil.com/fx/tools/flow", False),
    ("https://evil.com/labs.google/fx/tools/flow", False),
    ("https://accounts.google.com/signin", False),
])
def test_only_the_flow_pages_count(url, ok):
    assert flow_url_ok(url) is ok


# --- reading ------------------------------------------------------------------------------------------------------

def test_it_reads_the_credits_and_the_cost():
    d, page = opened()
    page.texts[SEL["credits"]] = "1,250 AI credits"
    assert asyncio.run(d.credits_left()) == 1250
    assert asyncio.run(d.clip_cost("lite")) == 10
    assert set(page.clicks) <= {SEL[k] for k in ("settings", "model_lite", "seconds_8", "ratio_916", "outputs_1",
                                                 "mode_text")}


def test_credits_that_cant_be_read_are_a_page_change_not_a_guess():
    d, page = opened()
    page.texts[SEL["credits"]] = "no number here"
    with pytest.raises(flow.FlowPageChanged):
        asyncio.run(d.credits_left())
    page.present.discard(SEL["credits"])
    with pytest.raises(flow.FlowPageChanged):
        asyncio.run(d.credits_left())


def test_a_cost_that_cant_be_read_is_cost_unread():
    d, page = opened()
    page.texts[SEL["cost"]] = "Generate"
    with pytest.raises(flow.FlowCostUnread):
        asyncio.run(d.clip_cost("lite"))
    with pytest.raises(flow.FlowCostUnread):
        asyncio.run(d.clip_cost("quality"))  # only Lite is set up: never a dearer model


# --- stops, and nothing is clicked --------------------------------------------------------------------------------

def test_the_google_sign_in_page_is_signed_out_and_nothing_is_touched():
    page = FakePage()
    page.goto_url = "https://accounts.google.com/v3/signin/identifier"
    with pytest.raises(flow.FlowSignedOut):
        asyncio.run(driver_for(page).open())
    assert page.clicks == [] and page.filled == []


def test_a_sign_in_button_on_flow_is_signed_out():
    page = FakePage()
    page.present.add(SEL["signin"])
    with pytest.raises(flow.FlowSignedOut):
        asyncio.run(driver_for(page).open())


def test_a_redirect_off_flow_stops_the_run():
    page = FakePage()
    page.goto_url = "https://example.com/"
    with pytest.raises(flow.FlowPageChanged):
        asyncio.run(driver_for(page).open())


def test_a_page_that_wont_load_is_unreachable():
    page = FakePage()

    async def boom(url, **kwargs):
        raise TimeoutError("slow")

    page.goto = boom
    with pytest.raises(flow.FlowUnreachable):
        asyncio.run(driver_for(page).open())


@pytest.mark.parametrize("text", ["Upgrade to get more credits", "Add credits", "Payment required",
                                  "Subscribe to AI Pro"])
def test_a_payment_dialog_stops_the_run_without_a_click(tmp_path, text):
    d, page = opened()
    page.dialogs = [text]
    with pytest.raises(flow.FlowPaidDialog):
        asyncio.run(d.make_clip("a car", 8, None, clips(tmp_path) / "shot-01.mp4", 60))
    assert page.clicks == [] and page.filled == []


def test_a_button_whose_own_text_mentions_payment_is_not_pressed(tmp_path):
    d, page = opened()
    page.texts[SEL["generate"]] = "Upgrade to generate"
    with pytest.raises(flow.FlowPaidDialog):
        asyncio.run(d.make_clip("a car", 8, None, clips(tmp_path) / "shot-01.mp4", 60))
    assert SEL["generate"] not in page.clicks


def test_a_human_check_stops_the_run_and_nothing_is_tried(tmp_path):
    d, page = opened()
    page.texts[SEL["body"]] = "We detected unusual activity from your network"
    with pytest.raises(flow.FlowHumanCheck):
        asyncio.run(d.make_clip("a car", 8, None, clips(tmp_path) / "shot-01.mp4", 60))
    assert page.clicks == []


def test_a_page_closed_mid_run_stops_it_and_never_presses_generate_again(tmp_path):
    d, page = opened()
    page.closed = True  # "stop the browser"
    with pytest.raises(flow.FlowPageChanged):
        asyncio.run(d.make_clip("a car", 8, None, clips(tmp_path) / "shot-01.mp4", 60))
    assert page.clicks == []


# --- making a clip ------------------------------------------------------------------------------------------------

def test_a_clip_is_one_generate_press_and_one_download_saved_in_clips(tmp_path):
    d, page = opened()
    out = clips(tmp_path) / "shot-01.mp4"
    asyncio.run(d.make_clip("a red car at night", 8, None, out, 60))
    assert page.clicks.count(SEL["generate"]) == 1
    assert page.clicks.count(SEL["download"]) == 1
    assert page.filled == ["a red car at night"] and page.files == []
    assert out.read_bytes() == b"mp4data" and not list(out.parent.glob("*.part"))
    assert SEL["mode_text"] in page.clicks and SEL["mode_frames"] not in page.clicks


def test_a_start_image_in_clips_is_set_on_the_one_file_input(tmp_path):
    d, page = opened()
    c = clips(tmp_path)
    frame = c / "shot-01-last.png"
    frame.write_bytes(b"png")
    asyncio.run(d.make_clip("a car", 8, frame, c / "shot-02.mp4", 60))
    assert page.files == [str(frame.resolve())] and SEL["mode_frames"] in page.clicks


def test_a_start_image_outside_clips_is_refused_before_anything_is_pressed(tmp_path):
    d, page = opened()
    c = clips(tmp_path)
    (tmp_path / "secret.png").write_bytes(b"x")
    for bad in (tmp_path / "secret.png", c / ".." / "secret.png", c / "missing.png", c / "frame.jpg"):
        (c / "frame.jpg").write_bytes(b"x")
        with pytest.raises(flow.FlowClipFailed):
            asyncio.run(d.make_clip("a car", 8, bad, c / "shot-02.mp4", 60))
    assert page.files == [] and SEL["generate"] not in page.clicks


def test_a_link_in_clips_pointing_out_is_refused(tmp_path):
    d, page = opened()
    c = clips(tmp_path)
    (tmp_path / "secret.png").write_bytes(b"x")
    link = c / "shot-01-last.png"
    try:
        link.symlink_to(tmp_path / "secret.png")
    except OSError:
        pytest.skip("no symlinks here")
    with pytest.raises(flow.FlowClipFailed):
        asyncio.run(d.make_clip("a car", 8, link, c / "shot-02.mp4", 60))
    assert page.files == []


def test_a_clip_is_only_saved_inside_a_clips_folder_as_mp4(tmp_path):
    d, page = opened()
    (tmp_path / "other").mkdir()
    for bad in (tmp_path / "other" / "shot-01.mp4", clips(tmp_path) / "shot-01.exe"):
        with pytest.raises(flow.FlowClipFailed):
            asyncio.run(d.make_clip("a car", 8, None, bad, 60))
    with pytest.raises(flow.FlowClipFailed):
        asyncio.run(d.make_clip("a car", 6, None, tmp_path / "short" / "clips" / "shot-01.mp4", 60))
    assert page.clicks == []


def test_a_clip_that_never_appears_times_out_after_one_generate_press(tmp_path):
    d, page = opened()
    page.makes_video = False
    with pytest.raises(flow.FlowClipTimeout):
        asyncio.run(d.make_clip("a car", 8, None, clips(tmp_path) / "shot-01.mp4", 30))
    assert page.clicks.count(SEL["generate"]) == 1


def test_an_error_shown_by_flow_is_a_failed_clip_after_one_generate_press(tmp_path):
    d, page = opened()
    page.makes_video = False
    page.texts[SEL["body"]] = "Something went wrong. Try again"
    with pytest.raises(flow.FlowClipFailed):
        asyncio.run(d.make_clip("a car", 8, None, clips(tmp_path) / "shot-01.mp4", 600))
    assert page.clicks.count(SEL["generate"]) == 1


def test_a_failed_download_leaves_no_partial_file(tmp_path):
    d, page = opened()
    page.save_error = OSError("disk full")
    out = clips(tmp_path) / "shot-01.mp4"
    with pytest.raises(flow.FlowClipFailed):
        asyncio.run(d.make_clip("a car", 8, None, out, 60))
    assert not out.exists() and not list(out.parent.glob("*.part"))


def test_only_listed_buttons_can_be_pressed():
    d, page = opened()
    with pytest.raises(flow.FlowPageChanged):
        asyncio.run(d._press("signin"))
    assert page.clicks == []
