"""The edit step's burned-in captions per style template, moved out of `edit.py` (#1766).

Captions: a few words at a time, timed from `words.json`. A style template in `script.json` (#1025) changes only
the burned-in look: T1 one line at a time, T2 one or two huge capital words, T3 a word-by-word headline, T4 the
usual few words, T6 (#1108) T1's look with the speaker's name first and a colour per speaker. Clip spans never
change for a template; a note says when the cuts run well off the template's shot length.
"""

from __future__ import annotations

from . import dialogue
from .edit_model import (
    CAPTION_MAX_CHARS,
    CAPTION_STYLE,
    DIALOGUE_COLOURS,
    PACE_OFF,
    T1_FADE,
    T1_WRAP,
    T2_MAX_CHARS,
    T2_WORDS,
    T5_MAX_CHARS,
    T5_WORDS,
    T7,
    T7_OVERLAY_STYLES,
    TEMPLATE_STYLES,
    WORDS_PER_CAPTION,
    Caption,
)
from .words import Word, script_words


def captions(words: list[Word], per: int = WORDS_PER_CAPTION, max_chars: int = CAPTION_MAX_CHARS) -> list[Caption]:
    """A few words at a time, each shown from its first word's start to the next caption's start."""
    groups: list[list[Word]] = []
    for word in words:
        if groups and len(groups[-1]) < per and len(" ".join(w.word for w in [*groups[-1], word])) <= max_chars:
            groups[-1].append(word)
        else:
            groups.append([word])
    out = []
    for i, group in enumerate(groups):
        end = groups[i + 1][0].start if i + 1 < len(groups) else group[-1].end
        out.append(Caption(group[0].start, max(end, group[-1].end if i + 1 == len(groups) else end),
                           " ".join(w.word for w in group)))
    return out


def words_by_line(lines: list[str], words: list[Word]) -> list[list[Word]]:
    """The timed words of each spoken line, in order (a line past the end of `words` gets none)."""
    out, i = [], 0
    for line in lines:
        n = len(script_words(line))
        out.append(words[i:i + n])
        i += n
    return out


def _wrap(text: str, width: int) -> str:
    rows: list[str] = []
    for word in text.split():
        if rows and len(rows[-1]) + 1 + len(word) <= width:
            rows[-1] += " " + word
        else:
            rows.append(word)
    return "\n".join(rows)


def line_captions(lines: list[str], words: list[Word], wrap: int = T1_WRAP) -> list[Caption]:
    """T1: one spoken line at a time, wrapped, fading in and out."""
    groups = [g for g in words_by_line(lines, words) if g]
    return [Caption(g[0].start, groups[i + 1][0].start if i + 1 < len(groups) else g[-1].end,
                    _wrap(" ".join(w.word for w in g), wrap), T1_FADE) for i, g in enumerate(groups)]


def word_captions(lines: list[str], words: list[Word]) -> list[Caption]:
    """T3: a word-by-word headline: each word adds itself to its line's words so far."""
    groups = [g for g in words_by_line(lines, words) if g]
    out = []
    for i, group in enumerate(groups):
        line_end = groups[i + 1][0].start if i + 1 < len(groups) else group[-1].end
        for j, word in enumerate(group):
            end = group[j + 1].start if j + 1 < len(group) else line_end
            out.append(Caption(word.start, max(end, word.start), " ".join(w.word for w in group[:j + 1])))
    return out


def dialogue_captions(lines: list[str], speakers: list[str], words: list[Word], wrap: int = T1_WRAP) -> list[Caption]:
    """T6 (#1108): T1's one line at a time, with the speaker's name in capitals at the front ("BYTE: ...") and one
    colour per speaker (the first speaker's, then the other's). The colour is an ASS tag of ours; the name is
    cleaned to letters and goes through the same plain-text escaping as the words."""
    groups = words_by_line(lines, words)
    shown = [i for i, g in enumerate(groups) if g]
    colours = {name: DIALOGUE_COLOURS[min(k, len(DIALOGUE_COLOURS) - 1)]
               for k, name in enumerate(dict.fromkeys(speakers))}
    out = []
    for k, i in enumerate(shown):
        g = groups[i]
        end = groups[shown[k + 1]][0].start if k + 1 < len(shown) else g[-1].end
        text = f"{dialogue.label(speakers[i])}: {' '.join(w.word for w in g)}"
        out.append(Caption(g[0].start, end, _wrap(text, wrap), T1_FADE + colours[speakers[i]]))
    return out


def styled_captions(template: str | None, lines: list[str], words: list[Word],
                    speakers: list[str] | None = None) -> tuple[str, list[Caption]]:
    """The ASS style line and the burned-in captions for a template; today's look for none or an unknown one.
    T6 with a speaker for every line labels and colours each line; without them it looks like T1."""
    style = TEMPLATE_STYLES.get(template or "")
    if template == dialogue.TEMPLATE and style and lines and speakers and len(speakers) == len(lines):
        if caps := dialogue_captions(lines, speakers, words):
            return style, caps
    if template == T7:  # the overlays are added by make_short, once it knows the layout is possible
        return style + "\n" + T7_OVERLAY_STYLES, captions(words)
    if template == "T2" and style:
        return style, [Caption(c.start, c.end, c.text.upper()) for c in captions(words, T2_WORDS, T2_MAX_CHARS)]
    if template == "T5" and style:
        return style, captions(words, T5_WORDS, T5_MAX_CHARS)
    if template in ("T1", "T3", dialogue.TEMPLATE) and lines and style:
        caps = word_captions(lines, words) if template == "T3" else line_captions(lines, words)
        if caps:
            return style, caps
    if template == "T4" and style:
        return style, captions(words)
    return CAPTION_STYLE, captions(words)


def pace_note(template: str | None, pace: list[float] | None, spans: list[tuple[float, float]]) -> str:
    """'The cuts average 6 seconds, slower than T2 usually runs.' when the cuts are well off the template's
    shot length; "" when they fit, or for a template with no hard cuts."""
    if not (template and pace and spans):
        return ""
    average = sum(end - start for start, end in spans) / len(spans)
    if average > pace[1] * PACE_OFF:
        way = "slower"
    elif average < pace[0] / PACE_OFF:
        way = "faster"
    else:
        return ""
    seconds = round(average)
    said = "under a second" if average < 1 else f"{seconds} second{'s' if seconds != 1 else ''}"
    return f"The cuts average {said}, {way} than {template} usually runs."
