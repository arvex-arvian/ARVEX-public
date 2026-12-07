"""The edit step's names, limits, caption styles and result types, moved out of `edit.py` (#1766).

A style template in `script.json` (#1025) changes only the burned-in look: T1 one line at a time in a dark box at
the top, T2 one or two huge capital words in the centre, T3 a word-by-word headline at the top left, T4 the usual
few words in the bottom third, T6 (#1108) T1's look with the speaker's name first and a colour per speaker.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from . import dialogue
from .ffmpeg import HEIGHT, WIDTH

SHORT_MP4 = "short.mp4"
CAPTIONS_ASS = "captions.ass"
CAPTIONS_SRT = "captions.srt"
MAX_SECONDS = 60.0
MIN_LINE = 0.5  # seconds a clip is shown at the least
WORDS_PER_CAPTION = 3
CAPTION_MAX_CHARS = 24
EDIT_TIMEOUT = 300.0
_CLIP = re.compile(r"^line-(\d+)-(screen|face|title|stock|character|stickman|cut|raw)\.mp4$")  # raw: #2083
SAID_NO_VOICE = "There's no voiceover yet. Say 'make the voiceover' first."
SAID_NO_CLIPS = "There are no clips yet. Say 'make the visuals' first."
SAID_FAILED = "I couldn't put the Short together."

_STYLE = "Style: Caption,"
CAPTION_STYLE = _STYLE + "Arial,84,&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,-1,0,0,0,100,100,0,0,1,6,2,2,80,80,520,1"
# Caption look per style template (#1025). A template not listed here (a new T5) gets CAPTION_STYLE.
TEMPLATE_STYLES = {
    # T1: small bold white text in a dark semi-transparent box (BorderStyle 3; ASS can't round it), top centre
    "T1": _STYLE + "Arial,56,&H00FFFFFF,&H00FFFFFF,&H80000000,&H80000000,-1,0,0,0,100,100,0,0,3,14,0,8,80,80,160,1",
    # T2: huge bold ALL CAPS, centre (Impact comes with Windows; libass falls back if it's missing)
    "T2": _STYLE + "Impact,170,&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,-1,0,0,0,100,100,0,0,1,8,3,5,60,60,0,1",
    # T3: big black headline with a white outline, so it reads over any clip, top left
    # T7: bold white with a dark outline, centred in the band between the two halves
    "T7": _STYLE + "Arial,64,&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,-1,0,0,0,100,100,0,0,1,5,1,5,60,60,0,1",
    "T3": _STYLE + "Arial,90,&H00000000,&H00000000,&H00FFFFFF,&H00FFFFFF,-1,0,0,0,100,100,0,0,1,5,0,7,70,70,200,1",
    # T4 (#1104): bold white with an outline in the bottom third, clear of the card text above
    "T4": _STYLE + "Arial,84,&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,-1,0,0,0,100,100,0,0,1,6,2,2,80,80,300,1",
    # T5: big bold white words with a dark outline, centred under the stick figure
    "T5": _STYLE + "Arial,96,&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,-1,0,0,0,100,100,0,0,1,7,2,2,60,60,560,1",
}
TEMPLATE_STYLES[dialogue.TEMPLATE] = TEMPLATE_STYLES["T1"]  # T6: the T1 look, one line at a time
# ASS colours are &HAABBGGRR&: the first speaker light blue, the second amber, both readable on the dark box.
DIALOGUE_COLOURS = ("{\\c&H00FFDC50&}", "{\\c&H0050C8FF&}")
T5_WORDS = 2
T5_MAX_CHARS = 16
# A Sunday cut (#1115): the scene sits in the middle band, so T2 goes in the blurred band below it (Alignment 2,
# MarginV 330) and the hook in the blurred band above it, never over the scene's own text.
CUT_CAPTION_STYLE = TEMPLATE_STYLES["T2"].replace(",8,3,5,60,60,0,1", ",8,3,2,60,60,330,1")
CUT_HOOK_STYLE = (_STYLE.replace("Caption", "Hook") +
                  "Arial,84,&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,-1,0,0,0,100,100,0,0,1,6,2,8,80,80,230,1")
CUT_HOOK_SECONDS = 2.5
CUT_HOOK_WRAP = 20
T1_WRAP = 42  # characters per caption row
T1_FADE = "{\\fad(150,150)}"
T2_WORDS = 2
T2_MAX_CHARS = 14
T7 = "T7"
HALF = 880  # T7: height of each half; the captions sit in the band left between them
T7_OVERLAY_STYLES = "\n".join(
    f"Style: {name},Arial,{size},&H00FFFFFF,&H00FFFFFF,&H00000000,&H96000000,"
    f"-1,0,0,0,100,100,0,0,1,{outline},2,2,40,40,0,1"
    for name, size, outline in (("Head", 76, 6), ("Clock", 120, 7), ("Step", 72, 6)))
STOPWATCH_TICK = 0.1
PROMISE_SECONDS = 30  # the headline's promise; a note says when the real time is further off
PACE_OFF = 1.5  # a pace note when the average cut is this far outside the template's shot length

ASS_HEAD = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {WIDTH}
PlayResY: {HEIGHT}
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, \
StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
STYLE

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
ASS_HEADER = ASS_HEAD.replace("STYLE", CAPTION_STYLE)


class EditError(Exception):
    """Something the Short needs is missing; the message is the spoken line."""


@dataclass
class EditResult:
    path: Path
    seconds: float
    clips: int
    captions: bool  # burned in
    notes: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Caption:
    start: float
    end: float
    text: str  # plain text; a "\n" is a line break our own code put in
    tags: str = ""  # ASS override tags, only ever from our own code (never the script)
    style: str = "Caption"  # the ASS style name, only ever from our own code (T7 overlays, a cut's hook)
