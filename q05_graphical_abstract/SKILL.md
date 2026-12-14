---
name: graphical-abstract-skill
description: Generate or source-edit publication-ready scientific Graphical Abstracts (4-element Problem-Method-Results-Conclusion visual narrative) as editable SVG, PDF, and 300 DPI PNG with strict vertical layout budgeting and grounded provenance.
---

# Scientific Graphical Abstract Skill (`graphical-abstract-skill`)

Create journal-grade, high-impact **Graphical Abstracts** structured around a crisp 4-element narrative (**01 Problem → 02 Method → 03 Core Results → 04 Conclusion / Impact**), or apply **geometry-preserving edits** to an existing SVG.

## Exact 3-Step Pipeline (Run in Order)

### Step 1 — Intake & Source Extraction
Inspect `/input/case.json`, `task.md`, source papers (PDF/MD/TEX), CSV tables, and any existing SVG:
```bash
python3 scripts/intake.py --case-json /input/case.json --out /app/work/intake.json
```
Read `/app/work/intake.json`:
- If an editable `.svg` is supplied in `/input/`, use `--mode edit` to preserve geometry unless a full redesign is requested.
- Otherwise, distill the manuscript into `/app/work/spec.json` (see `references/schema.md` and `assets/example_spec.json`). Keep every panel scannable (short labels, real quantitative numbers, zero fabricated metrics).

### Step 2 — Generate or Edit Editable SVG
**Generate Mode** (supports `--data-csv` to bind CSV data directly into `bar_chart`):
```bash
python3 scripts/build_or_edit.py --mode generate \
  --spec /app/work/spec.json \
  --out-svg /app/output/figure.svg \
  --out-trace /app/work/traceability_map.json
```
**Edit Mode** (geometry-invariant DOM editing):
```bash
python3 scripts/build_or_edit.py --mode edit \
  --in-svg /input/<source>.svg \
  --patch /app/work/patch.json \
  --out-svg /app/output/figure.svg \
  --out-changes /app/work/change_records.json
```

### Step 3 — Audit, Multi-Backend Render & Package Harbor Outputs
```bash
python3 scripts/verify_and_package.py \
  --case-json /input/case.json \
  --svg /app/output/figure.svg \
  --out-pdf /app/output/figure.pdf \
  --out-png /app/output/figure.png \
  --trace /app/work/traceability_map.json \
  --out-result /app/output/result.json
```
Check the JSON summary:
- Confirm `audit_passed: true`, zero `issues`, and non-blank PNG/PDF renders.
- Visually inspect `/app/output/figure.png` if available to confirm clean whitespace, readable numbers, and zero overlap.
- Ensure `/app/output/result.json` includes every field in `/input/case.json` `output_contract`.

## Visual Craft Rules
- **Layouts**: `horizontal_4panel` (default for 4-step narrative), `horizontal_3panel`, `grid_2x2`, `hero_top_bottom`.
- **Visual Density**: Prefer structured modules (`entity_flow`, `bar_chart`, `line_chart`, `comparison_table`, `kpi_cards`, `scale_bar`) over dense prose; keep bullets concise (<=3 per panel when combined with charts/tables).
- **Clean Canvas**: Never place debug badges or internal metadata pills on the visible figure; match the input language automatically.
