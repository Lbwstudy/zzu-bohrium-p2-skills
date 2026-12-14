# Apparatus & Technical Route Spec Schema (`references/schema.md`)

## 1. Apparatus Mode (`"archetype": "apparatus"`)
```json
{
  "archetype": "apparatus",
  "preset": "Engineering_Clean",
  "title": "Continuous Catalytic CO2 Hydrogenation Reactor System",
  "subtitle": "Bench-scale fixed-bed apparatus with online GC-MS and recycle loop",
  "zones": [
    {"id": "z_feed", "label": "1. Gas Feed & Mixing", "source_refs": ["paper.pdf:Sec 2.1"]},
    {"id": "z_rxn", "label": "2. Catalytic Reaction", "source_refs": ["paper.pdf:Sec 2.2"]},
    {"id": "z_ana", "label": "3. Separation & Analysis", "source_refs": ["paper.pdf:Sec 2.3"]}
  ],
  "nodes": [
    {"id": "u1", "label": "Mass Flow Controller", "sublabel": "CO2/H2 = 1:3, 30 mL/min", "type": "valve", "zone": "z_feed", "step": 1, "source_refs": ["paper.pdf:p.3"]},
    {"id": "u2", "label": "Fixed-Bed Reactor", "sublabel": "320 C, 3.0 MPa, Cu/ZnO", "type": "reactor", "zone": "z_rxn", "step": 2, "source_refs": ["paper.pdf:p.4"]},
    {"id": "u3", "label": "Condenser Trap", "sublabel": "5 C liquid separation", "type": "filter", "zone": "z_ana", "step": 3},
    {"id": "u4", "label": "Online GC-MS", "sublabel": "TCD/FID product quantification", "type": "detector", "zone": "z_ana", "step": 4}
  ],
  "edges": [
    {"id": "f1", "source": "u1", "target": "u2", "type": "material", "label": "Feed gas"},
    {"id": "f2", "source": "u2", "target": "u3", "type": "material", "label": "Effluent"},
    {"id": "f3", "source": "u3", "target": "u4", "type": "information", "label": "Gas sample"},
    {"id": "f4", "source": "u3", "target": "u1", "type": "recycle", "label": "Unreacted gas"}
  ]
}
```
- `type` (equipment): `reactor`, `pump`, `valve`, `sensor`, `chamber`, `column`, `detector`, `filter`, `unit`.
- `type` (flow): `material`, `energy`, `information`, `control`, `recycle`, `waste`, `uncertain`.

## 2. Technical Route Mode (`"archetype": "tech_route"`)
```json
{
  "archetype": "tech_route",
  "preset": "Nature_Tech",
  "title": "Multi-Scale Solid-State Electrolyte Discovery Roadmap",
  "phases": [
    {
      "id": "p1", "label": "Phase 1: Screening", "goal": "Filter 10k candidates to top 50",
      "tasks": [
        {"id": "t1", "label": "DFT High-Throughput", "method": "VASP PBE+U", "output": "E_hull < 25 meV"},
        {"id": "t2", "label": "GNN Surrogate Filter", "method": "M3GNet fine-tuned", "output": "Top 50 CIFs"}
      ]
    },
    {
      "id": "p2", "label": "Phase 2: Synthesis & Validation", "goal": "Verify ionic conductivity > 5 mS/cm",
      "tasks": [
        {"id": "t3", "label": "Solid-State Sintering", "method": "Ar 850 C, 12 h", "output": "Dense pellets"},
        {"id": "t4", "label": "EIS & Cycling Test", "method": "1 MHz - 0.1 Hz", "output": "sigma = 6.4 mS/cm"}
      ]
    }
  ],
  "edges": [
    {"id": "d1", "source": "t1", "target": "t2", "type": "information"},
    {"id": "d2", "source": "t2", "target": "t3", "type": "material"},
    {"id": "d3", "source": "t3", "target": "t4", "type": "material"}
  ]
}
```

## 3. Edit Mode Patch (`--mode edit --patch /app/work/patch.json`)
Supports `update_text` (`target_id`, `new_text`), `replace_text` (`old_text`, `new_text`), and `recolor` (`old_color`, `new_color`) while verifying exact geometry SHA-256 invariance.
