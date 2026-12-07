"""The run_command skill's folder and argument list, as a mixin of `RunCommandSkill`. Split from run_command.py
(#1748)."""

from __future__ import annotations

from pathlib import Path

from ._run_command_blocked import allow_listed
from ._run_command_text import NO_FOLDER, POWERSHELL


class _FolderMixin:
    """`resolve_folder`, `in_home` and `build_argv` of `RunCommandSkill`."""

    def resolve_folder(self, folder: object) -> tuple[Path | None, str | None]:
        """(the absolute folder, None), or (None, a sentence to say). Never touches anything but the disk check."""
        name = folder.strip() if isinstance(folder, str) else ""
        if not name:
            if not self.home:
                return None, NO_FOLDER
            path = Path(self.home)
        else:
            path = Path(name)
            if not path.is_absolute():
                if not self.home:
                    return None, NO_FOLDER
                path = Path(self.home) / path
        try:
            resolved = path.expanduser().resolve(strict=True)
        except (OSError, RuntimeError, ValueError):
            return None, "I can't find that folder."
        if not resolved.is_dir():
            return None, "That isn't a folder."
        return resolved, None

    def in_home(self, folder: object) -> bool:
        """True when the folder resolves to somewhere under ARVEX_COMMAND_HOME (no folder means the home)."""
        path, _ = self.resolve_folder(folder)
        if path is None or not self.home:
            return False
        try:
            return path.is_relative_to(Path(self.home).expanduser().resolve())
        except (OSError, RuntimeError, ValueError):
            return False

    def build_argv(self, command: str) -> tuple[list[str] | None, str | None]:
        """The argument list to run. From the table for an allow-listed command, else PowerShell with the text."""
        fixed = allow_listed(command)
        argv = list(fixed) if fixed is not None else [*POWERSHELL, command.strip()]
        program = self.which(argv[0])
        if program is None:
            return None, f"I can't find {Path(argv[0]).stem} on this PC."
        argv[0] = program
        return argv, None
