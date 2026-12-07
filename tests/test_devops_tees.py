"""Checks for the DevOps tees listings and preview (issue #1085).

Content only: the listings stay within the site limits, name no brands or ARVEX, match the
preview data, and the preview page makes no network calls.
"""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
TEES = ROOT / "dilshans-requests" / "earning" / "2026-10-29-devops-tees"
RESEARCH = ROOT / "dilshans-requests" / "earning" / "2026-10-29-devops-tees-launch-research" / "README.md"

AI_LINE = "Designed with help from AI tools."
# Brand, product and office names that must never appear in designs, titles, tags or descriptions.
BANNED = [
    "aws", "amazon", "azure", "microsoft", "google", "gcp", "docker", "kubernetes", "k8s", "helm",
    "terraform", "hashicorp", "ansible", "jenkins", "git", "github", "gitlab", "linux", "ubuntu",
    "red hat", "nginx", "grafana", "prometheus", "datadog", "pagerduty", "slack", "python", "yaml",
    "arvex", "claude", "anthropic", "openai", "chatgpt",
]
BANNED_RE = re.compile(r"\b(" + "|".join(re.escape(b) for b in BANNED) + r")\b", re.IGNORECASE)


def load_tees():
    text = (TEES / "tees.js").read_text(encoding="utf-8")
    return json.loads(text[text.index("= [") + 2:text.rindex("]") + 1])


def test_banned_name_scan_catches_brands():
    # Guards the scan itself: without it, the listing checks below would pass on anything.
    assert BANNED_RE.search("Funny Docker Whale Tee")
    assert BANNED_RE.search("tags: devops, k8s")
    assert BANNED_RE.search("made by ARVEX")
    assert not BANNED_RE.search("legit digital tee")


def test_twenty_designs_numbered_in_order():
    tees = load_tees()
    assert [t["n"] for t in tees] == list(range(1, 21))
    assert len({t["slogan"] for t in tees}) == 20


def test_listings_stay_within_site_limits():
    for t in load_tees():
        tp, rb = t["teepublic"], t["redbubble"]
        for site in (tp, rb):
            assert 0 < len(site["title"]) <= 50, t["n"]
            assert site["description"].endswith(AI_LINE), t["n"]
            assert all(tag and tag == tag.strip() for tag in site["tags"]), t["n"]
        assert tp["mainTag"] and len(tp["tags"]) == 9, t["n"]
        assert tp["mainTag"] not in tp["tags"], t["n"]
        assert len(rb["tags"]) == 12 and len(set(rb["tags"])) == 12, t["n"]


def test_no_brand_or_office_names_in_listing_text():
    for name in ("listings.md", "tees.js"):
        hits = BANNED_RE.findall((TEES / name).read_text(encoding="utf-8"))
        assert not hits, (name, hits)
    for t in load_tees():
        assert "http" not in json.dumps(t).lower(), t["n"]


def test_listings_md_matches_the_preview_data():
    md = (TEES / "listings.md").read_text(encoding="utf-8")
    for t in load_tees():
        tp, rb = t["teepublic"], t["redbubble"]
        entry = md.split(f"## {t['n']:02d}. {t['slogan']}\n", 1)
        assert len(entry) == 2, t["n"]
        body = entry[1].split("\n## ", 1)[0]
        for line in (
            f"Art: {t['art']}",
            f"- Title: {tp['title']}",
            f"- Main tag: {tp['mainTag']}",
            f"- Supporting tags: {', '.join(tp['tags'])}",
            f"- Description: {tp['description']}",
            f"- Title: {rb['title']}",
            f"- Tags: {', '.join(rb['tags'])}",
            f"- Description: {rb['description']}",
        ):
            assert line + "\n" in body, (t["n"], line)


def test_preview_makes_no_network_calls():
    html = (TEES / "preview.html").read_text(encoding="utf-8")
    csp = re.search(r"http-equiv=\"Content-Security-Policy\" content=\"([^\"]+)\"", html).group(1)
    assert "default-src 'none'" in csp  # also covers connect-src: no fetch, XHR or WebSocket
    assert "http" not in csp and "*" not in csp
    assert not re.search(r"(src|href)=\"(https?:)?//", html)
    script_srcs = re.findall(r"<script[^>]*src=\"([^\"]+)\"", html)
    assert script_srcs == ["tees.js", "preview.js"]
    assert "<script>" not in html  # the CSP blocks inline scripts anyway
    js = (TEES / "preview.js").read_text(encoding="utf-8")
    for word in ("fetch(", "XMLHttpRequest", "WebSocket", "sendBeacon", "EventSource", ".innerHTML", "http"):
        assert word not in js, word


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_png_pairing_never_guesses():
    js = (TEES / "preview.js").read_text(encoding="utf-8")
    fn = re.search(r"  function matchFiles\(files\) \{.*?\n  \}\n", js, re.S).group(0)
    script = (
        "const prints = new Map(Array.from({length: 20}, (_, i) => [i + 1, []]));\n"
        + fn
        + "const names = JSON.parse(process.argv[1]);\n"
        "const r = matchFiles(names.map((name) => ({name})));\n"
        "console.log(JSON.stringify({m: [...r.byNumber].map(([n, f]) => [n, f.name]), u: r.unmatched}));\n"
    )
    names = ["05.png", "05-dark.png", "tee-v2-07.png", "ship-it.png", "21.png", "00.png", "12.PNG"]
    out = subprocess.run(
        ["node", "-e", script, json.dumps(names)], capture_output=True, text=True, check=True, timeout=30
    )
    result = json.loads(out.stdout)
    assert result["m"] == [[5, "05.png"], [7, "tee-v2-07.png"], [12, "12.PNG"]]
    assert result["u"] == ["05-dark.png", "ship-it.png", "21.png", "00.png"]


def test_style_pick_is_an_open_item():
    assert "Style: pending Dilshan" in (TEES / "README.md").read_text(encoding="utf-8")
    assert "Style: pending Dilshan" in (TEES / "preview.html").read_text(encoding="utf-8")


def test_schedule_is_one_design_a_day_per_site_with_blank_dates():
    readme = (TEES / "README.md").read_text(encoding="utf-8")
    rows = [line.split("|")[1:-1] for line in readme.splitlines() if re.match(r"\| \d+ \|", line)]
    assert [int(r[0]) for r in rows] == list(range(1, 21))
    assert all(r[1].strip() == "" for r in rows), "start date stays blank until the style pick"
    for column in (2, 3):
        numbers = [re.match(r" #(\d\d) ", r[column]).group(1) for r in rows]
        assert sorted(numbers) == [f"{n:02d}" for n in range(1, 21)]


def test_launch_research_page_is_linked_and_tagged():
    readme = (TEES / "README.md").read_text(encoding="utf-8")
    assert "../2026-10-29-devops-tees-launch-research/README.md" in readme
    research = RESEARCH.read_text(encoding="utf-8")
    for heading in ("## 1. Audience", "## 2. Region and country", "## 3. Peak posting times", "## 4. Decision"):
        assert heading in research
    assert "estimate" in research.lower()
