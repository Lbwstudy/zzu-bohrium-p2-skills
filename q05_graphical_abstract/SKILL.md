---
name: graphical-abstract-skill
description: >-
  Generate and source-preservingly edit publication-grade, single-page
  Graphical Abstracts (4-element visual narrative: Research Problem -> Method
  & Mechanism -> Core Quantitative Results -> Conclusion & Impact) from real
  scientific sources (PDFs, manuscripts, experimental tables, or existing SVG
  drafts). Enforces deterministic journal aspect-ratio presets (Elsevier, Cell,
  Nature, ACS_TOC, Academic_CJK), typed scientific entity-flow mini-diagrams,
  data-bound SVG micro-bar charts and KPI cards with live CSV refresh,
  Okabe-Ito colorblind/grayscale-safe palettes, synchronized legends, editable
  6-layer SVG output, multi-format PDF/PNG/EPS/TIFF export, and automated
  narrative/typography/traceability QA auditing.
---

# Graphical Abstract Generation & Editing Skill (`graphical-abstract-skill`)

This Skill executes end-to-end **source-bound Graphical Abstract synthesis and source-preserving SVG editing** under the Harbor / DeepSeek Harness runtime contract.

> **Core Principle**: A Graphical Abstract is a single-page visual scientific argument, not a cluttered poster or an uneditable bitmap. Every panel (`01 Problem → 02 Method → 03 Results → 04 Conclusion`), scientific entity, causal arrow, numerical bar, KPI value, unit, and scale bar MUST trace back to real input files, remain natively editable as 6-layer SVG with selectable `<text>`, and pass deterministic visual hierarchy and legend checks.

---

## 1. Runtime Contract & Budget Discipline

- **Skill installation root**: `${SKILL_DIR:-/skills/weekly-skill}` (fallback: directory containing this `SKILL.md`).
- **Inputs**: `/input/case.json`, `task.md`, and real source files under `/input/` (PDFs, Markdown/TXT, CSV/TSV/XLSX tables, images, or existing `.svg` drafts). **Always read the actual source documents; never fabricate numerical results, scale bars, or causal claims.**
- **Working directory**: `/app/work` (store `env_probe.json`, `ga_ir.json`, `edit_patch.json`, intermediate artifacts).
- **Final output directory**: `/app/output` (must contain editable `.svg`, real rendered `.pdf` and `.png` previews, `traceability_map.json`, `audit_report.json`, optional `change_records.json`, `ga_provenance_report.md`, and `/app/output/result.json` preserving `case_id` plus EVERY key in `output_contract`).
- **Execution budget** (64 model requests / 900s): Produce a verified working Graphical Abstract by Phase 4, then audit and refine cleanly in Phase 5–6.

---

## 2. Deterministic 7-Phase Execution SOP

### Phase 0: Environment, Font & Case Discovery (1 command)
Run the stdlib-first probe script immediately:

```bash
SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
python3 "$SKILL_DIR/scripts/probe_env_and_case.py" \
  --case-json /input/case.json \
  --out /app/work/env_probe.json
```

Inspect `/app/work/env_probe.json` to confirm:
1. Exact `case_id` and `output_contract` fields required in `/app/output/result.json`.
2. **Mode routing**:
   - **Edit Mode (`source_preserving_edit`)**: If `/input/` provides an existing `.svg` to revise, preserve its layout and DOM with Phase 3B (`svg_source_edit.py`).
   - **Generate Mode (`generate_from_ir`)**: If creating a new Graphical Abstract from manuscripts/notes/tables, use Phase 2 + Phase 3A (`ga_ir_to_svg.py`).
3. **Journal Preset & Font Stack**: Copy `recommended_preset` (`Elsevier`, `Cell`, `Nature`, `ACS_TOC`, or `Academic_CJK`) and verified `recommended_font_family`.

### Phase 1: Grounded 4-Element Scientific Extraction (Zero Hallucination)
Read ALL actual source documents referenced by `task.md` and `/input/case.json`:
- Extract full PDF text via `pdftotext` or `pymupdf` (`fitz`), and inspect source figures if needed.
- Read CSV/TSV/XLSX result tables verbatim (exact group names, means, SD/SEM error bars, units, p-values).
- Consult `$SKILL_DIR/references/ga_design_grammar.md` and structure the scientific story into 4 concise panels:
  1. `problem`: Core scientific bottleneck / clinical or engineering gap.
  2. `method`: Key entities (`molecule`, `cell`, `material`, `device`, `sample`, `model`) and causal/spatial mechanism (`entity_flow`, optional `scale_bar` ONLY when given in source).
  3. `results`: Data-bound `bar_chart` (exact numbers + error bars + units) and `kpi_cards`.
  4. `conclusion`: Concise take-home mechanism & impact strictly supported by the results.
- **Anti-Clutter Guardrail**: Keep bullet points concise (≤ 14 words each, total canvas word count ≤ 260). Put detailed experimental notes in `ga_provenance_report.md`, not cramped onto the canvas.

### Phase 2: Author Grounded GA IR (`/app/work/ga_ir.json`)
Consult `$SKILL_DIR/references/ga_layout_presets.json` and `$SKILL_DIR/examples/minimal_ga_ir.json` (schema syntax ONLY—**never copy example content or numbers**).
Select deterministic layout:
- `horizontal_4panel` for wide banner presets (`Elsevier`, `Nature`, `ACS_TOC`),
- `grid_2x2` or `hero_top_bottom` for taller square/bilingual presets (`Cell`, `Academic_CJK`).
Ensure every panel, entity, bar item, and KPI card carries explicit `source_ref`.

### Phase 3A: Compile 6-Layer Editable Graphical Abstract SVG (Generate Mode)
```bash
python3 "$SKILL_DIR/scripts/ga_ir_to_svg.py" \
  --ir /app/work/ga_ir.json \
  --out-svg /app/output/graphical_abstract.svg \
  --out-trace /app/work/traceability_map.json \
  --font-family "<recommended_font_family_from_probe>"
```
*(Pass `--data-csv /input/<results.csv>` when tabular data drives the embedded micro-bar chart so bars, numeric labels, and legend stay 100% synchronized.)*

### Phase 3B: Source-Preserving SVG DOM Edit (Edit Mode)
When modifying an existing `.svg` from `/input/`, author `/app/work/edit_patch.json` (syntax in `$SKILL_DIR/examples/minimal_edit_patch.json`) or use CLI flags for ID-less SVGs:

```bash
python3 "$SKILL_DIR/scripts/svg_source_edit.py" \
  --in-svg /input/<existing.svg> \
  --patch /app/work/edit_patch.json \
  --out-svg /app/output/graphical_abstract.svg \
  --out-changes /app/work/change_records.json
```
*(Supports `--text-replace "Old=New"`, `--color-map "#old=#new"`, `add_annotation`, `sync_legend`, and `geometry_sha256` invariance proof.)*

### Phase 4: Multi-Format Export & Visual Hierarchy QA Audit
Render PDF and ≥300 DPI PNG previews and run deterministic GA quality checks:

```bash
python3 "$SKILL_DIR/scripts/render_and_audit_ga.py" \
  --svg /app/output/graphical_abstract.svg \
  --out-pdf /app/output/graphical_abstract.pdf \
  --out-png /app/output/graphical_abstract.png \
  --dpi 300 \
  --out-audit /app/work/audit_report.json
```

### Phase 5: Iterative Fix Loop & Visual Inspection
- Inspect `/app/work/audit_report.json`. Resolve any `PANEL_OVERLAP`, `CANVAS_CLIPPING`, `LEGEND_DESYNC`, `NO_EDITABLE_TEXT`, `INCOMPLETE_FOUR_ELEMENTS`, or `HIGH_TEXT_DENSITY` issues until `ok == true`.
- Visually inspect `/app/output/graphical_abstract.png` to verify left-to-right / 2×2 reading flow, bar-chart legibility, error-bar clearance, KPI card contrast, colorblind/grayscale distinguishability, and crisp CJK/Latin typography.

### Phase 6: Package Harbor Contract Output (`/app/output/result.json`)
Copy verification logs to `/app/output/` and run `build_result_json.py`:

```bash
cp -f /app/work/traceability_map.json /app/output/traceability_map.json 2>/dev/null || true
cp -f /app/work/audit_report.json /app/output/audit_report.json 2>/dev/null || true
cp -f /app/work/change_records.json /app/output/change_records.json 2>/dev/null || true

python3 "$SKILL_DIR/scripts/build_result_json.py" \
  --case-json /input/case.json \
  --svg /app/output/graphical_abstract.svg \
  --pdf /app/output/graphical_abstract.pdf \
  --png /app/output/graphical_abstract.png \
  --trace /app/output/traceability_map.json \
  --audit /app/output/audit_report.json \
  --changes /app/output/change_records.json \
  --out /app/output/result.json
```

---

## 3. Exception Handling & Honest Reporting

| Failure / Edge Condition | Deterministic Recovery |
| :--- | :--- |
| Source lacks quantitative table or scale bar | Omit `bar_chart` / `scale_bar` rather than inventing numbers; render qualitative `entity_flow` + concise `bullets` and log absence in `uncertainty[]`. |
| Text exceeds single-page visual density | Trim canvas labels to key phrases (≤ 260 words total), offload experimental nuances to `ga_provenance_report.md`. |
| Existing SVG has no element IDs in Edit Mode | Use `svg_source_edit.py --text-replace "Old=New" --color-map "#old=#new"` to patch DOM in place with `geometry_sha256` invariance proof. |
| Missing optional EPS/TIFF exporter | Preserve verified SVG + PDF + PNG exports and report honest limitation in `export_checks.limitations`. |

---

## 4. Bundled Resources

- `scripts/probe_env_and_case.py`: Environment, font (`fc-list`), backend, table, journal preset, and Harbor contract inspector.
- `scripts/ga_ir_to_svg.py`: V4 Single-page Graphical Abstract IR → 6-layer editable SVG compiler (supports `horizontal_4panel`, `horizontal_3panel`, `grid_2x2`, `hero_top_bottom`; 2D branching/merging/feedback `entity_flow`; data-bound `bar_chart`, multi-series `line_chart`, `comparison_table`, and `kpi_cards`; inline header role icons, explicit per-element sans-serif/CJK `font-family`, explicit dashed subpaths & trimmed inline glyphs, auto-bilingual shape-matched legend, `--data-csv`) + `traceability_map.json`.
- `scripts/svg_source_edit.py`: Universal source-preserving SVG DOM patcher (`update_text`, `update_bar_value`, `add_annotation`, `sync_legend` with explicit `font-family` + active swatch append, ID-less `--text-replace`/`--color-map`, `geometry_sha256` proof, `change_records.json`).
- `scripts/render_and_audit_ga.py`: Multi-backend exporter + GA auditor (`FOUR_ELEMENT_COVERAGE`, `TEXT_DENSITY_CHECK`, `MIN_FONT_SIZE_CHECK`, `BAR_LABEL_CLIP`, `PANEL_OVERLAP`, `ENTITY_NODE_OVERLAP`, `LEGEND_SYNC_CHECK`, `EXPLICIT_FONT_FAMILY_MISSING`, PNG non-blank verification).
- `scripts/build_result_json.py`: Harbor `result.json` + Markdown `ga_provenance_report.md` assembler preserving `case_id` and all `output_contract` fields.
- `references/ga_layout_presets.json`: Elsevier/Cell/Nature/ACS_TOC/Academic_CJK presets, 4-element narrative color system, Okabe-Ito colorblind/grayscale-safe palette, and 7 scientific entity shapes.
- `references/ga_design_grammar.md`: Four-element narrative rules, anti-clutter guidelines, data encoding and spatial fidelity rules.
- `examples/minimal_ga_ir.json` & `examples/minimal_edit_patch.json`: `[EXAMPLE ONLY]` synthetic minimal inputs demonstrating full workflow syntax.
