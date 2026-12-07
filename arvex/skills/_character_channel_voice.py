"""The character channel's voice commands, its files and the final OK: a mixin for `CharacterChannelSkill`
(split out of `character_channel.py`, #1746)."""

from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import asdict
from pathlib import Path

from ..youtube import character as ch
from ..youtube.voiceover import VoiceoverFailed
from . import SkillContext
from ._character_channel_state import _and
from ._character_channel_text import (
    _MINE,
    _VOICE_NAME,
    _YOURS,
    OK_PREFIX,
    SAID_CANT_OPEN,
    SAID_GONE,
    SAID_OPENED,
    SAID_VOICE_MINE,
    SAID_VOICE_NONE,
    SAID_VOICE_SET,
    SAID_VOICE_YOURS,
    STATE,
)
from .shorts import new_folder

log = logging.getLogger(f"{__package__}.character_channel")  # the same logger as before the split


class _VoiceMixin:
    # -- voice commands

    def _allowed(self) -> list[ch.Voice]:
        """The profile's voices the character may use: never one of ARVEX's own."""
        return [v for v in self._profile.voices if v.id.lower() not in self.arvex_voices]

    def _choices(self) -> str:
        return _and([v.name for v in self._allowed()]) if self._allowed() else "none"

    async def _next_voice(self) -> str:
        allowed = [v.name for v in self._allowed()]
        if not allowed:
            return SAID_VOICE_MINE.format(name=self._profile.name, choices="none")
        current = self._state.voice
        nxt = allowed[(allowed.index(current) + 1) % len(allowed)] if current in allowed else allowed[0]
        return await self._set_voice(nxt)

    async def _voice_to(self, asked: str) -> str:
        name, choices = self._profile.name, self._choices()
        mine = {*_MINE, *(m.group(1) for v in self.arvex_voices if (m := _VOICE_NAME.match(v)))}
        if asked in _YOURS or asked in {self.owner.lower(), self.owner.lower() + "s"}:
            return SAID_VOICE_YOURS.format(name=name, choices=choices)
        voice = self._profile.voice_named(asked)
        if asked in mine or (voice is not None and voice not in self._allowed()):
            return SAID_VOICE_MINE.format(name=name, choices=choices)
        if voice is None:
            return SAID_VOICE_NONE.format(asked=asked.capitalize(), name=name, choices=choices)
        return await self._set_voice(voice.name)

    async def _set_voice(self, voice: str) -> str:
        self._state.voice = voice
        await self._save_state()
        return SAID_VOICE_SET.format(name=self._profile.name, voice=voice)

    def current_voice(self) -> ch.Voice:
        """The Edge voice the next video uses. VoiceoverFailed if it is one of ARVEX's own voices."""
        voice = self._profile.voice_named(self._state.voice) or self._profile.voices[0]
        if voice.id.lower() in self.arvex_voices:
            raise VoiceoverFailed("that's ARVEX's own voice")
        return voice

    # -- files (run in a thread)

    def _save_script(self, script: ch.CharacterScript) -> Path:
        assert self.root is not None
        folder = new_folder(self.root, self.clock().date(), ch.slugify(script.topic))
        ch.write_atomic(folder / ch.SCRIPT, json.dumps(script.to_json(), indent=2, ensure_ascii=False))
        return folder

    async def _save_state(self) -> None:
        assert self.root is not None
        path, data = self.root / STATE, json.dumps(asdict(self._state), indent=1)

        def write() -> None:
            path.parent.mkdir(parents=True, exist_ok=True)
            ch.write_atomic(path, data)

        try:
            await asyncio.to_thread(write)
        except OSError as exc:
            log.warning("The character channel's state could not be saved (%s)", type(exc).__name__)

    # -- the final OK

    async def ok_approved(self, ctx: SkillContext, ref: str) -> tuple[str, bool]:
        """Dilshan said yes at the PC to "publish Byte's video, <title>": open its folder (the video and
        `pack.md`) so he can post it himself. Never uploads anything. Not finished (it couldn't open) keeps the
        item waiting for another yes."""
        slug, _, name = ref.removeprefix(OK_PREFIX).partition("/")
        if self.profile is None or self.root is None or slug != self.profile.slug or not ch.FOLDER_RE.match(name):
            return SAID_GONE, True
        root = self.root
        folder = root / name

        def there() -> bool:
            return (not folder.is_symlink() and folder.is_dir() and (folder / ch.PACK_MD).is_file()
                    and folder.resolve().is_relative_to(root.resolve()))

        if not await asyncio.to_thread(there):
            return SAID_GONE, True
        if self.startfile is None:
            return SAID_CANT_OPEN, False
        try:
            await asyncio.get_running_loop().run_in_executor(None, self.startfile, str(folder))
        except OSError as exc:
            log.warning("The character video's folder didn't open (%s)", type(exc).__name__)
            return SAID_CANT_OPEN, False
        return SAID_OPENED, True
