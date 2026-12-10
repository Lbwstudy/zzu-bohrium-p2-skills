#!/usr/bin/env python3
"""Source-preserving SVG DOM patcher for biological-mechanism-pathway-skill (Q3).

Stdlib-only CLI tool. Modifies an existing editable SVG while preserving <defs>,
<metadata>, untouched layers, element coordinates, and styles.
Supports both structured ID-based patches (update_text, update_attribute,
update_style, move_node, add_edge, delete_element, sync_legend) and ID-less
universal third-party SVG edits (--text-replace, --color-map, replace_text, recolor).
Proves geometry invariance via geometry_sha256 and logs full change_records.json.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from pathway_ir_to_svg import DEFAULT_FONT_STACK, polyline_to_path_d, render_endpoint_glyph, sample_cubic

SKILL_ROOT = SCRIPT_DIR.parent
DEFAULT_STYLES_PATH = SKILL_ROOT / "references" / "sbgn_pathway_styles.json"

SVG_NS = "http://www.w3.org/2000/svg"
ET.register_namespace("", SVG_NS)

GEOM_TAGS = {"path", "rect", "circle", "ellipse", "line", "polyline", "polygon"}
GEOM_ATTRS = ("d", "points", "x", "y", "width", "height", "cx", "cy", "r", "rx", "ry", "x1", "y1", "x2", "y2", "transform")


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


def find_by_id(root: ET.Element, target_id: str) -> ET.Element | None:
    for el in root.iter():
        if el.attrib.get("id") == target_id:
            return el
    return None


def find_parent(root: ET.Element, target: ET.Element) -> ET.Element | None:
    for parent in root.iter():
        for child in list(parent):
            if child is target:
                return parent
    return None


def parse_bbox(el: ET.Element) -> tuple[float, float, float, float] | None:
    raw = el.attrib.get("data-bbox", "")
    if raw:
        parts = [p.strip() for p in raw.split(",")]
        if len(parts) == 4:
            try:
                return tuple(float(p) for p in parts)  # type: ignore[return-value]
            except ValueError:
                pass
    return None


def sync_legend(root: ET.Element, styles: dict[str, Any]) -> dict[str, Any]:
    int_styles = styles.get("interaction_styles", {})
    ent_styles = styles.get("entity_styles", {})
    font_family = root.attrib.get("font-family") or DEFAULT_FONT_STACK
    lang_pref = root.attrib.get("data-language", "en")
    lbl_key = "label_zh" if lang_pref == "zh" else "label_en"

    used_entities: list[str] = []
    used_interactions: list[str] = []
    for el in root.iter():
        et = el.attrib.get("data-entity-type")
        if et and et not in used_entities:
            used_entities.append(et)
        it = el.attrib.get("data-interaction")
        if it and it not in used_interactions:
            used_interactions.append(it)

    legend_layer = find_by_id(root, "layer-legend")
    if legend_layer is None:
        return {"status": "skipped", "reason": "layer-legend not found"}

    existing_int = {el.attrib.get("data-legend-interaction") for el in legend_layer.iter() if el.attrib.get("data-legend-interaction")}
    missing_int = [it for it in used_interactions if it not in existing_int]

    existing_ent = {el.attrib.get("data-legend-entity") for el in legend_layer.iter() if el.attrib.get("data-legend-entity")}
    missing_ent = [et for et in used_entities if et not in existing_ent]

    # Append missing interaction items cleanly inside legend box
    leg_box = find_by_id(root, "legend-box")
    base_x = float(leg_box.attrib.get("x", "34")) + 16.0 if leg_box is not None else 50.0
    base_y = float(leg_box.attrib.get("y", "600")) if leg_box is not None else 600.0
    box_h = float(leg_box.attrib.get("height", "98")) if leg_box is not None else 98.0

    added_items: list[str] = []
    if missing_int or missing_ent:
        # Expand legend box and canvas height gently if adding a new row
        extra_h = 26.0
        new_row_y = base_y + box_h - 6.0
        if leg_box is not None:
            leg_box.attrib["height"] = f"{box_h + extra_h:.1f}"
        # Expand SVG height/viewBox if needed
        vb = root.attrib.get("viewBox", "")
        parts = [p for p in re.split(r"[\s,]+", vb.strip()) if p]
        if len(parts) == 4:
            vw, vh = float(parts[2]), float(parts[3])
            needed_h = base_y + box_h + extra_h + 20.0
            if needed_h > vh:
                root.attrib["viewBox"] = f"{parts[0]} {parts[1]} {vw:.0f} {needed_h:.0f}"
                root.attrib["height"] = f"{needed_h:.0f}"
                bg = find_by_id(root, "canvas-bg")
                if bg is not None:
                    bg.attrib["height"] = f"{needed_h:.0f}"

        cx = base_x
        for it in missing_int:
            ist = int_styles.get(it, {})
            lbl = ist.get(lbl_key) or ist.get("label_en", it.replace("_", " ").title())
            stroke = ist.get("stroke", "#64748B")
            dash = ist.get("dasharray", "2,3")
            m_end = ist.get("marker_end", "arrow-uncertain")
            m_start = ist.get("marker_start", "")
            end_x = cx + 24.0 if m_end.startswith("arrow-") else cx + 26.0
            l_d = polyline_to_path_d([(cx, new_row_y), (end_x, new_row_y)], dash)
            g = ET.SubElement(legend_layer, tag_svg("g"), {"data-legend-interaction": it})
            ET.SubElement(g, tag_svg("path"), {"d": l_d, "fill": "none", "stroke": stroke, "stroke-width": "2.0", "stroke-linecap": "round"})
            if m_start:
                g.append(ET.fromstring(render_endpoint_glyph(m_start, cx, new_row_y, math.pi, stroke).strip()))
            if m_end:
                g.append(ET.fromstring(render_endpoint_glyph(m_end, cx + 26.0, new_row_y, 0.0, stroke).strip()))
            t = ET.SubElement(
                g,
                tag_svg("text"),
                {"x": f"{cx + 34:.1f}", "y": f"{new_row_y + 3.5:.1f}", "font-family": font_family, "font-size": "9.5", "fill": "#1E293B"},
            )
            t.text = lbl
            cx += max(150.0, len(lbl) * 6.5 + 48.0)
            added_items.append(f"interaction:{it}")

        for et in missing_ent:
            est = ent_styles.get(et, {})
            lbl = est.get(lbl_key) or est.get("label_en", et.title())
            g = ET.SubElement(legend_layer, tag_svg("g"), {"data-legend-entity": et})
            ET.SubElement(
                g,
                tag_svg("rect"),
                {
                    "x": f"{cx:.1f}",
                    "y": f"{new_row_y - 7:.1f}",
                    "width": "20",
                    "height": "14",
                    "rx": "4",
                    "fill": est.get("fill", "#E8F1FA"),
                    "stroke": est.get("stroke", "#0072B2"),
                    "stroke-width": "1.3",
                },
            )
            t = ET.SubElement(
                g,
                tag_svg("text"),
                {"x": f"{cx + 26:.1f}", "y": f"{new_row_y + 3.5:.1f}", "font-family": font_family, "font-size": "9.5", "fill": "#1E293B"},
            )
            t.text = lbl
            cx += max(145.0, len(lbl) * 6.5 + 42.0)
            added_items.append(f"entity:{et}")

    return {
        "status": "applied",
        "used_entities": used_entities,
        "used_interactions": used_interactions,
        "added_legend_items": added_items,
    }


def apply_patch(root: ET.Element, patch: dict[str, Any], styles: dict[str, Any]) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    int_styles = styles.get("interaction_styles", {})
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
                    val = el.attrib.get(attr, "")
                    if val.strip().lower() == old_c:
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
                rec["target_id"] = tid
                rec["attribute"] = attr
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
                rec["target_id"] = tid
                rec["before"] = before
                rec["after"] = after
        elif kind == "move_node":
            tid = str(op.get("target_id", ""))
            dx = float(op.get("dx", 0.0))
            dy = float(op.get("dy", 0.0))
            el = find_by_id(root, tid)
            if el is None:
                rec["status"] = "failed"
                rec["reason"] = f"Element id '{tid}' not found"
            else:
                prev_tf = el.attrib.get("transform", "")
                el.attrib["transform"] = f"{prev_tf} translate({dx:.1f},{dy:.1f})".strip()
                bb = parse_bbox(el)
                if bb:
                    el.attrib["data-bbox"] = f"{bb[0]+dx:.1f},{bb[1]+dy:.1f},{bb[2]:.1f},{bb[3]:.1f}"
                rec["target_id"] = tid
                rec["dx"] = dx
                rec["dy"] = dy
        elif kind == "add_edge":
            edge = op.get("edge") or {}
            eid = str(edge.get("id", f"e_patch_{idx}"))
            src_node_id = str(edge.get("source_node_id", ""))
            tgt_node_id = str(edge.get("target_node_id", ""))
            src_el = find_by_id(root, src_node_id) or find_by_id(root, f"node-{src_node_id}")
            tgt_el = find_by_id(root, tgt_node_id) or find_by_id(root, f"node-{tgt_node_id}")
            edge_layer = find_by_id(root, "layer-edges")
            if src_el is None or tgt_el is None or edge_layer is None:
                rec["status"] = "failed"
                rec["reason"] = f"Missing source/target/layer-edges for {src_node_id} -> {tgt_node_id}"
            else:
                sb = parse_bbox(src_el)
                tb = parse_bbox(tgt_el)
                if not sb or not tb:
                    rec["status"] = "failed"
                    rec["reason"] = "Source or target missing data-bbox"
                else:
                    inter = str(edge.get("interaction", "uncertain"))
                    verif = str(edge.get("verification", "uncertain" if inter == "uncertain" else "verified"))
                    ist = int_styles.get(inter, int_styles.get("uncertain", {}))
                    stroke = ist.get("stroke", "#64748B")
                    sw = str(ist.get("stroke_width", 1.7))
                    dash = ist.get("dasharray", "")
                    if verif == "uncertain" and not dash:
                        dash = "3,3"
                    m_end = ist.get("marker_end", "arrow-uncertain")
                    m_start = ist.get("marker_start", "")
                    trim_end = 5.5 if m_end.startswith("arrow-") else 0.0

                    if tb[1] < sb[1]:
                        sx, sy = sb[0] + sb[2] / 2.0, sb[1]
                        tx, ty = tb[0] + tb[2] / 2.0, tb[1] + tb[3] + 3.0
                        end_y = ty + trim_end
                        end_angle = -math.pi / 2.0
                    else:
                        sx, sy = sb[0] + sb[2] / 2.0, sb[1] + sb[3]
                        tx, ty = tb[0] + tb[2] / 2.0, tb[1] - 3.0
                        end_y = ty - trim_end
                        end_angle = math.pi / 2.0
                    cy1 = sy + (end_y - sy) * 0.45
                    cy2 = end_y - (end_y - sy) * 0.45
                    if dash:
                        d_str = polyline_to_path_d(sample_cubic((sx, sy), (sx, cy1), (tx, cy2), (tx, end_y), n=24), dash)
                    else:
                        d_str = f"M {sx:.1f} {sy:.1f} C {sx:.1f} {cy1:.1f}, {tx:.1f} {cy2:.1f}, {tx:.1f} {end_y:.1f}"

                    g = ET.SubElement(
                        edge_layer,
                        tag_svg("g"),
                        {
                            "id": f"edge-{eid}",
                            "data-edge-id": eid,
                            "data-source": src_node_id.replace("node-", ""),
                            "data-target": tgt_node_id.replace("node-", ""),
                            "data-interaction": inter,
                            "data-verification": verif,
                            "data-marker-end": m_end,
                            "data-source-ref": str(edge.get("source_ref", src_ref)),
                        },
                    )
                    p_attrs = {
                        "id": f"edge-{eid}-path",
                        "d": d_str,
                        "fill": "none",
                        "stroke": stroke,
                        "stroke-width": sw,
                        "stroke-linecap": "round",
                    }
                    ET.SubElement(g, tag_svg("path"), p_attrs)

                    if m_start:
                        g.append(ET.fromstring(render_endpoint_glyph(m_start, sx, sy, end_angle + math.pi, stroke).strip()))
                    if m_end:
                        g.append(ET.fromstring(render_endpoint_glyph(m_end, tx, ty, end_angle, stroke).strip()))

                    lbl = str(edge.get("label", ""))
                    if lbl:
                        lx, ly = (sx + tx) / 2.0, (sy + ty) / 2.0
                        pw = len(lbl) * 5.8 + 10.0
                        ET.SubElement(
                            g,
                            tag_svg("rect"),
                            {
                                "data-edge-label-pill": "true",
                                "x": f"{lx - pw/2:.1f}",
                                "y": f"{ly - 8:.1f}",
                                "width": f"{pw:.1f}",
                                "height": "15",
                                "rx": "3.5",
                                "fill": "#FFFFFF",
                                "fill-opacity": "0.95",
                                "stroke": "#CBD5E1",
                                "stroke-width": "0.7",
                            },
                        )
                        t = ET.SubElement(
                            g,
                            tag_svg("text"),
                            {
                                "id": f"edge-{eid}-label",
                                "x": f"{lx:.1f}",
                                "y": f"{ly + 3.0:.1f}",
                                "text-anchor": "middle",
                                "font-family": font_family,
                                "font-size": "9.0",
                                "font-weight": "600",
                                "fill": "#1E293B",
                            },
                        )
                        t.text = lbl
                    rec["edge_id"] = f"edge-{eid}"
                    rec["interaction"] = inter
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
            res = sync_legend(root, styles)
            rec.update(res)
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
                pdf_bytes = doc.convert_to_pdf()
                out_pdf.write_bytes(pdf_bytes)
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
                pix = doc[0].get_pixmap(dpi=dpi)
                pix.save(str(out_png))
                res["backends_used"]["png"] = "pymupdf"
            except Exception as exc:
                res["limitations"].append(f"PNG re-export failed: {exc}")
    return res


def main() -> int:
    parser = argparse.ArgumentParser(description="Source-preserving biological pathway SVG DOM patcher.")
    parser.add_argument("--in-svg", required=True, help="Input editable SVG file")
    parser.add_argument("--patch", help="Path to edit_patch.json")
    parser.add_argument("--out-svg", required=True, help="Output patched SVG file")
    parser.add_argument("--out-changes", help="Output change_records.json path")
    parser.add_argument("--styles", default=str(DEFAULT_STYLES_PATH), help="Path to sbgn_pathway_styles.json")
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
        p_path = Path(args.patch)
        if not p_path.is_file():
            print(json.dumps({"ok": False, "error": f"Patch JSON not found: {p_path}"}), file=sys.stderr)
            return 1
        patch = json.loads(p_path.read_text(encoding="utf-8-sig"))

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

    styles_path = Path(args.styles)
    styles = json.loads(styles_path.read_text(encoding="utf-8-sig")) if styles_path.is_file() else {}
    records = apply_patch(root, patch, styles)
    geom_after = compute_geometry_sha256(root)

    out_svg = Path(args.out_svg)
    out_svg.parent.mkdir(parents=True, exist_ok=True)
    xml_str = ET.tostring(root, encoding="unicode")
    out_svg.write_text('<?xml version="1.0" encoding="UTF-8"?>\n' + xml_str + "\n", encoding="utf-8")

    exp = reexport_optional(
        out_svg,
        Path(args.out_pdf) if args.out_pdf else None,
        Path(args.out_png) if args.out_png else None,
        args.dpi,
    )

    change_payload = {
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
        oc.write_text(json.dumps(change_payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    print(json.dumps(change_payload, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
