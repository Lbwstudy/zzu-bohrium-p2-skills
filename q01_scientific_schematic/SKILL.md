---
name: scientific-schematic-skill
description: >-
  Generate and source-preservingly edit publication-grade, layered, traceable
  scientific schematics (research workflows, mechanism relationships, structural
  hierarchies) from real scientific sources (PDFs, text, CSV tables, or existing
  SVGs). Enforces zero-hallucination entity-relation grounding, strict visual
  grammar (activation, inhibition T-bar, temporal, bidirectional, uncertain ?),
  synchronized bilingual legends, editable SVG text, multi-backend PDF/PNG
  export, and Harbor runtime contract compliance.
---

# Scientific Schematic Skill (`scientific-schematic-skill`)

Lean 3-tool pipeline for **source-bound scientific schematic generation and source-preserving SVG editing** under the Bohrium/Harbor runtime contract (64 requests / 900s budget).

## 3-Step Execution SOP

### Step 1: Single-Command Intake (Env, Fonts, Case Contract & Sources)
```bash
SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
python3 "$SKILL_DIR/scripts/intake.py" --case-json /input/case.json --out /app/work/intake.json
```
Read `/app/work/intake.json` to get `case_id`, `required_output_fields`, `recommended_mode` (`generate` vs `edit`), verified `fonts.recommended_font_family`, and extracted PDF text / CSV tables / existing SVG IDs. **Always ground every entity, number, and arrow in real input files — never invent facts.**

### Step 2: Build Layered Schematic OR Apply Source-Preserving SVG Edit
- **Generate Mode**: Author `/app/work/schematic_ir.json` (schema in `$SKILL_DIR/examples/minimal_example.json`, `[EXAMPLE ONLY]` — never copy example values; grammar in `$SKILL_DIR/references/design_spec.json`), attaching `source_refs` to every container, node, and edge. Mark ambiguous links `"relation": "uncertain"`. Compile:
  ```bash
  python3 "$SKILL_DIR/scripts/build_or_edit.py" --mode generate \
    --ir /app/work/schematic_ir.json \
    --font-family "<recommended_font_family>" \
    --out-svg /app/output/schematic.svg \
    --out-trace /app/output/traceability_map.json
  ```
  *(Optional: pass `--data-csv /input/<table.csv>` for live metric binding.)*
- **Edit Mode** (when `/input/` provides an existing `.svg` to revise): Preserve untouched layers and geometry via:
  ```bash
  python3 "$SKILL_DIR/scripts/build_or_edit.py" --mode edit \
    --in-svg /input/<existing.svg> \
    --patch /app/work/edit_patch.json \
    --out-svg /app/output/schematic.svg \
    --out-trace /app/output/change_records.json
  ```
  *(Supports ID-based ops plus ID-less `--text-replace "Old=New"` and `--color-map "#old=#new"`.)*

### Step 3: Render PDF/PNG, Audit Geometry/Legend & Package Harbor `result.json`
```bash
python3 "$SKILL_DIR/scripts/verify_and_package.py" \
  --case-json /input/case.json \
  --svg /app/output/schematic.svg \
  --out-pdf /app/output/schematic.pdf \
  --out-png /app/output/schematic.png \
  --trace /app/output/traceability_map.json \
  --out-result /app/output/result.json
```
*(In Edit Mode pass `--changes /app/output/change_records.json`.)*
Inspect `audit_passed` and `/app/output/schematic.png`. If any issue (`NODE_OVERLAP`, `CANVAS_CLIPPING`, `INHIBITION_NOT_TBAR`, `LEGEND_DESYNC`) appears, fix the IR/patch and re-run Steps 2–3.

## Exception Handling
- **Ambiguous/hedged relation in source**: Use `"relation": "uncertain"` (dashed gray + `?`) and pass `--uncertainty "..."` to Step 3.
- **Custom domain schematic**: You may refine `/app/output/schematic.svg` directly for specialized geometry while keeping selectable `<text>` and validating with Step 3.
- **Missing optional renderer**: `verify_and_package.py` falls back cleanly across `rsvg-convert` / `inkscape` / `cairosvg` / `pymupdf` and logs honest limitations.
