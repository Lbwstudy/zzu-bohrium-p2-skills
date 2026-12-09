#!/usr/bin/env python3
"""Source-preserving SVG style preset switcher & label patcher for scientific data charts.

Stdlib-only CLI tool for scientific-data-chart-skill (Challenge 2).
Allows switching journal palettes/fonts/line-weights (e.g., Nature -> IEEE / Cell /
Science / Academic_CJK) or updating text annotations on an existing SVG WITHOUT
altering bound data coordinates, preserving all data-source-* attributes and
logging exact before/after diffs in change_records.json.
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

SKILL_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_STYLES_PATH = SKILL_ROOT / "references" / "journal_styles.json"


def load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def local_name(el: ET.Element) -> str:
    return el.tag.split("}", 1)[-1] if "}" in el.tag else el.tag


def main() -> int:
    parser = argparse.ArgumentParser(description="Restyle or patch labels in an editable chart SVG while preserving data bindings.")
    parser.add_argument("--in-svg", required=True, help="Existing editable SVG path")
    parser.add_argument("--out-svg", required=True, help="Output modified SVG path")
    parser.add_argument("--preset", help="Target journal preset name from journal_styles.json (Nature, Science, Cell, IEEE, Academic_CJK)")
    parser.add_argument("--styles", default=str(DEFAULT_STYLES_PATH), help="Path to journal_styles.json")
    parser.add_argument("--text-patch", action="append", default=[], help="Target text replacement as 'element_id=New Text' (repeatable)")
    parser.add_argument("--transparent-bg", action="store_true", help="Remove opaque canvas background rect fill for slide embedding")
    parser.add_argument("--out-changes", help="Optional output change_records.json path")
    args = parser.parse_args()

    in_svg = Path(args.in_svg)
    if not in_svg.exists():
        print(json.dumps({"ok": False, "error": f"Input SVG not found: {in_svg}"}), file=sys.stderr)
        return 1

    tree = ET.parse(in_svg)
    root = tree.getroot()
    changes: list[dict[str, Any]] = []

    if args.preset:
        styles_cfg = load_json(Path(args.styles))
        preset = styles_cfg.get("presets", {}).get(args.preset)
        if not preset:
            print(json.dumps({"ok": False, "error": f"Unknown preset: {args.preset}"}), file=sys.stderr)
            return 1
        old_preset = root.attrib.get("data-style-preset", "unknown")
        root.attrib["data-style-preset"] = args.preset

        # Build font stack
        fonts = list(preset.get("fonts", {}).get("cjk", [])) + list(preset.get("fonts", {}).get("latin", []))
        dedup = list(dict.fromkeys(fonts))
        font_family = ", ".join(f"'{f}'" if " " in f else f for f in dedup)

        # Remap series palette deterministically
        palette = list(preset.get("palette", []))
        series_order: list[str] = []
        for el in root.iter():
            s = el.attrib.get("data-series") or el.attrib.get("data-legend-item")
            if s and s not in series_order:
                series_order.append(s)
        series_color = {s: palette[i % len(palette)] for i, s in enumerate(series_order)} if palette else {}

        recolored = 0
        retyped = 0
        for el in root.iter():
            ln = local_name(el)
            if ln == "text" and "font-family" in el.attrib:
                el.attrib["font-family"] = font_family
                retyped += 1
            s = el.attrib.get("data-series") or el.attrib.get("data-legend-item")
            if s and s in series_color:
                new_col = series_color[s]
                if ln in ("rect", "circle", "polygon") and el.attrib.get("fill") not in (None, "none"):
                    el.attrib["fill"] = new_col
                    recolored += 1
                elif ln in ("path", "line") and el.attrib.get("stroke") not in (None, "none"):
                    el.attrib["stroke"] = new_col
                    recolored += 1
        changes.append({
            "op": "switch_journal_preset",
            "before": old_preset,
            "after": args.preset,
            "series_palette_mapped": series_color,
            "elements_recolored": recolored,
            "text_elements_updated": retyped,
            "data_geometry_preserved": True,
        })

    if args.transparent_bg:
        for el in root.iter():
            if el.attrib.get("id") == "canvas-bg":
                old_fill = el.attrib.get("fill")
                el.attrib["fill"] = "none"
                changes.append({"op": "transparent_bg", "target_id": "canvas-bg", "before": old_fill, "after": "none"})
                break

    for item in args.text_patch:
        if "=" not in item:
            continue
        tid, new_txt = item.split("=", 1)
        tid = tid.strip()
        found = None
        for el in root.iter():
            if el.attrib.get("id") == tid:
                found = el
                break
        if found is not None:
            old_txt = "".join(found.itertext())
            for ch in list(found):
                found.remove(ch)
            found.text = new_txt
            changes.append({"op": "update_text", "target_id": tid, "before": old_txt, "after": new_txt})
        else:
            changes.append({"op": "update_text", "target_id": tid, "applied": False, "error": "id not found"})

    out_svg = Path(args.out_svg)
    out_svg.parent.mkdir(parents=True, exist_ok=True)
    out_svg.write_text(ET.tostring(root, encoding="unicode") + "\n", encoding="utf-8")

    payload = {"ok": True, "in_svg": str(in_svg), "out_svg": str(out_svg), "change_records": changes}
    if args.out_changes:
        out_c = Path(args.out_changes)
        out_c.parent.mkdir(parents=True, exist_ok=True)
        out_c.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
