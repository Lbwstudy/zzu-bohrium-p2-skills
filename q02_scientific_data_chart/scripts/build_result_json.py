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


def render_provenance_markdown(result: dict[str, Any], mapping: dict[str, Any], audit: dict[str, Any], changes: dict[str, Any]) -> str:
    lines: list[str] = [
        f"# Scientific Data Chart Provenance & Audit Report (`{result['case_id']}`)",
        "",
        f"- **Status**: `{result['status']}` | **Engine**: `{mapping.get('engine', audit.get('engine', 'unknown'))}` | **Style Preset**: `{mapping.get('style_preset', 'N/A')}`",
        f"- **Editable Source**: `{result['artifacts'].get('editable_source')}`",
        f"- **Exports**: PDF=`{result['artifacts'].get('pdf_preview')}`, PNG=`{result['artifacts'].get('png_preview')}`",
        "",
        "## 1. Source Data Files & SHA-256 Fingerprints",
    ]
    src_files = mapping.get("source_files") or {}
    if src_files:
        for fname, meta in src_files.items():
            lines.append(f"- `{fname}` — SHA-256: `{meta.get('sha256', 'N/A')}` | Sheets: `{meta.get('sheets_used', [])}`")
    else:
        for s in result.get("sources", []):
            lines.append(f"- Panel `{s.get('panel')}`: `{s.get('file')}` (sheet=`{s.get('sheet')}`, error=`{s.get('error_type')}`)")

    lines.extend([
        "",
        "## 2. Independent Verification & Export Quality",
        f"- **Audit Passed**: `{audit.get('ok', True)}` (issues: `{len(audit.get('issues', []))}`, warnings: `{len(audit.get('warnings', []))}`)",
        f"- **Primitives Linked / Re-verified Against Raw Table**: `{mapping.get('primitive_count', 0)}` / `{audit.get('primitives_reverified_against_raw_table', 0)}`",
        f"- **Reverse-Indexed Source Rows**: `{len(mapping.get('row_to_primitives', {}))}`",
        f"- **Editable `<text>` Elements / Outlined Glyph Paths**: `{audit.get('text_elements', 0)}` / `{audit.get('outlined_glyph_paths', 0)}`",
    ])
    if changes:
        lines.append(
            f"- **Edit Geometry Invariance**: `geometry_invariant_verified = {changes.get('geometry_invariant_verified')}` "
            f"(`{str(changes.get('geometry_sha256_before', ''))[:16]}...` -> `{str(changes.get('geometry_sha256_after', ''))[:16]}...`)"
        )
    png_q = audit.get("png_quality")
    if isinstance(png_q, dict) and png_q.get("exists"):
        lines.append(
            f"- **PNG Verification**: `{png_q.get('width_px')}x{png_q.get('height_px')} px`, "
            f"est. DPI=`{png_q.get('estimated_dpi', 'N/A')}`, non_blank=`{png_q.get('non_blank', 'N/A')}`"
        )

    prims = mapping.get("primitives", [])
    if prims:
        lines.extend([
            "",
            "## 3. Bidirectional Primitive-to-Source-Row Map (Sample up to 25)",
            "| Primitive ID | Panel | Series | X | Value ± Error (n) | Source File / Sheet | Source Rows (1-based) |",
            "| :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
        ])
        for pr in prims[:25]:
            sh = f" / {pr['source_sheet']}" if pr.get("source_sheet") else ""
            rlist = ",".join(str(r) for r in pr.get("source_rows", [])[:8])
            if len(pr.get("source_rows", [])) > 8:
                rlist += ",..."
            lines.append(
                f"| `{pr.get('primitive_id')}` | {pr.get('panel')} | {pr.get('series')} | {pr.get('x_value')} | "
                f"{pr.get('value')} ± {pr.get('error_value', 0)} (n={pr.get('n')}) | `{pr.get('source_file')}{sh}` | {rlist} |"
            )
    if result.get("uncertainty"):
        lines.extend(["", "## 4. Disclosed Uncertainties & Notes"])
        for u in result["uncertainty"]:
            lines.append(f"- {json.dumps(u, ensure_ascii=False)}")
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Build Harbor-compliant result.json and provenance report for Challenge 2.")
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
    parser.add_argument("--out-report", help="Optional Markdown provenance report path (defaults to chart_provenance_report.md next to --out)")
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
            "sheet": pan.get("source_sheet"),
            "columns": [c for c in [pan.get("x_col"), pan.get("y_col"), pan.get("hue_col")] if c],
            "error_type": pan.get("error_type"),
            "n_values": pan.get("n_values"),
        })

    uncertainty = [{"kind": "note", "note": u} for u in args.extra_uncertainty]
    if audit.get("warnings"):
        for w in audit["warnings"]:
            uncertainty.append({"kind": "audit_warning", "detail": w})

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    report_path = Path(args.out_report) if args.out_report else (out_path.parent / "chart_provenance_report.md")

    artifacts = {
        "editable_source": str(args.svg) if svg_ok else None,
        "pdf_preview": str(args.pdf) if pdf_ok else None,
        "png_preview": str(args.png) if png_ok else None,
        "source_mapping": str(args.mapping) if args.mapping and Path(args.mapping).exists() else None,
        "audit_report": str(args.audit) if args.audit and Path(args.audit).exists() else None,
        "change_records_file": str(args.changes) if args.changes and Path(args.changes).exists() else None,
        "provenance_report": str(report_path),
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
            "engine": mapping.get("engine", audit.get("engine", "external")),
            "primitives_linked": mapping.get("primitive_count", 0),
            "rows_reverse_indexed": len(mapping.get("row_to_primitives", {})),
            "primitives_reverified_against_raw_table": audit.get("primitives_reverified_against_raw_table", 0),
        },
        "uncertainty": uncertainty,
        "change_records": changes.get("change_records", []),
        "export_checks": {
            "audit_passed": audit_ok,
            "outlined_glyph_paths": audit.get("outlined_glyph_paths", 0),
            "geometry_invariant_verified": changes.get("geometry_invariant_verified") if changes else None,
            "png_quality": audit.get("png_quality"),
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
        "provenance_report": artifacts["provenance_report"],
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

    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(render_provenance_markdown(result, mapping, audit, changes), encoding="utf-8")
    out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"ok": True, "out": str(out_path), "report": str(report_path), "status": status, "contract_keys_preserved": contract_keys}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
