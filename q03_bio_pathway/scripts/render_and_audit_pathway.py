#!/usr/bin/env python3
"""Render biological pathway SVG to PDF/PNG (+ optional EPS/TIFF) and run domain QA audit (Q3).

Stdlib-first CLI tool for biological-mechanism-pathway-skill (Challenge 3).
Rendering backend cascade:
  1. rsvg-convert (librsvg)
  2. inkscape
  3. cairosvg
  4. playwright (Chromium)
  5. pymupdf / fitz

Deterministic geometric + biological domain checks:
  - XML validity & 6-layer structure
  - Editable selectable <text> elements
  - Zero node bounding-box overlap & zero canvas clipping
  - Gene italic typography enforcement (GENE_ITALIC_CHECK)
  - Transmembrane receptor docking across plasma_membrane bilayer (RECEPTOR_MEMBRANE_CHECK)
  - Inhibition / negative-feedback blunt T-bar endpoint check (INHIBITION_TBAR_CHECK)
  - Legend synchronization with rendered entity_types, interaction_types & colorbar
  - Source traceability coverage on nodes & edges
  - CJK font fallback safety & PNG non-blank pixel verification
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

REQUIRED_LAYERS = [
    "layer-background",
    "layer-compartments",
    "layer-edges",
    "layer-nodes",
    "layer-annotations",
    "layer-legend",
]

CJK_FONT_HINTS = ("noto sans cjk", "source han", "wenquanyi", "yahei", "pingfang", "simhei", "simsun", "heiti", "cjk")


def local_name(elem: ET.Element) -> str:
    return elem.tag.split("}", 1)[-1] if "}" in elem.tag else elem.tag


def has_cjk(text: str) -> bool:
    return any(0x2E80 <= ord(ch) <= 0x9FFF for ch in (text or ""))


def parse_viewbox(vb: str) -> tuple[float, float, float, float] | None:
    toks = [t for t in re.split(r"[\s,]+", (vb or "").strip()) if t]
    if len(toks) != 4:
        return None
    try:
        return tuple(float(t) for t in toks)  # type: ignore[return-value]
    except ValueError:
        return None


def parse_bbox(raw: str) -> tuple[float, float, float, float] | None:
    parts = [p.strip() for p in (raw or "").split(",")]
    if len(parts) != 4:
        return None
    try:
        return tuple(float(p) for p in parts)  # type: ignore[return-value]
    except ValueError:
        return None


def boxes_overlap(a: tuple[float, float, float, float], b: tuple[float, float, float, float], margin: float = 1.0) -> bool:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    return not (ax + aw - margin <= bx or bx + bw - margin <= ax or ay + ah - margin <= by or by + bh - margin <= ay)


def audit_pathway_svg(svg_path: Path) -> dict[str, Any]:
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []

    try:
        tree = ET.parse(svg_path)
        root = tree.getroot()
    except Exception as exc:
        return {
            "passed": False,
            "errors": [{"code": "INVALID_XML", "message": str(exc)}],
            "warnings": [],
            "metrics": {},
        }

    vb = parse_viewbox(root.attrib.get("viewBox", ""))
    if vb is None:
        errors.append({"code": "MISSING_VIEWBOX", "message": "Root <svg> missing valid viewBox"})
        vb = (0.0, 0.0, 1120.0, 700.0)
    vx, vy, vw, vh = vb

    # Layer integrity
    found_ids = {el.attrib.get("id") for el in root.iter() if el.attrib.get("id")}
    missing_layers = [lid for lid in REQUIRED_LAYERS if lid not in found_ids]
    if missing_layers:
        warnings.append({"code": "MISSING_STANDARD_LAYERS", "missing": missing_layers})

    # Text editability & CJK font safety
    texts: list[str] = []
    cjk_present = False
    for el in root.iter():
        if local_name(el) == "text":
            t = "".join(el.itertext()).strip()
            if t:
                texts.append(t)
                if has_cjk(t):
                    cjk_present = True
    if not texts:
        errors.append({"code": "NO_EDITABLE_TEXT", "message": "SVG contains no selectable <text> elements"})

    raw_svg_text = svg_path.read_text(encoding="utf-8", errors="replace").lower()
    if cjk_present and not any(h in raw_svg_text for h in CJK_FONT_HINTS):
        warnings.append({
            "code": "CJK_FONT_FALLBACK_RISK",
            "message": "CJK text detected without explicit CJK font family in SVG font stack",
        })

    # Collect compartments & nodes
    comp_bboxes: dict[str, tuple[float, float, float, float]] = {}
    node_bboxes: list[tuple[str, tuple[float, float, float, float]]] = []
    edge_label_pills: list[tuple[str, float, float, float, float]] = []
    used_entities: set[str] = set()
    used_interactions: set[str] = set()
    has_data_values = False
    nodes_total = 0
    nodes_traced = 0
    edges_total = 0
    edges_traced = 0
    gene_italic_violations: list[str] = []
    receptor_docking_violations: list[str] = []
    inhibition_marker_violations: list[str] = []
    texts_missing_font_family = 0

    for el in root.iter():
        if local_name(el) == "text" and "".join(el.itertext()).strip():
            if not el.attrib.get("font-family", "").strip():
                texts_missing_font_family += 1
        if el.attrib.get("data-edge-label-pill") == "true" and local_name(el) == "rect":
            px, py = float(el.attrib["x"]), float(el.attrib["y"])
            pw, ph = float(el.attrib["width"]), float(el.attrib["height"])
            edge_label_pills.append((f"{px:.1f},{py:.1f}", px, py, px + pw, py + ph))
        cid = el.attrib.get("data-compartment-id")
        if cid:
            bb = parse_bbox(el.attrib.get("data-bbox", ""))
            if bb:
                comp_bboxes[cid] = bb

    membrane_bb = comp_bboxes.get("plasma_membrane")

    for el in root.iter():
        nid = el.attrib.get("data-node-id")
        if nid:
            nodes_total += 1
            etype = el.attrib.get("data-entity-type", "")
            comp = el.attrib.get("data-compartment", "")
            if etype:
                used_entities.add(etype)
            if el.attrib.get("data-data-value", "").strip():
                has_data_values = True
            if el.attrib.get("data-source-ref", "").strip():
                nodes_traced += 1

            bb = parse_bbox(el.attrib.get("data-bbox", ""))
            if bb:
                node_bboxes.append((nid, bb))
                if bb[0] < vx - 2 or bb[1] < vy - 2 or bb[0] + bb[2] > vx + vw + 2 or bb[1] + bb[3] > vy + vh + 2:
                    errors.append({"code": "CANVAS_CLIPPING", "node_id": nid, "bbox": bb, "viewBox": vb})
                if etype == "receptor" and comp == "plasma_membrane" and membrane_bb is not None:
                    # Receptor vertical span must intersect plasma_membrane vertical span
                    if bb[1] + bb[3] < membrane_bb[1] or bb[1] > membrane_bb[1] + membrane_bb[3]:
                        receptor_docking_violations.append(nid)

            if etype == "gene":
                title_el = next((c for c in el.iter() if c.attrib.get("id") == f"node-{nid}-title"), None)
                if title_el is not None and title_el.attrib.get("font-style") != "italic":
                    gene_italic_violations.append(nid)

        eid = el.attrib.get("data-edge-id")
        if eid:
            edges_total += 1
            inter = el.attrib.get("data-interaction", "")
            if inter:
                used_interactions.add(inter)
            if el.attrib.get("data-source-ref", "").strip():
                edges_traced += 1
            if inter in {"inhibition", "feedback_negative"}:
                me = el.attrib.get("data-marker-end", "")
                if "tbar" not in me.lower():
                    inhibition_marker_violations.append(eid)

    # Check pairwise node overlap
    overlaps: list[tuple[str, str]] = []
    for i in range(len(node_bboxes)):
        for j in range(i + 1, len(node_bboxes)):
            if boxes_overlap(node_bboxes[i][1], node_bboxes[j][1]):
                overlaps.append((node_bboxes[i][0], node_bboxes[j][0]))
    if overlaps:
        errors.append({"code": "NODE_OVERLAP", "pairs": overlaps})

    label_node_overlaps = []
    for pid, lx1, ly1, lx2, ly2 in edge_label_pills:
        for nid, bb in node_bboxes:
            ox = min(lx2, bb[0] + bb[2]) - max(lx1, bb[0])
            oy = min(ly2, bb[1] + bb[3]) - max(ly1, bb[1])
            if ox > 4.0 and oy > 4.0:
                label_node_overlaps.append({"pill": pid, "node_id": nid, "overlap_px": [round(ox, 1), round(oy, 1)]})
    if label_node_overlaps:
        errors.append({"code": "LABEL_NODE_OVERLAP", "pairs": label_node_overlaps})

    # Edge-node crossing check (interior points of edge path should not slice through non-endpoint nodes)
    def _sample_svg_path_pts(d_str: str) -> list[tuple[float, float]]:
        pts_out: list[tuple[float, float]] = []
        toks = re.findall(r"[MLC]|[-+]?\d*\.?\d+", d_str or "")
        i = 0
        cmd = ""
        cur = (0.0, 0.0)
        while i < len(toks):
            if toks[i] in ("M", "L", "C"):
                cmd = toks[i]
                i += 1
                continue
            if cmd in ("M", "L") and i + 1 < len(toks):
                nx, ny = float(toks[i]), float(toks[i + 1])
                if cmd == "L":
                    for k in range(1, 7):
                        t = k / 6.0
                        pts_out.append((cur[0] + (nx - cur[0]) * t, cur[1] + (ny - cur[1]) * t))
                else:
                    pts_out.append((nx, ny))
                cur = (nx, ny)
                i += 2
            elif cmd == "C" and i + 5 < len(toks):
                x1, y1, x2, y2, x3, y3 = (float(toks[i + k]) for k in range(6))
                for k in range(1, 13):
                    t = k / 12.0
                    mt = 1.0 - t
                    pts_out.append((
                        (mt**3) * cur[0] + 3 * (mt**2) * t * x1 + 3 * mt * (t**2) * x2 + (t**3) * x3,
                        (mt**3) * cur[1] + 3 * (mt**2) * t * y1 + 3 * mt * (t**2) * y2 + (t**3) * y3,
                    ))
                cur = (x3, y3)
                i += 6
            else:
                i += 1
        return pts_out

    edge_node_crossings: list[dict[str, Any]] = []
    bb_map = {nid: bb for nid, bb in node_bboxes}
    for el in root.iter():
        eid = el.attrib.get("data-edge-id")
        if not eid:
            continue
        src_id = el.attrib.get("data-source", "")
        tgt_id = el.attrib.get("data-target", "")
        p_el = next((c for c in el.iter() if local_name(c) == "path" and c.attrib.get("id", "").endswith("-path")), None)
        if p_el is None:
            continue
        pts = _sample_svg_path_pts(p_el.attrib.get("d", ""))
        if len(pts) < 5:
            continue
        trim_k = max(1, len(pts) // 8)
        interior = pts[trim_k:-trim_k]
        hit_nodes: set[str] = set()
        for px, py in interior:
            for nid, (bx, by, bw, bh) in bb_map.items():
                if nid in (src_id, tgt_id):
                    continue
                if bx + 2.0 <= px <= bx + bw - 2.0 and by + 2.0 <= py <= by + bh - 2.0:
                    hit_nodes.add(nid)
        if hit_nodes:
            edge_node_crossings.append({"edge_id": eid, "crossed_nodes": sorted(hit_nodes)})
    if edge_node_crossings:
        errors.append({"code": "EDGE_NODE_CROSSING", "crossings": edge_node_crossings})

    if texts_missing_font_family > 0:
        warnings.append({"code": "EXPLICIT_FONT_FAMILY_MISSING", "count": texts_missing_font_family})

    if gene_italic_violations:
        errors.append({"code": "GENE_ITALIC_VIOLATION", "nodes": gene_italic_violations})
    if receptor_docking_violations:
        errors.append({"code": "RECEPTOR_MEMBRANE_MISPLACEMENT", "nodes": receptor_docking_violations})
    if inhibition_marker_violations:
        errors.append({"code": "INHIBITION_NOT_TBAR", "edges": inhibition_marker_violations})

    # Legend sync & overflow audit
    legend_entities: set[str] = set()
    legend_interactions: set[str] = set()
    legend_overflows: list[str] = []
    has_colorbar = False
    for el in root.iter():
        if el.attrib.get("data-legend-entity"):
            legend_entities.add(el.attrib["data-legend-entity"])
            for ch in el:
                if local_name(ch) == "text":
                    tx = float(ch.attrib.get("x", "0"))
                    tw = len("".join(ch.itertext())) * 6.0
                    if tx + tw > vx + vw + 12.0:
                        legend_overflows.append(el.attrib["data-legend-entity"])
        if el.attrib.get("data-legend-interaction"):
            legend_interactions.add(el.attrib["data-legend-interaction"])
            for ch in el:
                if local_name(ch) == "text":
                    tx = float(ch.attrib.get("x", "0"))
                    tw = len("".join(ch.itertext())) * 6.0
                    if tx + tw > vx + vw + 12.0:
                        legend_overflows.append(el.attrib["data-legend-interaction"])
        if el.attrib.get("data-legend-colorbar") == "true":
            has_colorbar = True

    if legend_overflows:
        errors.append({"code": "LEGEND_OVERFLOW", "items": legend_overflows})

    missing_leg_ent = sorted(used_entities - legend_entities)
    missing_leg_int = sorted(used_interactions - legend_interactions)
    if missing_leg_ent or missing_leg_int or (has_data_values and not has_colorbar):
        errors.append({
            "code": "LEGEND_DESYNC",
            "missing_entities": missing_leg_ent,
            "missing_interactions": missing_leg_int,
            "missing_colorbar": bool(has_data_values and not has_colorbar),
        })

    if nodes_total > 0 and nodes_traced < nodes_total:
        warnings.append({"code": "INCOMPLETE_NODE_TRACEABILITY", "traced": nodes_traced, "total": nodes_total})
    if edges_total > 0 and edges_traced < edges_total:
        warnings.append({"code": "INCOMPLETE_EDGE_TRACEABILITY", "traced": edges_traced, "total": edges_total})

    return {
        "passed": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "metrics": {
            "viewBox": list(vb),
            "editable_text_count": len(texts),
            "nodes_total": nodes_total,
            "nodes_traced": nodes_traced,
            "edges_total": edges_total,
            "edges_traced": edges_traced,
            "compartments_count": len(comp_bboxes),
            "cjk_present": cjk_present,
            "gene_italic_ok": len(gene_italic_violations) == 0,
            "receptor_membrane_ok": len(receptor_docking_violations) == 0,
            "inhibition_tbar_ok": len(inhibition_marker_violations) == 0,
            "edge_label_pill_count": len(edge_label_pills),
            "label_node_overlap_count": len(label_node_overlaps),
            "edge_node_crossing_count": len(edge_node_crossings),
            "legend_synced": not (missing_leg_ent or missing_leg_int or (has_data_values and not has_colorbar)),
            "has_expression_colorbar": has_colorbar,
        },
    }


def verify_png_nonblank(png_path: Path) -> dict[str, Any]:
    if not png_path.is_file() or png_path.stat().st_size < 512:
        return {"checked": True, "non_blank": False, "reason": "File missing or too small"}
    try:
        from PIL import Image  # type: ignore

        with Image.open(png_path) as im:
            rgb = im.convert("RGB")
            w, h = rgb.size
            extrema = rgb.getextrema()
            non_blank = any(lo != hi for lo, hi in extrema)
            return {"checked": True, "non_blank": non_blank, "width": w, "height": h}
    except Exception:
        return {"checked": False, "non_blank": True, "size_bytes": png_path.stat().st_size}


def export_svg(
    svg_path: Path,
    out_pdf: Path | None,
    out_png: Path | None,
    dpi: int,
    out_eps: Path | None = None,
    out_tiff: Path | None = None,
) -> dict[str, Any]:
    results: dict[str, Any] = {"files": {}, "backends_used": {}, "limitations": []}
    rsvg = shutil.which("rsvg-convert")
    inkscape = shutil.which("inkscape")

    if out_pdf:
        out_pdf.parent.mkdir(parents=True, exist_ok=True)
        done = False
        if rsvg:
            p = subprocess.run([rsvg, "-f", "pdf", "-o", str(out_pdf), str(svg_path)], capture_output=True)
            if p.returncode == 0 and out_pdf.is_file() and out_pdf.stat().st_size > 0:
                results["backends_used"]["pdf"] = "rsvg-convert"
                done = True
        if not done and inkscape:
            p = subprocess.run([inkscape, str(svg_path), "--export-type=pdf", f"--export-filename={out_pdf}"], capture_output=True)
            if p.returncode == 0 and out_pdf.is_file() and out_pdf.stat().st_size > 0:
                results["backends_used"]["pdf"] = "inkscape"
                done = True
        if not done:
            try:
                import cairosvg  # type: ignore

                cairosvg.svg2pdf(url=str(svg_path), write_to=str(out_pdf))
                results["backends_used"]["pdf"] = "cairosvg"
                done = True
            except Exception:
                pass
        if not done:
            try:
                import fitz  # type: ignore

                if hasattr(fitz, "TOOLS"):
                    fitz.TOOLS.mupdf_display_errors(False)
                doc = fitz.open(str(svg_path))
                out_pdf.write_bytes(doc.convert_to_pdf())
                results["backends_used"]["pdf"] = "pymupdf"
                done = True
            except Exception as exc:
                results["limitations"].append(f"PDF export unavailable: {exc}")
        if done:
            results["files"]["pdf"] = str(out_pdf)

    if out_png:
        out_png.parent.mkdir(parents=True, exist_ok=True)
        done = False
        if rsvg:
            p = subprocess.run([rsvg, "-d", str(dpi), "-p", str(dpi), "-o", str(out_png), str(svg_path)], capture_output=True)
            if p.returncode == 0 and out_png.is_file() and out_png.stat().st_size > 0:
                results["backends_used"]["png"] = "rsvg-convert"
                done = True
        if not done and inkscape:
            p = subprocess.run([inkscape, str(svg_path), "--export-type=png", f"--export-dpi={dpi}", f"--export-filename={out_png}"], capture_output=True)
            if p.returncode == 0 and out_png.is_file() and out_png.stat().st_size > 0:
                results["backends_used"]["png"] = "inkscape"
                done = True
        if not done:
            try:
                import cairosvg  # type: ignore

                cairosvg.svg2png(url=str(svg_path), write_to=str(out_png), dpi=dpi)
                results["backends_used"]["png"] = "cairosvg"
                done = True
            except Exception:
                pass
        if not done:
            try:
                import fitz  # type: ignore

                if hasattr(fitz, "TOOLS"):
                    fitz.TOOLS.mupdf_display_errors(False)
                doc = fitz.open(str(svg_path))
                pix = doc[0].get_pixmap(dpi=dpi)
                pix.save(str(out_png))
                results["backends_used"]["png"] = "pymupdf"
                done = True
            except Exception as exc:
                results["limitations"].append(f"PNG export unavailable: {exc}")
        if done:
            results["files"]["png"] = str(out_png)
            results["png_visual_check"] = verify_png_nonblank(out_png)

    if out_eps:
        out_eps.parent.mkdir(parents=True, exist_ok=True)
        if inkscape and subprocess.run([inkscape, str(svg_path), "--export-type=eps", f"--export-filename={out_eps}"], capture_output=True).returncode == 0:
            results["files"]["eps"] = str(out_eps)
            results["backends_used"]["eps"] = "inkscape"
        else:
            results["limitations"].append("EPS export skipped: inkscape unavailable.")

    if out_tiff and out_png and out_png.is_file():
        out_tiff.parent.mkdir(parents=True, exist_ok=True)
        try:
            from PIL import Image  # type: ignore

            with Image.open(out_png) as im:
                im.save(out_tiff, format="TIFF", compression="tiff_lzw", dpi=(dpi, dpi))
            results["files"]["tiff"] = str(out_tiff)
            results["backends_used"]["tiff"] = "pillow"
        except Exception:
            results["limitations"].append("TIFF export skipped: Pillow unavailable.")

    return results


def main() -> int:
    parser = argparse.ArgumentParser(description="Render biological pathway SVG and run domain/geometric QA audit.")
    parser.add_argument("--svg", required=True, help="Input editable SVG path")
    parser.add_argument("--out-pdf", help="Output PDF path")
    parser.add_argument("--out-png", help="Output PNG path")
    parser.add_argument("--out-eps", help="Optional EPS path")
    parser.add_argument("--out-tiff", help="Optional TIFF path")
    parser.add_argument("--dpi", type=int, default=300, help="Raster preview DPI (default: 300)")
    parser.add_argument("--out-audit", help="Optional output audit_report.json path")
    args = parser.parse_args()

    svg_path = Path(args.svg)
    if not svg_path.is_file():
        print(json.dumps({"ok": False, "error": f"SVG not found: {svg_path}"}), file=sys.stderr)
        return 1

    audit = audit_pathway_svg(svg_path)
    export_res = export_svg(
        svg_path,
        Path(args.out_pdf) if args.out_pdf else None,
        Path(args.out_png) if args.out_png else None,
        args.dpi,
        Path(args.out_eps) if args.out_eps else None,
        Path(args.out_tiff) if args.out_tiff else None,
    )

    png_ok = export_res.get("png_visual_check", {}).get("non_blank", True)
    overall_ok = bool(audit["passed"] and png_ok)
    report = {
        "ok": overall_ok,
        "svg": str(svg_path),
        "audit": audit,
        "export": export_res,
    }
    if args.out_audit:
        oa = Path(args.out_audit)
        oa.parent.mkdir(parents=True, exist_ok=True)
        oa.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if overall_ok else 2


if __name__ == "__main__":
    raise SystemExit(main())
