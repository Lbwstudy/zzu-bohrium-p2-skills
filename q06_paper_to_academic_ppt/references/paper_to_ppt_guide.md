# Paper-to-Academic-PPT Structural Rewrite & Evidence Mapping Guide

This reference encodes the six core engineering rules of `paper-to-academic-ppt-skill` (Challenge 6).

---

## 1. Structural Rewrite — NOT Paragraph Slicing
- **Forbidden**: Copying paper abstracts or section paragraphs verbatim into slides.
- **Required Narrative Spine**: Reorganize the paper into a speakable, decision-oriented arc:
  1. **Title & Metadata** (exact paper title, authors, venue/date, presenter context)
  2. **Research Gap & Core Question** (what fails today + why it matters, 1 concise claim)
  3. **Core Method / Mechanism** (architecture/workflow + key design novelty, distinguishing schematic concept vs experimental data)
  4. **Key Results (1 claim + 1 primary visual evidence per slide)** (exact numbers, units, baselines, and sample sizes verbatim from source)
  5. **Ablation / Controls / Comparison** (strictly separate *this paper's results* vs *prior/baseline results*)
  6. **Limitations, Boundaries & Takeaway Conclusions** (honest scope limits from Discussion/Limitations)

## 2. Slide Information Density & Single-Claim Rule
- **Action Title (Claim Headline)**: Every content slide title states the takeaway claim (≤ 18 CJK chars or ≤ 14 English words), never a bare section heading like "Results 3.2".
- **Bullet Density Cap**: Maximum **4–5 bullets** per slide, each **≤ 28 CJK chars or ≤ 18 English words** (speakable phrases, not prose paragraphs).
- **Zero Text Overflow**: Keep text strictly inside template placeholder bounds; never shrink body font below 12–14 pt just to cram prose.

## 3. Figure/Table Evidence Integrity & Anti-Conflation Rules
Every slide MUST carry structured `evidence_refs[]` linking back to the real paper:
- `source_file`: exact filename (e.g., `paper.pdf`)
- `locator`: exact page number + section + Figure/Table/Equation ID (e.g., `p.5 Fig. 3b`, `p.7 Table 2`)
- `evidence_type`: `"experimental_data" | "schematic_diagram" | "baseline_prior_work" | "equation" | "text_claim"`
- `attribution`: `"this_work" | "prior_work"` (NEVER present a schematic diagram as measured experimental data, and NEVER present prior work's metrics as this paper's results!)
- `verbatim_anchor`: exact key metric/unit/quote from the paper so numbers and units cannot drift.

## 4. Non-Redundant Speaker Notes Contract
- **Forbidden**: Repeating bullet text verbatim in speaker notes (audited automatically by token Jaccard overlap; target overlap `< 0.55`).
- **Required 3-Part Note Structure**:
  1. **Transition**: How this slide connects from the previous slide (`承上启下`).
  2. **Emphasis & Conditions**: Key experimental condition, mechanism insight, or caveat not crowded onto the slide (`重点强调与条件限定`).
  3. **Q&A Evidence Cue**: Exact figure/table/section to cite if challenged (`追问依据`).

## 5. Template Preservation & Export Verification
- Always open and build directly onto the organizer-frozen template `.pptx` (inheriting `slideMaster`, `slideLayouts`, theme colors, and theme fonts).
- Inspect font availability (`fc-list`) before LibreOffice (`soffice`) PDF/PNG export so CJK text never collapses into tofu blocks or shifted boxes.
