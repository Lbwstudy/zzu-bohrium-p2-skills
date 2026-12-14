#!/usr/bin/env python3
"""Render editable SVG to PDF/PNG (+ optional EPS/TIFF) and run deterministic QA audit.

Stdlib-first CLI tool for scientific-schematic-skill (Challenge 1).
Automatically selects the highest-fidelity installed SVG rendering backend:
  1. rsvg-convert (librsvg)
  2. inkscape
  3. cairosvg (Python)
  4. playwright (Chromium headless browser)
  5. pymupdf / fitz (native MuPDF SVG engine)
Performs comprehensive SVG geometry, typography, CJK font safety, legend sync,
layer integrity, and source-traceability checks.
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
    "layer-containers",
    "layer-edges",
    "layer-nodes",
    "layer-annotations",
    "layer-legend",
]

CJK_FONT_HINTS = ("noto sans cjk", "source han", "wenquanyi", "yahei", "pingfang", "simhei", "simsun", "heiti", "songti", "cjk")


def local_name(elem: ET.Element) -> str:
    return elem.tag.split("}", 1)[-1] if "}" in elem.tag else elem.tag


def has_cjk(text: str) -> bool:
    return any(0x2E80 <= ord(ch) <= 0x9FFF for ch in (text or ""))


def parse_viewbox(vb: str) -> tuple[float, float, float, float] | None:
    toks = [t for t in re.split(r"[\s,]+", (vb or "").strip()) if t]
    if len(toks) != 4:
        return None
    try:
        return tuple(float(x) for x in toks)  # type: ignore[return-value]
    except ValueError:
        return None


def parse_translate(tf: str) -> tuple[float, float]:
    if not tf:
        return 0.0, 0.0
    dx, dy = 0.0, 0.0
    for m in re.finditer(r"translate\(\s*([\-0-9.]+)(?:[\s,]+([\-0-9.]+))?\s*\)", tf):
        dx += float(m.group(1))
        dy += float(m.group(2) or 0.0)
    return dx, dy


def audit_svg(svg_path: Path) -> dict[str, Any]:
    issues: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []

    try:
        tree = ET.parse(svg_path)
        root = tree.getroot()
    except ET.ParseError as exc:
        return {"passed": False, "issues": [{"code": "XML_PARSE_ERROR", "message": str(exc)}], "warnings": []}

    vb = parse_viewbox(root.attrib.get("viewBox", ""))
    if vb is None:
        issues.append({"code": "MISSING_VIEWBOX", "message": "Root <svg> missing valid viewBox."})
        vb = (0.0, 0.0, 1000.0, 600.0)
    vx, vy, vw, vh = vb

    present_ids = {el.attrib.get("id") for el in root.iter() if el.attrib.get("id")}
    missing_layers = [lid for lid in REQUIRED_LAYERS if lid not in present_ids]
    if missing_layers:
        warnings.append({"code": "MISSING_STANDARD_LAYERS", "layers": missing_layers})

    text_elems = [el for el in root.iter() if local_name(el) == "text"]
    if not text_elems:
        issues.append({"code": "NO_EDITABLE_TEXT", "message": "SVG has zero <text> elements; labels may be rasterized or outlined."})

    cjk_missing_font: list[str] = []
    min_font_px = 999.0
    root_ff = root.attrib.get("font-family", "").lower()
    for tel in text_elems:
        txt = "".join(tel.itertext()).strip()
        ff = (tel.attrib.get("font-family") or root_ff).lower()
        if has_cjk(txt) and not any(h in ff for h in CJK_FONT_HINTS):
            cjk_missing_font.append(tel.attrib.get("id", txt[:20]))
        fs_raw = re.sub(r"[^0-9.]", "", tel.attrib.get("font-size", ""))
        if fs_raw:
            min_font_px = min(min_font_px, float(fs_raw))

    if cjk_missing_font:
        warnings.append({"code": "CJK_FONT_FALLBACK_RISK", "elements": cjk_missing_font[:10]})
    if min_font_px < 6.5:
        warnings.append({"code": "SMALL_FONT_SIZE", "min_font_px": min_font_px})

    # Node bbox extraction, container bbox extraction, overlap check, canvas clipping check, and traceability check
    node_boxes: list[tuple[str, float, float, float, float]] = []
    node_container_map: dict[str, str] = {}
    container_boxes: list[tuple[str, float, float, float, float]] = []
    active_cats: set[str] = set()
    active_rels: set[str] = set()
    untraced_nodes: list[str] = []
    untraced_edges: list[str] = []
    uncertain_elements: list[str] = []
    inhibition_tbar_violations: list[str] = []

    for el in root.iter():
        eid = el.attrib.get("id", "")
        if el.attrib.get("data-kind") == "container":
            cid = el.attrib.get("data-entity-id", eid)
            dbb = el.attrib.get("data-bbox", "")
            parts = [p.strip() for p in dbb.split(",")] if dbb else []
            if len(parts) == 4:
                try:
                    cx, cy, cw, ch = (float(p) for p in parts)
                    container_boxes.append((cid, cx, cy, cx + cw, cy + ch))
                except ValueError:
                    pass
        elif el.attrib.get("data-entity-id") and el.attrib.get("data-kind") != "container":
            ent_id = el.attrib.get("data-entity-id", eid)
            node_container_map[ent_id] = el.attrib.get("data-container-id", "").strip()
            cat = el.attrib.get("data-category", "").strip()
            if cat:
                active_cats.add(cat)
            sref = el.attrib.get("data-source-ref", "").strip()
            if not sref or sref == "unspecified":
                untraced_nodes.append(eid)
            if el.attrib.get("data-verification") == "uncertain":
                uncertain_elements.append(eid)
            tx, ty = parse_translate(el.attrib.get("transform", ""))
            for ch in el:
                ln = local_name(ch)
                if ln == "rect" and ch.attrib.get("id", "").endswith("-shape"):
                    x = float(ch.attrib.get("x", 0)) + tx
                    y = float(ch.attrib.get("y", 0)) + ty
                    w = float(ch.attrib.get("width", 0))
                    h = float(ch.attrib.get("height", 0))
                    node_boxes.append((ent_id, x, y, x + w, y + h))
                    break
                if ln == "polygon" and ch.attrib.get("id", "").endswith("-shape"):
                    pts = [tuple(map(float, tok.split(","))) for tok in ch.attrib.get("points", "").split() if "," in tok]
                    if pts:
                        xs = [p[0] + tx for p in pts]
                        ys = [p[1] + ty for p in pts]
                        node_boxes.append((ent_id, min(xs), min(ys), max(xs), max(ys)))
                    break
        elif el.attrib.get("data-edge-id"):
            rel = el.attrib.get("data-relation", "").strip()
            if rel:
                active_rels.add(rel)
            if rel == "inhibition":
                me = el.attrib.get("data-marker-end", "")
                has_line_term = any(local_name(sub) == "line" for sub in el)
                has_tbar_ref = "tbar-inhibition" in me or any("tbar-inhibition" in (sub.attrib.get("marker-end", "")) for sub in el)
                if not (has_line_term or has_tbar_ref):
                    inhibition_tbar_violations.append(eid)
            sref = el.attrib.get("data-source-ref", "").strip()
            if not sref or sref == "unspecified":
                untraced_edges.append(eid)
            if el.attrib.get("data-verification") == "uncertain" or rel == "uncertain":
                uncertain_elements.append(eid)

    # Check pairwise node overlap
    overlaps: list[dict[str, Any]] = []
    for i in range(len(node_boxes)):
        id1, x1a, y1a, x1b, y1b = node_boxes[i]
        for j in range(i + 1, len(node_boxes)):
            id2, x2a, y2a, x2b, y2b = node_boxes[j]
            ox = min(x1b, x2b) - max(x1a, x2a)
            oy = min(y1b, y2b) - max(y1a, y2a)
            if ox > 2.0 and oy > 2.0:
                overlaps.append({"a": id1, "b": id2, "overlap_px": [round(ox, 1), round(oy, 1)]})
    if overlaps:
        issues.append({"code": "NODE_OVERLAP", "pairs": overlaps})

    # Check container-vs-external-node collisions (skipping true members & parent containers)
    cont_collisions: list[dict[str, Any]] = []
    cont_map = {c[0]: c for c in container_boxes}
    for nid, nxa, nya, nxb, nyb in node_boxes:
        ncid = node_container_map.get(nid, "")
        for cid, cxa, cya, cxb, cyb in container_boxes:
            if cid == ncid:
                continue
            # If node's container is geometrically inside cid (ancestor container), skip
            if ncid in cont_map:
                _, mxa, mya, mxb, myb = cont_map[ncid]
                if mxa >= cxa - 1.0 and mya >= cya - 1.0 and mxb <= cxb + 1.0 and myb <= cyb + 1.0:
                    continue
            ox = min(nxb, cxb) - max(nxa, cxa)
            oy = min(nyb, cyb) - max(nya, cya)
            if ox > 2.0 and oy > 2.0:
                cont_collisions.append({"node": nid, "container": cid, "overlap_px": [round(ox, 1), round(oy, 1)]})
    if cont_collisions:
        issues.append({"code": "CONTAINER_NODE_COLLISION", "pairs": cont_collisions})

    if inhibition_tbar_violations:
        issues.append({"code": "INHIBITION_NOT_TBAR", "edges": inhibition_tbar_violations})

    # Check canvas boundary clipping
    clipped: list[str] = []
    for nid, xa, ya, xb, yb in node_boxes:
        if xa < vx - 1.0 or ya < vy - 1.0 or xb > vx + vw + 1.0 or yb > vy + vh + 1.0:
            clipped.append(nid)
    if clipped:
        issues.append({"code": "CANVAS_CLIPPING", "elements": clipped})

    # Check legend synchronization
    legend_cats = {el.attrib.get("data-legend-cat") for el in root.iter() if el.attrib.get("data-legend-cat")}
    legend_rels = {el.attrib.get("data-legend-rel") for el in root.iter() if el.attrib.get("data-legend-rel")}
    missing_leg_cats = sorted(active_cats - legend_cats)
    missing_leg_rels = sorted(active_rels - legend_rels)
    if missing_leg_cats or missing_leg_rels:
        issues.append({
            "code": "LEGEND_DESYNC",
            "missing_categories_in_legend": missing_leg_cats,
            "missing_relations_in_legend": missing_leg_rels,
        })

    if untraced_nodes or untraced_edges:
        warnings.append({"code": "MISSING_SOURCE_REF", "nodes": untraced_nodes, "edges": untraced_edges})

    return {
        "passed": len(issues) == 0,
        "viewBox": list(vb),
        "text_element_count": len(text_elems),
        "node_count": len(node_boxes),
        "active_categories": sorted(active_cats),
        "active_relations": sorted(active_rels),
        "legend_categories": sorted(legend_cats),
        "legend_relations": sorted(legend_rels),
        "uncertain_elements": uncertain_elements,
        "issues": issues,
        "warnings": warnings,
    }


def export_svg(svg_path: Path, out_pdf: Path | None, out_png: Path | None, dpi: int, out_eps: Path | None = None, out_tiff: Path | None = None) -> dict[str, Any]:
    results: dict[str, Any] = {"backends_used": {}, "artifacts": {}, "limitations": []}

    # 1. Export PDF
    if out_pdf:
        out_pdf.parent.mkdir(parents=True, exist_ok=True)
        pdf_done = False
        if shutil.which("rsvg-convert"):
            p = subprocess.run(["rsvg-convert", "-f", "pdf", "-o", str(out_pdf), str(svg_path)], capture_output=True, text=True)
            if p.returncode == 0 and out_pdf.exists() and out_pdf.stat().st_size > 0:
                results["backends_used"]["pdf"] = "rsvg-convert"
                pdf_done = True
        if not pdf_done and shutil.which("inkscape"):
            p = subprocess.run(["inkscape", str(svg_path), f"--export-filename={out_pdf}"], capture_output=True, text=True)
            if p.returncode == 0 and out_pdf.exists() and out_pdf.stat().st_size > 0:
                results["backends_used"]["pdf"] = "inkscape"
                pdf_done = True
        if not pdf_done:
            try:
                import cairosvg  # type: ignore

                cairosvg.svg2pdf(url=str(svg_path), write_to=str(out_pdf))
                if out_pdf.exists() and out_pdf.stat().st_size > 0:
                    results["backends_used"]["pdf"] = "cairosvg"
                    pdf_done = True
            except Exception:
                pass
        if not pdf_done:
            try:
                import pymupdf  # type: ignore

                doc = pymupdf.open(str(svg_path))
                pdf_bytes = doc.convert_to_pdf()
                out_pdf.write_bytes(pdf_bytes)
                doc.close()
                if out_pdf.exists() and out_pdf.stat().st_size > 0:
                    results["backends_used"]["pdf"] = "pymupdf"
                    pdf_done = True
            except Exception as exc:
                results["limitations"].append(f"PDF export fallback error: {exc}")
        if pdf_done:
            results["artifacts"]["pdf"] = {"path": str(out_pdf), "bytes": out_pdf.stat().st_size}
        else:
            results["limitations"].append("No working SVG->PDF backend available.")

    # 2. Export PNG
    if out_png:
        out_png.parent.mkdir(parents=True, exist_ok=True)
        png_done = False
        if shutil.which("rsvg-convert"):
            p = subprocess.run(["rsvg-convert", "-f", "png", "-d", str(dpi), "-p", str(dpi), "-o", str(out_png), str(svg_path)], capture_output=True, text=True)
            if p.returncode == 0 and out_png.exists() and out_png.stat().st_size > 0:
                results["backends_used"]["png"] = "rsvg-convert"
                png_done = True
        if not png_done and shutil.which("inkscape"):
            p = subprocess.run(["inkscape", str(svg_path), f"--export-dpi={dpi}", f"--export-filename={out_png}"], capture_output=True, text=True)
            if p.returncode == 0 and out_png.exists() and out_png.stat().st_size > 0:
                results["backends_used"]["png"] = "inkscape"
                png_done = True
        if not png_done:
            try:
                import cairosvg  # type: ignore

                cairosvg.svg2png(url=str(svg_path), write_to=str(out_png), dpi=dpi)
                if out_png.exists() and out_png.stat().st_size > 0:
                    results["backends_used"]["png"] = "cairosvg"
                    png_done = True
            except Exception:
                pass
        if not png_done:
            try:
                import pymupdf  # type: ignore

                doc = pymupdf.open(str(svg_path))
                pix = doc[0].get_pixmap(dpi=dpi, alpha=False)
                pix.save(str(out_png))
                w_px, h_px = pix.width, pix.height
                doc.close()
                if out_png.exists() and out_png.stat().st_size > 0:
                    results["backends_used"]["png"] = "pymupdf"
                    results["artifacts"]["png_dimensions"] = [w_px, h_px]
                    png_done = True
            except Exception as exc:
                results["limitations"].append(f"PNG export fallback error: {exc}")
        if png_done:
            png_meta: dict[str, Any] = {"path": str(out_png), "bytes": out_png.stat().st_size, "dpi": dpi}
            try:
                from PIL import Image, ImageStat  # type: ignore
                with Image.open(out_png) as im:
                    st = ImageStat.Stat(im.convert("RGB"))
                    png_meta["width_px"], png_meta["height_px"] = im.size
                    png_meta["non_blank"] = max(st.stddev) > 2.0
            except Exception:
                pass
            results["artifacts"]["png"] = png_meta
        else:
            results["limitations"].append("No working SVG->PNG backend available.")

    # 3. Optional EPS / TIFF
    if out_eps:
        if shutil.which("inkscape"):
            out_eps.parent.mkdir(parents=True, exist_ok=True)
            p = subprocess.run(["inkscape", str(svg_path), f"--export-filename={out_eps}"], capture_output=True, text=True)
            if p.returncode == 0 and out_eps.exists():
                results["backends_used"]["eps"] = "inkscape"
                results["artifacts"]["eps"] = {"path": str(out_eps), "bytes": out_eps.stat().st_size}
        elif out_pdf and out_pdf.exists() and shutil.which("pdftops"):
            out_eps.parent.mkdir(parents=True, exist_ok=True)
            p = subprocess.run(["pdftops", "-eps", str(out_pdf), str(out_eps)], capture_output=True, text=True)
            if p.returncode == 0 and out_eps.exists():
                results["backends_used"]["eps"] = "pdftops"
                results["artifacts"]["eps"] = {"path": str(out_eps), "bytes": out_eps.stat().st_size}
        else:
            results["limitations"].append("EPS export skipped: neither inkscape nor pdftops available.")

    if out_tiff and out_png and out_png.exists():
        try:
            from PIL import Image  # type: ignore

            out_tiff.parent.mkdir(parents=True, exist_ok=True)
            im = Image.open(out_png)
            im.save(out_tiff, compression="tiff_lzw", dpi=(dpi, dpi))
            results["backends_used"]["tiff"] = "PIL"
            results["artifacts"]["tiff"] = {"path": str(out_tiff), "bytes": out_tiff.stat().st_size, "dpi": dpi}
        except Exception:
            results["limitations"].append("TIFF export skipped: Pillow not installed.")

    return results


def main() -> int:
    parser = argparse.ArgumentParser(description="Render SVG to PDF/PNG and run deterministic quality audit.")
    parser.add_argument("--svg", required=True, help="Input editable SVG path")
    parser.add_argument("--out-pdf", help="Output PDF path")
    parser.add_argument("--out-png", help="Output PNG path")
    parser.add_argument("--out-eps", help="Optional output EPS path")
    parser.add_argument("--out-tiff", help="Optional output TIFF path")
    parser.add_argument("--dpi", type=int, default=300, help="Raster preview DPI (default: 300)")
    parser.add_argument("--out-audit", help="Optional audit_report.json path")
    args = parser.parse_args()

    svg_path = Path(args.svg)
    if not svg_path.exists():
        print(json.dumps({"ok": False, "error": f"SVG not found: {svg_path}"}), file=sys.stderr)
        return 1

    audit = audit_svg(svg_path)
    export_res = export_svg(
        svg_path,
        Path(args.out_pdf) if args.out_pdf else None,
        Path(args.out_png) if args.out_png else None,
        args.dpi,
        Path(args.out_eps) if args.out_eps else None,
        Path(args.out_tiff) if args.out_tiff else None,
    )
    report = {
        "ok": audit["passed"],
        "svg": str(svg_path),
        "audit": audit,
        "export": export_res,
    }
    if args.out_audit:
        out_a = Path(args.out_audit)
        out_a.parent.mkdir(parents=True, exist_ok=True)
        out_a.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
