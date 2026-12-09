#!/usr/bin/env python3
"""Source-preserving SVG DOM patcher with automatic legend re-sync and diff log.

Stdlib-only CLI tool for scientific-schematic-skill (Challenge 1).
Modifies an existing editable SVG in place (writing to --out-svg) while
preserving <defs>, <metadata>, untouched layers, element coordinates, and styles.
Supported patch operations:
- update_text, update_attribute, update_style, move_node, add_node, add_edge,
  delete_element, sync_legend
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

GEOM_TAGS = {"path", "rect", "circle", "ellipse", "line", "polyline", "polygon"}
GEOM_ATTRS = ("d", "points", "x", "y", "width", "height", "cx", "cy", "r", "rx", "ry", "x1", "y1", "x2", "y2", "transform")


def compute_geometry_sha256(root: ET.Element) -> str:
    h = hashlib.sha256()
    idx = 0
    for el in root.iter():
        ln = el.tag.split("}", 1)[-1] if "}" in el.tag else el.tag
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

SVG_NS = "http://www.w3.org/2000/svg"
ET.register_namespace("", SVG_NS)

SKILL_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PRESETS_PATH = SKILL_ROOT / "references" / "journal_export_presets.json"


def tag(name: str) -> str:
    return f"{{{SVG_NS}}}{name}"


def local_name(elem: ET.Element) -> str:
    return elem.tag.split("}", 1)[-1] if "}" in elem.tag else elem.tag


def find_by_id(root: ET.Element, target_id: str) -> ET.Element | None:
    for elem in root.iter():
        if elem.attrib.get("id") == target_id:
            return elem
    return None


def find_parent(root: ET.Element, child: ET.Element) -> ET.Element | None:
    for elem in root.iter():
        if child in list(elem):
            return elem
    return None


def parse_style(style_str: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for item in (style_str or "").split(";"):
        if ":" in item:
            k, v = item.split(":", 1)
            out[k.strip()] = v.strip()
    return out


def get_node_bbox(node_g: ET.Element) -> tuple[float, float, float, float] | None:
    for child in node_g:
        ln = local_name(child)
        if ln == "rect" and child.attrib.get("id", "").endswith("-shape"):
            return (
                float(child.attrib.get("x", 0)),
                float(child.attrib.get("y", 0)),
                float(child.attrib.get("width", 140)),
                float(child.attrib.get("height", 54)),
            )
        if ln == "polygon" and child.attrib.get("id", "").endswith("-shape"):
            pts = []
            for tok in child.attrib.get("points", "").split():
                if "," in tok:
                    xs, ys = tok.split(",", 1)
                    pts.append((float(xs), float(ys)))
            if pts:
                xs = [p[0] for p in pts]
                ys = [p[1] for p in pts]
                return (min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))
    # Fallback to first rect/polygon
    for child in node_g:
        if local_name(child) == "rect":
            return (
                float(child.attrib.get("x", 0)),
                float(child.attrib.get("y", 0)),
                float(child.attrib.get("width", 140)),
                float(child.attrib.get("height", 54)),
            )
    return None


def ensure_layer(root: ET.Element, layer_id: str) -> ET.Element:
    found = find_by_id(root, layer_id)
    if found is not None:
        return found
    g = ET.SubElement(root, tag("g"), {"id": layer_id})
    return g


def sync_legend(root: ET.Element, presets_cfg: dict[str, Any]) -> dict[str, Any]:
    """Re-synchronize layer-legend against actual rendered nodes & edges in the SVG."""
    nodes_layer = find_by_id(root, "layer-nodes")
    edges_layer = find_by_id(root, "layer-edges")
    legend_layer = find_by_id(root, "layer-legend")
    if legend_layer is None:
        return {"synced": False, "reason": "layer-legend not found"}

    active_cats: list[tuple[str, str, str, str]] = []  # (cat_id, label, fill, stroke)
    seen_cats: set[str] = set()
    if nodes_layer is not None:
        for child in nodes_layer:
            cid = child.attrib.get("data-category", "").strip()
            if cid and cid not in seen_cats:
                seen_cats.add(cid)
                clab = child.attrib.get("data-category-label", cid)
                fill, stroke = "#E8F1FA", "#0072B2"
                for sub in child:
                    if local_name(sub) in ("rect", "polygon") and sub.attrib.get("id", "").endswith("-shape"):
                        fill = sub.attrib.get("fill", fill)
                        stroke = sub.attrib.get("stroke", stroke)
                        break
                active_cats.append((cid, clab, fill, stroke))

    active_rels: list[str] = []
    if edges_layer is not None:
        for child in edges_layer:
            rel = child.attrib.get("data-relation", "").strip()
            if rel and rel not in active_rels:
                active_rels.append(rel)

    box = find_by_id(legend_layer, "legend-box")
    lx = float(box.attrib.get("x", 24)) if box is not None else 24.0
    ly = float(box.attrib.get("y", 360)) if box is not None else 360.0
    lw = float(box.attrib.get("width", 640)) if box is not None else 640.0

    # Grab existing font family from any text in legend
    font_family = "'Noto Sans CJK SC', 'DejaVu Sans', Arial, sans-serif"
    for elem in legend_layer.iter():
        if local_name(elem) == "text" and elem.attrib.get("font-family"):
            font_family = elem.attrib["font-family"]
            break

    relation_styles = presets_cfg.get("relation_styles", {})
    old_cats = legend_layer.attrib.get("data-legend-categories", "")
    old_rels = legend_layer.attrib.get("data-legend-relations", "")

    # Rebuild children inside layer-legend while keeping legend position/width
    for ch in list(legend_layer):
        legend_layer.remove(ch)

    legend_layer.attrib["data-legend-categories"] = ",".join(c[0] for c in active_cats)
    legend_layer.attrib["data-legend-relations"] = ",".join(active_rels)

    row_h = 22.0
    start_x = lx + 92.0
    max_x = lx + lw - 16.0

    def place_items(widths: list[tuple[Any, float]]) -> tuple[list[tuple[Any, float, float]], float]:
        placed = []
        cx, cy = start_x, 0.0
        for item, iw in widths:
            if cx > start_x and cx + iw > max_x:
                cx = start_x
                cy += row_h
            placed.append((item, cx, cy))
            cx += iw + 16.0
        return placed, (cy + row_h if widths else 0.0)

    cat_placed, cat_h = place_items([(c, 28.0 + len(c[1]) * 6.2) for c in active_cats])
    rel_placed, rel_h = place_items(
        [(r, 40.0 + len(str(relation_styles.get(r, {}).get("label_en", r))) * 6.2) for r in active_rels]
    )
    new_lh = round(16.0 + cat_h + (8.0 if cat_h and rel_h else 0.0) + rel_h + 6.0, 1)

    ET.SubElement(
        legend_layer,
        tag("rect"),
        {
            "id": "legend-box",
            "x": f"{lx:.1f}",
            "y": f"{ly:.1f}",
            "width": f"{lw:.1f}",
            "height": f"{new_lh:.1f}",
            "rx": "8",
            "ry": "8",
            "fill": "#F8FAFC",
            "stroke": "#CBD5E1",
            "stroke-width": "1.0",
        },
    )
    if cat_placed:
        y0 = ly + 18.0
        lbl = ET.SubElement(
            legend_layer,
            tag("text"),
            {"x": f"{lx + 12:.1f}", "y": f"{y0:.1f}", "font-family": font_family, "font-size": "9.5", "font-weight": "700", "fill": "#334155"},
        )
        lbl.text = "Entities:"
        for (cid, clab, fill, stroke), ix, iy in cat_placed:
            ry = y0 + iy
            ET.SubElement(
                legend_layer,
                tag("rect"),
                {"data-legend-cat": cid, "x": f"{ix:.1f}", "y": f"{ry - 9:.1f}", "width": "16", "height": "11", "rx": "3", "ry": "3", "fill": fill, "stroke": stroke, "stroke-width": "1.3"},
            )
            t = ET.SubElement(
                legend_layer,
                tag("text"),
                {"x": f"{ix + 22:.1f}", "y": f"{ry:.1f}", "font-family": font_family, "font-size": "9.5", "fill": "#1E293B"},
            )
            t.text = clab

    if rel_placed:
        y1 = ly + 18.0 + cat_h + (8.0 if cat_h else 0.0)
        lbl = ET.SubElement(
            legend_layer,
            tag("text"),
            {"x": f"{lx + 12:.1f}", "y": f"{y1:.1f}", "font-family": font_family, "font-size": "9.5", "font-weight": "700", "fill": "#334155"},
        )
        lbl.text = "Relations:"
        for rel, ix, iy in rel_placed:
            rst = relation_styles.get(rel, {"stroke": "#1F2937", "stroke_width": 1.6, "marker_end": "arrow-solid"})
            ry = y1 + iy
            r_col = str(rst.get("stroke", "#1F2937"))
            ly_mid = ry - 3.5
            lattr = {
                "data-legend-rel": rel,
                "x1": f"{ix:.1f}",
                "y1": f"{ly_mid:.1f}",
                "x2": f"{ix + 28:.1f}",
                "y2": f"{ly_mid:.1f}",
                "stroke": r_col,
                "stroke-width": str(rst.get("stroke_width", 1.6)),
            }
            if rst.get("dasharray"):
                lattr["stroke-dasharray"] = str(rst["dasharray"])
            ET.SubElement(legend_layer, tag("line"), lattr)
            m_start_id = str(rst.get("marker_start") or "")
            m_end_id = str(rst.get("marker_end") or "")
            if m_start_id:
                ET.SubElement(
                    legend_layer,
                    tag("polygon"),
                    {"points": f"{ix:.1f},{ly_mid:.1f} {ix + 7.5:.1f},{ly_mid - 3.6:.1f} {ix + 5.5:.1f},{ly_mid:.1f} {ix + 7.5:.1f},{ly_mid + 3.6:.1f}", "fill": r_col},
                )
            if m_end_id == "tbar-inhibition":
                ET.SubElement(
                    legend_layer,
                    tag("line"),
                    {"x1": f"{ix + 28:.1f}", "y1": f"{ly_mid - 5.5:.1f}", "x2": f"{ix + 28:.1f}", "y2": f"{ly_mid + 5.5:.1f}", "stroke": r_col, "stroke-width": "2.4", "stroke-linecap": "round"},
                )
            elif m_end_id == "diamond-open":
                ET.SubElement(
                    legend_layer,
                    tag("polygon"),
                    {"points": f"{ix + 28:.1f},{ly_mid:.1f} {ix + 24:.1f},{ly_mid - 3.5:.1f} {ix + 20:.1f},{ly_mid:.1f} {ix + 24:.1f},{ly_mid + 3.5:.1f}", "fill": "#FFFFFF", "stroke": r_col, "stroke-width": "1.3"},
                )
            elif m_end_id == "arrow-temporal":
                ET.SubElement(
                    legend_layer,
                    tag("polyline"),
                    {"points": f"{ix + 21.5:.1f},{ly_mid - 3.8:.1f} {ix + 28:.1f},{ly_mid:.1f} {ix + 21.5:.1f},{ly_mid + 3.8:.1f}", "fill": "none", "stroke": r_col, "stroke-width": "1.8", "stroke-linecap": "round", "stroke-linejoin": "round"},
                )
            elif m_end_id:
                fill_l = "#FFFFFF" if m_end_id == "arrow-uncertain" else r_col
                ET.SubElement(
                    legend_layer,
                    tag("polygon"),
                    {"points": f"{ix + 28:.1f},{ly_mid:.1f} {ix + 20.5:.1f},{ly_mid - 3.6:.1f} {ix + 22.5:.1f},{ly_mid:.1f} {ix + 20.5:.1f},{ly_mid + 3.6:.1f}", "fill": fill_l, "stroke": r_col, "stroke-width": "1.0"},
                )
            t = ET.SubElement(
                legend_layer,
                tag("text"),
                {"x": f"{ix + 36:.1f}", "y": f"{ry:.1f}", "font-family": font_family, "font-size": "9.5", "fill": "#1E293B"},
            )
            t.text = str(rst.get("label_en") or rel.title())

    return {
        "synced": True,
        "before_categories": old_cats,
        "after_categories": legend_layer.attrib["data-legend-categories"],
        "before_relations": old_rels,
        "after_relations": legend_layer.attrib["data-legend-relations"],
    }


def apply_patch(root: ET.Element, patch: dict[str, Any], presets_cfg: dict[str, Any]) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    relation_styles = presets_cfg.get("relation_styles", {})

    # Extract default font stack from existing SVG
    font_family = "'Noto Sans CJK SC', 'DejaVu Sans', Arial, sans-serif"
    for elem in root.iter():
        if local_name(elem) == "text" and elem.attrib.get("font-family"):
            font_family = elem.attrib["font-family"]
            break

    for idx, op_item in enumerate(patch.get("operations", []), start=1):
        op = str(op_item.get("op", "")).strip()
        src_ref = str(op_item.get("source_ref", patch.get("edit_reason", "")))
        rec: dict[str, Any] = {"step": idx, "op": op, "source_ref": src_ref, "applied": False}

        if op == "update_text":
            tid = str(op_item["target_id"])
            elem = find_by_id(root, tid)
            if elem is None:
                rec["error"] = f"target_id not found: {tid}"
            else:
                old_text = "".join(elem.itertext())
                new_text = str(op_item["new_text"])
                # Remove tspans if replacing text cleanly
                for ch in list(elem):
                    elem.remove(ch)
                elem.text = new_text
                rec.update({"applied": True, "target_id": tid, "before": old_text, "after": new_text})

        elif op == "update_attribute":
            tid = str(op_item["target_id"])
            elem = find_by_id(root, tid)
            if elem is None:
                rec["error"] = f"target_id not found: {tid}"
            else:
                before = {}
                after = {}
                for k, v in (op_item.get("attributes") or {}).items():
                    before[k] = elem.attrib.get(k)
                    elem.attrib[k] = str(v)
                    after[k] = str(v)
                rec.update({"applied": True, "target_id": tid, "before": before, "after": after})

        elif op == "update_style":
            tid = str(op_item["target_id"])
            elem = find_by_id(root, tid)
            if elem is None:
                rec["error"] = f"target_id not found: {tid}"
            else:
                before = {}
                after = {}
                for k, v in (op_item.get("styles") or {}).items():
                    before[k] = elem.attrib.get(k)
                    elem.attrib[k] = str(v)
                    after[k] = str(v)
                rec.update({"applied": True, "target_id": tid, "before": before, "after": after})

        elif op == "move_node":
            tid = str(op_item["target_id"])
            dx = float(op_item.get("dx", 0.0))
            dy = float(op_item.get("dy", 0.0))
            elem = find_by_id(root, tid)
            if elem is None:
                rec["error"] = f"target_id not found: {tid}"
            else:
                old_tf = elem.attrib.get("transform", "")
                new_tf = f"{old_tf} translate({dx:.1f},{dy:.1f})".strip()
                elem.attrib["transform"] = new_tf
                rec.update({"applied": True, "target_id": tid, "before": old_tf, "after": new_tf})

        elif op == "add_node":
            layer_id = str(op_item.get("parent_layer", "layer-nodes"))
            layer = ensure_layer(root, layer_id)
            nd = op_item["node"]
            nid = str(nd["id"])
            x, y = float(nd.get("x", 40)), float(nd.get("y", 40))
            w, h = float(nd.get("width", 148)), float(nd.get("height", 54))
            shape = str(nd.get("shape", "rounded")).lower()
            fill = str(nd.get("fill", "#E8F1FA"))
            stroke = str(nd.get("stroke", "#0072B2"))
            tcol = str(nd.get("text_color", "#0B2545"))
            g = ET.SubElement(
                layer,
                tag("g"),
                {
                    "id": f"node-{nid}",
                    "data-entity-id": nid,
                    "data-category": str(nd.get("category", "")),
                    "data-category-label": str(nd.get("category_label", nd.get("category", ""))),
                    "data-verification": str(nd.get("verification", "verified")),
                    "data-source-ref": str(nd.get("source_ref", src_ref)),
                },
            )
            rx = f"{h / 2.0:.1f}" if shape == "pill" else ("2" if shape == "rect" else "8")
            ET.SubElement(
                g,
                tag("rect"),
                {"id": f"node-{nid}-shape", "x": f"{x:.1f}", "y": f"{y:.1f}", "width": f"{w:.1f}", "height": f"{h:.1f}", "rx": rx, "ry": rx, "fill": fill, "stroke": stroke, "stroke-width": "1.5"},
            )
            cx = x + w / 2.0
            has_sub = bool(nd.get("subtitle"))
            ty = y + (h * 0.42 if has_sub else h * 0.56)
            t1 = ET.SubElement(
                g,
                tag("text"),
                {"id": f"node-{nid}-title", "x": f"{cx:.1f}", "y": f"{ty:.1f}", "text-anchor": "middle", "font-family": font_family, "font-size": "11.0", "font-weight": "600", "fill": tcol},
            )
            t1.text = str(nd.get("label", nid))
            if has_sub:
                t2 = ET.SubElement(
                    g,
                    tag("text"),
                    {"id": f"node-{nid}-subtitle", "x": f"{cx:.1f}", "y": f"{ty + 15.0:.1f}", "text-anchor": "middle", "font-family": font_family, "font-size": "9.5", "fill": "#334155"},
                )
                t2.text = str(nd["subtitle"])
            # Expand viewBox height/width if new node extends beyond existing canvas
            vb = root.attrib.get("viewBox", "")
            parts = [float(p) for p in vb.split()] if vb else []
            if len(parts) == 4:
                vx, vy, vw, vh = parts
                req_w = max(vw, x + w + 24.0)
                req_h = max(vh, y + h + 24.0)
                if req_w > vw or req_h > vh:
                    root.attrib["viewBox"] = f"{vx:g} {vy:g} {req_w:.1f} {req_h:.1f}"
                    bg = find_by_id(root, "canvas-bg")
                    if bg is not None:
                        bg.attrib["width"] = f"{req_w:.1f}"
                        bg.attrib["height"] = f"{req_h:.1f}"
            rec.update({"applied": True, "created_id": f"node-{nid}", "bbox": {"x": x, "y": y, "w": w, "h": h}})

        elif op == "add_edge":
            layer_id = str(op_item.get("parent_layer", "layer-edges"))
            layer = ensure_layer(root, layer_id)
            ed = op_item["edge"]
            eid = str(ed["id"])
            src_id = str(ed["source_node_id"])
            dst_id = str(ed["target_node_id"])
            src_g = find_by_id(root, src_id)
            dst_g = find_by_id(root, dst_id)
            if src_g is None or dst_g is None:
                rec["error"] = f"Endpoint node not found: {src_id} -> {dst_id}"
            else:
                b1 = get_node_bbox(src_g) or (0, 0, 120, 50)
                b2 = get_node_bbox(dst_g) or (200, 0, 120, 50)
                c1x, c1y = b1[0] + b1[2] / 2.0, b1[1] + b1[3] / 2.0
                c2x, c2y = b2[0] + b2[2] / 2.0, b2[1] + b2[3] / 2.0
                if b1[0] + b1[2] < b2[0]:
                    x1, y1 = b1[0] + b1[2], c1y
                    x2, y2 = b2[0], c2y
                elif b2[0] + b2[2] < b1[0]:
                    x1, y1 = b1[0], c1y
                    x2, y2 = b2[0] + b2[2], c2y
                elif c1y > c2y:
                    x1, y1 = c1x, b1[1]
                    x2, y2 = c2x, b2[1] + b2[3]
                else:
                    x1, y1 = c1x, b1[1] + b1[3]
                    x2, y2 = c2x, b2[1]

                rel = str(ed.get("relation", "causality"))
                rst = relation_styles.get(rel, {"stroke": "#1F2937", "stroke_width": 1.6, "marker_end": "arrow-solid"})
                stroke = str(rst.get("stroke", "#1F2937"))
                g = ET.SubElement(
                    layer,
                    tag("g"),
                    {
                        "id": f"edge-{eid}",
                        "data-edge-id": eid,
                        "data-source": src_id.removeprefix("node-"),
                        "data-target": dst_id.removeprefix("node-"),
                        "data-relation": rel,
                        "data-verification": str(ed.get("verification", "verified")),
                        "data-source-ref": str(ed.get("source_ref", src_ref)),
                    },
                )
                pattr = {
                    "id": f"edge-{eid}-path",
                    "d": f"M {x1:.1f},{y1:.1f} L {x2:.1f},{y2:.1f}",
                    "fill": "none",
                    "stroke": stroke,
                    "stroke-width": str(rst.get("stroke_width", 1.6)),
                    "stroke-linecap": "round",
                }
                if rst.get("dasharray"):
                    pattr["stroke-dasharray"] = str(rst["dasharray"])
                if rst.get("marker_end"):
                    pattr["marker-end"] = f"url(#{rst['marker_end']})"
                if rst.get("marker_start"):
                    pattr["marker-start"] = f"url(#{rst['marker_start']})"
                ET.SubElement(g, tag("path"), pattr)
                elabel = str(ed.get("label", "")).strip()
                if elabel:
                    lx, ly = (x1 + x2) / 2.0, (y1 + y2) / 2.0
                    ew = len(elabel) * 6.0 + 12.0
                    ET.SubElement(
                        g,
                        tag("rect"),
                        {"id": f"edge-{eid}-label-bg", "x": f"{lx - ew / 2:.1f}", "y": f"{ly - 8:.1f}", "width": f"{ew:.1f}", "height": "16", "rx": "4", "ry": "4", "fill": "#FFFFFF", "fill-opacity": "0.94", "stroke": stroke, "stroke-opacity": "0.3", "stroke-width": "0.7"},
                    )
                    lt = ET.SubElement(
                        g,
                        tag("text"),
                        {"id": f"edge-{eid}-label", "x": f"{lx:.1f}", "y": f"{ly + 3.2:.1f}", "text-anchor": "middle", "font-family": font_family, "font-size": "9.5", "fill": stroke},
                    )
                    lt.text = elabel
                rec.update({"applied": True, "created_id": f"edge-{eid}", "relation": rel})

        elif op == "delete_element":
            tid = str(op_item["target_id"])
            elem = find_by_id(root, tid)
            if elem is None:
                rec["error"] = f"target_id not found: {tid}"
            else:
                parent = find_parent(root, elem)
                if parent is not None:
                    parent.remove(elem)
                    rec.update({"applied": True, "deleted_id": tid})
                else:
                    rec["error"] = f"cannot delete root element: {tid}"

        elif op == "replace_text":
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

        elif op == "recolor":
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

        elif op == "sync_legend":
            res = sync_legend(root, presets_cfg)
            rec.update({"applied": bool(res.get("synced")), "detail": res})
        else:
            rec["error"] = f"Unsupported op: {op}"

        records.append(rec)
    return records


def main() -> int:
    parser = argparse.ArgumentParser(description="Apply source-preserving DOM patch operations to an editable SVG (own or third-party).")
    parser.add_argument("--in-svg", required=True, help="Existing editable SVG path")
    parser.add_argument("--patch", help="Optional path to edit_patch.json")
    parser.add_argument("--text-replace", action="append", default=[], help="Content text replacement 'Old=New' for ID-less external SVGs (repeatable)")
    parser.add_argument("--color-map", action="append", default=[], help="Global hex color replacement '#old=#new' (repeatable)")
    parser.add_argument("--out-svg", required=True, help="Patched SVG output path")
    parser.add_argument("--out-pdf", help="Optional re-exported vector PDF path")
    parser.add_argument("--out-png", help="Optional re-exported >=300 DPI PNG path")
    parser.add_argument("--dpi", type=int, default=300, help="Raster DPI for --out-png")
    parser.add_argument("--out-changes", help="Optional change_records.json output path")
    parser.add_argument("--presets", default=str(DEFAULT_PRESETS_PATH), help="Path to journal_export_presets.json")
    args = parser.parse_args()

    in_svg = Path(args.in_svg)
    presets_path = Path(args.presets)
    if not in_svg.exists():
        print(json.dumps({"ok": False, "error": f"Input SVG not found: {in_svg}"}), file=sys.stderr)
        return 1

    patch: dict[str, Any] = {"edit_reason": "cli_edit", "operations": []}
    if args.patch:
        patch_path = Path(args.patch)
        if not patch_path.exists():
            print(json.dumps({"ok": False, "error": f"Patch file not found: {patch_path}"}), file=sys.stderr)
            return 1
        patch = json.loads(patch_path.read_text(encoding="utf-8-sig"))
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
    presets_cfg = json.loads(presets_path.read_text(encoding="utf-8-sig")) if presets_path.exists() else {}

    records = apply_patch(root, patch, presets_cfg)
    geom_after = compute_geometry_sha256(root)
    out_svg = Path(args.out_svg)
    out_svg.parent.mkdir(parents=True, exist_ok=True)
    xml_str = ET.tostring(root, encoding="unicode")
    out_svg.write_text(xml_str + "\n", encoding="utf-8")

    exp = _reexport_svg(out_svg, Path(args.out_pdf) if args.out_pdf else None, Path(args.out_png) if args.out_png else None, args.dpi) if (args.out_pdf or args.out_png) else {}

    payload = {
        "ok": all(r.get("applied") for r in records),
        "in_svg": str(in_svg),
        "out_svg": str(out_svg),
        "edit_reason": patch.get("edit_reason", ""),
        "geometry_sha256_before": geom_before,
        "geometry_sha256_after": geom_after,
        "geometry_invariant_verified": geom_before == geom_after,
        "operations_total": len(records),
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
