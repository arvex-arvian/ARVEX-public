"""The Gitea client: one repository's API, with paging and cached labels and workflows."""

from __future__ import annotations

import os
from collections.abc import Callable, Iterator
from typing import Any

from .base import PAGE, GhError, HttpError
from .helpers import link_next, log

# ---------------------------------------------------------------- the Gitea client


class Gitea:
    def __init__(self, http: Any, repo: str) -> None:
        self.http = http
        self.repo = repo
        self._labels: dict[str, dict] | None = None
        self._workflows: dict[str, str] | None = None
        self._repo_info: dict | None = None

    def r(self, path: str = "") -> str:
        return f"repos/{self.repo}/{path}".rstrip("/")

    def call(self, method: str, path: str, query: dict | None = None, body: Any = None) -> Any:
        return self.http.request(method, path, query, body).json()

    def get(self, path: str, query: dict | None = None) -> Any:
        return self.call("GET", path, query)

    def raw(self, path: str, query: dict | None = None) -> bytes:
        return self.http.request("GET", path, query, None).body

    def walk(self, path: str, query: dict | None = None, key: str | None = None) -> Iterator[Any]:
        """Every item of a list endpoint, reading the next page only when the caller wants more."""
        page, seen = 1, 0
        while True:
            q = {**(query or {}), "limit": str(PAGE), "page": str(page)}
            resp = self.http.request("GET", path, q, None)
            data = resp.json()
            batch = ((data or {}).get(key) or []) if key else (data or [])
            yield from batch
            seen += len(batch)
            total = resp.headers.get("x-total-count", "")
            if key and isinstance(data, dict) and isinstance(data.get("total_count"), int):
                total = total or str(data["total_count"])
            if not batch or (total.isdigit() and seen >= int(total)):
                return
            if "link" in resp.headers and not link_next(resp.headers):
                return
            if not total.isdigit() and "link" not in resp.headers and len(batch) < PAGE:
                return
            page += 1

    def items(self, path: str, query: dict | None = None, limit: int = 1000, key: str | None = None,
              stop: Callable[[dict], bool] | None = None) -> list:
        """Up to `limit` items of a list endpoint. `stop(item)` true on an item ends the walk early
        (for lists sorted newest first)."""
        out: list = []
        for item in self.walk(path, query, key):
            if stop and stop(item):
                break
            out.append(item)
            if len(out) >= limit:
                break
        return out

    def repo_info(self) -> dict:
        if self._repo_info is None:
            self._repo_info = self.get(self.r()) or {}
        return self._repo_info

    def default_branch(self) -> str:
        return self.repo_info().get("default_branch") or "main"

    def labels(self) -> dict[str, dict]:
        if self._labels is None:
            self._labels = {lb["name"]: lb for lb in self.items(self.r("labels"))}
        return self._labels

    def workflow_names(self) -> dict[str, str]:
        """Workflow file name (ci.yml) -> its `name:`."""
        if self._workflows is None:
            try:
                found = self.get(self.r("actions/workflows")) or {}
            except HttpError as err:
                log(f"could not list workflows ({err})")
                found = {}
            self._workflows = {w["id"]: w.get("name") or w["id"] for w in found.get("workflows") or []}
        return self._workflows

    def workflow_file(self, workflow: str) -> str:
        """A workflow given by file name or by name, as its file name."""
        if workflow.endswith((".yml", ".yaml")):
            return os.path.basename(workflow)
        for file, name in self.workflow_names().items():
            if name == workflow:
                return file
        raise GhError(f"could not find any workflows named {workflow}")


Shaper = Callable[[Gitea, dict], Any]
