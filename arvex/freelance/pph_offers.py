"""PeoplePerHour offers, one a day (#1077): read the 7 offers from the office's offers file.

`pph-offers.md` is a table, one row per day: title, a link to the service's section in `contra-texts.md` (the
description and deliverables, word for word), price, delivery time and cover. The parser follows each link to its
`## Service X: ...` heading and reads the **Description** and **Deliverables** parts there. Pure: no network, no
Claude, only these two files. Links must stay inside `dilshans-requests/`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from ..config import PROJECT_ROOT

REQUESTS = PROJECT_ROOT / "dilshans-requests"
OFFERS_FILE = REQUESTS / "earning" / "2026-10-29-peopleperhour" / "pph-offers.md"

# What ARVEX says for each day: the titles hold "CI/CD", ".NET" and "AI", which the voice reads badly. The same
# word names the cover ("the Kubernetes cover").
SHORT_NAMES = {1: "GitHub Actions", 2: "Docker", 3: "Kubernetes", 4: "AI deploy", 5: "Azure migration",
               6: "Grafana", 7: "chatbot"}

_ROW = re.compile(r"^\|\s*Day\s+(\d+)\s*\|([^|]*)\|\s*\[[^\]]*\]\(([^)#\s]+)#([^)\s]+)\)\s*\|\s*US\$\s*(\d+)\s*\|"
                  r"\s*(\d+)\s*days?\s*\|\s*\[([^\]]+)\]", re.I)
_HEADING = re.compile(r"^#{2,3}\s+(.+?)\s*$")
_PART = re.compile(r"^\*\*([^*]+)\*\*\s*$")


@dataclass(frozen=True)
class Offer:
    day: int
    title: str
    description: str
    deliverables: tuple[str, ...]
    price_usd: int
    delivery_days: int
    cover: str  # the cover's file name only

    @property
    def short(self) -> str:
        return SHORT_NAMES.get(self.day, f"day {self.day}")


class OfferFileError(ValueError):
    """The offers file or a section it links to can't be used. The message says which day and why."""


def slug(heading: str) -> str:
    """A heading's anchor as GitHub writes it: lower case, punctuation dropped, spaces to hyphens."""
    return re.sub(r"[^\w\- ]", "", heading.strip().lower()).replace(" ", "-")


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError as exc:
        raise OfferFileError(f"{path.name} can't be read ({type(exc).__name__})") from exc


def _section(text: str, anchor: str) -> list[str] | None:
    """The lines under the heading with this anchor, up to the next heading of any level."""
    lines = text.splitlines()
    for i, line in enumerate(lines):
        found = _HEADING.match(line)
        if found and slug(found.group(1)) == anchor:
            body = []
            for rest in lines[i + 1:]:
                if rest.startswith("#"):
                    break
                body.append(rest)
            return body
    return None


def _part(lines: list[str], name: str) -> list[str]:
    """The lines after a `**Name**` line, up to the next `**...**` line or `---`."""
    out: list[str] | None = None
    for line in lines:
        found = _PART.match(line.strip())
        if out is None:
            if found and found.group(1).strip().lower() == name:
                out = []
            continue
        if found or line.strip() == "---":
            break
        out.append(line)
    return out or []


def _paragraphs(lines: list[str]) -> str:
    text = "\n".join(line.rstrip() for line in lines).strip()
    return re.sub(r"\n{3,}", "\n\n", text)


def _linked(base: Path, link: str, allowed: Path) -> Path:
    target = (base / link).resolve()
    if not target.is_relative_to(allowed.resolve()):
        raise OfferFileError(f"{link} is outside {allowed.name}")
    return target


def parse_offers(path: Path = OFFERS_FILE, allowed: Path = REQUESTS) -> list[Offer]:
    """Every offer in the file, in day order. Raises OfferFileError with a clear reason when one can't be read."""
    offers: list[Offer] = []
    texts: dict[Path, str] = {}
    for line in _read(path).splitlines():
        row = _ROW.match(line.strip())
        if row is None:
            continue
        day, title, link, anchor = int(row.group(1)), " ".join(row.group(2).split()), row.group(3), row.group(4)
        target = _linked(path.parent, link, allowed)
        if target not in texts:
            texts[target] = _read(target)
        body = _section(texts[target], anchor)
        if body is None:
            raise OfferFileError(f"Day {day}: no section #{anchor} in {target.name}")
        description = _paragraphs(_part(body, "description"))
        deliverables = tuple(m.group(1).strip() for m in (re.match(r"^\s*[-*]\s+(.+)$", x)
                                                         for x in _part(body, "deliverables")) if m)
        if not title or not description:
            raise OfferFileError(f"Day {day}: the title or the description in #{anchor} is empty")
        offers.append(Offer(day, title, description, deliverables, int(row.group(5)), int(row.group(6)),
                            Path(row.group(7)).name))
    if not offers:
        raise OfferFileError(f"{path.name} has no offer rows")
    if [o.day for o in offers] != list(range(1, len(offers) + 1)):
        raise OfferFileError(f"{path.name}: the days aren't 1, 2, 3 and so on in order")
    return offers
