#!/usr/bin/env python3
"""Assemble Harbor-compliant /app/output/result.json for academic-talk-organization-skill (Challenge 8)."""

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


def _render_talk_report(result: dict[str, Any], ev_qa: dict[str, Any], p_aud: dict[str, Any]) -> str:
    s = result["talk_organization_summary"]
    lines = [
        f"# Academic Talk Organization & Q&A Playbook (`{result['case_id']}`)",
        "",
        f"- **Status**: `{result['status']}` | **Audience**: `{s.get('audience_type')}` | **Duration**: `{s.get('duration_minutes')} min`",
        f"- **Main / Backup Slides**: `{s.get('main_slides')}` / `{s.get('backup_slides')}` | **Q&A Items**: `{s.get('qa_items')}` (`{', '.join(s.get('qa_categories_covered', []))}`)",
        f"- **Report Goal**: {s.get('report_goal')}",
        f"- **Checks**: Plan Passed=`{result['export_checks'].get('plan_passed')}`, Deck Passed=`{result['export_checks'].get('deck_passed')}`, Preview=`{result['export_checks'].get('preview_mode')}`",
    ]
    if ev_qa.get("slides"):
        lines.extend(["", "## Slide Claim & Evidence-Strength Matrix", "| Slide | Track | Title | Evidence Strength |", "| :--- | :--- | :--- | :--- |"])
        for sl in ev_qa["slides"][:25]:
            lines.append(f"| {sl.get('slide_index')} | {sl.get('track', 'main')} | {str(sl.get('title', ''))[:50]} | `{sl.get('evidence_strength', '—')}` |")
    if ev_qa.get("qa_bank"):
        lines.extend(["", "## Q&A Defense Bank", "| # | Category | Anticipated Question | Backup Slide |", "| :--- | :--- | :--- | :--- |"])
        for i, q in enumerate(ev_qa["qa_bank"][:12], start=1):
            lines.append(f"| {i} | `{q.get('category', '')}` | {str(q.get('question', ''))[:75]} | `{q.get('backup_slide_id', '—')}` |")
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Build Harbor-compliant result.json for Challenge 8.")
    parser.add_argument("--case-json")
    parser.add_argument("--case-id")
    parser.add_argument("--pptx", required=True)
    parser.add_argument("--pdf")
    parser.add_argument("--png-dir")
    parser.add_argument("--ev-qa-map", help="evidence_and_qa_map.json path")
    parser.add_argument("--plan-audit", help="plan_validation.json path")
    parser.add_argument("--deck-audit", help="deck_audit.json path")
    parser.add_argument("--extra-uncertainty", action="append", default=[])
    parser.add_argument("--extra-json")
    parser.add_argument("--out", required=True)
    args = parser.parse_args()

    case_data = load_optional_json(args.case_json)
    ev_qa = load_optional_json(args.ev_qa_map)
    p_aud = load_optional_json(args.plan_audit)
    d_aud = load_optional_json(args.deck_audit)
    extra = load_optional_json(args.extra_json)

    case_id = args.case_id or case_data.get("case_id") or case_data.get("id") or "unknown_case"
    pptx_ok = Path(args.pptx).exists() and Path(args.pptx).stat().st_size > 0
    pdf_ok = bool(args.pdf and Path(args.pdf).exists() and Path(args.pdf).stat().st_size > 0)
    pngs = [str(p) for p in sorted(Path(args.png_dir).glob("*.png"))] if (args.png_dir and Path(args.png_dir).exists()) else []
    ok_all = bool(p_aud.get("ok", True) and d_aud.get("ok", True))

    limitations = [str(x) for x in d_aud.get("render", {}).get("limitations", [])]
    if not pptx_ok:
        limitations.append("Editable PPTX missing.")
    if not pdf_ok:
        limitations.append("PDF preview missing.")
    if not ok_all:
        limitations.append("Plan or deck audit flagged issues.")

    status = "completed" if (pptx_ok and pdf_ok and ok_all) else "partial"

    sources = []
    for sl in ev_qa.get("slides", []):
        for ref in sl.get("source_refs", []):
            sources.append({"slide": sl["slide_index"], "track": sl["track"], "ref": ref})

    uncertainty = [{"kind": "note", "note": u} for u in args.extra_uncertainty]
    for sl in ev_qa.get("slides", []):
        if sl.get("evidence_strength") in ("exploratory", "limited"):
            uncertainty.append({"kind": "evidence_boundary", "slide": sl["slide_index"], "strength": sl["evidence_strength"], "claim": sl["claim"]})

    artifacts = {
        "editable_pptx": str(args.pptx) if pptx_ok else None,
        "pdf_preview": str(args.pdf) if pdf_ok else None,
        "png_previews": pngs,
        "evidence_and_qa_map": str(args.ev_qa_map) if args.ev_qa_map and Path(args.ev_qa_map).exists() else None,
        "plan_validation": str(args.plan_audit) if args.plan_audit and Path(args.plan_audit).exists() else None,
        "deck_audit": str(args.deck_audit) if args.deck_audit and Path(args.deck_audit).exists() else None,
    }

    result: dict[str, Any] = {
        "case_id": case_id,
        "skill": "academic-talk-organization-skill",
        "status": status,
        "limitations": limitations,
        "artifacts": artifacts,
        "editable_files": [p for p in [artifacts["editable_pptx"]] if p],
        "export_files": [p for p in [artifacts["pdf_preview"]] if p] + pngs,
        "talk_organization_summary": {
            "report_goal": ev_qa.get("report_goal", ""),
            "audience_type": ev_qa.get("audience_type", ""),
            "duration_minutes": ev_qa.get("duration_minutes", 0),
            "main_slides": ev_qa.get("main_slide_count", 0),
            "backup_slides": ev_qa.get("backup_slide_count", 0),
            "qa_items": len(ev_qa.get("qa_bank", [])),
            "qa_categories_covered": p_aud.get("qa_categories_covered", []),
        },
        "sources": sources,
        "uncertainty": uncertainty,
        "change_records": [{"op": "organize_and_compile_talk", "engine": ev_qa.get("engine")}],
        "export_checks": {
            "plan_passed": p_aud.get("ok", True),
            "deck_passed": d_aud.get("ok", True),
            "preview_mode": d_aud.get("render", {}).get("preview_mode", "none"),
            "issues": p_aud.get("issues", []) + d_aud.get("issues", []),
            "warnings": p_aud.get("warnings", []) + d_aud.get("warnings", []),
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
        "evidence_map": artifacts["evidence_and_qa_map"],
        "qa_prep": ev_qa.get("qa_bank", []),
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

    op = Path(args.out)
    op.parent.mkdir(parents=True, exist_ok=True)
    report_p = op.parent / "talk_organization_report.md"
    result["artifacts"]["organization_report"] = str(report_p)
    report_p.write_text(_render_talk_report(result, ev_qa, p_aud), encoding="utf-8")
    op.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"ok": True, "out": str(op), "report": str(report_p), "status": status, "contract_keys_preserved": contract_keys}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
