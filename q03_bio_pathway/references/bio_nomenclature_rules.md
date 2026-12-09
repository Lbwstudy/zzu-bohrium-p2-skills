# Biological Mechanism & Pathway Nomenclature and Layout Rules

## 1. Gene vs. Protein Typography & Species Rules
- **Human (`species: "human"`)**:
  - Genes / mRNA loci: **UPPERCASE *italics*** (e.g., *TP53*, *EGFR*, *PIK3CA*, *MYC*). Set `entity_type: "gene"` so the compiler enforces `font-style="italic"`.
  - Proteins / kinases / enzymes: **UPPERCASE upright** (e.g., TP53, EGFR, AKT1, mTORC1).
- **Mouse / Rat (`species: "mouse"` / `"rat"`)**:
  - Genes: **Title-case *italics*** (e.g., *Trp53*, *Egfr*, *Akt1*).
  - Proteins: **UPPERCASE upright** (e.g., TRP53, EGFR, AKT1).
- **Alias & Synonym Disambiguation**:
  - Preserve the canonical name used in the input material, and record common synonyms/old names in `aliases` (e.g. `canonical_symbol: "TP53"`, `aliases: ["p53"]`, `display_label: "TP53 (p53)"` when the source mentions both).
  - Never invent database IDs (HGNC / UniProt / KEGG / ChEBI); only populate `db_id` when present in the input files.

## 2. Subcellular Compartment & Membrane Placement Rules
1. **Top-to-bottom biological flow**: Extracellular space → Plasma membrane (lipid bilayer) → Cytoplasm (plus optional nested organelles: Mitochondria, ER/Golgi, Endosome/Lysosome) → Nucleus (dashed nuclear envelope + DNA promoter track).
2. **Transmembrane receptors (`entity_type: "receptor"`, `compartment: "plasma_membrane"`)**: Must physically straddle the lipid bilayer band—never float disconnected inside the cytoplasm or outside the cell.
3. **Nuclear translocation**: Use `interaction: "translocation"` (dashed green arrow crossing the nuclear envelope) whenever a cytoplasmic factor (e.g., NF-κB, STAT3, β-catenin, SMAD2/3) moves into the nucleus.
4. **Feedback loops**: Use `interaction: "feedback_negative"` or `"feedback_positive"` so the compiler routes arcs cleanly along the side channel without crossing interior nodes.

## 3. Interaction Semantics (SBGN-Aligned)
- **Never conflate activation and inhibition**:
  - Activation / promotion → pointed arrowhead (`#0072B2`).
  - Inhibition / repression / pharmacological blockade → flat T-bar (`#C62828`).
  - Post-translational modifications → attach explicit PTM badge (`+P`, `+Ub`, `+Ac`, `+Me`, `✂`) on the arrow and/or target node (`ptm_badges: ["P"]`).
  - Binding / complex assembly → dot-ended solid connector (`#6A3D9A`) or `entity_type: "complex"` with `subunits: [...]`.
  - Missing/uncertain direction in source → `interaction: "uncertain"` (dotted arrow + `?` badge) and record in `uncertainty`.

## 4. Quantitative Data Encoding & Legend Integrity
- When input tables provide expression (`log2fc`, `fold_change`), significance (`p_value` / `sig`), or confidence scores (`weight`):
  - Map `data_value` to node fill via the diverging Blue–White–Red scale and record `data_source_ref` (exact file + row/column).
  - Map `edge_weight` (1.2–3.2 px) to confidence/strength and display the scale in the legend.
  - Every active entity shape, interaction arrow style, PTM badge, and colorbar MUST appear in `layer-legend`.

## 5. Six-Point Pre-Delivery Biological Audit Checklist
1. Every node and edge has a verifiable `source_ref` grounded in real input files.
2. Zero gene/protein italic confusion (`gene` → italic, `protein` → upright).
3. Zero compartment violation (receptors straddle membrane; nuclear targets lie inside nucleus).
4. Zero node-node overlap and zero canvas clipping.
5. Legend 100% synchronized with active entity types, interaction arrows, and quantitative colorbars.
6. Editable layered SVG + rendered vector PDF + ≥300 DPI non-blank PNG + `pathway_provenance_report.md` + Harbor `result.json`.
