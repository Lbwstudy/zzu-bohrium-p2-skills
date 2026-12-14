---
name: academic-ppt-template-adapt-skill
description: >-
  Faithfully adapt academic presentations (either migrating an existing .pptx
  deck or compiling structured scientific materials) onto a frozen target
  PowerPoint (.pptx/.potx) template with verifiable SlideMaster/Theme/Layout
  inheritance, explainable typography ladder overflow prevention, WCAG 2.1
  color contrast enforcement, aspect-ratio-locked figure scaling (zero
  stretching), whole-deck batch consistency across EVERY slide (uniform title
  anchor, fonts, footers, slide numbers), and LibreOffice PDF/PNG export
  parity auditing under the Bohrium/Harbor runtime contract.
---

# Academic PPT Template & Format Adaptation Skill (`academic-ppt-template-adapt-skill`)

This Skill migrates existing academic decks or structured research materials onto a **frozen target `.pptx` template** with **provable master inheritance, zero overflow, WCAG-safe typography, zero image distortion, and 100% whole-deck batch consistency** under the Harbor / DeepSeek Harness runtime contract.

> **Core Principle**: Template adaptation is NEVER "recolor slides 1–3 and leave the rest broken." Every slide from 1 to N MUST truly inherit the target `slideMaster` / `slideLayouts` / `theme1.xml`, stay inside safe content margins via an explainable typography ladder, lock figure aspect ratios (`distortion <= 2%`), pass WCAG contrast checks, and maintain identical title anchors, fonts, footers, and page numbers across the entire deck.

---

## 1. Runtime Contract & Scope

- **Skill root**: `${SKILL_DIR:-/skills/weekly-skill}` (fallback: directory containing this `SKILL.md`).
- **Inputs**: `/input/case.json`, `task.md`, organizer-frozen target template `.pptx`/`.potx`, and either an existing source `.pptx` to migrate OR paper/text/figure materials to format into the template.
- **Outputs under `/app/output/`**: Adapted editable `.pptx`, rendered `.pdf` + per-slide `.png` previews, `template_contract.json`, `adaptation_report.json`, `template_fidelity_audit.json`, and `/app/output/result.json` preserving `case_id` and ALL `output_contract` fields.

---

## 2. Deterministic 6-Phase Execution SOP

### Phase 0: Environment, Fonts, Target Template & Source Deck Probe
```bash
SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
python3 "$SKILL_DIR/scripts/probe_env_and_case.py" \
  --case-json /input/case.json \
  --out /app/work/env_probe.json
```
Identify the exact **target template `.pptx`** (`role_guess: "target_template"`), optional **source starting deck `.pptx`** (`role_guess: "source_deck"`), verified CJK+Latin font pair (`fc-list`), `soffice` availability, and `output_contract` keys.

### Phase 1: Extract Target Template Contract (`template_contract.json`)
NEVER guess placeholder positions, theme colors, or slide dimensions. Extract the full OOXML contract of the frozen target template first:
```bash
python3 "$SKILL_DIR/scripts/inspect_pptx_template.py" \
  --template /input/<target_template.pptx> \
  --out /app/output/template_contract.json
```
Review `/app/output/template_contract.json` for:
- Exact slide dimensions & aspect ratio (`16:9` vs `4:3`)
- Master & theme SHA-256 fingerprints
- Theme palette + WCAG 2.1 contrast scores against `lt1`
- Available SlideLayouts, placeholder bounding boxes, and detected `master_decorations` (logos/banners automatically avoided by `safe_content_box_emu`)

### Phase 2: Adapt Deck or Structured Content onto Target Template
Consult `$SKILL_DIR/references/typography_and_layout_rules.json`:
- **Mode A (Migrate Existing Source `.pptx` → Frozen Target Template)**:
  ```bash
  python3 "$SKILL_DIR/scripts/adapt_deck_to_template.py" \
    --template /input/<target_template.pptx> \
    --source-pptx /input/<source_deck.pptx> \
    --font-name "<recommended_cjk_or_latin_font>" \
    --footer "<conference_or_lab_footer>" \
    --work-img-dir /app/work/migrated_imgs \
    --out-pptx /app/output/adapted_presentation.pptx \
    --out-report /app/output/adaptation_report.json
  ```
- **Mode B (Adapt Paper/Material Content IR → Frozen Target Template)** (schema in `$SKILL_DIR/examples/minimal_content_ir.json`, `[EXAMPLE ONLY]`):
  First extract verbatim text, captions, and embedded figures from any input paper PDF/MD/TXT (never guess numbers):
  ```bash
  python3 "$SKILL_DIR/scripts/extract_paper_materials.py" \
    --input /input/<paper.pdf> \
    --extract-images-dir /app/work/paper_figures \
    --out /app/work/paper_index.json
  ```
  Then compile `/app/work/content_ir.json` onto the frozen template:
  ```bash
  python3 "$SKILL_DIR/scripts/adapt_deck_to_template.py" \
    --template /input/<target_template.pptx> \
    --content-ir /app/work/content_ir.json \
    --asset-dir /app/work/paper_figures \
    --font-name "<recommended_cjk_or_latin_font>" \
    --footer "<conference_or_lab_footer>" \
    --out-pptx /app/output/adapted_presentation.pptx \
    --out-report /app/output/adaptation_report.json
  ```

### Phase 3: Whole-Deck Fidelity, Batch Consistency, WCAG & Export Parity Audit
Independently audit EVERY slide (1..N) against the frozen target template and export real PDF + per-slide PNG previews:
```bash
python3 "$SKILL_DIR/scripts/audit_template_fidelity.py" \
  --pptx /app/output/adapted_presentation.pptx \
  --template /input/<target_template.pptx> \
  --source-pptx /input/<source_deck.pptx> \
  --out-pdf /app/output/adapted_presentation.pdf \
  --out-png-dir /app/output/slide_previews \
  --out-audit /app/output/template_fidelity_audit.json
```
*(Omit `--source-pptx` only in Mode B when adapting from a paper rather than an existing `.pptx` deck.)*
Verify ALL hard checks pass (`ok == true`):
1. `template_master_inherited == true` (SHA-256 of `slideMaster` & `theme` preserved)
2. `batch_consistency.title_jitter_mm` ≤ 2.0 mm across ALL content slides
3. `unique_font_profiles == 1` (both Latin and East Asian `a:ea` fonts set) and `slides_missing_footer == []`
4. Zero shape-fill-aware `WCAG_CONTRAST_FAILURE`, zero `IMAGE_ASPECT_DISTORTION`, zero `TEXT_OVERFLOW_RISK`, zero `SOURCE_CONTENT_LOSS` (tables/figures/slides preserved when `--source-pptx` is passed), and `EXPORT_PAGE_COUNT_MISMATCH` absent.

Visually inspect `/app/output/slide_previews/slide_*.png` across early, middle, and final slides to confirm zero clipping, intact tables/figures, or font substitution.

### Phase 4: Package Harbor Contract Output (`/app/output/result.json`)
```bash
python3 "$SKILL_DIR/scripts/build_result_json.py" \
  --case-json /input/case.json \
  --pptx /app/output/adapted_presentation.pptx \
  --pdf /app/output/adapted_presentation.pdf \
  --png-dir /app/output/slide_previews \
  --template-contract /app/output/template_contract.json \
  --adapt-report /app/output/adaptation_report.json \
  --fidelity-audit /app/output/template_fidelity_audit.json \
  --out /app/output/result.json
```
