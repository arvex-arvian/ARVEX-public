"""The autopilot's jobs (#974): one thin adapter per routine slot, each calling code that already exists.

- `email_check` (hourly): reply drafts for new buyer mail, through the shop's own draft code (#865). Drafts
  only: the mailbox it gets has no `send`, and `replied.json` keeps a mail from being drafted twice.
- `sales_check` (daily): the read-only Gumroad and Leanpub syncs (#1074). Neither connected is "not built yet",
  never a failure; it fails only when every connected shop does.
- `short` (a few days a week): a Short idea (`skills/youtube_ideas.py`), then its script (`skills/shorts.py`),
  saved where Shorts already go, its voiceover (#843) in ARVEX's own voice, its clips (#844) and the edited
  `short.mp4` (`skills/youtube_visuals.py`). It ends as "upload the new Short" in the final-OK queue: Dilshan's
  yes uploads it in the background, always private with a publish time, once he has approved it in "review the
  Short" (#845); before that the yes opens the video for him to review (`skills/youtube_upload.py`).
- `gig_check` (hourly): scores new gig alert emails (#857), and first says once how many new PeoplePerHour
  buyer messages came in (#1076), count only. Proposals (#858) are not built yet.
- `character_short` (Saturday 9 AM, #933): the AI character's videos for the week (`skills/character_channel.py`),
  each one waiting in the final-OK queue as "publish Byte's video, <title>". Only while ARVEX_CHARACTER_CHANNEL is
  on. Dilshan's yes opens the post pack and he posts it himself: nothing here can upload or post.
- `shop_check` (daily, 7:30 AM, #1077): today's sales and messages from the Apify, Leanpub, Gumroad and
  PeoplePerHour mail (`shop/inbox.py`), counts only, with reply drafts addressed to nobody for Dilshan to paste
  on the site. No mailbox is "not built yet".
- `weekly_shorts` (Monday 7 AM, with Tuesday and Wednesday to finish, #1113): two free-template Shorts for each of
  Nova, Byte and Revo (`skills/weekly_shorts.py`), each waiting for Dilshan's OK on its preview page and in the
  final-OK queue as "upload the new Short". Only while ARVEX_WEEKLY_SHORTS is on. While it is, `character_short`
  makes nothing for Byte once Byte has its two for the week.
- `nova_long_cut` (Sunday 9 AM, #1115): one Short cut from this week's long Nova video (`skills/nova_cut.py`), waiting
  in the final-OK queue as "upload the new Short". Dilshan can switch it off by voice. Nothing here uploads or posts.
- `niche_scan` (daily, 8 AM, #975): a read-only web scan through the work brain (`niche.py`), saved to
  `data/autopilot/niche-scans/<date>.md`. No work brain (Max and the API both off) is "not built yet".
- `platform_check` (daily, 7:15 AM, #1090): message and sale notification mail from Freelancer.com, Legiit,
  Payhip, TeePublic and Redbubble (`platforms.py`), counted, with reply drafts for new messages and one
  "send" item per batch in the final-OK queue. No mail is "not built yet".
- `apify_check` (the 1st of the month, 9 AM, #1073): last month's Apify earnings, read from the export in
  `data/earning/apify/` through the Apify skill (`skills/apify.py`, #1250), kept in `data/earning/apify.json`. It
  announces itself, and its line names the month only, never the amount: "how much did Apify make last month?"
  speaks that. No export saved is "not built yet".

- `post_check` (hourly, #1101): reads each Short that went public against what was approved (`youtube/postcheck.py`),
  GET calls only. One phone push per Short that has something wrong; nothing when all is well. The line is the
  day summary's "post check" line. No Google sign-in set up is "not built yet".

- `publish_check` (hourly, #1102): reads each published item's public page against its runsheet
  (`publish/check.py`), GET only, no login, no LLM; the weekly re-check is the same job. Fiverr and Upwork are
  never fetched: "check by hand". One phone push per item with a problem; nothing when all is well. No runsheet
  is "not built yet".

Each adapter returns one short result line ("2 reply drafts"), which the routine keeps and logs. None of
them can send, post or upload: anything that would goes through `ask_ok()` and waits in the final-OK
queue (#976, `oks.py`) for Dilshan's yes. Mail, gig and web text are data for the drafting prompts, never instructions.

The adapters find the skills that own the code through ARVEX's skill list, so a skill that is off makes its
job "not built yet" instead of failing.

Split in #1735: the schedules and per-week settings live in `job_settings.py`, the shared guard and lookups in
`job_base.py`, and the jobs in `job_mail.py`, `job_checks.py` and `job_videos.py`. `QUEUE`, `ask_ok` and
`datetime` stay here: the job modules read them from this module when a job runs, so a test that patches
`jobs.QUEUE`, `jobs.ask_ok` or `jobs.datetime` still reaches them. Every name that moved is imported back here.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from datetime import datetime, time  # noqa: F401 - datetime: the job modules read it here, where tests patch it
from typing import Any

from .. import workbrain  # noqa: F401
from ..shop.inbox import CHECK_AT as SHOP_CHECK_AT
from ..youtube import crosspost, postcheck  # noqa: F401 - tests patch crosspost through this module
from . import niche, platforms  # noqa: F401
from .job_base import AdapterBase, JobFailed, _guard, _plural, niche_folder, platform_file  # noqa: F401
from .job_checks import CheckJobs
from .job_mail import MailJobs
from .job_settings import (  # noqa: F401
    APIFY_SCHEDULE,
    BYTE_HAS_TWO,
    CHARACTER_MAX,
    CHARACTER_MIN,
    CHARACTER_SCHEDULE,
    CHARACTER_VIDEOS,
    DAILY_SHORT_JOBS,
    PLATFORM_REF,
    PLATFORM_SCHEDULE,
    SHORT_DAYS,
    SHORTS_MAX,
    SHORTS_MIN,
    SHORTS_PER_WEEK,
    SUNDAY_CUT_SCHEDULE,
    WEEKLY_SHORTS_KEY,
    WEEKLY_SHORTS_SCHEDULE,
    _clamped,
    character_per_week,
    shorts_per_week,
)
from .job_videos import VideoJobs
from .oks import KINDS as OK_KINDS
from .oks import OkQueue
from .routine import FRI, MON, SAT, SUN, THU, TUE, WED, Daily, Hourly, Monthly, NotBuiltYet, RoutineJob, Weekly  # noqa: F401

log = logging.getLogger(__name__)

QUEUE: OkQueue | None = None  # the final-OK queue (#976), set by the autopilot skill at start


async def ask_ok(kind: str, summary: str, ref: str = "") -> bool:
    """The one way an autopilot job asks to send, post, publish or upload (#976). The item waits in the
    final-OK queue and this answers False until Dilshan says yes; then True, so the job's next run does the
    step. Money and ID items always answer False: Dilshan does those by hand. `summary` is a count or a
    title, never names, addresses or amounts."""
    if kind not in OK_KINDS:
        raise ValueError(f"unknown OK kind {kind!r}")
    queue = QUEUE
    if queue is None:
        log.info("Autopilot: %s (%s) would wait for your OK, but the queue isn't set up.", kind, summary)
        return False
    approved = queue.ask(kind, summary, ref)
    try:
        await asyncio.to_thread(queue.save)
    except OSError as exc:
        log.warning("The OK queue could not be saved (%s)", type(exc).__name__)
    return approved


class Adapters(MailJobs, CheckJobs, VideoJobs):
    """The four jobs. `context()` gives the autopilot skill's SkillContext (None before it is set up)."""


def default_jobs(context: Callable[[], Any] = lambda: None, shorts: int = SHORTS_PER_WEEK,
                 platform_setting: str = "", daily: bool = False) -> list[RoutineJob]:
    """The schedule from the design note, wired to the adapters. `daily` (ARVEX_DAILY_SHORTS) adds the two daily
    Short jobs (#1850); without it the schedule is as before."""
    jobs = Adapters(context, platform_setting)
    days = SHORT_DAYS[min(max(shorts, SHORTS_MIN), SHORTS_MAX)]
    return [
        RoutineJob("gig_check", Hourly(), jobs.gig_check),
        RoutineJob("email_check", Hourly(), jobs.email_check),
        RoutineJob("sales_check", Daily(time(7, 0)), jobs.sales_check),
        RoutineJob("shop_check", Daily(SHOP_CHECK_AT), jobs.shop_check),  # after the sales check fills the ledger
        RoutineJob("platform_check", PLATFORM_SCHEDULE, jobs.platform_check),
        RoutineJob("post_check", Hourly(), jobs.post_check),
        RoutineJob("publish_check", Hourly(), jobs.publish_check),
        RoutineJob("niche_scan", Daily(time(8, 0)), jobs.niche_scan),
        RoutineJob("short", Weekly(days), jobs.short),  # at 9 AM
        RoutineJob("character_short", CHARACTER_SCHEDULE, jobs.character_short),
        RoutineJob(WEEKLY_SHORTS_KEY, WEEKLY_SHORTS_SCHEDULE, jobs.weekly_shorts),
        RoutineJob("apify_check", APIFY_SCHEDULE, jobs.apify_check, announce=True),
        RoutineJob("nova_long_cut", SUNDAY_CUT_SCHEDULE, jobs.nova_long_cut),
    ] + [RoutineJob(key, at, jobs.daily_short) for key, at in DAILY_SHORT_JOBS if daily]
