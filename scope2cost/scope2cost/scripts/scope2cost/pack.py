# Copyright 2026 Himanshu Kondlekar
# SPDX-License-Identifier: Apache-2.0
"""Load and validate a program pack and a project's quantities."""
import csv
import json
import math
from datetime import date
from pathlib import Path

STATUSES = {"new", "not_required", "existing", "landlord", "owner_vendor", "unclear"}
CONDITIONS = {"good", "average", "poor"}
BASES = {"measured", "counted", "derived", "allowance", "assumed"}
ITEM_COLS = ["item_id", "division", "section", "name", "unit"]
RATE_COLS = ["item_id", "unit_rate", "unit", "project", "location", "labor", "date", "source"]
HISTORY_COLS = ["project", "area", "item_id", "status", "qty"]
QTY_COLS = ["item_id", "qty", "unit", "status", "basis", "sheet"]


class PackError(ValueError):
    """The input files cannot be used. The message says what to fix."""


def _rows(path, required):
    if not path.exists():
        raise PackError(f"missing file: {path.name}")
    with path.open(newline="", encoding="utf-8-sig") as fh:
        reader = csv.DictReader(fh)
        missing = [c for c in required if c not in (reader.fieldnames or [])]
        if missing:
            raise PackError(f"{path.name}: missing column(s) {', '.join(missing)}")
        out = []
        for line, row in enumerate(reader, 2):
            if None in row:
                raise PackError(f"{path.name} row {line}: too many columns (is there an unquoted comma?)")
            row = {k: (v or "").strip() for k, v in row.items()}
            if any(row.values()):
                row["_row"] = line
                out.append(row)
        return out


def _number(text, where):
    try:
        value = float(text.replace(",", "").replace("$", ""))
    except ValueError:
        raise PackError(f"{where}: '{text}' is not a number") from None
    if not math.isfinite(value) or value < 0:
        raise PackError(f"{where}: '{text}' must be zero or more")
    return value


def _date(text, where):
    try:
        return date.fromisoformat(text)
    except (TypeError, ValueError):
        raise PackError(f"{where}: '{text}' must be a date like 2026-01-31") from None


def _items(folder):
    items = {}
    for r in _rows(folder / "items.csv", ITEM_COLS):
        if r["item_id"] in items:
            raise PackError(f"items.csv row {r['_row']}: item_id '{r['item_id']}' is repeated")
        items[r["item_id"]] = r
    return items


def load_items(folder):
    """Item names and report settings only, for labelling a takeoff."""
    folder = Path(folder)
    if not (folder / "pack.json").exists():
        raise PackError("missing file: pack.json")
    return json.loads((folder / "pack.json").read_text(encoding="utf-8-sig")), _items(folder)


def load_pack(folder):
    folder = Path(folder)
    cfg_path = folder / "pack.json"
    if not cfg_path.exists():
        raise PackError("missing file: pack.json")
    cfg = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
    for key in ("program", "location_index", "labor_index", "annual_escalation", "markups"):
        if key not in cfg:
            raise PackError(f"pack.json: missing '{key}'")
    for table in ("location_index", "labor_index"):
        for k, v in cfg[table].items():
            if not isinstance(v, (int, float)) or v <= 0:
                raise PackError(f"pack.json {table}: '{k}' must be above zero")
    for m in cfg["markups"]:
        if not m.get("name") or not isinstance(m.get("pct"), (int, float)):
            raise PackError("pack.json markups: each needs a name and a pct")

    items = _items(folder)
    for table in ("unused_area_items", "always_address", "match_labor", "condition_items", "poor_condition_address", "only_if_drawn"):
        for k in cfg.get(table, []):
            if k not in items:
                raise PackError(f"pack.json {table}: unknown item_id '{k}'")
    for group in cfg.get("choose_one", []):
        for k in group:
            if k not in items:
                raise PackError(f"pack.json choose_one: unknown item_id '{k}'")
    for k, v in cfg.get("likely_share", {}).items():
        if k not in items or not isinstance(v, (int, float)) or not 0 <= v <= 1:
            raise PackError(f"pack.json likely_share: '{k}' must be a known item with a share from 0 to 1")

    rates = []
    for r in _rows(folder / "rates.csv", RATE_COLS):
        where = f"rates.csv row {r['_row']}"
        if r["item_id"] not in items:
            raise PackError(f"{where}: unknown item_id '{r['item_id']}'")
        r["unit_rate"] = _number(r["unit_rate"], where)
        r["date"] = _date(r["date"], where)
        for col, table in (("location", "location_index"), ("labor", "labor_index")):
            if r[col] not in cfg[table]:
                raise PackError(f"{where}: {col} '{r[col]}' is not in pack.json {table}")
        r["includes_contingency"] = r.get("includes_contingency", "").lower() in {"yes", "true", "1"}
        rates.append(r)
    history, sizes = [], {}
    if (folder / "history.csv").exists():
        for r in _rows(folder / "history.csv", HISTORY_COLS):
            where = f"history.csv row {r['_row']}"
            if r["item_id"] not in items:
                raise PackError(f"{where}: unknown item_id '{r['item_id']}'")
            if r["status"] not in STATUSES:
                raise PackError(f"{where}: status must be one of {', '.join(sorted(STATUSES))}")
            r["area"] = _number(r["area"], where)
            if not r["area"] or sizes.setdefault(r["project"], r["area"]) != r["area"]:
                raise PackError(f"{where}: project '{r['project']}' needs one area above zero, the same on every row")
            r["qty"] = _number(r["qty"], where) if r["qty"] else None
            history.append(r)
    return {"config": cfg, "items": items, "rates": rates, "history": history}


def load_project(folder, pack):
    folder = Path(folder)
    p_path = folder / "project.json"
    if not p_path.exists():
        raise PackError("missing file: project.json")
    proj = json.loads(p_path.read_text(encoding="utf-8-sig"))
    for key in ("name", "location", "labor", "estimate_date", "stage", "area_basis", "areas"):
        if key not in proj:
            raise PackError(f"project.json: missing '{key}'")
    proj["estimate_date"] = _date(proj["estimate_date"], "project.json estimate_date")
    for col, table in (("location", "location_index"), ("labor", "labor_index")):
        if proj[col] not in pack["config"][table]:
            raise PackError(f"project.json: {col} '{proj[col]}' is not in pack.json {table}")
    if not proj["areas"].get(proj["area_basis"], 0) > 0:
        raise PackError(f"project.json: areas needs a value above zero for '{proj['area_basis']}'")

    if proj.get("building_condition") and proj["building_condition"] not in CONDITIONS:
        raise PackError(f"project.json: building_condition must be one of {', '.join(sorted(CONDITIONS))}")
    unused = proj.get("unused_area", 0)
    if not isinstance(unused, (int, float)) or not 0 <= unused < proj["areas"][proj["area_basis"]]:
        raise PackError("project.json: unused_area must be zero or more, and smaller than the floor area")

    lines = []
    for r in _rows(folder / "quantities.csv", QTY_COLS):
        where = f"quantities.csv row {r['_row']}"
        if r["item_id"] not in pack["items"]:
            raise PackError(f"{where}: unknown item_id '{r['item_id']}'")
        if r["status"] not in STATUSES:
            raise PackError(f"{where}: status must be one of {', '.join(sorted(STATUSES))}")
        if r["basis"] not in BASES:
            raise PackError(f"{where}: basis must be one of {', '.join(sorted(BASES))}")
        r["formula"] = r.get("formula", "")
        if r["basis"] == "derived":
            if not r["formula"]:
                raise PackError(f"{where}: a derived quantity needs a formula")
        else:
            r["qty"] = _number(r["qty"], where)
        text = r.get("override_rate", "")
        r["override_rate"] = _number(text, where) if text else None
        text = r.get("likely_share", "")
        r["likely_share"] = _number(text, where) if text else None
        if r["likely_share"] is not None and r["likely_share"] > 1:
            raise PackError(f"{where}: likely_share must be from 0 to 1")
        for k in ("area", "note", "confidence"):
            r[k] = r.get(k, "")
        lines.append(r)
    if not lines:
        raise PackError("quantities.csv has no rows")
    return {"info": proj, "lines": lines}
