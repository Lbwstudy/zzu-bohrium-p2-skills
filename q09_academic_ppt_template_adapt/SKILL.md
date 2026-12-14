---
name: academic-ppt-template-adapt-skill
description: Adapt an existing PowerPoint deck or structured academic content onto any frozen .pptx or .potx institutional template while preserving the exact slide master SHA-256, auto-adapting dark header banners, migrating all tables/charts/figures/notes in true slide order, and guaranteeing 0.0 mm title alignment.
---

# Academic PPT Template Adaptation Skill (`academic-ppt-template-adapt-skill`)

Faithfully adapt an existing presentation (Mode A: `--source-pptx`) OR paper/outline content (Mode B: `--spec`) onto a **frozen institutional `.pptx` or `.potx` template** with zero loss of content, zero master corruption, and zero visual contrast defects.

## Exact 3-Step Pipeline (Run in Order)

### Step 1 — Intake & Frozen Template / Source Deck Inspection
Inspect `/input/case.json`, the frozen `.pptx`/`.potx` template (dimensions, theme colors, master SHA-256, dark top header banners), and any source `.pptx` or paper files:
```bash
python3 scripts/intake.py --case-json /input/case.json --work-dir /app/work --out /app/work/intake.json
```
Read `/app/work/intake.json` to identify the exact `--template` path and whether `--source-pptx` (Mode A) or a paper/outline (Mode B -> write `/app/work/content_ir.json`) is provided.

### Step 2 — Adapt Onto Frozen Template (.pptx / .potx)
**Mode A — Source `.pptx` Migration** (preserves all slides in `sldIdLst` order, `<a:tbl>` tables, `<c:chart>` -> tables, aspect-locked figures, and `.rels` speaker notes):
```bash
python3 scripts/build_or_edit.py \
  --template /input/<template.pptx_or_potx> \
  --source-pptx /input/<source.pptx> \
  --out-pptx /app/output/deck.pptx \
  --out-map /app/work/adapt_report.json
```
**Mode B — Structured Content IR Adaptation**:
```bash
python3 scripts/build_or_edit.py \
  --template /input/<template.pptx_or_potx> \
  --spec /app/work/content_ir.json \
  --out-pptx /app/output/deck.pptx \
  --out-map /app/work/adapt_report.json
```

### Step 3 — Audit Master Inheritance, Render PDF/PNG & Package Harbor Outputs
```bash
python3 scripts/verify_and_package.py \
  --case-json /input/case.json \
  --pptx /app/output/deck.pptx \
  --template /input/<template.pptx_or_potx> \
  --out-pdf /app/output/deck.pdf \
  --png-dir /app/output/slides_png \
  --evidence-map /app/work/adapt_report.json \
  --out-result /app/output/result.json
```
In Mode A, also pass `--source-pptx /input/<source.pptx>` to verify zero `SOURCE_CONTENT_LOSS`. Confirm `template_master_inherited: true`, `title_jitter_mm == 0.0`, `audit_passed: true`, and complete `/app/output/result.json`.
