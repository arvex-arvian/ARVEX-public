"""Output: --json, through a real jq when --jq is given."""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from typing import Any

from .base import TIMEOUT, GhError

# ---------------------------------------------------------------- output and jq


def jq(expr: str, documents: list[Any]) -> str:
    """Run a real jq over the documents (one input each), raw output, as gh --jq does."""
    exe = shutil.which("jq")
    if not exe:
        raise GhError("--jq/-q needs jq on PATH, and none was found. Install jq or drop the filter.")
    data = "\n".join(json.dumps(d) for d in documents)
    done = subprocess.run([exe, "-r", expr], input=data, capture_output=True, text=True, encoding="utf-8",
                          timeout=TIMEOUT)
    if done.returncode != 0:
        raise GhError(done.stderr.strip() or "jq failed", done.returncode)
    return done.stdout


def emit(value: Any, args: argparse.Namespace) -> None:
    """Print --json output, through --jq when given."""
    if getattr(args, "jq", None):
        sys.stdout.write(jq(args.jq, [value]))
    else:
        sys.stdout.write(json.dumps(value, indent=2) + "\n")
