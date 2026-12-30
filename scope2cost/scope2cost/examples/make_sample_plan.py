# Copyright 2026 Himanshu Kondlekar
# SPDX-License-Identifier: Apache-2.0
"""Writes maple_branch/plan.pdf: an invented 70 x 50 ft plan at 1/8 in = 1 ft, with known sizes."""
from pathlib import Path

F = 9  # points per foot
W, H = 792, 612


def build(scale_text='1/8" = 1\'-0"', angled=False, short_dims=False):
    out = []
    X, Y = (lambda ft: 70 + ft * F), (lambda ft: H - 80 - ft * F)  # feet from the building's top-left inside corner

    def line(a, b, c, d, color="0 0 0"):
        out.append(f"{color} RG {X(a):.2f} {Y(b):.2f} m {X(c):.2f} {Y(d):.2f} l S")

    def text(x, y, s):
        s = s.replace("(", "\\(").replace(")", "\\)")
        out.append(f"BT /F1 7 Tf {x:.2f} {y:.2f} Td ({s}) Tj ET")

    outer = [(-.5, -.5), (70.5, -.5), (70.5, 50.5), (-.5, 50.5)]
    inner = [(0, 0), (70, 0), (70, 50), (0, 50)]
    if angled:
        inner = [(0, 0), (70, 0), (70, 30), (50, 50), (0, 50)]
        outer = [(-.5, -.5), (70.5, -.5), (70.5, 30.2), (50.2, 50.5), (-.5, 50.5)]
    for ring in (outer, inner):
        for p, q in zip(ring, ring[1:] + ring[:1]):
            line(*p, *q)
    for a, b, c, d in ((20, 10, 45, 10), (45, 10, 45, 30), (45, 30, 20, 30), (20, 30, 20, 10)):  # 25 x 20 room
        line(a, b, c, d)
    line(0, 40, 30, 40)  # 30 ft partition
    dims = ((0, -3, 70, -3, "70'-0\""), (20, 7, 45, 7, "25'-0\""), (0, 43, 30, 43, "30'-0\""), (50, 20, 62, 20, "12'-0\""))
    if short_dims:  # three nearly equal dimensions, a real case that once broke the scale check
        dims = ((0, 43, 4, 43, "4'-0\""), (10, 43, 14 + 1 / 12 + .02, 43, "4'-1\""), (20, 43, 24.14, 43, "4'-1 11/16\""))
    for a, b, c, d, t in dims:
        line(a, b, c, d)
        text((X(a) + X(c)) / 2 - 9, Y(b) + 3, t)
    n = 0
    while n <= 14 + 6:  # 14 x 6 ft striped zone from (50, 38)
        a, b = min(n, 14), max(0, n - 14)
        c, d = max(0, n - 6), min(n, 6)
        line(50 - 0 + a, 22 + b, 50 + c, 22 + d, "1 0.5 0.3")
        n += .5
    for x, y in ((5, 2), (15, 2), (25, 2), (60, 5), (66, 15)):  # five round symbols, 0.6 ft across
        k, r, cx, cy = .5523, .3 * F, X(x), Y(y)
        out.append(f"0 0 0 RG {cx+r:.2f} {cy:.2f} m {cx+r:.2f} {cy+k*r:.2f} {cx+k*r:.2f} {cy+r:.2f} {cx:.2f} {cy+r:.2f} c "
                   f"{cx-k*r:.2f} {cy+r:.2f} {cx-r:.2f} {cy+k*r:.2f} {cx-r:.2f} {cy:.2f} c {cx-r:.2f} {cy-k*r:.2f} {cx-k*r:.2f} {cy-r:.2f} {cx:.2f} {cy-r:.2f} c "
                   f"{cx+k*r:.2f} {cy-r:.2f} {cx+r:.2f} {cy-k*r:.2f} {cx+r:.2f} {cy:.2f} c h S")
    for i in range(12):  # shelving, so the page looks like a real plan
        line(22 + i * 1.8, 14, 22 + i * 1.8, 26, "0.7 0.7 0.7")
    text(70, 30, f"A-102  INVENTED SAMPLE PLAN  {scale_text}")
    body = "\n".join(out).encode()
    objs = [b"<</Type/Catalog/Pages 2 0 R>>", b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
            f"<</Type/Page/Parent 2 0 R/MediaBox[0 0 {W} {H}]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>".encode(),
            b"<</Length %d>>\nstream\n" % len(body) + body + b"\nendstream", b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>"]
    data, at = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        at.append(len(data))
        data += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    xref = len(data)
    data += b"xref\n0 6\n0000000000 65535 f \n" + b"".join(b"%010d 00000 n \n" % a for a in at)
    return data + b"trailer<</Size 6/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF\n" % xref


if __name__ == "__main__":
    (Path(__file__).parent / "maple_branch" / "plan.pdf").write_bytes(build())
