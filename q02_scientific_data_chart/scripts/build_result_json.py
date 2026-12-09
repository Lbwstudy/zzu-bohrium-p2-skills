#!/usr/bin/env python3
"""Assemble Harbor-compliant /app/output/result.json for scientific-data-chart-skill.

Preserves case_id and EVERY key declared in output_contract while bundling
editable SVG, PDF/PNG exports, bidirectional source_mapping.json, independent
numerical audit results, uncertainty notes, and change_records.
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
        for k in ("required_fields",):
            if isinstance(oc.get(k), list):
                return [str(x) for x in oc[k]]
        for k in ("fields", "properties"):
            if isinstance(oc.get(k), dict):
                return list(oc[k].keys())
        return [str(k) for k in oc.keys()]
    if isinstance(oc, list):
        return [str(x) for x in oc]
    return []


def main() -> int:
    parser = argparse.ArgumentParser(description="Build Harbor-compliant result.json for Challenge 2.")
    parser.add_argument("--case-json", help="Path to /input/case.json")
    parser.add_argument("--case-id", help="Fallback case_id")
    parser.add_argument("--svg", required=True, help="Final editable SVG path")
    parser.add_argument("--pdf", help="Rendered PDF path")
    parser.add_argument("--png", help="Rendered PNG path")
    parser.add_argument("--mapping", help="Bidirectional source_mapping.json path")
    parser.add_argument("--audit", help="chart_audit.json path")
    parser.add_argument("--changes", help="Optional change_records.json path")
    parser.add_argument("--extra-uncertainty", action="append", default=[], help="Extra uncertainty notes")
    parser.add_argument("--extra-json", help="Optional JSON overrides for custom output_contract fields")
    parser.add_argument("--out", required=True, help="Output result.json path")
    args = parser.parse_args()

    case_data = load_optional_json(args.case_json)
    mapping = load_optional_json(args.mapping)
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
        limitations.append("PDF export missing.")
    if not png_ok:
        limitations.append("PNG export missing.")
    if audit and not audit_ok:
        limitations.append(f"Chart audit reported issues: {audit.get('issues', [])}")

    status = "completed" if (svg_ok and (pdf_ok or png_ok) and audit_ok) else "partial"

    sources = []
    for pan in mapping.get("panels", []):
        sources.append({
            "panel": pan.get("panel_id"),
            "file": pan.get("source_file"),
            "columns": [c for c in [pan.get("x_col"), pan.get("y_col"), pan.get("hue_col")] if c],
            "error_type": pan.get("error_type"),
            "n_values": pan.get("n_values"),
        })

    uncertainty = [{"kind": "note", "note": u} for u in args.extra_uncertainty]
    if audit.get("warnings"):
        for w in audit["warnings"]:
            uncertainty.append({"kind": "audit_warning", "detail": w})

    artifacts = {
        "editable_source": str(args.svg) if svg_ok else None,
        "pdf_preview": str(args.pdf) if pdf_ok else None,
        "png_preview": str(args.png) if png_ok else None,
        "source_mapping": str(args.mapping) if args.mapping and Path(args.mapping).exists() else None,
        "audit_report": str(args.audit) if args.audit and Path(args.audit).exists() else None,
        "change_records_file": str(args.changes) if args.changes and Path(args.changes).exists() else None,
    }

    result: dict[str, Any] = {
        "case_id": case_id,
        "skill": "scientific-data-chart-skill",
        "workorder": "source_value_chart",
        "status": status,
        "limitations": limitations,
        "artifacts": artifacts,
        "editable_files": [p for p in [artifacts["editable_source"]] if p],
        "export_files": [p for p in [artifacts["pdf_preview"], artifacts["png_preview"]] if p],
        "sources": sources,
        "source_data_binding": {
            "primitives_linked": mapping.get("primitive_count", 0),
            "rows_reverse_indexed": len(mapping.get("row_to_primitives", {})),
            "primitives_reverified_against_raw_table": audit.get("primitives_reverified_against_raw_table", 0),
        },
        "uncertainty": uncertainty,
        "change_records": changes.get("change_records", []),
        "export_checks": {
            "audit_passed": audit_ok,
            "issues": audit.get("issues", []),
            "warnings": audit.get("warnings", []),
        },
    }

    contract_keys = extract_contract_keys(case_data)
    fallback_map = {
        "case_id": case_id,
        "status": status,
        "editable_source": artifacts["editable_source"],
        "editable_svg": artifacts["editable_source"],
        "svg_path": artifacts["editable_source"],
        "pdf_path": artifacts["pdf_preview"],
        "png_path": artifacts["png_preview"],
        "exports": result["export_files"],
        "source_mapping": artifacts["source_mapping"],
        "sources": sources,
        "uncertainty": uncertainty,
        "change_records": result["change_records"],
        "export_checks": result["export_checks"],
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
    out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"ok": True, "out": str(out_path), "status": status, "contract_keys_preserved": contract_keys}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
