# scope2cost

Created by **Himanshu Kondlekar**.

Early construction cost estimates for owners with repeat building programs. An LLM reads and classifies the scope; tested code does the pricing.

**Status: v0.8.0, pre-release.** Licensed under Apache 2.0.

## Purpose
Building owners often commit to a project before they have a reliable cost. This project develops an open, repeatable way to get that cost early in design, so owners can decide sooner and with fewer surprises. Every quantity and price can be traced and checked.

## Accuracy
The test method is set out in [VALIDATION.md](VALIDATION.md). Results are posted there as tests are completed, including misses. Do not assume an accuracy level beyond those results.

Works for any repeat program, such as retail, clinics, branches, schools or offices. You bring your own items, rates and drawings.

## Set up
1. Put the `scope2cost` folder in your AI tool's skills folder, if it supports `SKILL.md`. You can also run it from a terminal.
2. Copy `examples/blank_pack` to a private folder outside this repository, and add your items and rates.
3. Ask your AI tool to estimate a project with that pack.

## Try the invented sample
```
pip install openpyxl pdfplumber shapely pypdfium2 pillow reportlab
cd scope2cost
PYTHONPATH=scripts python3 -m scope2cost check examples/library_program examples/maple_branch
PYTHONPATH=scripts python3 -m scope2cost estimate examples/library_program examples/maple_branch 
PYTHONPATH=scripts python3 -m scope2cost takeoff examples/maple_branch/plan.pdf 1 examples/maple_branch/regions.json
python3 tests/test_engine.py
python3 tests/test_takeoff.py
```
On Windows PowerShell, run `$env:PYTHONPATH="scripts"` first, then use `python` in place of `PYTHONPATH=scripts python3`.

## What it does
- Measures areas, lengths, hatched zones and round symbols on vector PDFs, and draws them on the sheet for review
- Checks the drawing scale against printed dimensions and stops if they disagree
- Flags usual scope that is missing, with a suggested quantity from past projects, shown apart from confirmed scope
- Adjusts past unit rates for location, labor type and date
- Prices labor-heavy items, such as weekly site management, only from past projects with the same labor type
- Moves repair prices up or down for a building in poor or good condition
- Handles scope with several price levels, such as lighting that is reworked, upgraded or replaced, and flags more than one
- Leads with a planning total: confirmed scope, usual scope not drawn, and a likely share of open scope
- Prices the whole floor, and shows the possible saving when part of it is marked to stay as is
- Prices each item at the 25th, 50th and 75th percentile
- Leaves out existing, landlord and vendor scope, and shows unclear scope separately
- Flags double counts, missing scope, untraced quantities, unit mismatches and thin or old rates
- Keeps contingency on its own line
- Ties approval to the exact inputs
- Writes a PDF estimate and a matching Excel file by division and section, plus a marked-up takeoff sheet
- Keeps rate history and settings in your private pack. The estimate shows only the unit rate used on each line

## Take part
Estimators, owners and researchers are welcome to try it and report what happened. See [CONTRIBUTING.md](CONTRIBUTING.md). Changes are listed in [CHANGELOG.md](CHANGELOG.md).

## Not built yet
CAD files, scanned drawings, vendor price import and rebenchmarking.

## Takeoff limits
A person or an LLM must point to each area. Hatched zones leave out floor hidden under equipment unless you add it. Symbol counting works only for round symbols of one drawn size and color.

The sample places, projects and rates are made up. Do not use them for real work.

## Before you rely on an estimate
This is an early budgeting tool. It does not replace a professional estimator, contractor pricing or design review. A qualified person should check every estimate before a decision is made on it.

## Privacy
Never commit a program pack, real drawings or vendor prices. Keep them in a private folder outside this repository.

## License and credit
Copyright 2026 Himanshu Kondlekar. Licensed under the [Apache License 2.0](LICENSE). If you share this code or a modified version, keep the copyright notice, the license and the [NOTICE](NOTICE) file, and say what you changed.
