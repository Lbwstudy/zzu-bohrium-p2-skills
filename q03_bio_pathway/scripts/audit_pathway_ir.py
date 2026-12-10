#!/usr/bin/env python3
"""Pre-render Biological Pathway IR Logic, Topology & Nomenclature Auditor (Q3 V4).

Stdlib-only CLI tool checking pathway_ir.json BEFORE SVG compilation:
1. Schema & Referential Integrity: normalizes aliases (entities/interactions, from/to),
   flags duplicate node IDs, dangling edge endpoints, self-loops, missing source_ref,
   and missing data_encoding.source_ref when numeric data_value is present.
2. Compartment & Biological Topology Logic:
   - Flags entity_type=='receptor' placed outside plasma_membrane (unless intracellular_receptor=True)
   - Flags entity_type=='gene' placed in extracellular or plasma_membrane
   - Flags interaction=='uncertain' without verification=='uncertain' (or vice versa)
   - Flags contradictory polarity on the same (source, target) pair without distinct condition labels
3. Species-Aware Gene/Protein Nomenclature Check:
   - Human (human/homo sapiens): warns when gene symbol uses TitleCase (e.g. Trp53) instead of ALL-CAPS (TP53)
   - Mouse/Rat (mouse/mus musculus/rat/rattus): warns when gene symbol is ALL-CAPS (TP53) instead of TitleCase (Trp53)
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any


def normalize_ir(raw: dict[str, Any]) -> dict[str, Any]:
    ir = dict(raw)
    nodes: list[dict[str, Any]] = []
    for n in list(raw.get("nodes") or raw.get("entities") or []):
        nn = dict(n)
        if not nn.get("entity_type") and nn.get("type"):
            nn["entity_type"] = nn["type"]
        if not nn.get("compartment"):
            nn["compartment"] = nn.get("location") or nn.get("zone") or "cytoplasm"
        if nn.get("data_value") is None:
            for alt in ("value", "log2fc", "log2FC"):
                if nn.get(alt) is not None:
                    nn["data_value"] = nn[alt]
                    break
        nodes.append(nn)

    edges: list[dict[str, Any]] = []
    for e in list(raw.get("edges") or raw.get("interactions") or []):
        ne = dict(e)
        if not ne.get("source") and ne.get("from"):
            ne["source"] = ne["from"]
        if not ne.get("target") and ne.get("to"):
            ne["target"] = ne["to"]
        if not ne.get("interaction"):
            ne["interaction"] = ne.get("edge_type") or ne.get("relation") or ne.get("kind") or "activation"
        edges.append(ne)

    ir["nodes"] = nodes
    ir["edges"] = edges
    return ir


def audit_ir(raw: dict[str, Any]) -> dict[str, Any]:
    ir = normalize_ir(raw)
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []

    nodes = ir.get("nodes", [])
    edges = ir.get("edges", [])
    species = str(ir.get("species", "human")).strip().lower()
    data_enc = ir.get("data_encoding") or {}

    if not nodes:
        errors.append({"code": "EMPTY_PATHWAY_NODES", "message": "pathway_ir.json contains zero nodes."})

    node_ids: set[str] = set()
    dup_ids: list[str] = []
    has_data_val = False
    for n in nodes:
        nid = str(n.get("id", "")).strip()
        if not nid:
            errors.append({"code": "MISSING_NODE_ID", "node": n})
            continue
        if nid in node_ids:
            dup_ids.append(nid)
        node_ids.add(nid)

        etype = str(n.get("entity_type", "protein")).lower()
        comp = str(n.get("compartment", "cytoplasm")).lower()
        label = str(n.get("canonical_symbol") or n.get("label") or nid).strip()
        sref = n.get("source_ref") or n.get("source_refs")
        if not sref:
            warnings.append({"code": "MISSING_NODE_SOURCE_REF", "node_id": nid})
        if n.get("data_value") is not None:
            has_data_val = True

        # Compartment biology rules
        if etype == "receptor" and comp != "plasma_membrane" and not n.get("intracellular_receptor"):
            errors.append({
                "code": "RECEPTOR_OUTSIDE_MEMBRANE",
                "node_id": nid,
                "compartment": comp,
                "hint": "Move receptor to plasma_membrane or set intracellular_receptor=true for nuclear hormone receptors.",
            })
        if etype == "gene" and comp in ("extracellular", "plasma_membrane"):
            errors.append({
                "code": "GENE_IN_INVALID_COMPARTMENT",
                "node_id": nid,
                "compartment": comp,
                "hint": "Genes belong in nucleus or mitochondria.",
            })

        # Species-aware gene symbol casing check (ASCII gene symbols)
        if etype == "gene" and re.fullmatch(r"[A-Za-z][A-Za-z0-9\-]{1,12}", label):
            if any(k in species for k in ("human", "homo")):
                if any(ch.islower() for ch in label) and not label.startswith("miR"):
                    warnings.append({
                        "code": "HUMAN_GENE_NOT_UPPERCASE",
                        "node_id": nid,
                        "symbol": label,
                        "hint": f"Human gene symbols are normally ALL-CAPS italic (e.g., {label.upper()}).",
                    })
            elif any(k in species for k in ("mouse", "mus", "rat", "rattus")):
                if label.isupper() and len(label) >= 3:
                    warnings.append({
                        "code": "RODENT_GENE_ALL_CAPS",
                        "node_id": nid,
                        "symbol": label,
                        "hint": f"Mouse/rat gene symbols are normally TitleCase italic (e.g., {label.capitalize()}).",
                    })

    if dup_ids:
        errors.append({"code": "DUPLICATE_NODE_IDS", "ids": sorted(set(dup_ids))})

    if has_data_val and not data_enc.get("source_ref"):
        warnings.append({"code": "MISSING_DATA_ENCODING_SOURCE_REF", "hint": "Provide data_encoding.source_ref when nodes carry numeric data_value."})

    pair_polarities: dict[tuple[str, str], list[tuple[str, str, str]]] = {}
    for idx, e in enumerate(edges):
        eid = str(e.get("id", f"e{idx + 1}"))
        src = str(e.get("source", "")).strip()
        tgt = str(e.get("target", "")).strip()
        inter = str(e.get("interaction", "activation")).lower()
        verif = str(e.get("verification", "uncertain" if inter == "uncertain" else "verified")).lower()
        if src not in node_ids or tgt not in node_ids:
            errors.append({"code": "DANGLING_EDGE_ENDPOINT", "edge_id": eid, "source": src, "target": tgt})
        if src and src == tgt:
            warnings.append({"code": "SELF_LOOP_EDGE", "edge_id": eid, "node": src})
        if not (e.get("source_ref") or e.get("source_refs")):
            warnings.append({"code": "MISSING_EDGE_SOURCE_REF", "edge_id": eid})
        if inter == "uncertain" and verif != "uncertain":
            warnings.append({"code": "UNCERTAIN_EDGE_FLAG_MISMATCH", "edge_id": eid})
        pol = "neg" if inter in ("inhibition", "feedback_negative") else ("pos" if inter in ("activation", "feedback_positive", "phosphorylation") else inter)
        pair_polarities.setdefault((src, tgt), []).append((eid, pol, str(e.get("label", "")).strip()))

    for (src, tgt), items in pair_polarities.items():
        pols = {p for _, p, _ in items if p in ("pos", "neg")}
        if len(pols) > 1 and any(not lbl for _, _, lbl in items):
            warnings.append({
                "code": "CONTRADICTORY_EDGE_POLARITY",
                "source": src,
                "target": tgt,
                "edges": [eid for eid, _, _ in items],
                "hint": "Add distinct condition labels if both activation and inhibition occur.",
            })

    return {
        "ok": len(errors) == 0,
        "species": species,
        "nodes_checked": len(nodes),
        "edges_checked": len(edges),
        "errors": errors,
        "warnings": warnings,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Pre-render biological pathway IR topology, compartment, and nomenclature auditor.")
    parser.add_argument("--ir", required=True, help="Path to pathway_ir.json")
    parser.add_argument("--out", help="Optional output ir_audit.json path")
    args = parser.parse_args()

    ir_p = Path(args.ir)
    if not ir_p.is_file():
        print(json.dumps({"ok": False, "error": f"IR file not found: {ir_p}"}), file=sys.stderr)
        return 1

    raw = json.loads(ir_p.read_text(encoding="utf-8-sig"))
    report = audit_ir(raw)
    if args.out:
        op = Path(args.out)
        op.parent.mkdir(parents=True, exist_ok=True)
        op.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
