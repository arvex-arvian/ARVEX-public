"""The dashboard's "What ARVEX can do" page (#2165): every README group and every bullet in it, from the README
itself. The page was drawn in headless Chrome when this was built (13 cards, 65 abilities, search and Open all)."""

import json
import re
from pathlib import Path

from scripts import abilities_page as ap
from scripts.changelog_parse import BULLET, GROUP

ROOT = Path(__file__).resolve().parents[1]
README = (ROOT / "README.md").read_text(encoding="utf-8")


def test_every_group_and_every_bullet_appears():
    found = ap.groups(README)
    section = ap.section(README)
    names = [GROUP.match(line.strip()).group(2) for line in section if GROUP.match(line.strip())]
    assert [g["name"] for g in found] == names and len(found) >= 13
    labels = [BULLET.match(line).group(1).rstrip(":").strip() for line in section if BULLET.match(line)]
    assert [item["label"] for g in found for item in g["items"]] == labels
    assert all(g["emoji"] and g["says"] and g["items"] for g in found)


def test_markdown_becomes_plain_words():
    assert ap.plain("See [TV.md](docs/TV.md), say **`stop`** now") == "See TV.md, say stop now"


def test_a_small_readme():
    readme = "\n".join([
        "# ARVEX", "", "## What ARVEX can do", "", "Intro.", "", "<details>",
        '<summary><b>🔒 Safety</b>: "guest mode"</summary>', "",
        "- **Guest mode:** a guest voice gets [harmless](x) things only.", "", "</details>", "",
        "## Next", "- **Not:** this", ""])
    item = {"label": "Guest mode", "text": "a guest voice gets harmless things only."}
    assert ap.groups(readme) == [{"emoji": "🔒", "name": "Safety", "says": '"guest mode"', "items": [item]}]
    no_emoji = readme.replace("🔒 Safety", "Smart home")
    assert ap.groups(no_emoji) == [{"emoji": "", "name": "Smart home", "says": '"guest mode"', "items": [item]}]


def test_the_cli_writes_the_json(tmp_path):
    out = tmp_path / "site" / "abilities.json"
    assert ap.main(["--out", str(out)]) == 0
    assert len(json.loads(out.read_text(encoding="utf-8"))["groups"]) == len(ap.groups(README))


def test_a_renamed_heading_or_no_groups_fails_cleanly(tmp_path, capsys):
    out, readme = tmp_path / "abilities.json", tmp_path / "README.md"
    for text, says in (("# ARVEX\n\n## Features\n", "no '## What ARVEX can do' heading"),
                       ("# ARVEX\n\n## What ARVEX can do\n\nNothing yet.\n", "no groups")):
        readme.write_text(text, encoding="utf-8")
        assert ap.main(["--out", str(out), "--readme", str(readme)]) == 1
        assert says in capsys.readouterr().err and not out.exists()


def test_the_page_draws_with_text_only_and_the_refresh_builds_it():
    page = (ROOT / "dashboard" / "abilities.html").read_text(encoding="utf-8")
    assert "innerHTML" not in page and "textContent" in page and 'fetch(`abilities.json' in page
    assert all(word in page for word in ('type="search"', "open-all", "close-all"))
    flow = (ROOT / ".github" / "workflows" / "office-dashboard.yml").read_text(encoding="utf-8")
    assert "cp dashboard/abilities.html site/" in flow
    assert "python3 scripts/abilities_page.py --out site/abilities.json || echo" in flow  # never stops the publish
    assert re.search(r"paths: \[[^\]]*README\.md", flow)  # a README change refreshes the page
    assert 'href="abilities.html"' in (ROOT / "dashboard" / "index.html").read_text(encoding="utf-8")
    gitea = (ROOT / "docs" / "gitea.md").read_text(encoding="utf-8")  # the PC's refresh.ps1 step (no Pages on Gitea)
    assert '"$Repo\\scripts\\abilities_page.py" --out "$Site\\abilities.json"' in gitea
    assert 'Copy-Item "$Repo\\dashboard\\abilities.html" "$Site\\"' in gitea
