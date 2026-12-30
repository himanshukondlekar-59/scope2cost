# Copyright 2026 Himanshu Kondlekar
# SPDX-License-Identifier: Apache-2.0
import random, sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "examples")]
from make_sample_plan import build
from scope2cost.takeoff import Sheet, TakeoffError, measure, parse_feet


def X(x, y):
    return [70 + x * 9, 80 + y * 9]


def sheet(**kw):
    with tempfile.TemporaryDirectory() as d:  # Windows cannot reopen a file that is still open
        path = Path(d) / "plan.pdf"
        path.write_bytes(build(**kw))
        return Sheet(str(path), 1)


def area(path, **kw):
    return {"regions": [{"item_id": "A", "kind": "area", "paths": [path], **kw}]}


class Takeoff(unittest.TestCase):
    def test_dimension_text(self):
        self.assertAlmostEqual(parse_feet("12'-6 1/2\""), 12.5417, 3)
        self.assertAlmostEqual(parse_feet("39\u2019 - 3 1/2\u201d"), 39.2917, 3)
        self.assertIsNone(parse_feet("ROOM 101"))

    def test_scale_verified_and_conflict_stops(self):
        self.assertEqual(sheet().check_scale()["state"], "verified")
        bad = sheet(scale_text='1/4" = 1\'-0"')
        self.assertEqual(bad.check_scale()["state"], "conflict")
        with self.assertRaises(TakeoffError):
            measure(bad, area([X(0, 0), X(70, 0), X(70, 50), X(0, 50)]))

    def test_three_similar_dimensions(self):
        self.assertEqual(sheet(short_dims=True).check_scale()["state"], "verified")
        self.assertNotEqual(sheet(short_dims=True, scale_text='3/16" = 1\'-0"').check_scale()["state"], "verified")

    def test_known_length_can_verify_or_stop(self):
        s = sheet()
        s.words = []  # as if nothing were dimensioned
        self.assertEqual(s.check_scale()["state"], "unverified")
        spec = {**area([X(0, 0), X(70, 0), X(70, 50), X(0, 50)]), "known_lengths": [{"from": X(0, 40), "to": X(30, 40), "ft": 30, "source": "CAD"}]}
        self.assertEqual(measure(s, spec)["scale"]["state"], "verified")
        spec["known_lengths"][0]["ft"] = 33
        with self.assertRaises(TakeoffError):
            measure(s, spec)

    def test_rough_outlines_give_the_same_wall_face(self):
        s, rnd = sheet(), random.Random(3)
        for face, want in (("inner", 3500), ("outer", 71 * 51)):
            for _ in range(10):
                p = [X(x + rnd.uniform(-.05, .05), y + rnd.uniform(-.05, .05)) for x, y in ((0, 0), (70, 0), (70, 50), (0, 50))]
                self.assertAlmostEqual(measure(s, area(p, face=face, wall_ft=.6))["results"][0]["qty"], want, delta=1)

    def test_angled_wall(self):
        p = [X(x + .2, y - .1) for x, y in ((0, 0), (70, 0), (70, 30), (50, 50), (0, 50))]
        self.assertAlmostEqual(measure(sheet(angled=True), area(p, face="inner"))["results"][0]["qty"], 3300, delta=2)

    def test_length_count_and_hatch(self):
        r = measure(sheet(), {"regions": [
            {"item_id": "L", "kind": "length", "paths": [[X(.2, 40.1), X(29.8, 39.9)]]},
            {"item_id": "C", "kind": "count", "size_ft": .6, "color": [0, 0, 0]},
            {"item_id": "H", "kind": "hatch", "color": [1, .5, .3]}]})["results"]
        self.assertAlmostEqual(r[0]["qty"], 30, delta=.1)
        self.assertEqual(r[1]["qty"], 5)
        self.assertAlmostEqual(r[2]["qty"], 84, delta=84 * .03)

    def test_hidden_floor_can_be_added_once(self):
        zone = {"item_id": "H", "kind": "hatch", "color": [1, .5, .3]}
        s = sheet()
        before = measure(s, {"regions": [zone]})["results"][0]["qty"]
        after = measure(s, {"regions": [{**zone, "add": [[X(60, 22), X(68, 22), X(68, 28), X(60, 28)]]}]})["results"][0]["qty"]
        self.assertAlmostEqual(after - before, 24, delta=1.5)  # 4 x 6 ft is new, the rest overlaps

    def test_wrong_outline_is_flagged(self):
        r = measure(sheet(), area([X(20, 10), X(45, 10), X(45, 30), X(20, 30)], printed_ft=["30'-0\"", 20]))["results"][0]
        self.assertIn("Check the outline", r["notes"])
        self.assertEqual(r["confidence"], "medium")
        r = measure(sheet(), area([X(2, 2), X(15, 2), X(15, 8), X(2, 8)]))["results"][0]
        self.assertIn("no drawn line found", r["notes"])

    def test_scan_is_refused(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "scan.pdf"
            Image.new("RGB", (200, 200)).save(path)
            with self.assertRaises(TakeoffError):
                Sheet(str(path), 1)


if __name__ == "__main__":
    unittest.main()
