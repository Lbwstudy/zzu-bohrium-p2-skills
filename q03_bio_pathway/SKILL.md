---
name: biological-mechanism-pathway-skill
description: >-
  Generate and source-preservingly edit publication-grade, compartmentalized
  biological mechanism and signaling pathway diagrams (Extracellular -> Plasma
  Membrane -> Cytoplasm -> Mitochondria/ER -> Nucleus) from real biological
  sources (papers, pathway tables, or existing SVGs). Enforces exact molecular
  entity shapes, PTM badges (P/Ub/Ac/Me), strict regulation polarity (activation
  arrow vs inhibition T-bar, phosphorylation, translocation, transcription,
  binding, putative ?), editable layered SVG, PDF/PNG export, and Harbor
  runtime contract packaging.
---

# Biological Mechanism & Pathway Skill (`biological-mechanism-pathway-skill`)

Lean 3-tool pipeline for **source-bound biological mechanism & signaling pathway synthesis and source-preserving SVG editing** under the Bohrium/Harbor runtime contract.

## 3-Step Execution SOP

### Step 1: Single-Command Intake (Env, Fonts, Biological Sources & Contract)
```bash
SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
python3 "$SKILL_DIR/scripts/intake.py" --case-json /input/case.json --out /app/work/intake.json
```
Read `/app/work/intake.json` and all biological source texts/tables. **NEVER invent genes, proteins, PTMs, or causal arrows; mark hedged/putative links `"relation": "uncertain"`.**

### Step 2: Build Compartmentalized Pathway SVG OR Edit Existing SVG
- **Generate Mode**: Author `/app/work/pathway_ir.json` (schema in `$SKILL_DIR/examples/minimal_example.json`, `[EXAMPLE ONLY]`; compartments/entities/interactions in `$SKILL_DIR/references/design_spec.json`):
  ```bash
  python3 "$SKILL_DIR/scripts/build_or_edit.py" --mode generate \
    --ir /app/work/pathway_ir.json \
    --font-family "<recommended_font_family>" \
    --out-svg /app/output/pathway.svg \
    --out-trace /app/output/traceability_map.json
  ```
- **Edit Mode**: Patch existing `.svg` in place while preserving geometry (`geometry_sha256` proof):
  ```bash
  python3 "$SKILL_DIR/scripts/build_or_edit.py" --mode edit \
    --in-svg /input/<existing.svg> \
    --patch /app/work/edit_patch.json \
    --out-svg /app/output/pathway.svg \
    --out-trace /app/output/change_records.json
  ```

### Step 3: Render PDF/PNG, Audit Polarity/Overlaps & Package Harbor `result.json`
```bash
python3 "$SKILL_DIR/scripts/verify_and_package.py" \
  --case-json /input/case.json \
  --svg /app/output/pathway.svg \
  --out-pdf /app/output/pathway.pdf \
  --out-png /app/output/pathway.png \
  --trace /app/output/traceability_map.json \
  --out-result /app/output/result.json
```
Visually inspect `/app/output/pathway.png` to verify compartment hierarchy, T-bar inhibition accuracy, PTM badges, bilingual legend sync, and crisp text.
