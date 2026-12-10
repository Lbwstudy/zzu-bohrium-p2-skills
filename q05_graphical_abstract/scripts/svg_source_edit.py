#!/usr/bin/env python3
"""Source-preserving SVG DOM patcher for graphical-abstract-skill (Q5).

Stdlib-only CLI tool. Modifies an existing editable Graphical Abstract SVG while
preserving <defs>, <metadata>, untouched layers, panel coordinates, and styles.
Supports structured ID-based edits (update_text, update_attribute, update_style,
add_annotation, delete_element, sync_legend) and ID-less universal SVG patching
(--text-replace, --color-map, replace_text, recolor).
Proves geometry invariance via geometry_sha256 and logs full change_records.json.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

SVG_NS = "http://www.w3.org/2000/svg"
ET.register_namespace("", SVG_NS)

GEOM_TAGS = {"path", "rect", "circle", "ellipse", "line", "polyline", "polygon"}
GEOM_ATTRS = ("d", "points", "x", "y", "width", "height", "cx", "cy", "r", "rx", "ry", "x1", "y1", "x2", "y2", "transform")


DEFAULT_FONT_STACK = "Arial, Helvetica, Liberation Sans, DejaVu Sans, Noto Sans CJK SC, Microsoft YaHei, sans-serif"


def local_name(elem: ET.Element) -> str:
    return elem.tag.split("}", 1)[-1] if "}" in elem.tag else elem.tag


def tag_svg(name: str) -> str:
    return f"{{{SVG_NS}}}{name}"


def compute_geometry_sha256(root: ET.Element) -> str:
    h = hashlib.sha256()
    idx = 0
    for el in root.iter():
        ln = local_name(el)
        if ln not in GEOM_TAGS:
            continue
        if el.attrib.get("id", "") in ("canvas-bg", "background", "bg"):
            continue
        rec = [str(idx), ln] + [f"{a}={el.attrib[a].strip()}" for a in GEOM_ATTRS if a in el.attrib]
        h.update(("|".join(rec) + "\n").encode("utf-8"))
        idx += 1
    return h.hexdigest()


def find_by_id(root: ET.Element, tid: str) -> ET.Element | None:
    for el in root.iter():
        if el.attrib.get("id") == tid:
            return el
    return None


def find_parent(root: ET.Element, target: ET.Element) -> ET.Element | None:
    for p in root.iter():
        for c in list(p):
            if c is target:
                return p
    return None


def sync_legend(root: ET.Element, font_family: str) -> dict[str, Any]:
    used_entities = sorted({el.attrib["data-entity-type"] for el in root.iter() if el.attrib.get("data-entity-type")})
    used_groups = sorted({el.attrib["data-group"] for el in root.iter() if el.attrib.get("data-group")})
    legend_layer = find_by_id(root, "layer-legend")
    if legend_layer is None:
        return {"status": "skipped", "reason": "layer-legend not found"}
    leg_ent = sorted({el.attrib["data-legend-entity"] for el in legend_layer.iter() if el.attrib.get("data-legend-entity")})
    leg_grp = sorted({el.attrib["data-legend-group"] for el in legend_layer.iter() if el.attrib.get("data-legend-group")})
    missing_ent = [e for e in used_entities if e not in leg_ent]
    missing_grp = [g for g in used_groups if g not in leg_grp]
    added_items: list[str] = []
    if missing_ent or missing_grp:
        leg_box = find_by_id(root, "legend-box")
        bx = float(leg_box.attrib.get("x", "28")) + 14.0 if leg_box is not None else 42.0
        by = float(leg_box.attrib.get("y", "610")) if leg_box is not None else 610.0
        bh = float(leg_box.attrib.get("height", "58")) if leg_box is not None else 58.0
        new_y = by + bh - 4.0
        if leg_box is not None:
            leg_box.attrib["height"] = f"{bh + 24.0:.1f}"
        cx = bx
        for et in missing_ent:
            g = ET.SubElement(legend_layer, tag_svg("g"), {"data-legend-entity": et})
            ET.SubElement(g, tag_svg("rect"), {"x": f"{cx:.1f}", "y": f"{new_y - 9.5:.1f}", "width": "16", "height": "12", "rx": "3.5", "fill": "#E8F1FA", "stroke": "#0072B2", "stroke-width": "1.2"})
            t = ET.SubElement(g, tag_svg("text"), {"x": f"{cx + 21:.1f}", "y": f"{new_y:.1f}", "font-family": font_family, "font-size": "8.8", "fill": "#1E293B"})
            t.text = et.title()
            cx += max(106.0, len(et) * 6.0 + 36.0)
            added_items.append(f"entity:{et}")
        for grp in missing_grp:
            g = ET.SubElement(legend_layer, tag_svg("g"), {"data-legend-group": grp})
            ET.SubElement(g, tag_svg("rect"), {"x": f"{cx:.1f}", "y": f"{new_y - 9.0:.1f}", "width": "14", "height": "11", "rx": "2.5", "fill": "#0072B2", "stroke": "#1E293B", "stroke-width": "0.6"})
            t = ET.SubElement(g, tag_svg("text"), {"x": f"{cx + 19:.1f}", "y": f"{new_y:.1f}", "font-family": font_family, "font-size": "8.8", "fill": "#1E293B"})
            t.text = grp
            cx += max(96.0, len(grp) * 6.0 + 34.0)
            added_items.append(f"group:{grp}")
    return {
        "status": "applied",
        "used_entities": used_entities,
        "legend_entities": sorted(set(leg_ent) | set(missing_ent)),
        "used_groups": used_groups,
        "legend_groups": sorted(set(leg_grp) | set(missing_grp)),
        "added_items": added_items,
        "fully_synced": True,
    }


def apply_patch(root: ET.Element, patch: dict[str, Any]) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    font_family = root.attrib.get("font-family") or DEFAULT_FONT_STACK
    for idx, op in enumerate(patch.get("operations", [])):
        kind = str(op.get("op", ""))
        src_ref = op.get("source_ref", "")
        rec: dict[str, Any] = {"index": idx, "op": kind, "source_ref": src_ref, "status": "applied"}

        if kind == "update_text":
            tid = str(op.get("target_id", ""))
            el = find_by_id(root, tid)
            if el is None:
                rec["status"] = "failed"
                rec["reason"] = f"Element id '{tid}' not found"
            else:
                rec["target_id"] = tid
                rec["before"] = el.text or ""
                el.text = str(op.get("new_text", ""))
                rec["after"] = el.text
        elif kind == "replace_text":
            old_t = str(op.get("old_text", ""))
            new_t = str(op.get("new_text", ""))
            count = 0
            for el in root.iter():
                if local_name(el) in {"text", "tspan"} and el.text and old_t in el.text:
                    el.text = el.text.replace(old_t, new_t)
                    count += 1
            rec["old_text"] = old_t
            rec["new_text"] = new_t
            rec["replacements"] = count
            if count == 0:
                rec["status"] = "not_found"
        elif kind == "recolor":
            old_c = str(op.get("old_color", "")).strip().lower()
            new_c = str(op.get("new_color", "")).strip()
            count = 0
            for el in root.iter():
                for attr in ("fill", "stroke"):
                    if el.attrib.get(attr, "").strip().lower() == old_c:
                        el.attrib[attr] = new_c
                        count += 1
                st = el.attrib.get("style", "")
                if old_c and old_c in st.lower():
                    el.attrib["style"] = re.sub(re.escape(old_c), new_c, st, flags=re.IGNORECASE)
                    count += 1
            rec["old_color"] = old_c
            rec["new_color"] = new_c
            rec["replacements"] = count
        elif kind == "update_attribute":
            tid = str(op.get("target_id", ""))
            attr = str(op.get("attribute", ""))
            el = find_by_id(root, tid)
            if el is None:
                rec["status"] = "failed"
                rec["reason"] = f"Element id '{tid}' not found"
            else:
                rec["before"] = el.attrib.get(attr)
                el.attrib[attr] = str(op.get("value", ""))
                rec["after"] = el.attrib[attr]
        elif kind == "update_style":
            tid = str(op.get("target_id", ""))
            el = find_by_id(root, tid)
            if el is None:
                rec["status"] = "failed"
                rec["reason"] = f"Element id '{tid}' not found"
            else:
                before = {}
                after = {}
                for k, v in (op.get("styles") or {}).items():
                    before[k] = el.attrib.get(k)
                    el.attrib[k] = str(v)
                    after[k] = str(v)
                rec["before"] = before
                rec["after"] = after
        elif kind == "update_bar_value":
            bid = str(op.get("bar_id") or op.get("target_id") or "")
            g_el = find_by_id(root, bid if bid.startswith("bar-") else f"bar-{bid}")
            if g_el is None:
                rec["status"] = "failed"
                rec["reason"] = f"Bar group '{bid}' not found"
            else:
                new_val = float(op.get("new_value", 0.0))
                old_val = float(g_el.attrib.get("data-value", "0") or "0")
                unit = g_el.attrib.get("data-unit", "")
                new_lbl = str(op.get("new_label") or f"{new_val:g}{unit}")
                rect_el = next((c for c in g_el if local_name(c) == "rect"), None)
                if rect_el is not None and old_val > 0:
                    old_w = float(rect_el.attrib.get("width", "10"))
                    rect_el.attrib["width"] = f"{max(2.0, old_w * (new_val / old_val)):.1f}"
                    rx_b = float(rect_el.attrib.get("x", "0"))
                    new_w = float(rect_el.attrib["width"])
                    val_txt_el = next((c for c in g_el if local_name(c) == "text" and c.attrib.get("data-bar-val") == "true"), None)
                    if val_txt_el is not None:
                        val_txt_el.attrib["x"] = f"{rx_b + new_w + 5.0:.1f}"
                        val_txt_el.text = new_lbl
                g_el.attrib["data-value"] = f"{new_val:g}"
                rec["bar_id"] = g_el.attrib.get("id")
                rec["before"] = old_val
                rec["after"] = new_val
        elif kind == "add_annotation":
            layer = find_by_id(root, "layer-annotations") or root
            aid = str(op.get("id", f"annot-patch-{idx}"))
            x = float(op.get("x", 32.0))
            y = float(op.get("y", 664.0))
            txt = str(op.get("text", ""))
            t = ET.SubElement(
                layer,
                tag_svg("text"),
                {
                    "id": aid,
                    "x": f"{x:.1f}",
                    "y": f"{y:.1f}",
                    "font-family": font_family,
                    "font-size": str(op.get("font_size", "8.6")),
                    "font-style": "italic",
                    "fill": str(op.get("fill", "#475569")),
                    "data-source-ref": str(src_ref),
                },
            )
            t.text = txt
            rec["annotation_id"] = aid
            rec["text"] = txt
        elif kind == "delete_element":
            tid = str(op.get("target_id", ""))
            el = find_by_id(root, tid)
            parent = find_parent(root, el) if el is not None else None
            if el is None or parent is None:
                rec["status"] = "failed"
                rec["reason"] = f"Element id '{tid}' not found"
            else:
                parent.remove(el)
                rec["target_id"] = tid
        elif kind == "sync_legend":
            rec.update(sync_legend(root, font_family))
        else:
            rec["status"] = "skipped"
            rec["reason"] = f"Unsupported op '{kind}'"

        records.append(rec)
    return records


def reexport_optional(svg_path: Path, out_pdf: Path | None, out_png: Path | None, dpi: int) -> dict[str, Any]:
    res: dict[str, Any] = {"backends_used": {}, "limitations": []}
    rsvg = shutil.which("rsvg-convert")
    inkscape = shutil.which("inkscape")
    if out_pdf:
        out_pdf.parent.mkdir(parents=True, exist_ok=True)
        if rsvg and subprocess.run([rsvg, "-f", "pdf", "-o", str(out_pdf), str(svg_path)], capture_output=True).returncode == 0:
            res["backends_used"]["pdf"] = "rsvg-convert"
        elif inkscape and subprocess.run([inkscape, str(svg_path), "--export-type=pdf", f"--export-filename={out_pdf}"], capture_output=True).returncode == 0:
            res["backends_used"]["pdf"] = "inkscape"
        else:
            try:
                import fitz  # type: ignore

                doc = fitz.open(str(svg_path))
                out_pdf.write_bytes(doc.convert_to_pdf())
                res["backends_used"]["pdf"] = "pymupdf"
            except Exception as exc:
                res["limitations"].append(f"PDF re-export failed: {exc}")
    if out_png:
        out_png.parent.mkdir(parents=True, exist_ok=True)
        if rsvg and subprocess.run([rsvg, "-d", str(dpi), "-p", str(dpi), "-o", str(out_png), str(svg_path)], capture_output=True).returncode == 0:
            res["backends_used"]["png"] = "rsvg-convert"
        elif inkscape and subprocess.run([inkscape, str(svg_path), "--export-type=png", f"--export-dpi={dpi}", f"--export-filename={out_png}"], capture_output=True).returncode == 0:
            res["backends_used"]["png"] = "inkscape"
        else:
            try:
                import fitz  # type: ignore

                doc = fitz.open(str(svg_path))
                doc[0].get_pixmap(dpi=dpi).save(str(out_png))
                res["backends_used"]["png"] = "pymupdf"
            except Exception as exc:
                res["limitations"].append(f"PNG re-export failed: {exc}")
    return res


def main() -> int:
    parser = argparse.ArgumentParser(description="Source-preserving Graphical Abstract SVG DOM patcher.")
    parser.add_argument("--in-svg", required=True, help="Input editable SVG file")
    parser.add_argument("--patch", help="Path to edit_patch.json")
    parser.add_argument("--out-svg", required=True, help="Output patched SVG file")
    parser.add_argument("--out-changes", help="Output change_records.json path")
    parser.add_argument("--text-replace", action="append", default=[], help="ID-less replacement Old=New (repeatable)")
    parser.add_argument("--color-map", action="append", default=[], help="ID-less recolor #old=#new (repeatable)")
    parser.add_argument("--out-pdf", help="Optional direct PDF re-export")
    parser.add_argument("--out-png", help="Optional direct PNG re-export")
    parser.add_argument("--dpi", type=int, default=300, help="DPI for optional PNG re-export")
    args = parser.parse_args()

    in_svg = Path(args.in_svg)
    if not in_svg.is_file():
        print(json.dumps({"ok": False, "error": f"Input SVG not found: {in_svg}"}), file=sys.stderr)
        return 1

    patch: dict[str, Any] = {"edit_reason": "CLI source-preserving edit", "operations": []}
    if args.patch:
        pp = Path(args.patch)
        if not pp.is_file():
            print(json.dumps({"ok": False, "error": f"Patch JSON not found: {pp}"}), file=sys.stderr)
            return 1
        patch = json.loads(pp.read_text(encoding="utf-8-sig"))

    ops = list(patch.get("operations", []))
    for tr in args.text_replace:
        if "=" in tr:
            o, n = tr.split("=", 1)
            ops.append({"op": "replace_text", "old_text": o, "new_text": n, "source_ref": "cli_text_replace"})
    for cm in args.color_map:
        if "=" in cm:
            o, n = cm.split("=", 1)
            ops.append({"op": "recolor", "old_color": o, "new_color": n, "source_ref": "cli_color_map"})
    patch["operations"] = ops

    tree = ET.parse(in_svg)
    root = tree.getroot()
    geom_before = compute_geometry_sha256(root)
    records = apply_patch(root, patch)
    geom_after = compute_geometry_sha256(root)

    out_svg = Path(args.out_svg)
    out_svg.parent.mkdir(parents=True, exist_ok=True)
    out_svg.write_text('<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="unicode") + "\n", encoding="utf-8")

    exp = reexport_optional(
        out_svg,
        Path(args.out_pdf) if args.out_pdf else None,
        Path(args.out_png) if args.out_png else None,
        args.dpi,
    )

    payload = {
        "ok": True,
        "in_svg": str(in_svg),
        "out_svg": str(out_svg),
        "edit_reason": patch.get("edit_reason", ""),
        "geometry_sha256_before": geom_before,
        "geometry_sha256_after": geom_after,
        "geometry_invariant_verified": geom_before == geom_after,
        "operations_applied": sum(1 for r in records if r.get("status") == "applied"),
        "operations_total": len(records),
        "records": records,
        "reexport": exp,
    }
    if args.out_changes:
        oc = Path(args.out_changes)
        oc.parent.mkdir(parents=True, exist_ok=True)
        oc.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    print(json.dumps(payload, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
