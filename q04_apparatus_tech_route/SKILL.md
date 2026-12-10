---
name: apparatus-tech-route-skill
description: >-
  Generate and source-preservingly edit traceable, layered scientific
  experimental apparatus diagrams (P&ID / experimental rigs), numbered process
  flowcharts, material/energy/information stream diagrams, and staged technical
  roadmaps from real scientific methods, BOMs, proposals, or existing SVG drafts.
  Enforces homogeneous unit disambiguation (P-1/P-2, V-1/V-2), material balance
  & zero dead-end pipe auditing, strict step-number sequence validation, named
  port snapping, colorblind-safe multi-stream encoding (material, energy,
  information, recycle, waste, dependency, uncertain), 7-layer editable SVG
  compilation, and automated PDF/PNG rendering QA under the Bohrium/Harbor
  runtime contract.
---

# Experimental Apparatus & Technical Route Diagram Skill (`apparatus-tech-route-skill`)

This Skill produces **scientifically accurate, source-traceable, natively editable experimental apparatus diagrams, step-numbered process flowcharts, and multi-phase technical roadmaps** under the Harbor / DeepSeek Harness runtime contract.

> **Core Principle**: A single reversed arrow, skipped step, or fabricated pipe changes the scientific meaning of an experiment. Every unit, port connection, step number, and stream flow MUST be extracted verbatim from real input files, validated for material conservation and step continuity BEFORE rendering, and delivered as a 7-layer editable SVG + real rendered PDF/PNG previews.

---

## 1. Runtime Contract & Scope Boundaries

- **Skill root**: `${SKILL_DIR:-/skills/weekly-skill}` (fallback: directory containing this `SKILL.md`).
- **Inputs**: `/input/case.json`, `task.md`, and real source files (PDF papers, Methods/BOM text, experimental procedures, funding proposals, or existing `.svg` drafts). **Never assume details from domain labels—always read actual files.**
- **Scope**: Apparatus structure, step sequence, material/energy/information flow, staged technical roadmaps, and editable export compliance. Does **not** perform numerical curve fitting or judge experimental design validity.
- **Working & Output directories**: Work under `/app/work`; deliver final editable `.svg`, rendered `.pdf` & ≥300 DPI `.png`, `traceability_map.json`, `topology_audit.json`, `svg_audit.json`, optional `change_records.json`, and `/app/output/result.json` preserving `case_id` and ALL `output_contract` fields.
- **Budget discipline** (64 requests / 900s): Save an audited working deliverable early (Phase 4), then iterate cleanly if needed.

---

## 2. Deterministic 6-Phase Execution SOP

### Phase 0: Environment, Font & Case Probe
```bash
SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
python3 "$SKILL_DIR/scripts/probe_env_and_case.py" \
  --case-json /input/case.json \
  --out /app/work/env_probe.json
```
Check `/app/work/env_probe.json` for `case_id`, `output_contract`, real source files, whether existing editable SVGs require `source_preserving_edit` mode, and verified installed CJK/Latin font stacks (`fc-list`).

### Phase 1: Grounded Extraction of Units, Ports, Steps, Streams & Uncertainties
Read all actual source files and consult `$SKILL_DIR/references/flow_conventions.md` and `$SKILL_DIR/references/apparatus_symbols.json`:
1. **Units & Disambiguation**: Extract every component (`type` from the 17 vector stencils in `apparatus_symbols.json`), assign unique `tag`s whenever 2+ homogeneous components exist (e.g., `P-1` Feed Pump vs `P-2` Recycle Pump), and capture exact `specs` + `source_ref`.
2. **Steps & Phases**: Extract exact numbered `step_number` (`1..N`) matching source order and `phases[]` (`Phase 1..K`) for roadmaps.
3. **Streams**: Classify every connection strictly as `material`, `energy`, `information`, `recycle`, `waste`, `dependency`, or `uncertain` (dashed gray + `?` whenever a pipe/sensor interface is unstated or ambiguous in source—never invent solid pipes!).

### Phase 2: Author IR (`/app/work/route_ir.json`) & Run Pre-Render Topology Audit
Author `/app/work/route_ir.json` (see `$SKILL_DIR/examples/minimal_apparatus_ir.json` and `examples/minimal_tech_route_ir.json` for `[EXAMPLE ONLY]` schema syntax; defensive aliases `stages[]`/`stage_id`/`step_no`/`branch_label`/`is_recycle` are also supported) and IMMEDIATELY validate topology BEFORE drawing:

```bash
python3 "$SKILL_DIR/scripts/audit_route_topology.py" \
  --ir /app/work/route_ir.json \
  --out /app/output/topology_audit.json
```
Fix ANY flagged issue (`HOMOGENEOUS_UNIT_MISSING_TAG`, `STEP_NUMBER_GAP`, `REVERSED_STEP_FLOW`, `DEAD_END_MATERIAL_UNIT`, `MISSING_MATERIAL_INLET`, `BROKEN_STREAM_SOURCE/TARGET`) before compiling.

### Phase 3A: Compile 7-Layer Editable SVG (Generate Mode)
```bash
python3 "$SKILL_DIR/scripts/route_ir_to_svg.py" \
  --ir /app/work/route_ir.json \
  --out-svg /app/output/apparatus_route.svg \
  --out-trace /app/output/traceability_map.json \
  --font-family "<recommended_font_family_from_probe>"
```

### Phase 3B: Source-Preserving SVG Edit (Edit Mode)
If `/input/` already provides an editable `.svg`, patch it cleanly without destroying untouched layers or `<defs>`:
```bash
python3 "$SKILL_DIR/scripts/svg_source_edit.py" \
  --in-svg /input/<existing.svg> \
  --patch /app/work/edit_patch.json \
  --out-svg /app/output/apparatus_route.svg \
  --out-changes /app/output/change_records.json
```

### Phase 4: Render PDF/PNG Previews & Run Visual/DOM QA Audit
```bash
python3 "$SKILL_DIR/scripts/render_and_audit_svg.py" \
  --svg /app/output/apparatus_route.svg \
  --out-pdf /app/output/apparatus_route.pdf \
  --out-png /app/output/apparatus_route.png \
  --dpi 300 \
  --out-audit /app/output/svg_audit.json
```
Verify `audit.passed == true` (zero unit overlaps, zero label-on-unit or label-on-label collisions, zero stream-through-unit crossings, zero canvas clipping, 100% stream-to-legend sync with inline arrowheads, editable `<text>`, safe CJK font stack) and visually inspect `/app/output/apparatus_route.png`.

### Phase 5: Package Harbor Contract Output (`/app/output/result.json`)
```bash
python3 "$SKILL_DIR/scripts/build_result_json.py" \
  --case-json /input/case.json \
  --svg /app/output/apparatus_route.svg \
  --pdf /app/output/apparatus_route.pdf \
  --png /app/output/apparatus_route.png \
  --trace /app/output/traceability_map.json \
  --topo-audit /app/output/topology_audit.json \
  --svg-audit /app/output/svg_audit.json \
  --changes /app/output/change_records.json \
  --out /app/output/result.json
```

---

## 3. Bundled Resources

- `scripts/probe_env_and_case.py`: Environment, font (`fc-list`), renderer, and Harbor case/contract inspector.
- `scripts/audit_route_topology.py`: Pre-render topological validator (homogeneous unit tags, step continuity, material balance/dead-end pipes, decision branches, `zoom_target` & cross-phase links, uncertainty extraction, plus schema alias normalization).
- `scripts/route_ir_to_svg.py`: V3 7-layer vector apparatus/process/roadmap SVG compiler (17 distinct P&ID stencils + `inset_zoom` callouts, universal explicit dashed subpaths & single inline vector arrowheads for 100% cross-renderer fidelity, dynamic column gutters, shared-port spreading, obstacle-free routing, collision-free label pill placement, auto-bilingual legend) + `traceability_map.json`.
- `scripts/svg_source_edit.py`: Universal source-preserving SVG DOM patcher (supports ID-based ops + ID-less `--text-replace`/`--color-map`/`--transparent-bg`, `geometry_sha256` invariance proof, direct PDF/PNG re-export, and `change_records.json`).
- `scripts/render_and_audit_svg.py`: Multi-backend PDF/PNG exporter + geometric/crossing/label-overlap/legend-arrowhead/font/PNG non-blank auditor.
- `scripts/build_result_json.py`: Harbor `result.json` + Markdown `route_provenance_report.md` packager preserving `case_id` and all `output_contract` fields.
- `references/apparatus_symbols.json` & `references/flow_conventions.md`: 17 vector stencils, named port catalog, 7 colorblind-safe stream styles, and engineering drafting conventions.
- `examples/minimal_apparatus_ir.json` & `examples/minimal_tech_route_ir.json`: `[EXAMPLE ONLY]` synthetic apparatus P&ID and 3-phase technical roadmap inputs.
