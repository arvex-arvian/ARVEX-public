"""One Delivery Lead round (#1477, #1526, #1653), moved out of delivery_lead.py (#1778).

`dl` is delivery_lead.py's globals (module_view.ModuleView), read when used, so a patched `delivery_lead.STATE`,
`open_prs`, `git` or `log` still takes effect. delivery_lead.main(clock) runs this.
"""
import importlib
import threading
import time

import lead_guards  # sits next to this file
import state_file


class RoundBudget(RuntimeError):
    """#1689: a guard's Gitea call that would start past GUARD_BUDGET (an alarm's: past ALERT_BUDGET)."""


class GuardBudget(RoundBudget):
    """#2187: a guard's Gitea call that would start past its own GUARD_STEP_BUDGET."""


def main(dl, clock=time.time):
    started = clock()
    dl.push_hung.clear()  # #2080: a push that hung last round may go out this round
    # #1526: a round stuck on a starved disk or a dead call must not block every later round (the task waits for
    # the running one). After 15 minutes this round ends itself; the heartbeat then goes stale and says so.
    running = ["battery guard"]  # #2080: the step under way, which the stop names, since a stopped round logs no laps
    limit = threading.Timer(dl.ROUND_LIMIT, lambda: dl.stop_round(running[0]))
    limit.daemon = True
    limit.start()
    log_start = dl.LOG.stat().st_size if dl.LOG.exists() else 0
    slow, last = [], [started]

    def begin(step):
        running[0] = step

    def lap(step):  # #1526: steps that took 5 seconds or more are named in the round's log line
        took, last[0] = clock() - last[0], clock()
        if took >= 5:
            slow.append(f"{step} {round(took)}s")

    try:
        import battery_guard  # #1655: push before the laptop sleeps on battery; drain the runners at 15%

        pause, resume = dl.runner_drain()
        battery_guard.check(dl.push, dl.log, "DILSHAN", pause=pause, resume=resume)
    except Exception as err:  # noqa: BLE001 - must not stop the merge order
        dl.log(f"battery guard skipped: {type(err).__name__}")
    lap("battery guard")

    def out_of_time():  # #1653: the round leaves room for the merge step and the guards before the 10-minute red
        return clock() - started >= dl.ROUND_BUDGET

    # #1653, #1689, #2187: after ROUND_BUDGET (3 min) no new git work starts (conflict guard, catch-up, fresh rounds).
    # After GUARD_BUDGET (4 min) no optional guard starts and none of their Gitea calls starts. Each guard's own calls
    # also stop after GUARD_STEP_BUDGET (60 s), and the conflict guard starts no new PR after CONFLICT_BUDGET (90 s).
    # The alarms (runner guard, promise guard, digest, red tickets) keep the later ALERT_BUDGET (7.5 min) line, so a
    # busy round that is past 4 min still raises them. Worst case, with every git call at GIT_TIMEOUT and every Gitea
    # call at its 60 s timeout: the slowest work one step can still start just before ROUND_BUDGET is 5 calls (the
    # conflict guard dropping one PR: merge-tree + 4 Gitea calls; fresh rounds: the 5 pause-switch reads, or a comments
    # read + commit-tree + push; one catch-up PR is 4 git calls), so the git work ends by 3 + 5 = 8 min. An optional
    # guard starting just under GUARD_BUDGET can still end one Gitea call (or the Claude app guard its 60 s PowerShell)
    # and then push: 4 + 1 + 0.5 = 5.5 min. An alarm starting just under ALERT_BUDGET can do the same: 7.5 + 1 + 0.5 =
    # 9 min. #2080: the pushes of a whole round cost at most one PUSH_TIMEOUT, since after one push times out the later
    # ones skip (lead_calls.push). So a guard that pushes 4 times (the promise guard) and the digest after it add one
    # 30 s between them, not 30 s each. This counts a notify.py that hangs or answers within seconds, not one that
    # answers just under 30 s on every push. After that only local work runs (the state save, the heartbeat, the health
    # page, SQLite reads that wait at most 20 s for a lock): about 9 minutes, under the 10-minute red. With Gitea
    # answering normally a busy round usually ends near 5 minutes: that is the typical case, not a limit.
    # #2080: the steps with no budget have a timeout on every call, so one call that hangs costs at most 2 minutes, not
    # the round: battery guard (its reading is ctypes; push PUSH_TIMEOUT 30 s), Docker guard (`docker info`, network
    # list, inspect and rm 30 s each, the first one that times out ends the cleanup; Docker Desktop start 30 s;
    # schtasks 10 s; Gitea's DB 20 s; re-run Gitea calls 60 s; push 30 s), speed guard (the round waits at most 30 s
    # for each of HQ and Gitea), disk guard 30 s, disk watch (`docker system df` 30 s, each of the 2 prunes 120 s,
    # #1691: the daily upkeep's prunes and the low-disk prunes never both run in one round, so still 2 prunes,
    # folder sizes 20 s in all, push 30 s), read PRs (60 s a page) and the merge step (60 s per Gitea call: each open
    # PR's files, an approved PR's gate, a note; a stuck PR's push 30 s). The ones before the burn guard run at the
    # start of the round, so a hang there only moves the round towards its budget lines and the later git work and
    # guards skip. Not bounded: the merge step with Gitea slow on every call, which reads each open PR's files (it
    # always runs, so the line keeps moving): that pushes the git work and the guards into their budget skips, so the
    # round still ends by about 9 min.
    step_started: list[float | None] = [None]  # the guard under way (#2187); None outside guard()

    def budgeted(line):
        """#1689: a Gitea call that starts only before `line()` seconds into the round. #2187: inside guard(), only
        before that guard has used its GUARD_STEP_BUDGET."""
        def gitea(*args, **kwargs):
            if clock() - started >= line():
                raise RoundBudget("round budget")
            if step_started[0] is not None and clock() - step_started[0] >= dl.GUARD_STEP_BUDGET:
                raise GuardBudget("guard budget")
            return dl.call(*args, **kwargs)
        return gitea

    gitea = budgeted(lambda: dl.GUARD_BUDGET)  # the optional guards' Gitea calls
    alert_gitea = budgeted(lambda: dl.ALERT_BUDGET)  # #2187: the runner and promise guards', digest's and red tickets'

    def guard(name, step, line=lambda: dl.GUARD_BUDGET):
        """#1689: an optional step. Past GUARD_BUDGET it waits for the next round, and so does any Gitea call it would
        still start, so a slow round still saves its state and beats before the 10-minute red. A new optional step goes
        through here too, with `gitea` for its calls. #2187: its own calls stop after GUARD_STEP_BUDGET."""
        begin(name)
        if clock() - started >= line():
            dl.log(f"{name} skipped: round budget")
        else:
            step_started[0] = clock()
            try:
                step()
            except GuardBudget:
                dl.log(f"{name} stopped after its {dl.GUARD_STEP_BUDGET} s budget; the rest waits for the next round")
            except RoundBudget:
                dl.log(f"{name} skipped: round budget")
            except Exception as err:  # noqa: BLE001 - must not stop the merge order
                dl.log(f"{name} skipped: {type(err).__name__}")
            finally:
                step_started[0] = None
        lap(name)

    def alarm(name, step):  # #2187: an alarm guard keeps the later ALERT_BUDGET line, with `alert_gitea` for its calls
        guard(name, step, line=lambda: dl.ALERT_BUDGET)

    begin("state load")
    state = state_file.load(dl.STATE, dl.log, dl.push)
    state.setdefault("caught_up", {})
    state.setdefault("handed", {})
    state.setdefault("released", {})
    plan_file = dl.HERE / "live_plan.json"
    # #1647: an empty plan file must not stop the round. auto_merge2.py owns it, so it is only logged, never moved
    plan = state_file.load(plan_file, dl.log, read_only=True)
    pending = sorted(dl.HERE.glob("add-*.json"))
    try:
        import heartbeat  # #1570: also written at the start, so a long round is not mistaken for a dead laptop

        heartbeat.beat()
    except Exception as err:  # noqa: BLE001 - a missing heartbeat is itself the alarm
        dl.log(f"heartbeat skipped: {type(err).__name__}")
    begin("read PRs")
    prs = dl.open_prs()
    lap("read PRs")
    lead_guards.before_merge(dl, lap, begin)
    # #1458: pause the office when usage climbs with nothing merging. Before the merge step, which has no budget, so a
    # slow Gitea (when jobs fail and run again) can't skip it every round; it reads Gitea only when it is burning.
    guard("burn guard", lambda: importlib.import_module("burn_guard").check(gitea, dl.push, dl.log, state))
    # #1989: do the merge of main or the PR body edit a verdict asks for, which the developer sandbox can't
    guard("loop breaker",
          lambda: importlib.import_module("loop_breaker").check(gitea, dl.git, dl.log, state, out_of_time))
    begin("conflict guard")
    try:
        if out_of_time():
            dl.log("conflict guard skipped: round budget")
        else:
            dl.ensure_clone()
            c_start = clock()  # #2187: 27 Nov it took 194 s; past CONFLICT_BUDGET the next PRs wait a round
            for n in dl.drop_conflicted(prs, set(plan) | {f.stem[4:] for f in pending},
                                        lambda: out_of_time() or clock() - c_start >= dl.CONFLICT_BUDGET):
                dl.log(f"#{n} has a real conflict: ready-to-merge taken off, the conflict fixer has it")
    except Exception as err:  # noqa: BLE001 - the merge order below must not depend on this
        dl.log(f"conflict guard skipped: {type(err).__name__}: {str(err)[:120]}")
    lap("conflict guard")
    begin("merge step")
    note = dl.merge_step(plan, pending, state, prs, clock())
    lap("merge step")  # #2080: its time was counted as the catch-up's
    begin("catch-up")
    try:
        fixed = dl.catch_up_clean(prs, state, out_of_time)
    except Exception as err:  # noqa: BLE001 - the merge order above must not depend on this
        fixed = []
        dl.log(f"catch-up skipped: {type(err).__name__}: {str(err)[:120]}")
    lap("catch-up")
    begin("fresh rounds")
    try:
        import fresh_rounds  # #1659: idle slots while PRs wait -> fresh fix rounds and a conflict fixer run

        fresh_rounds.check(dl.call, dl.git, dl.log, state, prs, out_of_time=out_of_time)  # #1689: reading always kept
    except Exception as err:  # noqa: BLE001 - must not stop the merge order
        dl.log(f"fresh rounds skipped: {type(err).__name__}")
    lap("fresh rounds")
    clash = sum(1 for p in prs if p["mergeable"] is False)
    lead_guards.after_merge(dl, state, prs, lap, guard, gitea, out_of_time, begin, alarm, alert_gitea)
    state["round_seconds"] = round(clock() - started)
    dl.log(f"{note}; {clash} clash with main" + (f"; caught up {', '.join('#' + f for f in fixed)}" if fixed else "")
           + f"; round took {state['round_seconds']}s" + (f" ({', '.join(slow)})" if slow else ""))
    begin("state save")
    state_file.save(dl.STATE, state, dl.log)
    begin("heartbeat")
    try:
        import heartbeat  # #1516: the other laptop pushes Dilshan when this stops being written

        heartbeat.beat(state=state, prs=prs)  # #2353: with the last merge, for the other laptop's merge watch
    except Exception as err:  # noqa: BLE001 - a missing heartbeat is itself the alarm
        dl.log(f"heartbeat skipped: {type(err).__name__}")
    begin("health page")
    try:
        import guard_status  # #1515: the health page Dilshan watches (guards.html next to the heartbeat)

        guard_status.write(state, dl.LOG, log_start)
    except Exception as err:  # noqa: BLE001 - the page going stale is its own red banner
        dl.log(f"health page skipped: {type(err).__name__}")
