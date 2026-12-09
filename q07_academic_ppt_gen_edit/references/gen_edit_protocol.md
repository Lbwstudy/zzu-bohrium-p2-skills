# Academic PPT Generation, Targeted Editing & Versioned Iteration Protocol

This reference governs `academic-ppt-gen-edit-skill` (Challenge 7, `ARMI:2611.000074v2`).

---

## 1. Dual-Mode Routing: Generate vs. Targeted Edit
- **Generate Mode (`--mode generate`)**: Build a new deck from paper/outline/data directly on top of the organizer-frozen template `.pptx`, assigning each slide an explicit narrative role (`title | problem | method | result | comparison | limitation | conclusion`).
- **Targeted Patch Mode (`--mode patch`)**: When `/input/` provides an existing starting `.pptx` to edit (condense, expand, adapt audience, translate, swap figure, reorder), **NEVER rebuild from scratch and NEVER touch the SlideMaster or unmodified slides**. Apply declarative operations via `generate_or_patch_deck.py --mode patch`, then run `deck_snapshot_diff.py --diff` to prove `master_preserved == true` and zero collateral edits on untouched slides.

## 2. Targeted Content Editing Rules (Condense / Expand / Audience / Language)
1. **Terminology & Symbol Glossary Lock**: Before condensing, expanding, switching audience (advisor / reviewer / peer), or translating (CN ↔ EN), extract an immutable `terminology_glossary[]` (exact method names, equations, symbols, units, sample sizes, and key metrics). Every edited slide is audited against this glossary so numbers are never rounded by memory and symbols never drift.
2. **Condense**: Merge redundant sub-bullets into crisp claims (≤ 4–5 bullets, ≤ 26 CJK chars or ≤ 18 EN words each); move nuanced caveats into `speaker_notes` rather than deleting evidence.
3. **Audience Shift**:
   - *Advisor / Group Meeting*: emphasize methodological assumptions, error bars, failure cases, and next-step experiments.
   - *Reviewers / Committee*: emphasize novelty vs prior baselines, statistical rigor, controls, and scope boundaries.
   - *Broad Peers*: explain specialized acronyms on first appearance, lead with intuition and takeaway.

## 3. Figure & Table Insertion Policy (Original vs. Redrawn)
| Source Asset Type | Required Policy | Citation Requirements |
| :--- | :--- | :--- |
| Microscopy, SEM/TEM, gel/blot, photographs, raw spectra, complex original schematics | `original_only` — extract/crop verbatim from source PDF/asset; **NEVER fabricate or redraw** | Original Fig. number, source page, scale bar/unit preserved |
| Raw CSV/TSV/XLSX numerical tables | `redrawn_from_table` permitted (or native table) — values must match table verbatim | Table/Fig. number, units, sample size `n`, error bar definition |

## 4. Multi-Round Versioned Iteration & Safe Rollback
Every editing cycle follows:
1. `snapshot(v_prev)` -> `/app/work/versions/v{k}.pptx` + `v{k}_snapshot.json`
2. Apply targeted patch -> `v{k+1}.pptx`
3. `snapshot(v_next)` + `diff(v_prev, v_next)` -> `slide_diff.json` (verifying `master_preserved == true`, exact per-slide before/after diffs, and untouched slide hashes)
4. Audit overflow, terminology consistency, and rendered PDF/PNG. If any regression occurs, immediately run `deck_snapshot_diff.py --rollback` to restore `v_prev` cleanly.
