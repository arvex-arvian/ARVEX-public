"""The run_command skill's blocked list, allow-list lookup and clean environment. Split from run_command.py (#1748)."""

from __future__ import annotations

import os
import re

from ._run_command_text import ALLOW_LIST

# --- the blocked list ------------------------------------------------------
_DELETE_VERBS = {"remove-item", "ri", "rm", "del", "erase", "rd", "rmdir"}
_RECURSIVE = re.compile(r"-r\w*|--recursive|-[a-z]r[a-z]?|/s")
_ROOT_TARGET = re.compile(
    r"[a-z]:[\\/]*\*?"
    r"|[\\/]+\*?"
    r"|~[\\/]*\*?"
    r"|\$home\b.*|\$env:(?:userprofile|systemdrive|systemroot|windir|homedrive|homepath)\b.*"
    r"|%(?:userprofile|systemdrive|systemroot|windir|homedrive)%.*"
    r"|[a-z]:[\\/](?:windows|users|programdata|program)\b[\\/]*\*?"
)
_REGISTRY = re.compile(r"\bhk(?:lm|cu|cr|u|cc)\b|\bregistry::")
_REGISTRY_CMDLET = re.compile(r"\b(?:set|new|remove|clear|rename|copy|move)-item(?:property)?\b")
_BLOCKED = tuple(re.compile(p) for p in (
    r"(?<![\w.-])format(?:\.com|\.exe)?(?=\s+(?:/\S+\s+)*[a-z]:)|(?:^|[;&|(])\s*format(?:\.com|\.exe)?\s*$",
    r"\bformat-volume\b|\bclear-disk\b|\binitialize-disk\b|\bremove-partition\b",
    r"(?<![\w.-])diskpart\b|(?<![\w.-])bcdedit\b",
    r"\bcipher(?:\.exe)?\s+/w",
    r"\b(?:vssadmin|wbadmin)(?:\.exe)?\s+delete",
    r"(?<![\w.-])reg(?:\.exe)?\s+(?:add|delete|import|load|unload|copy|restore)\b|(?<![\w.-])regedit\b",
    r"\bset-mppreference\b.*-disable|\badd-mppreference\b.*-exclusion|\bwindefend\b",
    r"\bnetsh\b.*\badvfirewall\b.*\bstate\s+off\b|\bset-netfirewallprofile\b.*-enabled\s+false",
    r"\bset-executionpolicy\b",
    r"(?<![\w.-])(?:shutdown|stop-computer|restart-computer)(?:\.exe)?(?![\w-])",
    r"-verb\s+runas\b",
    r"-enc(?:odedcommand)?\b|-ec\b|\bfrombase64string\b",
    r"(?<![\w-])(?:iex|invoke-expression)(?![\w-])",
))


_SECRET_NAME = re.compile(r"key|token|secret|passw|pwd|auth|credential|cookie|bearer", re.IGNORECASE)


def clean_env(environ: dict[str, str] | None = None) -> dict[str, str]:
    """A copy of the environment without variables that look like secrets (API keys, tokens, passwords)."""
    source = os.environ if environ is None else environ
    return {k: v for k, v in source.items() if not _SECRET_NAME.search(k)}


def normalise(command: str) -> str:
    """Lower-case with single spaces: the key for the allow-list."""
    return " ".join(command.lower().split())


def _deobfuscated(command: str) -> str:
    """Lower-case with PowerShell backticks, cmd carets and quotes removed ("fo`rmat" is "format").

    Unicode dashes become "-", because PowerShell reads them as one.
    """
    text = re.sub("[–—―]", "-", command.lower())
    return " ".join(re.sub(r"[`^\"']", "", text).split())


def is_blocked(command: str) -> bool:
    text = _deobfuscated(command)
    if any(p.search(text) for p in _BLOCKED):
        return True
    if _REGISTRY.search(text) and _REGISTRY_CMDLET.search(text):
        return True
    tokens = [t for t in re.split(r"[\s;|&(),]+", text) if t]
    if any(t in _DELETE_VERBS for t in tokens) and any(_RECURSIVE.fullmatch(t) for t in tokens):
        return any(_ROOT_TARGET.fullmatch(t) for t in tokens)
    return False


def allow_listed(command: str) -> tuple[str, ...] | None:
    """The fixed argument list for an exact allow-list match that isn't blocked, else None."""
    if is_blocked(command):
        return None
    return ALLOW_LIST.get(normalise(command))
