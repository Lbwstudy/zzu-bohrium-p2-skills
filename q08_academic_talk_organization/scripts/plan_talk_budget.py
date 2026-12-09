#!/usr/bin/env python3
"""Deterministic Audience, Duration, Evidence-Strength, Anti-Overclaim, and Q&A Budget Auditor (Challenge 8).

Stdlib-only CLI tool for academic-talk-organization-skill:
- budget: computes exact section time/slide budgets & speaking-note word targets for a given
  audience profile, total duration (minutes), max main slides, and language.
- validate: audits talk_plan.json BEFORE compiling PPTX to verify:
  1. Main deck slide count <= max_main_slides & summed time_sec within ±15% of duration budget
  2. Speaking-note length calibrated to real speaking rate (no 10-minute script crammed into 3 min!)
  3. Every content slide declares ONE clear claim + valid evidence_strength (strong/moderate/exploratory/limited)
  4. Anti-overclaim detection (flags strong words like "proves"/"彻底解决" on exploratory/limited slides!)
  5. Q&A preparation bank covers mechanism, data_statistics, controls_baselines, limitations_scope
     and every referenced backup slide ID exists in backup_slides[].
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

SKILL_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PROFILES = SKILL_ROOT / "references" / "audience_pacing_profiles.json"


def load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def count_speech_units(text: str, lang: str) -> int:
    text = (text or "").strip()
    if not text:
        return 0
    if lang == "zh":
        cjk = sum(1 for c in text if 0x4E00 <= ord(c) <= 0x9FFF)
        en_words = len(re.findall(r"[A-Za-z0-9]+", text))
        return cjk + en_words
    return len(re.findall(r"[A-Za-z0-9\-]+", text)) + sum(1 for c in text if 0x4E00 <= ord(c) <= 0x9FFF)


def compute_budget(profiles: dict[str, Any], audience: str, duration_min: float, max_main_slides: int, lang: str) -> dict[str, Any]:
    aud = profiles.get("audiences", {}).get(audience) or profiles["audiences"]["conference_peers"]
    rate = profiles.get("speaking_rates", {}).get(lang) or profiles["speaking_rates"]["en"]
    total_sec = int(round(duration_min * 60))
    usable_slides = max(3, max_main_slides - 1)  # minus title slide
    sec_alloc = {}
    for sec, ratio in aud["section_time_ratio"].items():
        sec_alloc[sec] = {
            "target_seconds": int(round(total_sec * ratio)),
            "suggested_slides": max(1, int(round(usable_slides * ratio))),
        }
    return {
        "ok": True,
        "audience": audience,
        "audience_label": aud["label_en"],
        "jargon_policy": aud["jargon_policy"],
        "duration_minutes": duration_min,
        "total_seconds": total_sec,
        "max_main_slides": max_main_slides,
        "language": lang,
        "speech_unit": "chars+terms" if lang == "zh" else "words",
        "target_total_notes_units": int(round(duration_min * rate["chars_per_min_target" if lang == "zh" else "words_per_min_target"])),
        "section_allocations": sec_alloc,
    }


def validate_talk_plan(plan: dict[str, Any], profiles: dict[str, Any]) -> dict[str, Any]:
    issues: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []

    audience = str(plan.get("audience_type", "conference_peers"))
    lang = str(plan.get("language", "en")).lower()
    if lang not in ("zh", "en"):
        lang = "zh" if any(0x4E00 <= ord(c) <= 0x9FFF for c in str(plan.get("title", ""))) else "en"
    duration_min = float(plan.get("duration_minutes", 10.0))
    max_main = int(plan.get("max_main_slides", 12))

    main_slides = list(plan.get("main_slides", []))
    backup_slides = list(plan.get("backup_slides", []))
    qa_bank = list(plan.get("qa_bank", []))

    if not plan.get("report_goal"):
        issues.append({"code": "MISSING_REPORT_GOAL", "message": "talk_plan.json must specify a checkable report_goal."})
    if len(main_slides) > max_main:
        issues.append({"code": "MAIN_SLIDE_BUDGET_EXCEEDED", "actual": len(main_slides), "max_main_slides": max_main})

    strength_defs = profiles.get("evidence_strength_levels", {})
    valid_strengths = set(strength_defs.keys())
    rate_cfg = profiles["speaking_rates"][lang]
    rpm_min = rate_cfg["chars_per_min_min" if lang == "zh" else "words_per_min_min"]
    rpm_max = rate_cfg["chars_per_min_max" if lang == "zh" else "words_per_min_max"]

    total_sec = 0.0
    total_speech_units = 0
    for idx, sl in enumerate(main_slides, start=1):
        role = str(sl.get("role", "content")).lower()
        t_sec = float(sl.get("time_sec", 45))
        total_sec += t_sec
        notes = str(sl.get("speaker_notes", ""))
        units = count_speech_units(notes, lang)
        total_speech_units += units

        if role != "title":
            if not str(sl.get("claim", "")).strip():
                issues.append({"code": "MISSING_SLIDE_CLAIM", "slide": idx})
            ev_str = str(sl.get("evidence_strength", "")).lower()
            if ev_str not in valid_strengths:
                issues.append({"code": "INVALID_EVIDENCE_STRENGTH", "slide": idx, "value": ev_str, "allowed": sorted(valid_strengths)})
            else:
                over_pats = strength_defs[ev_str].get("overclaim_patterns", [])
                slide_blob = f"{sl.get('title', '')} {sl.get('claim', '')} {' '.join(sl.get('bullets', []))}".lower()
                hit = [p for p in over_pats if p.lower() in slide_blob]
                if hit:
                    issues.append({"code": "OVERCLAIM_VS_EVIDENCE_STRENGTH", "slide": idx, "evidence_strength": ev_str, "matched_phrases": hit})
            if not sl.get("source_refs"):
                warnings.append({"code": "SLIDE_MISSING_SOURCE_REF", "slide": idx})
            bullets = list(sl.get("bullets", []))
            if len(bullets) > 5:
                warnings.append({"code": "SLIDE_TOO_MANY_BULLETS", "slide": idx, "bullet_count": len(bullets), "recommended_max": 5})
            vis_units = count_speech_units(f"{sl.get('claim', '')} {' '.join(bullets)}", lang)
            vis_cap = 110 if lang == "zh" else 75
            if vis_units > vis_cap:
                warnings.append({"code": "SLIDE_WALL_OF_TEXT_RISK", "slide": idx, "visible_units": vis_units, "recommended_max": vis_cap})

    budget_sec = duration_min * 60.0
    if total_sec > budget_sec * 1.15:
        issues.append({"code": "DURATION_BUDGET_OVERRUN", "planned_sec": total_sec, "budget_sec": budget_sec})
    elif total_sec < budget_sec * 0.65:
        warnings.append({"code": "DURATION_UNDERUTILIZED", "planned_sec": total_sec, "budget_sec": budget_sec})

    est_spoken_min = total_speech_units / max(1.0, (rpm_min + rpm_max) / 2.0)
    if est_spoken_min > duration_min * 1.30:
        warnings.append({"code": "SPEAKER_NOTES_TOO_LONG_FOR_DURATION", "est_minutes": round(est_spoken_min, 2), "budget_minutes": duration_min})

    # Q&A coverage & backup slide cross-reference check
    backup_ids = {str(b.get("id", "")) for b in backup_slides if b.get("id")}
    req_cats = set(profiles.get("qa_required_categories", []))
    covered_cats = set()
    for qi, qa in enumerate(qa_bank, start=1):
        cat = str(qa.get("category", "")).lower()
        if cat:
            covered_cats.add(cat)
        bref = str(qa.get("backup_slide_id", "")).strip()
        if bref and bref not in backup_ids:
            issues.append({"code": "BROKEN_QA_BACKUP_REF", "qa_index": qi, "backup_slide_id": bref})
        if not qa.get("source_ref"):
            warnings.append({"code": "QA_MISSING_SOURCE_REF", "qa_index": qi})

    missing_qa_cats = sorted(req_cats - covered_cats)
    if missing_qa_cats:
        warnings.append({"code": "INCOMPLETE_QA_CATEGORY_COVERAGE", "missing_categories": missing_qa_cats})

    return {
        "ok": len(issues) == 0,
        "audience_type": audience,
        "language": lang,
        "main_slide_count": len(main_slides),
        "max_main_slides": max_main,
        "backup_slide_count": len(backup_slides),
        "planned_seconds": total_sec,
        "budget_seconds": budget_sec,
        "estimated_spoken_minutes": round(est_spoken_min, 2),
        "qa_count": len(qa_bank),
        "qa_categories_covered": sorted(covered_cats),
        "issues": issues,
        "warnings": warnings,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Compute audience/time pacing budgets or validate talk_plan.json.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_b = sub.add_parser("budget", help="Calculate section time/slide/word budgets for audience & duration")
    p_b.add_argument("--audience", default="conference_peers")
    p_b.add_argument("--duration-min", type=float, required=True)
    p_b.add_argument("--max-slides", type=int, required=True)
    p_b.add_argument("--lang", choices=["zh", "en"], default="en")
    p_b.add_argument("--profiles", default=str(DEFAULT_PROFILES))
    p_b.add_argument("--out")

    p_v = sub.add_parser("validate", help="Validate talk_plan.json pacing, evidence strength, anti-overclaim & Q&A")
    p_v.add_argument("--plan", required=True)
    p_v.add_argument("--profiles", default=str(DEFAULT_PROFILES))
    p_v.add_argument("--out")

    args = parser.parse_args()
    profiles = load_json(Path(args.profiles))
    res = compute_budget(profiles, args.audience, args.duration_min, args.max_slides, args.lang) if args.cmd == "budget" else validate_talk_plan(load_json(Path(args.plan)), profiles)

    if args.out:
        op = Path(args.out)
        op.parent.mkdir(parents=True, exist_ok=True)
        op.write_text(json.dumps(res, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res.get("ok") else 2


if __name__ == "__main__":
    raise SystemExit(main())
