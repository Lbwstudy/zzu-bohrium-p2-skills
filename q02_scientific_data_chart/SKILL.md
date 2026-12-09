---
name: scientific-data-chart-skill
description: >-
  Generate, restyle, audit, and export publication-grade scientific data charts
  (bar, grouped/stacked bar, line with SD/SEM/CI95 error bars or bands, scatter,
  boxplot, heatmap, and multi-panel figures) directly bound to real CSV/TSV/XLSX/JSON
  source tables. Enforces zero-fabrication data mapping, exact bidirectional
  primitive-to-source-row traceability, reusable journal style presets (Nature,
  Science, Cell, IEEE, Academic_CJK), independent raw-table numerical & annotation
  verification (units, error bar definition, sample size n, scientific entity
  spelling, legend alignment), source-preserving SVG restyling, and editable
  vector SVG/PDF/PNG exports under the Bohrium/Harbor runtime contract.
---

# Scientific Data Chart Generation & Editing Skill (`scientific-data-chart-skill`)

This Skill converts real tabular scientific datasets into **traceable, journal-compliant, natively editable scientific data charts**—and supports **source-preserving journal restyling and annotation editing** without altering bound data semantics.

> **Core Principle**: Visual polish never excuses a mismatched bar height, wrong unit magnitude, misspelled gene/compound name, or untraceable data point. Every graphic primitive MUST compute directly from real source tables, carry exact row-level provenance (`data-source-file`, `data-source-rows`), and pass independent raw-table re-verification.

---

## 1. Runtime Contract & Scope Boundaries

- **Skill root**: `${SKILL_DIR:-/skills/weekly-skill}` (fallback: directory containing this `SKILL.md`).
- **Inputs**: `/input/case.json`, `task.md`, and real data tables (`.csv`, `.tsv`, `.xlsx`, `.json`) plus optional existing `.svg` draft or PDF paper under `/input/`. **Never assume data from case/domain labels—always inspect actual data files.**
- **Scope**: Data chart generation, journal style adaptation, annotation auditing, bidirectional source-data linkage, and editable vector/raster export. Does **not** alter or choose statistical hypothesis tests (reports significance markers verbatim from source columns/text).
- **Working & Output directories**: Work in `/app/work`; deliver final editable `.svg`, rendered `.pdf` & ≥300 DPI `.png`, `source_mapping.json`, `chart_audit.json`, optional `change_records.json`, and `/app/output/result.json` (preserving `case_id` and ALL `output_contract` fields).
- **Budget discipline** (64 requests / 900s): Produce a verified v1 chart early (by Phase 3), then audit and polish in Phase 4–5.

---

## 2. Deterministic 6-Phase Execution SOP

### Phase 0: Environment, Font & Case Discovery
```bash
SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
python3 "$SKILL_DIR/scripts/probe_env_and_case.py" \
  --case /input/case.json \
  --out /app/work/env_probe.json
```
Check `/app/work/env_probe.json` for `case_id`, `output_contract`, real input tables/SVGs, verified CJK/Latin font stack, and rendering backends.

### Phase 1: Real Source Table Profiling (Never Guess Schema or Units)
Run `inspect_data_table.py` on every input CSV/TSV/XLSX/JSON table to profile exact column names, data types, missing values, replicate counts (`n`), min/max magnitudes, and exact scientific entity spellings:

```bash
python3 "$SKILL_DIR/scripts/inspect_data_table.py" \
  --input /input/<data_table.csv> \
  --out /app/work/table_profile.json
```
Check `references/annotation_checklist.md` and note:
1. Exact spelling/case of every gene, protein, species, compound, and treatment group (put into `spec.entities[]` so Phase 4 automatically catches any typo).
2. Exact measurement units and magnitude prefixes (e.g., `μM` vs `mM`, `%`, `h`, `mg/L`).
3. Whether error bars represent `sd`, `sem`, or `ci95`, and exact replicate count `n`.
4. Exact provenance for any significance asterisks (`*`, `**`, `***`) from source p-value columns or paper text (never invent p-values).

### Phase 2: Author Declarative Chart Spec (`/app/work/chart_spec.json`) OR Patch Existing SVG
- **Generate / Re-plot Mode**: Author `/app/work/chart_spec.json` following the schema demonstrated in `$SKILL_DIR/examples/minimal_chart_spec.json` (`[EXAMPLE ONLY]` — never copy example values) and choosing a style preset from `$SKILL_DIR/references/journal_styles.json` (`Nature`, `Science`, `Cell`, `IEEE`, `Academic_CJK`).
  - Supported panel types: `bar`, `grouped_bar`, `stacked_bar`, `line` (`error_style`: `bar` or `band`), `scatter`, `box`, `heatmap`.
  - Always populate `x_label`, `x_unit`, `y_label`, `y_unit`, `error`, `error_label`, `show_n: true`, `entities[]`, and `caption`.
- **Source-Preserving Restyle / Label Edit Mode** (when `/input/` provides an existing `.svg` to restyle or fix labels without changing plotted data): Skip to Phase 3B.

### Phase 3A: Render Source-Bound Editable SVG + Bidirectional Mapping + PDF/PNG
```bash
python3 "$SKILL_DIR/scripts/render_chart.py" \
  --spec /app/work/chart_spec.json \
  --data-dir /input \
  --out-svg /app/output/chart.svg \
  --out-pdf /app/output/chart.pdf \
  --out-png /app/output/chart.png \
  --out-map /app/output/source_mapping.json \
  --dpi 300
```
*(Pass `--font-family "<recommended_font_family>"` from Phase 0 if CJK text is present.)*

### Phase 3B: Source-Preserving Journal Restyle / Label Patch (Edit Mode)
Switch journal preset (`Nature` / `Science` / `Cell` / `IEEE` / `Academic_CJK`), toggle transparent background, or patch specific text IDs while keeping every bound data coordinate untouched:
```bash
python3 "$SKILL_DIR/scripts/restyle_or_edit_svg.py" \
  --in-svg /input/<existing_chart.svg> \
  --preset IEEE \
  --out-svg /app/output/chart.svg \
  --out-changes /app/output/change_records.json
```
*(Then re-export PDF/PNG from the patched SVG via `rsvg-convert` / `inkscape` / `pymupdf`.)*

### Phase 4: Independent Raw-Table Numerical & Annotation Audit
Re-read raw source tables independently and verify EVERY plotted bar/point/box/heatmap cell against the raw rows, plus entity spellings, units, error bar disclosure, legend correspondence, and CJK font safety:

```bash
python3 "$SKILL_DIR/scripts/audit_chart_annotations.py" \
  --svg /app/output/chart.svg \
  --mapping /app/output/source_mapping.json \
  --data-dir /input \
  --out /app/output/chart_audit.json
```
If `ok == false` or any `ENTITY_SPELLING_OR_MISSING` / `UNDISCLOSED_ERROR_BAR` / `LEGEND_SERIES_MISMATCH` / `NUMERICAL_MISMATCH` issue appears, fix `chart_spec.json` and re-run Phase 3A + Phase 4 until `ok == true`. Also visually inspect `/app/output/chart.png` for tick/label collisions or clipped brackets.

### Phase 5: Package Harbor Contract Output (`/app/output/result.json`)
```bash
python3 "$SKILL_DIR/scripts/build_result_json.py" \
  --case-json /input/case.json \
  --svg /app/output/chart.svg \
  --pdf /app/output/chart.pdf \
  --png /app/output/chart.png \
  --mapping /app/output/source_mapping.json \
  --audit /app/output/chart_audit.json \
  --changes /app/output/change_records.json \
  --out /app/output/result.json
```

---

## 3. Exception Handling

| Anomaly | Recovery |
| :--- | :--- |
| Missing values (`NA`/`NaN`/blank) in source table | Excluded per-group cleanly; exact retained `source_rows` & `n` recorded in `source_mapping.json` and noted in `uncertainty[]`. |
| Ambiguous unit or error-bar definition in input | Do NOT invent a unit or assume SD vs SEM; flag explicitly in `uncertainty[]`. |
| Very long category names or dense ticks | Switch panel aspect / `width_mm` or concise unit-labeled ticks without truncating scientific identifiers. |
| Missing CJK font | Detect via `probe_env_and_case.py`, inject verified installed CJK font, or record honest limitation. |

---

## 4. Bundled Resources

- `scripts/probe_env_and_case.py`: Environment, font, renderer, and Harbor input/contract probe.
- `scripts/inspect_data_table.py`: CSV/TSV/XLSX/JSON profiler reporting columns, units, missing counts, replicates, and entity spelling inventory.
- `scripts/render_chart.py`: Multi-panel, 6-chart-type source-bound editable SVG/PDF/PNG renderer emitting bidirectional `source_mapping.json`.
- `scripts/audit_chart_annotations.py`: Independent raw-table numerical recomputation + annotation/entity/legend/font auditor.
- `scripts/restyle_or_edit_svg.py`: Source-preserving journal style preset switcher & label patcher emitting `change_records.json`.
- `scripts/build_result_json.py`: Harbor `result.json` builder preserving `case_id` and all `output_contract` fields.
- `references/journal_styles.json` & `references/annotation_checklist.md`: Reusable Nature/Science/Cell/IEEE/Academic_CJK presets & 6-dimension checklist.
- `examples/minimal_data.csv` & `examples/minimal_chart_spec.json`: `[EXAMPLE ONLY]` synthetic demo dataset & multi-panel spec.
