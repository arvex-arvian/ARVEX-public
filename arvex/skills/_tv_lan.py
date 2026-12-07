"""The LAN TV adapter's calls and its cache handling (split out of `tv.py`, #1746).

`tv.LanTvAdapter` adds `_locked`, which reads `tv.CALL_TIMEOUT` at call time, so it stays in `tv.py`.
"""

from __future__ import annotations

import contextlib
import http.client
import logging
import socket
from collections.abc import Iterator

from ._tv_base import (
    APPS,
    COULDNT_OPEN,
    DIAL_ST,
    NO_ANSWER,
    NO_APP,
    NOT_SET,
    ODD_ANSWER,
    ONLY_APPS,
    SOCKET_TIMEOUT,
    WOL_PACKETS,
    WOL_PORT,
    App,
    TvUnavailable,
    magic_packet,
)
from ._tv_upnp import _LanTvLink
from .pc import _clamp

log = logging.getLogger(f"{__package__}.tv")  # the same logger as before the split


class _LanTvCalls(_LanTvLink):
    """The adapter calls of `tv.LanTvAdapter`."""

    # --- the adapter calls -----------------------------------------------------------------

    def wake(self) -> None:
        if self.mac is None:
            raise TvUnavailable(NOT_SET)
        packet = magic_packet(self.mac)
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
                s.settimeout(SOCKET_TIMEOUT)
                local = self._local_ip()
                if local:  # Tailscale, VPN or Hyper-V adapters: leave by the one that reaches the TV
                    s.bind((local, 0))
                for _ in range(WOL_PACKETS):
                    s.sendto(packet, ("255.255.255.255", WOL_PORT))
        except OSError as e:
            log.warning("Wake-on-LAN packet not sent (%s)", type(e).__name__)
            raise TvUnavailable(NO_ANSWER) from e

    def is_on(self) -> bool:
        with self._locked():
            if self._port is not None:
                try:
                    with socket.create_connection((str(self.host), self._port), timeout=SOCKET_TIMEOUT):
                        return True
                except OSError:
                    self._forget()
            try:
                return self._search(DIAL_ST) is not None
            except OSError:
                return False

    def launch(self, app: App) -> None:
        if app not in APPS.values():  # a hard check behind the tool's own
            raise TvUnavailable(ONLY_APPS)
        with self._locked(), self._failing():
            url = self._check_url(self._apps_url or self._find_apps_url()).rstrip("/") + "/" + app
            status, _, _ = self._http("POST", url, b"", {"Content-Type": "text/plain; charset=utf-8"})
            if status in (200, 201):
                return
            if status == 404:
                raise TvUnavailable(NO_APP)
            raise TvUnavailable(COULDNT_OPEN)

    def volume(self) -> tuple[int, bool]:
        with self._locked(), self._failing():
            level = self._soap("GetVolume", "", "CurrentVolume")
            muted = self._soap("GetMute", "", "CurrentMute")
            try:
                return _clamp(int(level)), muted.strip().lower() in ("1", "true", "yes")
            except ValueError:
                raise TvUnavailable(ODD_ANSWER) from None

    def set_volume(self, percent: int) -> None:
        with self._locked(), self._failing():
            self._soap("SetVolume", f"<DesiredVolume>{_clamp(int(percent))}</DesiredVolume>")

    def set_mute(self, muted: bool) -> None:
        with self._locked(), self._failing():
            self._soap("SetMute", f"<DesiredMute>{1 if muted else 0}</DesiredMute>")

    def _forget(self) -> None:
        self._apps_url = self._control_url = self._port = None

    @contextlib.contextmanager
    def _failing(self) -> Iterator[None]:
        """Forget the cache on any failure (the TV may have moved), and turn network errors into NO_ANSWER."""
        try:
            yield
        except TvUnavailable:
            self._forget()
            raise
        except (OSError, http.client.HTTPException) as e:
            self._forget()
            log.info("The TV didn't answer (%s)", type(e).__name__)
            raise TvUnavailable(NO_ANSWER) from e
