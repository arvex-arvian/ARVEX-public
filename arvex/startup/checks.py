"""Start-up checks: `--check`, the speech model load, the silent-mic warning and the process priority."""

from __future__ import annotations

import asyncio
import logging

from .. import __version__
from ..audio import check_mic, list_input_devices, silent_mic_advice
from ..brain import Brain, create_client
from ..config import Settings
from ..providers import backup_from_env
from ..router import enabled as local_first_enabled
from ..sources import switches
from ..stt import WhisperTranscriber
from ..tts import EdgeSynthesizer, KokoroSynthesizer
from ..usage import FREE
from ..voices import preset_named
from .priority import ABOVE_NORMAL_PRIORITY, raise_priority  # noqa: F401 - moved there (#2129)
from .voice import DOWNLOAD_VOICE_HINT
from .wiring import build_transcriber

log = logging.getLogger("arvex")

SPEECH_RETRY_DELAYS = (2.0, 4.0, 8.0, 16.0)  # seconds to wait before each new try
SPEECH_FAILED_HINT = ("Check your internet connection, then restart ARVEX (Ctrl+C, then scripts\\run.bat). "
                      "Files that already downloaded are kept. If it still fails, check the ARVEX_WHISPER_ "
                      "lines in .env.")

WARM_UP_TIMEOUT = 15.0  # seconds start waits for the warm-up decode before carrying on


async def load_speech_model(transcriber: WhisperTranscriber, delays=SPEECH_RETRY_DELAYS, warm: bool = True) -> None:
    """Load (and on first run download) the speech model, retrying after a network hiccup, then warm it up."""
    for attempt, delay in enumerate((*delays, None), start=1):
        try:
            await asyncio.to_thread(transcriber.load)
            break
        except Exception as exc:
            if delay is None:
                raise
            log.warning("Loading speech recognition failed (%s). Trying again in %g s (try %d of %d)...",
                        exc, delay, attempt + 1, len(delays) + 1)
            await asyncio.sleep(delay)
    if not warm:
        return
    try:
        await asyncio.wait_for(asyncio.to_thread(transcriber.warm_up), WARM_UP_TIMEOUT)
    # 3.10 raises asyncio.TimeoutError. The decode carries on in its thread; the mic must not wait for it.
    except (TimeoutError, asyncio.TimeoutError):
        log.warning("Speech recognition warm-up is taking over %g s, carrying on", WARM_UP_TIMEOUT)
    except Exception as exc:  # the first sentence is only slower
        log.warning("Couldn't warm up speech recognition (%s)", type(exc).__name__)


async def warn_if_mic_silent(device) -> None:
    """Warn at startup when the chosen mic hears nothing, e.g. a muted headset that is the Windows default."""
    try:
        check = await asyncio.to_thread(check_mic, device)
    except Exception as exc:  # no mic or no audio library; starting the mic reports that
        log.debug("Couldn't measure the microphone: %s", exc)
        return
    if check.silent:
        log.warning("%s", silent_mic_advice(check, "Restart ARVEX: press Ctrl+C here, then type  scripts\\run.bat"
                                                   "  and press Enter."))


async def run_checks(settings: Settings) -> int:
    ok = True
    print(f"ARVEX {__version__} self-check\n")

    backup = backup_from_env()
    if backup is not None:
        ready, line = await backup.check()
        print(f"[{' OK ' if ready else 'WARN'}] Backup brain ({backup.kind}): {line}")
    if local_first_enabled():
        if backup is not None and backup.kind == "local":
            if switches().is_on(FREE):
                print("[ OK ] Local first: easy questions go to the brain on this PC, hard ones to Claude.")
            else:
                print("[WARN] ARVEX_LOCAL_FIRST is on but free models are off, so Claude answers everything. "
                      "Say \"use free models\" or set ARVEX_SOURCE_FREE=true.")
        else:
            print("[WARN] ARVEX_LOCAL_FIRST is on but there's no local backup brain, so Claude answers everything. "
                  "Set ARVEX_BACKUP_BRAIN=ollama (see docs/LOCAL_BRAIN.md).")
    if not settings.anthropic_api_key:
        if backup is None:
            print("[FAIL] ANTHROPIC_API_KEY is not set. Put it in the .env file, or set a backup brain.")
            ok = False
        else:
            print("[WARN] ANTHROPIC_API_KEY is not set: the backup brain answers, without tools.")
    else:
        brain = Brain(create_client(settings.anthropic_api_key), model=settings.model, effort=settings.effort,
                      user_name=settings.user_name)
        try:
            reply = "".join([part async for part in brain.reply("Say 'systems online' and nothing else.")])
            print(f"[ OK ] Claude ({settings.model}) replied: {reply.strip()!r}")
        except Exception as exc:
            print(f"[FAIL] Claude request failed: {exc}")
            ok = False

    if settings.tts != "local":
        try:
            audio = await EdgeSynthesizer(settings.voice, settings.voice_rate, settings.voice_pitch).synthesize(
                "Good day. All systems are online.")
            print(f"[ OK ] Voice {settings.voice} works ({len(audio) // 1024} KB of audio)")
        except Exception as exc:
            print(f"[FAIL] Text-to-speech failed: {exc}")
            ok = False

    await check_sinhala_voice(settings)  # only ever a warning: Sinhala is an extra

    local = KokoroSynthesizer(settings.local_voice_dir, settings.local_voice,
                              preset=preset_named(settings.voice_preset))
    if not local.ready:
        status = "[FAIL]" if settings.tts == "local" else "[WARN]"
        print(f"{status} The backup voice (for when the internet voice is down) isn't downloaded.")
        print(f"       {DOWNLOAD_VOICE_HINT}")
        ok = ok and settings.tts != "local"
    elif settings.tts != "edge":
        try:
            audio = await local.synthesize("Good day. All systems are online.")
            print(f"[ OK ] Backup voice {settings.local_voice} works ({len(audio) // 1024} KB of audio)")
        except Exception as exc:
            print(f"[{'FAIL' if settings.tts == 'local' else 'WARN'}] The backup voice failed: {exc}")
            ok = ok and settings.tts != "local"

    try:
        mics = list_input_devices()
        print(f"[ OK ] Found {len(mics)} microphone(s)" if mics else "[WARN] No microphones found")
        for name in mics:
            print(f"         {name}")
    except Exception as exc:
        print(f"[WARN] Couldn't list microphones: {exc}")

    try:
        check = await asyncio.to_thread(check_mic, settings.mic_device)
        if check.silent:
            advice = silent_mic_advice(check, "Run the check again: type  .venv\\Scripts\\python -m arvex --check"
                                              "  and press Enter.")
            print("[WARN] " + advice.replace("\n", "\n       "))
        else:
            print(f'[ OK ] Microphone "{check.name}" picks up sound')
    except Exception as exc:
        print(f"[WARN] Couldn't test the microphone: {exc}")

    try:
        transcriber = build_transcriber(settings)
        await load_speech_model(transcriber, warm=False)
        if transcriber.model_name != settings.whisper_model:  # it fell back: say so, it hears much worse (#919)
            print(f"[WARN] Speech recognition model {settings.whisper_model} didn't load, so {transcriber.model_name} "
                  "is used, which mishears more. Check the internet and run the check again to download it.")
        else:
            print(f"[ OK ] Speech recognition model {transcriber.model_name} loaded ({transcriber.device})")
    except Exception as exc:
        print(f"[FAIL] Speech recognition failed to load: {exc}")
        print("       Check your internet connection and run the check again. Files that already downloaded are kept.")
        ok = False

    print("\nAll good. Run `python -m arvex` to start." if ok else "\nSome checks failed; see above.")
    return 0 if ok else 1


async def check_sinhala_voice(settings: Settings) -> bool:
    """--check line for the Sinhala voice: [ OK ] or [WARN], never a failure."""
    if settings.sinhala_voice is None or settings.tts == "local":
        why = "ARVEX_SINHALA_VOICE=off" if settings.sinhala_voice is None else "ARVEX_TTS=local"
        print(f"[WARN] The Sinhala voice is off ({why}), so Sinhala replies are only shown on the face.")
        return False
    try:
        audio = await asyncio.wait_for(EdgeSynthesizer(settings.sinhala_voice).synthesize("සුභ උදෑසනක්."), 15.0)
        print(f"[ OK ] Sinhala voice {settings.sinhala_voice} works ({len(audio) // 1024} KB of audio)")
        return True
    except Exception as exc:
        print(f"[WARN] The Sinhala voice {settings.sinhala_voice} failed: {exc}. Sinhala replies are shown on "
              "the face instead.")
        return False
