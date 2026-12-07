"""Air Drums sound (#1278): the page uses sound.js, samples only by plain file name, and no samples ship without a
licence row. The sound itself was checked in headless Chrome on PRIVATE (no node here)."""

from pathlib import Path

DRUMS = Path(__file__).resolve().parents[1] / "prototypes" / "air-drums"


def test_the_page_loads_the_sound_module_and_has_no_old_synth():
    page = (DRUMS / "index.html").read_text(encoding="utf-8")
    assert '<script src="sound.js"></script>' in page and "drumSound.pedal" in page
    assert "noiseBuf" not in page and "createOscillator" not in page


def test_the_sound_module_covers_the_checklist():
    js = (DRUMS / "sound.js").read_text(encoding="utf-8")
    for needed in ('latencyHint: "interactive"', "Math.pow", "wires", "choke", "pedal", "samples/manifest.json"):
        assert needed in js
    assert r"/^[\w.-]+\.(wav|ogg|mp3)$/" in js  # a manifest can't point outside samples/


def test_every_shipped_sample_has_a_licence_row():
    folder = DRUMS / "samples"
    notes = (folder / "SAMPLES.md").read_text(encoding="utf-8")
    for audio in [*folder.glob("*.wav"), *folder.glob("*.ogg"), *folder.glob("*.mp3")]:
        assert f"| {audio.name} |" in notes, f"{audio.name} has no source and licence row"
