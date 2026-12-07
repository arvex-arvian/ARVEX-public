"""Asking ARVEX from the phone: a voice recording, and the Siri Shortcut's question with its held text or call.

Moved out of `create_phone_app` (#1713). `ask` reads ASK_GAP and ASK_TIMEOUT from `arvex.phone` at call time, so a
patch there still applies.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable

import numpy as np
from aiohttp import web

from .audio import DECODE_TIMEOUT
from .commands import stop_command
from .heard import read_answer
from .phone_actions import NEEDS_YES, clean_action, event_times, read_back
from .phone_guard import bearer
from .phone_keys import HeldAction, _hash
from .phone_limits import (
    ASK_BUSY,
    ASK_CANCELLED,
    ASK_DONE,
    ASK_TIMED_OUT,
    CANCEL_LINES,
    DONE_LINES,
    HANDS_FREE_SECONDS,
    HOLD_SECONDS,
    MAX_ASK_CHARS,
    MAX_REPLY_CHARS,
    NEAR_SILENT_SECONDS,
    NEAR_WAKE,
    RESUME_AT_PC,
    SAMPLE_RATE,
    TRANSCRIBE_TIMEOUT,
    VOICE_SECONDS,
)
from .phone_state import PhoneState, VoiceTurn

log = logging.getLogger("arvex.phone")  # the logger name from before the split
DROPPED = {"ok": True, "text": "", "dropped": True}  # a follow clip with no words, or one outside its window


def ask_reply(reply: str, actions: list[dict] | None = None, status: int = 200) -> web.Response:
    return web.json_response({"reply": reply, "actions": actions or []}, status=status,
                             headers={"Cache-Control": "no-store"})


def ask_routes(s: PhoneState) -> dict[str, Callable]:
    """voice and ask."""
    hub, devices, transcribe, decoder, wake = s.hub, s.devices, s.transcribe, s.decoder, s.wake
    need_token, phone_context, held, in_flight, ask_times, pending_confirm = (
        s.need_token, s.phone_context, s.held, s.in_flight, s.ask_times, s.pending_confirm)

    async def voice(request: web.Request) -> web.Response:
        """A recording from the phone: transcribe it here, then ask ARVEX.

        `?listen=wake` is the phone listening hands-free: like the PC's own mic, only speech that starts
        with the wake word goes on to ARVEX, and the rest is dropped here. "ARVEX" on its own answers
        `awake`, so the phone sends what's said next without the wake word.

        `?listen=follow` is the phone listening just after ARVEX answered it (#1970). The wake word is skipped only
        while this phone's follow-up window is open (`PhoneState.follow_open`); otherwise the clip takes the wake
        path, and a clip that fails it is `dropped`. Any other `listen` value is treated as `wake`, so an unknown
        mode never skips the wake check.
        """
        need_token(request)
        token_hash = _hash(bearer(request) or "")
        mode = request.query.get("listen", "")
        hands_free, follow = mode != "", mode == "follow"
        heard = transcribe()
        if heard is None:
            return web.json_response({"ok": False, "error": "Speech recognition is off on the PC. Type instead."},
                                     status=503)
        data = await request.read()
        if not data:
            raise web.HTTPBadRequest(text="No audio")
        try:
            audio = await asyncio.wait_for(asyncio.to_thread(decoder, data), DECODE_TIMEOUT)
            seconds = HANDS_FREE_SECONDS if hands_free else VOICE_SECONDS
            audio = np.asarray(audio, dtype=np.float32)[: seconds * SAMPLE_RATE]
            text = (await asyncio.wait_for(heard(audio), TRANSCRIBE_TIMEOUT)).strip() if audio.size else ""
        except asyncio.TimeoutError:
            log.warning("Phone recording took too long to transcribe")
            return web.json_response({"ok": False, "error": "That took too long. Try a shorter message."}, status=504)
        except Exception as exc:  # a recording PyAV can't read, or the speech model failing
            log.warning("Couldn't transcribe a phone recording (%s)", type(exc).__name__)
            return web.json_response({"ok": False, "error": "I couldn't hear that recording. Try again."}, status=422)
        if not text:
            # No words, so the reason only (#834): a mumble, or the phone hearing silence.
            log.info("A phone clip had no words in it (%.1f s)", audio.size / SAMPLE_RATE)
            if follow:  # the room after a reply, most likely: the phone stays quiet about it
                return web.json_response(DROPPED, headers={"Cache-Control": "no-store"})
            # A long clip with no words is most likely a mumbled request; a short one, a clap or a door (#1444).
            if hands_free and audio.size >= NEAR_SILENT_SECONDS * SAMPLE_RATE:
                return web.json_response({"ok": True, "text": "", "near": True}, headers={"Cache-Control": "no-store"})
        if text and follow and s.follow_open(token_hash):
            log.info("Took a hands-free phone clip as a follow-up, without the wake word")
        elif text and hands_free:
            heard_wake = wake.match(text)
            if not heard_wake.detected:
                log.info("Dropped a hands-free phone clip without the wake word (closest %.0f of %.0f needed)",
                         heard_wake.score, wake.threshold)
                if follow:  # its follow-up window was shut: dropped like a wake clip, with no "say ARVEX" hint
                    return web.json_response(DROPPED, headers={"Cache-Control": "no-store"})
                body = {"ok": True, "text": ""}
                if wake.near_miss(text, NEAR_WAKE, heard_wake):
                    body["near"] = True
                return web.json_response(body, headers={"Cache-Control": "no-store"})
            text = heard_wake.command
            if not text:
                return web.json_response({"ok": True, "text": "", "awake": True}, headers={"Cache-Control": "no-store"})
        if text and stop_command(text) == "resume":
            return web.json_response({"ok": False, "text": text, "error": RESUME_AT_PC}, status=403)
        if text:
            if hands_free:  # its reply, once seen through, opens this phone's follow-up window
                s.voice_turns[token_hash] = VoiceTurn()
            s.asker[0] = token_hash  # a "turn on hands-free" in this clip goes back to this phone only
            await hub.handle_message({"type": "ask", "text": text[:MAX_ASK_CHARS], "remote": True})
        return web.json_response({"ok": True, "text": text}, headers={"Cache-Control": "no-store"})

    def add_to_today(action: dict) -> None:
        """An event added for today joins the phone's calendar now, so "what's on today?", free time and the
        10-minute warning see it before the phone next sends its own list (#9)."""
        try:
            start, end, all_day = event_times(action)
            if not phone_context.add_event(action["title"], start, end, all_day):
                log.debug("Event not merged into today's list")
        except Exception:  # the yes must still reach the Shortcut
            log.debug("Merging the event into today's list failed", exc_info=True)

    async def ask(request: web.Request) -> web.Response:
        """The Siri Shortcut's question (#191): wait for the whole turn, answer with words and phone actions.

        A text or a call is never returned on the turn that proposed it. It is read back and held for one
        yes from the same token; the yes is judged here, without Claude.
        """
        from . import phone  # ASK_GAP and ASK_TIMEOUT are read there at call time, so a patch there still applies
        need_token(request)
        token_hash = _hash(bearer(request) or "")
        try:
            body = await request.json()
        except (ValueError, UnicodeDecodeError):
            raise web.HTTPBadRequest(text="Send JSON") from None
        text = body.get("text") if isinstance(body, dict) else None
        if not isinstance(text, str) or not text.strip() or len(text) > MAX_ASK_CHARS:
            raise web.HTTPBadRequest(text=f"Send some text, up to {MAX_ASK_CHARS} characters")
        text = text.strip()
        if stop_command(text) == "resume":
            return ask_reply(RESUME_AT_PC, status=403)
        # The one hold is single-use: whatever this ask is, the hold is gone after it.
        hold, held[:] = (held[0] if held else None), []
        if hold is not None and hold.token_sha256 == token_hash:
            kind = hold.action["kind"]
            if devices.clock() <= hold.expires and read_answer(text)[0] == "yes":
                if kind == "event":
                    add_to_today(hold.action)
                return ask_reply(DONE_LINES.get(kind, ASK_DONE), [hold.action])
            return ask_reply(CANCEL_LINES.get(kind, ASK_CANCELLED))
        loop = asyncio.get_running_loop()
        if in_flight or pending_confirm or loop.time() - ask_times.get(token_hash, -phone.ASK_GAP) < phone.ASK_GAP:
            return ask_reply(ASK_BUSY, status=409)
        ask_times[token_hash] = loop.time()
        try:
            turn, future = hub.turns.open()
        except RuntimeError:
            return ask_reply(ASK_BUSY, status=409)
        in_flight.append(True)
        s.asker[0] = token_hash
        try:
            await hub.handle_message({"type": "ask", "text": text, "remote": True, "turn": turn, "brief": True})
            result = await asyncio.wait_for(future, phone.ASK_TIMEOUT)
        except asyncio.TimeoutError:
            log.warning("A Shortcut ask took too long")
            return ask_reply(ASK_TIMED_OUT, status=504)
        finally:
            hub.turns.drop(turn)  # also when the Shortcut hung up: the turn still runs, its answer goes nowhere
            in_flight.clear()
        actions = [a for a in (clean_action(raw) for raw in result.actions) if a is not None]
        reply = result.reply.strip()[:MAX_REPLY_CHARS] or ASK_DONE
        needs_yes = next((a for a in actions if a["kind"] in NEEDS_YES), None)
        if needs_yes is None:
            return ask_reply(reply, actions)
        # Held until a yes. What is read back is built from the action, so it is exactly what would be sent.
        held[:] = [HeldAction(token_hash, needs_yes, devices.clock() + HOLD_SECONDS)]
        rest = [a for a in actions if a["kind"] not in NEEDS_YES]
        return ask_reply(read_back(needs_yes, phone_context.clock()), rest)

    return {"voice": voice, "ask": ask}
