# Copyright 2026 Himanshu Kondlekar
# SPDX-License-Identifier: Apache-2.0
import json, shutil, sys, tempfile, unittest
from decimal import Decimal as D
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from scope2cost import approval
from scope2cost.cli import build, main
from scope2cost.formula import evaluate
from scope2cost.pack import PackError
from scope2cost.pricing import percentile

ITEMS = "item_id,division,section,name,unit\nA,Fin,1,Thing,sf\nB,Fin,2,Other,ea\n"
RATES = "item_id,unit_rate,unit,project,location,labor,date,source,includes_contingency\n"
QTY = "item_id,qty,unit,status,basis,sheet,area,formula,note,confidence,override_rate\n"


class Case(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.d)
        self.cfg = {"program": "t", "location_index": {"X": 1.0, "Y": 1.2}, "labor_index": {"o": 1.0, "u": 1.5},
                    "annual_escalation": 0.0, "markups": [{"name": "m1", "pct": .1}, {"name": "m2", "pct": .1}]}
        self.info = {"name": "p", "location": "X", "labor": "o", "estimate_date": "2026-01-01", "stage": "s",
                     "area_basis": "gross", "areas": {"gross": 100}}

    def run_it(self, rates, qty, items=ITEMS):
        for n, t in (("pack.json", json.dumps(self.cfg)), ("items.csv", items), ("rates.csv", RATES + rates),
                     ("project.json", json.dumps(self.info)), ("quantities.csv", QTY + qty)):
            (self.d / n).write_text(t)
        return build(self.d, self.d)

    def has(self, flags, level, text):
        self.assertTrue(any(f["level"] == level and text in f["message"] for f in flags), flags)

    def test_percentile_matches_excel_inc(self):
        self.assertAlmostEqual(percentile([1, 2, 3, 4], .25), 1.75)
        self.assertEqual(percentile([7], .75), 7)

    def test_total_and_compounding_markups(self):
        _, _, e, _ = self.run_it("A,10,sf,p1,X,o,2025-01-01,rom,no\n", "A,100,sf,new,measured,A1,,,,,\n")
        self.assertEqual(e["direct"]["expected"], D("1000.00"))
        self.assertEqual(e["total"]["expected"], D("1210.00"))

    def test_location_labor_and_time(self):
        self.cfg["annual_escalation"] = .10
        self.info["estimate_date"] = "2026-01-01"
        _, _, e, _ = self.run_it("A,18,sf,p1,Y,u,2025-01-01,rom,no\n", "A,1,sf,new,measured,A1,,,,,\n")
        self.assertAlmostEqual(float(e["lines"][0]["rate"]["expected"]), 11.0, places=2)

    def test_contingency_rate_left_out_and_separate_line(self):
        self.info["contingency_pct"] = .2
        _, _, e, f = self.run_it("A,10,sf,p1,X,o,2025-01-01,rom,no\nA,99,sf,p2,X,o,2025-01-01,rom,yes\n", "A,10,sf,new,measured,A1,,,,,\n")
        self.assertEqual(e["direct"]["expected"], D("100.00"))
        self.assertEqual(e["contingency"]["expected"], D("24.20"))
        self.has(f, "info", "contingency is inside")

    def test_only_new_work_is_in_total(self):
        r = "A,10,sf,p1,X,o,2025-01-01,rom,no\nB,5,ea,p1,X,o,2025-01-01,rom,no\n"
        for state in ("existing", "landlord", "owner_vendor", "unclear"):
            _, _, e, f = self.run_it(r, f"A,10,sf,new,measured,A1,,,,,\nB,4,ea,{state},counted,A1,,,,,9\n")
            self.assertEqual(e["direct"]["expected"], D("100.00"), state)
            if state == "existing":
                self.has(f, "error", "existing to remain but carries a rate")
            if state == "unclear":
                self.assertEqual(e["unresolved"]["expected"], D("36.00"))

    def test_unit_mismatch_and_missing_rate_are_errors(self):
        _, _, e, f = self.run_it("A,10,sf,p1,X,o,2025-01-01,rom,no\n", "A,10,lf,new,measured,A1,,,,,\nB,1,ea,new,counted,A1,,,,,\n")
        self.assertEqual(e["direct"]["expected"], 0)
        self.has(f, "error", "Not priced"); self.has(f, "error", "no usable rate")

    def test_duplicates_and_untraced_quantity(self):
        _, _, _, f = self.run_it("A,10,sf,p1,X,o,2025-01-01,rom,no\n", "A,10,sf,new,measured,A1,,,,,\nA,10,sf,new,measured,,,,,,\n")
        self.has(f, "error", "priced more than once"); self.has(f, "error", "no drawing sheet")

    def test_same_name_under_two_items(self):
        items = "item_id,division,section,name,unit\nA,Floor,1,Wash finish,sf\nB,Paint,2,wash finish,sf\n"
        r = "A,1,sf,p,X,o,2025-01-01,rom,no\nB,1,sf,p,X,o,2025-01-01,rom,no\n"
        _, _, _, f = self.run_it(r, "A,1,sf,new,measured,A1,,,,,\nB,1,sf,new,measured,A1,,,,,\n", items)
        self.has(f, "warning", "Possible double count")

    def test_derived_quantity(self):
        self.info["settings"] = {"per_ton": 40, "keep": 1}
        _, _, e, _ = self.run_it("B,10,ea,p1,X,o,2025-01-01,rom,no\n", "B,,ea,new,derived,,,ceil(area_gross / per_ton) - keep,,,\n")
        self.assertEqual(e["lines"][0]["qty"], 2)

    def test_formula_is_safe(self):
        self.assertEqual(evaluate("max(2, 3) * -1", {}), -3)
        for bad in ("__import__('os')", "a.b", "2**9", "1/0", "x", "[1]"):
            with self.assertRaises(ValueError):
                evaluate(bad, {})

    def test_bad_input_is_rejected(self):
        for q in ("Z,1,sf,new,measured,A1,,,,,\n", "A,-1,sf,new,measured,A1,,,,,\n", "A,nan,sf,new,measured,A1,,,,,\n", "A,1,sf,maybe,measured,A1,,,,,\n"):
            with self.assertRaises(PackError):
                self.run_it("A,10,sf,p1,X,o,2025-01-01,rom,no\n", q)

    def test_future_rate_not_used(self):
        _, _, _, f = self.run_it("A,10,sf,p1,X,o,2027-01-01,rom,no\n", "A,1,sf,new,measured,A1,,,,,\n")
        self.has(f, "info", "dated after")

    def test_approval_breaks_when_inputs_change(self):
        self.run_it("A,10,sf,p1,X,o,2025-01-01,rom,no\n", "A,10,sf,new,measured,A1,,,,,\n")
        self.assertIn("DRAFT", approval.status(self.d, self.d))
        approval.approve(self.d, self.d, "Reviewer")
        self.assertIn("APPROVED by Reviewer", approval.status(self.d, self.d))
        (self.d / "quantities.csv").write_text(QTY + "A,11,sf,new,measured,A1,,,,,\n")
        self.assertIn("inputs changed", approval.status(self.d, self.d))

    def test_errors_block_approval(self):
        self.run_it("A,10,sf,p1,X,o,2025-01-01,rom,no\n", "A,10,lf,new,measured,A1,,,,,\n")
        self.assertEqual(main(["approve", str(self.d), str(self.d), "--by", "R"]), 1)

    def test_workbook_is_clean_and_text_cannot_become_a_formula(self):
        import openpyxl
        from scope2cost import export
        pk, pr, e, f = self.run_it("A,10,sf,p1,X,o,2025-01-01,rom,no\n", "A,10,sf,new,measured,A1,,,=1+1,,\n")
        export.write(self.d / "x.xlsx", pk, pr, e, f, "DRAFT")
        wb = openpyxl.load_workbook(self.d / "x.xlsx")
        cells = [c for s in wb for row in s.iter_rows() for c in row]
        self.assertFalse([c.coordinate for c in cells if c.value == "'"])
        self.assertEqual(wb["Estimate"]["Q2"].data_type, "s")

    def history(self, rows):
        (self.d / "history.csv").write_text("project,area,item_id,status,qty\n" + rows)

    def test_missing_usual_scope_is_suggested_but_not_in_total(self):
        self.history("".join(f"h{i},{a},B,new,{a // 50}\nh{i},{a},A,new,{a}\n" for i, a in enumerate((100, 200, 300, 400))))
        r = "A,10,sf,p1,X,o,2025-01-01,rom,no\nB,5,ea,p1,X,o,2025-01-01,rom,no\n"
        self.info["areas"] = {"gross": 1000}
        _, _, e, f = self.run_it(r, "A,1000,sf,new,measured,A1,,,,,\n")
        self.assertEqual([(x["item_id"], x["qty"]) for x in e["assumed"]], [("B", 20.0)])
        self.assertEqual(e["direct"]["expected"], D("10000.00"))
        self.assertEqual(e["planning"]["expected"], D("12221.00"))
        self.has(f, "warning", "4 of 4 past projects but missing")
        for q in ("B,,ea,existing,counted,A1", "B,0,ea,existing,counted,A1", "B,20,ea,new,counted,A1"):
            if q.startswith("B,,"):
                continue
            _, _, e, _ = self.run_it(r, "A,1000,sf,new,measured,A1,,,,,\n" + q + ",,,,,\n")
            self.assertEqual(e["assumed"], [])  # an answer, even "existing", settles it
        _, _, e, _ = self.run_it(r, "A,1000,sf,new,measured,A1,,,,,\nB,0,ea,new,counted,A1,,,,,\n")
        self.assertEqual(len(e["assumed"]), 1)

    def test_planning_total_carries_a_share_of_open_scope(self):
        self.cfg["likely_share"] = {"B": .5}
        r, q = "A,10,sf,p1,X,o,2025-01-01,rom,no\nB,100,ea,p1,X,o,2025-01-01,rom,no\n", "A,10,sf,new,measured,A1,,,,,\nB,4,ea,unclear,counted,A1,,,,,\n"
        _, _, e, _ = self.run_it(r, q)
        self.assertEqual(e["total"]["expected"], D("121.00"))
        self.assertEqual(e["planning"]["expected"], D("363.00"))
        self.assertEqual((e["planning_cases"]["none"], e["planning_cases"]["all"]), (D("121.00"), D("605.00")))
        self.cfg["likely_share"] = {}
        self.assertEqual(self.run_it(r, q)[2]["planning"]["expected"], D("121.00"))
        self.cfg["likely_share"] = {"B": 1.5}
        with self.assertRaises(PackError):
            self.run_it(r, q)

    def test_fixed_scope_does_not_grow_with_area_and_rare_scope_is_ignored(self):
        self.history("".join(f"h{i},{a},B,new,2\n" for i, a in enumerate((100, 200, 300, 400))) + "h0,100,A,new,50\n")
        self.info["areas"] = {"gross": 1000}
        items = ITEMS + "C,Fin,3,Third,ea\n"
        _, _, e, _ = self.run_it("B,5,ea,p1,X,o,2025-01-01,rom,no\nC,5,ea,p1,X,o,2025-01-01,rom,no\n", "C,1,ea,new,counted,A1,,,,,\n", items)
        self.assertEqual([(x["item_id"], x["qty"]) for x in e["assumed"]], [("B", 2.0)])

    def test_whole_floor_is_priced_and_the_saving_is_shown(self):
        self.info["unused_area"] = 40
        self.cfg["unused_area_items"] = ["A"]
        r = "A,10,sf,p1,X,o,2025-01-01,rom,no\nB,5,ea,p1,X,o,2025-01-01,rom,no\n"
        _, _, e, _ = self.run_it(r, "A,100,sf,new,measured,A1,,,,,\nB,4,ea,new,counted,A1,,,,,\n")
        self.assertEqual(e["planning"]["expected"], D("1234.20"))
        self.assertEqual(e["unused"]["saving"], D("484.00"))
        _, _, e, _ = self.run_it(r, "A,30,sf,new,measured,A1,,,,,\n")  # a small measured zone is not a whole-floor line
        self.assertEqual(e["unused"]["saving"], D("0.00"))
        self.info["unused_area"] = 100
        with self.assertRaises(PackError):
            self.run_it(r, "A,30,sf,new,measured,A1,,,,,\n")

    def test_unusual_quantity_is_flagged(self):
        self.history("".join(f"h{i},{a},A,new,{a}\n" for i, a in enumerate((100, 200, 300, 400))))
        _, _, _, f = self.run_it("A,10,sf,p1,X,o,2025-01-01,rom,no\n", "A,500,sf,new,measured,A1,,,,,\n")
        self.has(f, "warning", "is unusual")

    def test_assumed_row_needs_a_note(self):
        _, _, _, f = self.run_it("A,10,sf,p1,X,o,2025-01-01,rom,no\n", "A,5,sf,new,assumed,,,,,,\n")
        self.has(f, "error", "who accepted")

    def test_deliverables_match_the_engine_and_hide_rate_history(self):
        import openpyxl, pdfplumber
        shutil.copytree(ROOT / "examples/maple_branch", self.d / "p")
        self.assertEqual(main(["estimate", str(ROOT / "examples/library_program"), str(self.d / "p")]), 0)
        _, _, e, _ = build(ROOT / "examples/library_program", self.d / "p")
        with pdfplumber.open(self.d / "p/estimate.pdf") as pdf:
            text = "\n".join(p.extract_text() for p in pdf.pages)
        wb = openpyxl.load_workbook(self.d / "p/estimate.xlsx")
        self.assertEqual(wb.sheetnames, ["Summary", "Detail", "Takeoff", "Open items"])
        cells = " ".join(str(c.value) for s in wb for row in s.iter_rows() for c in row if c.value is not None)
        self.assertIn(f"${e['planning']['expected']:,.0f}", text)
        self.assertIn("scope2cost by Himanshu Kondlekar", text)
        self.assertIn("Himanshu Kondlekar", wb["Summary"].oddFooter.left.text)
        for private in ("Alder Branch", "Birch Branch", "sf_per_ton", "open_shop", "escalation", "median"):
            self.assertNotIn(private, text)
            self.assertNotIn(private, cells)
        self.assertFalse((self.d / "p/estimate_AUDIT_PRIVATE.xlsx").exists())

    def test_site_management_uses_matching_labor(self):
        self.cfg.update(labor_index={"o": 1.0, "u": 1.0}, match_labor=["A"])
        r = "".join(f"A,{v},sf,p{i},X,{l},2025-01-01,rom,no\n" for i, (v, l) in enumerate([(10, "o"), (11, "o"), (12, "o"), (30, "u"), (40, "u")]))
        q = "A,1,sf,new,measured,A1,,,,,\n"
        _, _, e, f = self.run_it(r, q)
        self.assertEqual(e["lines"][0]["rate"]["expected"], D("11.00"))
        self.info["labor"] = "u"  # only two matching rates, so all five are used and it is flagged
        _, _, e, f = self.run_it(r, q)
        self.assertEqual(e["lines"][0]["rate"]["expected"], D("12.00"))
        self.has(f, "warning", "too few past rates")

    def test_building_condition_moves_repairs_only(self):
        self.cfg.update(condition_items=["A"], poor_condition_address=["B"])
        r = "".join(f"A,{v},sf,p{v},X,o,2025-01-01,rom,no\nB,{v},ea,p{v},X,o,2025-01-01,rom,no\n" for v in (1, 2, 3, 4, 5))
        q = "A,1,sf,new,measured,A1,,,,,\n"
        for state, want in ((None, "3.00"), ("average", "3.00"), ("good", "2.00"), ("poor", "4.00")):
            self.info["building_condition"] = state
            _, _, e, f = self.run_it(r, q)
            self.assertEqual(e["lines"][0]["rate"]["expected"], D(want))
            self.assertEqual(round(e["rates"]["B"]["expected"]), 3)
            if state is None:
                self.has(f, "warning", "condition is not set")
        self.has(f, "warning", "poor condition")
        self.info["building_condition"] = "awful"
        with self.assertRaises(PackError):
            self.run_it(r, q)

    def test_choose_one_price_level(self):
        self.cfg["choose_one"] = [["A", "C"]]
        items = ITEMS + "C,Fin,1,Thing upgrade,sf\n"
        self.history("".join(f"h{i},100,A,new,100\n" for i in range(4)))
        r = "A,10,sf,p1,X,o,2025-01-01,rom,no\nC,5,sf,p1,X,o,2025-01-01,rom,no\nB,5,ea,p1,X,o,2025-01-01,rom,no\n"
        _, _, e, f = self.run_it(r, "C,100,sf,new,measured,A1,,,,,\n", items)
        self.assertEqual(e["assumed"], [])  # A is usual scope, but its upgrade level was chosen instead
        self.assertFalse([x for x in f if x["level"] == "error"])
        _, _, _, f = self.run_it(r, "A,100,sf,new,measured,A1,,,,,\nC,100,sf,new,measured,A1,,,,,\n", items)
        self.has(f, "error", "price levels of the same scope")
        _, _, _, f = self.run_it(r, "A,50,sf,new,measured,A1,east,,,,\nC,50,sf,new,measured,A1,west,,,,\n", items)
        self.assertFalse([x for x in f if x["level"] == "error"])
        _, _, _, f = self.run_it(r, "B,1,ea,new,counted,A1,,,,,\n", items)
        self.has(f, "warning", "decision on one of these")

    def test_item_priced_only_when_drawn(self):
        self.cfg["only_if_drawn"] = ["B"]
        self.history("".join(f"h{i},100,B,new,9\n" for i in range(4)))
        r = "A,10,sf,p1,X,o,2025-01-01,rom,no\nB,5,ea,p1,X,o,2025-01-01,rom,no\n"
        _, _, e, _ = self.run_it(r, "A,1,sf,new,measured,A1,,,,,\n")
        self.assertEqual(e["assumed"], [])
        _, _, _, f = self.run_it(r, "B,9,ea,unclear,allowance,,,,,,\n")
        self.has(f, "error", "only when it is drawn")
        _, _, _, f = self.run_it(r, "B,9,ea,new,counted,A1,,,,,\n")
        self.assertFalse([x for x in f if x["level"] == "error"])

    def test_blank_pack_loads(self):
        from scope2cost.pack import load_pack
        self.assertEqual(load_pack(ROOT / "examples/blank_pack")["items"], {})

    def test_sample_runs_without_errors(self):
        _, _, e, f = build(ROOT / "examples/library_program", ROOT / "examples/maple_branch")
        self.assertFalse([x for x in f if x["level"] == "error"])
        self.assertLess(e["total"]["low"], e["total"]["high"])


if __name__ == "__main__":
    unittest.main()
