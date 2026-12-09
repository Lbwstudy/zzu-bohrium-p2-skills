# Graphical Abstract Design Grammar & Verification Rules

## 1. The Four-Element Single-Page Narrative Rule
Every Graphical Abstract MUST visibly organize the scientific story into four distinct, numbered visual panels with unmistakable reading order (`01 → 02 → 03 → 04`):
1. **`problem`** (`01 Research Problem`): What scientific bottleneck, disease/material challenge, or gap motivates the study?
2. **`method`** (`02 Method & Mechanism`): What molecules, cells, materials, devices, or computational workflows address the problem, and in what spatial/causal order?
3. **`results`** (`03 Core Results`): Quantified evidence directly bound to source data (micro-bar charts, KPI callout cards, units, error/significance annotations). Never invent numbers.
4. **`conclusion`** (`04 Conclusion & Impact`): Concise mechanistic takeaway or translational impact supported strictly by the results.

## 2. Anti-Clutter & Visual Hierarchy Discipline
- **Show, don't paste paragraphs**: Keep each panel's text concise (≤ 45 words per panel; bullet items ≤ 14 words). Move detailed experimental conditions or caveats into the companion provenance report / caption, not onto the figure canvas.
- **Readable at print width**: Minimum font size ≥ 8.0 pt (recommended ≥ 9.5 pt for body, ≥ 12 pt for panel headers, ≥ 16 pt for title).
- **Deterministic layout selection**:
  - Wide banner journals (`Elsevier`, `Nature`, `ACS_TOC`): `horizontal_4panel` (left-to-right flow with bold chevron transitions).
  - Square / high-detail journals (`Cell`, `Academic_CJK`): `grid_2x2` (01→02 top row, downward transition to 03→04 bottom row).

## 3. Data Encoding, Colorblind Safety & Grayscale Robustness
- Use the **Okabe-Ito** colorblind-safe palette (`#0072B2`, `#D55E00`, `#009E73`, `#E69F00`, `#6A3D9A`, `#64748B`) with distinct luminance values so panels and bar series remain distinguishable in grayscale printing and deuteranopia/protanopia viewing.
- Every numerical chart bar or KPI card MUST carry:
  - Exact numeric value & physical/statistical unit (`%`, `mA/cm²`, `nM`, `AUC`, `ms`),
  - Exact `source_ref` (file + table/section/page locator),
  - Synchronized legend entry when colors encode experimental groups or conditions.

## 4. Scientific Entity & Spatial Fidelity
- Never mix entity levels (molecule vs. cell vs. material vs. device vs. cohort). Use the matching `entity_type` icon/shape and keep causal/spatial arrows pointing strictly in the verified direction.
- When microscopy/structural scales are mentioned in the source, display an explicit `scale_bar` (`value` + `unit`, e.g., `200 nm` or `50 µm`). Do not invent a scale bar if the source gives no physical length scale.
- For unverified or hedged hypotheses, mark `verification: "uncertain"` (dashed gray arrow + `?`) and record in `uncertainty[]`.
