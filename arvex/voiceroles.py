"""Who may do what, by voice (#254): the owner, family and guests.

Each enrolled person has a folder in `data/voice/<name>/` (their voiceprint). Their level is in `role.txt` there:

- owner: `dilshan` only, always. Everything, with the usual confirmations.
- family: anyone the owner names ("make amma family"). The simple helper with no personal context, plus
  FAMILY_TOOLS: volume, play and pause, open a well-known site.
- guest: everyone else, and the default for a new name. The guest helper (GUEST_TOOLS): chat, time, weather,
  timers, a coin.

Family and guests never get Confirm-tier actions, the owner's notes, mail, memory, earning, office, passwords or
messages, because both go through the guest path (#132), which has none of these. Only the owner's voice changes
a level. To change what a level may do, edit the tool lists here and the table in docs/VOICE_COMMANDS.md.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path

from .guest import GUEST_TOOLS
from .voiceid import EMBEDDING_FILE, ROLE_FILE

log = logging.getLogger(__name__)

OWNER, FAMILY, GUEST = "owner", "family", "guest"
ROLES = (OWNER, FAMILY, GUEST)
OWNER_NAME = "dilshan"  # the voice lock's own profile (voiceid.PROFILE); always the owner
NOT_PEOPLE = {"arvex", "model"}  # ARVEX's own voiceprint and the model cache live next to the profiles
FAMILY_TOOLS = GUEST_TOOLS | frozenset({"pc_volume", "pc_media", "open_site"})
FAMILY_LINE = ("You are talking with a member of the family. Besides the tools above you can also change the "
               "volume, play or pause music, and open a well-known website.")
_NAME = re.compile(r"[a-z][a-z0-9_-]{0,31}")


def role_of(voice_dir: Path, name: str | None) -> str | None:
    """The level of the enrolled person `name`, or None for nobody. A missing or odd role.txt means guest."""
    if not name:
        return None
    if name == OWNER_NAME:
        return OWNER
    try:
        role = (Path(voice_dir) / name / ROLE_FILE).read_text(encoding="utf-8").strip().lower()
    except OSError:
        return GUEST
    return role if role in (FAMILY, GUEST) else GUEST  # owner can't be given to anyone else


def set_role(voice_dir: Path, name: str, role: str) -> None:
    """Give an enrolled person (never the owner) the level `role`. Raises ValueError or OSError."""
    if name == OWNER_NAME or role not in (FAMILY, GUEST):
        raise ValueError("only family or guest, and never for the owner")
    folder = Path(voice_dir) / name
    if not folder.is_dir():
        raise ValueError("nobody enrolled by that name")
    tmp = folder / (ROLE_FILE + ".tmp")
    tmp.write_text(role + "\n", encoding="utf-8")
    tmp.replace(folder / ROLE_FILE)


def people(voice_dir: Path) -> dict[str, str]:
    """Everyone enrolled, name -> level, the owner first, then by name."""
    try:
        names = sorted(p.name for p in Path(voice_dir).iterdir()
                       if p.is_dir() and p.name not in NOT_PEOPLE and _NAME.fullmatch(p.name)
                       and (p / EMBEDDING_FILE).is_file())
    except OSError:
        return {}
    ordered = ([OWNER_NAME] if OWNER_NAME in names else []) + [n for n in names if n != OWNER_NAME]
    return {name: role_of(voice_dir, name) or GUEST for name in ordered}


def tools_for(role: str | None) -> frozenset[str]:
    """The tools a non-owner turn may use."""
    return FAMILY_TOOLS if role == FAMILY else GUEST_TOOLS
