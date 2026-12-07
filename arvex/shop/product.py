"""Making and checking a product. Sync and pure: the skill runs it in a thread.

State per product: making -> checked | failed. Only `make_product` and `add_savings_sheet` change it,
and `checked` is set only when every check passed. Nothing here writes outside the store.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from . import excel, guide
from .checks import Check, CheckReport
from .ideas import BUDGET_ID, GUIDE_ID, Idea
from .pdf import export_pdf
from .store import ShopStore

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Product:
    build: Callable[[Idea, Path], list[Path]]  # write the files into the folder, return them
    check: Callable[[Path], list[Check]]  # check the files in the folder


def _build_budget(idea: Idea, folder: Path) -> list[Path]:
    return [excel.build_budget(folder / excel.FILE_NAME)]


def _build_guide(idea: Idea, folder: Path) -> list[Path]:
    model = guide.ai_assistant_guide()
    files = [guide.render_docx(model, folder / guide.FILE_NAME)]
    html_path = guide.render_html(model, folder / guide.HTML_NAME)
    pdf = export_pdf(html_path, folder / guide.FILE_NAME.replace(".docx", ".pdf"))
    return files + ([pdf] if pdf else [])


def _check_guide(folder: Path) -> list[Check]:
    return guide.check_docx(folder)


PRODUCTS: dict[str, Product] = {
    BUDGET_ID: Product(_build_budget, excel.check_workbook),
    GUIDE_ID: Product(_build_guide, _check_guide),
}


def check_product(id: str, store: ShopStore) -> CheckReport:
    """Run the checks on the files of product `id`, write `check.json` and return the report."""
    product = PRODUCTS.get(id)
    if product is None:
        report = CheckReport([Check("known_product", False, "no checker for this product")])
    else:
        folder = store.files_dir(id)
        report = CheckReport(product.check(folder))
        if id == GUIDE_ID:
            has_pdf = any(folder.glob("*.pdf"))
            report.extra["pdf"] = "ok" if has_pdf else "skipped"  # a missing PDF never fails the check
    store.write_check(id, report.to_json())
    return report


def _finish(id: str, store: ShopStore, report: CheckReport) -> None:
    store.write_state(id, status="checked" if report.ok else "failed", error="")


def make_product(idea: Idea, store: ShopStore) -> Path:
    """Build the product for `idea`, check it and set its state. Returns the product folder.

    Any exception sets the state to `failed`, records it in `product.json` and is raised again.
    """
    product = PRODUCTS.get(idea.id)
    if product is None:
        raise KeyError(f"No builder for {idea.id}")
    with store.lock:
        if store.read_state(idea.id).get("status") == "checked":
            log.info("%s is already made; leaving the files as they are", idea.id)
            return store.product_dir(idea.id)  # never overwrite a copy the user may have filled in
        store.write_state(idea.id, status="making", made_at=time.strftime("%Y-%m-%dT%H:%M:%S"), error="")
        try:
            files = store.files_dir(idea.id)
            files.mkdir(parents=True, exist_ok=True)
            product.build(idea, files)
            _finish(idea.id, store, check_product(idea.id, store))
        except Exception as exc:
            log.warning("Making %s failed", idea.id, exc_info=True)
            store.write_state(idea.id, status="failed", error=type(exc).__name__)
            raise
    return store.product_dir(idea.id)


def add_savings_sheet(store: ShopStore) -> CheckReport:
    """Add the Savings sheet to the made budget planner, then check it again and set the state.

    If the planner cannot be saved (for example it is open in Excel) its files are untouched, so the old
    state stays and only the error is recorded.
    """
    path = store.files_dir(BUDGET_ID) / excel.FILE_NAME
    with store.lock:
        if not path.is_file():
            raise FileNotFoundError("The budget planner has not been made yet.")
        before = store.read_state(BUDGET_ID).get("status")
        store.write_state(BUDGET_ID, status="making", error="")
        try:
            excel.add_savings_sheet(path)
        except Exception as exc:
            log.warning("Adding the savings sheet failed", exc_info=True)
            store.write_state(BUDGET_ID, status=before or "failed", error=type(exc).__name__)
            raise
        try:
            report = check_product(BUDGET_ID, store)
            _finish(BUDGET_ID, store, report)
        except Exception as exc:
            log.warning("Checking the savings sheet failed", exc_info=True)
            store.write_state(BUDGET_ID, status="failed", error=type(exc).__name__)
            raise
    return report
