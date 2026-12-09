#!/usr/bin/env python3
"""Universal source-preserving SVG DOM patcher & exporter for apparatus/route diagrams (Challenge 4).

Works on BOTH self-generated 7-layer SVGs AND arbitrary external third-party SVGs:
- Patch ops: update_text, replace_text (ID-less content match), update_attribute, update_style,
  recolor (XML attrs + inline style), move_element, delete_element.
- CLI shortcuts: --text-replace "Old=New", --color-map "#old=#new", --transparent-bg.
- Mathematical geometry invariance proof (geometry_sha256_before / geometry_sha256_after)
  and direct PDF / >=300 DPI PNG re-export (--out-pdf, --out-png, --dpi).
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


def local_name(el: ET.Element) -> str:
    return el.tag.split("}", 1)[-1] if "}" in el.tag else el.tag


def find_by_id(root: ET.Element, target_id: str) -> ET.Element | None:
    for el in root.iter():
        if el.attrib.get("id") == target_id:
            return el
    return None


def find_parent(root: ET.Element, child: ET.Element) -> ET.Element | None:
    for el in root.iter():
        if child in list(el):
            return el
    return None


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


def _reexport_svg(svg_path: Path, out_pdf: Path | None, out_png: Path | None, dpi: int) -> dict[str, Any]:
    res: dict[str, Any] = {"backends_used": {}, "limitations": []}
    rsvg = shutil.which("rsvg-convert")
    inkscape = shutil.which("inkscape")
    if out_pdf:
        out_pdf.parent.mkdir(parents=True, exist_ok=True)
        done = False
        if rsvg:
            p = subprocess.run([rsvg, "-f", "pdf", "-o", str(out_pdf), str(svg_path)], capture_output=True, text=True)
            done = p.returncode == 0 and out_pdf.exists() and out_pdf.stat().st_size > 100
            if done:
                res["backends_used"]["pdf"] = "rsvg-convert"
        if not done and inkscape:
            p = subprocess.run([inkscape, str(svg_path), "--export-type=pdf", f"--export-filename={out_pdf}"], capture_output=True, text=True)
            done = p.returncode == 0 and out_pdf.exists() and out_pdf.stat().st_size > 100
            if done:
                res["backends_used"]["pdf"] = "inkscape"
        if not done:
            try:
                import pymupdf  # type: ignore
                if hasattr(pymupdf, "TOOLS"):
                    pymupdf.TOOLS.mupdf_display_errors(False)
                doc = pymupdf.open(str(svg_path))
                out_pdf.write_bytes(doc.convert_to_pdf())
                doc.close()
                done = out_pdf.exists() and out_pdf.stat().st_size > 100
                if done:
                    res["backends_used"]["pdf"] = "pymupdf"
            except Exception as exc:
                res["limitations"].append(f"PDF export unavailable: {exc}")
        res["pdf_ok"] = done
    if out_png:
        out_png.parent.mkdir(parents=True, exist_ok=True)
        done = False
        if rsvg:
            p = subprocess.run([rsvg, "-d", str(dpi), "-p", str(dpi), "-o", str(out_png), str(svg_path)], capture_output=True, text=True)
            done = p.returncode == 0 and out_png.exists() and out_png.stat().st_size > 100
            if done:
                res["backends_used"]["png"] = "rsvg-convert"
        if not done:
            try:
                import pymupdf  # type: ignore
                if hasattr(pymupdf, "TOOLS"):
                    pymupdf.TOOLS.mupdf_display_errors(False)
                doc = pymupdf.open(str(svg_path))
                zoom = max(1.0, float(dpi) / 72.0)
                doc[0].get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False).save(str(out_png))
                doc.close()
                done = out_png.exists() and out_png.stat().st_size > 100
                if done:
                    res["backends_used"]["png"] = "pymupdf"
            except Exception as exc:
                res["limitations"].append(f"PNG export unavailable: {exc}")
        res["png_ok"] = done
    return res


def main() -> int:
    parser = argparse.ArgumentParser(description="Universal source-preserving patcher for editable apparatus/route SVGs (own or third-party).")
    parser.add_argument("--in-svg", required=True, help="Existing editable SVG path")
    parser.add_argument("--patch", help="Optional path to edit_patch.json")
    parser.add_argument("--text-replace", action="append", default=[], help="Content replacement 'Old=New' for ID-less SVGs (repeatable)")
    parser.add_argument("--color-map", action="append", default=[], help="Global color replacement '#old=#new' (repeatable)")
    parser.add_argument("--transparent-bg", action="store_true", help="Make canvas background transparent")
    parser.add_argument("--out-svg", required=True, help="Patched SVG output path")
    parser.add_argument("--out-pdf", help="Optional re-exported PDF path")
    parser.add_argument("--out-png", help="Optional re-exported >=300 DPI PNG path")
    parser.add_argument("--dpi", type=int, default=300, help="Raster DPI for --out-png")
    parser.add_argument("--out-changes", help="Optional change_records.json path")
    args = parser.parse_args()

    in_svg = Path(args.in_svg)
    if not in_svg.exists():
        print(json.dumps({"ok": False, "error": f"Input SVG not found: {in_svg}"}), file=sys.stderr)
        return 1

    patch: dict[str, Any] = {"edit_reason": "cli_edit", "operations": []}
    if args.patch:
        patch = json.loads(Path(args.patch).read_text(encoding="utf-8-sig"))
    ops = list(patch.get("operations", []))
    for tr in args.text_replace:
        if "=" in tr:
            o, n = tr.split("=", 1)
            ops.append({"op": "replace_text", "old_text": o, "new_text": n, "source_ref": "cli_text_replace"})
    for cm in args.color_map:
        if "=" in cm:
            o, n = cm.split("=", 1)
            ops.append({"op": "recolor", "old_color": o, "new_color": n, "source_ref": "cli_color_map"})

    tree = ET.parse(in_svg)
    root = tree.getroot()
    geom_before = compute_geometry_sha256(root)

    records: list[dict[str, Any]] = []
    for idx, op_item in enumerate(ops, start=1):
        op = str(op_item.get("op", "")).strip()
        tid = str(op_item.get("target_id", "")).strip()
        sref = str(op_item.get("source_ref", patch.get("edit_reason", "")))
        rec: dict[str, Any] = {"step": idx, "op": op, "target_id": tid, "source_ref": sref, "applied": False}

        if op == "replace_text":
            old_sub = str(op_item.get("old_text", ""))
            new_sub = str(op_item.get("new_text", ""))
            hits = 0
            for el in root.iter():
                if local_name(el) in ("text", "tspan"):
                    if el.text and old_sub in el.text:
                        el.text = el.text.replace(old_sub, new_sub)
                        hits += 1
                    if el.tail and old_sub in el.tail:
                        el.tail = el.tail.replace(old_sub, new_sub)
                        hits += 1
            rec.update({"applied": hits > 0, "before": old_sub, "after": new_sub, "matches_replaced": hits})
            records.append(rec)
            continue

        if op == "recolor":
            old_c = str(op_item.get("old_color", "")).strip().lower()
            new_c = str(op_item.get("new_color", "")).strip()
            hits = 0
            for el in root.iter():
                if local_name(el) not in GEOM_TAGS:
                    continue
                for attr in ("fill", "stroke"):
                    if el.attrib.get(attr, "").strip().lower() == old_c:
                        el.attrib[attr] = new_c
                        hits += 1
                if "style" in el.attrib and old_c in el.attrib["style"].lower():
                    el.attrib["style"] = re.sub(re.escape(old_c), new_c, el.attrib["style"], flags=re.IGNORECASE)
                    hits += 1
            rec.update({"applied": hits > 0, "before": old_c, "after": new_c, "elements_recolored": hits})
            records.append(rec)
            continue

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
        elif op == "delete_element":
            parent = find_parent(root, elem)
            if parent is not None:
                parent.remove(elem)
                rec.update({"applied": True, "deleted_id": tid})
            else:
                rec["error"] = f"cannot delete root element: {tid}"
        else:
            rec["error"] = f"Unsupported op: {op}"
        records.append(rec)

    if args.transparent_bg:
        for el in root.iter():
            if el.attrib.get("id") in ("canvas-bg", "background", "bg"):
                old_f = el.attrib.get("fill")
                el.attrib["fill"] = "none"
                records.append({"step": len(records) + 1, "op": "transparent_bg", "target_id": el.attrib["id"], "applied": True, "before": old_f, "after": "none"})
                break

    geom_after = compute_geometry_sha256(root)
    out_svg = Path(args.out_svg)
    out_svg.parent.mkdir(parents=True, exist_ok=True)
    out_svg.write_text(ET.tostring(root, encoding="unicode") + "\n", encoding="utf-8")

    exp = _reexport_svg(out_svg, Path(args.out_pdf) if args.out_pdf else None, Path(args.out_png) if args.out_png else None, args.dpi) if (args.out_pdf or args.out_png) else {}

    payload = {
        "ok": all(r.get("applied") for r in records),
        "in_svg": str(in_svg),
        "out_svg": str(out_svg),
        "edit_reason": patch.get("edit_reason", ""),
        "geometry_sha256_before": geom_before,
        "geometry_sha256_after": geom_after,
        "geometry_invariant_verified": geom_before == geom_after,
        "operations_applied": sum(1 for r in records if r.get("applied")),
        "change_records": records,
        "export": exp,
    }
    if args.out_changes:
        out_c = Path(args.out_changes)
        out_c.parent.mkdir(parents=True, exist_ok=True)
        out_c.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0 if payload["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
