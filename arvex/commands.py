"""Spoken commands ARVEX handles itself, without asking Claude."""

from __future__ import annotations

# The commands moved to commands_<part>.py in #1728; every name other code imports is re-exported here.
from .commands_control import (  # noqa: F401
    ALREADY_ON_REPLY,
    RESUMED_REPLY,
    STOPPED_IDLE_REPLY,
    STOPPED_REPLY,
    is_stop_command,
    jobs_command,
    sleep_command,
    stop_command,
    wake_up_command,
)
from .commands_face import (  # noqa: F401
    FACE_NAMES,
    SPOKEN_FACE,
    face_command,
    face_reply,
    screenshot_command,
    screenshot_reply,
)
from .commands_memory import actions_command, memory_command, summary_command  # noqa: F401
from .commands_notes import (  # noqa: F401
    _plain_sentence,
    clean_topic,
    meeting_recap_question,
    notes_command,
    notes_local_only_command,
    notes_source_command,
)
from .commands_toggles import (  # noqa: F401
    SEARCH_OFF_REPLY,
    SEARCH_ON_REPLY,
    TOASTS_ALREADY_OFF,
    TOASTS_ALREADY_ON,
    TOASTS_OFF,
    TOASTS_ON,
    WAKE_ALREADY_OFF,
    WAKE_ALREADY_ON,
    WAKE_NEVER_BUILT,
    WAKE_OFF,
    WAKE_ON,
    console_command,
    desktop_toasts_command,
    interruptions_command,
    wake_command,
    web_search_command,
)
from .commands_voice import preset_command, preset_reply, voice_command, voice_question  # noqa: F401
