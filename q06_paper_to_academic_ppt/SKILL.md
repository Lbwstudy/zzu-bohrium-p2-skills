---
name: paper-to-academic-ppt-skill
description: >-
  Convert scientific research papers (PDF/Markdown/LaTeX) into structured,
  speakable, template-compliant, editable academic PowerPoint (.pptx) decks with
  slide-level evidence mapping, non-redundant speaker notes, and LibreOffice
  PDF/PNG visual verification. Rewrites paper narratives around core question,
  method, results, and limitations (never pasting raw paragraphs), enforces
  one-claim-per-slide density, separates this-work vs prior-work results and
  schematics vs experimental data, preserves organizer-frozen PPTX masters and
  layouts, and verifies zero text overflow and valid figure/table citations
  under the Bohrium/Harbor runtime contract.
---

# Paper-to-Academic-PPT Conversion Skill (`paper-to-academic-ppt-skill`)

This Skill transforms real scientific papers into **evidence-mapped, template-compliant, natively editable academic slide decks** under the Harbor / DeepSeek Harness runtime contract.

> **Core Principle**: Converting a paper into slides is a **structural narrative rewrite**, never paragraph-to-bullet slicing. Every slide carries ONE clear claim backed by exact paper locators (`Fig./Table/Eq./Page`), separates *this work* from *prior baselines* and *schematics* from *experimental data*, provides non-redundant 3-part speaker notes, and inherits the organizer-frozen template master/layouts.

---

## 1. Runtime Contract & Scope

- **Skill root**: `${SKILL_DIR:-/skills/weekly-skill}` (fallback: directory containing this `SKILL.md`).
- **Inputs**: `/input/case.json`, `task.md`, actual paper file (`.pdf`/`.md`/`.tex`, without a pre-extracted answer layer), optional organizer-frozen template `.pptx`, and fixed audience/time/slide-count rules. **Always read the actual paper; never invent metrics or copy misleading labels.**
- **Outputs under `/app/output/`**: Editable `.pptx`, real rendered `.pdf` + per-slide `.png` previews, `evidence_map.json`, `deck_audit.json`, and `/app/output/result.json` retaining `case_id` and ALL `output_contract` fields.
- **Budget discipline** (64 requests / 900s): Extract real paper evidence in Phase 1, compile an audited deck by Phase 3–4, then refine any flagged slides.

---

## 2. Deterministic 6-Phase Execution SOP

### Phase 0: Environment, Template, Font & Case Probe
```bash
SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
python3 "$SKILL_DIR/scripts/probe_env_and_case.py" \
  --case-json /input/case.json \
  --out /app/work/env_probe.json
```
Read `/app/work/env_probe.json` to locate:
1. `case_id` and exact `required_output_fields` from `output_contract`.
2. Actual paper PDF/MD path and organizer-frozen template `.pptx` path (plus its layouts).
3. Verified installed CJK/Latin font name (`fonts.recommended_cjk` / `recommended_latin`) and `soffice` availability.

### Phase 1: Real Paper Extraction & Figure/Table Indexing
Never guess paper numbers or figure numbering. Extract verbatim text, section headings, Figure/Table/Equation captions, numerical snippets, and embedded paper figures directly from the real PDF/MD:

```bash
python3 "$SKILL_DIR/scripts/extract_paper_evidence.py" \
  --input /input/<paper.pdf> \
  --extract-images-dir /app/work/paper_figures \
  --out /app/work/paper_index.json
```
Read the relevant pages/sections of the paper thoroughly (if a PDF has low text coverage or formulas as images, render key pages with `pdftoppm`/`pymupdf` or OCR with `tesseract` and inspect).

### Phase 2: Design Grounded Slide Plan (`/app/work/deck_plan.json`)
Follow `$SKILL_DIR/references/paper_to_ppt_guide.md` (and `$SKILL_DIR/examples/minimal_deck_plan.json` for schema syntax only — **never copy example content**):
1. Respect exact slide limit, audience, and duration rules in `task.md` / `case.json`.
2. Write **action/claim titles** (≤ 18 CJK chars or ≤ 14 English words), **≤ 4–5 speakable bullets/slide**, never pasted paper paragraphs.
3. Attach `evidence_refs[]` to every content slide with exact `source_file`, `locator` (`p.X Fig. Y / Table Z`), `evidence_type` (`experimental_data | schematic_diagram | baseline_prior_work | equation | text_claim`), `attribution` (`this_work | prior_work`), and `verbatim_anchor`.
4. Write **non-redundant 3-part speaker notes** (`Transition` + `Emphasis & Conditions` + `Q&A Evidence Cue`) that complement—rather than copy-paste—slide bullets.
5. Only reference real extracted figures (`figure.path`) with exact captions, numbers, and units matching the paper.

### Phase 3: Compile Template-Inheriting Editable `.pptx` + `evidence_map.json`
```bash
python3 "$SKILL_DIR/scripts/compile_paper_deck.py" \
  --plan /app/work/deck_plan.json \
  --template /input/<template.pptx> \
  --asset-dir /app/work/paper_figures \
  --font-name "<recommended_font_from_probe>" \
  --out-pptx /app/output/presentation.pptx \
  --out-evidence /app/output/evidence_map.json
```
*(Omit `--template` only if no template `.pptx` was provided in `/input/`.)*
- **Optional structured visual fields per slide in `deck_plan.json`** (all compiled as 100% native editable shapes inheriting template theme colors):
  - `"takeaway"`: single-sentence highlighted callout box below the slide title divider.
  - `"metrics"`: list of 2–4 `{"value": "+11.4 dB", "label": "Mean SNR Gain", "sub": "vs +8.1 dB prior"}` KPI cards for quantitative result slides (use only verified source numbers).
  - `"table"`: `{"headers": [...], "rows": [[...], ...]}` native editable comparison table for benchmark/ablation slides.

### Phase 4: Audit Structure, Overflow, Notes Overlap & Citations + Render PDF/PNG
```bash
python3 "$SKILL_DIR/scripts/audit_and_render_deck.py" \
  --pptx /app/output/presentation.pptx \
  --evidence-map /app/output/evidence_map.json \
  --paper-index /app/work/paper_index.json \
  --max-slides <slide_limit_or_0> \
  --out-pdf /app/output/presentation.pdf \
  --out-png-dir /app/output/slide_previews \
  --out-audit /app/output/deck_audit.json
```
Check `/app/output/deck_audit.json` and visually inspect `/app/output/slide_previews/slide_*.png`:
- If ANY `TEXT_OVERFLOW_RISK`, `SLIDE_LIMIT_EXCEEDED`, `REDUNDANT_SPEAKER_NOTES`, or `UNVERIFIED_FIG_TABLE_REF` appears, tighten `deck_plan.json` and re-run Phase 3 & Phase 4 until clean.

### Phase 5: Package Harbor Contract Output (`/app/output/result.json`)
```bash
python3 "$SKILL_DIR/scripts/build_result_json.py" \
  --case-json /input/case.json \
  --pptx /app/output/presentation.pptx \
  --pdf /app/output/presentation.pdf \
  --png-dir /app/output/slide_previews \
  --evidence-map /app/output/evidence_map.json \
  --audit /app/output/deck_audit.json \
  --out /app/output/result.json
```

---

## 3. Exception Handling
- **Encrypted/image-only PDF**: Flag `empty_text_warning` from `extract_paper_evidence.py`, render pages via `pdftoppm`/`pymupdf` + `tesseract` OCR, and record OCR uncertainty honestly in `uncertainty[]`.
- **Missing figure extraction or vector-only PDF diagram**: Crop the figure region from the rendered PDF page at ≥200 DPI (or cite verbatim without fabricating fake curves).
- **Missing template placeholders**: `compile_paper_deck.py` falls back cleanly inside safe slide margins without altering `slideMaster`.
- **Missing LibreOffice (`soffice`)**: `audit_and_render_deck.py` honestly logs the limitation in `limitations[]` instead of fabricating a LibreOffice render.
