"""The Delivery Lead's process calls, git and the push, each with a timeout (#1653, #2080), moved out of delivery_lead.py.

`dl` is delivery_lead.py's globals (module_view.ModuleView), read when used, so a patched `delivery_lead.WINDOWS`,
`log` or `subprocess.Popen` still takes effect. delivery_lead.py keeps a function of the same name for each of these.
"""


def kill_tree(dl, proc):
    """#1653: on Windows, killing git.exe leaves git-remote-http.exe holding the output pipe, so kill the whole tree."""
    if dl.WINDOWS:
        try:
            dl.subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True, timeout=30)
        except (OSError, dl.subprocess.TimeoutExpired):
            pass  # a stuck or missing taskkill must not keep git.exe alive, or turn into a non-RuntimeError
    proc.kill()


def finish(dl, proc, timeout):
    """(stdout, stderr) of `proc`, or None when it ran past `timeout` and its whole tree was killed (#1653, #2080)."""
    try:
        return proc.communicate(timeout=timeout)
    except dl.subprocess.TimeoutExpired:
        dl.kill_tree(proc)
        try:
            proc.communicate(timeout=5)
        except dl.subprocess.TimeoutExpired:
            pass
        return None


def git(dl, *args, cwd, timeout):
    # a stalled transfer ends itself after 30 s under 1 kB/s; the timeout catches anything else (#1653)
    proc = dl.subprocess.Popen(["git", "-c", "http.lowSpeedLimit=1000", "-c", "http.lowSpeedTime=30", *args], cwd=cwd,
                               stdout=dl.subprocess.PIPE, stderr=dl.subprocess.PIPE, text=True,
                               env=dl.git_auth.env(dl.AUTH))
    done = finish(dl, proc, timeout)
    if done is None:
        # never the TimeoutExpired itself: its text holds the command line, and so the token (#1653)
        step = next(a for a in args if not a.startswith("-") and "=" not in a)
        raise RuntimeError(f"git {step} timed out after {timeout}s") from None
    out, err = done
    return proc.returncode, (out + err).replace(dl.AUTH, "***").strip()


def push(dl, title, msg):
    """True when notify.py sent it. Most guards ignore this; the battery guard retries a failed push (#1655).

    #2080: every guard pushes, the ones before any budget too, and a push with no timeout held a round until the
    15-minute stop. So it ends after PUSH_TIMEOUT with its whole tree killed (`python` can be a launcher with a child),
    and counts as not sent. Its output was never read, so it gets no pipe: a child left holding one can't turn a sent
    push into a timeout, and the battery guard can't send the same alert twice. A hung notify.py hangs again, so after
    one timeout the round's later pushes return False at once: pushes cost at most one PUSH_TIMEOUT a round, however
    many guards push. Only the title is logged, never the message."""
    if dl.push_hung:
        dl.log(f"push skipped, notify.py hung earlier this round: {title}")
        return False
    proc = dl.subprocess.Popen(["python", str(dl.HERE / "notify.py"), "--title", title, "--high", msg], cwd=dl.HERE,
                               stdout=dl.subprocess.DEVNULL, stderr=dl.subprocess.DEVNULL)
    try:
        return proc.wait(timeout=dl.PUSH_TIMEOUT) == 0
    except dl.subprocess.TimeoutExpired:
        dl.kill_tree(proc)
        dl.push_hung.append(title)
        dl.log(f"push timed out after {dl.PUSH_TIMEOUT}s: {title}")
        return False
