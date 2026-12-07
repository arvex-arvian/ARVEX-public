"""Watchers by voice: "tell me when the download finishes", "what are you watching?", "stop watching that".

ARVEX checks quietly in the background and tells Dilshan through the notifier when it is true,
or that it gave up. Watchers live in memory only. Plain "cancel that" stays with jobs.
"""

from __future__ import annotations

import logging
import re
import time
from pathlib import Path

from ..watch import DEFAULT_MAX_WATCHERS, DEFAULT_TIMEOUT, TooManyWatchers, WatchList, spoken_span, words
from ..watch.conditions import (
    download_done,
    find_processes,
    job_done,
    job_done_text,
    list_processes,
    process_done,
    process_label,
)
from . import Skill, SkillContext, env_float, env_int, env_str

log = logging.getLogger(__name__)

_FILLER = re.compile(r"\b(?:hey|arvex|arvix|arvis|please|can you|could you|will you|would you|for me|now)\b")
_MAX_WORDS = 10
_DONE = r"(?:finishes|is done|has finished|is finished|completes|is complete|ends|closes|has closed|is closed|exits)"
_SET = re.compile(r"(?:tell|let) me (?:know )?when (?:the |my |that )?([a-z0-9 ]{1,30}?) " + _DONE)
_LIST = re.compile(r"what (?:are you|have you been) (?:watching|keeping an eye on)(?: for me)?")
_CANCEL = re.compile(r"stop watching(?: (?:that|it|this|(?:the )?(.+)))?|cancel the watch(?:er)?")
_GENERIC = {"job", "task", "one", "thing", "process", ""}
_PRONOUNS = {"it", "that", "this"}  # a running job if there is one, else "Which program?"
_UNNAMED = {"program", "app", "application"}
_NUMBERS = ["no", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"]
_SPOKEN_LIST = 5
_DOWNLOAD_INTERVAL = 10.0
_JOB_INTERVAL = 5.0
_PROCESS_INTERVAL = 5.0
_WHICH = "Which program?"
_NOTHING = "I'm not watching anything."


def _plain(text: str) -> str:
    t = re.sub(r"[^\w\s]", " ", text.lower().replace("'", ""))
    return " ".join(_FILLER.sub(" ", t).split())


def _count(n: int) -> str:
    return _NUMBERS[n] if n < len(_NUMBERS) else str(n)


class WatchSkill(Skill):
    name = "watch"

    def __init__(self) -> None:
        self.watchlist: WatchList | None = None
        self.timeout = DEFAULT_TIMEOUT
        self.max_watchers = DEFAULT_MAX_WATCHERS
        self.downloads = ""
        self.lister = list_processes  # a test swaps in a fake list and clock
        self.clock = time.time

    def setup(self, ctx: SkillContext) -> bool:
        self.timeout = max(60.0, env_float("ARVEX_WATCH_TIMEOUT_HOURS", DEFAULT_TIMEOUT / 3600) * 3600)
        self.max_watchers = max(1, env_int("ARVEX_WATCH_MAX", DEFAULT_MAX_WATCHERS))
        self.downloads = env_str("ARVEX_WATCH_DOWNLOADS", "")
        return True

    async def close(self) -> None:
        if self.watchlist is not None:
            await self.watchlist.close()

    def match(self, text: str) -> tuple[str, str] | None:
        t = _plain(text)
        if not t or len(t.split()) > _MAX_WORDS:
            return None
        if _LIST.fullmatch(t):
            return ("list", "")
        if m := _CANCEL.fullmatch(t):
            return ("cancel", m.group(1) or "")
        if m := _SET.fullmatch(t):
            what = m.group(1).strip()
            if what in ("download", "downloads"):
                return ("download", "")
            if what in _UNNAMED:
                return ("which", "")
            if what in _PRONOUNS:
                return ("it", "")
            return ("job", "" if what in _GENERIC else what)
        return None

    def watchlist_for(self, ctx: SkillContext) -> WatchList | None:
        """The watch list, made on first use because the notifier is attached after skills start."""
        if self.watchlist is None and ctx.notifier is not None:
            notifier = ctx.notifier
            self.watchlist = WatchList(notifier.notify, max_watchers=self.max_watchers, timeout=self.timeout)
        return self.watchlist

    async def run(self, ctx: SkillContext, request: tuple[str, str]) -> str:
        watchlist = self.watchlist_for(ctx)
        if watchlist is None:
            return "I can't send alerts right now, so I can't watch anything."
        kind, target = request
        if kind == "list":
            return self._describe(watchlist)
        if kind == "cancel":
            return self._cancel(watchlist, target)
        if kind == "which":
            return _WHICH
        try:
            return await self._start(ctx, watchlist, kind, target)
        except TooManyWatchers:
            return f"I'm already watching {_count(watchlist.max_watchers)} things. Stop one first."

    async def _start(self, ctx: SkillContext, watchlist: WatchList, kind: str, target: str) -> str:
        if kind == "download":
            folder = Path(self.downloads) if self.downloads else Path.home() / "Downloads"
            watchlist.add("download", download_done(folder), "Your download has finished.",
                          interval=_DOWNLOAD_INTERVAL)
            return "Okay, I'll tell you when the download is done."
        jobs = getattr(ctx.assistant, "jobs", None)
        running = jobs.running() if jobs is not None else []
        if target:
            wanted = words(target)
            running = [j for j in running if wanted & words(j.label)]
        if not running:
            if kind == "it":
                return _WHICH
            if not target:
                return "There's no job running to watch."
            return await self._start_process(watchlist, target)
        job = running[0]  # the newest
        watchlist.add(job.label, job_done(jobs, job.id), job_done_text(jobs, job.id, job.label),
                      interval=_JOB_INTERVAL)
        return f"Okay, I'll tell you when the {job.label} is done."

    async def _start_process(self, watchlist: WatchList, name: str) -> str:
        """Watch every running program called `name` as one watcher. Read-only: nothing is started or stopped."""
        try:
            found = await find_processes(name, self.lister)
        except Exception as exc:  # psutil missing or the list unreadable: say so, never crash the turn
            log.warning("Could not read the process list (%s)", type(exc).__name__)
            return "I can't look at the running programs right now."
        if not found:
            return f"I can't see {process_label(name)} running."
        check, text = process_done(name, found, self.lister, self.clock)
        label = process_label(found[0][1])
        watchlist.add(label, check, text, interval=_PROCESS_INTERVAL)
        return f"Okay, I'll tell you when {label} is done."

    @staticmethod
    def _describe(watchlist: WatchList) -> str:
        items = watchlist.list()
        if not items:
            return _NOTHING
        shown = items[:_SPOKEN_LIST]
        parts = [f"the {w.label}, for {spoken_span(watchlist.age(w))}" for w in shown]
        noun = "thing" if len(shown) == 1 else "things"
        body = parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + ", and " + parts[-1]
        text = f"{_count(len(shown)).capitalize()} {noun}: {body}."
        if len(items) > len(shown):
            text += f" And {len(items) - len(shown)} more."
        return text

    @staticmethod
    def _cancel(watchlist: WatchList, target: str) -> str:
        others = bool(watchlist.list())
        stopped = watchlist.cancel(target)
        if stopped is not None:
            return f"Stopped watching the {stopped.label}."
        return "I'm not watching anything like that." if others else _NOTHING

