---
name: academic-talk-organization-skill
description: Organize and build audience- and duration-calibrated academic talks (conference, group meeting, thesis defense, review panel) with explicit pacing budgets, Evidence Strength badges, 3-part speaker notes, and dedicated Q&A Backup slides.
---

# Academic Talk Organization Skill (`academic-talk-organization-skill`)

Design and generate a **high-impact, audience-tailored academic presentation** calibrated to the exact speaking duration (`conference`, `group_meeting`, `defense`, `review_panel`), complete with Evidence Strength tags, pacing cues, and a dedicated **Q&A Backup Appendix**.

## Exact 3-Step Pipeline (Run in Order)

### Step 1 — Intake & Talk Budget Planning
Inspect `/input/case.json`, `task.md`, source papers/materials, and any template:
```bash
python3 scripts/intake.py --case-json /input/case.json --work-dir /app/work --out /app/work/intake.json
python3 scripts/build_or_edit.py --mode plan --audience <conference|group_meeting|defense|review_panel> --minutes <N> --out-plan /app/work/talk_plan.json
```
Use `/app/work/talk_plan.json` to structure `/app/work/talk_spec.json` (`references/schema.md` & `assets/example_spec.json`):
- Stay strictly within the main-slide pacing budget (`~1.1–1.6 min/slide`); offload secondary ablations, proofs, or reviewer anticipations to `backup_slides` (`is_backup: true`).
- Tag every empirical claim slide with `evidence_strength` (`"High"` / `"Moderate"` / `"Preliminary"`).

### Step 2 — Generate Calibrated Talk Deck (.pptx)
```bash
python3 scripts/build_or_edit.py --mode generate \
  --spec /app/work/talk_spec.json \
  --out-pptx /app/output/deck.pptx \
  --out-plan /app/work/talk_plan.json
```
Add `--template /input/<template>.pptx` (or `.potx`) if a template is supplied.

### Step 3 — Audit, Render PDF/PNG & Package Harbor Outputs
```bash
python3 scripts/verify_and_package.py \
  --case-json /input/case.json \
  --pptx /app/output/deck.pptx \
  --out-pdf /app/output/deck.pdf \
  --png-dir /app/output/slides_png \
  --evidence-map /app/work/talk_plan.json \
  --out-result /app/output/result.json
```
Confirm `audit_passed: true`, zero `issues`, and complete `/app/output/result.json` fields matching `output_contract`.
