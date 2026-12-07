"""#2218: files built from config.d/ are never union merged, so a clash is a real conflict fixed by running the
build, never a quietly mixed file; and the built example sets each setting once."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_built_config_files_are_not_union_merged():
    rules = [line.split() for line in (ROOT / ".gitattributes").read_text(encoding="utf-8").splitlines()
             if line.strip() and not line.startswith("#")]
    for built in (".env.example", "docs/CONFIGURATION.md"):
        assert not any(r[0] == built and "merge=union" in r[1:] for r in rules), built


def test_each_setting_appears_once_in_the_fragments():
    seen: dict[str, str] = {}
    for fragment in sorted((ROOT / "config.d").glob("*.env")):
        for line in fragment.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                name = line.split("=", 1)[0].strip()
                assert name not in seen, f"{name} is set in {seen[name]} and again in {fragment.name}"
                seen[name] = fragment.name
