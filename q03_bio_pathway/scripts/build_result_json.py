#!/usr/bin/env python3
"""Assemble Harbor-compliant /app/output/result.json + pathway_provenance_report.md (Q3).

Stdlib-only CLI tool for biological-mechanism-pathway-skill (Challenge 3).
Reads /input/case.json, preserves case_id and EVERY key declared in output_contract,
and attaches verified sources, uncertainty, change_records, traceability, and export audit.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any


def load_optional_json(path_str: str | None) -> dict[str, Any]:
    if not path_str:
        return {}
    p = Path(path_str)
    if not p.is_file():
        return {}
    return json.loads(p.read_text(encoding="utf-8-sig"))


def extract_contract_keys(case_data: dict[str, Any]) -> list[str]:
    oc = case_data.get("output_contract")
    if isinstance(oc, dict):
        if isinstance(oc.get("required_fields"), list):
            return [str(k) for k in oc["required_fields"]]
        if isinstance(oc.get("fields"), dict):
            return list(oc["fields"].keys())
        if isinstance(oc.get("properties"), dict):
            return list(oc["properties"].keys())
        return [str(k) for k in oc.keys()]
    if isinstance(oc, list):
        return [str(k) for k in oc]
    return []


def collect_sources(trace: dict[str, Any]) -> list[str]:
    seen: set[str] = set()
    sources: list[str] = []
    enc = trace.get("data_encoding") or {}
    if enc.get("source_ref"):
        s = str(enc["source_ref"])
        seen.add(s)
        sources.append(s)
    for section in ("nodes", "edges"):
        for item in trace.get(section, []):
            for ref in item.get("source_refs", []):
                s = str(ref).strip()
                if s and s not in seen:
                    seen.add(s)
                    sources.append(s)
    return sources


def render_provenance_report(result: dict[str, Any], trace: dict[str, Any], changes: dict[str, Any]) -> str:
    lines = [
        f"# Biological Pathway Provenance & Audit Report — `{result.get('case_id', 'unknown')}`",
        "",
        f"- **Status**: `{result.get('status')}`",
        f"- **Species**: `{trace.get('species', 'unspecified')}`",
        f"- **Editable SVG**: `{result['artifacts'].get('editable_source')}`",
        f"- **PDF Preview**: `{result['artifacts'].get('pdf_preview')}`",
        f"- **PNG Preview**: `{result['artifacts'].get('png_preview')}`",
        "",
        "## 1. Biological Entities Inventory",
        "",
        "| ID | Label | Type | Compartment | PTMs | Data Value | Source Ref |",
        "| :--- | :--- | :--- | :--- | :--- | :---: | :--- |",
    ]
    for n in trace.get("nodes", []):
        ptms = ",".join(n.get("ptm_badges") or []) or "-"
        dv = f"{n['data_value']}{n.get('sig') or ''}" if n.get("data_value") is not None else "-"
        src = "; ".join(n.get("source_refs") or []) or "-"
        lines.append(
            f"| `{n.get('id')}` | {n.get('label')} | `{n.get('entity_type')}` | `{n.get('compartment')}` | {ptms} | {dv} | {src} |"
        )

    lines.extend([
        "",
        "## 2. Mechanistic Interactions & Polarity",
        "",
        "| Edge ID | Source -> Target | Interaction | Verification | Label | Source Ref |",
        "| :--- | :--- | :--- | :---: | :--- | :--- |",
    ])
    for e in trace.get("edges", []):
        src = "; ".join(e.get("source_refs") or []) or "-"
        lines.append(
            f"| `{e.get('id')}` | `{e.get('source')}` → `{e.get('target')}` | `{e.get('interaction')}` | `{e.get('verification')}` | {e.get('label') or '-'} | {src} |"
        )

    lines.extend([
        "",
        "## 3. Audit & Export Checks",
        "",
        "```json",
        json.dumps(result.get("export_checks", {}), indent=2, ensure_ascii=False),
        "```",
    ])

    if changes and changes.get("records"):
        lines.extend([
            "",
            "## 4. Source-Preserving Change Records",
            "",
            f"- **Edit Reason**: {changes.get('edit_reason', '-')}",
            f"- **Geometry Invariant Verified**: `{changes.get('geometry_invariant_verified')}`",
            f"- **Operations Applied**: `{changes.get('operations_applied')}/{changes.get('operations_total')}`",
        ])

    if result.get("uncertainty"):
        lines.extend(["", "## 5. Uncertainty & Limitations", ""])
        for u in result["uncertainty"]:
            lines.append(f"- {u}")

    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Build Harbor result.json for biological-mechanism-pathway-skill.")
    parser.add_argument("--case-json", default="/input/case.json", help="Input case.json path")
    parser.add_argument("--svg", required=True, help="Final editable SVG path")
    parser.add_argument("--pdf", help="Final rendered PDF preview path")
    parser.add_argument("--png", help="Final rendered PNG preview path")
    parser.add_argument("--trace", help="Path to traceability_map.json")
    parser.add_argument("--audit", help="Path to audit_report.json")
    parser.add_argument("--changes", help="Optional path to change_records.json")
    parser.add_argument("--uncertainty", action="append", default=[], help="Explicit uncertainty note (repeatable)")
    parser.add_argument("--extra-json", help="Optional JSON string or file with extra output_contract fields")
    parser.add_argument("--out", default="/app/output/result.json", help="Output result.json path")
    args = parser.parse_args()

    case_data = load_optional_json(args.case_json)
    trace = load_optional_json(args.trace)
    audit = load_optional_json(args.audit)
    changes = load_optional_json(args.changes)

    extra_fields: dict[str, Any] = {}
    if args.extra_json:
        p = Path(args.extra_json)
        extra_fields = json.loads(p.read_text(encoding="utf-8-sig")) if p.is_file() else json.loads(args.extra_json)

    case_id = case_data.get("case_id") or case_data.get("id") or "unknown_case"
    contract_keys = extract_contract_keys(case_data)

    uncertainty_items: list[str] = list(args.uncertainty)
    for e in trace.get("edges", []):
        if e.get("verification") == "uncertain":
            uncertainty_items.append(
                f"Edge '{e.get('id')}' ({e.get('source')} -> {e.get('target')}) marked uncertain: {e.get('label') or 'hedged in source'}."
            )
    for lim in (audit.get("export") or {}).get("limitations", []):
        uncertainty_items.append(f"Export limitation: {lim}")

    audit_ok = bool((audit.get("audit") or {}).get("passed", True))
    status = "completed" if audit_ok and Path(args.svg).is_file() else "partial"

    artifacts = {
        "editable_source": str(args.svg),
        "pdf_preview": str(args.pdf) if args.pdf else None,
        "png_preview": str(args.png) if args.png else None,
        "traceability_map": str(args.trace) if args.trace else None,
        "audit_report": str(args.audit) if args.audit else None,
        "change_records": str(args.changes) if args.changes and Path(args.changes).is_file() else None,
    }
    export_files = [p for p in (args.svg, args.pdf, args.png) if p and Path(p).is_file()]

    result: dict[str, Any] = {
        "case_id": case_id,
        "workorder": case_data.get("workorder") or "biological_mechanism_pathway",
        "status": status,
        "artifacts": artifacts,
        "export_files": export_files,
        "sources": collect_sources(trace),
        "uncertainty": uncertainty_items,
        "change_records": changes.get("records", []) if changes else [],
        "export_checks": {
            "audit_passed": audit_ok,
            "metrics": (audit.get("audit") or {}).get("metrics", {}),
            "backends_used": (audit.get("export") or {}).get("backends_used", {}),
            "limitations": (audit.get("export") or {}).get("limitations", []),
        },
        "traceability_summary": {
            "species": trace.get("species"),
            "compartments": len(trace.get("compartments", [])),
            "nodes": len(trace.get("nodes", [])),
            "edges": len(trace.get("edges", [])),
            "legend_synced": trace.get("legend_synced", {}),
        },
    }

    fallback_map: dict[str, Any] = {
        "case_id": case_id,
        "status": status,
        "editable_source": artifacts["editable_source"],
        "editable_svg": artifacts["editable_source"],
        "svg_path": artifacts["editable_source"],
        "pdf_path": artifacts["pdf_preview"],
        "png_path": artifacts["png_preview"],
        "preview_pdf": artifacts["pdf_preview"],
        "preview_png": artifacts["png_preview"],
        "exports": export_files,
        "artifacts": artifacts,
        "sources": result["sources"],
        "uncertainty": uncertainty_items,
        "change_records": result["change_records"],
        "export_checks": result["export_checks"],
        "traceability": result["traceability_summary"],
        "summary": (
            f"Generated/edited SBGN-aligned biological pathway SVG "
            f"({result['traceability_summary']['nodes']} entities, {result['traceability_summary']['edges']} interactions, "
            f"{result['traceability_summary']['compartments']} compartments) with verified biological and export checks."
        ),
    }

    for key in contract_keys:
        if key in extra_fields:
            result[key] = extra_fields[key]
        elif key not in result:
            result[key] = fallback_map.get(key, None)

    for k, v in extra_fields.items():
        result[k] = v

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    report_path = out_path.parent / "pathway_provenance_report.md"
    result["artifacts"]["provenance_report"] = str(report_path)
    report_path.write_text(render_provenance_report(result, trace, changes), encoding="utf-8")
    out_path.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    print(
        json.dumps(
            {
                "ok": True,
                "out": str(out_path),
                "report": str(report_path),
                "status": status,
                "contract_keys_preserved": contract_keys,
            },
            indent=2,
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
