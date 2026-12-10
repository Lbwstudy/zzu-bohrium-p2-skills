#!/usr/bin/env python3
"""Assemble Harbor-compliant /app/output/result.json for academic-ppt-gen-edit-skill (Challenge 7)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


def load_optional_json(path_str: str | None) -> dict[str, Any]:
    if not path_str or not Path(path_str).exists():
        return {}
    return json.loads(Path(path_str).read_text(encoding="utf-8-sig"))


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


def _render_edit_report(result: dict[str, Any], diff_data: dict[str, Any], audit: dict[str, Any]) -> str:
    vd = result["version_diff_summary"]
    lines = [
        f"# Academic PPT Generation & Edit Audit Report (`{result['case_id']}`)",
        "",
        f"- **Status**: `{result['status']}` | **Preview Mode**: `{result['export_checks'].get('preview_mode')}`",
        f"- **Master/Theme Preserved (SHA-256 Byte-Identical)**: `{vd.get('master_preserved')}`",
        f"- **Modified Slides**: `{vd.get('modified_slides')}` | **Untouched Byte-Identical Slides**: `{vd.get('untouched_slides_byte_identical')}`",
        f"- **Audit Passed**: `{result['export_checks'].get('audit_passed')}` (issues=`{len(result['export_checks'].get('issues', []))}`, warnings=`{len(result['export_checks'].get('warnings', []))}`)",
    ]
    if result.get("change_records"):
        lines.extend(["", "## Logged Change Operations", "| # | Operation | Target | Detail |", "| :--- | :--- | :--- | :--- |"])
        for i, cr in enumerate(result["change_records"][:25], start=1):
            lines.append(f"| {i} | `{cr.get('op', '')}` | `{cr.get('slide_index', cr.get('target', ''))}` | {json.dumps({k: v for k, v in cr.items() if k not in ('op', 'slide_index')}, ensure_ascii=False)[:90]} |")
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Build Harbor-compliant result.json for Challenge 7.")
    parser.add_argument("--case-json", help="Path to /input/case.json")
    parser.add_argument("--case-id")
    parser.add_argument("--pptx", required=True)
    parser.add_argument("--pdf")
    parser.add_argument("--png-dir")
    parser.add_argument("--diff-json", help="slide_diff.json path")
    parser.add_argument("--change-log", help="Patch/gen log JSON path")
    parser.add_argument("--audit", help="deck_audit.json path")
    parser.add_argument("--extra-uncertainty", action="append", default=[])
    parser.add_argument("--extra-json")
    parser.add_argument("--out", required=True)
    args = parser.parse_args()

    case_data = load_optional_json(args.case_json)
    diff_data = load_optional_json(args.diff_json)
    clog = load_optional_json(args.change_log)
    audit = load_optional_json(args.audit)
    extra = load_optional_json(args.extra_json)

    case_id = args.case_id or case_data.get("case_id") or case_data.get("id") or "unknown_case"
    pptx_ok = Path(args.pptx).exists() and Path(args.pptx).stat().st_size > 0
    pdf_ok = bool(args.pdf and Path(args.pdf).exists() and Path(args.pdf).stat().st_size > 0)
    pngs = [str(p) for p in sorted(Path(args.png_dir).glob("*.png"))] if (args.png_dir and Path(args.png_dir).exists()) else []
    audit_ok = bool(audit.get("ok", True)) if audit else True

    limitations = [str(x) for x in audit.get("render", {}).get("limitations", [])]
    if not pptx_ok:
        limitations.append("Editable PPTX missing.")
    if not pdf_ok:
        limitations.append("PDF preview missing.")
    if audit and not audit_ok:
        limitations.append(f"Audit flagged issues: {audit.get('issues', [])}")

    status = "completed" if (pptx_ok and pdf_ok and audit_ok) else "partial"

    artifacts = {
        "editable_pptx": str(args.pptx) if pptx_ok else None,
        "pdf_preview": str(args.pdf) if pdf_ok else None,
        "png_previews": pngs,
        "slide_diff": str(args.diff_json) if args.diff_json and Path(args.diff_json).exists() else None,
        "audit_report": str(args.audit) if args.audit and Path(args.audit).exists() else None,
    }

    result: dict[str, Any] = {
        "case_id": case_id,
        "skill": "academic-ppt-gen-edit-skill",
        "status": status,
        "limitations": limitations,
        "artifacts": artifacts,
        "editable_files": [p for p in [artifacts["editable_pptx"]] if p],
        "export_files": [p for p in [artifacts["pdf_preview"]] if p] + pngs,
        "version_diff_summary": {
            "master_preserved": diff_data.get("master_preserved", True),
            "modified_slides": diff_data.get("modified_slides", []),
            "untouched_slides_byte_identical": diff_data.get("untouched_slides_byte_identical", []),
        },
        "sources": [{"kind": "edit_log", "path": str(args.change_log)}] if args.change_log else [],
        "uncertainty": [{"kind": "note", "note": u} for u in args.extra_uncertainty],
        "change_records": clog.get("change_records", []),
        "export_checks": {
            "audit_passed": audit_ok,
            "preview_mode": audit.get("render", {}).get("preview_mode", "none"),
            "slide_count": audit.get("slide_count", 0),
            "slides_with_notes": audit.get("slides_with_notes", 0),
            "issues": audit.get("issues", []),
            "warnings": audit.get("warnings", []),
        },
    }

    contract_keys = extract_contract_keys(case_data)
    fallback = {
        "case_id": case_id,
        "status": status,
        "pptx_path": artifacts["editable_pptx"],
        "editable_pptx": artifacts["editable_pptx"],
        "pdf_path": artifacts["pdf_preview"],
        "png_paths": pngs,
        "slide_diff": artifacts["slide_diff"],
        "sources": result["sources"],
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

    op = Path(args.out)
    op.parent.mkdir(parents=True, exist_ok=True)
    report_p = op.parent / "deck_edit_audit_report.md"
    result["artifacts"]["edit_audit_report"] = str(report_p)
    report_p.write_text(_render_edit_report(result, diff_data, audit), encoding="utf-8")
    op.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"ok": True, "out": str(op), "report": str(report_p), "status": status, "contract_keys_preserved": contract_keys}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
