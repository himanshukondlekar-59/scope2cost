# Copyright 2026 Himanshu Kondlekar
# SPDX-License-Identifier: Apache-2.0
"""Excel export with live formulas, so a reviewer can trace and change every number."""
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from .pricing import CASES

HEAD, BAND = PatternFill("solid", fgColor="22313F"), PatternFill("solid", fgColor="E8EDF1")
LEVEL = {"error": "F8D7DA", "warning": "FFF3CD", "info": "E8EDF1"}
USD, QTY, PCT = '$#,##0.00', '#,##0.00', '0.0%'


def _safe(v):
    """Text that starts like a formula must stay text."""
    return "'" + v if isinstance(v, str) and v.startswith(("=", "+", "-", "@")) else v


def _sheet(wb, title, heads, widths, start=1):
    ws = wb.create_sheet(title)
    for i, (h, w) in enumerate(zip(heads, widths), 1):
        c = ws.cell(start, i, h)
        c.font, c.fill = Font(name="Arial", size=10, bold=True, color="FFFFFF"), HEAD
        c.alignment = Alignment(wrap_text=True, vertical="center")
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = ws.cell(start + 1, 1)
    return ws


def _put(ws, r, values, fmts=(), bold=False, fill=None):
    for i, v in enumerate(values, 1):
        c = ws.cell(r, i, v if isinstance(v, str) and v.startswith("=") and ws.title != "Flags" else _safe(v))
        c.font = Font(name="Arial", size=10, bold=bold, color="0000FF" if isinstance(v, (int, float)) else "000000")
        c.alignment = Alignment(wrap_text=True, vertical="top")
        if i - 1 < len(fmts) and fmts[i - 1]:
            c.number_format = fmts[i - 1]
        if fill:
            c.fill = fill


def write(path, pack, project, est, flags, status):
    info, wb = project["info"], Workbook()
    wb.remove(wb.active)
    su = _sheet(wb, "Summary", ["", "Low", "Expected", "High", "Note"], [40, 17, 17, 17, 70], start=5)

    ws = _sheet(wb, "Estimate", ["Division", "Section", "Item", "Description", "Status", "Basis", "Qty", "Unit",
                "Rate low", "Rate expected", "Rate high", "Low", "Expected", "High", "Sheet", "Rates behind it", "Note"],
                [13, 9, 16, 42, 13, 11, 12, 8, 12, 12, 12, 14, 14, 14, 11, 10, 50])
    order = {k: i for i, k in enumerate(pack["items"])}
    r, first = 1, 2
    for ln in sorted(est["lines"], key=lambda x: (order[x["item_id"]], x["_row"])):
        r += 1
        rates = [float(ln["rate"][c]) if ln["priced"] else None for c in CASES]
        ext = [f"=ROUND(G{r}*{col}{r},2)" if ln["priced"] else 0 for col in "IJK"]
        note = "; ".join(x for x in (ln["note"], f"Qty = {ln['formula']}" if ln["formula"] else "",
                                     "Override rate" if ln["rate_source"] == "override" else "") if x)
        _put(ws, r, [_safe(ln["division"]), _safe(ln["section"]), _safe(ln["item_id"]), _safe(ln["name"]), ln["status"], ln["basis"], ln["qty"], ln["unit"],
                     *rates, *ext, _safe(ln["sheet"]), ln["n"] or None, _safe(note)], [None] * 6 + [QTY, None] + [USD] * 6)
    last = r
    ws.auto_filter.ref = f"A1:Q{last}"

    su["A1"], su["A2"], su["A3"] = _safe(info["name"]), status, (
        f"{info['stage']} estimate, {info['location']}, {info['labor']} labor, {info['estimate_date']}")
    su["A1"].font = Font(name="Arial", size=14, bold=True)
    su["A2"].font = Font(name="Arial", size=11, bold=True, color="1E7B34" if status.startswith("APPROVED") else "B00020")
    su["A3"].font = Font(name="Arial", size=10)
    cols = {"B": "L", "C": "M", "D": "N"}
    fm = [None, USD, USD, USD]

    def total(label, state, note, row, bold=False):
        _put(su, row, [label, *[f"=SUMIFS(Estimate!{c}{first}:{c}{last},Estimate!E{first}:E{last},\"{state}\")" for c in cols.values()], note], fm, bold)

    r = 6
    total("Direct cost", "new", "New work only", r, True)
    prev = [r]
    for m in est["markups"]:
        r += 1
        _put(su, r, [_safe(m["name"]), *[f"=ROUND(SUM({c}{prev[0]}:{c}{r-1})*{m['pct']},2)" for c in cols], f"{m['pct']:.1%} of the running total"], fm)
    r += 1
    con = r
    _put(su, r, ["Construction cost", *[f"=SUM({c}6:{c}{r-1})" for c in cols], "Excludes contingency"], fm, True, BAND)
    r += 1
    _put(su, r, ["Contingency", *[f"=ROUND({c}{con}*{est['contingency_pct']},2)" for c in cols],
                 f"{est['contingency_pct']:.1%}. Always its own line, never inside unit rates."], fm)
    r += 1
    _put(su, r, ["Confirmed total", *[f"={c}{con}+{c}{con+1}" for c in cols], ""], fm, True, BAND)
    r += 1
    _put(su, r, [f"Total per SF ({info['area_basis']}, {est['area']:,.0f} SF)", *[f"={c}{r-1}/{est['area']}" for c in cols], ""], fm)
    r += 2
    total("Open scope, full direct cost", "unclear", "Before markups. Decide who is responsible.", r)
    if est["assumed"]:
        a_last = len(est["assumed"]) + 1
        r += 1
        _put(su, r, ["Usual scope not drawn, direct cost", *[f"=SUM('Assumed scope'!{c}2:{c}{a_last})" for c in "HIJ"],
                     "Before markups. Past projects nearly always had it. See Assumed scope."], fm)
    n = {k: sum(f["level"] == k for f in flags) for k in LEVEL}
    r += 2
    _put(su, r, [f"Flags: {n['error']} errors, {n['warning']} warnings, {n['info']} notes", "", "", "", "See the Flags tab"], bold=True)
    r += 1
    _put(su, r, ["Low and High add up every item at its 25th and 75th percentile. The real chance of all items landing low or high together is smaller, so treat them as outer bounds."])
    su.merge_cells(start_row=r, start_column=1, end_row=r, end_column=5)
    su.row_dimensions[r].height = 30

    if est["assumed"]:
        aw = _sheet(wb, "Assumed scope", ["Item", "Description", "Suggested qty", "Unit", "Rate low", "Rate expected", "Rate high", "Low", "Expected", "High", "Seen in", "How the quantity was set"],
                    [16, 42, 14, 8, 12, 13, 12, 14, 14, 14, 24, 50])
        for i, x in enumerate(est["assumed"], 2):
            _put(aw, i, [_safe(x["item_id"]), _safe(x["name"]), x["qty"], x["unit"], *[float(x["rate"][c]) for c in CASES],
                         *[f"=ROUND(C{i}*{c}{i},2)" for c in "EFG"], x["seen"], x["why"]], [None, None, QTY, None] + [USD] * 6)
    fl = _sheet(wb, "Flags", ["Level", "Item", "What to check"], [11, 24, 110])
    for i, f in enumerate(flags, 2):
        _put(fl, i, [f["level"], f["item_id"], f["message"]], fill=PatternFill("solid", fgColor=LEVEL[f["level"]]))
    ra = _sheet(wb, "Rates", ["Item", "Project", "Location", "Labor", "Date", "Source", "Original rate", "Unit", "Adjusted rate", "Used?"],
                [12, 26, 18, 14, 12, 10, 14, 8, 14, 44])
    i = 1
    for item in sorted(est["rates"]):
        for x in est["rates"][item]["rows"]:
            i += 1
            _put(ra, i, [_safe(item), _safe(x["project"]), _safe(x["location"]), _safe(x["labor"]), x["date"].isoformat(), _safe(x["source"]), x["unit_rate"], x["unit"], round(x["adjusted"], 2), "Yes"],
                 [None] * 6 + [USD, None, USD])
    for x in est["skipped"]:
        i += 1
        _put(ra, i, [_safe(x["item_id"]), _safe(x["project"]), _safe(x["location"]), _safe(x["labor"]), x["date"].isoformat(), _safe(x["source"]), x["unit_rate"], x["unit"], None, "No: " + x["reason"]],
             [None] * 6 + [USD])
    a = _sheet(wb, "Assumptions", ["Setting", "Value"], [44, 60])
    cfg = pack["config"]
    rows = [("Program", cfg["program"]), ("Area basis", info["area_basis"]), ("Annual escalation", cfg["annual_escalation"]),
            (f"Location index: {info['location']}", cfg["location_index"][info["location"]]),
            (f"Labor index: {info['labor']}", cfg["labor_index"][info["labor"]])] + sorted(est["variables"].items())
    for i, (k, v) in enumerate(rows, 2):
        _put(a, i, [_safe(k), _safe(v)])
    for s in wb:
        s.sheet_view.showGridLines = False
        s.page_setup.orientation, s.page_setup.fitToHeight = "landscape", 0
        s.sheet_properties.pageSetUpPr.fitToPage = True
    wb.save(path)
