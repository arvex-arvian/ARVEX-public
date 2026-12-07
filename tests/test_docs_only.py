from scripts.docs_only import docs_only


def test_design_notes_are_docs_only():
    assert docs_only(["docs/design/iphone-app.md", "docs/design/tools.md"])


def test_empty_list_is_not_docs_only():
    assert not docs_only([])
    assert not docs_only(["", "  "])


def test_code_and_workflows_are_not_docs():
    assert not docs_only(["docs/design/a.md", "arvex/server.py"])
    assert not docs_only([".github/workflows/ci.yml"])
    assert not docs_only(["docs/notes.txt"])


def test_renamed_code_counts_through_its_old_path():
    # A rename is passed as both paths, so moving code into docs/ is not docs-only.
    assert not docs_only(["docs/old.md", "arvex/server.py"])


def test_instruction_files_are_not_docs():
    for path in ["CLAUDE.md", "docs/CLAUDE.md", "docs/design/claude.local.md", "docs/AGENTS.md",
                 "docs/.claude/skills/x/SKILL.md", ".claude/agents/approver.md"]:
        assert not docs_only([path]), path


def test_docs_people_copy_commands_from_are_not_docs():
    for path in ["README.md", "CHANGELOG.md", "docs/SETUP_WINDOWS.md", "docs/CONFIGURATION.md",
                 "docs/PRIVACY.md", "docs/TESTING.md", "docs/release-notes.md", "web/README.md"]:
        assert not docs_only([path]), path


def test_risky_folders_and_odd_paths_are_not_docs():
    for path in ["docs/setup/notes.md", "docs/install/x.md", "docs/x/../../arvex/a.md", "docs//a.md"]:
        assert not docs_only([path]), path
