# File formats

## Program pack
**pack.json:** `program`, `location_index`, `labor_index`, `annual_escalation`, `markups` (applied in order to the running total). Optional: `divisions` (a list of `code` and `name`, printed in that order even when empty), `report` (`prepared_by`, `color`), `exclusions` (a list of sentences), `contingency_pct`, `unused_area_items` (items to leave out if part of the floor is not used, such as painting), `likely_share`, `measuring_rules`, `settings`, `limits`, `companions` (if A is in scope, B must be addressed) and `always_address`.

Two optional lists control how some scope is priced:
- `choose_one`: groups of items that are price levels of the same scope, such as `[["LIGHT-REWORK", "LIGHT-UPGRADE", "LIGHT-NEW"]]`. The check stops you from pricing two levels for the same area. Use the `area` column if different parts of the floor need different levels.
- `only_if_drawn`: items priced only when they are measured or counted on a sheet. They are never suggested as usual scope.

Three optional lists make past prices fit the site better:
- `match_labor`: items priced only from past projects with the same labor type, such as weekly site management. It needs 3 matching rates, or the number in `match_labor_min`. With fewer, all rates are used and the check says so.
- `condition_items`: repair items that depend on the state of the building.
- `poor_condition_address`: items that need a row when the building is in poor condition.

If your location index already reflects local labor cost, set every `labor_index` value to 1. Otherwise labor is counted twice.

**items.csv:** `item_id, division, section, name, unit`. Optional `section_name` (shown in the estimate) and `mapped_code` for your own licensed cost codes.

**rates.csv:** `item_id, unit_rate, unit, project, location, labor, date, source`. Optional `includes_contingency`: rows marked `yes` are never used.

**history.csv** (optional): `project, area, item_id, status, qty`. One row per item per past project. `area` is that project's floor area on the same basis you price on. Leave `qty` blank if unknown. Items that were new work in most past projects become expected scope. Change the rule in `pack.json`: `"expected_scope": {"min_projects": 4, "min_share": 0.75, "unusual_by": 0.25}`. The suggested quantity is the median per SF, or the plain median when that was steadier.

## Project
**project.json:** `name, location, labor, estimate_date, stage, area_basis, areas`. Optional `exclusions` for this project only, `settings` and `contingency_pct`, which override the pack, `building_condition` (`good`, `average` or `poor`) and `unused_area`: floor area in SF that the drawings mark to stay as is. The whole floor is still priced, and the possible saving is shown beside the total. With `poor`, items in `condition_items` use the 75th percentile of past prices as the expected rate. With `good`, they use the 25th.

**quantities.csv:** `item_id, qty, unit, status, basis, sheet`. Optional `area, formula, note, confidence, override_rate, likely_share`.

| Column | Values |
|---|---|
| status | `new`, `not_required`, `existing`, `landlord`, `owner_vendor`, `unclear` |
| basis | `measured`, `counted`, `derived`, `allowance`, `assumed` (needs a note saying who accepted it) |
| confidence | `high`, `medium`, `low` |

**likely_share** sets how much of an open (`unclear`) item goes into the planning total, from 0 to 1. Set it per item in `pack.json`, for example `{"MEC-UNIT": 0.5}`, or on one line in `quantities.csv`. With no share, the item is listed but adds nothing.

Derived quantities use a formula with `+ - * /`, `ceil`, `min`, `max`, any setting, and `area_<name>`. Example: `ceil(area_gross / sf_per_ton) - existing_tons`.

Dates are written `2026-01-31`. Put quotes around text that contains a comma.

## regions.json (PDF takeoff)
Points are `[x, y]` in PDF points from the top-left corner of the page. If you picked them on an image, divide pixels by the image scale (dpi / 72).

```json
{"sheet": "A-102", "scale": 0.125, "regions": [
  {"item_id": "FIN-CARPET", "kind": "area", "status": "new", "face": "inner", "paths": [[[71, 79], [701, 79], [701, 529], [71, 529]]]}
]}
```

| Field | Meaning |
|---|---|
| scale | Inches per foot, such as 0.125. Needed only when a sheet has several scales or none |
| view | For the whole file: `[left, top, right, bottom]` to crop the takeoff sheet to the plan |
| known_lengths | For the whole file, when a sheet prints few dimensions: a list of `from`, `to`, `ft` and `source`, such as a building length from CAD |
| kind | `area`, `length`, `hatch` or `count` |
| paths | Rough outlines. Each edge moves to the nearest drawn line, at any angle |
| face | `inner` or `outer` wall face, for areas |
| wall_ft | Thickest wall to look across for the other face (default 0.45) |
| snap_ft | How far an edge may move (default 0.6) |
| printed_ft | Overall sizes printed on the sheet, used as a check |
| color, pick, exclude, clip_out, add | Hatch: line color (0 to 1), points inside zones to keep or drop, areas to cut, areas to add (such as floor hidden under equipment) |
| size_ft, color, inside | Count: symbol diameter, line color and an optional boundary |
| label | Name for the legend, when the item name does not fit |
| snap | `false` for zones with no drawn edge. The result is marked medium confidence |
| status, area, rule | Copied to the output. Status defaults to `unclear` |
