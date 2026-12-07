"""Find files by voice, show one in Explorer (#78), read one to summarise it (#79), and tidy them (#80).

`find_files` only looks inside the folders in ARVEX_FILE_ROOTS (default: Desktop, Documents and
Downloads) and `reveal_file` only shows a file that search just found. `read_file` reads a .txt, .md,
.pdf or .docx from those folders, up to a fixed text budget, and its output is untrusted text. None of
them opens, runs, writes or moves a file. Moving, copying, renaming, a new folder and delete (#80) act only
on a file from the latest search, only inside those folders, never overwrite, and delete only sends to the
Recycle Bin; they ask first (delete needs "yes, do it"). Every path goes through `inside_roots`, which refuses `..`,
UNC and device paths, alternate data streams, other drives and symlinks or junctions that lead outside.
Everything that starts Explorer sits behind `Opener`, so tests use a fake. Full paths are never given
to Claude or said aloud.

The code now lives in the `files_*` modules next to this one, and every name is imported back here (#1745).
"""

from __future__ import annotations

import asyncio  # noqa: F401
import logging
import os  # noqa: F401
import re  # noqa: F401
import shutil  # noqa: F401
import stat  # noqa: F401
import subprocess  # noqa: F401
import sys  # noqa: F401
import time  # noqa: F401
import zipfile  # noqa: F401
from collections.abc import Callable  # noqa: F401
from dataclasses import dataclass  # noqa: F401
from datetime import date, datetime, timedelta  # noqa: F401
from pathlib import Path  # noqa: F401
from typing import Protocol  # noqa: F401
from xml.etree import ElementTree  # noqa: F401

from ..tools import Tier, Tool, ToolContext, ToolResult  # noqa: F401
from . import Skill, SkillContext, env_bool, env_str  # noqa: F401
from .files_change import (  # noqa: F401
    NoRecycleBin,
    Recycler,
    ShellRecycler,
    _is_link,
    _keep_extension,
    _os_error,
    _rename_no_replace,
    _where,
    plain_name,
)
from .files_change_core import (  # noqa: F401
    _Changes,
    _ChangeTool,
    _copy,
    _item,
    _Stop,
    _to,
)
from .files_change_tools import (  # noqa: F401
    CopyFileTool,
    DeleteFileTool,
    MakeFolderTool,
    MoveFileTool,
    RenameFileTool,
    _MoveOrCopy,
)
from .files_paths import (  # noqa: F401
    ExplorerOpener,
    Opener,
    _known_folder,
    _norm,
    _suspicious,
    _usable_root,
    _within,
    clean_roots,
    default_root_names,
    inside_roots,
)
from .files_read import (  # noqa: F401
    Extract,
    Unreadable,
    _Capped,
    _decode,
    _extract_docx,
    _extract_pdf,
    _extract_plain,
    _trim,
    extract_text,
)
from .files_search import (  # noqa: F401
    Hit,
    Query,
    _day,
    _hidden,
    _newest,
    _plain,
    search,
)
from .files_skill import _FilesSkillParts, _join  # noqa: F401
from .files_state import LastResults, _State  # noqa: F401
from .files_tools import FindFilesTool, ReadFileTool, RevealFileTool  # noqa: F401
from .files_words import (  # noqa: F401
    _BAD_CHARS,
    _LINK_TAGS,
    _OFFLINE_ATTRS,
    _RESERVED,
    _ROOTS_ASK,
    _SHOW,
    _SKIP_DIRS,
    _SPLIT,
    _UNC,
    BAD_NAME,
    BIN_FAILED,
    CANCELLED,
    CLOSE_SECONDS,
    CLOUD_ONLY,
    COPY_CHUNK,
    COPY_TOO_BIG,
    DAMAGED,
    EMPTY,
    EXISTS,
    FRESH_SECONDS,
    IN_USE,
    KINDS,
    LOCKED,
    MAX_COPY_BYTES,
    MAX_DEPTH,
    MAX_DOCX_XML_BYTES,
    MAX_ENTRIES,
    MAX_NAME,
    MAX_PDF_PAGES,
    MAX_READ_BYTES,
    MAX_RESULTS,
    MAX_SUBFOLDERS,
    NEED_FILTER,
    NO_BIN,
    NO_EXPLORER,
    NO_RESULT,
    NOT_IN_FOLDERS,
    NOT_READABLE_TYPE,
    NOT_YOURS,
    NOTHING,
    ONLY_FILES,
    OTHER_DRIVE,
    PROTECTED,
    READ_CHAR_BUDGET,
    READABLE,
    RUNNABLE,
    RUNNABLE_NAME,
    SCANNED,
    TIME_LIMIT,
    TOO_BIG,
    TOO_LONG,
    WHICH,
)

log = logging.getLogger(__name__)


class FilesSkill(_FilesSkillParts, Skill):
    name = "files"
