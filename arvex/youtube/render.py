"""The render record of a Short (#1492): what full quality was, so a squeezed copy is never uploaded.

When the edit step makes `short.mp4` it saves `render.json` next to it: the size in bytes, width x height, the
video bitrate and the SHA-256. Before an upload, `check` compares the file with that record and refuses a file
that differs in any of them. A Short from before the record (no `render.json`) must be at least 1080x1920.

Nothing here re-encodes a video. A file that is too big for a step is refused, never squeezed to fit: the PC
upload ("ARVEX, upload the Short", up to 256 MB) is the path for big files.

`probe` reads the MP4's own boxes (`tkhd`, `mdhd`, `stsz` of the video track), so no ffprobe and no ffmpeg run.
Tests replace `probe` with a fake.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import struct
from collections.abc import Iterator
from dataclasses import asdict, dataclass
from pathlib import Path

log = logging.getLogger(__name__)

RENDER = "render.json"
MIN_WIDTH, MIN_HEIGHT = 1080, 1920
MOOV_MAX = 16 * 1024 * 1024  # a 60 s Short's moov is a few tens of KB
CHUNK = 1 << 20
REMAKE = "put the Short together again and approve it"  # the way out: a fresh render gets a fresh record
NOT_FULL_QUALITY = f"it isn't the full-quality render, so {REMAKE}"
CANT_READ = f"I can't read the video's size and resolution, so {REMAKE}"
FIELDS = ("size", "width", "height", "bitrate")  # each must match the record exactly, then the SHA-256 too
TOO_SMALL = f"it's smaller than 1080 by 1920, not the full-quality render, so {REMAKE}"


@dataclass(frozen=True)
class Probe:
    size: int  # bytes
    width: int
    height: int
    bitrate: int  # the video track's bits per second


def _boxes(data: bytes) -> Iterator[tuple[bytes, bytes]]:
    """(type, body) of each box in `data`; stops at the first broken one."""
    pos = 0
    while pos + 8 <= len(data):
        length, kind = struct.unpack(">I4s", data[pos:pos + 8])
        header = 8
        if length == 1:
            if pos + 16 > len(data):
                return
            length, header = struct.unpack(">Q", data[pos + 8:pos + 16])[0], 16
        elif length == 0:
            length = len(data) - pos
        if length < header or pos + length > len(data):
            return
        yield kind, data[pos + header:pos + length]
        pos += length


def _child(data: bytes, kind: bytes) -> bytes | None:
    return next((body for k, body in _boxes(data) if k == kind), None)


def _moov(path: Path) -> bytes | None:
    """The top-level `moov` box of the MP4 at `path`, or None."""
    with open(path, "rb") as f:
        size = os.fstat(f.fileno()).st_size
        pos = 0
        while pos + 8 <= size:
            f.seek(pos)
            head = f.read(16)
            if len(head) < 8:
                return None
            length, kind = struct.unpack(">I4s", head[:8])
            header = 8
            if length == 1:
                if len(head) < 16:
                    return None
                length, header = struct.unpack(">Q", head[8:16])[0], 16
            elif length == 0:
                length = size - pos
            if length < header:
                return None
            if kind == b"moov":
                if length - header > MOOV_MAX:
                    return None
                f.seek(pos + header)
                return f.read(length - header)
            pos += length
    return None


def _video_track(trak: bytes) -> tuple[int, int, int] | None:
    """(width, height, bitrate) of a video `trak`, or None for another kind of track."""
    mdia = _child(trak, b"mdia")
    tkhd = _child(trak, b"tkhd")
    if mdia is None or tkhd is None:
        return None
    hdlr = _child(mdia, b"hdlr")
    if hdlr is None or hdlr[8:12] != b"vide":
        return None
    at = 88 if tkhd[:1] == b"\x01" else 76  # width and height are 16.16 fixed point after the matrix
    mdhd = _child(mdia, b"mdhd")
    stbl = _child(_child(mdia, b"minf") or b"", b"stbl")
    stsz = _child(stbl or b"", b"stsz")
    if mdhd is None or stsz is None or len(tkhd) < at + 8:
        return None
    width, height = (v >> 16 for v in struct.unpack(">II", tkhd[at:at + 8]))
    if mdhd[:1] == b"\x01":
        scale, duration = struct.unpack(">IQ", mdhd[20:32])
    else:
        scale, duration = struct.unpack(">II", mdhd[12:20])
    sample, count = struct.unpack(">II", stsz[4:12])
    if not sample and len(stsz) < 12 + 4 * count:
        return None
    total =sample * count if sample else sum(struct.unpack(f">{count}I", stsz[12:12 + 4 * count]))
    if not scale or not duration:
        return None
    return width, height, round(total * 8 * scale / duration)


def probe(path: Path) -> Probe | None:
    """Size, resolution and video bitrate of the MP4 at `path`, or None when it can't be read as one."""
    try:
        size = path.stat().st_size
        moov = _moov(path)
        if moov is None:
            return None
        for kind, body in _boxes(moov):
            if kind == b"trak" and (track := _video_track(body)) is not None:
                return Probe(size, *track)
    except (OSError, struct.error):
        return None
    return None


def sha256(path: Path) -> str:
    """SHA-256 of the file at `path`. Raises OSError when it can't be read."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(CHUNK):
            h.update(chunk)
    return h.hexdigest()


def save(video: Path) -> bool:
    """Write `render.json` next to a freshly made `video`. False (and no record left behind) when the video can't
    be read; `check` then holds it to the 1080x1920 rule."""
    record = video.parent / RENDER
    tmp = video.parent / (RENDER + ".tmp")
    try:
        record.unlink(missing_ok=True)  # an old record never stands for a new video
        found = probe(video)
        if found is None:
            log.warning("The new Short's video couldn't be read, so it has no render record")
            return False
        tmp.write_text(json.dumps({**asdict(found), "sha256": sha256(video)}, indent=2), encoding="utf-8")
        os.replace(tmp, record)
    except OSError as exc:
        log.warning("The render record couldn't be saved (%s)", type(exc).__name__)
        tmp.unlink(missing_ok=True)
        return False
    return True


def _record(path: Path) -> dict | None:
    """`render.json` when it is there and whole, {} when it is there but broken, None when there is none."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        return {}
    if (not isinstance(data, dict) or not isinstance(data.get("sha256"), str)
            or not all(type(data.get(k)) is int for k in FIELDS)):
        return {}
    return data


def check(video: Path) -> str | None:
    """Why `video` isn't the full-quality render, or None when it is. Short and safe to say aloud."""
    record = _record(video.parent / RENDER)
    found = probe(video)
    if found is None:
        return CANT_READ
    if record is None:  # a Short from before the record
        return None if found.width >= MIN_WIDTH and found.height >= MIN_HEIGHT else TOO_SMALL
    if record == {}:
        return NOT_FULL_QUALITY
    if asdict(found) != {k: record[k] for k in FIELDS}:
        return NOT_FULL_QUALITY
    try:
        digest = sha256(video)
    except OSError:
        return CANT_READ
    return None if digest == record["sha256"] else NOT_FULL_QUALITY
