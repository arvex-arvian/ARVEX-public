"""Office status: "did the office come back?" from the boot check's file (#1519). No network, a fake boot time."""

import json
from datetime import datetime, timedelta, timezone

import pytest

from arvex.skills import SkillContext, discover
from arvex.skills._office_status_boot import BOOT_CHECK_FILE, NOT_CHECKED, boot_line, read_boot_line
from arvex.skills.office_status import OfficeStatusSkill

BOOT = datetime(2026, 11, 21, 6, 0, tzinfo=timezone.utc)


def booted():
    return BOOT.timestamp()


def write(tmp_path, failing=(), total=9, boot_at=BOOT, raw=None, **more):
    data = {"boot_at": boot_at.isoformat(), "checked_at": (BOOT + timedelta(minutes=9)).isoformat(),
            "laptop": "office", "total": total, "failing": list(failing), **more}
    (tmp_path / BOOT_CHECK_FILE).write_text(raw if raw is not None else json.dumps(data), encoding="utf-8")


@pytest.mark.parametrize("failing, total, line", [
    ([], 9, "All nine office parts on this PC are back."),
    ([], 1, "The office part on this PC is back."),
    (["docker"], 9, "One part on this PC is not back: Docker."),
    (["runner:DILSHAN-3", "docker"], 9, "Two parts on this PC are not back: runner DILSHAN-3 and Docker."),
    (["hq-refresh", "watch-feed", "rc-session"], 9,
     "Three parts on this PC are not back: the HQ refresh, the watch feed and the Claude session."),
    (["gitea", "made-up", "runner:bad name"], 9, "Three parts on this PC are not back: Gitea and two other parts."),
    (["something"], 9, "One part on this PC is not back: one other part."),
    (["office-alarm", "merge-queue"], 12, "Two parts on this PC are not back: the office alarm and the merge queue."),
])
def test_the_three_line_shapes(failing, total, line):
    assert boot_line(failing, total) == line


def test_at_most_five_parts_are_named():
    keys = ["gitea", "docker", "delivery-lead", "hq-refresh", "watch-feed", "claude-app", "rc-session"]
    assert boot_line(keys, 9) == ("Seven parts on this PC are not back: Gitea, Docker, the Delivery Lead, "
                                  "the HQ refresh, the watch feed and two other parts.")


def test_reads_the_file_from_since_the_boot(tmp_path):
    write(tmp_path, ["docker"])
    assert read_boot_line(tmp_path, booted) == "One part on this PC is not back: Docker."


def test_a_check_a_minute_off_the_boot_still_counts(tmp_path):
    write(tmp_path, boot_at=BOOT - timedelta(minutes=1))
    assert read_boot_line(tmp_path, booted) == "All nine office parts on this PC are back."


def test_runners_the_sign_in_check_couldnt_see_are_said_not_counted(tmp_path):
    write(tmp_path, total=10, unchecked=["runner:DILSHAN-2", "runner:DILSHAN-3"])
    assert read_boot_line(tmp_path, booted) == ("All ten office parts on this PC are back. "
                                                "I can't see the runners without administrator rights.")
    write(tmp_path, ["docker"], total=10, unchecked=["runner:DILSHAN-2"])
    assert read_boot_line(tmp_path, booted) == ("One part on this PC is not back: Docker. "
                                                "I can't see the runners without administrator rights.")


@pytest.mark.parametrize("kwargs", [
    {"boot_at": BOOT - timedelta(hours=5)},  # all PASS, but from before the last restart
    {"raw": ""}, {"raw": "{not json"}, {"raw": "[]"}, {"raw": '{"boot_at": "2026-11-21T06:00:00+00:00"}'},
    {"raw": json.dumps({"boot_at": "2026-11-21T06:00:00", "total": 9, "failing": []})},  # no time zone
    {"raw": json.dumps({"boot_at": BOOT.isoformat(), "total": 1, "failing": ["a", "b"]})},
    {"raw": json.dumps({"boot_at": BOOT.isoformat(), "total": True, "failing": []})},
    {"raw": json.dumps({"boot_at": BOOT.isoformat(), "total": 9, "failing": [1]})},
    {"raw": json.dumps({"boot_at": None, "total": 9, "failing": []})},
    {"unchecked": "runner:DILSHAN-2"}, {"unchecked": [1]},
])
def test_old_or_broken_files_never_say_the_office_is_back(tmp_path, kwargs):
    write(tmp_path, **kwargs)
    assert read_boot_line(tmp_path, booted) == NOT_CHECKED


def test_no_file_is_not_checked(tmp_path):
    assert read_boot_line(tmp_path, booted) == NOT_CHECKED


@pytest.mark.parametrize("text", [
    "ARVEX, did the office come back?", "did the office come back after the restart", "did everything come back",
    "has the office come back after the reboot", "is the office back after the update", "is everything back",
])
def test_the_question_is_matched(text):
    assert OfficeStatusSkill().match(text) == ("boot", False)


@pytest.mark.parametrize("text", ["did the office come back to me about the invoice", "is the office back door locked",
                                  "come back", "is he back"])
def test_other_things_are_left_alone(text):
    assert OfficeStatusSkill().match(text) is None


def test_no_other_skill_takes_the_question():
    for cls in discover():
        if cls is OfficeStatusSkill:
            continue
        try:
            other = cls()
        except TypeError:
            continue
        for text in ("did the office come back?", "is everything back after the restart?"):
            assert other.match(text) is None, (cls.__name__, text)


async def test_the_skill_answers_from_the_file_without_the_network(tmp_path):
    write(tmp_path, ["runner:PRIVATE"])
    skill = OfficeStatusSkill(data_dir=tmp_path, booted=booted)
    ctx = SkillContext()
    assert await skill.run(ctx, ("boot", False)) == "One part on this PC is not back: runner PRIVATE."
    assert await OfficeStatusSkill(booted=booted).run(ctx, ("boot", False)) == NOT_CHECKED
