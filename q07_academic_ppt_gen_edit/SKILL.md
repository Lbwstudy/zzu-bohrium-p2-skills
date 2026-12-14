---
name: academic-ppt-gen-edit-skill
description: >-
  Generate and source-preservingly edit academic PowerPoint (.pptx) decks with
  immutable version snapshots, slide-level structural diffing, safe rollback,
  terminology/symbol glossary locking, original-vs-redrawn figure citation rules,
  and LibreOffice PDF/PNG visual verification. Supports generating decks onto
  organizer-frozen templates OR applying targeted edits (condense, expand,
  audience shift, translation, figure swap) to an existing starting deck while
  proving SlideMaster, Theme, Layouts, and untouched slides remain byte-identical
  under the Bohrium/Harbor runtime contract.
---

# Academic PPT Generation & Targeted Editing Skill (`academic-ppt-gen-edit-skill`)

This Skill supports both **building new academic slide decks on frozen templates** and **multi-round, versioned, byte-preserving targeted slide editing** under the Harbor / DeepSeek Harness runtime contract.

> **Core Principle**: Editing Slide 2 must NEVER corrupt the SlideMaster, Theme, or Slides 1, 3, 4... Every editing round captures an immutable snapshot (`v1 -> v2`), produces a verifiable slide-level diff proving `master_preserved == true`, enforces a locked terminology/metric glossary (zero rounded-from-memory drift), and supports instant safe rollback.

---

## 1. Runtime Contract & Scope

- **Skill root**: `${SKILL_DIR:-/skills/weekly-skill}` (fallback: directory containing this `SKILL.md`).
- **Inputs**: `/input/case.json`, `task.md`, source paper/tables/figures, organizer-frozen template `.pptx`, and/or an existing starting `.pptx` to edit. **Always inspect actual input files; never invent curves or approximate numbers.**
- **Outputs under `/app/output/`**: Final editable `.pptx`, rendered `.pdf` + per-slide `.png` previews, `slide_diff.json` (when editing/iterating), `deck_audit.json`, `change_log.json`, and `/app/output/result.json` retaining `case_id` and ALL `output_contract` fields.

---

## 2. Deterministic 6-Phase Execution SOP

### Phase 0: Environment, Starting Deck & Template Probe
```bash
SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
python3 "$SKILL_DIR/scripts/probe_env_and_case.py" \
  --case-json /input/case.json \
  --out /app/work/env_probe.json
```
Check `recommended_mode`:
- `"patch"`: An existing starting `.pptx` is present to modify → run Phase 1 (snapshot `v0`) + Phase 2B (targeted patch).
- `"generate"`: Build from paper/outline onto template `.pptx` → run Phase 2A (generate `v1`) + Phase 1 (snapshot `v1`), then optional refinement patch `v2`.

### Phase 1: Capture Baseline Snapshot & Lock Terminology Glossary
Before ANY edit on an existing `.pptx` (or right after generating `v1`), archive an immutable baseline snapshot:

```bash
python3 "$SKILL_DIR/scripts/deck_snapshot_diff.py" snapshot \
  --pptx /input/<starting_deck.pptx> \
  --version v1 \
  --store-dir /app/work/versions \
  --out /app/work/versions/v1_snapshot.json
```
Read `$SKILL_DIR/references/gen_edit_protocol.md` and list all immutable scientific terms, symbols, units, sample sizes, and metrics from the source material for Phase 4 `--glossary` auditing. When generating from a paper PDF/MD/TXT, extract verbatim text, headings, captions, and figures first with `extract_paper_materials.py`:
```bash
python3 "$SKILL_DIR/scripts/extract_paper_materials.py" \
  --input /input/<paper.pdf> \
  --extract-images-dir /app/work/paper_figures \
  --out /app/work/paper_index.json
```
Distinguish figures that MUST remain `original_only` (microscopy, raw spectra, gels, photos) vs tabular charts permitted as `redrawn_from_table`.

### Phase 2A: Generate Deck on Frozen Template (Generate Mode)
Author `/app/work/deck_spec.json` (syntax in `$SKILL_DIR/examples/minimal_deck_spec.json`, `[EXAMPLE ONLY]`; supports `takeaway`, `metrics` KPI cards, `bullets`, aspect-locked `figure` + `caption`, native `table` with `headers`/`rows` alongside `figure`, `source_citation`, and `speaker_notes`):
```bash
python3 "$SKILL_DIR/scripts/generate_or_patch_deck.py" \
  --mode generate \
  --spec /app/work/deck_spec.json \
  --template /input/<template.pptx> \
  --asset-dir /input \
  --font-name "<recommended_font_from_probe>" \
  --out-pptx /app/output/presentation.pptx \
  --out-log /app/output/change_log.json
```

### Phase 2B: Targeted Byte-Preserving Slide Patch (Patch Mode)
Author `/app/work/edit_ops.json` (`update_title`, `update_bullets`, `replace_text`, `update_notes`, `update_table`, `swap_figure`; syntax in `$SKILL_DIR/examples/minimal_edit_ops.json`):
```bash
python3 "$SKILL_DIR/scripts/generate_or_patch_deck.py" \
  --mode patch \
  --in-pptx /app/work/versions/v1.pptx \
  --patch /app/work/edit_ops.json \
  --font-name "<recommended_font_from_probe>" \
  --out-pptx /app/output/presentation.pptx \
  --out-log /app/output/change_log.json
```

### Phase 3: Snapshot New Version & Verify Slide-Level Diff
```bash
python3 "$SKILL_DIR/scripts/deck_snapshot_diff.py" snapshot \
  --pptx /app/output/presentation.pptx \
  --version v2 \
  --store-dir /app/work/versions \
  --out /app/work/versions/v2_snapshot.json

python3 "$SKILL_DIR/scripts/deck_snapshot_diff.py" diff \
  --before /app/work/versions/v1_snapshot.json \
  --after /app/work/versions/v2_snapshot.json \
  --out /app/output/slide_diff.json
```
Verify `master_preserved == true` and that `untouched_slides_byte_identical` includes every slide that should NOT have changed. If a regression occurred, roll back cleanly:
```bash
python3 "$SKILL_DIR/scripts/deck_snapshot_diff.py" rollback \
  --snapshot /app/work/versions/v1_snapshot.json \
  --target-pptx /app/output/presentation.pptx \
  --reason "Reverting layout regression" \
  --out-log /app/work/rollback_log.json
```

### Phase 4: Audit Overflow, Master Preservation & Terminology Lock + Render PDF/PNG
```bash
python3 "$SKILL_DIR/scripts/audit_and_render_deck.py" \
  --pptx /app/output/presentation.pptx \
  --diff-json /app/output/slide_diff.json \
  --glossary "<key_term_1>" --glossary "<key_metric_2>" \
  --out-pdf /app/output/presentation.pdf \
  --out-png-dir /app/output/slide_previews \
  --out-audit /app/output/deck_audit.json
```

### Phase 5: Package Harbor Contract Output (`/app/output/result.json`)
```bash
python3 "$SKILL_DIR/scripts/build_result_json.py" \
  --case-json /input/case.json \
  --pptx /app/output/presentation.pptx \
  --pdf /app/output/presentation.pdf \
  --png-dir /app/output/slide_previews \
  --diff-json /app/output/slide_diff.json \
  --change-log /app/output/change_log.json \
  --audit /app/output/deck_audit.json \
  --out /app/output/result.json
```
