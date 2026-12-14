---
name: academic-ppt-gen-edit-skill
description: Generate new academic PowerPoint decks or perform surgical, master-preserving in-place edits (titles, bullets, cross-run text replacement, native tables, figures, speaker notes) with snapshot/diff/rollback and automated terminology QA.
---

# Academic PPT Generation & Precision Editing Skill (`academic-ppt-gen-edit-skill`)

Create clean academic decks from scratch OR perform **surgical, non-destructive edits** on an existing `.pptx` while preserving the slide master, untouched slides, formatting, and domain terminology.

## Exact 3-Step Pipeline (Run in Order)

### Step 1 — Intake & Existing Deck Inventory
Inspect `/input/case.json`, `task.md`, source documents, templates, and every slide of any existing `.pptx`:
```bash
python3 scripts/intake.py --case-json /input/case.json --work-dir /app/work --out /app/work/intake.json
```
Read `/app/work/intake.json`:
- If a starting `.pptx` exists and the user asks to revise/edit it, use `--mode patch` (never rebuild from scratch and lose untouched slides or the slide master!).
- If building a new deck from text/paper/outline, write `/app/work/deck_spec.json` and use `--mode generate`.

### Step 2 — Generate or Surgically Patch (.pptx)
**Patch Mode** (auto-snapshots `before_patch.pptx`, preserves slide master & untouched slides):
```bash
python3 scripts/build_or_edit.py --mode patch \
  --in-pptx /input/<source>.pptx \
  --patch /app/work/patch.json \
  --out-pptx /app/output/deck.pptx \
  --out-changes /app/work/change_records.json
```
Supported patch ops (`references/schema.md`): `replace_text` (cross-run, includes `<a:tbl>` tables), `update_title`, `update_bullets`, `update_notes` (creates missing `notesSlide`), `update_table`, `swap_figure`, `add_slide`. Use `--mode diff` or `--mode rollback` if needed.

**Generate Mode**:
```bash
python3 scripts/build_or_edit.py --mode generate \
  --spec /app/work/deck_spec.json \
  --out-pptx /app/output/deck.pptx
```

### Step 3 — Audit, Render PDF/PNG & Package Harbor Outputs
```bash
python3 scripts/verify_and_package.py \
  --case-json /input/case.json \
  --pptx /app/output/deck.pptx \
  --out-pdf /app/output/deck.pdf \
  --png-dir /app/output/slides_png \
  --evidence-map /app/work/change_records.json \
  --out-result /app/output/result.json
```
In Patch Mode, pass `--baseline-pptx /input/<source>.pptx` to verify `master_preserved: true`; pass `--glossary "TermA,TermB"` when domain terminology consistency is required (auditor scans BOTH text boxes and `<a:tbl>` tables).
