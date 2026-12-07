"""The Excel builder: a monthly budget planner with an optional Savings sheet.

Formulas stay simple on purpose (SUM, IF, + - * / and plain cell refs) so `check_workbook` can read every
reference and the tests can evaluate them. `fullCalcOnLoad` makes Excel work out the values when it opens.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.chart import BarChart, Reference
from openpyxl.utils import column_index_from_string

from .checks import Check

BUDGET_SHEET = "Budget"
SAVINGS_SHEET = "Savings"
FILE_NAME = "monthly-budget-planner.xlsx"
INCOME = ("Salary", "Side income", "Benefits", "Gifts", "Interest", "Other income")
EXPENSES = (
    "Rent or mortgage", "Groceries", "Transport", "Utilities", "Phone and internet", "Insurance",
    "Eating out", "Entertainment", "Health", "Subscriptions", "Savings transfer", "Other",
)
MONEY = "#,##0.00"
ALLOWED_FUNCTIONS = {"SUM", "IF"}

_REF = re.compile(
    r"(?:(?:'([^']+)'|([A-Za-z_][\w.]*))!)?\$?([A-Z]{1,3})\$?(\d+)(?::\$?([A-Z]{1,3})\$?(\d+))?"
)
_FUNCTION = re.compile(r"([A-Za-z_][\w.]*)\(")


def _add_chart(ws) -> None:
    last = 3 + len(EXPENSES)
    chart = BarChart()
    chart.type = "bar"
    chart.title = "Spending by category"
    chart.add_data(Reference(ws, min_col=5, min_row=3, max_row=last), titles_from_data=True)
    chart.set_categories(Reference(ws, min_col=4, min_row=4, max_row=last))
    chart.legend = None
    chart.height, chart.width = 9, 16
    ws.add_chart(chart, "G3")


def _add_savings(wb) -> None:
    ws = wb.create_sheet(SAVINGS_SHEET)
    ws["A1"] = "Savings goal"
    ws["A3"], ws["A4"], ws["A5"] = "Goal", "Saved so far", "% reached"
    for cell in ("B3", "B4"):
        ws[cell].number_format = MONEY
    ws["B5"] = "=IF(B3=0,0,B4/B3)"
    ws["B5"].number_format = "0%"
    ws.column_dimensions["A"].width = 18
    ws.column_dimensions["B"].width = 14


def build_budget(path: Path, savings: bool = False) -> Path:
    """Write the budget planner workbook to `path`."""
    wb = Workbook()
    ws = wb.active
    ws.title = BUDGET_SHEET
    ws["A1"] = "Monthly budget planner"
    ws["A2"] = "Type your amounts in the Amount columns. Totals, balance and chart update by themselves."
    ws["A3"], ws["B3"], ws["D3"], ws["E3"] = "Income", "Amount", "Expense", "Amount"
    in_last = 3 + len(INCOME)
    ex_last = 3 + len(EXPENSES)
    for i, name in enumerate(INCOME):
        ws.cell(row=4 + i, column=1, value=name)
        ws.cell(row=4 + i, column=2).number_format = MONEY
    for i, name in enumerate(EXPENSES):
        ws.cell(row=4 + i, column=4, value=name)
        ws.cell(row=4 + i, column=5).number_format = MONEY
    ws.cell(row=in_last + 1, column=1, value="Total income")
    ws.cell(row=in_last + 1, column=2, value=f"=SUM(B4:B{in_last})").number_format = MONEY
    ws.cell(row=ex_last + 1, column=4, value="Total expenses")
    ws.cell(row=ex_last + 1, column=5, value=f"=SUM(E4:E{ex_last})").number_format = MONEY
    ws.cell(row=in_last + 3, column=1, value="Balance")
    ws.cell(row=in_last + 3, column=2, value=f"=B{in_last + 1}-E{ex_last + 1}").number_format = MONEY
    for col, width in (("A", 20), ("B", 14), ("C", 3), ("D", 22), ("E", 14)):
        ws.column_dimensions[col].width = width
    _add_chart(ws)
    if savings:
        _add_savings(wb)
    wb.calculation.fullCalcOnLoad = True
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return path


def add_savings_sheet(path: Path) -> None:
    """Add the Savings sheet to an existing planner (nothing changes if it is already there)."""
    wb = load_workbook(path)
    if SAVINGS_SHEET not in wb.sheetnames:
        _add_savings(wb)
    if BUDGET_SHEET in wb.sheetnames and not wb[BUDGET_SHEET]._charts:  # a chart lost on load: put it back
        _add_chart(wb[BUDGET_SHEET])
    wb.calculation.fullCalcOnLoad = True
    tmp = path.with_name(path.name + ".tmp")
    try:
        wb.save(tmp)
        os.replace(tmp, path)  # the planner is never left half written
    finally:
        tmp.unlink(missing_ok=True)


def formula_problems(wb) -> list[str]:
    """Formula cells whose references leave an existing sheet's used range, or that use an unexpected function."""
    problems: list[str] = []
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for cell in row:
                value = cell.value
                if not (isinstance(value, str) and value.startswith("=")):
                    continue
                where = f"{ws.title}!{cell.coordinate}"
                for fn in _FUNCTION.findall(value):
                    if fn.upper() not in ALLOWED_FUNCTIONS:
                        problems.append(f"{where} uses {fn}")
                for quoted, plain, c1, r1, c2, r2 in _REF.findall(value):
                    name = quoted or plain or ws.title
                    if name not in wb.sheetnames:
                        problems.append(f"{where} points at a missing sheet {name}")
                        continue
                    target = wb[name]
                    for col, row_no in ((c1, r1), (c2, r2)):
                        if col and (column_index_from_string(col) > target.max_column or int(row_no) > target.max_row):
                            problems.append(f"{where} points at {col}{row_no}, which is not in {name}")
    return problems


def check_workbook(folder: Path) -> list[Check]:
    """Open the planner in `folder`, then check its formulas and chart."""
    try:
        wb = load_workbook(folder / FILE_NAME)
    except Exception as exc:  # missing, damaged or not Excel: report it, never crash the job
        return [Check("opens", False, type(exc).__name__)]
    formulas = sum(
        1 for ws in wb.worksheets for row in ws.iter_rows() for c in row
        if isinstance(c.value, str) and c.value.startswith("=")
    )
    problems = formula_problems(wb)
    charts = sum(len(ws._charts) for ws in wb.worksheets)
    return [
        Check("opens", True),
        Check("has_formulas", formulas > 0, f"{formulas} formulas"),
        Check("formula_references", not problems, "; ".join(problems[:3])),
        Check("has_chart", charts > 0, f"{charts} charts"),
    ]
