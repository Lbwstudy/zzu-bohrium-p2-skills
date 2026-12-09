# Scientific Data Chart 6-Checkpoint Quality & Traceability Checklist

Use this checklist before finalizing any generated or edited figure for **Challenge 2 (`source_value_chart`)**. Every item corresponds to a deterministic check in `scripts/audit_chart_annotations.py` or a mandatory visual inspection step.

---

## Checkpoint 1: Scientific Entity & Terminology Fidelity (科学实体与术语保真)
- [ ] All group names, treatments, species, genes, proteins, catalyst labels, and compound names match the real source table / `case.json` verbatim (exact capitalization, hyphens, Greek letters, subscripts/superscripts).
- [ ] No hallucinated synonyms, dropped suffixes, or auto-corrected typos (e.g., `Cat-A` must not become `Cat A` or `Catalyst 1` unless explicitly renamed in `change_records.json`).
- [ ] Abbreviations used on axes or legends are either standard SI/domain symbols or defined in the caption/legend.

## Checkpoint 2: Spatial Layout, Panel Alignment & Anti-Occlusion (空间布局与防遮挡)
- [ ] Multi-panel labels (`A, B, C` or `a, b, c` or `(a), (b)`) follow the target journal preset and sit at consistent upper-left coordinates with zero overlap against panel titles or y-axis labels.
- [ ] Subplot margins and spacing (`wspace`, `hspace`) provide breathing room for y-axis titles, rotated x-tick labels, and colorbars.
- [ ] Legend does not cover data bars, curves, scatter points, error bars, or significance brackets.
- [ ] Significance brackets sit strictly above the maximum `value + error_upper` of the compared groups without colliding with the panel title or upper frame boundary.
- [ ] Long category labels (> 15–18 characters) are wrapped or rotated (30°–45°) with adjusted bottom margin so adjacent tick labels never collide.

## Checkpoint 3: Data Encoding & Numeric Fidelity (数据编码与源数值保真)
- [ ] Every plotted bar height, line vertex, scatter point, box quartile/whisker, heatmap cell, and error bar reconciles numerically with the raw source file (`|computed - plotted| <= 1e-5`).
- [ ] Bar charts start at zero baseline (`0`) unless an explicit axis break is required and clearly annotated.
- [ ] Log-scale axes contain strictly positive values (`> 0`) and clearly indicate logarithmic ticks/scale.
- [ ] Pre-aggregated summary tables (`Mean`, `SD`, `N`) are plotted directly without double-aggregating; raw replicate tables aggregate cleanly (`mean`/`median`/`sum`) while retaining all contributing row indices.
- [ ] Colorblind-safe categorical palettes (Okabe-Ito, Paul Tol) and perceptually uniform sequential/diverging colormaps (`viridis`, `cividis`, `RdBu_r`) are used; rainbow/`jet` colormaps are avoided.
- [ ] Scope boundary upheld: no fabricated data points, no silent outlier deletion, and no newly invented statistical conclusions or p-values beyond source evidence.

## Checkpoint 4: Annotations, Units, Error Bars, Sample Size & Significance (标注完整性)
- [ ] Both x-axis and y-axis have explicit physical quantity names AND units/magnitude multipliers where applicable (e.g., `Reaction Time (h)`, `Conversion (%)`, `Concentration (μM)`).
- [ ] Whenever error bars or shaded bands appear, their statistical meaning is explicitly declared in the legend, panel annotation, or caption (`mean ± SD`, `mean ± SEM`, `mean ± 95% CI`, or `median [IQR]`).
- [ ] Sample size (`n = ...`, per group or global) is clearly shown when aggregated data are plotted.
- [ ] Significance symbols (`*`, `**`, `***`, `ns`) are paired with explicit threshold definitions (e.g., `** p < 0.01`) and traceable to source evidence; never invented without source backing.
- [ ] Legend items match plotted data series 1-to-1 in label, color, marker, and line style.

## Checkpoint 5: Bidirectional Source Traceability & Editable Source (双向追溯与可编辑源文件)
- [ ] `source_mapping.json` records source file SHA-256 hashes, exact sheet/column names, exact 1-based `source_rows`, raw values, `n`, plotted aggregates, and error values.
- [ ] Bidirectional lookup works in both directions:
  - `primitives[i]` (`primitive_id`) -> exact `source_file`, `source_sheet`, `source_col`, `source_rows`, `value`, `error_value`, `n`.
  - `row_to_primitives["file::sheet::row_k"]` -> list of all graphic primitives across all panels referencing that datum.
- [ ] Editable SVG preserves `<text>` elements (`svg.fonttype = 'none'`, zero outlined glyph `<path>` traps), avoids rasterized-image-inside-SVG shortcuts, and embeds `data-source-*` attributes on traced primitives.
- [ ] When restyling or editing an existing SVG (self-generated or third-party) via `restyle_or_edit_svg.py`, pre-edit and post-edit data geometry SHA-256 fingerprints match (`geometry_invariant_verified: true`) and every change is logged in `change_records.json`.

## Checkpoint 6: Export Specifications & Rendering QA (投稿级导出与视觉核查)
- [ ] SVG parses as well-formed XML with explicit physical dimensions (`mm`) and `viewBox`.
- [ ] PDF uses TrueType font embedding (`pdf.fonttype = 42`) and non-empty vector streams.
- [ ] Raster exports (PNG/TIFF) meet target resolution (`>= 300 DPI`, `600 DPI` for fine line art), match requested background opacity (`transparent_bg`), and have zero clipped text or missing CJK glyphs (no `□□` tofu boxes).
- [ ] If any requested export format cannot be generated due to missing system dependencies, the limitation is honestly disclosed in `chart_provenance_report.md` and `result.json -> uncertainty` rather than silently omitted or faked.
