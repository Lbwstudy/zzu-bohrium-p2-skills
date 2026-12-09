# Scientific Schematic Visual Grammar & Engineering Reference

This reference defines the deterministic visual grammar, layout constraints, data-to-legend synchronization contract, and publication compliance rules enforced by `scientific-schematic-skill`.

---

## 1. Grounded Entity-Relation Intermediate Representation (IR)

Before drawing a single shape, extract every visual fact into `/app/work/schematic_ir.json`. **Zero-hallucination rule**: never invent intermediate mechanisms, unstated directions, or fabricated numerical values.

### 1.1 Verification Status (`verification`)
Every container, node, and edge MUST carry a `source_refs` array and a `verification` tag:
- `"verified"`: explicitly stated in source text, table, figure, or input SVG (with exact file name + page/section/row + verbatim snippet).
- `"uncertain"`: explicitly hedged in source ("may", "putative", "hypothesized", "可能", "推测") OR ambiguous directionality in a rough sketch. MUST render using the `uncertain` visual style (dashed gray + `?` badge) and be listed in `result.json -> uncertainty`.
- `"inferred_layout"`: allowed ONLY for non-semantic grouping/alignment aids (e.g. visual stage separator) and must never claim a scientific causal link.

### 1.2 Core IR Schema
```json
{
  "schema_version": "1.0.0",
  "title": "Schematic Title",
  "subtitle": "Optional scope/condition note",
  "preset": "nature | science | cell | ieee | academic_cjk",
  "column": "single | one_half | double",
  "palette": "okabe_ito_soft | tol_muted",
  "layout": {
    "direction": "LR | TB",
    "stage_gap": 72,
    "node_gap": 24,
    "container_padding": 20,
    "margin": 24
  },
  "categories": [
    { "id": "cat_id", "label": "Legend Label", "color_token": "blue", "shape": "rounded" }
  ],
  "data_binding": {
    "source_file": "optional_metrics.csv",
    "category_field": "category",
    "value_field": "efficiency_pct",
    "value_unit": "%",
    "encoding": "badge | stroke_width | fill_intensity"
  },
  "containers": [
    {
      "id": "zone_a",
      "label": "Container Header",
      "parent_id": null,
      "style": "solid | dashed",
      "color_token": "slate",
      "stage": 0,
      "source_refs": [{ "file": "paper.pdf", "locator": "p.3 Fig.1", "quote": "..." }]
    }
  ],
  "nodes": [
    {
      "id": "n1",
      "label": "Node Name",
      "subtitle": "Optional concise parameter/role",
      "category": "cat_id",
      "container_id": "zone_a",
      "stage": 0,
      "parallel_group": "optional_peer_group_id",
      "shape": "rounded | rect | pill | diamond | cylinder",
      "value": null,
      "value_label": "",
      "verification": "verified",
      "source_refs": [{ "file": "paper.pdf", "locator": "p.3", "quote": "..." }]
    }
  ],
  "edges": [
    {
      "id": "e1",
      "source": "n1",
      "target": "n2",
      "relation": "causality | activation | inhibition | temporal | bidirectional | parallel | containment | uncertain",
      "label": "Short verb/mechanism",
      "routing": "auto | ortho | curved | straight",
      "verification": "verified",
      "source_refs": [{ "file": "paper.pdf", "locator": "p.4", "quote": "..." }]
    }
  ],
  "annotations": [
    { "id": "ann1", "text": "Condition or footnote", "placement": "footer | header_note", "source_refs": [] }
  ]
}
```

---

## 2. Structural & Interaction Visual Grammar

Never use one generic arrow for every relationship. Map semantics strictly:

| Relation Type | Meaning | Stroke & Dash | Terminal Marker | Extra Cue |
| :--- | :--- | :--- | :--- | :--- |
| `containment` | Compartment / subsystem / hierarchy | Outer `<g>` rounded frame (solid for physical boundary, dashed for functional grouping) | Nested bounding box; optional open diamond for explicit cross-box membership | Nesting depth ≤ 3; distinct header pill; inner padding ≥ 18 px |
| `parallel` | Co-occurring peers / independent channels | Aligned along the same rank/stage axis; equal box width; optional thin dotted bracket/link (`2,3`) | None (never a causal arrowhead) | Shared `parallel_group` alignment |
| `causality` | Direct cause-effect / upstream → downstream | Solid dark charcoal (`#1F2937`, 1.6 px) | Filled triangular arrowhead (`arrow-solid`) | Exact source-to-target direction |
| `activation` | Positive regulation / catalysis / enhancement | Solid Okabe-Ito Blue (`#0072B2`, 1.7 px) | Sharp filled blue arrowhead (`arrow-activation`) | Optional `+` or quantitative metric in edge pill |
| `inhibition` | Suppression / blocking / negative feedback | Solid Vermilion (`#D55E00`, 1.7 px) | Blunt perpendicular T-bar (`tbar-inhibition`) | **Never** render inhibition as a pointed arrow |
| `temporal` | Ordered sequence / stage transition (`t0 → t1`) | Dashed Bluish-Green (`#009E73`, `6,3`, 1.6 px) | Open or chevron arrowhead (`arrow-temporal`) | Stage number or time label (`t₁`, `Step 2`) |
| `bidirectional` | Equilibrium / reversible exchange / feedback coupling | Solid Reddish-Purple (`#AA3377`, 1.6 px) | Dual arrowheads at both ends (`arrow-bidirectional`) | Clear equilibrium / coupling label |
| `uncertain` | Hypothesized / unverified / contradictory in source | Dashed Neutral Gray (`#6B7280`, `4,4`, 1.4 px) | Hollow/gray arrowhead (`arrow-uncertain`) | Explicit `?` circular badge on midpoint + entry in `uncertainty` |

---

## 3. Spatial Layout, Typography & Collision Rules

1. **Reading Flow**: Strictly Left-to-Right (`LR`) for mechanisms/pipelines/timelines, or Top-to-Bottom (`TB`) for hierarchical architectures. Avoid serpentine backtracking unless representing explicit negative feedback (routed cleanly outside the main spine).
2. **Alignment & Margins**:
   - Canvas outer margin ≥ 20 px on all four sides.
   - Peer nodes in the same stage share aligned horizontal or vertical centers and uniform width when inside the same container.
   - Minimum node-to-node gap ≥ 18 px; container padding ≥ 18 px (plus header clearance ≥ 26 px).
3. **Typography Ladder** (scaled to physical print width, never below journal `min` pt):
   - Figure title: 9.5–10.5 pt bold
   - Container / zone header: 8.0–8.5 pt semibold
   - Node primary label: 7.5–8.0 pt semibold
   - Node subtitle / value badge: 6.5–7.0 pt regular
   - Edge label / Legend / Footnote: 6.5–7.0 pt regular
4. **CJK + Latin Text Wrapping & Box Sizing**:
   - Estimate display width conservatively: CJK / full-width glyphs ≈ `1.0 × font_size`, uppercase Latin ≈ `0.68 × font_size`, lowercase/digits ≈ `0.56 × font_size`, spaces ≈ `0.30 × font_size`.
   - Always size boxes from wrapped text metrics + horizontal padding (`>= 14 px` each side) + vertical padding (`>= 10 px` top/bottom). Zero text overflow!
5. **Edge Routing & Label Legibility**:
   - Attach every edge strictly to source/target bounding-box perimeter ports (never to node center, never floating away from borders).
   - Offset parallel/reverse edges between the same node pair so arrows never overlap.
   - Place edge labels on an opaque white rounded pill (`fill="#FFFFFF"`, subtle border/halo) so underlying lines never strike through text.
   - Route long cross-stage or feedback edges along outer channels to avoid slicing through intermediate nodes.

---

## 4. Data-Driven Legend Synchronization

1. **Single Source of Truth**: Legend items MUST be generated programmatically from:
   - Active node `categories` (color fill + border + shape glyph + optional data range/metric unit), AND
   - Active edge `relation` types actually rendered in `layer-edges`.
2. **Forbidden**: Never hardcode static legend items that do not appear in the figure, and never omit an encoded color, dash pattern, or terminal marker used in the figure.
3. **Data Refresh Re-rendering**: When tabular inputs (CSV/JSON) update categories or numerical values, re-run `schematic_ir_to_svg.py --data-csv ...` or `svg_source_edit.py` with a `sync_legend` operation so both node badges/colors and `layer-legend` update atomically.

---

## 5. Editable Source Architecture & Preservation Contract

Every generated SVG MUST maintain this deterministic DOM contract:
```xml
<svg xmlns="http://www.w3.org/2000/svg" width="183mm" height="..." viewBox="0 0 W H">
  <metadata>{ ... JSON provenance, preset, font stack ... }</metadata>
  <defs> ... markers, soft shadows/patterns ... </defs>
  <g id="layer-background"> ... </g>
  <g id="layer-containers"> ... </g>
  <g id="layer-edges"> ... </g>
  <g id="layer-nodes"> ... </g>
  <g id="layer-annotations"> ... </g>
  <g id="layer-legend"> ... </g>
</svg>
```
- **Editable Text**: All labels are genuine `<text>` / `<tspan>` elements with explicit `font-family`, `font-size`, `fill`, and `text-anchor` (never converted to `<path>` outlines, never flattened to `<image>`).
- **Traceability Attributes**: Every container, node, and edge carries `id`, `data-entity-id` (or `data-edge-id`), `data-category` / `data-relation`, `data-verification`, and `data-source-ref`.
- **Source-Preserving Edit Mode**: When `/input/` already provides an `.svg` file to modify, do **not** redraw from scratch unless the user explicitly asks for full redesign. Patch the existing SVG DOM with `scripts/svg_source_edit.py`, preserving `<defs>`, layer hierarchy, untouched node coordinates/styles, and logging exact before/after diffs in `change_records.json`.
