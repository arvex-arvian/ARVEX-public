"""The boot check's PASS/FAIL rules (#1519), with fake `Seen` data: no reboot, no Windows."""

import pathlib
import sys
from datetime import datetime, timedelta, timezone

import pytest

from arvex.watch.local_checks_base import FEED_STALE_AFTER, HQ_STALE_AFTER

sys.path.insert(0, str(pathlib.Path(__file__).parents[1] / "scripts" / "office-pc"))
import boot_pieces as bp  # noqa: E402
import boot_rules as br  # noqa: E402

BOOT = datetime(2026, 11, 21, 6, 0, tzinfo=timezone.utc)
NOW = BOOT + timedelta(minutes=9)
AFTER, BEFORE = BOOT + timedelta(minutes=3), BOOT - timedelta(hours=1)
INVENTORY = (pathlib.Path(__file__).parents[1] / "docs" / "office" / "boot-inventory.md").read_text(encoding="utf-8")


def piece(key, laptop=bp.OFFICE):
    return next(p for p in bp.PIECES if p.key == key and p.laptop == laptop)


def judge(key, seen, laptop=bp.OFFICE):
    return br.judge(piece(key, laptop), seen, BOOT, NOW)


def task(state="Ready", last=AFTER, result=0):
    return br.TaskSeen(state, last, result)


RUNNER = {(bp.TASK_RUNNING, "ARVEX runner 2"): task("Running"), (bp.PROCESS, "runner2"): True}


def test_a_runner_passes_with_its_task_running_and_its_process_seen():
    assert judge("runner:DILSHAN-2", RUNNER) == br.Verdict(True)


@pytest.mark.parametrize("change, reason", [
    ({(bp.TASK_RUNNING, "ARVEX runner 2"): task("Ready")}, "not running"),
    ({(bp.PROCESS, "runner2"): False}, "not running"),
    ({(bp.TASK_RUNNING, "ARVEX runner 2"): br.MISSING}, "missing"),
])
def test_a_runner_fails_with_a_reason(change, reason):
    assert judge("runner:DILSHAN-2", {**RUNNER, **change}) == br.Verdict(False, reason)


@pytest.mark.parametrize("seen", [{}, {(bp.TASK_RUNNING, "ARVEX runner 2"): task("Running")},
                                  {**RUNNER, (bp.PROCESS, "runner2"): None}, {**RUNNER, (bp.PROCESS, "runner2"): "?"}])
def test_anything_unread_is_unknown_and_never_pass(seen):
    verdict = judge("runner:DILSHAN-2", seen)
    assert verdict == br.Verdict(None, "unknown")
    assert br.line(piece("runner:DILSHAN-2"), verdict) == "FAIL runner:DILSHAN-2 unknown"


def test_a_known_failure_says_more_than_an_unknown_one():
    assert judge("runner:DILSHAN-2", {(bp.PROCESS, "runner2"): False}) == br.Verdict(False, "not running")


@pytest.mark.parametrize("seen, verdict", [
    (task(last=AFTER, result=0), br.Verdict(True)),
    (task("Running", AFTER, br.TASK_STILL_RUNNING), br.Verdict(True)),
    (task(last=BEFORE, result=0), br.Verdict(False, "not run since boot")),
    (task(last=BOOT, result=0), br.Verdict(False, "not run since boot")),
    (task(last=None, result=0x41303), br.Verdict(False, "not run since boot")),
    (task(last=AFTER, result=1), br.Verdict(False, "last run failed")),
    (br.MISSING, br.Verdict(False, "missing")),
    ("Running", br.Verdict(None, "unknown")),
])
def test_the_delivery_lead_must_have_run_since_the_boot_without_failing(seen, verdict):
    assert judge("delivery-lead", {(bp.TASK_RAN, "ARVEX delivery lead"): seen}) == verdict


LATER = BOOT + timedelta(minutes=40)


@pytest.mark.parametrize("now, written, verdict", [
    (LATER, LATER - timedelta(minutes=19), br.Verdict(True)),
    (LATER, LATER - timedelta(minutes=21), br.Verdict(False, "stale")),
    (NOW, BOOT - timedelta(seconds=1), br.Verdict(False, "stale")),  # only a minute old, but from before the reboot
    (NOW, br.MISSING, br.Verdict(False, "missing")),
    (NOW, None, br.Verdict(None, "unknown")),
])
def test_hq_also_needs_data_json_written_since_the_boot(now, written, verdict):
    seen = {(bp.TASK_RAN, "ARVEX HQ refresh"): task(last=BOOT + timedelta(minutes=1)),
            (bp.FILE_FRESH, bp.HQ_FILE): written}
    assert br.judge(piece("hq-refresh"), seen, BOOT, now) == verdict


@pytest.mark.parametrize("status, health, verdict", [
    ("Running", 200, br.Verdict(True)), ("Running", 503, br.Verdict(False, "no answer")),
    ("Running", False, br.Verdict(False, "no answer")), ("Stopped", 200, br.Verdict(False, "not running")),
    ("Running", None, br.Verdict(None, "unknown")),
])
def test_gitea_needs_its_service_and_its_health_page(status, health, verdict):
    assert judge("gitea", {(bp.SERVICE, "gitea"): status, (bp.HTTP, bp.GITEA_HEALTH): health}) == verdict


@pytest.mark.parametrize("seen, verdict", [(True, br.Verdict(True)), (False, br.Verdict(False, "no answer")),
                                           (None, br.Verdict(None, "unknown"))])
def test_docker_on_private_must_answer(seen, verdict):
    assert judge("docker", {(bp.DOCKER, "docker"): seen}, bp.PRIVATE) == verdict


def test_an_rc_session_that_isnt_installed_passes_and_says_so():
    verdict = judge("rc-session", {(bp.TASK_RUNNING, "ARVEX RC session"): br.MISSING})
    assert br.line(piece("rc-session"), verdict) == "PASS rc-session (not installed)"
    assert judge("rc-session", {(bp.TASK_RUNNING, "ARVEX RC session"): task("Ready")}).ok is False


@pytest.mark.parametrize("laptop", bp.LAPTOPS)
def test_keep_warm_may_be_missing_but_must_have_run_when_installed(laptop):
    probe = (bp.TASK_RAN, "ARVEX RC keep-warm")
    assert judge("rc-keepwarm", {probe: br.MISSING}, laptop) == br.Verdict(True, "not installed")
    assert judge("rc-keepwarm", {probe: task(last=BEFORE)}, laptop) == br.Verdict(False, "not run since boot")


@pytest.mark.parametrize("key, laptop, target", [
    ("office-alarm", bp.OFFICE, "ARVEX office alarm"), ("merge-queue", bp.OFFICE, "ARVEX merge queue"),
    ("office-alarm", bp.PRIVATE, "ARVEX office alarm (outside)"),
    ("heartbeat-watch", bp.PRIVATE, "ARVEX heartbeat watch"),
])
def test_the_alarm_merge_queue_and_heartbeat_watch_are_pieces_that_must_be_installed(key, laptop, target):
    probe = (bp.TASK_RAN, target)
    assert judge(key, {probe: task()}, laptop) == br.Verdict(True)
    assert judge(key, {probe: br.MISSING}, laptop) == br.Verdict(False, "missing")


def test_stale_limits_match_the_office_alarm():
    assert bp.STALE_AFTER == {bp.FEED_FILE: FEED_STALE_AFTER, bp.HQ_FILE: HQ_STALE_AFTER}


def test_every_piece_is_in_the_inventory_and_every_name_is_safe_to_quote():
    for p in bp.PIECES:
        assert f"`{p.key}`" in INVENTORY, p.key
        for kind, target in p.probes:
            assert kind in bp.KINDS and "'" not in target and '"' not in target, (kind, target)
            if kind in (bp.TASK_RUNNING, bp.TASK_RAN, bp.SERVICE):
                assert f"`{target}`" in INVENTORY, target
    for laptop in bp.LAPTOPS:
        keys = [p.key for p in bp.pieces_for(laptop)]
        assert len(keys) == len(set(keys)) and {"docker", "claude-app"} <= set(keys)
