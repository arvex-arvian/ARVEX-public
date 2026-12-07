"""Alerts to Dilshan: spoken at the PC, Telegram or ntfy when away."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..config import _env_bool
from .channels import (
    DesktopChannel,
    FaceChannel,
    NtfyChannel,
    PushChannel,
    SpokenChannel,
    TelegramChannel,
    ToastChannel,
)
from .notifier import Notifier
from .policy import Urgency, parse_quiet_hours
from .presence import Presence
from .webpush import STORE

if TYPE_CHECKING:
    from ..tvboard import TvBoard

__all__ = ["Notifier", "Urgency", "build_notifier"]


def build_notifier(settings: Any, hub: Any, assistant: Any) -> Notifier:
    dry_run = _env_bool("ARVEX_ALERTS_DRY_RUN", False)  # log what would be sent, send nothing
    from ..phone import shared_devices  # here, not at the top: arvex.phone imports this package

    board = build_tv_board(settings, hub, assistant)
    channels = [
        FaceChannel(board),
        SpokenChannel(assistant.say),
        DesktopChannel(settings.ui_url, lambda: assistant.desktop_toasts_on),
        ToastChannel(hub),
        TelegramChannel(settings.telegram_bot_token, settings.telegram_chat_id, dry_run=dry_run),
        NtfyChannel(settings.ntfy_topic, settings.ntfy_url, settings.ntfy_token, dry_run=dry_run),
        PushChannel(shared_devices(), STORE, dry_run=dry_run),
    ]
    presence = Presence(assistant.seconds_since_heard)
    notifier = Notifier(channels, parse_quiet_hours(settings.quiet_hours), presence.seconds_since_present,
                        presence_window=settings.presence_minutes * 60.0)
    board.cancel_urgent = lambda: notifier.cancel_urgent("tv")
    return notifier


def build_tv_board(settings: Any, hub: Any, assistant: Any) -> TvBoard:
    """The TV's alert cards and job rows (#84), fed by the `face` channel and the job manager."""
    # Here, not at the top: scripts that only send alerts (the office alarm) must not load the screens and vault.
    from ..monitors import list_monitors, renumber
    from ..screens import SAVED_FILE, load_saved_tv, parse_order
    from ..tvboard import TvBoard, configured_tv

    db_path = getattr(settings, "db_path", None)
    saved = Path(db_path).parent / SAVED_FILE if db_path else None
    order = parse_order(str(getattr(settings, "screen_numbers", "") or ""))
    board = TvBoard(hub, lambda: getattr(assistant, "screens", None),
                    lambda: load_saved_tv(saved) or configured_tv(settings),
                    lambda: renumber(list_monitors(), order), lambda: getattr(assistant, "guest_heard_at", None))
    if hub is not None:
        hub.on_message(board.on_face_message)  # the face's A key
    jobs = getattr(assistant, "jobs", None)
    if jobs is not None:
        jobs.on_change = board.job_changed
    if hasattr(assistant, "on_guest"):
        assistant.on_guest = board.guest_heard  # cards already up go private when a guest speaks
    return board
