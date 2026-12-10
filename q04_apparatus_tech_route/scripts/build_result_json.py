#!/usr/bin/env python3
"""Assemble Harbor-compliant /app/output/result.json for apparatus-tech-route-skill (Challenge 4)."""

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
            return [str(x) for x in oc["required_fields"]]
        for k in ("fields", "properties"):
            if isinstance(oc.get(k), dict):
                return list(oc[k].keys())
        return [str(k) for k in oc.keys()]
    if isinstance(oc, list):
        return [str(x) for x in oc]
    return []


def _render_route_report(result: dict[str, Any], trace: dict[str, Any], topo: dict[str, Any], changes: dict[str, Any]) -> str:
    lines = [
        f"# Apparatus & Technical Route Provenance Report (`{result['case_id']}`)",
        "",
        f"- **Status**: `{result['status']}` | **Topology Audit**: `{result['export_checks'].get('topology_passed')}` | **SVG Audit**: `{result['export_checks'].get('svg_audit_passed')}`",
        f"- **Visual QA Metrics**: `label_unit_overlap_count={result['export_checks'].get('label_unit_overlap_count')}`, `stream_crossing_count={result['export_checks'].get('stream_crossing_count')}`, `png_non_blank={result['export_checks'].get('png_non_blank')}`",
        f"- **Editable Source**: `{result['artifacts'].get('editable_source')}`",
        f"- **Exports**: PDF=`{result['artifacts'].get('pdf_preview')}`, PNG=`{result['artifacts'].get('png_preview')}`",
    ]
    if changes:
        lines.append(
            f"- **Edit Geometry Invariance**: `geometry_invariant_verified = {changes.get('geometry_invariant_verified')}` "
            f"(applied `{changes.get('operations_applied', len(result['change_records']))}` ops)"
        )
    if result.get("sources"):
        lines.extend(["", "## Grounded Units & Streams (Sample up to 25)", "| Element | Source Reference |", "| :--- | :--- |"])
        for s in result["sources"][:25]:
            lines.append(f"| `{s.get('element')}` | {s.get('source_ref')} |")
    if result.get("uncertainty"):
        lines.extend(["", "## Explicit Uncertainties"])
        for u in result["uncertainty"]:
            lines.append(f"- {json.dumps(u, ensure_ascii=False)}")
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Build Harbor-compliant result.json for Challenge 4.")
    parser.add_argument("--case-json", help="Path to /input/case.json")
    parser.add_argument("--case-id", help="Fallback case_id")
    parser.add_argument("--svg", required=True, help="Final editable SVG path")
    parser.add_argument("--pdf", help="Rendered PDF path")
    parser.add_argument("--png", help="Rendered PNG path")
    parser.add_argument("--trace", help="traceability_map.json path")
    parser.add_argument("--topo-audit", help="topology_audit.json path")
    parser.add_argument("--svg-audit", help="svg_audit.json path")
    parser.add_argument("--changes", help="Optional change_records.json path")
    parser.add_argument("--extra-json", help="Optional custom output_contract field overrides")
    parser.add_argument("--out", required=True, help="Output result.json path")
    args = parser.parse_args()

    case_data = load_optional_json(args.case_json)
    trace = load_optional_json(args.trace)
    topo = load_optional_json(args.topo_audit)
    svg_audit = load_optional_json(args.svg_audit)
    changes = load_optional_json(args.changes)
    extra = load_optional_json(args.extra_json)

    case_id = args.case_id or case_data.get("case_id") or case_data.get("id") or "unknown_case"
    svg_ok = Path(args.svg).exists() and Path(args.svg).stat().st_size > 0
    pdf_ok = bool(args.pdf and Path(args.pdf).exists() and Path(args.pdf).stat().st_size > 0)
    png_ok = bool(args.png and Path(args.png).exists() and Path(args.png).stat().st_size > 0)
    topo_ok = bool(topo.get("ok", True)) if topo else True
    svg_a_ok = bool(svg_audit.get("ok", True)) if svg_audit else True

    limitations: list[str] = []
    if not svg_ok:
        limitations.append("Editable SVG missing.")
    if not pdf_ok:
        limitations.append("PDF export missing.")
    if not png_ok:
        limitations.append("PNG export missing.")
    if topo and not topo_ok:
        limitations.append(f"Topology audit flagged issues: {topo.get('issues', [])}")
    if svg_audit and not svg_a_ok:
        limitations.append(f"SVG audit flagged issues: {svg_audit.get('audit', {}).get('issues', [])}")

    status = "completed" if (svg_ok and (pdf_ok or png_ok) and topo_ok and svg_a_ok) else "partial"

    sources = []
    seen = set()
    for grp in ("units", "streams"):
        for item in trace.get(grp, []):
            ref = item.get("source_ref", "")
            if ref and ref != "unspecified" and ref not in seen:
                seen.add(ref)
                sources.append({"element": item.get("svg_id"), "source_ref": ref})

    artifacts = {
        "editable_source": str(args.svg) if svg_ok else None,
        "pdf_preview": str(args.pdf) if pdf_ok else None,
        "png_preview": str(args.png) if png_ok else None,
        "traceability_map": str(args.trace) if args.trace and Path(args.trace).exists() else None,
        "topology_audit": str(args.topo_audit) if args.topo_audit and Path(args.topo_audit).exists() else None,
        "svg_audit": str(args.svg_audit) if args.svg_audit and Path(args.svg_audit).exists() else None,
        "change_records_file": str(args.changes) if args.changes and Path(args.changes).exists() else None,
    }

    result: dict[str, Any] = {
        "case_id": case_id,
        "skill": "apparatus-tech-route-skill",
        "workorder": "apparatus_and_technical_route",
        "status": status,
        "limitations": limitations,
        "artifacts": artifacts,
        "editable_files": [p for p in [artifacts["editable_source"]] if p],
        "export_files": [p for p in [artifacts["pdf_preview"], artifacts["png_preview"]] if p],
        "sources": sources,
        "uncertainty": topo.get("uncertainty", []),
        "change_records": changes.get("change_records", []),
        "export_checks": {
            "topology_passed": topo_ok,
            "svg_audit_passed": svg_a_ok,
            "label_unit_overlap_count": svg_audit.get("audit", {}).get("label_unit_overlap_count", 0),
            "stream_crossing_count": svg_audit.get("audit", {}).get("stream_crossing_count", 0),
            "png_non_blank": svg_audit.get("export", {}).get("artifacts", {}).get("png", {}).get("non_blank"),
            "topology_issues": topo.get("issues", []),
            "svg_issues": svg_audit.get("audit", {}).get("issues", []),
            "backends_used": svg_audit.get("export", {}).get("backends_used", {}),
        },
    }

    contract_keys = extract_contract_keys(case_data)
    fallback = {
        "case_id": case_id,
        "status": status,
        "editable_source": artifacts["editable_source"],
        "editable_svg": artifacts["editable_source"],
        "pdf_path": artifacts["pdf_preview"],
        "png_path": artifacts["png_preview"],
        "exports": result["export_files"],
        "sources": sources,
        "uncertainty": result["uncertainty"],
        "change_records": result["change_records"],
        "export_checks": result["export_checks"],
    }
    for k in contract_keys:
        if k in extra:
            result[k] = extra[k]
        elif k not in result:
            result[k] = fallback.get(k, None)
    for k, v in extra.items():
        result[k] = v

    out_p = Path(args.out)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    report_p = out_p.parent / "route_provenance_report.md"
    result["artifacts"]["provenance_report"] = str(report_p)
    report_p.write_text(_render_route_report(result, trace, topo, changes), encoding="utf-8")
    out_p.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"ok": True, "out": str(out_p), "report": str(report_p), "status": status, "contract_keys_preserved": contract_keys}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
