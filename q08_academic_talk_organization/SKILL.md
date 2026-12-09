---
name: academic-talk-organization-skill
description: >-
  Organize scientific research materials into audience- and duration-calibrated
  academic presentations (.pptx + speaker notes + Q&A preparation bank) under
  the Bohrium/Harbor runtime contract. Converts vague talk goals into checkable
  outcomes, allocates section time and slide budgets by audience profile (group
  meeting, thesis defense, grant/paper review, conference peers,
  interdisciplinary), enforces one-claim-per-slide with 4-level evidence
  strength tags (strong/moderate/exploratory/limited) and automated overclaim
  detection, separates Main Deck vs Backup Slides, prepares 4-category Q&A
  responses (mechanism, data/statistics, controls/baselines, limitations/scope),
  and renders verified PDF/PNG previews.
---

# Academic Talk Organization Skill (`academic-talk-organization-skill`)

This Skill organizes fixed scientific materials into **audience-tailored, time-calibrated, evidence-graded, Q&A-ready academic presentations** under the Harbor / DeepSeek Harness runtime contract.

> **Core Principle**: The same paper requires radically different slide selection, jargon explanation, and depth for a 5-minute review panel vs. a 20-minute lab group meeting or thesis defense. Every slide MUST serve a checkable report goal, fit the real speaking-time budget, grade its claim's evidence strength honestly (`strong | moderate | exploratory | limited` — zero overclaiming!), and separate onstage Main Slides from Backup Q&A Slides.

---

## 1. Runtime Contract & Scope

- **Skill root**: `${SKILL_DIR:-/skills/weekly-skill}` (fallback: directory containing this `SKILL.md`).
- **Inputs**: `/input/case.json`, `task.md`, source paper/data/figures, organizer-frozen template `.pptx`, and fixed `audience` / `duration_minutes` / `max_slides` rules. **Never invent data or inflate exploratory results into proven conclusions.**
- **Outputs under `/app/output/`**: Editable `.pptx` (Main Deck + Backup Slides divider + Backup Slides), rendered `.pdf` + per-slide `.png` previews, `evidence_and_qa_map.json`, `plan_validation.json`, `deck_audit.json`, and `/app/output/result.json` retaining `case_id` and ALL `output_contract` fields.

---

## 2. Deterministic 6-Phase Execution SOP

### Phase 0: Environment, Talk Constraints & Template Probe
```bash
SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
python3 "$SKILL_DIR/scripts/probe_env_and_case.py" \
  --case-json /input/case.json \
  --out /app/work/env_probe.json
```
Extract `audience`, `duration_minutes`, `max_main_slides`, `language`, template `.pptx` path, verified CJK/Latin font, and required `output_contract` fields.

### Phase 1: Compute Deterministic Audience & Duration Budget
Consult `$SKILL_DIR/references/audience_pacing_profiles.json` and run the pacing calculator BEFORE drafting slides:
```bash
python3 "$SKILL_DIR/scripts/plan_talk_budget.py" budget \
  --audience <group_meeting|thesis_defense|grant_or_paper_review|conference_peers|interdisciplinary> \
  --duration-min <minutes> \
  --max-slides <max_main_slides> \
  --lang <zh|en> \
  --out /app/work/talk_budget.json
```

### Phase 2: Author Grounded `talk_plan.json` & Validate Pacing, Evidence Strength & Q&A
Read ALL actual source materials thoroughly, then author `/app/work/talk_plan.json` (syntax in `$SKILL_DIR/examples/minimal_talk_plan.json`, `[EXAMPLE ONLY]`):
1. **Checkable `report_goal`**: Explicitly define what decision or understanding the talk must achieve.
2. **Narrative Arc (NOT Paper TOC)**: Sequence `main_slides[]` along Problem → Method → Controlled Results → Limitations/Takeaways respecting `talk_budget.json` section ratios and `max_main_slides`.
3. **One Claim + Evidence Strength per Slide**: Tag every content slide `strong`, `moderate`, `exploratory`, or `limited`, with exact `source_refs[]`. Never use "proves" / "彻底解决" on `exploratory` or `limited` claims!
4. **Main vs. Backup Partition + 4-Category Q&A Bank**: Move secondary controls, detailed protocols, and preliminary follow-ups to `backup_slides[]` (`B1`, `B2`, ...), and author `qa_bank[]` covering all 4 scrutiny axes (`mechanism`, `data_statistics`, `controls_baselines`, `limitations_scope`) with consistent answers citing exact source locators and backup slide IDs.

Validate BEFORE compiling:
```bash
python3 "$SKILL_DIR/scripts/plan_talk_budget.py" validate \
  --plan /app/work/talk_plan.json \
  --out /app/output/plan_validation.json
```
Fix ANY flagged `MAIN_SLIDE_BUDGET_EXCEEDED`, `DURATION_BUDGET_OVERRUN`, `OVERCLAIM_VS_EVIDENCE_STRENGTH`, or `BROKEN_QA_BACKUP_REF` issue until `ok == true`.

### Phase 3: Compile Main + Backup Editable `.pptx` & `evidence_and_qa_map.json`
```bash
python3 "$SKILL_DIR/scripts/compile_talk_deck.py" \
  --plan /app/work/talk_plan.json \
  --template /input/<template.pptx> \
  --font-name "<recommended_font_from_probe>" \
  --out-pptx /app/output/presentation.pptx \
  --out-map /app/output/evidence_and_qa_map.json
```
- `compile_talk_deck.py` automatically renders each slide's `"claim"` as a highlighted Core Claim callout box, `"evidence_strength"` + `"time_sec"` as a color-coded pill badge, `"bullets"` as structured numbered cards, and optional `"metrics"` (`[{"value": "...", "label": "..."}]`) as a KPI highlight strip—all 100% native editable shapes.

### Phase 4: Audit Slide Overflow, Speaker-Note Non-Redundancy & Render PDF/PNG
```bash
python3 "$SKILL_DIR/scripts/audit_and_render_deck.py" \
  --pptx /app/output/presentation.pptx \
  --plan-audit /app/output/plan_validation.json \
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
  --ev-qa-map /app/output/evidence_and_qa_map.json \
  --plan-audit /app/output/plan_validation.json \
  --deck-audit /app/output/deck_audit.json \
  --out /app/output/result.json
```
