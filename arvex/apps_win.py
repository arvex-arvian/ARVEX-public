"""Everything in the app list that touches Windows: PowerShell for lists, os.startfile and WM_CLOSE for acting.
Moved from apps.py (#1729).
"""

from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import sys
from pathlib import Path

from .apps_catalog import App
from .apps_launch import _PROFILE, exe_name, launch_args, select_pids

log = logging.getLogger("arvex.apps")  # one logger name for the apps, as before

POWERSHELL_TIMEOUT = 5.0  # seconds, for each PowerShell call
_AUMID = re.compile(r"^[\w.\-]+_[\w]+![\w.\-]+$")

# Fixed scripts: nothing from the PC or from the user is ever pasted into them. Names and paths
# go in as JSON on stdin and come back as JSON on stdout.
_PS_SHORTCUTS = (
    "$p = [Console]::In.ReadToEnd() | ConvertFrom-Json; $w = New-Object -ComObject WScript.Shell; "
    "$o = @{}; foreach ($i in @($p)) { try { $o[$i] = $w.CreateShortcut($i).TargetPath } catch {} }; "
    "$o | ConvertTo-Json -Compress"
)
_PS_STORE = (
    "$pk = @{}; Get-AppxPackage | ForEach-Object { $pk[$_.PackageFamilyName] = $_.InstallLocation }; "
    "@(Get-StartApps | Where-Object { $_.AppID -like '*_*!*' } | ForEach-Object { "
    "@{ name = $_.Name; aumid = $_.AppID; dir = $pk[($_.AppID -split '!')[0]] } }) | ConvertTo-Json -Compress"
)
_PS_PROCESSES = (
    "@(Get-CimInstance Win32_Process | Where-Object { $_.ExecutablePath } | ForEach-Object { "
    "@{ pid = $_.ProcessId; path = $_.ExecutablePath; cmd = $_.CommandLine } }) | ConvertTo-Json -Compress"
)


class RealWinApps:
    """Windows for real: PowerShell for lists, os.startfile and WM_CLOSE for acting."""

    def __init__(self, chrome_profile: str = "") -> None:
        self.chrome_profile = chrome_profile
        if chrome_profile and not _PROFILE.fullmatch(chrome_profile):
            log.warning("ARVEX_CHROME_PROFILE is not a plain folder name like Default or Profile 1; ignoring it")

    def _powershell(self, script: str, stdin: str = "") -> object:
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        done = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
            input=stdin, capture_output=True, text=True, timeout=POWERSHELL_TIMEOUT, check=True,
            creationflags=flags,
        )
        text = done.stdout.strip()
        return json.loads(text) if text else None

    def resolve_shortcuts(self, paths: list[Path]) -> dict[Path, str]:
        if not paths:
            return {}
        data = self._powershell(_PS_SHORTCUTS, json.dumps([str(p) for p in paths]))
        if not isinstance(data, dict):
            return {}
        return {Path(k): v for k, v in data.items() if isinstance(v, str) and v}

    def store_apps(self) -> list[App]:
        data = self._powershell(_PS_STORE)
        if isinstance(data, dict):
            data = [data]  # PowerShell unwraps a one-item list
        apps = []
        for item in data or []:
            name, aumid, folder = item.get("name"), item.get("aumid"), item.get("dir")
            if isinstance(name, str) and isinstance(aumid, str) and _AUMID.match(aumid):
                apps.append(App(name=name, kind="store", launch=aumid,
                                install_dir=folder if isinstance(folder, str) and folder else None))
        return apps

    def start(self, app: App) -> None:
        if app.kind == "store":
            if not _AUMID.match(app.launch):
                raise ValueError("not a Store app id")
            subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{app.launch}"])
            return
        args = launch_args(app, self.chrome_profile)
        if args is not None:
            subprocess.Popen(args)  # a list, never a shell
        else:
            os.startfile(app.launch)  # type: ignore[attr-defined]  # Windows only

    def running(self, app: App) -> list[int]:
        data = self._powershell(_PS_PROCESSES)
        if isinstance(data, dict):
            data = [data]
        return select_pids([p for p in data or [] if isinstance(p, dict)], app)

    def ask_to_close(self, pids: list[int]) -> int:
        if sys.platform != "win32":
            return 0
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32  # type: ignore[attr-defined]
        wanted = set(pids)
        sent = 0
        proc_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def visit(hwnd, _):
            nonlocal sent
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value in wanted and user32.IsWindowVisible(hwnd) and user32.GetWindow(hwnd, 4) == 0:
                if user32.PostMessageW(hwnd, 0x0010, 0, 0):  # WM_CLOSE: asks, never kills
                    sent += 1
            return True

        user32.EnumWindows(proc_type(visit), 0)
        return sent

    def front_exe(self) -> str:
        return foreground_exe()

    def bring_forward(self, app: App) -> bool:
        if sys.platform != "win32":
            return False
        import ctypes
        from ctypes import wintypes

        from .focus import front_is  # here, not at the top: focus.py imports App from arvex.apps

        user32 = ctypes.windll.user32  # type: ignore[attr-defined]
        target: list[int] = []
        proc_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def visit(hwnd, _):
            if user32.IsWindowVisible(hwnd) and user32.GetWindow(hwnd, 4) == 0:  # visible, top-level, unowned
                if front_is(app, window_exe(hwnd)):
                    target.append(hwnd)
                    return False
            return True

        user32.EnumWindows(proc_type(visit), 0)
        if not target:
            return False
        user32.ShowWindow(target[0], 9)  # SW_RESTORE
        return bool(user32.SetForegroundWindow(target[0]))  # Windows may refuse; the caller checks the front


def window_exe(hwnd) -> str:  # pragma: no cover  (Windows only)
    """The exe path of the program that owns a window, "" if Windows won't say."""
    import ctypes
    from ctypes import wintypes

    user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32  # type: ignore[attr-defined]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    handle = kernel32.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(len(buf))
        ok = kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size))
        return buf.value if ok else ""
    finally:
        kernel32.CloseHandle(handle)


def foreground_exe(hwnd: int | None = None) -> str:  # pragma: no cover  (Windows only)
    """The exe of the front window (or of `hwnd`). A Store app sits in ApplicationFrameHost.exe, so
    its real program is read from a child window."""
    if sys.platform != "win32":
        return ""
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32  # type: ignore[attr-defined]
    hwnd = hwnd or user32.GetForegroundWindow()
    if not hwnd:
        return ""
    exe = window_exe(hwnd)
    if exe_name(exe) != "applicationframehost.exe":
        return exe
    found: list[str] = []
    proc_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def visit(child, _):
        other = window_exe(child)
        if other and exe_name(other) != "applicationframehost.exe":
            found.append(other)
            return False
        return True

    user32.EnumChildWindows(hwnd, proc_type(visit), 0)
    return found[0] if found else ""
