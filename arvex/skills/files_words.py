"""The file skill's limits, spoken lines, file kinds and patterns (#1745: moved out of files.py)."""

from __future__ import annotations

import re

MAX_RESULTS = 5
MAX_DEPTH = 5
MAX_ENTRIES = 20_000  # directory entries looked at in one search
TIME_LIMIT = 1.5  # seconds of walking before the search stops and says it only searched part
FRESH_SECONDS = 600.0  # "show it" works for 10 minutes after a search
NOTHING = "I couldn't find that in your folders."
NO_RESULT = "I haven't found anything to show yet."
NO_EXPLORER = "I couldn't open Explorer."
NEED_FILTER = "Say part of the name, the kind of file, or when it arrived."

READ_CHAR_BUDGET = 30_000  # about 8k tokens; only this much of a document goes to Claude
MAX_READ_BYTES = 20 * 1024 * 1024
MAX_DOCX_XML_BYTES = 50 * 1024 * 1024  # what word/document.xml may unpack to (zip-bomb guard)
MAX_PDF_PAGES = 200
READABLE = frozenset({".txt", ".md", ".pdf", ".docx"})
CLOSE_SECONDS = 86400.0  # two matches this close in time are listed, not guessed between
_OFFLINE_ATTRS = 0x1000 | 0x400000  # a OneDrive placeholder: opening it starts a download
NOT_READABLE_TYPE = "I can only read text, markdown, PDF and Word files."
NOT_IN_FOLDERS = "That file isn't in your folders."
TOO_BIG = "That file is too big for me to read."
LOCKED = "Another app is using that file, so I can't read it right now."
PROTECTED = "That file is protected, so I can't read it."
SCANNED = "That PDF is only scanned pictures, so I can't read the words."
DAMAGED = "I couldn't read that file. It may be damaged."
CLOUD_ONLY = "That file is only in the cloud. Open it once to download it, then ask me again."
EMPTY = "That file has no text in it."
WHICH = "Which file? Say its name, or find it first."

NOT_YOURS = "That isn't in your folders."
EXISTS = "There's already something called {name} there, so I left it alone."
BAD_NAME = "That name won't work. Use one plain name without slashes or colons."
RUNNABLE_NAME = "I won't give a file a program's ending like .bat or .exe, so I left the name alone."
# Endings Windows runs on a double-click: a rename never gives a file one of these.
RUNNABLE = {".bat", ".cmd", ".ps1", ".exe", ".com", ".scr", ".pif", ".msi", ".vbs", ".vbe", ".js", ".jse", ".wsf",
            ".wsh", ".hta", ".lnk", ".reg", ".cpl", ".jar", ".psm1"}
ONLY_FILES = "I can only move files for now."
OTHER_DRIVE = "Those folders are on different drives, so I can't move it yet."
NO_BIN = "I can't use the Recycle Bin for that drive, so I didn't delete it."
BIN_FAILED = "I couldn't send it to the Recycle Bin, so it's still there."
IN_USE = "Another app is using that file, so I left it alone."
TOO_LONG = "That path is too long for Windows, so I left it alone."
COPY_TOO_BIG = "That file is too big to copy."
CANCELLED = "Cancelled. Nothing changed."
MAX_COPY_BYTES = 2 * 1024 ** 3
COPY_CHUNK = 1024 * 1024
MAX_NAME = 120
MAX_SUBFOLDERS = 5
_BAD_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED = re.compile(r"^(?:con|prn|aux|nul|com[0-9¹²³]|lpt[0-9¹²³])$", re.I)
_LINK_TAGS = {0xA000000C, 0xA0000003}  # IO_REPARSE_TAG_SYMLINK, IO_REPARSE_TAG_MOUNT_POINT (junction)

KINDS: dict[str, frozenset[str]] = {
    "pdf": frozenset({".pdf"}),
    "document": frozenset({".doc", ".docx", ".odt", ".rtf", ".txt", ".md"}),
    "spreadsheet": frozenset({".xls", ".xlsx", ".xlsm", ".csv", ".ods"}),
    "presentation": frozenset({".ppt", ".pptx", ".odp", ".key"}),
    "photo": frozenset({".jpg", ".jpeg", ".png", ".gif", ".bmp", ".heic", ".webp", ".tif", ".tiff"}),
    "video": frozenset({".mp4", ".mkv", ".mov", ".avi", ".wmv", ".webm"}),
    "audio": frozenset({".mp3", ".wav", ".flac", ".m4a", ".ogg", ".aac"}),
    "archive": frozenset({".zip", ".rar", ".7z", ".tar", ".gz"}),
    "installer": frozenset({".exe", ".msi", ".msix"}),
}
_SKIP_DIRS = {"appdata"}
_UNC = ("\\\\", "//")
_SPLIT = re.compile(r"[\\/]+")
_ROOTS_ASK = re.compile(r"(?:(?:arvex|hey arvex)[\s,]+)?which (?:folders|directories) (?:can|do) you (?:search|look in)"
                        r"(?: in)?[\s?.!]*", re.I)
_SHOW = re.compile(r"(?:(?:arvex|please)[\s,]+)*(?:show (?:it|me)(?: in explorer)?|open (?:the|its) folder|"
                   r"show it in explorer)[\s.!]*", re.I)
