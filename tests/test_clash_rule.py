"""The "add a feature without clashes" rule (#1723): one paragraph, word for word, in every role that plans, builds
or reviews code, pointing to the handbook section that really exists."""

import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
AGENTS = ROOT / ".claude" / "agents"
ROLES = ["ai-engineer", "automation-engineer", "backend-developer", "bug-fix-engineer", "devops-engineer",
         "frontend-developer", "integrations-engineer", "ios-developer", "ml-engineer", "performance-engineer",
         "reliability-engineer", "voice-engineer", "prototyper", "tech-lead", "product-manager", "solution-architect",
         "code-reviewer", "approver", "security-reviewer"]
START = "**Adding a feature without clashes (#1723).**"


def paragraph(role: str) -> str:
    lines = (AGENTS / f"{role}.md").read_text(encoding="utf-8").splitlines()
    return next((line for line in lines if line.startswith(START)), "")


def test_every_code_role_has_the_same_paragraph():
    first = paragraph(ROLES[0])
    assert first
    for role in ROLES:
        assert paragraph(role) == first, f"{role}.md: the paragraph is missing or worded differently"
    for part in ("under 200 lines", "one line", "One owner per file", "config.d/", "voice-commands.d/", "changelog.d/"):
        assert part in first


def test_it_points_to_a_section_the_handbook_has_and_claude_md_links_it():
    assert "## 6. Adding a feature without clashes" in (ROOT / "docs" / "engineering-handbook.md").read_text(
        encoding="utf-8")
    claude = (ROOT / "CLAUDE.md").read_text(encoding="utf-8")
    assert "#6-adding-a-feature-without-clashes" in claude and len(claude.splitlines()) < 60
