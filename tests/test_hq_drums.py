"""HQ's DRUMS tab (#2168): a card that says how to open the drum studio on the PC, and "open HQ drums". The camera
never starts from HQ, and the tab links nowhere: drum_studio.py opens the page as a file, not from ARVEX's server."""

from pathlib import Path

from arvex.skills.hq import HqSkill, hq_tab

HQ = Path(__file__).resolve().parents[1] / "dashboard" / "hq"
DRUMS = (HQ / "hq-drums.js").read_text(encoding="utf-8")


def test_the_tab_is_on_the_page_with_its_view_and_script():
    page = (HQ / "index.html").read_text(encoding="utf-8")
    assert '<button data-t="drums">DRUMS</button>' in page and '<div id="v-drums" class="view">' in page
    assert page.index('src="hq-drums.js"') < page.index('src="hq.js"')
    assert '"drums"' in (HQ / "hq-core.js").read_text(encoding="utf-8")
    assert 'drums:"v-drums"' in (HQ / "hq.js").read_text(encoding="utf-8")


def test_it_links_nowhere_and_never_starts_a_camera():
    # #2123 removed ARVEX's /drums/ route, so a link from HQ would open nothing (and https can't link to file://)
    for word in ("/drums/", "127.0.0.1", "href", "window.open", "location", "getUserMedia", "mediaDevices", "fetch(",
                 "innerHTML"):
        assert word not in DRUMS, word


def test_open_hq_drums_by_voice_but_drum_studio_alone_stays_with_its_skill():
    assert hq_tab("HQ drums") == ("drums", True)
    assert hq_tab("office drum studio") == ("drums", True)
    assert hq_tab("drums")[1] is False  # alone, "open drum studio" opens the studio itself (drum_studio.py)
    skill = HqSkill()
    assert skill.match("open HQ drums") and skill.match("show the office drum studio")
    for alone in ("open drum studio", "open drums", "show the drum studio"):
        assert skill.match(alone) is None, alone


def test_the_card_gives_the_drum_studio_phrase_and_says_it_opens_on_the_pc_only():
    assert '"\\"ARVEX, open drum studio\\""' in DRUMS
    assert "opens on the PC running ARVEX" in DRUMS and "Not from a phone or another computer" in DRUMS
