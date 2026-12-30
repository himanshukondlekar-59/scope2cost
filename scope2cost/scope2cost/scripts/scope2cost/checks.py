# Copyright 2026 Himanshu Kondlekar
# SPDX-License-Identifier: Apache-2.0
"""Automatic review of an estimate. Returns flags sorted by severity."""
from collections import defaultdict

ORDER = {"error": 0, "warning": 1, "info": 2}


def run(pack, project, est):
    cfg, info = pack["config"], project["info"]
    limits = cfg.get("limits", {})
    flags = [{"level": a, "item_id": b, "message": c} for a, b, c in est["problems"]]

    def add(level, item, msg):
        flags.append({"level": level, "item_id": item, "message": msg})

    seen, by_name = defaultdict(list), defaultdict(list)
    for ln in est["lines"]:
        where = f"Row {ln['_row']}: "
        seen[(ln["item_id"], ln["area"].lower())].append(ln)
        if ln["status"] == "new":
            by_name[ln["name"].strip().lower()].append(ln)
        if ln["status"] == "existing" and ln["override_rate"]:
            add("error", ln["item_id"], where + "marked existing to remain but carries a rate. Cost left out.")
        if ln["status"] in ("landlord", "owner_vendor") and ln["override_rate"]:
            add("warning", ln["item_id"], where + f"assigned to {ln['status']} but carries a rate. Cost left out.")
        if ln["status"] == "unclear":
            add("warning", ln["item_id"], where + "responsibility is unclear. Not in confirmed scope.")
        if ln["status"] not in ("new", "unclear"):
            continue
        if ln["basis"] in ("measured", "counted") and not ln["sheet"]:
            add("error", ln["item_id"], where + "measured or counted quantity has no drawing sheet.")
        if ln["basis"] == "assumed" and not ln["note"]:
            add("error", ln["item_id"], where + "assumed quantity needs a note saying who accepted it.")
        if ln["qty"] == 0:
            add("warning", ln["item_id"], where + "in scope but the quantity is zero.")
        if ln["confidence"].lower() == "low":
            add("warning", ln["item_id"], where + "low-confidence quantity. Check it by hand.")
        stats = est["rates"].get(ln["item_id"])
        if ln["rate_source"] == "override":
            if not ln["note"]:
                add("warning", ln["item_id"], where + "override rate has no note explaining it.")
            if stats and not stats["min"] <= ln["override_rate"] <= stats["max"]:
                add("warning", ln["item_id"], where + f"override ${ln['override_rate']:,.2f} is outside the range ${stats['min']:,.2f} to ${stats['max']:,.2f}.")
        elif stats and stats["n"] < limits.get("thin_rate_count", 5):
            add("info", ln["item_id"], where + f"only {stats['n']} rate(s) behind this price.")
        if ln["priced"] and stats and ln["rate_source"] == "rate table":
            newest = max(r["date"] for r in stats["rows"])
            months = (info["estimate_date"] - newest).days / 30.44
            if months > limits.get("stale_months", 24):
                add("warning", ln["item_id"], where + f"newest rate is {months:.0f} months old.")

    for rows in seen.values():
        live = [r for r in rows if r["status"] == "new"]
        if len(live) > 1:
            add("error", live[0]["item_id"], "Same item and area priced more than once: rows " + ", ".join(str(r["_row"]) for r in live) + ".")
    for name, rows in by_name.items():
        ids = {r["item_id"] for r in rows}
        if len(ids) > 1:
            add("warning", ", ".join(sorted(ids)), f"'{name}' appears under more than one item. Possible double count.")

    listed = {ln["item_id"] for ln in est["lines"]}
    active = {ln["item_id"] for ln in est["lines"] if ln["status"] == "new"}
    for rule in cfg.get("companions", []):  # if A is new work, B must at least be addressed
        if rule["if"] in active and rule["expect"] not in listed:
            add("warning", rule["expect"], f"{rule['if']} is in scope but {rule['expect']} is not listed. {rule.get('why', '')}".strip())
    if info.get("unused_area") and not cfg.get("unused_area_items"):
        add("warning", "", "Part of the floor is marked unused, but pack.json has no unused_area_items, so no saving is shown.")
    for group in cfg.get("choose_one", []):
        used = defaultdict(list)
        for ln in est["lines"]:
            if ln["item_id"] in group and ln["priced"] and ln["status"] in ("new", "unclear") and ln["qty"]:
                used[ln["area"].lower()].append(ln["item_id"])
        for ids in used.values():
            if len(set(ids)) > 1:
                add("error", ", ".join(sorted(set(ids))), "These are price levels of the same scope. Price only one of them for each area.")
        if not listed & set(group):
            add("warning", " or ".join(group), "This program expects a decision on one of these items, and none is listed.")
    for ln in est["lines"]:
        if ln["item_id"] in cfg.get("only_if_drawn", []) and ln["priced"] and ln["qty"] and ln["basis"] not in ("measured", "counted"):
            add("error", ln["item_id"], f"Row {ln['_row']}: this program prices this item only when it is drawn. Count it on a sheet, or mark it not_required.")
    for item in cfg.get("match_labor", []):
        if item in active and est["rates"].get(item, {}).get("labor") == "mixed":
            add("warning", item, f"too few past rates with {info['labor']} labor, so other labor types are included. Check this price.")
    state = info.get("building_condition")
    if cfg.get("condition_items") and not state:
        add("warning", "", "Building condition is not set. Repairs are priced as average. Ask the owner, or look at the survey photos.")
    for need in cfg.get("poor_condition_address", []) if state == "poor" else []:
        if need not in listed:
            add("warning", need, "The building is in poor condition, and this repair item is not listed.")
    for need in cfg.get("always_address", []):
        if need not in listed:
            add("warning", need, "This program expects a decision on this item, and it is not listed.")

    sizes = {k: v for k, v in info["areas"].items() if v}
    if len(sizes) > 1 and max(sizes.values()) / min(sizes.values()) - 1 > limits.get("area_gap", 0.02):
        add("warning", "", "Areas disagree: " + ", ".join(f"{k} {v:,.0f}" for k, v in sizes.items()) + f". Using {info['area_basis']}.")
    held = [r for r in est["skipped"] if r["includes_contingency"]]
    if held:
        add("info", "", f"{len(held)} rate(s) left out because contingency is inside them.")
    for r in est["skipped"]:
        if not r["includes_contingency"] and " labor, and this project is " not in r["reason"]:
            add("info", r["item_id"], f"rates.csv row {r['_row']} not used: {r['reason']}.")
    return sorted(flags, key=lambda f: (ORDER[f["level"]], f["item_id"]))
