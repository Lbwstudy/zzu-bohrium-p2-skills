# Graphical Abstract Spec Schema (`references/schema.md`)

## Top-Level Fields
- `title`: Full-width headline (1–2 lines max).
- `subtitle`: One-sentence core takeaway.
- `layout`: `"horizontal_4panel"` (default) | `"horizontal_3panel"` | `"grid_2x2"` | `"hero_top_bottom"`.
- `preset`: `"Journal_Modern"` | `"Nature_GA"` | `"Academic_CJK"`.
- `footer_note`: Optional concise source/caveat footnote.
- `panels`: Ordered list of 3–4 narrative panels (`01 Problem`, `02 Method`, `03 Results`, `04 Impact`).

## Panel Fields (Mix Freely — Strict Vertical Budget Prevents Overlap)
- `id`, `step` (`"01"`..`"04"`), `role` (used for synced legend), `title`, `source_refs`
- `bullets`: `["Short point 1", "Short point 2"]`
- `entity_flow`: `[{"label": "Raw Input", "sublabel": "Condition"}, ...]` (up to 4 vertical steps)
- `bar_chart`: `{"title": "Metric (%)", "unit": "%", "items": [{"label": "Ours", "value": 94.2}, ...]}`
- `line_chart`: `{"series": [{"name": "Ours", "values": [0.6, 0.78, 0.91, 0.95]}]}`
- `comparison_table`: `{"title": "Benchmark", "headers": ["Model", "F1", "Latency"], "rows": [["Ours", "94.2%", "12 ms"], ["Base", "86.5%", "29 ms"]]}`
- `kpi_cards`: `[{"value": "+7.7%", "label": "F1 Gain"}, {"value": "2.4x", "label": "Speedup"}]`
- `scale_bar`: `{"label": "200 nm"}` (for microscopy/materials abstracts)

## Edit Mode (`--mode edit --patch /app/work/patch.json`)
Supports `update_text`, `replace_text`, `recolor` with exact geometry SHA-256 verification.
