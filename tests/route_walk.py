"""Every route an aiohttp app registers, with a path a test client can call (#1404).

The route guard tests walk this list, so a route added later is tested without anyone listing it.
"""

from __future__ import annotations

import re
from pathlib import Path

from aiohttp import web

PLACEHOLDER = re.compile(r"\{(\w+)\}")
SAMPLES = {"fact_id": "1", "n": "1"}  # placeholders whose route only matches digits


def concrete_routes(app: web.Application) -> list[tuple[str, str, str]]:
    """(method, canonical, sample_path) for every route except HEAD.

    Placeholders become 'x' ('1' for {fact_id} and the {n:\\d{1,2}} still). A static resource becomes its
    prefix plus a real file from its folder, so the request reaches the static handler and not a 404.
    """
    out: list[tuple[str, str, str]] = []
    for route in app.router.routes():
        if route.method == "HEAD":
            continue
        resource = route.resource
        assert resource is not None
        info = resource.get_info()
        if "formatter" in info:
            path = PLACEHOLDER.sub(lambda m: SAMPLES.get(m.group(1), "x"), info["formatter"])
        elif "prefix" in info:
            directory = Path(info["directory"])
            files = [p for p in sorted(directory.iterdir()) if p.is_file()]
            assert files, f"static folder {directory} has no file to request"
            path = f"{info['prefix'].rstrip('/')}/{files[0].name}"
        else:
            path = info["path"]
        out.append((route.method, resource.canonical, path))
    return out
