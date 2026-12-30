# Copyright 2026 Himanshu Kondlekar
# SPDX-License-Identifier: Apache-2.0
"""Rate normalization, percentiles and estimate math. An LLM must never replace this step."""
from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP

from .formula import evaluate

CASES = ("low", "expected", "high")


def money(value):
    return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def percentile(values, p):
    """Linear interpolation, the same method as Excel PERCENTILE.INC."""
    v = sorted(values)
    pos = (len(v) - 1) * p
    i = int(pos)
    j = min(i + 1, len(v) - 1)
    return v[i] + (v[j] - v[i]) * (pos - i)


def normalize(rate, cfg, info):
    """Move a historical rate to this project's location, labor type and date."""
    loc = cfg["location_index"][info["location"]] / cfg["location_index"][rate["location"]]
    lab = cfg["labor_index"][info["labor"]] / cfg["labor_index"][rate["labor"]]
    years = (info["estimate_date"] - rate["date"]).days / 365.25
    return rate["unit_rate"] * loc * lab * (1 + cfg["annual_escalation"]) ** years


def rate_table(pack, info):
    """P25/P50/P75 per item. Skips rates with contingency inside them, wrong units and future dates.

    Items in the pack's match_labor use only past projects with this project's labor type, when there are enough.
    Items in condition_items move one step down the past range for a building in good condition, and one step up for poor.
    """
    cfg = pack["config"]
    match, by_condition = set(cfg.get("match_labor", [])), set(cfg.get("condition_items", []))
    points = {"good": (0, .25, .5), "poor": (.5, .75, 1)}.get(info.get("building_condition"), (.25, .5, .75))
    used, skipped = defaultdict(list), []
    for r in pack["rates"]:
        reason = None
        if r["includes_contingency"]:
            reason = "contingency is inside the rate"
        elif r["unit"] != pack["items"][r["item_id"]]["unit"]:
            reason = f"unit {r['unit']} does not match {pack['items'][r['item_id']]['unit']}"
        elif r["date"] > info["estimate_date"]:
            reason = "dated after this estimate"
        if reason:
            skipped.append({**r, "reason": reason})
        else:
            used[r["item_id"]].append({**r, "adjusted": normalize(r, pack["config"], info)})
    table = {}
    for item, rows in used.items():
        labor = ""
        if item in match:
            same = [x for x in rows if x["labor"] == info["labor"]]
            labor = "matched" if len(same) >= cfg.get("match_labor_min", 3) else "mixed"
            if labor == "matched":
                skipped += [{**x, "reason": f"{x['labor']} labor, and this project is {info['labor']}"} for x in rows if x["labor"] != info["labor"]]
                rows = same
        v = [x["adjusted"] for x in rows]
        p = points if item in by_condition else (.25, .5, .75)
        table[item] = {"low": percentile(v, p[0]), "expected": percentile(v, p[1]), "high": percentile(v, p[2]), "labor": labor,
                       "min": min(v), "max": max(v), "n": len(v), "projects": len({x["project"] for x in rows}),
                       "rows": rows}
    return table, skipped


def _variables(pack, project):
    out = {f"area_{k}": v for k, v in project["info"]["areas"].items()}
    out.update(pack["config"].get("settings", {}))
    out.update(project["info"].get("settings", {}))
    return out


def estimate(pack, project):
    cfg, info = pack["config"], project["info"]
    table, skipped = rate_table(pack, info)
    variables = _variables(pack, project)
    lines, problems = [], []

    for src in project["lines"]:
        item = pack["items"][src["item_id"]]
        ln = {**src, "name": item["name"], "division": item["division"], "section": item["section"],
              "priced": False, "rate": dict.fromkeys(CASES), "ext": dict.fromkeys(CASES, Decimal("0.00")),
              "n": 0, "rate_source": ""}
        if src["basis"] == "derived":
            try:
                ln["qty"] = evaluate(src["formula"], variables)
                if ln["qty"] < 0:
                    raise ValueError("result is below zero")
            except ValueError as err:
                ln["qty"] = 0.0
                problems.append(("error", src["item_id"], f"Row {src['_row']}: derived quantity failed: {err}"))
                lines.append(ln)
                continue
        if src["status"] in ("new", "unclear"):
            stats = table.get(src["item_id"])
            if src["unit"] != item["unit"]:
                problems.append(("error", src["item_id"],
                                 f"Row {src['_row']}: quantity is in {src['unit']} but the item is priced per {item['unit']}. Not priced."))
            elif src["override_rate"] is not None:
                ln["rate"] = dict.fromkeys(CASES, src["override_rate"])
                ln.update(priced=True, rate_source="override", n=stats["n"] if stats else 0)
            elif stats:
                ln["rate"] = {c: stats[c] for c in CASES}
                ln.update(priced=True, rate_source="rate table", n=stats["n"])
            else:
                problems.append(("error", src["item_id"], f"Row {src['_row']}: no usable rate. Not priced."))
        if ln["priced"]:
            # Rates are rounded to cents first so the workbook and the engine always agree.
            ln["rate"] = {c: money(ln["rate"][c]) for c in CASES}
            ln["qty"] = round(ln["qty"], 2)
            ln["ext"] = {c: money(Decimal(str(ln["qty"])) * ln["rate"][c]) for c in CASES}
        lines.append(ln)

    direct = {c: sum((x["ext"][c] for x in lines if x["status"] == "new"), Decimal(0)) for c in CASES}
    unresolved = {c: sum((x["ext"][c] for x in lines if x["status"] == "unclear"), Decimal(0)) for c in CASES}
    running, markups = dict(direct), []
    for m in cfg["markups"]:  # each markup applies to the running total, in order
        amt = {c: money(running[c] * Decimal(str(m["pct"]))) for c in CASES}
        running = {c: running[c] + amt[c] for c in CASES}
        markups.append({"name": m["name"], "pct": m["pct"], "amount": amt})
    construction = dict(running)
    pct = info.get("contingency_pct", cfg.get("contingency_pct", 0))
    contingency = {c: money(construction[c] * Decimal(str(pct))) for c in CASES}
    return {"lines": lines, "rates": table, "skipped": skipped, "problems": problems, "direct": direct,
            "unresolved": unresolved, "markups": markups, "construction": construction, "contingency_pct": pct,
            "contingency": contingency, "total": {c: construction[c] + contingency[c] for c in CASES},
            "area": info["areas"][info["area_basis"]], "variables": variables}


def loaded(direct, est):
    """Add markups in order, then contingency, rounding each step the way the workbook does."""
    run = direct
    for m in est["markups"]:
        run += money(run * Decimal(str(m["pct"])))
    return run + money(run * Decimal(str(est["contingency_pct"])))


def plan(pack, project, est):
    """Planning total = confirmed scope + usual scope not drawn + a likely share of open scope."""
    shares = pack["config"].get("likely_share", {})
    for ln in est["lines"]:
        ln["share"] = Decimal(1) if ln["status"] == "new" else Decimal(0)
        if ln["status"] == "unclear" and ln["priced"]:
            own = ln.get("likely_share")
            ln["share"] = Decimal(str(own if own is not None else shares.get(ln["item_id"], 0)))
        ln["carried"] = {c: money(ln["ext"][c] * ln["share"]) for c in CASES}
    zero = Decimal(0)
    parts = {"confirmed": est["direct"],
             "usual": {c: sum((a["ext"][c] for a in est["assumed"]), zero) for c in CASES},
             "open": {c: sum((x["carried"][c] for x in est["lines"] if x["status"] == "unclear"), zero) for c in CASES}}
    est["parts"] = parts
    est["parts_total"] = {k: {c: loaded(v[c], est) for c in CASES} for k, v in parts.items()}
    pt = est["parts_total"]
    est["planning"] = {c: pt["confirmed"][c] + pt["usual"][c] + pt["open"][c] for c in CASES}
    base = pt["confirmed"]["expected"] + pt["usual"]["expected"]
    est["planning_cases"] = {"none": base, "all": base + loaded(est["unresolved"]["expected"], est)}

    # The whole floor is priced. If part of it is marked to stay as is, show what leaving it alone could save.
    unused, names = project["info"].get("unused_area", 0), pack["config"].get("unused_area_items", [])
    share, hit = Decimal(str(unused / est["area"])), []
    saving = Decimal(0)
    for x in [*(ln for ln in est["lines"] if ln["status"] == "new" and ln["priced"]), *est["assumed"]]:
        if unused and x["item_id"] in names and x["qty"] >= .9 * est["area"]:  # only lines priced over the whole floor
            saving += money(x["ext"]["expected"] * share)
            hit.append(x["name"].replace(", allowance", ""))
    est["unused"] = {"area": unused, "saving": loaded(saving, est), "items": hit}
