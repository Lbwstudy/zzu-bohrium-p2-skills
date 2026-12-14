---
name: apparatus-tech-route-skill
description: Generate or source-edit publication-grade experimental apparatus diagrams and phased technical route roadmaps as editable SVG, PDF, and high-DPI PNG with grounded provenance and automated layout QA.
---

# Experimental Apparatus & Technical Route Skill (`apparatus-tech-route-skill`)

Produce crisp, editable publication-ready **experimental apparatus schematics** (`archetype: "apparatus"`) or **phased technical route roadmaps** (`archetype: "tech_route"`), or perform **geometry-preserving edits** on an existing SVG.

## Exact 3-Step Pipeline (Run in Order)

### Step 1 — Intake & Source Grounding
Inspect `/input/case.json`, `task.md`, PDFs, tables, and any existing SVG:
```bash
python3 scripts/intake.py --case-json /input/case.json --out /app/work/intake.json
```
Read `/app/work/intake.json` carefully:
- If `recommended_mode == "edit"`, preserve the existing SVG geometry using `--mode edit`.
- Otherwise, draft `/app/work/spec.json` strictly grounded in `/input/` facts (see `references/schema.md` and `assets/example_spec.json`). Never invent ungrounded hardware parameters, temperatures, or metrics; mark inferred links as `"type": "uncertain"`.

### Step 2 — Generate or Edit Editable SVG
**Generate Mode** (`apparatus` or `tech_route`):
```bash
python3 scripts/build_or_edit.py --mode generate \
  --spec /app/work/spec.json \
  --out-svg /app/output/figure.svg \
  --out-trace /app/work/traceability_map.json
```
**Edit Mode** (preserves all non-targeted geometry & coordinates):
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
- Visually inspect `/app/output/figure.png` if available. If any label truncates or flows feel crowded, refine `/app/work/spec.json` and re-run Steps 2–3 once.
- Ensure `/app/output/result.json` satisfies every required field in `/input/case.json` `output_contract`.

## Visual & Domain Discipline
- **Apparatus**: Choose semantic equipment types (`reactor`, `pump`, `valve`, `sensor`, `chamber`, `column`, `detector`, `filter`, `unit`) and distinct flow types (`material`, `energy`, `information`, `control`, `recycle`, `waste`, `uncertain`) with numbered `step` badges and clean functional `zones`.
- **Technical Route**: Organize into sequential `phases` (Phase 1..N) with explicit `goal`, task cards (`label`, `method`, `output`), and cross-phase `edges`.
- **Language & Fonts**: Match the input language (English or Chinese); `Academic_CJK` activates automatically for Chinese text.
