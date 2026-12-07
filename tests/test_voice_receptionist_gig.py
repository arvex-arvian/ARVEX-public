"""The voice receptionist gig pack (#1072): gig text limits and earning rules, the cover, the README.

The webhook kit's own tests are in tests/earning/voice_receptionist/.
"""

import re
import struct
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EARNING = ROOT / "dilshans-requests" / "earning"
PACK = EARNING / "2026-11-24-voice-receptionist-gig"
RESEARCH = EARNING / "2026-11-24-voice-receptionist-launch-research" / "README.md"
KIT_TESTS = ROOT / "tests" / "earning" / "voice_receptionist"


def section(text: str, heading: str) -> str:
    """The text under a bold `**Heading**` line, up to the next bold heading."""
    found = re.search(rf"^\*\*{heading}\*\*.*?\n(.*?)(?=^\*\*[A-Z][^*]+\*\*|\Z)", text, re.M | re.S)
    assert found, heading
    return found.group(1).strip()


def test_gig_fits_fiverr_limits():
    text = (PACK / "gig.md").read_text(encoding="utf-8")
    assert len(section(text, "Title")) <= 80
    tags = [t.strip() for t in re.search(r"^\*\*Tags:\*\* (.+)$", text, re.M).group(1).split(",")]
    assert len(tags) == 5 and all(tags)
    assert len(section(text, "Description")) <= 1200
    prices = re.search(r"^\| Price \(US\$\) \| (\d+) \| (\d+) \| (\d+) \|$", text, re.M).groups()
    assert [int(p) for p in prices] == [80, 220, 500]


def test_gig_follows_the_earning_rules():
    text = (PACK / "gig.md").read_text(encoding="utf-8").split("\n---\n", 1)[1]  # what gets pasted on Fiverr
    assert "AI tools" in text and "I use AI tools in my workflow" in section(text, "Description")
    assert not re.search(r"(?i)claude|anthropic|openai|chatgpt|gemini|arvex|github", text)
    assert "says it is an ai assistant" in text.lower()  # the receptionist discloses AI on every call
    faq = section(text, "FAQ")
    assert "consent" in faq and "belong to you" in faq  # recordings and caller data are the buyer's


def test_buyer_files_name_no_ai_vendor_or_arvex():
    for path in sorted((PACK / "webhook-kit").rglob("*")):
        if path.is_file() and path.suffix in {".md", ".py", ".csv", ".txt", ".example", ""}:
            text = path.read_text(encoding="utf-8")
            assert not re.search(r"(?i)claude|anthropic|openai|arvex|github\.com", text), path.name


def test_sample_phone_numbers_are_fictional_555_numbers():
    files = [*KIT_TESTS.glob("*.py"), *(PACK / "webhook-kit").rglob("*.md"), PACK / "webhook-kit" / ".env.example"]
    for path in files:
        for number in re.findall(r"\+?\d[\d -]{5,}\d", path.read_text(encoding="utf-8")):
            digits = re.sub(r"\D", "", number)
            if len(digits) >= 7 and not re.fullmatch(r"20\d{6}", digits):  # dates such as 20251103 are fine
                assert "555" in digits, f"{path.name}: {number}"


def test_cover_is_the_picked_png_at_1280x769():
    data = (PACK / "cover.png").read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    assert struct.unpack(">II", data[16:24]) == (1280, 769)
    assert data == (EARNING / "round-2" / "gigs" / "offer2-cover-FINAL.png").read_bytes()


def test_readme_links_research_names_the_swap_and_counts_the_tests():
    readme = (PACK / "README.md").read_text(encoding="utf-8")
    assert "](../2026-11-24-voice-receptionist-launch-research/README.md)" in readme
    assert RESEARCH.is_file() and "launch-research-template.md" in RESEARCH.read_text(encoding="utf-8")
    assert "gig G" in readme and "never an 8th" in readme
    assert "Tested with:" in readme
    total = int(re.search(r"^(\d+) tests in `tests/earning/voice_receptionist/`", readme, re.M).group(1))
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider", str(KIT_TESTS)],
        cwd=ROOT, capture_output=True, text=True, timeout=300)
    found = re.search(r"^(\d+) tests? collected", done.stdout, re.M)
    assert found is not None, done.stdout[-2000:] + done.stderr[-1000:]
    assert int(found.group(1)) == total
