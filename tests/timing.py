"""Headroom for wall-clock timing asserts (#2067).

Wall-clock time counts every other program's load: CI runners share the office PC with other jobs, and Dilshan runs
the full suite on his laptop while other apps are busy. So a wall-clock limit is 5 times looser on CI and 3 times
looser on a laptop. A speed goal itself is checked on the test thread's CPU time (`time.thread_time()`), which other
programs' load hardly changes. Not `process_time()`: other threads in the test process would count too.
"""
import os

SLOWDOWN = 5 if os.environ.get("CI") else 3


def took(what: str, seconds: float, limit: float) -> str:
    """The failure message for a timing assert: what got slow, the time measured and the limit."""
    return f"{what} took {seconds:.3f} s, over the {limit:g} s limit"
