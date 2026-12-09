#!/usr/bin/env python3
"""Assemble Harbor-compliant /app/output/result.json for academic-ppt-template-adapt-skill (Challenge 9)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


def load_optional_json(p: str | None) -> dict[str, Any]:
    if not p or not Path(p).exists():
        return {}
    return json.loads(Path(p).read_text(encoding="utf-8-sig"))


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


def _render_adapt_report(result: dict[str, Any], t_con: dict[str, Any], f_aud: dict[str, Any], a_rep: dict[str, Any]) -> str:
    s = result["template_adaptation_summary"]
    bc = s.get("batch_consistency", {})
    cm = f_aud.get("content_metrics", {})
    lines = [
        f"# Academic PPT Template Adaptation & Fidelity Report (`{result['case_id']}`)",
        "",
        f"- **Status**: `{result['status']}` | **Slides**: `{s.get('slide_count')}` | **Preview Mode**: `{result['export_checks'].get('preview_mode')}`",
        f"- **Frozen Template Master/Theme Inherited (SHA-256 Byte-Identical)**: `{s.get('template_master_inherited')}`",
        f"- **Target Slide Size**: `{t_con.get('slide_size', {}).get('aspect_label', 'N/A')}` ({t_con.get('slide_size', {}).get('width_mm', '?')} × {t_con.get('slide_size', {}).get('height_mm', '?')} mm)",
        f"- **Content Preservation**: Tables=`{cm.get('table_count', 0)}`, Figures=`{cm.get('figure_count', 0)}`, Speaker Notes=`{cm.get('notes_coverage_pct', 0)}%`",
        f"- **Batch Consistency**: `{json.dumps(bc, ensure_ascii=False)}`",
        f"- **Audit Passed**: `{result['export_checks'].get('audit_passed')}` (issues=`{len(result['export_checks'].get('issues', []))}`, warnings=`{len(result['export_checks'].get('warnings', []))}`)",
        "",
        "## Per-Slide Adaptation Log",
        "",
        "| Slide | Role | Layout Used | Title pt | Body pt | Tables | Figures | Max Distortion % | Footer | Notes |",
        "| :---: | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for sl in a_rep.get("slides", []):
        lines.append(
            f"| {sl.get('slide_index')} | `{sl.get('role')}` | {sl.get('layout_used')} | "
            f"{sl.get('title_pt')} | {sl.get('body_pt') or '-'} | {sl.get('tables_count', 0)} | "
            f"{sl.get('figures_count', 0)} | {sl.get('figure_distortion_pct', 0.0)}% | "
            f"{'OK' if sl.get('footer_normalized') else '-'} | {'Yes' if sl.get('has_speaker_notes') else '-'} |"
        )
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Build Harbor-compliant result.json for Challenge 9.")
    parser.add_argument("--case-json")
    parser.add_argument("--case-id")
    parser.add_argument("--pptx", required=True)
    parser.add_argument("--pdf")
    parser.add_argument("--png-dir")
    parser.add_argument("--template-contract", help="template_contract.json path")
    parser.add_argument("--adapt-report", help="adaptation_report.json path")
    parser.add_argument("--fidelity-audit", help="template_fidelity_audit.json path")
    parser.add_argument("--extra-uncertainty", action="append", default=[])
    parser.add_argument("--extra-json")
    parser.add_argument("--out", required=True)
    args = parser.parse_args()

    case_data = load_optional_json(args.case_json)
    t_con = load_optional_json(args.template_contract)
    a_rep = load_optional_json(args.adapt_report)
    f_aud = load_optional_json(args.fidelity_audit)
    extra = load_optional_json(args.extra_json)

    case_id = args.case_id or case_data.get("case_id") or case_data.get("id") or "unknown_case"
    pptx_ok = Path(args.pptx).exists() and Path(args.pptx).stat().st_size > 0
    pdf_ok = bool(args.pdf and Path(args.pdf).exists() and Path(args.pdf).stat().st_size > 0)
    pngs = [str(p) for p in sorted(Path(args.png_dir).glob("*.png"))] if (args.png_dir and Path(args.png_dir).exists()) else []
    audit_ok = bool(f_aud.get("ok", True)) if f_aud else True

    limitations = [str(x) for x in f_aud.get("render", {}).get("limitations", [])]
    if not pptx_ok:
        limitations.append("Adapted PPTX missing.")
    if not pdf_ok:
        limitations.append("PDF preview missing.")
    if f_aud and not audit_ok:
        limitations.append(f"Template fidelity audit failed: {f_aud.get('issues', [])}")

    status = "completed" if (pptx_ok and pdf_ok and audit_ok) else "partial"

    artifacts = {
        "editable_pptx": str(args.pptx) if pptx_ok else None,
        "pdf_preview": str(args.pdf) if pdf_ok else None,
        "png_previews": pngs,
        "template_contract": str(args.template_contract) if args.template_contract and Path(args.template_contract).exists() else None,
        "adaptation_report": str(args.adapt_report) if args.adapt_report and Path(args.adapt_report).exists() else None,
        "fidelity_audit": str(args.fidelity_audit) if args.fidelity_audit and Path(args.fidelity_audit).exists() else None,
    }

    result: dict[str, Any] = {
        "case_id": case_id,
        "skill": "academic-ppt-template-adapt-skill",
        "status": status,
        "limitations": limitations,
        "artifacts": artifacts,
        "editable_files": [p for p in [artifacts["editable_pptx"]] if p],
        "export_files": [p for p in [artifacts["pdf_preview"]] if p] + pngs,
        "template_adaptation_summary": {
            "template_path": t_con.get("template_path", a_rep.get("template", "")),
            "template_master_inherited": f_aud.get("template_master_inherited", False),
            "slide_count": f_aud.get("slide_count", 0),
            "batch_consistency": f_aud.get("batch_consistency", {}),
            "engine": a_rep.get("engine", ""),
        },
        "sources": [{"kind": "template", "path": a_rep.get("template", "")}, {"kind": "adaptation_report", "path": artifacts["adaptation_report"]}],
        "uncertainty": [{"kind": "note", "note": u} for u in args.extra_uncertainty],
        "change_records": a_rep.get("slides", []),
        "export_checks": {
            "audit_passed": audit_ok,
            "preview_mode": f_aud.get("render", {}).get("preview_mode", "none"),
            "issues": f_aud.get("issues", []),
            "warnings": f_aud.get("warnings", []),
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
        "template_contract": artifacts["template_contract"],
        "adaptation_report": artifacts["adaptation_report"],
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
    report_p = op.parent / "template_adaptation_report.md"
    result["artifacts"]["adaptation_audit_report"] = str(report_p)
    report_p.write_text(_render_adapt_report(result, t_con, f_aud, a_rep), encoding="utf-8")
    op.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"ok": True, "out": str(op), "report": str(report_p), "status": status, "contract_keys_preserved": contract_keys}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
