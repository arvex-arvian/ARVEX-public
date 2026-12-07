"""Where ARVEX keeps its files. arvex.config re-exports these; tests patch config.PROJECT_ROOT there."""

from __future__ import annotations

from pathlib import Path

# arvex/config/paths.py: three parents up is the repo root, as arvex/config.py's two were.
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_DB_PATH = PROJECT_ROOT / "data" / "arvex.db"
DEFAULT_SCREENSHOT_DIR = PROJECT_ROOT / "screenshots"  # only used when saving is turned on; git-ignored
DEFAULT_VOICE_DIR = PROJECT_ROOT / "data" / "voice"  # Dilshan's own recording; git-ignored
