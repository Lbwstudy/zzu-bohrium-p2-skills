#!/usr/bin/env python3
"""Deterministic topology, step-order, port, and material-balance auditor for Q4 IR.

Stdlib-only CLI tool for apparatus-tech-route-skill (Challenge 4).
Audits route_ir.json BEFORE rendering so structural errors (reversed streams,
dead-end material pipes, missing tags on duplicate apparatus units, broken step
numbering, invalid ports, broken zoom_target, or missing source citations) are
caught immediately. Accepts canonical keys and documented schema aliases.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

SKILL_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SYMBOLS_PATH = SKILL_ROOT / "references" / "apparatus_symbols.json"


def load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def normalize_ir(raw: dict[str, Any]) -> dict[str, Any]:
    """Normalize schema aliases without mutating the caller's original dict."""
    ir = dict(raw)
    raw_units = raw.get("units") if raw.get("units") is not None else raw.get("nodes", [])
    raw_streams = raw.get("streams") if raw.get("streams") is not None else raw.get("edges", [])
    raw_phases = raw.get("phases") if raw.get("phases") is not None else raw.get("stages", [])

    units: list[dict[str, Any]] = []
    for u in list(raw_units or []):
        nu = dict(u)
        if nu.get("step_number") is None and nu.get("step_no") is not None:
            nu["step_number"] = nu["step_no"]
        if not nu.get("phase_id") and nu.get("stage_id"):
            nu["phase_id"] = nu["stage_id"]
        units.append(nu)

    streams: list[dict[str, Any]] = []
    for s in list(raw_streams or []):
        ns = dict(s)
        if not ns.get("from") and ns.get("source"):
            ns["from"] = ns["source"]
        if not ns.get("to") and ns.get("target"):
            ns["to"] = ns["target"]
        if not ns.get("label") and ns.get("branch_label"):
            ns["label"] = ns["branch_label"]
        st = str(ns.get("stream_type", "material")).lower()
        if ns.get("is_recycle") and st not in ("recycle", "information", "uncertain"):
            ns["stream_type"] = "recycle"
        streams.append(ns)

    phases = [dict(p) for p in list(raw_phases or [])]
    ir["units"] = units
    ir["streams"] = streams
    ir["phases"] = phases
    return ir


def audit_ir(raw_ir: dict[str, Any], symbols: dict[str, Any]) -> dict[str, Any]:
    ir = normalize_ir(raw_ir)
    issues: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    uncertainty: list[dict[str, Any]] = []

    unit_defs = symbols.get("unit_types", {})
    stream_defs = symbols.get("stream_types", {})

    units = list(ir.get("units", []))
    streams = list(ir.get("streams", []))
    phases = list(ir.get("phases", []))
    mode = str(ir.get("mode", "apparatus")).lower()

    unit_by_id: dict[str, dict[str, Any]] = {}
    type_counts: Counter[str] = Counter()
    tags_seen: dict[str, str] = {}
    step_numbers: list[tuple[int, str]] = []

    for u in units:
        uid = str(u.get("id", "")).strip()
        if not uid:
            issues.append({"code": "MISSING_UNIT_ID", "unit": u})
            continue
        if uid in unit_by_id:
            issues.append({"code": "DUPLICATE_UNIT_ID", "id": uid})
        unit_by_id[uid] = u
        utype = str(u.get("type", "step_box")).lower()
        type_counts[utype] += 1
        if utype not in unit_defs:
            warnings.append({"code": "UNKNOWN_UNIT_TYPE", "id": uid, "type": utype})

        tag = str(u.get("tag", "")).strip()
        if tag:
            if tag in tags_seen:
                issues.append({"code": "DUPLICATE_UNIT_TAG", "tag": tag, "units": [tags_seen[tag], uid]})
            tags_seen[tag] = uid

        if u.get("step_number") is not None:
            try:
                step_numbers.append((int(u["step_number"]), uid))
            except (TypeError, ValueError):
                issues.append({"code": "INVALID_STEP_NUMBER", "id": uid, "value": u.get("step_number")})

        if not u.get("source_ref") and not u.get("source_refs"):
            warnings.append({"code": "UNTRACED_UNIT", "id": uid, "label": u.get("label", "")})
        if u.get("uncertainty_note"):
            uncertainty.append({"kind": "unit", "id": uid, "note": u["uncertainty_note"], "source_ref": u.get("source_ref", "")})

    # 0. Zoom target validation for inset_zoom units
    for uid, u in unit_by_id.items():
        if str(u.get("type", "")).lower() == "inset_zoom" and u.get("zoom_target"):
            zt = str(u["zoom_target"]).strip()
            if zt not in unit_by_id:
                issues.append({"code": "BROKEN_ZOOM_TARGET", "unit_id": uid, "zoom_target": zt})

    # 1. Homogeneous units disambiguation check (e.g., 2+ pumps or valves must have distinct tags)
    apparatus_types_requiring_tags = {k for k, v in unit_defs.items() if v.get("category") == "apparatus"}
    for utype, cnt in type_counts.items():
        if cnt >= 2 and utype in apparatus_types_requiring_tags:
            missing_tag_ids = [u["id"] for u in units if str(u.get("type", "")).lower() == utype and not str(u.get("tag", "")).strip()]
            if missing_tag_ids:
                issues.append({
                    "code": "HOMOGENEOUS_UNIT_MISSING_TAG",
                    "unit_type": utype,
                    "count": cnt,
                    "missing_tag_ids": missing_tag_ids,
                })

    # 2. Step sequence continuity check
    if step_numbers:
        nums = sorted(n for n, _ in step_numbers)
        dups = [n for n, c in Counter(nums).items() if c > 1]
        if dups:
            warnings.append({"code": "DUPLICATE_STEP_NUMBERS", "step_numbers": dups})
        expected = list(range(min(nums), max(nums) + 1))
        gaps = sorted(set(expected) - set(nums))
        if gaps:
            issues.append({"code": "STEP_NUMBER_GAP", "missing_steps": gaps})

    # 3. Stream endpoints, ports, conservation & step direction checks
    conserved_in: dict[str, list[str]] = defaultdict(list)
    conserved_out: dict[str, list[str]] = defaultdict(list)
    outgoing_by_unit: dict[str, list[dict[str, Any]]] = defaultdict(list)
    any_in: dict[str, int] = defaultdict(int)
    any_out: dict[str, int] = defaultdict(int)
    step_of = {uid: sn for sn, uid in step_numbers}
    cross_phase_links = 0

    for s in streams:
        sid = str(s.get("id", "")).strip() or f"{s.get('from')}->{s.get('to')}"
        src, dst = str(s.get("from", "")).strip(), str(s.get("to", "")).strip()
        stype = str(s.get("stream_type", "material")).lower()

        if src not in unit_by_id:
            issues.append({"code": "BROKEN_STREAM_SOURCE", "stream_id": sid, "from": src})
            continue
        if dst not in unit_by_id:
            issues.append({"code": "BROKEN_STREAM_TARGET", "stream_id": sid, "to": dst})
            continue
        if src == dst:
            issues.append({"code": "SELF_LOOP_STREAM", "stream_id": sid, "unit": src})

        if stype not in stream_defs:
            warnings.append({"code": "UNKNOWN_STREAM_TYPE", "stream_id": sid, "stream_type": stype})

        # Port validation
        src_type = str(unit_by_id[src].get("type", "step_box")).lower()
        dst_type = str(unit_by_id[dst].get("type", "step_box")).lower()
        fp = s.get("from_port")
        tp = s.get("to_port")
        if fp and src_type in unit_defs and fp not in unit_defs[src_type].get("ports", {}):
            warnings.append({"code": "UNKNOWN_SOURCE_PORT", "stream_id": sid, "unit": src, "port": fp})
        if tp and dst_type in unit_defs and tp not in unit_defs[dst_type].get("ports", {}):
            warnings.append({"code": "UNKNOWN_TARGET_PORT", "stream_id": sid, "unit": dst, "port": tp})

        any_out[src] += 1
        any_in[dst] += 1
        outgoing_by_unit[src].append(s)
        if unit_by_id[src].get("phase_id") and unit_by_id[dst].get("phase_id") and unit_by_id[src].get("phase_id") != unit_by_id[dst].get("phase_id"):
            cross_phase_links += 1

        if stream_defs.get(stype, {}).get("is_material_conserved", False):
            conserved_out[src].append(sid)
            conserved_in[dst].append(sid)

        # Forward step order validation (non-recycle/feedback should not point backward)
        if src in step_of and dst in step_of and step_of[src] > step_of[dst]:
            if stype not in ("recycle", "information", "uncertain"):
                issues.append({
                    "code": "REVERSED_STEP_FLOW",
                    "stream_id": sid,
                    "from": f"{src} (Step {step_of[src]})",
                    "to": f"{dst} (Step {step_of[dst]})",
                    "stream_type": stype,
                })

        if stype == "uncertain" or s.get("uncertainty_note"):
            if stype == "uncertain" and not s.get("uncertainty_note") and "?" not in str(s.get("label", "")):
                warnings.append({"code": "UNCERTAIN_MISSING_NOTE", "stream_id": sid})
            uncertainty.append({
                "kind": "stream",
                "id": sid,
                "from": src,
                "to": dst,
                "note": s.get("uncertainty_note") or s.get("label") or "Unstated connection in source",
                "source_ref": s.get("source_ref", ""),
            })
        elif not s.get("source_ref") and not s.get("source_refs"):
            warnings.append({"code": "UNTRACED_STREAM", "stream_id": sid})

    # 3b. Decision gate branch check
    for uid, u in unit_by_id.items():
        if str(u.get("type", "")).lower() == "decision":
            outs = outgoing_by_unit.get(uid, [])
            if len(outs) < 2 or any(not str(o.get("label", "")).strip() for o in outs):
                warnings.append({
                    "code": "DECISION_MISSING_BRANCH",
                    "unit_id": uid,
                    "outgoing_count": len(outs),
                })

    # 4. Material balance check for apparatus units
    if mode in ("apparatus", "hybrid"):
        for uid, u in unit_by_id.items():
            utype = str(u.get("type", "")).lower()
            role = str(u.get("role", "")).lower()
            if unit_defs.get(utype, {}).get("requires_material_balance", False):
                has_in = bool(conserved_in.get(uid))
                has_out = bool(conserved_out.get(uid))
                is_reservoir = utype == "tank" or role in ("source", "sink", "reservoir", "feed", "collector")
                if not has_in and not has_out:
                    issues.append({"code": "DISCONNECTED_APPARATUS_UNIT", "id": uid, "type": utype})
                elif is_reservoir:
                    continue
                elif not has_in:
                    issues.append({"code": "MISSING_MATERIAL_INLET", "id": uid, "type": utype, "outlets": conserved_out[uid]})
                elif not has_out:
                    issues.append({"code": "DEAD_END_MATERIAL_UNIT", "id": uid, "type": utype, "inlets": conserved_in[uid]})

    # 5. Isolated units check (except inset_zoom)
    for uid, u in unit_by_id.items():
        if str(u.get("type", "")).lower() == "inset_zoom":
            continue
        if any_in[uid] == 0 and any_out[uid] == 0 and len(units) > 1:
            warnings.append({"code": "ISOLATED_UNIT", "id": uid})

    # 6. Phase reference & cross-phase connectivity check for technical_route mode
    phase_ids = {p["id"] for p in phases if "id" in p}
    for u in units:
        pid = u.get("phase_id")
        if pid and phase_ids and pid not in phase_ids:
            issues.append({"code": "UNKNOWN_PHASE_ID", "unit_id": u["id"], "phase_id": pid})
    if len(phases) >= 2 and cross_phase_links == 0:
        warnings.append({"code": "ROADMAP_NO_CROSS_PHASE_LINK", "phases": len(phases)})

    for note in ir.get("uncertainty", []):
        uncertainty.append({"kind": "case_note", "note": note} if isinstance(note, str) else note)

    return {
        "ok": len(issues) == 0,
        "mode": mode,
        "summary": {
            "units": len(unit_by_id),
            "streams": len(streams),
            "phases": len(phases),
            "step_count": len(step_numbers),
            "uncertainty_count": len(uncertainty),
        },
        "issues": issues,
        "warnings": warnings,
        "uncertainty": uncertainty,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Audit apparatus/process/technical-route IR topology before rendering.")
    parser.add_argument("--ir", required=True, help="Path to route_ir.json")
    parser.add_argument("--symbols", default=str(DEFAULT_SYMBOLS_PATH), help="Path to apparatus_symbols.json")
    parser.add_argument("--out", help="Optional output topology_audit.json path")
    args = parser.parse_args()

    ir = load_json(Path(args.ir))
    symbols = load_json(Path(args.symbols))
    report = audit_ir(ir, symbols)

    if args.out:
        out_p = Path(args.out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
