"""`data/shop/<id>/`: product state, check results and the files made. Everything ARVEX writes stays here."""

from __future__ import annotations

import json
import os
import re
import threading
from pathlib import Path

from ..config import PROJECT_ROOT

SHOP_ROOT = PROJECT_ROOT / "data" / "shop"
_ID = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


class ShopStore:
    def __init__(self, root: Path = SHOP_ROOT) -> None:
        self.root = Path(root).resolve()
        self.lock = threading.RLock()  # held while a product is made or changed

    def product_dir(self, id: str) -> Path:
        """The folder of one product. Raises ValueError for an id that is not kebab-case or escapes the root."""
        if not isinstance(id, str) or not _ID.fullmatch(id):
            raise ValueError("Not a product id.")
        path = (self.root / id).resolve()
        if not path.is_relative_to(self.root):
            raise ValueError("Not a product id.")
        return path

    def files_dir(self, id: str) -> Path:
        return self.product_dir(id) / "files"

    def _read(self, id: str, name: str) -> dict:
        try:
            data = json.loads((self.product_dir(id) / name).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def _write(self, id: str, name: str, data: dict) -> None:
        folder = self.product_dir(id)
        folder.mkdir(parents=True, exist_ok=True)
        tmp = folder / (name + ".tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        os.replace(tmp, folder / name)

    def read_state(self, id: str) -> dict:
        """`product.json`, or {} if there is none."""
        return self._read(id, "product.json")

    def write_state(self, id: str, **fields: object) -> None:
        """Merge `fields` into `product.json` (written to a temp file first, then swapped in)."""
        self._write(id, "product.json", {**self.read_state(id), **fields})

    def read_check(self, id: str) -> dict:
        return self._read(id, "check.json")

    def write_check(self, id: str, report: dict) -> None:
        self._write(id, "check.json", report)
