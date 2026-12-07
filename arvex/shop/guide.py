"""The guide builder: one `Guide` model written out as a Word file and as HTML (for the PDF).

The checks run on the model and on the text read back from the .docx, so a bad render is caught too.
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass
from pathlib import Path

from docx import Document

from .checks import Check

FILE_NAME = "build-your-own-ai-assistant.docx"
HTML_NAME = "build-your-own-ai-assistant.html"
STEP_STYLE = "List Number"
AI_HEADING = "How AI was used"
MIN_STEPS = 5
PLACEHOLDER = re.compile(r"\btodo\b|\blorem\b|\[insert|\{\{", re.IGNORECASE)


@dataclass(frozen=True)
class Step:
    title: str
    body: str


@dataclass(frozen=True)
class Guide:
    title: str
    intro: str
    steps: list[Step]
    ai_note: str


def ai_assistant_guide() -> Guide:
    return Guide(
        title="Build Your Own AI Assistant on Windows",
        intro=(
            "This guide takes you from an empty folder to a small voice assistant on your own Windows PC. "
            "You press a key, talk, and it answers out loud. Set aside an evening and follow the steps in order."
        ),
        steps=[
            Step("Install Python", "Download Python 3.12 from python.org and run the installer. Tick "
                 "'Add python.exe to PATH' on the first screen. Open a new terminal and run 'python --version' "
                 "to check that it prints 3.12."),
            Step("Make a project folder", "Create a folder called my-assistant. In a terminal inside it, run "
                 "'python -m venv .venv' and then '.venv\\Scripts\\activate'. Your prompt now starts with (.venv), "
                 "which keeps this project's packages apart from the rest of your PC."),
            Step("Get an API key for the brain", "Create an account with an AI provider such as Anthropic and "
                 "make an API key. Save it in a file named .env in your project folder as one line, "
                 "ANTHROPIC_API_KEY=your key. Never paste the key into code or share the .env file."),
            Step("Install the packages", "Run 'pip install anthropic faster-whisper edge-tts sounddevice "
                 "python-dotenv'. These give you the brain, speech to text, text to speech and microphone access."),
            Step("Record and transcribe your voice", "Use sounddevice to record five seconds from the microphone "
                 "and give the audio to faster-whisper's small model. Print the text. When it matches what you "
                 "said, the ears of your assistant work."),
            Step("Ask the brain and speak the answer", "Send the text to the AI provider with a short "
                 "instruction such as 'You are a helpful assistant. Answer in one or two sentences.' Turn the "
                 "reply into speech with edge-tts and a voice like en-GB-RyanNeural, then play the audio file."),
            Step("Add a hotkey", "Use the keyboard package so a key such as F9 starts one listen, think and "
                 "speak round. Keep the microphone closed until the key is pressed, so nothing is recorded "
                 "while you are not talking to it."),
        ],
        ai_note=(
            "AI helped write this guide. The steps were checked by building the assistant they describe, "
            "but software changes, so check each tool's own documentation if a command no longer works."
        ),
    )


def guide_problems(title: str, steps: list[str], ai_note: str, text: str) -> list[Check]:
    """The guide checks, on values taken from the model or from a .docx."""
    empty = [i + 1 for i, s in enumerate(steps) if not s.strip()]
    found = PLACEHOLDER.search(text)
    return [
        Check("title", bool(title.strip())),
        Check("steps", len(steps) >= MIN_STEPS, f"{len(steps)} steps"),
        Check("no_empty_steps", not empty, "empty: " + ", ".join(map(str, empty)) if empty else ""),
        Check("no_placeholders", found is None, found.group(0) if found else ""),
        Check("ai_note", bool(ai_note.strip())),
    ]


def render_docx(guide: Guide, path: Path) -> Path:
    doc = Document()
    doc.add_paragraph(guide.title, style="Title")
    doc.add_paragraph(guide.intro)
    for step in guide.steps:
        p = doc.add_paragraph(style=STEP_STYLE)
        p.add_run(step.title + ". ").bold = True
        p.add_run(step.body)
    doc.add_heading(AI_HEADING, level=1)
    doc.add_paragraph(guide.ai_note)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(path)
    return path


def render_html(guide: Guide, path: Path) -> Path:
    """Plain HTML with inline CSS and no outside links, ready for printing to PDF."""
    esc = html.escape
    steps = "\n".join(f"<li><strong>{esc(s.title)}.</strong> {esc(s.body)}</li>" for s in guide.steps)
    page = (
        "<!doctype html><html><head><meta charset=\"utf-8\"><title>" + esc(guide.title) + "</title>"
        "<style>body{font-family:Segoe UI,Arial,sans-serif;max-width:42em;margin:2em auto;line-height:1.5}"
        "li{margin-bottom:.8em}</style></head><body>"
        f"<h1>{esc(guide.title)}</h1><p>{esc(guide.intro)}</p><ol>\n{steps}\n</ol>"
        f"<h2>{esc(AI_HEADING)}</h2><p>{esc(guide.ai_note)}</p></body></html>"
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(page, encoding="utf-8")
    return path


def check_guide_model(guide: Guide) -> list[Check]:
    text = " ".join([guide.title, guide.intro, guide.ai_note, *(f"{s.title} {s.body}" for s in guide.steps)])
    steps = [f"{s.title} {s.body}" if s.title.strip() and s.body.strip() else "" for s in guide.steps]
    return guide_problems(guide.title, steps, guide.ai_note, text)


def check_docx(folder: Path) -> list[Check]:
    """Open the .docx in `folder` and run the guide checks on the text read back from it."""
    try:
        doc = Document(folder / FILE_NAME)
    except Exception as exc:  # missing, damaged or not Word: report it, never crash the job
        return [Check("opens", False, type(exc).__name__)]
    paragraphs = doc.paragraphs
    title = next((p.text for p in paragraphs if p.style.name == "Title"), "")
    # The first run is the bold step title; a step with nothing after it is empty.
    steps = [
        p.text if "".join(r.text for r in p.runs[1:]).strip() else ""
        for p in paragraphs if p.style.name == STEP_STYLE
    ]
    note = ""
    for i, p in enumerate(paragraphs):
        if p.text == AI_HEADING and i + 1 < len(paragraphs):
            note = paragraphs[i + 1].text
    text = "\n".join(p.text for p in paragraphs)
    return [Check("opens", True), *guide_problems(title, steps, note, text)]
