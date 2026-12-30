# Copyright 2026 Himanshu Kondlekar
# SPDX-License-Identifier: Apache-2.0
"""Measure vector PDF drawings. A person or an LLM says WHERE; this code says HOW MUCH.

Points in a regions file are PDF points from the top-left corner of the page.
"""
import json
import math
import re

import pdfplumber
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union

# Architectural scales only. View numbers printed beside a scale otherwise corrupt it ("1 1/8").
SCALE = re.compile(r"(?<![\d/])(3/32|1/16|1/8|3/16|1/4|3/8|1\s+1/2|1/2|3/4|1|3)\s*\"\s*=\s*1\s*'\s*-?\s*0\s*\"")
DIM = re.compile(r"(\d+)\s*'\s*-?\s*(?:(\d+)(?!\s*/))?\s*(?:(\d+)\s*/\s*(\d+))?\s*\"")


PRIMES = str.maketrans({"\u2019": "'", "\u2018": "'", "\u2032": "'", "\u201d": '"', "\u201c": '"', "\u2033": '"'})


COLORS = [(20, 110, 200), (200, 60, 40), (30, 140, 70), (150, 60, 170), (210, 130, 0), (0, 140, 150), (110, 80, 50), (230, 80, 150), (90, 110, 130)]


class TakeoffError(ValueError):
    pass


def _fraction(text):
    total = 0.0
    for part in re.sub(r"\s*/\s*", "/", text).split():
        a, _, b = part.partition("/")
        total += float(a) / float(b) if b else float(a)
    return total


def parse_feet(text):
    """12'-6 1/2" becomes 12.5417. Returns None if it is not one whole dimension."""
    m = DIM.fullmatch(text.strip().translate(PRIMES))
    if not m:
        return None
    ft, inch, a, b = m.groups()
    return int(ft) + (int(inch or 0) + (int(a) / int(b) if b and int(b) else 0)) / 12


class Sheet:
    def __init__(self, pdf_path, page_number):
        with pdfplumber.open(pdf_path) as pdf:
            if not 1 <= page_number <= len(pdf.pages):
                raise TakeoffError(f"page {page_number} is not in this file")
            page = pdf.pages[page_number - 1]
            x0, top = page.bbox[0], page.bbox[1]
            self.width, self.height = float(page.width), float(page.height)
            self.text = (page.extract_text() or "").translate(PRIMES).replace("''", '"')
            self.words = [{**w, "text": w["text"].translate(PRIMES), "x0": w["x0"] - x0, "x1": w["x1"] - x0, "top": w["top"] - top, "bottom": w["bottom"] - top}
                          for w in page.extract_words(keep_blank_chars=True, x_tolerance=6, extra_attrs=["upright"])]
            self._long = None
            self.rounds = []  # (x0, top, x1, bottom, stroke color) of round closed curves
            self.segments = []  # (x1, y1, x2, y2, stroke color)
            for o in page.lines + page.curves + page.rects:
                pts = [(float(x) - x0, float(y) - top) for x, y in o.get("pts", [])]
                if o["object_type"] == "rect":
                    a, b, c, d = o["x0"] - x0, o["top"] - top, o["x1"] - x0, o["bottom"] - top
                    pts = [(a, b), (c, b), (c, d), (a, d), (a, b)]
                color = o.get("stroking_color") if o.get("stroke", True) else o.get("non_stroking_color")
                color = tuple(round(float(v), 2) for v in color) if isinstance(color, (tuple, list)) and all(isinstance(v, (int, float)) for v in color) else None
                if len(pts) >= 5 and math.dist(pts[0], pts[-1]) < 1 and o["object_type"] == "curve":
                    xs, ys = [q[0] for q in pts], [q[1] for q in pts]
                    w, h = max(xs) - min(xs), max(ys) - min(ys)
                    if w and h and .9 < w / h < 1.1:
                        self.rounds.append((min(xs), min(ys), max(xs), max(ys), color))
                self.segments += [(*p, *q, color) for p, q in zip(pts, pts[1:]) if p != q]
        if len(self.segments) < 50:
            raise TakeoffError("this page has almost no vector linework. It is probably a scan, which this release cannot measure.")

    # ---- scale ----
    def stated_scales(self):
        return sorted({_fraction(m) * 72 for m in SCALE.findall(self.text)})

    def _dimension_spans(self, search=22):
        """For each printed dimension, the lengths of dimension lines drawn beside or around it."""
        flat = [(min(x1, x2), max(x1, x2), (y1 + y2) / 2) for x1, y1, x2, y2, _ in self.segments if abs(y1 - y2) < .6]
        upright = [(min(y1, y2), max(y1, y2), (x1 + x2) / 2) for x1, y1, x2, y2, _ in self.segments if abs(x1 - x2) < .6]
        out = []
        for w in self.words:
            raw = (w["text"] if w["upright"] else w["text"][::-1]).strip()
            ft = parse_feet(raw)
            if not ft or ft < 3:
                continue
            cx, cy = (w["x0"] + w["x1"]) / 2, (w["top"] + w["bottom"]) / 2
            along, across = (cx, cy) if w["upright"] else (cy, cx)
            half = ((w["x1"] - w["x0"]) if w["upright"] else (w["bottom"] - w["top"])) / 2
            near = [t for t in (flat if w["upright"] else upright) if abs(t[2] - across) < search]
            spans = {round(b - a, 2) for a, b, _ in near if a - 5 <= along <= b + 5}
            # a dimension line is often broken in two around its text
            left = [t for t in near if t[1] <= along and along - t[1] < half + 12]
            right = [t for t in near if t[0] >= along and t[0] - along < half + 12]
            spans |= {round(q[1] - p[0], 2) for p in left for q in right if abs(p[2] - q[2]) < .6}
            spans = {x for x in spans if x > 6}
            if spans:
                out.append((raw, ft, spans))
        return out

    def dimension_scale(self, near=None, reach=20):
        """Fit: drawn length = points per foot x printed feet + overhang past the ticks.

        The overhang is shared by every dimension on a sheet. Only fits supported by at least
        three different lengths count, so repeated or lucky matches cannot verify a scale.
        """
        dims = self._dimension_spans()
        flat = [(i, raw, ft, x) for i, (raw, ft, sp) in enumerate(dims) for x in sp]
        fits = set()
        if near:
            fits = {(near, round(x - near * ft, 1)) for _, _, ft, x in flat}
        else:
            for i, _, f1, x1 in flat:
                fits.add((round(x1 / f1, 3), 0.0))
                fits |= {(round((x2 - x1) / (f2 - f1), 3), round(x1 - (x2 - x1) / (f2 - f1) * f1, 1))
                         for j, _, f2, x2 in flat if j > i and f2 - f1 >= 3 or j > i and f1 - f2 >= 3}
        best = (0, None, [])
        for v, k in fits:
            if not (3 < v < 80 and -.6 <= k <= reach):
                continue
            hit = {}
            for i, raw, ft, x in flat:
                if abs(x - v * ft - k) <= max(.9, .004 * x):
                    hit[i] = (raw, ft, x)
            sizes = {h[1] for h in hit.values()}
            if len(sizes) >= 3 and max(sizes) - min(sizes) < 3 and abs(k) > 1:
                continue  # near-equal lengths cannot separate the scale from an overhang
            if len(hit) > best[0] and len(sizes) >= 3:
                best = (len(hit), v, [(h[0], h[1], h[2]) for h in hit.values()])
        slope = best[1]
        if best[2]:  # least squares over the agreeing dimensions
            n = len(best[2])
            mf, mx = sum(h[1] for h in best[2]) / n, sum(h[2] for h in best[2]) / n
            wide = max(h[1] for h in best[2]) - min(h[1] for h in best[2]) >= 3
            slope = mx / mf if not wide else sum((h[1] - mf) * (h[2] - mx) for h in best[2]) / sum((h[1] - mf) ** 2 for h in best[2])
        return {"points_per_foot": slope, "matched": best[0], "tried": len(dims), "matches": best[2]}

    def check_scale(self, stated=None, need=3):
        """Compare the stated scale with the printed dimensions. Never guess when they disagree."""
        options = [stated * 72] if stated else self.stated_scales()
        if not options:
            raise TakeoffError("no scale found on this sheet. Pass the stated scale.")
        tests = {o: self.dimension_scale(near=o) for o in options}
        ppf = max(options, key=lambda o: tests[o]["matched"])
        if len(options) > 1 and tests[ppf]["matched"] < need:
            raise TakeoffError("more than one scale on this sheet. Pass the scale for this view.")
        here, free = tests[ppf], self.dimension_scale()
        if here["matched"] >= need and here["matched"] >= .5 * free["matched"] and abs(here["points_per_foot"] / ppf - 1) <= .01:
            state, dims = "verified", here
        elif free["matched"] >= need and free["matched"] >= .5 * free["tried"]:
            state, dims = "conflict", free
        else:
            state, dims = "unverified", here
        gap = dims["points_per_foot"] / ppf - 1 if dims["points_per_foot"] else None
        return {"points_per_foot": ppf, "state": state, "dimensions_matched": dims["matched"],
                "dimensions_tried": dims["tried"], "difference": gap, "examples": [m[0] for m in dims["matches"]][:6]}

    # ---- geometry ----
    def _fit_edge(self, p, q, ppf, reach, pad=0.0, side=0, wall_ft=.45):
        """Find the drawn line, at any angle, that a rough edge was meant to follow."""
        L = math.dist(p, q)
        ux, uy = (q[0] - p[0]) / L, (q[1] - p[1]) / L
        found = []
        if self._long is None or self._long[0] != ppf:
            self._long = (ppf, [(*g[:4], math.dist(g[:2], g[2:4])) for g in self.segments if math.dist(g[:2], g[2:4]) >= .75 * ppf])
        for x1, y1, x2, y2, n in self._long[1]:
            if abs((x2 - x1) * uy - (y2 - y1) * ux) > .05 * n:
                continue
            t1, t2 = sorted(((x1 - p[0]) * ux + (y1 - p[1]) * uy, (x2 - p[0]) * ux + (y2 - p[1]) * uy))
            overlap = min(t2, L + pad) - max(t1, -pad)
            off = ((x1 + x2) / 2 - p[0]) * uy - ((y1 + y2) / 2 - p[1]) * ux
            if overlap > 0 and abs(off) <= reach:
                found.append((abs(off), overlap, n, (x1, y1, x2, y2), off, max(t1, 0), min(t2, L)))
        if side:  # choose a wall face by rule, not by where the rough point fell
            solid = []
            for f in found:
                spans = sorted((g[5], g[6]) for g in found if abs(g[4] - f[4]) < .04 * ppf)
                covered, at = 0, -1e9
                for a, b in spans:
                    covered, at = covered + max(0, b - max(a, at)), max(at, b)
                if covered >= .5 * L:
                    solid.append(f)
            if solid:
                at = min(solid, key=lambda f: (round(f[0], 1), -f[2]))[4]  # nearest line, then the far face of that wall
                wall = [f for f in solid if -.04 * ppf <= (f[4] - at) * side <= wall_ft * ppf]
                edge = max(f[4] * side for f in wall)
                return max((f for f in wall if f[4] * side > edge - .04 * ppf), key=lambda f: f[2])[3]
        need = min(.2 * L, 4 * ppf)
        best = None
        for f in found:
            covered = sum(g[1] for g in found if abs(g[4] - f[4]) < .04 * ppf)
            if covered >= need and (best is None or (round(f[0], 1), -f[2]) < (round(best[0], 1), -best[2])):
                best = f
        return best[3] if best else None

    def snap_path(self, path, ppf, within_ft=0.6, closed=True, face=None, wall_ft=.45):
        """Replace a rough outline with one built from drawn lines. Returns points and unsnapped edges."""
        n, reach = len(path), within_ft * ppf
        pairs = [(path[i], path[(i + 1) % n]) for i in range(n if closed else n - 1)]
        side = 0
        if face and closed:
            turn = sum(p[0] * q[1] - q[0] * p[1] for p, q in pairs)
            side = (1 if turn > 0 else -1) * (1 if face == "outer" else -1)
        fitted = [self._fit_edge(p, q, ppf, reach, side=side, wall_ft=wall_ft) for p, q in pairs]
        missed = [i + 1 for i, f in enumerate(fitted) if f is None]
        edges = [f or (*p, *q) for f, (p, q) in zip(fitted, pairs)]

        def cross(e, f):
            (a, b, c, d), (g, h, i, j) = e, f
            den = (a - c) * (h - j) - (b - d) * (g - i)
            if abs(den) < 1e-6 * math.dist(e[:2], e[2:]) * math.dist(f[:2], f[2:]) + 1e-9:
                return None
            m, k = a * d - b * c, g * j - h * i
            return ((m * (g - i) - (a - c) * k) / den, (m * (h - j) - (b - d) * k) / den)

        def end(point, edge, other):
            """An open end stops at a drawn line that crosses it, or at the rough point."""
            L = math.dist(point, other)
            nx, ny = -(other[1] - point[1]) / L * ppf, (other[0] - point[0]) / L * ppf
            stop = self._fit_edge((point[0] - nx, point[1] - ny), (point[0] + nx, point[1] + ny), ppf, reach)
            if stop is None:  # no crossing line, so use the drawn line's own end if it is close
                tip = min((edge[:2], edge[2:]), key=lambda e: math.dist(e, point))
                if math.dist(tip, point) <= 1.5 * reach:
                    return tip
                missed.append("end")
            return cross(edge, stop or (point[0] - nx, point[1] - ny, point[0] + nx, point[1] + ny)) or point

        out = []
        for i, rough in enumerate(path):
            if not closed and i == 0:
                out.append(end(rough, edges[0], path[1]))
            elif not closed and i == n - 1:
                out.append(end(rough, edges[-1], path[-2]))
            else:
                c = cross(edges[i - 1], edges[i])
                if c is None or math.dist(c, rough) > 3 * reach:
                    missed.append(f"corner {i + 1}")
                    c = rough
                out.append(c)
        return out, missed

    def symbols(self, size_ft, ppf, color=None, tolerance=.15, inside=None):
        """Centers of closed round symbols of one drawn size, duplicates removed."""
        got = []
        for o in self.rounds:
            d = (o[2] - o[0] + o[3] - o[1]) / 2 / ppf
            if abs(d - size_ft) > tolerance * size_ft or color and (o[4] is None or any(abs(a - b) > .03 for a, b in zip(o[4], color))):
                continue
            c = ((o[0] + o[2]) / 2, (o[1] + o[3]) / 2)
            if inside and not Polygon(inside).contains(Point(c)):
                continue
            if all(math.dist(c, g) > .5 * d * ppf for g in got):
                got.append(c)
        return got

    def hatch(self, color, ppf, gap_ft=0.75, min_sf=4, tolerance=.03):
        """Areas covered by hatch lines of one color."""
        segs = [LineString([s[:2], s[2:4]]) for s in self.segments
                if s[4] and len(s[4]) == len(color) and all(abs(a - b) <= tolerance for a, b in zip(s[4], color))]
        if not segs:
            raise TakeoffError(f"no linework in color {color}")
        r = gap_ft * ppf
        shape = unary_union([s.buffer(r) for s in segs]).buffer(-r, join_style=2)
        parts = list(getattr(shape, "geoms", [shape]))
        return sorted((p for p in parts if p.area / ppf ** 2 >= min_sf), key=lambda p: -p.area)


def _spread(sheet, reg, ppf, qty, slip_ft=.25):
    """How much the answer moves when the rough points move. A stable outline does not move."""
    worst = 0
    for dx, dy, grow in ((1, 1, 0), (-1, -1, 0), (0, 0, 1), (0, 0, -1)):
        total = 0
        for path in reg["paths"]:
            cx, cy = sum(p[0] for p in path) / len(path), sum(p[1] for p in path) / len(path)
            m = slip_ft * ppf
            moved = [(x + m * (dx or grow * (1 if x > cx else -1)), y + m * (dy or grow * (1 if y > cy else -1))) for x, y in path]
            pts, _ = sheet.snap_path(moved, ppf, reg.get("snap_ft", .6), reg["kind"] == "area", reg.get("face"), reg.get("wall_ft", .45))
            total += Polygon(pts).area / ppf ** 2 if reg["kind"] == "area" else LineString(pts).length / ppf
        worst = max(worst, abs(total / qty - 1) if qty else 0)
    return worst


def measure(sheet, spec):
    """spec: {"scale": optional inches per foot, "regions": [{"item_id", "kind", ...}]}"""
    scale = sheet.check_scale(spec.get("scale"))
    if spec.get("known_lengths"):  # for sheets with few printed dimensions: a length taken from CAD or a survey
        ppf0 = scale["points_per_foot"]
        gaps = [LineString(sheet.snap_path([k["from"], k["to"]], ppf0, closed=False)[0]).length / ppf0 / k["ft"] - 1 for k in spec["known_lengths"]]
        worst = max(gaps, key=abs)
        if abs(worst) > .01:
            raise TakeoffError(f"a known length and the drawing scale differ by {worst:+.1%}. Nothing was measured.")
        if scale["state"] == "unverified":
            scale.update(state="verified", difference=worst, known_lengths=len(gaps), source=", ".join(sorted({k.get("source", "given") for k in spec["known_lengths"]})))
    if scale["state"] == "conflict":
        raise TakeoffError(f"stated scale and printed dimensions differ by {scale['difference']:+.1%}. Nothing was measured.")
    ppf, out = scale["points_per_foot"], []
    for reg in spec["regions"]:
        kind, notes, shapes = reg["kind"], [], []
        if kind == "hatch":
            shapes = sheet.hatch(reg["color"], ppf, reg.get("gap_ft", .75), reg.get("min_sf", 4))
            for pt in reg.get("exclude", []):
                shapes = [s for s in shapes if not s.buffer(1).contains(Point(pt))]
            if reg.get("pick"):
                shapes = [s for s in shapes if any(s.buffer(1).contains(Point(p)) for p in reg["pick"])]
            clip = [Polygon(c) for c in reg.get("clip_out", [])]
            shapes = [s.difference(unary_union(clip)) for s in shapes] if clip else shapes
            if reg.get("add"):  # floor under equipment, when the owner's rule is to include it
                whole = unary_union([*shapes, *(Polygon(c) for c in reg["add"])])
                shapes = list(getattr(whole, "geoms", [whole]))
            else:
                notes.append("floor hidden under equipment is not counted")
            qty, unit = sum(s.area for s in shapes) / ppf ** 2, "sf"
        elif kind in ("area", "length"):
            paths = []
            for k, path in enumerate(reg["paths"], 1):
                if reg.get("snap", True):
                    path, missed = sheet.snap_path(path, ppf, reg.get("snap_ft", .6), kind == "area", reg.get("face"), reg.get("wall_ft", .45))
                    if missed:
                        notes.append(f"outline {k}: no drawn line found for {', '.join('edge ' + str(m) if isinstance(m, int) else m for m in missed)}")
                paths.append(path)
            if not reg.get("snap", True):
                notes.append("outline placed by eye, not tied to drawn lines")
            if kind == "area":
                shapes = [Polygon(p) for p in paths]
                if not all(s.is_valid for s in shapes):
                    raise TakeoffError(f"{reg['item_id']}: the outline crosses itself")
                qty, unit = sum(s.area for s in shapes) / ppf ** 2, "sf"
            else:
                shapes = [LineString(p) for p in paths]
                qty, unit = sum(s.length for s in shapes) / ppf, "lf"
        elif kind == "count":
            at = sheet.symbols(reg["size_ft"], ppf, reg.get("color"), inside=reg.get("inside"))
            shapes, qty, unit = [Point(c).buffer(ppf * reg["size_ft"]) for c in at], len(at), "ea"
        else:
            raise TakeoffError(f"unknown kind '{kind}'")
        if reg.get("printed_ft") and kind == "area":
            xs, ys = [c for s in shapes for c in s.bounds[::2]], [c for s in shapes for c in s.bounds[1::2]]
            got = sorted(((max(xs) - min(xs)) / ppf, (max(ys) - min(ys)) / ppf))
            want = sorted(parse_feet(v) if isinstance(v, str) else v for v in reg["printed_ft"])
            if any(abs(a - b) > .01 * b for a, b in zip(got, want)):
                notes.append(f"measures {got[0]:.1f} x {got[1]:.1f} ft but the sheet prints {want[0]:.1f} x {want[1]:.1f} ft. Check the outline")
        spread = _spread(sheet, reg, ppf, qty) if kind in ("area", "length") and reg.get("snap", True) else 0
        if spread > .01:
            notes.append(f"moving the rough outline 3 in. changes this by up to {spread:.1%}. Check the marked-up line")
        if scale["state"] != "verified":
            notes.append("scale not verified against printed dimensions")
        out.append({"item_id": reg["item_id"], "qty": round(qty, 1), "unit": unit, "kind": kind, "label": reg.get("label", ""), "rule": reg.get("rule", ""),
                    "status": reg.get("status", "unclear"), "sheet": reg.get("sheet", spec.get("sheet", "")), "area": reg.get("area", ""),
                    "confidence": "medium" if notes or kind == "hatch" else "high", "notes": "; ".join(notes), "shapes": shapes})
    return {"scale": scale, "results": out}


def markup(pdf_path, page_number, result, out_path, dpi=110, legend=True, view=None):
    """Draw every measured shape on the sheet so a person can check it."""
    import pypdfium2
    from PIL import Image, ImageDraw

    k = dpi / 72
    doc = pypdfium2.PdfDocument(pdf_path)
    base = doc[page_number - 1].render(scale=k).to_pil().convert("RGBA")
    doc.close()  # Windows keeps the file locked until this is closed
    colors = COLORS
    layer = Image.new("RGBA", base.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    for i, r in enumerate(result["results"]):
        c = colors[i % len(colors)]
        for s in r["shapes"]:
            for g in getattr(s, "geoms", [s]):
                if g.is_empty:
                    continue
                rings = [g.exterior, *g.interiors] if g.geom_type == "Polygon" else [g]
                rings = [[(x * k, y * k) for x, y in q.coords] for q in rings]
                if g.geom_type == "Polygon":
                    mask = Image.new("L", base.size, 0)
                    m = ImageDraw.Draw(mask)
                    for n, q in enumerate(rings):
                        m.polygon(q, fill=0 if n else 45)
                    layer.paste(Image.new("RGBA", base.size, c + (45,)), (0, 0), mask.point(lambda v: 255 if v else 0))
                for q in rings:
                    d.line(q, fill=c + (255,), width=5)
        if not legend:
            continue
        d.rectangle([20, 20 + i * 26, 40, 40 + i * 26], fill=c + (255,))
        d.text((48, 22 + i * 26), f"{r['item_id']}: {r['qty']:,.1f} {r['unit']} ({r['confidence']})", fill=(0, 0, 0, 255), font_size=18)
    out = Image.alpha_composite(base, layer).convert("RGB")
    if view:  # crop to the plan so it prints larger
        out = out.crop([int(v * k) for v in view])
    out.save(out_path)


def run(pdf_path, page_number, regions_path, image_path=None):
    with open(regions_path, encoding="utf-8-sig") as fh:
        spec = json.load(fh)
    res = measure(Sheet(pdf_path, page_number), spec)
    if image_path:
        markup(pdf_path, page_number, res, image_path)
    return res
