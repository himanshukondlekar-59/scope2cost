# Copyright 2026 Himanshu Kondlekar
# SPDX-License-Identifier: Apache-2.0
"""Scope that past projects nearly always had. Finds what is missing here and suggests a quantity.

A suggestion stays out of confirmed scope. It is shown separately in the planning total until the owner accepts it or marks the item.
"""
from collections import defaultdict
from decimal import Decimal
from statistics import mean, median, pstdev

from .pricing import CASES, money

DEFAULTS = {"min_projects": 4, "min_share": 0.75, "unusual_by": 0.25}


def show(v):
    """12,345 or 1.5, never 1.2e+04."""
    return f"{v:,.0f}" if v >= 100 or v == int(v) else f"{v:,.2f}".rstrip("0").rstrip(".")


def _spread(values):
    return pstdev(values) / mean(values) if len(values) > 1 and mean(values) else 0.0


def profile(pack):
    """For each item: how many past projects had it as new work, and its usual quantity."""
    rows = pack.get("history", [])
    projects = {r["project"]: r["area"] for r in rows}
    seen, qty = defaultdict(set), defaultdict(lambda: defaultdict(float))
    for r in rows:
        if r["status"] == "new":
            seen[r["item_id"]].add(r["project"])
            if r["qty"]:
                qty[r["item_id"]][r["project"]] += r["qty"]
    out = {}
    for item, names in seen.items():
        raw = list(qty[item].values())
        per_sf = [q / projects[p] for p, q in qty[item].items()]
        # Some scope grows with floor area and some does not. Use whichever was steadier.
        by_area = bool(raw) and _spread(per_sf) < _spread(raw)
        out[item] = {"count": len(names), "of": len(projects), "share": len(names) / len(projects),
                     "by_area": by_area, "values": per_sf if by_area else raw}
    return out


def find(pack, project, est):
    """Returns (suggested lines, flags)."""
    rule = {**DEFAULTS, **pack["config"].get("expected_scope", {})}
    area, flags, out = est["area"], [], []
    lines = defaultdict(list)
    for ln in est["lines"]:
        lines[ln["item_id"]].append(ln)
    groups = [set(g) for g in pack["config"].get("choose_one", [])]
    drawn_only = set(pack["config"].get("only_if_drawn", []))
    for item_id, h in profile(pack).items():
        item, here = pack["items"][item_id], lines.get(item_id, [])
        # Another price level of the same scope was chosen, or the item counts only when it is drawn.
        if not here and (item_id in drawn_only or any(item_id in g and g & set(lines) for g in groups)):
            continue
        if h["of"] < rule["min_projects"]:
            continue
        seen = f"{h['count']} of {h['of']} past projects"
        scale = area if h["by_area"] else 1
        live = [ln for ln in here if ln["status"] == "new" and ln["unit"] == item["unit"]]
        total = sum(ln["qty"] for ln in live)
        if here and not (live and total == 0):
            if live and len(h["values"]) >= rule["min_projects"]:
                lo, hi = min(h["values"]) * scale * (1 - rule["unusual_by"]), max(h["values"]) * scale * (1 + rule["unusual_by"])
                if not lo <= total <= hi:
                    flags.append(("warning", item_id, f"quantity {total:,.1f} {item['unit']} is unusual. Past projects suggest {lo:,.0f} to {hi:,.0f} at this size."))
            continue
        if h["share"] < rule["min_share"]:
            continue
        if not h["values"]:
            flags.append(("warning", item_id, f"{item['name']}: in {seen} but missing here. No past quantity to suggest."))
            continue
        qty = median(h["values"]) * scale
        qty = float(max(1, int(qty + .5))) if item["unit"] == "ea" else round(qty, 1)
        why = f"median {median(h['values']):.4g} {item['unit']} per SF x {area:,.0f} SF" if h["by_area"] else f"median of past quantities ({show(median(h['values']))} {item['unit']})"
        stats = est["rates"].get(item_id)
        rate = {c: money(stats[c]) if stats else Decimal(0) for c in CASES}
        out.append({"item_id": item_id, "name": item["name"], "unit": item["unit"], "qty": qty, "why": why, "seen": seen,
                    "priced": bool(stats), "rate": rate, "ext": {c: money(Decimal(str(qty)) * rate[c]) for c in CASES}})
        flags.append(("warning", item_id, f"{item['name']}: in {seen} but missing here. Suggested {show(qty)} {item['unit']} ({why}). "
                      + ("In the planning total, not in confirmed scope." if stats else "No rate to price it.")))
    return out, flags
