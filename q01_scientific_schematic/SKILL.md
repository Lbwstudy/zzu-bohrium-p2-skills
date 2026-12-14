---
name: scientific-schematic-skill
description: >-
  Generate and source-preservingly edit publication-grade, layered, traceable
  scientific schematics (research workflows, mechanism relationships, structural
  hierarchies, and concept diagrams) from real scientific sources (PDFs, text,
  tables, sketches, or existing SVG files). Enforces zero-hallucination
  entity-relation extraction, strict visual grammar (activation vs inhibition,
  containment, parallel, temporal, bidirectional, uncertain), data-driven legend
  synchronization, editable SVG layers with selectable text, CJK/Latin font
  discovery, multi-format PDF/PNG/EPS/TIFF export, and automated geometric/legend
  auditing for Bohrium/Harbor evaluation tasks.
---

# Scientific Schematic Generation & Editing Skill (`scientific-schematic-skill`)

This Skill executes end-to-end **source-bound scientific schematic generation and source-preserving SVG editing** under the Harbor / DeepSeek Harness runtime contract.

> **Core Principle**: Do NOT treat a scientific schematic as decorative art. Every entity, relationship direction, hierarchy boundary, numerical badge, and legend item MUST trace back to real input files, remain natively editable as layered SVG with selectable `<text>`, and pass deterministic layout, legend, and rendering checks.

---

## 1. Runtime Contract & Budget Discipline

- **Skill installation root**: `${SKILL_DIR:-/skills/weekly-skill}` (fallback: directory containing this `SKILL.md`).
- **Inputs**: `/input/case.json`, `task.md`, and real source files under `/input/` (PDF, Markdown, TXT, CSV/TSV/JSON, images, or existing `.svg` drafts). **Never assume scientific facts from folder/case labels—always read the actual files.**
- **Working directory**: `/app/work` (store intermediate IR, patches, probe logs, and intermediate renders here).
- **Final output directory**: `/app/output` (must contain editable `.svg`, real rendered `.pdf` and `.png` previews, `traceability_map.json`, `audit_report.json`, optional `change_records.json`, and `/app/output/result.json` retaining `case_id` plus EVERY key in `output_contract`).
- **Execution budget** (64 model requests / 900s): Save an honest working deliverable early (by Phase 4), then audit and refine cleanly in Phase 5–6. Never fabricate missing data, software states, or benchmark scores.

---

## 2. Deterministic 7-Phase Execution SOP

### Phase 0: Environment, Font & Case Discovery (1 command)
Run the stdlib-first probe script immediately to inspect `/input/case.json`, `task.md`, `environment/resources.yaml`, real source files, installed CJK/Latin fonts (`fc-list`), and available SVG renderers (`rsvg-convert`, `inkscape`, `cairosvg`, `playwright`, `pymupdf`):

```bash
SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
python3 "$SKILL_DIR/scripts/probe_env_and_case.py" \
  --case-json /input/case.json \
  --out /app/work/env_probe.json
```

Inspect `/app/work/env_probe.json` to determine:
1. Exact `case_id` and `output_contract` fields required in `/app/output/result.json`.
2. **Mode routing**:
   - **Edit Mode (`source_preserving_edit`)**: If `/input/` provides an existing `.svg` to revise, DO NOT redraw from scratch unless explicitly instructed to redesign. Use Phase 3B (`svg_source_edit.py`).
   - **Generate Mode (`generate_from_ir`)**: If generating a new schematic from PDF/text/tables/sketches, **ALWAYS** compile via Phase 2 + Phase 3A (`schematic_ir_to_svg.py`)—never hand-code raw SVG from scratch—and verify `audit.passed == true` in Phase 4 before Phase 6.
3. **Safe Font Stack**: Copy the verified `recommended_font_family` (with real installed CJK + Latin fonts) so Chinese/English labels never render as tofu boxes.

### Phase 1: Grounded Source Reading (Zero Hallucination)
Read ALL actual source documents referenced by `task.md` and `/input/case.json`:
- For PDFs, extract full text using `pdftotext` or `pymupdf` (`fitz`) and inspect relevant figure pages visually if needed (`pdftoppm` / `pymupdf`).
- For CSV/TSV/JSON tables, read exact column names, numerical values, and units verbatim.
- Record **verbatim anchors** (`file`, `locator`, `quote`) for every entity, container, numerical attribute, and relationship.
- **Hard Guardrail**: Never invent unstated genes, compounds, concentrations, timepoints, or causal arrows. If a relationship is hedged ("may", "putative", "可能", "推测") or ambiguous in the source, mark `"verification": "uncertain"` and use `"relation": "uncertain"`.

### Phase 2: Author Grounded Entity-Relation IR (`/app/work/schematic_ir.json`)
Consult `$SKILL_DIR/references/schematic_grammar.md` and `$SKILL_DIR/references/journal_export_presets.json` (and `$SKILL_DIR/examples/minimal_schematic_ir.json` for schema syntax only — **never copy example values**).

Verify these 5 checklist rules before compiling:
1. **Interaction Polarity**: Activation (`activation`, blue solid arrow) vs. Inhibition (`inhibition`, vermilion solid T-bar) vs. Causality (`causality`, dark arrow) vs. Temporal (`temporal`, green dashed chevron) vs. Bidirectional (`bidirectional`, purple double arrow) vs. Parallel (`parallel`, dotted peer link) vs. Uncertain (`uncertain`, gray dashed arrow + `?`).
2. **Containment Depth**: Nest compartments via `containers[].parent_id` (depth ≤ 3) rather than drawing overlapping loose boxes.
3. **Stage Progression**: Assign integer `stage` (0, 1, 2, ...) matching true upstream→downstream or temporal flow (`LR` or `TB`).
4. **Data Binding**: If a CSV/TSV/JSON metric table drives categories or node values, bind `categories[]` and `nodes[].value` / `value_label` directly from the table so legend & badges stay 100% synchronized.
5. **Traceability**: Populate `source_refs` on every container, node, and edge.

### Phase 3A: Compile Layered Editable SVG (Generate Mode)
```bash
python3 "$SKILL_DIR/scripts/schematic_ir_to_svg.py" \
  --ir /app/work/schematic_ir.json \
  --out-svg /app/output/schematic.svg \
  --out-trace /app/work/traceability_map.json \
  --font-family "<recommended_font_family_from_probe>"
```
*(Optional: pass `--data-csv /input/<table.csv>` to live-refresh values/categories directly from source CSV and auto-re-sync the legend.)*

### Phase 3B: Source-Preserving DOM Edit (Edit Mode)
When modifying an existing `.svg` from `/input/`, author a structured patch JSON (`/app/work/edit_patch.json`, syntax shown in `$SKILL_DIR/examples/minimal_edit_patch.json`) using `update_text`, `update_attribute`, `update_style`, `move_node`, `add_node`, `add_edge`, `delete_element`, and `sync_legend`:

```bash
python3 "$SKILL_DIR/scripts/svg_source_edit.py" \
  --in-svg /input/<existing.svg> \
  --patch /app/work/edit_patch.json \
  --out-svg /app/output/schematic.svg \
  --out-changes /app/work/change_records.json
```
This preserves `<defs>`, `<metadata>`, untouched layers, and coordinates while logging exact before/after diffs with source citations.

### Phase 4: Multi-Format Export & Deterministic Geometric/Legend Audit
Render real PDF and ≥300 DPI PNG previews (plus optional EPS/TIFF if requested) and audit layers, text editability, node overlaps, canvas clipping, CJK font safety, and legend synchronization:

```bash
python3 "$SKILL_DIR/scripts/render_and_audit_svg.py" \
  --svg /app/output/schematic.svg \
  --out-pdf /app/output/schematic.pdf \
  --out-png /app/output/schematic.png \
  --dpi 300 \
  --out-audit /app/work/audit_report.json
```

### Phase 5: Iterative Fix Loop & Visual Verification
- Read `/app/work/audit_report.json`. If ANY issue (`NODE_OVERLAP`, `CANVAS_CLIPPING`, `LEGEND_DESYNC`, `NO_EDITABLE_TEXT`) or `CJK_FONT_FALLBACK_RISK` warning appears, update `/app/work/schematic_ir.json` (or `edit_patch.json`), re-run Phase 3 and Phase 4 until `audit.passed == true`.
- Inspect the rendered PNG (`/app/output/schematic.png`) to visually verify legibility at journal column width, arrow directions, label clearance, and absence of garbled characters.

### Phase 6: Package Harbor Contract Output (`/app/output/result.json`)
Copy key verification logs (`traceability_map.json`, `audit_report.json`, `change_records.json` if edited) to `/app/output/` and run `build_result_json.py` so `case_id` and EVERY `output_contract` key are preserved faithfully:

```bash
cp -f /app/work/traceability_map.json /app/output/traceability_map.json 2>/dev/null || true
cp -f /app/work/audit_report.json /app/output/audit_report.json 2>/dev/null || true
cp -f /app/work/change_records.json /app/output/change_records.json 2>/dev/null || true

python3 "$SKILL_DIR/scripts/build_result_json.py" \
  --case-json /input/case.json \
  --svg /app/output/schematic.svg \
  --pdf /app/output/schematic.pdf \
  --png /app/output/schematic.png \
  --trace /app/output/traceability_map.json \
  --audit /app/output/audit_report.json \
  --changes /app/output/change_records.json \
  --out /app/output/result.json
```

---

## 3. 3-Case Tactical Playbook

| Case Archetype | Required Execution Path | Key Quality Gate |
| :--- | :--- | :--- |
| **1. Paper / PDF → New Schematic** | Extract verbatim text/figures → author `schematic_ir.json` with `source_refs` → `schematic_ir_to_svg.py` | 0 `NODE_OVERLAP`, 0 `CONTAINER_NODE_COLLISION`, `INHIBITION_NOT_TBAR` absent |
| **2. Source-Preserving SVG Edit** | Inspect existing IDs (`probe_env_and_case.py`) → `svg_source_edit.py` (`--patch` or `--text-replace` / `--color-map`) | `geometry_invariant_verified == true`, `sync_legend` inline glyphs intact |
| **3. Data-Bound Multi-Panel Schematic** | Set `panel_label` (`a`, `b`, ...), optional `scale_bar`, pass `--data-csv` → `render_and_audit_svg.py` | `LEGEND_DESYNC` absent, PNG `non_blank == true`, PDF/PNG/EPS/TIFF verified |

---

## 4. Exception Handling & Honest Reporting

| Failure / Edge Condition | Deterministic Recovery |
| :--- | :--- |
| Source text contradicts or leaves a link ambiguous | Render edge with `"relation": "uncertain"` (dashed gray + `?`), record exact quote in `uncertainty[]`; never guess polarity. |
| Missing CJK font in system | Read `probe_env_and_case.py` output; select verified installed CJK font or record explicit limitation in `limitations[]`. |
| Existing SVG has non-standard/missing IDs in Edit Mode | Use `svg_source_edit.py --text-replace "Old=New" --color-map "#old=#new" --out-pdf ... --out-png ...` (or `replace_text` / `recolor` ops in `edit_patch.json`); automatically verifies `geometry_invariant_verified` without wiping original layers. |
| EPS/TIFF backend (`inkscape`/`pdftops`/`PIL`) unavailable | Keep SVG + PDF + PNG exports intact, set `limitations` honestly without fabricating missing formats. |
| Budget running low (>45 requests or >650s) | Immediately export current best verified SVG + PDF/PNG and build honest `result.json` (`status: "partial"` if incomplete). |

---

## 5. Bundled Resources

- `scripts/probe_env_and_case.py`: Environment, font (`fc-list`), renderer, and Harbor case/contract inspector.
- `scripts/schematic_ir_to_svg.py`: Grounded Entity-Relation IR -> 6-layer editable SVG compiler + CSV live refresh + `traceability_map.json`.
- `scripts/svg_source_edit.py`: Universal source-preserving SVG DOM patcher (supports ID-based ops + ID-less `--text-replace`/`--color-map`, `geometry_sha256` invariance proof, legend re-sync, direct PDF/PNG re-export, and `change_records.json`).
- `scripts/render_and_audit_svg.py`: Multi-backend exporter (`rsvg-convert` / `inkscape` / `cairosvg` / `pymupdf`) + geometric/typography/legend/traceability/PNG non-blank auditor.
- `scripts/build_result_json.py`: Harbor `result.json` + Markdown `schematic_provenance_report.md` assembler preserving `case_id` and all `output_contract` fields.
- `references/schematic_grammar.md`: Complete IR schema, visual interaction grammar, layout rules, and DOM preservation contract.
- `references/journal_export_presets.json`: Nature/Science/Cell/IEEE/Academic_CJK print column widths, font minimums, colorblind-safe palettes, and relation styles.
- `examples/minimal_schematic_ir.json` & `examples/minimal_edit_patch.json`: `[EXAMPLE ONLY]` synthetic minimal inputs demonstrating full workflow syntax.
