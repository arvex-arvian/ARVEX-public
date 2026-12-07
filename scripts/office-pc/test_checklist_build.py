"""Test checklist (#2279), the pure part: which merged work goes on the list, each line's text, and reading ticks back.

No Gitea, no files: test_checklist.py does the reads and passes them in. One feature is one ticket: merged PRs are
grouped by the first ticket their body names (`Closes #N`, `Part of #N`, the same rule as `idle_guard.LINKED`), and a
PR naming none gets a line of its own. Each line ends in a hidden marker, `<!-- f:#N prs:#a,#b -->`, so a tick is
tied to its tickets by number, never by the wording. `f:#N` means a PR closed N; `p:#N` means its PRs only said
`Part of #N` (work is left), so a tick comments on N but leaves it open.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime

DAY = 24 * 3600
EVERY = DAY  # a new checklist at most once a day, and only when something merged since the last one
AFTER_MAIN = DAY  # how soon a closed milestone or epic may bring the next one (equal to EVERY: open decision (b))
MAX_LINES = 40  # the rest rolls into the next checklist
GO_AHEAD = "2026-11-30T23:03:00+11:00"  # Dilshan's go-ahead: the first checklist lists what merged after it
TITLE = "Test checklist"
LINKED = re.compile(r"(?i)(part of|close[sd]?|fix(?:e[sd])?|resolve[sd]?)\s+#(\d+)")
MARK = re.compile(r"^\s*[-*] \[([ xX])\] .*<!-- (pr|f|p):#(\d+) prs:([#\d,]*) -->\s*$")
NEXT = re.compile(r"<!-- next:(\d+(?:\.\d+)?) -->")
WHERE = (("phone", ("phone", "iphone", "telegram", "ntfy")), ("face", ("face", "web", "frontend")),
         ("HQ", ("hq", "dashboard", "office")))


@dataclass
class Feature:
    key: str  # "f:#N" for ticket N closed by a PR, "p:#N" when only `Part of #N`, "pr:#N" for a PR with no ticket
    prs: list[int] = field(default_factory=list)
    title: str = ""
    try_: str = ""
    where: str = "PC"
    expect: str = ""

    @property
    def tickets(self) -> list[int]:
        return [int(self.key.split("#")[1])] if self.key.startswith(("f:#", "p:#")) else []

    @property
    def closes(self) -> bool:
        """A tick closes the ticket only when one of the feature's PRs said it closes it."""
        return self.key.startswith("f:#")


def when(stamp: str) -> float:
    """Gitea's ISO time as seconds. Python 3.10's fromisoformat doesn't accept a trailing "Z"."""
    return datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp()


def group(merged: list[dict]) -> tuple[list[Feature], float | None, int]:
    """(features, cutoff, left over) from merged PRs, oldest merge first. At most MAX_LINES features: the PRs after the
    cutoff (the last merge time taken) wait for the next checklist. A cutoff of None means nothing was taken.
    A later PR of a feature already listed waits too, and gets a line of its own next time; if its ticket was closed
    as tested by then, that tick skips the closed ticket (close_tested reads its state first)."""
    feats: dict[str, Feature] = {}
    cutoff, rest = None, 0
    for pr in sorted(merged, key=lambda p: when(p["merged_at"])):
        link = LINKED.search(pr.get("body") or "")
        ident = f"#{link.group(2)}" if link else f"pr:#{pr['number']}"
        if ident not in feats and len(feats) >= MAX_LINES:
            rest = len(merged) - sum(len(f.prs) for f in feats.values())
            cutoff = min(cutoff, when(pr["merged_at"]) - 0.001)  # a PR merged in the same second is never lost
            break
        feat = feats.setdefault(ident, Feature(f"p:{ident}" if link else ident, title=pr["title"]))
        if link and not link.group(1).lower().startswith("part"):
            feat.key = f"f:{ident}"  # one PR that closes the ticket is enough
        feat.prs.append(pr["number"])
        cutoff = when(pr["merged_at"])
    return list(feats.values()), cutoff, rest


def clean(text: str, limit: int = 160) -> str:
    """One line of plain text: no line breaks, no HTML comment that could pose as a marker, no Markdown bold."""
    text, old = text or "", None
    while text != old:  # "<!<!----" must not turn back into "<!--"
        text, old = re.sub(r"<!--|-->|\*\*", "", text), text
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def qa_step(comments: list[str]) -> str | None:
    """The first item of the qa-tester's manual checklist on a PR, if it wrote one."""
    for body in comments:
        if not body.lstrip().lower().startswith("### qa-tester"):
            continue
        lines = body.splitlines()
        for i, line in enumerate(lines):
            if "manual checklist" not in line.lower():
                continue
            for item in lines[i + 1:i + 8]:
                m = re.match(r"\s*(?:[-*]|\d+[.)])\s+(?:\[[ xX]\]\s*)?(.+)", item)
                if m:
                    return clean(m.group(1))
    return None


def changelog_step(text: str) -> str | None:
    """The first changelog bullet of a `changelog.d/<N>.md` fragment (not its README part)."""
    part = None
    for line in (text or "").splitlines():
        if line.startswith("## "):
            part = line[3:].strip().lower()
        elif part in ("added", "changed", "fixed") and line.startswith("- "):
            return clean(line[2:])
    return None


def split_expect(text: str) -> tuple[str, str]:
    """("what to try", "what should happen") from a step that names its expected result, else (text, "")."""
    parts = re.split(r"(?i)[\s,;(–—-]*\bexpect(?:ed)?(?: result)?\s*[:=–—-]\s*", text, maxsplit=1)
    return (parts[0].strip(" .;"), parts[1].strip(" )")) if len(parts) == 2 else (text, "")


def where(ticket_body: str) -> str:
    """PC, phone, face or HQ, from the ticket's `area:` line. PC when it has none."""
    m = re.search(r"(?im)^\W*area:\W*([^\n]+)", ticket_body or "")
    area = m.group(1).lower() if m else ""
    return next((name for name, words in WHERE if any(w in area for w in words)), "PC")


def fill(feat: Feature, step: str | None, ticket_body: str = "") -> Feature:
    """Sets try, where and expect: the QA or changelog step when there is one, else the title."""
    feat.try_, feat.expect = split_expect(step or feat.title)
    n = feat.tickets[0] if feat.tickets else feat.prs[0]
    feat.expect = feat.expect or f"it does what #{n} says"
    feat.where = where(ticket_body)
    return feat


def line(f: Feature) -> str:
    prs = ",".join(f"#{n}" for n in f.prs)
    return (f"- [ ] **{clean(f.title, 90)}**: try: {clean(f.try_)} · where: {f.where} · expect: {clean(f.expect)} "
            f"<!-- {f.key} prs:{prs} -->")


def render(feats: list[Feature], since: str, rest: int = 0, cutoff: float | None = None) -> str:
    """The issue body. `cutoff` goes in a hidden marker, so a lost state file still knows where the next one starts."""
    more = f"\n\n{rest} more merged PR(s) wait for the next checklist." if rest else ""
    more += f"\n\n<!-- next:{cutoff:.3f} -->" if cutoff is not None else ""
    return (f"Dilshan, these merged since {since}. Try each one and tick its box when it works. A tick is final: the "
            "office stops polishing it, and its finished tickets close.\n\n" + "\n".join(line(f) for f in feats) +
            more + "\n\nFound a bug? Comment here in plain words: each comment becomes a bug ticket. Comment "
            "`confirmed` when you have finished. Until then a reminder comes every 15 minutes (none from 11pm to 7am).\n\n"
            "Office roles: never edit this issue. Only Dilshan ticks it (#2279).")


def parse(body: str) -> dict[str, bool]:
    """{marker key: ticked} for every checklist line of `body`."""
    out = {}
    for row in (body or "").splitlines():
        m = MARK.match(row)
        if m:
            out[f"{m.group(2)}:#{m.group(3)}"] = m.group(1) != " "
    return out


def next_since(body: str) -> float | None:
    """The cutoff render() hid in a checklist body, if it has one."""
    m = NEXT.search(body or "")
    return float(m.group(1)) if m else None


def due(now: float, last: float | None, merged: int, open_no: int | None, main_done: bool = False) -> bool:
    """Publish now? Never while one is open or nothing merged; the first one at once; then after EVERY, or after
    AFTER_MAIN when a milestone or epic closed."""
    if open_no or not merged:
        return False
    if last is None:
        return True
    return now - last >= (AFTER_MAIN if main_done else EVERY)
