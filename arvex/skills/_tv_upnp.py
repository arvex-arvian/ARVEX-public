"""The LAN TV adapter's discovery, HTTP, SOAP and URL check, and the XML helpers (split out of `tv.py`, #1746).

`tv.LanTvAdapter` is built on `_LanTvLink` (here) and `_tv_lan._LanTvCalls`; its `_locked` stays in `tv.py`,
where `CALL_TIMEOUT` lives. Sockets and connections go through `socket.socket` and `http.client.HTTPConnection`
at call time, so a patch on either still reaches them.
"""

from __future__ import annotations

import http.client
import logging
import socket
import threading
import time
import xml.etree.ElementTree as ET
from ipaddress import IPv4Address
from urllib.parse import urljoin, urlsplit

from ._tv_base import (
    COULDNT_OPEN,
    DIAL_ST,
    MAX_REPLY,
    NO_ANSWER,
    NO_VOLUME,
    ODD_ANSWER,
    RC_ST,
    SOCKET_TIMEOUT,
    SSDP_PORT,
    WOL_PORT,
    TvUnavailable,
)

log = logging.getLogger(f"{__package__}.tv")  # the same logger as before the split


class _LanTvLink:
    """The state and the network side of `tv.LanTvAdapter`."""

    def __init__(self, host: IPv4Address, mac: bytes | None) -> None:
        self.host = host
        self.mac = mac
        self._lock = threading.Lock()
        self._apps_url: str | None = None  # DIAL Application-URL
        self._control_url: str | None = None  # RenderingControl controlURL
        self._port: int | None = None  # where the TV last answered over HTTP, for is_on

    # --- discovery ---------------------------------------------------------------------------

    def _local_ip(self) -> str | None:
        """This PC's address on the route to the TV (UDP connect sends nothing)."""
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
                probe.connect((str(self.host), WOL_PORT))
                return probe.getsockname()[0]
        except OSError:
            return None

    def _search(self, st: str) -> str | None:
        """One unicast M-SEARCH to the TV, not a network scan. The LOCATION it answers, or None.

        The unicast form (UDA 1.1): HOST is the TV itself and there is no MX, so the TV answers at once
        instead of after a random delay that could miss our one-second window.
        """
        query = (f"M-SEARCH * HTTP/1.1\r\nHOST: {self.host}:{SSDP_PORT}\r\nMAN: \"ssdp:discover\"\r\n"
                 f"ST: {st}\r\n\r\n").encode("ascii")
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.settimeout(SOCKET_TIMEOUT)
            s.sendto(query, (str(self.host), SSDP_PORT))
            deadline = time.monotonic() + SOCKET_TIMEOUT
            while (left := deadline - time.monotonic()) > 0:
                s.settimeout(left)
                try:
                    data, (sender, _) = s.recvfrom(MAX_REPLY)
                except TimeoutError:
                    return None
                if sender != str(self.host):
                    continue  # anyone else on the LAN is ignored
                for line in data.decode("latin-1").split("\r\n")[1:]:
                    name, _, value = line.partition(":")
                    if name.strip().lower() == "location":
                        return value.strip()
        return None

    def _location(self, st: str) -> str:
        location = self._search(st)
        if location is None:
            raise TvUnavailable(NO_ANSWER)
        return self._check_url(location)

    def _find_apps_url(self) -> str:
        status, headers, _ = self._http("GET", self._location(DIAL_ST))
        apps_url = headers.get("application-url")
        if status != 200 or not apps_url:
            raise TvUnavailable(COULDNT_OPEN)
        self._apps_url = self._check_url(apps_url)
        return self._apps_url

    def _find_control_url(self) -> str:
        try:
            location = self._location(RC_ST)
        except TvUnavailable:
            raise TvUnavailable(NO_VOLUME) from None
        status, _, body = self._http("GET", location)
        if status != 200:
            raise TvUnavailable(NO_VOLUME)
        root = _parse_xml(body)
        base = next((e.text.strip() for e in root.iter() if _local(e.tag) == "URLBase" and e.text), location)
        for service in (e for e in root.iter() if _local(e.tag) == "service"):
            fields = {_local(c.tag): (c.text or "").strip() for c in service}
            if fields.get("serviceType") == RC_ST and fields.get("controlURL"):
                self._control_url = self._check_url(urljoin(base, fields["controlURL"]))
                return self._control_url
        raise TvUnavailable(NO_VOLUME)

    # --- HTTP, SOAP and the URL check --------------------------------------------------------

    def _check_url(self, url: str) -> str:
        """`url` if it is plain http to ARVEX_TV_HOST itself, else refused."""
        try:
            parts = urlsplit(url)
            port = parts.port
        except ValueError:
            raise TvUnavailable(ODD_ANSWER) from None
        if parts.scheme != "http" or parts.hostname != str(self.host) or parts.username or parts.password:
            log.warning("The TV gave an address that isn't the TV's own; refused")
            raise TvUnavailable(ODD_ANSWER)
        if port is None:
            url = parts._replace(netloc=f"{self.host}:80").geturl()
        return url

    def _http(self, method: str, url: str, body: bytes | None = None,
              headers: dict[str, str] | None = None) -> tuple[int, dict[str, str], bytes]:
        """One request to the TV. http.client never follows a redirect and never uses a proxy."""
        parts = urlsplit(self._check_url(url))
        port = parts.port or 80
        path = parts.path or "/"
        if parts.query:
            path += "?" + parts.query
        conn = http.client.HTTPConnection(str(self.host), port, timeout=SOCKET_TIMEOUT)
        try:
            conn.request(method, path, body=body, headers=headers or {})
            response = conn.getresponse()
            data = response.read(MAX_REPLY + 1)
            if len(data) > MAX_REPLY:
                raise TvUnavailable(ODD_ANSWER)
            self._port = port
            return response.status, {k.lower(): v for k, v in response.getheaders()}, data
        finally:
            conn.close()

    def _soap(self, action: str, args: str, want: str | None = None) -> str:
        """One RenderingControl call on channel Master. The `want` field of the answer ("" for none)."""
        url = self._control_url or self._find_control_url()
        envelope = ('<?xml version="1.0" encoding="utf-8"?>'
                    '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
                    's:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/"><s:Body>'
                    f'<u:{action} xmlns:u="{RC_ST}"><InstanceID>0</InstanceID><Channel>Master</Channel>{args}'
                    f'</u:{action}></s:Body></s:Envelope>').encode()
        status, _, body = self._http("POST", url, envelope, {"Content-Type": 'text/xml; charset="utf-8"',
                                                            "SOAPACTION": f'"{RC_ST}#{action}"'})
        if status != 200:  # 500 is a SOAP fault: this TV doesn't do it
            raise TvUnavailable(NO_VOLUME)
        if want is None:
            return ""
        found = next((e.text or "" for e in _parse_xml(body).iter() if _local(e.tag) == want), None)
        if found is None:
            raise TvUnavailable(NO_VOLUME)
        return found


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _parse_xml(body: bytes) -> ET.Element:
    """The TV's XML, with no DOCTYPE or entities (so no entity expansion), else refused."""
    if b"<!doctype" in body.lower() or b"<!entity" in body.lower():
        raise TvUnavailable(ODD_ANSWER)
    try:
        # Safe: DOCTYPE and ENTITY are refused above, replies are capped at 64 KB and come only from ARVEX_TV_HOST.
        return ET.fromstring(body)  # nosec B314
    except ET.ParseError:
        raise TvUnavailable(ODD_ANSWER) from None
