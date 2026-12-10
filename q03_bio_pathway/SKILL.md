---
name: biological-mechanism-pathway-skill
description: >-
  Generate and source-preservingly edit publication-grade, SBGN-aligned,
  compartment-constrained biological mechanism and signaling pathway diagrams
  from real scientific sources (PDFs, papers, expression tables, experimental
  notes, or existing SVG files). Enforces strict biological nomenclature
  (species-aware italic genes vs upright proteins, complexes with subunits),
  physical transmembrane receptor docking across lipid bilayers, unambiguous
  interaction semantics (activation arrow vs blunt red T-bar inhibition, PTM
  badges +P/+Ub, dashed nuclear translocation, outer-channel feedback loops),
  diverging expression colormap encoding with synchronized colorbar legends,
  multi-format PDF/PNG/EPS/TIFF export, and automated biological/geometric QA.
---

# Biological Mechanism & Pathway Diagram Skill (`biological-mechanism-pathway-skill`)

This Skill executes end-to-end **source-bound biological mechanism & pathway generation and source-preserving SVG editing** under the Harbor / DeepSeek Harness runtime contract.

> **Core Principle**: A biological pathway diagram is a falsifiable mechanistic claim, never decorative clipart. Every entity (gene/protein/complex/receptor/metabolite), subcellular localization, activation/inhibition polarity, PTM badge, and quantitative expression color MUST trace back to real input files, remain natively editable as layered SVG with selectable `<text>`, and pass deterministic biological and geometric verification.

---

## 1. Runtime Contract & Budget Discipline

- **Skill installation root**: `${SKILL_DIR:-/skills/weekly-skill}` (fallback: directory containing this `SKILL.md`).
- **Inputs**: `/input/case.json`, `task.md`, and real source files under `/input/` (PDFs, Markdown/TXT, CSV/TSV/XLSX expression tables, JSON, images, or existing `.svg` pathway drafts). **Never assume biological facts from folder/case labels—always read the actual files and primary biological sources.**
- **Working directory**: `/app/work` (store `env_probe.json`, `pathway_ir.json`, `edit_patch.json`, intermediate artifacts).
- **Final output directory**: `/app/output` (must contain editable `.svg`, real rendered `.pdf` and `.png` previews, `traceability_map.json`, `audit_report.json`, optional `change_records.json`, `pathway_provenance_report.md`, and `/app/output/result.json` preserving `case_id` plus EVERY key in `output_contract`).
- **Execution budget** (64 model requests / 900s): Produce a verified working pathway by Phase 4, then audit and refine in Phase 5–6. Never fabricate missing gene IDs, expression values, p-values, or software states.

---

## 2. Deterministic 7-Phase Execution SOP

### Phase 0: Environment, Font & Case Discovery (1 command)
Run the stdlib-first probe script immediately to inspect `/input/case.json`, `task.md`, `environment/resources.yaml`, real source files, installed CJK/Latin fonts (`fc-list`), and available SVG renderers:

```bash
SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
python3 "$SKILL_DIR/scripts/probe_env_and_case.py" \
  --case-json /input/case.json \
  --out /app/work/env_probe.json
```

Inspect `/app/work/env_probe.json` to confirm:
1. Exact `case_id` and `output_contract` fields required in `/app/output/result.json`.
2. **Mode routing**:
   - **Edit Mode (`source_preserving_edit`)**: If `/input/` supplies an existing `.svg` to revise, preserve its structure with Phase 3B (`svg_source_edit.py`).
   - **Generate Mode (`generate_from_ir`)**: If constructing a biological pathway from papers/notes/tables, use Phase 2 + Phase 3A (`pathway_ir_to_svg.py`).
3. **Safe Font Stack**: Use `recommended_font_family` from probe output so Chinese/English biological labels render crisply without tofu glyphs.

### Phase 1: Grounded Biological Source Reading (Zero Hallucination)
Read ALL actual source documents referenced by `task.md` and `/input/case.json`:
- Extract full PDF text via `pdftotext` or `pymupdf` (`fitz`), and render source figures if needed (`pdftoppm` / `pymupdf`).
- Read CSV/TSV/XLSX expression/fold-change tables verbatim (exact symbol names, `log2FC`, p-values/significance stars, units).
- Consult `$SKILL_DIR/references/bio_nomenclature_rules.md` to normalize entity types without fabricating database IDs:
  - **Genes (`entity_type: "gene"`)**: Human UPPERCASE *italics* (*TP53*, *CCND1*); Mouse/Rat Title-case *italics* (*Trp53*, *Ccnd1*).
  - **Proteins (`protein`)**: Upright (TP53, AKT1, PTEN).
  - **Complexes (`complex`)**: Include explicit `subunits[]` (e.g., PI3K: `["p85", "p110"]`; mTORC1: `["mTOR", "Raptor"]`).
  - **Transmembrane receptors (`receptor`)**: Always assign `compartment: "plasma_membrane"` so the compiler docks them physically across the lipid bilayer.
- **Hard Guardrail**: Never invert activation (`activation`) vs inhibition (`inhibition`), never guess missing directions, and mark hedged/putative interactions (`may`, `putative`, `可能`) as `interaction: "uncertain"`, `verification: "uncertain"`.

### Phase 2: Author Grounded Pathway IR (`/app/work/pathway_ir.json`)
Consult `$SKILL_DIR/references/sbgn_pathway_styles.json` and `$SKILL_DIR/examples/minimal_pathway_ir.json` (for schema syntax ONLY—**never copy example entities or values**).

Verify these 6 biological checklist rules before compiling:
1. **Top-to-Bottom Subcellular Hierarchy**: `extracellular` → `plasma_membrane` (lipid bilayer) → `cytoplasm` (+ optional nested `mitochondria`, `er_golgi`, `endosome_lysosome`) → `nucleus` (dashed nuclear envelope + DNA promoter region).
2. **Transmembrane Docking**: All `receptor` nodes placed in `plasma_membrane` physically straddle the bilayer.
3. **SBGN Interaction Semantics**: `activation` (blue pointed arrow), `inhibition` (red blunt T-bar), `phosphorylation` (`+P` badge), `ubiquitination` (`+Ub` badge), `binding` (purple dot-to-dot), `translocation` (dashed green arrow crossing membrane/nuclear envelope), `transcription` (`Tx`), `feedback_negative` / `feedback_positive` (routed cleanly in dedicated outer channel), `uncertain` (gray dotted arrow + `?`).
4. **Gene Italic Discipline**: Every gene locus uses `entity_type: "gene"` so italic typography is enforced automatically.
5. **Data Encoding & Colorbar Sync**: If source tables supply expression values (`log2FC` / z-score), enable `data_encoding` and populate `data_value` + `sig` directly from the real data table (or pass `--data-csv`).
6. **Traceability**: Populate `source_ref` on every node and edge.

### Phase 2B: Pre-Render Biological IR Logic & Nomenclature Gate
Validate `pathway_ir.json` BEFORE rendering to catch dangling edges, misplaced receptors/genes, contradictory polarities, or human/rodent gene casing mismatches:
```bash
python3 "$SKILL_DIR/scripts/audit_pathway_ir.py" \
  --ir /app/work/pathway_ir.json \
  --out /app/work/ir_audit.json
```

### Phase 3A: Compile 6-Layer Editable Biological Pathway SVG (Generate Mode)
```bash
python3 "$SKILL_DIR/scripts/pathway_ir_to_svg.py" \
  --ir /app/work/pathway_ir.json \
  --out-svg /app/output/pathway.svg \
  --out-trace /app/work/traceability_map.json \
  --font-family "<recommended_font_family_from_probe>"
```
*(Pass `--data-csv /input/<expression.csv>` when tabular data drives node color encoding so values and colorbar stay 100% synchronized.)*

### Phase 3B: Source-Preserving SVG DOM Edit (Edit Mode)
When revising an existing `.svg` from `/input/`, author `/app/work/edit_patch.json` (syntax in `$SKILL_DIR/examples/minimal_edit_patch.json`) or use CLI flags for ID-less third-party SVGs:

```bash
python3 "$SKILL_DIR/scripts/svg_source_edit.py" \
  --in-svg /input/<existing.svg> \
  --patch /app/work/edit_patch.json \
  --out-svg /app/output/pathway.svg \
  --out-changes /app/work/change_records.json
```
*(For ID-less SVGs, use `--text-replace "Old=New"` and `--color-map "#old=#new"`; `geometry_sha256` invariance is verified automatically.)*

### Phase 4: Multi-Format Export & Biological/Geometric QA Audit
Render PDF and ≥300 DPI PNG previews and run deterministic biological + geometric verification:

```bash
python3 "$SKILL_DIR/scripts/render_and_audit_pathway.py" \
  --svg /app/output/pathway.svg \
  --out-pdf /app/output/pathway.pdf \
  --out-png /app/output/pathway.png \
  --dpi 300 \
  --out-audit /app/work/audit_report.json
```

### Phase 5: Iterative Fix Loop & Visual Inspection
- Inspect `/app/work/audit_report.json`. Fix any `NODE_OVERLAP`, `CANVAS_CLIPPING`, `GENE_ITALIC_VIOLATION`, `RECEPTOR_MEMBRANE_MISPLACEMENT`, `INHIBITION_NOT_TBAR`, or `LEGEND_DESYNC` until `ok == true`.
- Visually inspect `/app/output/pathway.png` to confirm legible typography, clear lipid bilayer & receptor docking, distinct T-bar inhibition vs pointed activation, non-crossing feedback loops, and intact CJK/Latin glyphs.

### Phase 6: Package Harbor Contract Output (`/app/output/result.json`)
Copy verification artifacts to `/app/output/` and run `build_result_json.py`:

```bash
cp -f /app/work/traceability_map.json /app/output/traceability_map.json 2>/dev/null || true
cp -f /app/work/audit_report.json /app/output/audit_report.json 2>/dev/null || true
cp -f /app/work/change_records.json /app/output/change_records.json 2>/dev/null || true

python3 "$SKILL_DIR/scripts/build_result_json.py" \
  --case-json /input/case.json \
  --svg /app/output/pathway.svg \
  --pdf /app/output/pathway.pdf \
  --png /app/output/pathway.png \
  --trace /app/output/traceability_map.json \
  --audit /app/output/audit_report.json \
  --changes /app/output/change_records.json \
  --out /app/output/result.json
```

---

## 3. Exception Handling & Honest Reporting

| Failure / Edge Condition | Deterministic Recovery |
| :--- | :--- |
| Ambiguous or hedged interaction in source | Encode as `interaction: "uncertain"`, `verification: "uncertain"` (gray dotted arrow + `?`), log verbatim quote in `uncertainty[]`. |
| Gene vs protein naming ambiguity (e.g. TP53 vs p53) | Keep canonical symbol, record alias in `aliases[]`, enforce italic for `gene` and upright for `protein`; never invent unstated UniProt/KEGG IDs. |
| Source table contradicts diagram text | Do not silently override; retain verified table value or flag discrepancy explicitly in `uncertainty[]` and `pathway_provenance_report.md`. |
| Existing SVG lacks element IDs in Edit Mode | Use `svg_source_edit.py --text-replace "Old=New" --color-map "#old=#new"` to patch DOM in place with `geometry_sha256` proof. |
| Missing optional EPS/TIFF exporter | Preserve verified SVG + PDF + PNG exports and report honest limitation in `export_checks.limitations`. |

---

## 4. Bundled Resources

- `scripts/probe_env_and_case.py`: Environment, CJK/Latin font (`fc-list`), backend, table, and Harbor case/contract inspector.
- `scripts/audit_pathway_ir.py`: V4 Pre-render biological IR logic, compartment topology, polarity consistency, and species-aware gene nomenclature auditor.
- `scripts/pathway_ir_to_svg.py`: SBGN-aligned V4 compartment/membrane pathway IR → 6-layer editable SVG compiler (obstacle-aware edge routing avoiding non-endpoint nodes, explicit per-element sans-serif/CJK `font-family`, universal explicit dashed subpaths & vector endpoints for PyMuPDF/librsvg parity, shared-port spreading, collision-free edge label pills, wrapping auto-bilingual legend, schema alias normalization, `--data-csv` live expression binding) + `traceability_map.json`.
- `scripts/svg_source_edit.py`: Universal source-preserving SVG DOM patcher (V4 `add_edge` & `sync_legend` with explicit `font-family`, dashed subpaths, and tangent-aware vector T-bar/arrow glyphs, ID-less `--text-replace`/`--color-map`, `geometry_sha256` proof, `change_records.json`).
- `scripts/render_and_audit_pathway.py`: Multi-backend exporter + biological/geometric auditor (`EDGE_NODE_CROSSING`, `GENE_ITALIC_CHECK`, `RECEPTOR_MEMBRANE_CHECK`, `INHIBITION_TBAR_CHECK`, `LABEL_NODE_OVERLAP`, `LEGEND_SYNC_CHECK`, `LEGEND_OVERFLOW`, `NODE_OVERLAP`, PNG non-blank verification).
- `scripts/build_result_json.py`: Harbor `result.json` + Markdown `pathway_provenance_report.md` assembler preserving `case_id` and all `output_contract` fields.
- `references/sbgn_pathway_styles.json`: Nature/Cell/Science/Academic_CJK presets, compartment styles, 8 SBGN entity shapes, 11 interaction styles, and diverging expression colormap.
- `references/bio_nomenclature_rules.md`: Species-aware gene/protein typography, transmembrane docking, interaction polarity, and uncertainty rules.
- `examples/minimal_pathway_ir.json` & `examples/minimal_edit_patch.json`: `[EXAMPLE ONLY]` synthetic minimal inputs demonstrating full workflow syntax.
