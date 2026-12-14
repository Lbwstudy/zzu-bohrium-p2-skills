---
name: scientific-data-chart-skill
description: >-
  Generate and source-preservingly edit publication-grade scientific data
  charts (bar, grouped bar, line, scatter, box, violin, heatmap, multi-panel)
  from real CSV/TSV/XLSX tables or existing SVGs. Enforces exact data binding
  (zero fabricated values), error bars, significance brackets, Okabe-Ito
  colorblind/grayscale-safe palettes, editable SVG text (svg.fonttype=none),
  CJK/Latin font safety, PDF/PNG export, and Harbor contract packaging.
---

# Scientific Data Chart Skill (`scientific-data-chart-skill`)

Lean 3-tool pipeline for **data-bound scientific chart generation and source-preserving SVG restyling** under the Bohrium/Harbor runtime contract.

## 3-Step Execution SOP

### Step 1: Single-Command Intake (Env, Fonts, Tables, SVGs & Contract)
```bash
SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
python3 "$SKILL_DIR/scripts/intake.py" --case-json /input/case.json --out /app/work/intake.json
```
Inspect `/app/work/intake.json` for exact CSV/TSV/XLSX columns & values, existing `.svg` IDs/colors, verified `recommended_font_family`, and `required_output_fields`. **NEVER fabricate or round-from-memory data points.**

### Step 2: Generate Editable Data Chart OR Restyle Existing SVG
- **Generate Mode**: Author `/app/work/chart_spec.json` (`bar`, `grouped_bar`, `line`, `scatter`, `box`, `violin`, `heatmap`, or `panels[]` multi-panel; schema in `$SKILL_DIR/examples/minimal_example.json`, `[EXAMPLE ONLY]`):
  ```bash
  python3 "$SKILL_DIR/scripts/build_or_edit.py" --mode generate \
    --ir /app/work/chart_spec.json \
    --data-csv /input/<data.csv> \
    --font-family "<recommended_font_family>" \
    --out-svg /app/output/chart.svg \
    --out-trace /app/output/traceability_map.json
  ```
  *(Note: For specialized statistical plots such as survival curves, volcano plots, or inset zoom panels, you may write a custom Matplotlib script with `plt.rcParams['svg.fonttype'] = 'none'` and validate it through Step 3.)*
- **Edit Mode** (restyle/fix existing SVG without breaking data geometry):
  ```bash
  python3 "$SKILL_DIR/scripts/build_or_edit.py" --mode edit \
    --in-svg /input/<existing.svg> \
    --patch /app/work/edit_patch.json \
    --out-svg /app/output/chart.svg \
    --out-trace /app/output/change_records.json
  ```

### Step 3: Render PDF/PNG, Audit Editable Text & Package Harbor `result.json`
```bash
python3 "$SKILL_DIR/scripts/verify_and_package.py" \
  --case-json /input/case.json \
  --svg /app/output/chart.svg \
  --out-pdf /app/output/chart.pdf \
  --out-png /app/output/chart.png \
  --trace /app/output/traceability_map.json \
  --out-result /app/output/result.json
```
Visually inspect `/app/output/chart.png` to verify axis labels with units, error bars, significance annotations, legend clarity, and zero clipped text.
