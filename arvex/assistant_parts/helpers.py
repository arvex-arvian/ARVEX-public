"""Module helpers of the conversation loop: task cancelling and logging, error lines, face speed."""

from __future__ import annotations

import asyncio
import logging

log = logging.getLogger("arvex.assistant")  # the moved code keeps logging under the old name


def _assistant():
    """arvex.assistant at run time, so a test that patches arvex.assistant.X still reaches the moved code."""
    from .. import assistant  # imported inside the function: arvex.assistant imports this package first
    return assistant


async def _cancel(task: asyncio.Task) -> None:
    """Cancel a task and wait for it to end.

    Unlike awaiting it inside suppress(CancelledError), this never swallows a
    cancellation of the caller, so ARVEX can always shut down.
    """
    task.cancel()
    await asyncio.wait({task})
    if not task.cancelled():
        task.exception()  # mark any error as seen; callers that care read task.result()


def _is_meaningful(text: str) -> bool:
    """Whisper invents short filler on noise; ignore utterances with no real words."""
    cleaned = "".join(ch for ch in text.lower() if ch.isalnum() or ch.isspace()).strip()
    if not cleaned:
        return False
    return cleaned not in {"you", "thank you", "thanks for watching", "bye", "uh", "um", "hmm"}


def log_face_speed(message: dict) -> None:
    """Log the frame rate the face reports once a minute (shown in --debug, where the log shows debug lines)."""
    def number(key: str) -> float | None:
        value = message.get(key)
        if not isinstance(value, (int, float)) or isinstance(value, bool):
            return None
        try:
            return float(value)
        except OverflowError:  # a huge whole number
            return None

    stall = number("stall")
    if stall is not None:  # one frame took this long: the face page or its graphics process was blocked
        log.info("Face: a frame took %.0f ms (%s)", stall,
                 "waiting for the sand" if message.get("held") is True or message.get("sandWait") is True
                 else "showing")
        return
    fps, slowest, quality = number("fps"), number("slowest"), number("quality")
    if fps is None:
        return
    face = message.get("face")
    log.debug("Face: %.0f fps, slowest frame %s ms, quality step %s, %s, design %s", fps,
             "?" if slowest is None else f"{slowest:.0f}", "?" if quality is None else f"{quality:.0f}",
             "graphics chip" if message.get("gpu") is True else "2D canvas",
             face if isinstance(face, str) and face.isalnum() and len(face) <= 20 else "?")


def describe_error(exc: Exception) -> str:
    try:
        import anthropic
    except ImportError:  # pragma: no cover
        anthropic = None
    if anthropic is not None:
        if isinstance(exc, anthropic.AuthenticationError):
            return "My API key was rejected. Please check the Anthropic key in the settings file."
        if isinstance(exc, anthropic.PermissionDeniedError):
            return "My API key isn't allowed to use that model."
        if isinstance(exc, anthropic.NotFoundError):
            return "That Claude model wasn't found. Please check the model name in the settings file."
        if isinstance(exc, anthropic.RateLimitError):
            return "I'm being rate limited at the moment. Give me a few seconds and try again."
        if isinstance(exc, anthropic.APIConnectionError):
            return "I can't reach my servers. Please check the internet connection."
        if isinstance(exc, anthropic.APIStatusError):
            return "My servers returned an error. Please try again in a moment."
    return "Something went wrong on my side. Please try again."


def _log_task_failure(task: asyncio.Task) -> None:
    if not task.cancelled() and task.exception() is not None:
        log.warning("A background task failed (%s).", type(task.exception()).__name__)


def _log_screens_failure(task: asyncio.Task) -> None:
    """The side screens replay in the background on waking; a failure there is logged, never raised."""
    if not task.cancelled() and task.exception() is not None:
        log.warning("The side screens didn't replay on waking (%s).", task.exception())
