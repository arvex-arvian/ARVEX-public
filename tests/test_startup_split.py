"""#1631: `arvex/main.py` was split into `arvex/startup/`. Old imports and patches must keep working."""

import re
from pathlib import Path

import pytest

from arvex import main

ARVEX = Path(__file__).parent.parent / "arvex"

# Every public name `arvex.main` had before the split (its own and the ones it imported), because tests and scripts
# import or patch them.
OLD_PUBLIC_NAMES = """
ABOVE_NORMAL_PRIORITY ANYONE AboutArvexTool ActionLog AudioKeeper Assistant Brain CLONE_BASE_SECONDS CLONE_PACKAGE
CLONE_TIMEOUT CRASHED CloneSynthesizer ConsoleControl ControlLink DOWNLOAD_VOICE_HINT EMBEDDING_FILE ENROLLED
EchoCanceller EcapaVerifier EdgeSynthesizer FACE_RECONNECT_SECONDS FREE FallbackSynthesizer GateConfig JobManager
KokoroSynthesizer ListBook ListsTool MemoryStore Microphone MssCapture NOTES_CPU_THREADS NoMedia NotesRunner
NotesRunnerFactory OLD_WINDOWS_CLOSE_SECONDS OPENING_SAVED_FILE OpenVoiceEngine OpeningSound OwnVoiceConfig
OwnVoiceFilter PROFILE Path PcSoundReference QUIT RedactingTranscriber ReferenceBuffer SAVED_FILE
SCREENS_SAVED_FILE SECONDS_PER_CHAR SINHALA_VOICE_DOWN SINHALA_VOICE_OFF SPEECH_FAILED_HINT SPEECH_RETRY_DELAYS
ScreenshotPrefs ScreenshotTool SegmenterConfig Screens SelfState Settings SinhalaVoice SkillContext SpeakerGate
SpendCap StartupError Store StoreError Summariser SummaryStore ToolPause ToolPolicy ToolRegistry UIHub
VOICE_LOCK_THREADS VoiceIdError VoiceLockVerifier VoiceSelector WARM_UP_TIMEOUT WEB_DIR WakeWordMatcher WeatherTool
WhisperTranscriber argparse asyncio backup_from_env board_of build_assistant build_capture build_lists_tool
build_memory build_notes_runner_factory build_notifier build_own_voice build_screens build_sinhala_voice
build_speaker_gate build_stock_synthesizer build_synthesizer build_transcriber build_verifier check_mic
check_sinhala_voice close_screen_windows close_screens_when_face_closes control_tools create_app create_client
delete_voice describe download_local_voice enrol_voice face_reconnected feed_redactor foreground_rect glitches
hide_screens_from_taskbar importlib list_input_devices list_monitors load_fixups load_overrides load_saved_face
load_skills load_speech_model load_vocabulary local_first_enabled local_voice_of log log_file logging main
make_probe mark_exit memory_tools move_to_screen open_face open_face_on_screens open_screen_window
outbound_synthesizer parse_args parse_enabled parse_names parse_order plan_screens preset_named print_banner
raise_priority register_hotkey renumber run_checks run_voice_command serve serve_demo setup_logging
silent_mic_advice start_echo_cancelling switches sys time usage_ledger warm_up_local_voice warn_if_mic_silent
watch_exit web window_spot workbrain
""".split()


@pytest.mark.parametrize("name", OLD_PUBLIC_NAMES)
def test_every_old_public_name_is_still_importable_from_main(name):
    assert hasattr(main, name)


def test_main_lists_exactly_the_old_public_names_in_all():
    assert len(main.__all__) == len(set(main.__all__))
    assert set(main.__all__) == set(OLD_PUBLIC_NAMES)


def test_startup_modules_stay_small():
    for path in sorted((ARVEX / "startup").glob("*.py")):
        assert len(path.read_text(encoding="utf-8").splitlines()) < 300, path.name


def test_startup_modules_never_import_main():
    for path in sorted((ARVEX / "startup").glob("*.py")):
        text = path.read_text(encoding="utf-8")
        pattern = r"^\s*(from\s+\.\.\s+import\s+main\b|from\s+\.\.main\b|import\s+arvex\.main)"
        assert not re.search(pattern, text, re.M), path.name


def test_the_startup_package_has_no_import_time_code():
    text = (ARVEX / "startup" / "__init__.py").read_text(encoding="utf-8")
    assert not re.search(r"^\s*(from|import)\s", text, re.M)
