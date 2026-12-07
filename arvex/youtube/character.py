"""The AI character's videos (#933): its public profile, the script rules, the line cards and the post pack.

Pure and testable: no Claude, no network and no voice here (`skills/character_channel.py` does those). Text from
Claude is data: it is checked by `problems()`, drawn on a card or written into the pack, never used as a path or
a command. Folder names come from `slugify()` only.

Split (#1766): `character_profile` (the profile, limits and prompts), `character_script` (the script and reading
Claude's reply), `character_rules` (the rules, prompts and history) and `character_cards` (poses and line cards).
The post pack stays here, and every name that moved is imported back.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from urllib.parse import urlparse

from . import policy  # noqa: F401
from .character_cards import (  # noqa: F401
    COUNTER_SIZE,
    CYAN,
    DIM,
    HEADLINE_SIZE,
    MARGIN,
    NAVY,
    POSE_SIZE,
    SMALL_SIZE,
    WHITE,
    _font,
    _wrapped,
    draw_line_card,
    make_line_clip,
    pose_file,
    pose_files,
)
from .character_profile import (  # noqa: F401
    _LINK,
    AI_LABEL_STEPS,
    AI_LINE,
    BANNED,
    CAPTION_MAX,
    CHARACTER_FIX,
    CHARACTER_SYSTEM,
    CHARACTER_USER,
    CHECKLIST,
    CLIP_SECONDS,
    CLIP_TIMEOUT,
    FOLDER_RE,
    HISTORY,
    HOOK_MAX,
    NO_QUESTION,
    PACK_MD,
    POINT_MAX,
    POINT_MIN,
    POST_JSON,
    PROFILE,
    SCRIPT,
    TITLE_MAX,
    WORDS_MAX,
    WORDS_MIN,
    Profile,
    Voice,
    load_profile,
    log,
)
from .character_rules import (  # noqa: F401
    earlier_videos,
    fill,
    fix_prompt,
    problems,
    question_problems,
    slugify,
    system_prompt,
)
from .character_script import (  # noqa: F401
    CharacterScript,
    Fact,
    _json_object,
    _strings,
    count_words,
    on_allowed_site,
    parse_script,
)
from .ffmpeg import ENCODE, FPS, HEIGHT, WIDTH, Runner  # noqa: F401
from .review import SAME_HOOK, _overlap, _words  # noqa: F401
from .titlecard import FONT_FILE  # noqa: F401


def _domains(script: CharacterScript) -> str:
    hosts = []
    for fact in script.facts:
        host = (urlparse(fact.url or "").hostname or "").removeprefix("www.")
        if host and host not in hosts:
            hosts.append(host)
    return ", ".join(hosts)


def post_pack(script: CharacterScript, profile: Profile, counter: int, voice: Voice) -> dict:
    """Titles, captions, hashtags, credits and the checks for each platform. Every caption ends with AI_LINE."""
    sources = _domains(script)
    urls = ", ".join(dict.fromkeys(f.url for f in script.facts if f.url))
    yt_title = f"{script.title} #Shorts" if len(script.title) <= 92 else script.title
    return {
        "character": profile.name, "counter": counter, "topic": script.topic,
        "youtube": {"title": yt_title,
                    "caption": f"{script.caption} Sources: {urls}. {profile.name} is an AI character. {AI_LINE}"},
        "instagram": {"title": script.title, "caption": f"{script.caption} Source: {sources}. {AI_LINE}"},
        "tiktok": {"title": script.title, "caption": f"{script.caption} Source: {sources}. {AI_LINE}"},
        "hashtags": list(profile.hashtags),
        "question": script.question or None,
        "sources": [{"claim": f.claim, "url": f.url} for f in script.facts],
        "credits": [f"Pictures: your own {profile.name} pose drawings ({', '.join(dict.fromkeys(script.poses))}).",
                    f"Voice: the edge-tts stock voice {voice.id}. Check its terms before you turn on any money "
                    "(#932).",
                    "Clips and music: none."],
        "ai_label": AI_LABEL_STEPS,
        "checklist": CHECKLIST,
    }


def render_pack(script: CharacterScript, pack: dict) -> str:
    lines = [f"# {pack['character']}'s video {pack['counter']}: {script.topic}", "",
             "Nothing here is posted by ARVEX. Post `short.mp4` yourself, with the AI label on.", ""]
    for key, name in (("youtube", "YouTube"), ("instagram", "Instagram"), ("tiktok", "TikTok")):
        lines += [f"## {name}", f"**Title:** {pack[key]['title']}", "", f"**Caption:** {pack[key]['caption']}", ""]
    lines += ["## Hashtags", " ".join(pack["hashtags"]) or "None.", "", "## Question comment",
              script.question or NO_QUESTION, "", "## Script"]
    lines += [f"- [{pose}] {line}" for pose, line in zip(script.poses, script.spoken(), strict=False)]
    lines += ["", "## Sources", "_From the model's memory and not checked. Open each link before you post._"]
    lines += [f"- {f['claim']}: {f['url']}" for f in pack["sources"]] or ["None."]
    lines += ["", "## Credits", *[f"- {c}" for c in pack["credits"]], "", "## Turn on the AI label"]
    for name, steps in pack["ai_label"].items():
        lines += [f"**{name}**", *[f"{i}. {s}" for i, s in enumerate(steps, 1)], ""]
    lines += ["## Pre-post check (every post)", *[f"- [ ] {c}" for c in pack["checklist"]]]
    return "\n".join(lines) + "\n"


def write_pack(folder: Path, script: CharacterScript, profile: Profile, counter: int, voice: Voice) -> Path:
    """`pack.md` (to read) and `post.json` (the same, for a later tool) in the video's folder."""
    pack = post_pack(script, profile, counter, voice)
    write_atomic(folder / POST_JSON, json.dumps(pack, indent=2, ensure_ascii=False))
    path = folder / PACK_MD
    write_atomic(path, render_pack(script, pack))
    return path


def write_atomic(path: Path, text: str) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)
