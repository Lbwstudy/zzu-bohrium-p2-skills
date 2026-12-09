#!/usr/bin/env python3
"""Assemble Harbor-compliant /app/output/result.json for paper-to-academic-ppt-skill (Challenge 6)."""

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


def _render_paper_deck_report(result: dict[str, Any], ev_map: dict[str, Any], audit: dict[str, Any]) -> str:
    lines = [
        f"# Paper-to-Academic-PPT Evidence & Audit Report (`{result['case_id']}`)",
        "",
        f"- **Status**: `{result['status']}` | **Slides**: `{result['slide_count']}` | **Preview Mode**: `{result['export_checks'].get('preview_mode')}`",
        f"- **Editable PPTX**: `{result['artifacts'].get('editable_pptx')}`",
        f"- **Audit Passed**: `{result['export_checks'].get('audit_passed')}` (issues=`{len(result['export_checks'].get('issues', []))}`, warnings=`{len(result['export_checks'].get('warnings', []))}`)",
        "",
        "## Slide-by-Slide Evidence Grounding Matrix",
        "| Slide | Title | Grounded Paper Refs |",
        "| :--- | :--- | :--- |",
    ]
    for sl in ev_map.get("slides", []):
        refs = ", ".join(str(r.get("locator") or r.get("ref") or r.get("id") or r) for r in sl.get("evidence_refs", [])[:6])
        lines.append(f"| {sl.get('slide_index')} | {str(sl.get('title', ''))[:55]} | {refs or '—'} |")
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Build Harbor-compliant result.json for Challenge 6.")
    parser.add_argument("--case-json", help="Path to /input/case.json")
    parser.add_argument("--case-id", help="Fallback case_id")
    parser.add_argument("--pptx", required=True, help="Final editable .pptx path")
    parser.add_argument("--pdf", help="Rendered PDF path")
    parser.add_argument("--png-dir", help="Directory containing rendered slide PNGs")
    parser.add_argument("--evidence-map", help="evidence_map.json path")
    parser.add_argument("--audit", help="deck_audit.json path")
    parser.add_argument("--extra-uncertainty", action="append", default=[], help="Extra uncertainty items")
    parser.add_argument("--extra-json", help="Optional custom output_contract field overrides")
    parser.add_argument("--out", required=True, help="Output result.json path")
    args = parser.parse_args()

    case_data = load_optional_json(args.case_json)
    ev_map = load_optional_json(args.evidence_map)
    audit = load_optional_json(args.audit)
    extra = load_optional_json(args.extra_json)

    case_id = args.case_id or case_data.get("case_id") or case_data.get("id") or "unknown_case"
    pptx_ok = Path(args.pptx).exists() and Path(args.pptx).stat().st_size > 0
    pdf_ok = bool(args.pdf and Path(args.pdf).exists() and Path(args.pdf).stat().st_size > 0)
    pngs = [str(p) for p in sorted(Path(args.png_dir).glob("*.png"))] if (args.png_dir and Path(args.png_dir).exists()) else []
    audit_ok = bool(audit.get("ok", True)) if audit else True

    limitations: list[str] = []
    for lim in audit.get("render", {}).get("limitations", []):
        limitations.append(str(lim))
    if not pptx_ok:
        limitations.append("Editable PPTX missing.")
    if not pdf_ok:
        limitations.append("PDF preview missing.")
    if audit and not audit_ok:
        limitations.append(f"Deck audit flagged issues: {audit.get('issues', [])}")

    status = "completed" if (pptx_ok and pdf_ok and audit_ok) else "partial"

    sources = []
    for sl in ev_map.get("slides", []):
        for ref in sl.get("evidence_refs", []):
            sources.append({"slide": sl.get("slide_index"), **ref})

    uncertainty = [{"kind": "note", "note": u} for u in args.extra_uncertainty]
    for w in audit.get("warnings", []):
        uncertainty.append({"kind": "audit_warning", "detail": w})

    artifacts = {
        "editable_pptx": str(args.pptx) if pptx_ok else None,
        "pdf_preview": str(args.pdf) if pdf_ok else None,
        "png_previews": pngs,
        "evidence_map": str(args.evidence_map) if args.evidence_map and Path(args.evidence_map).exists() else None,
        "audit_report": str(args.audit) if args.audit and Path(args.audit).exists() else None,
    }

    result: dict[str, Any] = {
        "case_id": case_id,
        "skill": "paper-to-academic-ppt-skill",
        "status": status,
        "limitations": limitations,
        "artifacts": artifacts,
        "editable_files": [p for p in [artifacts["editable_pptx"]] if p],
        "export_files": [p for p in [artifacts["pdf_preview"]] if p] + pngs,
        "slide_count": ev_map.get("slide_count", audit.get("ooxml_summary", {}).get("slides", 0)),
        "sources": sources,
        "evidence_map_summary": [{"slide": s["slide_index"], "title": s["title"], "refs": len(s.get("evidence_refs", []))} for s in ev_map.get("slides", [])],
        "uncertainty": uncertainty,
        "change_records": [{"op": "compile_paper_to_deck", "engine": ev_map.get("engine"), "template_used": ev_map.get("template_used")}],
        "export_checks": {
            "audit_passed": audit_ok,
            "preview_mode": audit.get("render", {}).get("preview_mode", "none"),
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
        "evidence_map": artifacts["evidence_map"],
        "sources": sources,
        "uncertainty": uncertainty,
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
    report_p = out_p.parent / "deck_evidence_report.md"
    result["artifacts"]["evidence_report"] = str(report_p)
    report_p.write_text(_render_paper_deck_report(result, ev_map, audit), encoding="utf-8")
    out_p.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"ok": True, "out": str(out_p), "report": str(report_p), "status": status, "contract_keys_preserved": contract_keys}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
