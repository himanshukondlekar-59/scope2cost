# Copyright 2026 Himanshu Kondlekar
# SPDX-License-Identifier: Apache-2.0
"""Estimate deliverables: a PDF and a matching Excel file, by division and section.

Rate history and settings stay in the program pack. Neither file prints them.
"""
from . import CREDIT
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from .expected import show
from .pricing import CASES, money

STATUS = {"not_required": "Not required", "existing": "Existing to remain", "landlord": "By landlord", "owner_vendor": "By owner / vendor", "unclear": "To be confirmed"}


def model(pack, project, est):
    """One structure that both files are written from, so they cannot disagree."""
    names = {d["code"]: d["name"] for d in pack["config"].get("divisions", [])}
    order, sections = list(names), {}
    for it in pack["items"].values():
        if it["division"] not in order:
            order.append(it["division"])
        sections.setdefault((it["division"], it["section"]), it.get("section_name") or "")
    lines = {}
    rank = {k: i for i, k in enumerate(pack["items"])}
    for ln in sorted(est["lines"], key=lambda x: (rank[x["item_id"]], x["_row"])):
        it = pack["items"][ln["item_id"]]
        text = ln["name"] + (f" ({ln['area']})" if ln["area"] else "") + ({"allowance": ", allowance", "assumed": ", assumed quantity"}.get(ln["basis"], "") if ln["status"] == "new" and "allowance" not in ln["name"].lower() else "")
        live = ln["priced"] and ln["share"] > 0
        kind = "confirmed" if ln["status"] == "new" else "open"
        if live and kind == "open":
            text += f", likely share {ln['share']:.0%}"
        tag = "" if live else STATUS.get(ln["status"], "Not priced: see open items")
        lines.setdefault((it["division"], it["section"]), []).append(
            {"code": it.get("mapped_code", ""), "text": text, "qty": ln["qty"], "unit": ln["unit"], "tag": tag,
             "kind": kind, "share": ln["share"], "rate": ln["rate"]["expected"] if live else None, "ext": ln["carried"]["expected"] if live else Decimal(0)})
    for x in est["assumed"]:
        it = pack["items"][x["item_id"]]
        lines.setdefault((it["division"], it["section"]), []).append(
            {"code": it.get("mapped_code", ""), "text": x["name"] + ", usual scope not drawn", "qty": x["qty"], "unit": x["unit"], "tag": "" if x["priced"] else "No rate on file",
             "kind": "usual", "share": Decimal(1), "rate": x["rate"]["expected"] if x["priced"] else None, "ext": x["ext"]["expected"]})
    out = []
    for d in order:
        secs = [{"code": s, "name": n, "lines": lines.get((d, s), []), "total": sum((x["ext"] for x in lines.get((d, s), [])), Decimal(0))}
                for (dd, s), n in sections.items() if dd == d]
        by = {k: sum((x["ext"] for s in secs for x in s["lines"] if x["kind"] == k), Decimal(0)) for k in ("confirmed", "usual", "open")}
        out.append({"code": d if d in names else "", "name": names.get(d, d), "sections": secs, "by": by, "total": sum(by.values(), Decimal(0))})
    return out


def notes(pack, project, est, flags):
    info = project["info"]
    n = sum(1 for x in est["lines"] if x["status"] == "new" and x["basis"] in ("allowance", "assumed"))
    basis = [f"Stage: {info['stage']}. Costs are priced to {info['estimate_date']:%B} {info['estimate_date'].day}, {info['estimate_date'].year}.",
             f"Cost per SF uses {info['area_basis']} area, {est['area']:,.0f} SF.",
             f"{n} priced line(s) are allowances or assumed quantities, not measured from drawings. They are marked in the detail."]
    basis.append(f"Contingency of {est['contingency_pct']:.1%} is shown on its own line." if est["contingency_pct"] else "No contingency is included.")
    pc = est["planning_cases"]
    basis.append("The planning total adds three parts: confirmed scope, usual scope that is not drawn, and a likely share of scope that is still open.")
    if est["unresolved"]["expected"]:
        basis.append(f"Open scope moves the planning total from ${pc['none']:,.0f} if none is needed to ${pc['all']:,.0f} if all of it is.")
    un = est["unused"]
    if un["saving"]:
        basis.append(f"The whole floor is priced. {un['area']:,.0f} SF is marked to stay as is. Leaving it alone could save about ${un['saving']:,.0f} with markups, on: {', '.join(x[0].lower() + x[1:] if x[1:2].islower() else x for x in un['items'])}.")
    basis.append("Low and high add every line's low or high price together, so treat them as outer bounds.")
    # suggested and unconfirmed items have their own tables
    usual = {x["item_id"] for x in est["assumed"]} | {x["item_id"] for x in est["lines"] if x["status"] == "unclear" and x["priced"]}
    kept = [f for f in flags if f["level"] in ("error", "warning") and f["item_id"] not in usual]
    open_items = [f["message"].split(": ", 1)[1] if f["message"].startswith("Row ") else f["message"] for f in kept]
    ids = [f["item_id"] for f in kept]
    named = [((pack["items"][i]["name"] if i in pack["items"] else "Project"), m[0].upper() + m[1:]) for i, m in zip(ids, open_items)]
    return basis, list(dict.fromkeys(named))


def excluded(pack, project):
    """Program exclusions first, then the ones that apply only to this project."""
    return [*pack["config"].get("exclusions", []), *project["info"].get("exclusions", [])]


def _label(d):
    return f"{d['code']}  {d['name']}".strip()


# ---------------------------------------------------------------- PDF
def write_pdf(path, pack, project, est, flags, status):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import landscape, letter
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import BaseDocTemplate, Frame, NextPageTemplate, PageBreak, PageTemplate, Paragraph, Spacer, Table, TableStyle
    from xml.sax.saxutils import escape

    info, cfg = project["info"], pack["config"].get("report", {})
    main = colors.HexColor("#" + cfg.get("color", "1F5C57"))
    pale, rule, ink, soft = colors.HexColor("#EEF2F1"), colors.HexColor("#C9D3D1"), colors.HexColor("#1E2624"), colors.HexColor("#5C6865")
    W, H = landscape(letter)
    st = lambda n, **k: ParagraphStyle(n, **{"fontName": "Helvetica", "fontSize": 9, "leading": 11.5, "textColor": ink, **k})
    body, small, bold = st("b"), st("s", textColor=soft, fontSize=8, leading=10), st("bd", fontName="Helvetica-Bold")
    lead = st("ld", fontName="Helvetica-Bold", spaceAfter=4, keepWithNext=1)
    h1, sec, tag = st("h1", fontName="Helvetica-Bold", fontSize=15, leading=19, textColor=main, spaceAfter=6), st("sec", fontName="Helvetica-Bold", fontSize=9), st("t", fontName="Helvetica-Oblique", textColor=soft, alignment=2)
    P = lambda t, s=body: Paragraph(escape(str(t)), s)
    usd = lambda v, c=0: f"${Decimal(str(v)).quantize(Decimal(1).scaleb(-c), rounding=ROUND_HALF_UP):,}"
    approved = status.startswith("APPROVED")

    def cover(c, d):
        c.saveState()
        c.setFillColor(main)
        c.rect(0, 0, 212, H, stroke=0, fill=1)
        c.setFillColor(colors.white)
        c.setFont("Helvetica", 11)
        c.drawString(36, H - 54, "Construction")
        c.drawString(36, H - 69, "cost estimate")
        c.setFont("Helvetica", 9)
        c.drawString(36, 54, cfg.get("prepared_by", "")[:34])
        c.drawString(36, 40, str(info["estimate_date"]))
        c.setFillColor(soft)
        c.setFont("Helvetica", 7.5)
        c.drawRightString(W - 40, 24, CREDIT)
        c.restoreState()

    def page(c, d):
        c.saveState()
        c.setFont("Helvetica-Bold", 9)
        c.setFillColor(ink)
        c.drawString(40, H - 30, info["name"])
        c.setFont("Helvetica", 9)
        c.setFillColor(soft)
        c.drawRightString(W - 40, H - 30, f"{info['stage']} estimate   |   {est['area']:,.0f} SF   |   {info['estimate_date']}")
        c.setStrokeColor(rule)
        c.line(40, H - 37, W - 40, H - 37)
        c.setFillColor(soft if approved else colors.HexColor("#A3341F"))
        c.drawString(40, 24, status)
        c.setFillColor(soft)
        c.drawRightString(W - 40, 24, f"Page {d.page}")
        c.setFont("Helvetica", 7.5)
        c.drawCentredString(W / 2, 24, CREDIT)
        c.restoreState()

    doc = BaseDocTemplate(str(path), pagesize=(W, H), title=f"{info['name']} cost estimate", author=cfg.get("prepared_by", ""), subject=info["stage"], creator=CREDIT)
    doc.addPageTemplates([PageTemplate("cover", [Frame(250, 60, W - 290, H - 110, id="c")], onPage=cover),
                          PageTemplate("page", [Frame(40, 40, W - 80, H - 86, id="p", leftPadding=0, rightPadding=0)], onPage=page)])
    tot, area, pt, pc = est["planning"], Decimal(str(est["area"])), est["parts_total"], est["planning_cases"]
    divs = model(pack, project, est)
    big = st("big", fontName="Helvetica-Bold", fontSize=30, leading=36, textColor=main)
    S = [Spacer(1, 30), P(info["name"], st("nm", fontName="Helvetica-Bold", fontSize=24, leading=29)), Spacer(1, 4), P(f"{info['stage']} estimate, {info['location']}", st("ln", fontSize=12, leading=16, textColor=soft)),
         Spacer(1, 34), P("Planning total", small), P(usd(tot["expected"]), big), P(f"{usd(tot['expected'] / area, 2)} per SF of {info['area_basis']} area", body),
         Spacer(1, 16), Table([[P("Low prices", small), P("High prices", small)], [P(usd(tot["low"]), bold), P(usd(tot["high"]), bold)]], colWidths=[110, 110], hAlign="LEFT", style=[("LEFTPADDING", (0, 0), (-1, -1), 0), ("TOPPADDING", (0, 0), (-1, -1), 1), ("BOTTOMPADDING", (0, 0), (-1, -1), 1)]),
         Spacer(1, 18), Table([[P("Confirmed scope"), P(usd(pt["confirmed"]["expected"]), st("cr", alignment=2))], [P("Usual scope not drawn"), P(usd(pt["usual"]["expected"]), st("cr", alignment=2))], [P("Likely share of open scope"), P(usd(pt["open"]["expected"]), st("cr", alignment=2))],
                               [P("If no open scope is needed", small), P(usd(pc["none"]), st("cs", alignment=2, fontSize=8, textColor=soft))], [P("If all open scope is needed", small), P(usd(pc["all"]), st("cs", alignment=2, fontSize=8, textColor=soft))],
                               *([[P(f"Possible saving, {est['unused']['area']:,.0f} SF unused area", small), P("-" + usd(est["unused"]["saving"]), st("cs", alignment=2, fontSize=8, textColor=soft))]] if est["unused"]["saving"] else [])],
                              colWidths=[190, 90], hAlign="LEFT", style=[("LEFTPADDING", (0, 0), (-1, -1), 0), ("LINEBELOW", (0, 0), (-1, -1), .4, rule), ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]),
         Spacer(1, 22), P(status, st("stt", fontName="Helvetica-Bold", fontSize=11, textColor=colors.HexColor("#1E7B34" if approved else "#A3341F"))),
         NextPageTemplate("page"), PageBreak()]

    num = st("n", alignment=2)
    numb = st("nb", alignment=2, fontName="Helvetica-Bold")
    head = st("hd", fontName="Helvetica-Bold", textColor=colors.white)
    headr = st("hdr", fontName="Helvetica-Bold", textColor=colors.white, alignment=2)
    # breakdown
    S.append(P("Cost by division", h1))
    keys = ("confirmed", "usual", "open")
    rows = [[P("Division", head), P("Confirmed", headr), P("Usual scope", headr), P("Likely open", headr), P("Planning total", headr), P("$ / SF", headr)]]
    dash = lambda v: usd(v) if v else "-"

    def add(t, vals, b=False):
        s_ = numb if b else num
        rows.append([P(t, bold if b else body), *[P(dash(v), s_) for v in vals], P(dash(sum(vals)), numb), P(usd(sum(vals) / area, 2) if sum(vals) else "-", s_)])

    for d in divs:
        add(_label(d), [d["by"][k] for k in keys])
    marks, run = [len(rows)], [est["parts"][k]["expected"] for k in keys]
    direct = sum(run)
    add("Direct cost", run, True)
    for m in est["markups"]:
        amt = [money(v * Decimal(str(m["pct"]))) for v in run]
        run = [x + y for x, y in zip(run, amt)]
        add(f"{m['name']} ({m['pct']:.1%})", amt)
    if est["contingency_pct"]:
        add(f"Contingency ({est['contingency_pct']:.1%})", [money(v * Decimal(str(est["contingency_pct"]))) for v in run])
    marks.append(len(rows))
    add("Total", [pt[k]["expected"] for k in keys], True)
    base = [("BACKGROUND", (0, 0), (-1, 0), main), ("LINEBELOW", (0, 1), (-1, -1), .4, rule), ("VALIGN", (0, 0), (-1, -1), "TOP"), ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5)]
    S += [Table(rows, colWidths=[262, 90, 90, 90, 100, 80], repeatRows=1, style=base + [("BACKGROUND", (0, i), (-1, i), pale) for i in marks]), PageBreak()]

    # detail
    S.append(P("Cost detail", h1))
    rows, style = [[P("Section", head), P("Description", head), P("Qty", headr), P("Unit", head), P("Unit rate", headr), P("Amount", headr)]], list(base)
    for d in divs:
        i = len(rows)
        rows.append([P(_label(d), st("dv", fontName="Helvetica-Bold", fontSize=10.5, textColor=main)), "", "", "", "", P(usd(d["total"]) if d["total"] else "-", st("dt", alignment=2, fontName="Helvetica-Bold", fontSize=10.5, textColor=main))])
        style += [("SPAN", (0, i), (4, i)), ("BACKGROUND", (0, i), (-1, i), pale), ("TOPPADDING", (0, i), (-1, i), 5), ("NOSPLIT", (0, i), (-1, i + 1))]
        if not d["sections"]:
            rows.append(["", P("No work identified", st("nw", fontName="Helvetica-Oblique", textColor=soft)), "", "", "", ""])
        for s in d["sections"]:
            j = len(rows)
            rows.append([P(s["code"], sec), P(s["name"] or s["code"], sec), "", "", "", P(usd(s["total"]) if s["total"] else "-", numb)])
            style.append(("NOSPLIT", (0, j), (-1, j + 1)))
            if not s["lines"]:
                rows.append(["", P("No work identified", st("nw", fontName="Helvetica-Oblique", textColor=soft)), "", "", "", ""])
            for x in s["lines"]:
                if x["tag"]:
                    k = len(rows)
                    rows.append([P(x["code"], small), P(x["text"]), P(x["tag"], tag), "", "", P("-", num)])
                    style.append(("SPAN", (2, k), (4, k)))
                else:
                    q = f"{x['qty']:,.0f}" if x["qty"] >= 1000 else f"{x['qty']:,.2f}".rstrip("0").rstrip(".")
                    rows.append([P(x["code"], small), P(x["text"]), P(q, num), P(x["unit"]), P(usd(x["rate"], 2), num), P(usd(x["ext"]), num)])
    i = len(rows)
    rows.append([P("Direct cost", bold), "", "", "", "", P(usd(direct), numb)])
    style += [("SPAN", (0, i), (4, i)), ("LINEABOVE", (0, i), (-1, i), 1, main), ("NOSPLIT", (0, max(1, i - 4)), (-1, i))]
    S += [Table(rows, colWidths=[62, 326, 76, 58, 90, 100], repeatRows=1, style=TableStyle(style)), PageBreak()]

    # clarifications
    basis, todo = notes(pack, project, est, flags)
    dot = st("dot", leftIndent=11, bulletIndent=0, spaceAfter=3)
    B = lambda t: Paragraph(escape(t), dot, bulletText="\u2022")
    S += [P("Basis and exclusions", h1), P("Basis of this estimate", lead), *map(B, basis), Spacer(1, 8)]
    out = excluded(pack, project)
    if out:
        S += [P("Not included", lead), *map(B, out), Spacer(1, 8)]
    pending = [x for x in est["lines"] if x["status"] == "unclear" and x["priced"]]
    if pending:
        S += [P("Open scope to be confirmed", lead)]
        rows = [[P("Item", head), P("Qty", headr), P("Unit", head), P("Full cost", headr), P("Carried", headr), P("Why it is open", head)]]
        rows += [[P(x["name"]), P(show(x["qty"]), num), P(x["unit"]), P(usd(x["ext"]["expected"]), num), P(f"{x['share']:.0%}", num), P(x["note"] or "Responsibility not confirmed")] for x in pending]
        S += [Table(rows, colWidths=[196, 60, 52, 76, 54, 274], repeatRows=1, style=base), Spacer(1, 10)]
    if est["assumed"]:
        S += [P("Usual scope not drawn on these documents", lead)]
        rows = [[P("Item", head), P("Suggested qty", headr), P("Unit", head), P("Direct cost", headr), P("Seen in", head)]]
        rows += [[P(x["name"]), P(show(x['qty']), num), P(x["unit"]), P(usd(x["ext"]["expected"]) if x["priced"] else "No rate", num), P(x["seen"])] for x in est["assumed"]]
        S += [Table(rows, colWidths=[322, 90, 52, 100, 148], repeatRows=1, style=base), Spacer(1, 10)]
    if todo:
        S += [P("Open items to resolve", lead), Table([[P("Item", head), P("What to check", head)]] + [[P(a), P(b)] for a, b in todo], colWidths=[200, 512], repeatRows=1, style=base)]
    doc.build(S)


# ---------------------------------------------------------------- Excel
def write_xlsx(path, pack, project, est, flags, status, takeoffs=()):
    from openpyxl import Workbook
    from openpyxl.drawing.image import Image
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from .export import _safe

    info, cfg = project["info"], pack["config"].get("report", {})
    main = cfg.get("color", "1F5C57")
    fill, pale, line = PatternFill("solid", fgColor=main), PatternFill("solid", fgColor="EEF2F1"), Border(bottom=Side("thin", color="C9D3D1"))
    USD, USD2, QTY = '$#,##0;($#,##0);"-"', "$#,##0.00", "#,##0.00"
    wb = Workbook()
    wb.properties.creator, wb.properties.description = cfg.get("prepared_by", "") or "scope2cost", CREDIT
    wb.remove(wb.active)
    F = lambda **k: Font(name="Arial", **{"size": 10, **k})

    def tab(title, widths, heading):
        ws = wb.create_sheet(title)
        ws.sheet_view.showGridLines = False
        for i, w in enumerate(widths):
            ws.column_dimensions["ABCDEFGHIJ"[i]].width = w
        ws["A1"], ws["A2"] = _safe(info["name"]), heading
        ws["A3"] = f"{status}   |   {est['area']:,.0f} SF {info['area_basis']}   |   {info['estimate_date']}"
        ws["A1"].font, ws["A2"].font, ws["A3"].font = F(size=14, bold=True, color=main), F(size=11), F(size=9, color="5C6865")
        ws.page_setup.orientation, ws.page_setup.fitToHeight = "landscape", 0
        ws.sheet_properties.pageSetUpPr.fitToPage = True
        return ws

    def put(ws, r, vals, fmts=(), bold=False, bg=None, italic=False, color=None):
        for i, v in enumerate(vals, 1):
            c = ws.cell(r, i, v)
            c.font = F(bold=bold, italic=italic, color="FFFFFF" if bg is fill else color or ("0000FF" if isinstance(v, (int, float)) and not bold else "000000"))
            c.alignment = Alignment(wrap_text=True, vertical="top", horizontal="right" if i - 1 < len(fmts) and fmts[i - 1] else "left", indent=0 if i == 1 or (i - 1 < len(fmts) and fmts[i - 1]) else 1)
            c.border = line
            if i - 1 < len(fmts) and fmts[i - 1]:
                c.number_format = fmts[i - 1]
            if bg:
                c.fill = bg

    KIND = {"confirmed": "Confirmed", "usual": "Usual scope, not drawn", "open": "Open, likely share"}
    su = tab("Summary", [46, 17, 17, 17, 18, 12, 46], f"{info['stage']} estimate, {info['location']}")
    de = tab("Detail", [12, 58, 13, 10, 14, 9, 17, 26], "Cost detail by division and section")
    # detail first, so the summary can point at it
    f6 = (None, None, QTY, None, USD2, "0%", USD)
    put(de, 5, ["Section", "Description", "Qty", "Unit", "Unit rate", "Share", "Amount", "Basis"], (None, None, "@", None, "@", "@", "@"), True, fill)
    de.freeze_panes, r, where = "A6", 5, []
    for d in model(pack, project, est):
        r += 1
        top, secrows = r, []
        for s in d["sections"]:
            r += 1
            sr = r
            for x in s["lines"]:
                r += 1
                if x["tag"]:
                    put(de, r, [_safe(x["code"]), _safe(x["text"]), None, None, None, None, 0, x["tag"]], f6)
                else:
                    put(de, r, [_safe(x["code"]), _safe(x["text"]), x["qty"], x["unit"], float(x["rate"]), float(x["share"]), f"=ROUND(ROUND(C{r}*E{r},2)*F{r},2)", KIND[x["kind"]]], f6)
            if not s["lines"]:
                r += 1
                put(de, r, [None, "No work identified", None, None, None, None, 0, None], f6, italic=True, color="5C6865")
            put(de, sr, [_safe(s["code"]), _safe(s["name"] or s["code"]), None, None, None, None, f"=SUM(G{sr + 1}:G{r})", None], f6, True)
            secrows.append(sr)
        if not d["sections"]:
            r += 1
            put(de, r, [None, "No work identified", None, None, None, None, 0, None], f6, italic=True, color="5C6865")
        put(de, top, [_safe(d["code"]), _safe(d["name"]), None, None, None, None, "=" + "+".join(f"G{x}" for x in secrows) if secrows else 0, None], f6, True, pale, color=main)
        where.append((d, top, r))
    r += 1
    put(de, r, [None, "Direct cost", None, None, None, None, "=" + "+".join(f"G{t}" for _, t, _ in where), None], f6, True, pale)

    a, cols = est["area"], (("B", "confirmed"), ("C", "usual"), ("D", "open"))
    put(su, 5, ["Division", "Confirmed", "Usual scope", "Likely open", "Planning total", "$ / SF", "Note"], (None, "@", "@", "@", "@", "@"), True, fill)
    fs, r = (None, USD, USD, USD, USD, '$#,##0.00;($#,##0.00);"-"'), 5

    def srow(label, cells, note=None, bold=False, bg=None):
        put(su, r, [_safe(label), *cells, f"=SUM(B{r}:D{r})", f"=E{r}/{a}", note], fs, bold, bg)

    for d, t, end in where:
        r += 1
        srow(_label(d), [f'=SUMIFS(Detail!G{t}:G{end},Detail!H{t}:H{end},"{KIND[k]}")' for _, k in cols])
    r += 1
    first = r
    srow("Direct cost", [f"=SUM({c}6:{c}{r - 1})" for c, _ in cols], None, True, pale)
    for m in est["markups"]:
        r += 1
        srow(m["name"], [f"=ROUND(SUM({c}{first}:{c}{r - 1})*{m['pct']},2)" for c, _ in cols], f"{m['pct']:.1%} of the running total")
    if est["contingency_pct"]:
        r += 1
        srow("Contingency", [f"=ROUND(SUM({c}{first}:{c}{r - 1})*{est['contingency_pct']},2)" for c, _ in cols], f"{est['contingency_pct']:.1%}")
    r += 1
    srow("Total", [f"=SUM({c}{first}:{c}{r - 1})" for c, _ in cols], None if est["contingency_pct"] else "No contingency included", True, pale)
    t = r
    r += 1
    P0 = est["planning"]["expected"]
    extra = [("Planning total at low prices", f"=ROUND(E{t}*{float(est['planning']['low'] / P0)!r},2)", "Outer bound"), ("Planning total at high prices", f"=ROUND(E{t}*{float(est['planning']['high'] / P0)!r},2)", "Outer bound"),
             ("If no open scope is needed", f"=B{t}+C{t}", None), ("If all open scope is needed", f"=B{t}+C{t}+{float(est['planning_cases']['all'] - est['planning_cases']['none'])}", "See Open items")] if P0 else []
    if est["unused"]["saving"]:
        extra.append(("Possible saving if the unused area is left alone", -float(est["unused"]["saving"]), f"{est['unused']['area']:,.0f} SF. Already priced in the total above"))
    for label, v, note in extra:
        r += 1
        put(su, r, [label, None, None, None, v, f"=E{r}/{a}", note], fs)

    tk = tab("Takeoff", [44, 13, 8, 12, 12, 12, 24, 60], "Quantities and where they came from")
    put(tk, 5, ["Item", "Qty", "Unit", "How", "Sheet", "Confidence", "Location", "Note"], (None, "@"), True, fill)
    tk.freeze_panes, r = "A6", 5
    for ln in est["lines"]:
        r += 1
        put(tk, r, [_safe(ln["name"]), ln["qty"], ln["unit"], ln["basis"].capitalize(), _safe(ln["sheet"]), ln["confidence"].capitalize(), _safe(ln["area"]), _safe(ln["note"])], (None, QTY))
    for t_ in takeoffs:
        im = Image(str(t_["image"]))
        k = 1050 / im.width
        im.width, im.height = 1050, int(im.height * k)
        tk.add_image(im, f"A{r + 3}")
        r += 5 + int(im.height / 19)
    basis, todo = notes(pack, project, est, flags)
    op = tab("Open items", [40, 110], "Basis, exclusions and open items")
    r = 5
    for title, rows in (("Basis", [("", b) for b in basis]), ("Not included", [("", b) for b in excluded(pack, project)]), ("Open scope to be confirmed", [(x["name"], f"{show(x['qty'])} {x['unit']}, ${x['ext']['expected']:,.0f} full direct cost, {x['share']:.0%} carried. {x['note']}") for x in est["lines"] if x["status"] == "unclear" and x["priced"]]),
                        ("Usual scope not drawn", [(x["name"], f"{show(x['qty'])} {x['unit']}, ${x['ext']['expected']:,.0f} direct cost. In {x['seen']}.") for x in est["assumed"]]), ("Open items to resolve", todo)):
        if rows:
            put(op, r, [title, None], bold=True, bg=fill)
            for x, y in rows:
                r += 1
                put(op, r, [_safe(x), _safe(y)])
            r += 2
    for ws in wb:
        ws.oddFooter.left.text, ws.oddFooter.left.size = CREDIT, 8
        ws.oddFooter.right.text, ws.oddFooter.right.size = "Page &P of &N", 8
    wb.save(path)


# ---------------------------------------------------------------- takeoff sheet
def write_takeoff(path, title, sheet_name, when, result, image, color="1F5C57"):
    """One page per measured sheet: the marked-up drawing beside its legend."""
    from reportlab.lib import colors
    from reportlab.pdfgen import canvas
    from reportlab.lib.utils import ImageReader
    from .takeoff import COLORS

    W, H = 1224, 792
    c = canvas.Canvas(str(path), pagesize=(W, H))
    c.setTitle(f"{title} takeoff")
    c.setCreator(CREDIT)
    c.setFillColor(colors.HexColor("#" + color))
    c.rect(0, H - 44, W, 44, stroke=0, fill=1)
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 15)
    c.drawString(24, H - 28, f"{title}: quantity takeoff"[:90])
    c.setFont("Helvetica", 10)
    c.drawRightString(W - 24, H - 28, f"Sheet {sheet_name or '(not named)'}   |   {when}")
    img = ImageReader(str(image))
    iw, ih = img.getSize()
    bw, bh = W - 24 - 262, H - 44 - 40
    k = min(bw / iw, bh / ih)
    c.drawImage(img, 24, 20 + (bh - ih * k), iw * k, ih * k)
    c.setStrokeColor(colors.HexColor("#C9D3D1"))
    c.rect(24, 20 + (bh - ih * k), iw * k, ih * k)
    x, y = W - 226, H - 76
    c.setFillColor(colors.HexColor("#1E2624"))
    c.setFont("Helvetica-Bold", 12)
    c.drawString(x, y, "Legend")
    for i, r in enumerate(result["results"]):
        y -= 40
        c.setFillColor(colors.Color(*[v / 255 for v in COLORS[i % len(COLORS)]]))
        c.rect(x, y - 3, 14, 14, stroke=0, fill=1)
        c.setFillColor(colors.HexColor("#1E2624"))
        c.setFont("Helvetica", 10)
        c.drawString(x + 22, y, r["name"][:36])
        c.setFont("Helvetica-Bold", 11)
        q = f"{r['qty']:,.0f}" if r["unit"] == "ea" else f"{r['qty']:,.1f}"
        c.drawString(x + 22, y - 14, f"{q} {r['unit']}")
        c.setFont("Helvetica", 9)
        c.setFillColor(colors.HexColor("#5C6865"))
        c.drawRightString(W - 24, y - 14, f"{r['confidence']} confidence")
    s = result["scale"]
    y -= 48
    c.setFont("Helvetica", 9)
    known = s.get("known_lengths")
    c.drawString(x, y, f"Scale {s['state']}: " + (f"{known} known length(s)" if known else f"{s['dimensions_matched']} of {s['dimensions_tried']}"))
    c.drawString(x, y - 12, f"agree ({s['source']})"[:44] if known else "printed dimensions agree")
    c.setFont("Helvetica", 7.5)
    c.drawRightString(W - 24, 8, CREDIT)
    c.save()
