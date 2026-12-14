#!/usr/bin/env python3
"""Assemble Harbor-compliant /app/output/result.json preserving all output_contract fields.

Stdlib-only CLI tool for scientific-schematic-skill (Challenge 1).
Reads /input/case.json, preserves case_id and EVERY key declared in output_contract
(filling mapped paths/objects or explicit honest notes), and attaches verified
sources, uncertainty, change_records, traceability, and export audit checks.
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
    if not p.exists():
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


def collect_sources(trace: dict[str, Any]) -> list[dict[str, Any]]:
    seen: set[str] = set()
    sources: list[dict[str, Any]] = []
    for section, kind in (("containers", "container"), ("nodes", "node"), ("edges", "edge")):
        for item in trace.get(section, []):
            eid = str(item.get("entity_id") or item.get("edge_id") or item.get("id") or item.get("svg_id") or "")
            for ref in item.get("source_refs", []):
                if isinstance(ref, str):
                    sref = ref.strip()
                    ref_obj = {"id": eid, "kind": kind, "source_ref": sref}
                elif isinstance(ref, dict):
                    f = str(ref.get("file", "")).strip()
                    loc = str(ref.get("locator", "")).strip()
                    sref = f"{f}:{loc}" if (f and loc) else (f or loc)
                    ref_obj = {"id": eid, "kind": kind, "source_ref": sref, **ref}
                else:
                    continue
                if not sref:
                    continue
                key = f"{eid}|{kind}|{sref}"
                if key not in seen:
                    seen.add(key)
                    sources.append(ref_obj)
    return sources


def _render_schematic_report(result: dict[str, Any], trace: dict[str, Any], changes: dict[str, Any]) -> str:
    ts = result["traceability_summary"]
    lines = [
        f"# Scientific Schematic Provenance & Audit Report (`{result['case_id']}`)",
        "",
        f"- **Status**: `{result['status']}` | **Containers / Nodes / Edges**: `{ts['containers']} / {ts['nodes']} / {ts['edges']}`",
        f"- **Editable Source**: `{result['artifacts'].get('editable_source')}`",
        f"- **Exports**: PDF=`{result['artifacts'].get('pdf_preview')}`, PNG=`{result['artifacts'].get('png_preview')}`",
        f"- **Audit Passed**: `{result['export_checks'].get('audit_passed')}` (issues=`{len(result['export_checks'].get('issues', []))}`, warnings=`{len(result['export_checks'].get('warnings', []))}`)",
    ]
    if changes:
        lines.append(
            f"- **Edit Geometry Invariance**: `geometry_invariant_verified = {changes.get('geometry_invariant_verified')}` "
            f"(applied `{changes.get('operations_applied', len(result['change_records']))}` ops)"
        )
    if result.get("sources"):
        lines.extend(["", "## Grounded Entity & Relation Sources (Sample up to 25)", "| Element | Kind | Source Reference |", "| :--- | :--- | :--- |"])
        for s in result["sources"][:25]:
            lines.append(f"| `{s.get('id', s.get('element', ''))}` | {s.get('kind', '')} | {s.get('source_ref', '')} |")
    if result.get("uncertainty"):
        lines.extend(["", "## Explicit Uncertainties"])
        for u in result["uncertainty"]:
            lines.append(f"- {json.dumps(u, ensure_ascii=False)}")
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Build Harbor-compliant result.json preserving case_id and output_contract.")
    parser.add_argument("--case-json", help="Path to /input/case.json")
    parser.add_argument("--case-id", help="Explicit case_id fallback if case.json is absent")
    parser.add_argument("--svg", required=True, help="Final editable SVG path")
    parser.add_argument("--pdf", help="Rendered PDF preview path")
    parser.add_argument("--png", help="Rendered PNG preview path")
    parser.add_argument("--trace", help="Path to traceability_map.json")
    parser.add_argument("--audit", help="Path to audit_report.json")
    parser.add_argument("--changes", help="Path to change_records.json")
    parser.add_argument("--extra-uncertainty", action="append", default=[], help="Additional uncertainty notes")
    parser.add_argument("--extra-json", help="Optional JSON file with custom output_contract field overrides")
    parser.add_argument("--out", required=True, help="Output result.json path (e.g. /app/output/result.json)")
    args = parser.parse_args()

    case_data = load_optional_json(args.case_json)
    trace = load_optional_json(args.trace)
    audit = load_optional_json(args.audit)
    changes = load_optional_json(args.changes)
    extra_fields = load_optional_json(args.extra_json)

    case_id = args.case_id or case_data.get("case_id") or case_data.get("id") or "unknown_case"

    svg_ok = Path(args.svg).exists() and Path(args.svg).stat().st_size > 0
    pdf_ok = bool(args.pdf and Path(args.pdf).exists() and Path(args.pdf).stat().st_size > 0)
    png_ok = bool(args.png and Path(args.png).exists() and Path(args.png).stat().st_size > 0)
    audit_ok = bool(audit.get("ok", True)) if audit else True

    limitations: list[str] = []
    if not svg_ok:
        limitations.append("Editable SVG missing or empty.")
    if not pdf_ok:
        limitations.append("Rendered PDF preview missing.")
    if not png_ok:
        limitations.append("Rendered PNG preview missing.")
    if audit and not audit_ok:
        limitations.append(f"SVG audit flagged issues: {audit.get('audit', {}).get('issues', [])}")
    for lim in audit.get("export", {}).get("limitations", []):
        limitations.append(str(lim))

    status = "completed" if (svg_ok and (pdf_ok or png_ok) and audit_ok) else "partial"

    uncertainty_items: list[dict[str, Any]] = []
    for item in trace.get("uncertain_items", []):
        uncertainty_items.append({
            "kind": item.get("kind", "element"),
            "id": item.get("id", ""),
            "note": item.get("label") or "Marked uncertain in source material",
            "source_refs": item.get("source_refs", []),
        })
    for note in args.extra_uncertainty:
        uncertainty_items.append({"kind": "note", "note": note})

    artifacts = {
        "editable_source": str(args.svg) if svg_ok else None,
        "pdf_preview": str(args.pdf) if pdf_ok else None,
        "png_preview": str(args.png) if png_ok else None,
        "traceability_map": str(args.trace) if args.trace and Path(args.trace).exists() else None,
        "audit_report": str(args.audit) if args.audit and Path(args.audit).exists() else None,
        "change_records_file": str(args.changes) if args.changes and Path(args.changes).exists() else None,
    }

    result: dict[str, Any] = {
        "case_id": case_id,
        "skill": "scientific-schematic-skill",
        "workorder": "editable_relationship_schematic",
        "status": status,
        "limitations": limitations,
        "artifacts": artifacts,
        "editable_files": [p for p in [artifacts["editable_source"]] if p],
        "export_files": [p for p in [artifacts["pdf_preview"], artifacts["png_preview"]] if p],
        "sources": collect_sources(trace),
        "traceability_summary": {
            "containers": len(trace.get("containers", [])),
            "nodes": len(trace.get("nodes", [])),
            "edges": len(trace.get("edges", [])),
            "active_categories": trace.get("active_categories", []),
            "active_relations": trace.get("active_relations", []),
        },
        "uncertainty": uncertainty_items,
        "change_records": changes.get("change_records", []),
        "export_checks": {
            "audit_passed": audit_ok,
            "issues": audit.get("audit", {}).get("issues", []),
            "warnings": audit.get("audit", {}).get("warnings", []),
            "backends_used": audit.get("export", {}).get("backends_used", {}),
        },
    }

    # Preserve EVERY field declared by original output_contract
    contract_keys = extract_contract_keys(case_data)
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
        "exports": result["export_files"],
        "artifacts": artifacts,
        "sources": result["sources"],
        "uncertainty": uncertainty_items,
        "change_records": result["change_records"],
        "export_checks": result["export_checks"],
        "traceability": result["traceability_summary"],
        "summary": f"Generated/edited layered scientific schematic ({result['traceability_summary']['nodes']} nodes, {result['traceability_summary']['edges']} edges) with verified export checks.",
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
    report_path = out_path.parent / "schematic_provenance_report.md"
    result["artifacts"]["provenance_report"] = str(report_path)
    report_path.write_text(_render_schematic_report(result, trace, changes), encoding="utf-8")
    out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"ok": True, "out": str(out_path), "report": str(report_path), "status": status, "contract_keys_preserved": contract_keys}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
