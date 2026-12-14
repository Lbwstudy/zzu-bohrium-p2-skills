---
name: paper-to-academic-ppt-skill
description: Convert scientific papers (PDF, Markdown, LaTeX) into publication-grade, evidence-grounded academic PowerPoint (.pptx) presentations with extracted figures, native tables, attribution tags, 3-part speaker notes, PDF/PNG previews, and automated layout QA.
---

# Paper-to-Academic-PPT Skill (`paper-to-academic-ppt-skill`)

Transform a scientific manuscript into a clean, faithful, visually compelling **academic slide deck** (`.pptx` + `.pdf` + slide PNGs) where every claim, number, table, and figure is grounded in the source paper.

## Exact 3-Step Pipeline (Run in Order)

### Step 1 — Intake, Paper Text & Figure Extraction
Extract full text, headings, Fig/Table captions, embedded raster figures (`/app/work/extracted_figures/`), and any template contract:
```bash
python3 scripts/intake.py --case-json /input/case.json --work-dir /app/work --out /app/work/intake.json
```
Read `/app/work/intake.json` and design `/app/work/deck_spec.json` (see `references/schema.md` & `assets/example_spec.json`):
- Follow an academic story arc: **Cover → Problem/Gap → Method/Architecture → Experimental Setup → Main Quantitative Results → Ablations/Analysis → Limitations & Conclusion**.
- Ground every metric and table strictly in `/input/`; label each slide `attribution` (`this_work` vs `prior_work`) and `visual_type` (`experimental_data` vs `schematic`).
- Reuse real extracted figures from `/app/work/extracted_figures/` whenever appropriate, with accurate captions.

### Step 2 — Generate Native Academic Deck (.pptx)
```bash
python3 scripts/build_or_edit.py \
  --spec /app/work/deck_spec.json \
  --out-pptx /app/output/deck.pptx \
  --out-evidence /app/work/evidence_map.json
```
Add `--template /input/<template>.pptx` (or `.potx`) if a template is present in `/input/`.

### Step 3 — Audit, Render PDF/PNG & Package Harbor Outputs
```bash
python3 scripts/verify_and_package.py \
  --case-json /input/case.json \
  --pptx /app/output/deck.pptx \
  --out-pdf /app/output/deck.pdf \
  --png-dir /app/output/slides_png \
  --evidence-map /app/work/evidence_map.json \
  --out-result /app/output/result.json
```
Verify `audit_passed: true`, zero `issues`, and complete `/app/output/result.json` fields matching `output_contract`.

## Academic Presentation Standards
- **Takeaway-first titles**: State the core conclusion cleanly; add a concise `takeaway` strip and native `table` / `metrics` / `figure` visuals instead of dense paragraphs.
- **3-part speaker notes**: Provide `key_message`, `evidence`, and `transition` in speaker notes without copying bullets verbatim.
