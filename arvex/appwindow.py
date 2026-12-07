"""One ARVEX app window: the face or a side screen, in its own process.

ARVEX starts one of these per window (`python -m arvex.appwindow --url ... --title ...`), so each
window is a process it can close again, the same way it closed its browser windows before. The
window is a frameless full-screen WebView2 window (pywebview), titled and iconned as ARVEX, with
sound allowed without a click. WebView2 ships with Windows 10 and 11.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from pathlib import Path

from .vault.redact import RedactingFormatter

# Sound plays without a click first, like the --autoplay-policy flag ARVEX gave Edge. Set before
# WebView2 starts; it also carries pywebview's own default flag, which this variable replaces.
BROWSER_ARGS = "--autoplay-policy=no-user-gesture-required --disable-features=ElasticOverscroll"
APP_ID = "Arvex.ARVEX"  # one taskbar group with ARVEX's own icon, not Python's
ICON = Path(__file__).resolve().parent.parent / "web" / "icon.ico"
STORAGE = Path.home() / ".arvex" / "webview"  # keeps the face's saved choices between runs
WEBVIEW2_URL = "https://go.microsoft.com/fwlink/p/?LinkId=2124703"
WINDOW_SIZE = (640, 480)  # the window opens this size on its screen, then goes full screen there
WINDOWED_SIZE = (1280, 800)
EXIT_NO_WEBVIEW = 3


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="One ARVEX app window")
    parser.add_argument("--url", required=True)
    parser.add_argument("--title", default="ARVEX")
    parser.add_argument("--x", type=int)
    parser.add_argument("--y", type=int)
    parser.add_argument("--windowed", action="store_true", help="a normal window instead of full screen")
    parser.add_argument("--side", action="store_true", help="a side screen (ARVEX finds and closes these)")
    parser.add_argument("--screen", type=int, help="the side screen's number")
    return parser.parse_args(argv)


def window_options(args: argparse.Namespace) -> dict:
    """The pywebview create_window() options for these arguments."""
    width, height = WINDOWED_SIZE if args.windowed else WINDOW_SIZE
    options = {"title": args.title, "url": args.url, "width": width, "height": height,
               "fullscreen": not args.windowed, "frameless": not args.windowed,
               "background_color": "#000000", "easy_drag": False, "text_select": False}
    if args.x is not None and args.y is not None:
        options.update(x=args.x, y=args.y)
    return options


class Api:
    """What the pages can call as window.pywebview.api: a side screen closes itself (Esc, double-click,
    or when the face is gone), since WebView2 ignores window.close() in a window it didn't open."""

    def __init__(self) -> None:
        # Private on purpose: pywebview walks every public attribute of the api to offer it to the
        # page, and walking the window's .NET form (window.native) recurses forever, flooding the
        # console with "maximum recursion depth exceeded" errors (#640). It skips names starting with _.
        self._window = None

    def close(self) -> None:
        if self._window is not None:
            self._window.destroy()


def _windows_setup() -> None:
    import ctypes

    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    except (AttributeError, OSError):
        pass


def _set_icon(window) -> None:
    """Swap Python's icon for ARVEX's on the window and its taskbar button. Windows only."""
    if sys.platform != "win32" or not ICON.is_file():
        return
    import ctypes

    try:
        hwnd = window.native.Handle.ToInt64()
        user32 = ctypes.windll.user32
        user32.LoadImageW.restype = ctypes.c_void_p
        user32.SendMessageW.argtypes = (ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_void_p)
        for which, size in ((1, 0), (0, 16)):  # ICON_BIG at the default size, ICON_SMALL at 16 px
            icon = user32.LoadImageW(None, str(ICON), 1, size, size, 0x10 | (0x40 if not size else 0))
            if icon:
                user32.SendMessageW(ctypes.c_void_p(hwnd), 0x80, which, ctypes.c_void_p(icon))  # WM_SETICON
    except Exception as exc:  # a cosmetic touch: never stop the window over it
        logging.getLogger(__name__).debug("Couldn't set the ARVEX icon: %s", exc)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    for handler in logging.getLogger().handlers:
        handler.setFormatter(RedactingFormatter(handler.formatter or logging.Formatter()))
    os.environ["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] = BROWSER_ARGS
    try:
        import webview
    except ImportError:
        print("ARVEX's window part (pywebview) isn't installed. Run scripts\\setup.bat again, then start ARVEX.",
              file=sys.stderr)
        return EXIT_NO_WEBVIEW
    if sys.platform == "win32":
        _windows_setup()
    api = Api()
    window = webview.create_window(js_api=api, **window_options(args))
    api._window = window
    window.events.shown += lambda: _set_icon(window)
    # Each side screen gets its own WebView2 folder, so its own browser and graphics process: with one
    # shared folder a stall in one window froze every ARVEX screen for seconds at startup (#670).
    storage = STORAGE / f"screen-{args.screen}" if args.side and args.screen is not None else STORAGE
    storage.mkdir(parents=True, exist_ok=True)
    try:
        webview.start(private_mode=False, storage_path=str(storage))
    except Exception as exc:  # most often WebView2 missing or broken
        print(f"ARVEX couldn't open its window ({exc}). It needs Microsoft Edge WebView2, which comes with "
              f"Windows 10 and 11. Install it from {WEBVIEW2_URL} and start ARVEX again.", file=sys.stderr)
        return EXIT_NO_WEBVIEW
    return 0


if __name__ == "__main__":
    sys.exit(main())
