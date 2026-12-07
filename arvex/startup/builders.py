"""Builders `build_assistant` uses: the memory, lists, transcriber and notes runner, and feeding the redactor.

Moved out of `wiring.py` (#1757), which re-exports them so `from arvex.startup.wiring import X` keeps working.
"""

from __future__ import annotations

import logging
import time

from ..assistant import NotesRunnerFactory
from ..config import Settings
from ..hub import UIHub
from ..lists import ListBook
from ..memory import MemoryStore
from ..notes.capture import AudioKeeper, build_capture
from ..notes.runner import NotesRunner
from ..store import Store, StoreError
from ..stt import WhisperTranscriber, load_fixups, load_vocabulary
from ..tools.lists import ListsTool

log = logging.getLogger("arvex")

NOTES_CPU_THREADS = 2  # the meeting transcript leaves the rest of the CPU to the wake check


def build_memory(settings: Settings) -> MemoryStore | None:
    """Open the local database for long-term memory; ARVEX runs without it if that fails."""
    if not settings.memory_enabled:
        return None
    try:
        memory = MemoryStore(Store(settings.db_path))
        from ..memory_embed import scorer_from_env  # #34: off unless ARVEX_MEMORY_EMBED_MODEL is set

        memory.meaning = scorer_from_env()
        memory.warm_meaning()
        return memory
    except (StoreError, OSError) as exc:
        log.warning("Memory is off: %s", exc)
        return None


def build_lists_tool(settings: Settings, hub: UIHub) -> ListsTool | None:
    """Lists share the local database; ARVEX runs without them if it won't open."""
    try:
        store = Store(settings.db_path)
    except (StoreError, OSError) as exc:
        log.warning("The database didn't open (%s), so lists are off.", exc)
        return None
    return ListsTool(ListBook(store), hub.send_list)


def build_transcriber(settings: Settings, model: str | None = None, cpu_threads: int = 0,
                      beam_size: int | None = None) -> WhisperTranscriber:
    """Whisper with your own words (data/vocabulary.txt) and repeat-mishear fixes (data/fixups.txt)."""
    data = settings.db_path.parent
    return WhisperTranscriber(model or settings.whisper_model, settings.whisper_device, settings.whisper_compute_type,
                              beam_size=beam_size or settings.whisper_beam_size,
                              vocabulary=load_vocabulary(data / "vocabulary.txt"),
                              fixups=load_fixups(data / "fixups.txt"),
                              cpu_threads=cpu_threads or settings.whisper_threads)


def build_notes_runner_factory(settings: Settings, main_transcriber: WhisperTranscriber | None) -> NotesRunnerFactory:
    """How the assistant makes the runner for one meeting.

    The notes model is the main transcriber when it is the same model (one copy in memory, one decode lock).
    Otherwise it is a second transcriber with its own lock and 2 CPU threads, loaded at the first chunk, so a
    meeting decode never holds up the wake check.
    """
    shared = main_transcriber is not None and settings.notes_model == settings.whisper_model
    own: list[WhisperTranscriber] = []

    def factory(session, mic, source, on_notice, on_crash) -> NotesRunner:
        if shared:
            transcriber = main_transcriber
        else:
            if not own:
                own.append(build_transcriber(settings, settings.notes_model, NOTES_CPU_THREADS, beam_size=1))
            transcriber = own[0]
        capture = build_capture(settings, on_notice, mic, source)
        keeper = None
        if settings.notes_keep_audio:
            keeper = AudioKeeper(f"{time.strftime('%Y%m%d-%H%M')}-{session.topic}")
        return NotesRunner(capture, transcriber, session, keeper, on_crash)

    return factory


def feed_redactor(settings: Settings) -> None:
    """Teach the redactor the saved Windows vault values, so they never reach a log, Claude or the face (#371).
    Bitwarden values arrive when it is unlocked in this process. ARVEX runs without it if this fails."""
    from ..vault.credman import CredentialManagerBackend
    from ..vault.select import vault_kind
    from ..vault.types import UnlockProof

    if vault_kind() != "windows":
        return
    try:
        CredentialManagerBackend(Store(settings.db_path)).unlock(UnlockProof())
    except Exception as exc:  # never the entries themselves
        log.warning("Saved passwords can't be hidden from logs this run (%s).", type(exc).__name__)
