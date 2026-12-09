#!/usr/bin/env python3
"""Source-preserving SVG DOM patcher for apparatus & technical route diagrams (Challenge 4).

Preserves existing 7-layer structure, <defs>, <metadata>, and untouched units/streams
while applying targeted text, style, attribute, or translation edits and logging
exact before/after diffs to change_records.json.
"""

from __future__ import annotations

import argparse
import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

SVG_NS = "http://www.w3.org/2000/svg"
ET.register_namespace("", SVG_NS)


def find_by_id(root: ET.Element, target_id: str) -> ET.Element | None:
    for el in root.iter():
        if el.attrib.get("id") == target_id:
            return el
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description="Apply source-preserving patch operations to an editable apparatus/route SVG.")
    parser.add_argument("--in-svg", required=True, help="Existing editable SVG path")
    parser.add_argument("--patch", required=True, help="Path to edit_patch.json")
    parser.add_argument("--out-svg", required=True, help="Patched SVG output path")
    parser.add_argument("--out-changes", help="Optional change_records.json path")
    args = parser.parse_args()

    in_svg = Path(args.in_svg)
    patch = json.loads(Path(args.patch).read_text(encoding="utf-8-sig"))
    tree = ET.parse(in_svg)
    root = tree.getroot()

    records: list[dict[str, Any]] = []
    for idx, op_item in enumerate(patch.get("operations", []), start=1):
        op = str(op_item.get("op", "")).strip()
        tid = str(op_item.get("target_id", "")).strip()
        sref = str(op_item.get("source_ref", patch.get("edit_reason", "")))
        rec: dict[str, Any] = {"step": idx, "op": op, "target_id": tid, "source_ref": sref, "applied": False}
        elem = find_by_id(root, tid) if tid else None
        if elem is None:
            rec["error"] = f"target_id not found: {tid}"
            records.append(rec)
            continue
        if op == "update_text":
            old = "".join(elem.itertext())
            for ch in list(elem):
                elem.remove(ch)
            elem.text = str(op_item["new_text"])
            rec.update({"applied": True, "before": old, "after": elem.text})
        elif op == "update_attribute":
            before, after = {}, {}
            for k, v in (op_item.get("attributes") or {}).items():
                before[k] = elem.attrib.get(k)
                elem.attrib[k] = str(v)
                after[k] = str(v)
            rec.update({"applied": True, "before": before, "after": after})
        elif op == "update_style":
            before, after = {}, {}
            for k, v in (op_item.get("styles") or {}).items():
                before[k] = elem.attrib.get(k)
                elem.attrib[k] = str(v)
                after[k] = str(v)
            rec.update({"applied": True, "before": before, "after": after})
        elif op == "move_element":
            dx, dy = float(op_item.get("dx", 0)), float(op_item.get("dy", 0))
            old = elem.attrib.get("transform", "")
            elem.attrib["transform"] = f"{old} translate({dx:.1f},{dy:.1f})".strip()
            rec.update({"applied": True, "before": old, "after": elem.attrib["transform"]})
        else:
            rec["error"] = f"Unsupported op: {op}"
        records.append(rec)

    out_svg = Path(args.out_svg)
    out_svg.parent.mkdir(parents=True, exist_ok=True)
    out_svg.write_text(ET.tostring(root, encoding="unicode") + "\n", encoding="utf-8")

    payload = {
        "ok": all(r.get("applied") for r in records),
        "in_svg": str(in_svg),
        "out_svg": str(out_svg),
        "edit_reason": patch.get("edit_reason", ""),
        "operations_applied": sum(1 for r in records if r.get("applied")),
        "change_records": records,
    }
    if args.out_changes:
        out_c = Path(args.out_changes)
        out_c.parent.mkdir(parents=True, exist_ok=True)
        out_c.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0 if payload["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
