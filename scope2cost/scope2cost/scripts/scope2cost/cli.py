# Copyright 2026 Himanshu Kondlekar
# SPDX-License-Identifier: Apache-2.0
import argparse
import csv
import json
import sys
from datetime import date
from pathlib import Path

from . import __version__, approval, checks, expected, export, report
from .pack import PackError, load_items, load_pack, load_project
from .pricing import estimate, plan


def build(pack_dir, project_dir):
    pack = load_pack(pack_dir)
    project = load_project(project_dir, pack)
    est = estimate(pack, project)
    est["assumed"], extra = expected.find(pack, project, est)
    est["problems"] += extra
    plan(pack, project, est)
    return pack, project, est, checks.run(pack, project, est)


def _takeoff(a):
    try:
        from . import takeoff
    except ImportError as err:
        print(f"Cannot run: {err}. Install with: pip install pdfplumber shapely pypdfium2 pillow", file=sys.stderr)
        return 2
    if not a.regions:
        print(json.dumps(takeoff.Sheet(a.pdf, a.page).check_scale(), indent=2))
        return 0
    base = Path(a.out)
    base = base.with_suffix("") if base.suffix.lower() in (".csv", ".pdf", ".png") else base
    table, sheet_pdf, image = base.with_name(base.name + ".csv"), base.with_name(base.name + ".pdf"), base.with_name(base.name + "_marked.png")
    cfg, items = load_items(a.pack) if a.pack else ({}, {})
    res = takeoff.run(a.pdf, a.page, a.regions)
    with open(a.regions, encoding="utf-8-sig") as fh:
        view = json.load(fh).get("view")
    takeoff.markup(a.pdf, a.page, res, image, dpi=200 if view else 150, legend=False, view=view)
    for r in res["results"]:
        r["name"] = r["label"] or (items[r["item_id"]]["name"] if r["item_id"] in items else r["item_id"])
    named = ", ".join(sorted({r["sheet"] for r in res["results"] if r["sheet"]}))
    report.write_takeoff(sheet_pdf, a.title, named, date.today().isoformat(), res, image, cfg.get("report", {}).get("color", "1F5C57"))
    s = res["scale"]
    print(f"Scale {s['state']}: " + (f"{s['known_lengths']} known length(s) agree within {abs(s['difference']):.1%} ({s['source']})" if s.get("known_lengths") else f"{s['dimensions_matched']} of {s['dimensions_tried']} printed dimensions agree"))
    with open(table, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["item_id", "qty", "unit", "status", "basis", "sheet", "area", "formula", "note", "confidence", "override_rate"])
        for r in res["results"]:
            w.writerow([r["item_id"], r["qty"], r["unit"], r["status"], "counted" if r["kind"] == "count" else "measured",
                        r["sheet"], r["area"], "", "; ".join(x for x in (r["rule"], r["notes"]) if x), r["confidence"], ""])
            print(f"{r['item_id']:18}{r['qty']:>12,.1f} {r['unit']:4}{r['confidence']:8}{r['notes']}")
    print(f"Wrote {sheet_pdf}, {table} and {image}. Look at the drawing before using these numbers.")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="scope2cost", description="Price construction quantities from a program pack.")
    ap.add_argument("--version", action="version", version=__version__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, text in (("check", "list problems"), ("estimate", "write the PDF and Excel estimate"), ("approve", "record a person's approval")):
        p = sub.add_parser(name, help=text)
        p.add_argument("pack")
        p.add_argument("project")
        if name == "estimate":
            p.add_argument("-o", "--out", help="output name, without an ending. Default: <project folder>/estimate")
            p.add_argument("--audit", action="store_true", help="also write the private workbook with rate history and settings")
        if name == "approve":
            p.add_argument("--by", required=True, help="name of the person who reviewed the estimate")
    p = sub.add_parser("takeoff", help="measure a PDF sheet from a regions file")
    p.add_argument("pdf")
    p.add_argument("page", type=int, help="page number, starting at 1")
    p.add_argument("regions", nargs="?", help="regions.json. Leave out to only check the scale")
    p.add_argument("-o", "--out", default="takeoff", help="output name, without an ending")
    p.add_argument("--pack", help="program pack, for item names on the takeoff sheet")
    p.add_argument("--title", default="Project")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "takeoff":
            return _takeoff(a)
        pack, project, est, flags = build(a.pack, a.project)
        errors = [f for f in flags if f["level"] == "error"]
        if a.cmd == "approve":
            if errors:
                print(f"Not approved: fix {len(errors)} error(s) first. Run 'check' to see them.", file=sys.stderr)
                return 1
            print(json.dumps(approval.approve(a.pack, a.project, a.by), indent=2))
            return 0
        if a.cmd == "check":
            for f in flags:
                print(f"{f['level'].upper():8}{f['item_id']:18}{f['message']}")
            print(f"{len(errors)} error(s), {len(flags)} flag(s) in all")
            return 1 if errors else 0
        state = approval.status(a.pack, a.project)
        base = Path(a.out) if a.out else Path(a.project) / "estimate"
        base = base.with_suffix("") if base.suffix.lower() in (".xlsx", ".pdf") else base
        pdf, xlsx = base.with_name(base.name + ".pdf"), base.with_name(base.name + ".xlsx")
        shots = [{"image": p} for p in sorted(Path(a.project).glob("*_marked.png"))]
        report.write_pdf(pdf, pack, project, est, flags, state)
        report.write_xlsx(xlsx, pack, project, est, flags, state, shots)
        if a.audit:
            private = base.with_name(base.name + "_AUDIT_PRIVATE.xlsx")
            export.write(private, pack, project, est, flags, state)
            print(f"Wrote {private}. It holds your rate history, so do not share it.")
        print(state)
        pt, area = est["parts_total"], est["area"]
        for name, v in (("Confirmed scope", pt["confirmed"]["expected"]), ("Usual scope not drawn", pt["usual"]["expected"]), ("Likely share of open scope", pt["open"]["expected"]),
                        ("PLANNING TOTAL", est["planning"]["expected"])):
            print(f"{name:28}${v:>14,.2f}   ${float(v) / area:,.2f}/SF")
        if est["unused"]["saving"]:
            print(f"Possible saving  ${est['unused']['saving']:,.0f} if the {est['unused']['area']:,.0f} SF unused area is left alone")
        print(f"Price range    ${est['planning']['low']:,.0f} to ${est['planning']['high']:,.0f}")
        print(f"Open scope     ${est['planning_cases']['none']:,.0f} if none is needed, ${est['planning_cases']['all']:,.0f} if all of it is")
        print(f"{len(errors)} error(s), {len(flags)} flag(s). Wrote {pdf} and {xlsx}")
        return 0
    except (PackError, json.JSONDecodeError, OSError, ValueError) as err:
        print(f"Cannot run: {err}", file=sys.stderr)
        return 2
