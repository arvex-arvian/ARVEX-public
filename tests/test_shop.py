"""The shop product maker (#863): store, Excel planner, guide, checks. Files go to a tmp dir; no network."""

import json
import os
import re

import pytest

pytest.importorskip("openpyxl")
pytest.importorskip("docx")

from docx import Document  # noqa: E402
from openpyxl import Workbook, load_workbook  # noqa: E402

from arvex.shop import ShopStore, check_product, excel, guide, load_ideas, make_product, pdf, product  # noqa: E402
from arvex.shop.ideas import BUDGET_ID, GUIDE_ID, IDEAS_PATH, Idea  # noqa: E402
from arvex.shop.product import Product, add_savings_sheet  # noqa: E402

IDEAS = {i.id: i for i in load_ideas()}


@pytest.fixture
def store(tmp_path):
    return ShopStore(tmp_path / "shop")


class Num:
    """A number for the tiny formula evaluator: dividing by zero gives 0, so IF(goal=0,0,saved/goal) works."""

    def __init__(self, v):
        self.v = v

    def _o(self, o):
        return o.v if isinstance(o, Num) else o

    def __add__(self, o):
        return Num(self.v + self._o(o))

    def __sub__(self, o):
        return Num(self.v - self._o(o))

    def __mul__(self, o):
        return Num(self.v * self._o(o))

    def __truediv__(self, o):
        return Num(self.v / self._o(o) if self._o(o) else 0)

    def __eq__(self, o):
        return self.v == self._o(o)

    def __hash__(self):
        return hash(self.v)


def value(wb, sheet, ref):
    cell = wb[sheet][ref].value
    if isinstance(cell, str) and cell.startswith("="):
        return evaluate(wb, sheet, cell)
    return cell or 0


def evaluate(wb, sheet, formula):
    expr = formula[1:].replace("=", "==").replace("<>", "!=")
    expr = re.sub(
        r"SUM\(([A-Z]+)(\d+):([A-Z]+)(\d+)\)",
        lambda m: f"S('{m[1]}',{m[2]},{m[4]})", expr,
    )
    expr = re.sub(r"(?<![A-Za-z'\"])\b([A-Z]{1,2}\d+)\b", r"R('\1')", expr)

    def R(ref):
        return Num(value(wb, sheet, ref))

    def S(col, a, b):
        return Num(sum(value(wb, sheet, f"{col}{r}") for r in range(int(a), int(b) + 1)))

    def IF(c, a, b):
        return a if c else b

    result = eval(expr, {"R": R, "S": S, "IF": IF})  # our own generated formulas, in a test
    return result.v if isinstance(result, Num) else result


def filled(path):
    wb = load_workbook(path)
    ws = wb[excel.BUDGET_SHEET]
    for row, amount in zip(range(4, 7), (2000, 500, 100), strict=True):
        ws.cell(row=row, column=2, value=amount)
    for row, amount in zip(range(4, 8), (800, 300, 100, 50), strict=True):
        ws.cell(row=row, column=5, value=amount)
    return wb


# --- store ---------------------------------------------------------------

def test_store_state_roundtrip_and_merge(store):
    assert store.read_state("excel-budget-planner") == {}
    store.write_state("excel-budget-planner", status="making", made_at="x")
    store.write_state("excel-budget-planner", status="checked")
    assert store.read_state("excel-budget-planner") == {"status": "checked", "made_at": "x"}
    assert not list(store.product_dir("excel-budget-planner").glob("*.tmp"))


@pytest.mark.parametrize("bad", ["../x", "a/b", "A", "", "..", "a..b", "-a", "a b", "x\\y"])
def test_store_rejects_bad_ids(store, bad):
    with pytest.raises(ValueError):
        store.product_dir(bad)
    with pytest.raises(ValueError):
        store.write_state(bad, status="making")


def test_store_reads_a_damaged_state_file_as_empty(store):
    store.write_state("a-b", status="making")
    (store.product_dir("a-b") / "product.json").write_text("{not json", encoding="utf-8")
    assert store.read_state("a-b") == {}


def test_ideas_file_is_read_only_and_missing_file_is_empty(tmp_path):
    assert load_ideas(tmp_path / "nope.json") == []
    before = IDEAS_PATH.read_bytes()
    assert BUDGET_ID in IDEAS and GUIDE_ID in IDEAS
    assert IDEAS_PATH.read_bytes() == before


# --- Excel ---------------------------------------------------------------

def test_budget_totals_balance_and_chart(tmp_path):
    path = excel.build_budget(tmp_path / excel.FILE_NAME)
    wb = filled(path)
    assert not excel.formula_problems(wb)
    assert value(wb, "Budget", "B10") == 2600
    assert value(wb, "Budget", "E16") == 1250
    assert value(wb, "Budget", "B12") == 1350
    assert len(wb["Budget"]._charts) == 1
    assert wb.calculation.fullCalcOnLoad is True
    assert all(c.ok for c in excel.check_workbook(tmp_path))


def test_savings_sheet_percent_reached(tmp_path):
    path = excel.build_budget(tmp_path / excel.FILE_NAME)
    excel.add_savings_sheet(path)
    wb = load_workbook(path)
    assert excel.SAVINGS_SHEET in wb.sheetnames
    assert len(wb["Budget"]._charts) == 1  # the chart survives the edit
    ws = wb["Savings"]
    ws["B3"], ws["B4"] = 2000, 500
    assert value(wb, "Savings", "B5") == 0.25
    ws["B3"] = 0
    assert value(wb, "Savings", "B5") == 0
    assert all(c.ok for c in excel.check_workbook(tmp_path))
    excel.add_savings_sheet(path)  # again: still one Savings sheet
    assert load_workbook(path).sheetnames.count("Savings") == 1


def test_broken_formula_reference_fails_the_check(tmp_path):
    wb = Workbook()
    wb.active.title = "Budget"
    wb.active["A1"] = "=SUM(B1:B99)"
    wb.active["B1"] = 1
    wb.active["A2"] = "=Z50+1"
    wb.save(tmp_path / excel.FILE_NAME)
    report = {c.name: c for c in excel.check_workbook(tmp_path)}
    assert not report["formula_references"].ok
    assert "B99" in report["formula_references"].detail
    assert not report["has_chart"].ok


def test_unexpected_function_and_missing_sheet_fail(tmp_path):
    wb = Workbook()
    wb.active.title = "Budget"
    wb.active["A1"] = "=HYPERLINK(A2)"
    wb.active["A2"] = "=Nowhere!A1"
    problems = excel.formula_problems(wb)
    assert any("HYPERLINK" in p for p in problems)
    assert any("missing sheet" in p for p in problems)


def test_check_workbook_on_missing_or_damaged_file(tmp_path):
    assert not excel.check_workbook(tmp_path)[0].ok
    (tmp_path / excel.FILE_NAME).write_text("not a workbook", encoding="utf-8")
    assert [c.ok for c in excel.check_workbook(tmp_path)] == [False]


# --- guide ---------------------------------------------------------------

def test_guide_docx_has_title_steps_and_note(tmp_path):
    path = guide.render_docx(guide.ai_assistant_guide(), tmp_path / guide.FILE_NAME)
    doc = Document(path)
    styles = [p.style.name for p in doc.paragraphs]
    assert styles.count("Title") == 1
    steps = [p.text for p in doc.paragraphs if p.style.name == guide.STEP_STYLE]
    assert len(steps) >= 5 and all(s.strip() for s in steps)
    text = "\n".join(p.text for p in doc.paragraphs)
    assert not re.search(r"todo|lorem|\[insert|\{\{", text, re.IGNORECASE)
    assert guide.AI_HEADING in text
    assert all(c.ok for c in guide.check_docx(tmp_path))
    assert all(c.ok for c in guide.check_guide_model(guide.ai_assistant_guide()))


def bad_guide(**changes):
    g = guide.ai_assistant_guide()
    fields = {"title": g.title, "intro": g.intro, "steps": g.steps, "ai_note": g.ai_note, **changes}
    return guide.Guide(**fields)


@pytest.mark.parametrize("changes, failing", [
    ({"title": " "}, "title"),
    ({"steps": guide.ai_assistant_guide().steps[:4]}, "steps"),
    ({"steps": [guide.Step("One", "")] + guide.ai_assistant_guide().steps}, "no_empty_steps"),
    ({"ai_note": ""}, "ai_note"),
    ({"intro": "TODO write this"}, "no_placeholders"),
    ({"intro": "Lorem ipsum"}, "no_placeholders"),
    ({"intro": "Dear [insert name]"}, "no_placeholders"),
    ({"intro": "Hello {{name}}"}, "no_placeholders"),
])
def test_bad_guides_fail_in_the_docx_and_the_model(tmp_path, changes, failing):
    g = bad_guide(**changes)
    assert failing in {c.name for c in guide.check_guide_model(g) if not c.ok}
    guide.render_docx(g, tmp_path / guide.FILE_NAME)
    assert failing in {c.name for c in guide.check_docx(tmp_path) if not c.ok}


def test_check_docx_on_missing_file(tmp_path):
    assert [c.ok for c in guide.check_docx(tmp_path)] == [False]


def test_html_escapes_and_has_no_outside_links(tmp_path):
    g = bad_guide(intro="<script>alert(1)</script> & more")
    text = guide.render_html(g, tmp_path / "g.html").read_text(encoding="utf-8")
    assert "<script>" not in text and "&lt;script&gt;" in text
    assert "http://" not in text and "https://" not in text


def test_pdf_is_none_when_edge_is_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(pdf, "find_edge", lambda: None)
    assert pdf.export_pdf(tmp_path / "a.html", tmp_path / "a.pdf") is None


@pytest.mark.skipif(os.name != "nt", reason="headless Edge is Windows only")
def test_pdf_export_on_windows(tmp_path):
    html = guide.render_html(guide.ai_assistant_guide(), tmp_path / "g.html")
    out = pdf.export_pdf(html, tmp_path / "g.pdf")
    assert out is None or out.stat().st_size > 1024


# --- make_product and check_product ----------------------------------------

def test_make_budget_planner_goes_making_to_checked(store, monkeypatch):
    states = []
    real_check = product.check_product

    def spy(id, st):
        states.append(st.read_state(id)["status"])
        return real_check(id, st)

    monkeypatch.setattr(product, "check_product", spy)
    folder = make_product(IDEAS[BUDGET_ID], store)
    assert states == ["making"]
    assert store.read_state(BUDGET_ID)["status"] == "checked"
    assert folder == store.product_dir(BUDGET_ID)
    report = json.loads((folder / "check.json").read_text(encoding="utf-8"))
    assert report["ok"] is True and {c["name"] for c in report["checks"]} >= {"has_chart", "formula_references"}
    assert (folder / "files" / excel.FILE_NAME).is_file()
    assert list(store.root.iterdir()) == [folder]  # nothing written outside data/shop/<id>


def test_make_guide_checks_docx_and_marks_pdf_skipped(store, monkeypatch):
    monkeypatch.setattr(product, "export_pdf", lambda html, out: None)
    make_product(IDEAS[GUIDE_ID], store)
    assert store.read_state(GUIDE_ID)["status"] == "checked"
    assert store.read_check(GUIDE_ID)["pdf"] == "skipped"


def test_broken_product_fails_and_never_becomes_checked(store, monkeypatch):
    def build(idea, folder):
        wb = Workbook()
        wb.active.title = "Budget"
        wb.active["A1"] = "=SUM(Q90:Q91)"
        wb.save(folder / excel.FILE_NAME)
        return [folder / excel.FILE_NAME]

    monkeypatch.setitem(product.PRODUCTS, BUDGET_ID, Product(build, excel.check_workbook))
    make_product(IDEAS[BUDGET_ID], store)
    assert store.read_state(BUDGET_ID)["status"] == "failed"
    report = store.read_check(BUDGET_ID)
    assert report["ok"] is False
    assert not next(c for c in report["checks"] if c["name"] == "formula_references")["ok"]


def test_placeholder_guide_fails_the_product(store, monkeypatch):
    broken = bad_guide(intro="TODO")
    monkeypatch.setattr(product.guide, "ai_assistant_guide", lambda: broken)
    monkeypatch.setattr(product, "export_pdf", lambda html, out: None)
    make_product(IDEAS[GUIDE_ID], store)
    assert store.read_state(GUIDE_ID)["status"] == "failed"


def test_builder_exception_sets_failed_and_is_raised(store, monkeypatch):
    def boom(idea, folder):
        raise OSError("disk full")

    monkeypatch.setitem(product.PRODUCTS, BUDGET_ID, Product(boom, excel.check_workbook))
    with pytest.raises(OSError):
        make_product(IDEAS[BUDGET_ID], store)
    state = store.read_state(BUDGET_ID)
    assert state["status"] == "failed" and state["error"] == "OSError"


def test_unknown_idea_has_no_builder(store):
    with pytest.raises(KeyError):
        make_product(Idea("job-hunt-tracker", "Job-Hunt Tracker (Excel)", "excel"), store)
    assert not store.product_dir("job-hunt-tracker").exists()


def test_check_unknown_product_fails(store):
    report = check_product("job-hunt-tracker", store)
    assert not report.ok and store.read_check("job-hunt-tracker")["ok"] is False


def test_add_savings_sheet_rechecks_and_sets_state(store):
    with pytest.raises(FileNotFoundError):
        add_savings_sheet(store)
    make_product(IDEAS[BUDGET_ID], store)
    report = add_savings_sheet(store)
    assert report.ok and store.read_state(BUDGET_ID)["status"] == "checked"
    wb = load_workbook(store.files_dir(BUDGET_ID) / excel.FILE_NAME)
    assert "Savings" in wb.sheetnames


def test_add_savings_check_crash_sets_failed(store, monkeypatch):
    make_product(IDEAS[BUDGET_ID], store)

    def boom(id, st):
        raise OSError("disk full")

    monkeypatch.setattr(product, "check_product", boom)
    with pytest.raises(OSError):
        add_savings_sheet(store)
    assert store.read_state(BUDGET_ID)["status"] == "failed"


def test_shop_code_makes_no_network_calls():
    from pathlib import Path

    for path in Path(product.__file__).parent.glob("*.py"):
        if path.name == "sales.py":
            continue  # the sales tracker reads Gumroad by design (#865); making products stays offline
        if path.name == "apify_http.py":
            continue  # the read-only Apify client, by design (#1073, #2065); everything else here stays offline
        imports = "\n".join(
            line for line in path.read_text(encoding="utf-8").splitlines() if re.match(r"\s*(?:import|from) ", line)
        )  # imports only: the guide text may name a provider
        assert not re.search(r"\b(?:requests|aiohttp|urllib|socket|httpx|anthropic)\b", imports), path.name


def test_make_twice_keeps_the_users_copy(store):
    make_product(IDEAS[BUDGET_ID], store)
    path = store.files_dir(BUDGET_ID) / excel.FILE_NAME
    wb = load_workbook(path)
    wb["Budget"]["B4"] = 1234
    wb.save(path)
    make_product(IDEAS[BUDGET_ID], store)
    assert load_workbook(path)["Budget"]["B4"].value == 1234
    assert store.read_state(BUDGET_ID)["status"] == "checked"


def test_failed_product_can_be_made_again(store, monkeypatch):
    store.write_state(BUDGET_ID, status="failed")
    make_product(IDEAS[BUDGET_ID], store)
    assert store.read_state(BUDGET_ID)["status"] == "checked"


def test_savings_save_error_keeps_the_old_state(store, monkeypatch):
    make_product(IDEAS[BUDGET_ID], store)
    monkeypatch.setattr(product.excel, "add_savings_sheet", lambda path: (_ for _ in ()).throw(PermissionError()))
    with pytest.raises(PermissionError):
        add_savings_sheet(store)
    state = store.read_state(BUDGET_ID)
    assert state["status"] == "checked" and state["error"] == "PermissionError"
    make_product(IDEAS[BUDGET_ID], store)  # still the same file: not rebuilt


def test_failed_savings_save_leaves_the_file_whole(store, monkeypatch):
    make_product(IDEAS[BUDGET_ID], store)
    path = store.files_dir(BUDGET_ID) / excel.FILE_NAME
    before = path.read_bytes()

    def broken_replace(src, dst):
        raise PermissionError("open in Excel")

    monkeypatch.setattr(excel.os, "replace", broken_replace)
    with pytest.raises(PermissionError):
        excel.add_savings_sheet(path)
    assert path.read_bytes() == before
    assert not list(path.parent.glob("*.tmp"))


def test_savings_waits_for_a_running_make(store):
    import threading

    started, release = threading.Event(), threading.Event()

    def slow(idea, folder):
        started.set()
        release.wait(5)
        return [excel.build_budget(folder / excel.FILE_NAME)]

    original = product.PRODUCTS[BUDGET_ID]
    product.PRODUCTS[BUDGET_ID] = Product(slow, excel.check_workbook)
    try:
        t = threading.Thread(target=make_product, args=(IDEAS[BUDGET_ID], store))
        t.start()
        assert started.wait(5)
        done = threading.Event()
        threading.Thread(target=lambda: (add_savings_sheet(store), done.set()), daemon=True).start()
        assert not done.wait(0.3)  # blocked on the lock, not reading a half-built file
        release.set()
        t.join(5)
        assert done.wait(5)
    finally:
        product.PRODUCTS[BUDGET_ID] = original
    assert store.read_state(BUDGET_ID)["status"] == "checked"
    assert "Savings" in load_workbook(store.files_dir(BUDGET_ID) / excel.FILE_NAME).sheetnames


def test_placeholder_words_need_word_boundaries():
    assert not guide.PLACEHOLDER.search("Use a todolist app and read the Florentine notes")
    assert guide.PLACEHOLDER.search("TODO: write this")
