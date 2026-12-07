"""scripts/office_manager.py was split into scripts/office/ (#1633): every name that lived there still resolves."""

import ast
import importlib
from pathlib import Path

import pytest

from scripts import office_manager

# Everything the module defined before the split, so other open PRs and scripts keep importing it.
OLD_NAMES = """
IN_PROGRESS IN_REVIEW FAILED RETRIED NEEDS_INFO QUEUE PAUSED FAILED_RESULTS DEFAULT_MAX_WAITING_RUNS DEV_PR_LABELS
PRIORITY DEV_PREFIX DEVELOPERS QUIET_OFF SMALL SMALL_SLOTS NO_FIXED_SLOTS SELF_HOSTED_RUNNER_LABELS IDEA _BUG_TITLE
OFFICE_KINDS ROLE_KINDS _RISKY OFFICE_OPS BOT_AUTHORS HOLD_LABELS _DEPENDS _ISSUE_REF _AREA _CLOSES OPUS _OPUS_TITLE
OPUS_SWEEP GROWTH_ROLES GROWTH_LABELS KIT_BUILT EARNING GROWTH_RECENT _GROWTH_RULES Ticket Plan ticket_from_gh
linked_issues finished growth_role growth_handover growth_slots last_failure breaker_tripped run_ended breaker_window
runs_after _COST spend budget_note read_runs waiting_runs waiting_limit runner_labels missing_labels stranded_runs
stranded_note eligible make_plan dev_slots slots_text small_mode developer_of assign_developers _QUIET _DAYS
quiet_hours queue_counts queued_by pause_expired usage_pause person_lift gh gh_json risky is_bug office_ticket_ok
wants_opus lock_office_ticket issue_commenters issue_touched issue_events last_person_lift run_jobs read_budget main
""".split()


@pytest.mark.parametrize("name", OLD_NAMES)
def test_old_name_still_resolves(name):
    assert hasattr(office_manager, name)


def test_every_name_is_listed():
    assert len(OLD_NAMES) == len(set(OLD_NAMES)) == 91  # the top-level names the file had


PIECES = sorted(p.stem for p in (Path(office_manager.__file__).parent / "office").glob("*.py") if p.stem != "__init__")
# The functions that call gh: they stay in the entry script so tests that patch office_manager.gh reach them.
GH_CALLERS = """
gh gh_json lock_office_ticket issue_commenters issue_touched issue_events last_person_lift run_jobs read_budget main
""".split()


@pytest.mark.parametrize("piece", PIECES)
def test_moved_names_are_the_same_objects(piece):
    module = importlib.import_module(f"office.{piece}")
    moved = [name for name in OLD_NAMES if name in vars(module)]
    assert moved
    for name in moved:
        assert getattr(office_manager, name) is getattr(module, name), name


@pytest.mark.parametrize("piece", PIECES)
def test_pieces_never_call_gh(piece):
    module = importlib.import_module(f"office.{piece}")
    for name in ("gh", "gh_json", "subprocess"):
        assert name not in vars(module), f"office.{piece} has {name}: patches on office_manager would miss it"


def _gh_uses(source: str) -> list[str]:
    """subprocess imports (also aliased or inside a function) and gh/gh_json calls in the source."""
    found = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found += [a.name for a in node.names if a.name.split(".")[0] == "subprocess"]
        elif isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[0] == "subprocess":
            found.append(node.module)
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ("gh", "gh_json"):
            found.append(f"{node.func.id}()")
    return found


@pytest.mark.parametrize("piece", PIECES)
def test_pieces_never_call_gh_in_source(piece):
    path = Path(office_manager.__file__).parent / "office" / f"{piece}.py"
    assert _gh_uses(path.read_text(encoding="utf-8")) == [], f"office.{piece}: patches on office_manager would miss it"


@pytest.mark.parametrize(
    "source",
    [
        "def f():\n    import subprocess\n",
        "import subprocess as sp\n",
        "from subprocess import run\n",
        "def f():\n    return gh_json(['issue', 'list'])\n",
    ],
)
def test_source_scan_catches_hidden_gh_uses(source):
    assert _gh_uses(source)


def test_source_scan_ignores_the_word_in_strings():
    assert _gh_uses('_RISKY = r"shell|subprocess"\nhigh(1)\n') == []


@pytest.mark.parametrize("name", GH_CALLERS)
def test_gh_callers_stay_in_the_entry_script(name):
    assert getattr(office_manager, name).__module__ == office_manager.__name__


def test_pieces_stay_small():
    for path in (Path(office_manager.__file__).parent / "office").glob("*.py"):
        assert len(path.read_text(encoding="utf-8").splitlines()) <= 400, path.name
