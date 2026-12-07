"""Passwords never reach logs, Claude, notes or the face (#371). The canary is a made-up saved value."""

import asyncio
import logging
import re
import time
from pathlib import Path

import numpy as np

from arvex.assistant import SAID_SPOKEN_SECRET, Assistant
from arvex.brain import Brain
from arvex.console import setup_logging
from arvex.hub import UIHub
from arvex.store import Store
from arvex.summaries import Summariser, SummaryStore
from arvex.vault import Binding, CredentialManagerBackend, SecretStr, UnlockProof
from arvex.vault.redact import MASK, REDACTOR, RedactingTranscriber, Redactor

from .fakes import FakeBrain, FakeClient, FakeMic, FakeSynth, FakeTranscriber, RecordingHub
from .test_assistant import FAST_VAD, running, wait_for  # noqa: F401  (running is a fixture)
from .test_vault import FakeKeyring

CANARY = "canary-Zq8!pass"
USER = "canary.user77"


def test_scrub_replaces_every_value_and_the_longest_first():
    r = Redactor()
    r.learn(SecretStr("hunter2x"))
    r.learn(SecretStr("hunter2xlong"))
    assert r.scrub("a hunter2xlong b hunter2x c") == f"a {MASK} b {MASK} c"


def test_nothing_learned_changes_nothing():
    r = Redactor()
    payload = {"a": ["x", ("y",)]}
    assert r.scrub("anything") == "anything"
    assert r.scrub_obj(payload) is payload
    assert not r.found("anything")


def test_short_values_are_ignored():
    r = Redactor()
    r.learn("abc")
    assert r.scrub("abc and cab") == "abc and cab" and not r.found("abc")


def test_clear_forgets_everything():
    r = Redactor()
    r.learn(CANARY)
    r.clear()
    assert r.scrub(CANARY) == CANARY and not r.found(CANARY)


def test_scrub_obj_walks_copies_and_leaves_the_original():
    r = Redactor()
    r.learn(CANARY)
    original = {"messages": [{"role": "user", "content": f"pw {CANARY}"}], "n": 3, "t": (CANARY, 1)}
    clean = r.scrub_obj(original)
    assert clean == {"messages": [{"role": "user", "content": f"pw {MASK}"}], "n": 3, "t": (MASK, 1)}
    assert CANARY in original["messages"][0]["content"]


def test_found_undoes_spacing_and_case():
    r = Redactor()
    r.learn("hunter22")
    assert r.found("it is Hunter 22 ok") and r.found("HUNTER-22")
    assert not r.found("hunter 23")


def test_repr_shows_only_a_count():
    r = Redactor()
    r.learn(CANARY)
    assert CANARY not in repr(r) and "1" in repr(r)


def test_two_kb_against_twenty_secrets_is_under_a_millisecond():
    r = Redactor()
    for n in range(20):
        r.learn(f"secret-value-{n:02d}-xyz")
    text = ("The quick brown fox jumps over the lazy dog. " * 45)[:2000] + " secret-value-07-xyz"
    best = min(_time(lambda: r.scrub(text)) for _ in range(20))
    assert MASK in r.scrub(text) and best < 0.001


def _time(fn) -> float:
    start = time.perf_counter()
    fn()
    return time.perf_counter() - start


def make_backend(tmp_path):
    store = Store(tmp_path / "arvex.db")
    kr = FakeKeyring()
    backend = CredentialManagerBackend(store, kr)
    backend.add("work-jira", SecretStr(USER), SecretStr(CANARY), Binding("site", "https://jira.example.com"))
    REDACTOR.clear()  # as if ARVEX had just started
    return backend


def test_unlock_feeds_the_redactor_and_lock_clears_it(tmp_path):
    backend = make_backend(tmp_path)
    assert REDACTOR.scrub(CANARY) == CANARY  # nothing known yet
    backend.unlock(UnlockProof())
    assert REDACTOR.scrub(f"{USER}/{CANARY}") == f"{USER}/{MASK}"
    backend.lock()
    assert REDACTOR.scrub(CANARY) == CANARY


def test_adding_a_secret_teaches_the_redactor(tmp_path):
    store = Store(tmp_path / "arvex.db")
    CredentialManagerBackend(store, FakeKeyring()).add(
        "x", SecretStr(USER), SecretStr(CANARY), Binding("site", "https://a.example.com"))
    assert REDACTOR.scrub(CANARY) == MASK


def test_a_saved_user_name_is_not_a_secret(tmp_path):
    # A name like "Dilshan" must not be masked in logs or Claude requests, nor drop a spoken turn.
    backend = make_backend(tmp_path)
    backend.unlock(UnlockProof())
    assert REDACTOR.scrub(f"Hi {USER}") == f"Hi {USER}"
    assert not REDACTOR.found(f"what time is it, {USER}")
    backend.add("other", SecretStr("Dilshan"), SecretStr("pw-other-99"), Binding("site", "https://c.example.com"))
    REDACTOR.clear()
    backend.unlock(UnlockProof())
    assert REDACTOR.scrub("Hey Dilshan, what time is it") == "Hey Dilshan, what time is it"
    assert not REDACTOR.found("Hey Dilshan, what time is it")
    assert REDACTOR.scrub("pw-other-99") == MASK


def test_one_unreadable_entry_does_not_stop_the_rest(tmp_path):
    backend = make_backend(tmp_path)
    backend.add("bad", SecretStr("uuuu1"), SecretStr("pppp1"), Binding("site", "https://b.example.com"))
    backend._kr.items[("ARVEX/bad", "vault")] = "not json"
    REDACTOR.clear()
    backend.unlock(UnlockProof())
    assert REDACTOR.scrub(CANARY) == MASK


# --- the five exits ---------------------------------------------------------------------------------------------

def test_log_file_and_console_never_hold_the_value_even_in_a_traceback(tmp_path):
    import io

    REDACTOR.learn(CANARY)
    stream, path = io.StringIO(), tmp_path / "arvex.log"
    setup_logging(stream=stream, log_path=path)
    log = logging.getLogger("arvex.test")
    log.info("logging in with %s", CANARY)
    try:
        raise RuntimeError(f"boom {CANARY}")
    except RuntimeError:
        log.exception("Turn failed")
    for handler in logging.getLogger().handlers:
        handler.flush()
    written = path.read_text(encoding="utf-8")
    assert CANARY not in written and CANARY not in stream.getvalue()
    assert MASK in written and "Traceback" in written


async def test_the_claude_request_is_scrubbed_but_history_keeps_nothing_leaked():
    REDACTOR.learn(CANARY)
    client = FakeClient([["Done."]])
    brain = Brain(client, model="claude-opus-5-5")
    await _drain(brain.reply(f"my password is {CANARY}"))
    sent = repr(client.requests[0])
    assert CANARY not in sent and MASK in sent
    assert "[secret] in square brackets" in client.requests[0]["system"][0]["text"]


async def _drain(stream) -> str:
    return "".join([part async for part in stream])


async def test_a_summary_request_is_scrubbed(tmp_path):
    REDACTOR.learn(CANARY)
    client = FakeClient(notes=["A short note."])
    with Store(tmp_path / "s.db") as store:
        summariser = Summariser(client, SummaryStore(store, asyncio.get_running_loop().run_in_executor), "m")
        await summariser._call(f"user: pw {CANARY}")
    assert CANARY not in repr(client.note_requests) and MASK in repr(client.note_requests)


class FakeSocket:
    def __init__(self) -> None:
        self.frames: list[dict] = []

    async def send_json(self, message: dict) -> None:
        self.frames.append(message)


async def test_face_messages_and_watchers_get_the_scrubbed_copy():
    REDACTOR.learn(CANARY)
    hub, ws, watched = UIHub(), FakeSocket(), []
    hub.clients.add(ws)
    hub.watch(watched.append)
    message = {"type": "transcript", "role": "assistant", "text": f"it is {CANARY}"}
    await hub.broadcast(message)
    assert ws.frames == [{"type": "transcript", "role": "assistant", "text": f"it is {MASK}"}]
    assert watched == ws.frames
    assert message["text"].endswith(CANARY)  # the caller's own dict is untouched


async def test_locked_or_empty_vault_changes_nothing():
    hub, ws = UIHub(), FakeSocket()
    hub.clients.add(ws)
    await hub.broadcast({"type": "transcript", "role": "user", "text": CANARY})
    assert ws.frames[0]["text"] == CANARY


class TextTranscriber:
    """No transcribe_scored, like a minimal engine."""

    def __init__(self, text: str) -> None:
        self.text = text

    async def transcribe(self, audio, hint=""):
        return self.text


async def test_transcriber_wrapper_hides_the_whole_utterance():
    REDACTOR.learn(CANARY)
    audio = np.zeros(10, dtype=np.float32)
    wrapped = RedactingTranscriber(TextTranscriber(f"log me in, it's {CANARY}, thanks"))
    assert await wrapped.transcribe(audio) == MASK
    assert tuple(await wrapped.transcribe_scored(audio)) == (MASK, None)
    clean = RedactingTranscriber(TextTranscriber("what time is it"))
    assert await clean.transcribe(audio) == "what time is it"
    assert tuple(await clean.transcribe_scored(audio, "ARVEX")) == ("what time is it", None)


async def test_spoken_password_skips_the_turn_and_says_one_line(running, tmp_path):  # noqa: F811
    REDACTOR.learn(CANARY)
    hub, mic, brain = RecordingHub(), FakeMic(), FakeBrain("Fine.")
    synth = FakeSynth()
    stt = RedactingTranscriber(FakeTranscriber([f"My Jira password is {CANARY}", "What time is it?"]))
    path = tmp_path / "turn.log"
    setup_logging(stream=open(tmp_path / "console.txt", "w", encoding="utf-8"), log_path=path)
    assistant = running(Assistant(hub, brain, synth, stt, mic, segmenter_config=FAST_VAD, follow_up_seconds=0))
    await wait_for(lambda: hub.states() == ["idle"])
    assistant.trigger()
    await wait_for(lambda: hub.state == "listening")
    mic.say(0.6, silence_after=0.6)
    await wait_for(lambda: SAID_SPOKEN_SECRET in synth.texts and hub.state == "idle")
    assert brain.prompts == []  # Claude never heard it
    assert not [m for m in hub.sent if m.get("role") == "user"]  # nothing shown for the user's side
    assert CANARY not in repr(hub.sent) and CANARY not in repr(synth.texts)
    for handler in logging.getLogger().handlers:
        handler.flush()
    assert "Traceback" not in path.read_text(encoding="utf-8")  # dropped, not crashed
    # the next turn is normal
    assistant.trigger()
    await wait_for(lambda: hub.state == "listening")
    await asyncio.sleep(0.7)  # the mic is cleared, and ignored briefly, after ARVEX's own voice
    mic.say(0.6, silence_after=0.6)
    await wait_for(lambda: brain.prompts == ["What time is it?"])
    for handler in logging.getLogger().handlers:
        handler.flush()
    assert CANARY not in path.read_text(encoding="utf-8")


async def test_without_a_saved_password_normal_chat_is_unchanged(running):  # noqa: F811
    hub, mic, brain = RecordingHub(), FakeMic(), FakeBrain("Fine.")
    stt = RedactingTranscriber(FakeTranscriber([f"My password is {CANARY}"]))
    assistant = running(Assistant(hub, brain, FakeSynth(), stt, mic, segmenter_config=FAST_VAD, follow_up_seconds=0))
    await wait_for(lambda: hub.states() == ["idle"])
    assistant.trigger()
    await wait_for(lambda: hub.state == "listening")
    mic.say(0.6, silence_after=0.6)
    await wait_for(lambda: brain.prompts == [f"My password is {CANARY}"])


def test_only_the_filler_reveals_and_only_the_vault_feeds():
    root = Path(__file__).resolve().parent.parent / "arvex"
    for path in root.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        rel = path.relative_to(root).as_posix()
        if re.search(r"\.reveal\(", text) and rel not in ("tools/fill_secret.py",):
            assert rel.startswith("vault/") or "state.reveal" in text, f"{rel} calls reveal()"
        if "._feed(" in text:
            assert rel.startswith("vault/"), f"{rel} calls _feed()"
