#!/usr/bin/env python3
"""Render apparatus/route SVG to PDF & >=300 DPI PNG and run deterministic visual QA audit.

Stdlib-first CLI tool for apparatus-tech-route-skill (Challenge 4).
Audits XML validity, 7-layer compliance, editable <text>, CJK font stack safety,
unit overlap, label-pill vs unit/label overlap, stream-through-unit piercing,
canvas clipping, and legend-vs-rendered-streams + inline arrowhead synchronization.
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
    "layer-stages",
    "layer-streams",
    "layer-units",
    "layer-labels",
    "layer-legend",
    "layer-provenance",
]
CJK_HINTS = ("noto sans cjk", "source han", "wenquanyi", "yahei", "pingfang", "simhei", "cjk")


def local_name(el: ET.Element) -> str:
    return el.tag.split("}", 1)[-1] if "}" in el.tag else el.tag


def has_cjk(text: str) -> bool:
    return any(0x2E80 <= ord(ch) <= 0x9FFF for ch in (text or ""))


def parse_ml_segments(d: str) -> list[tuple[float, float, float, float]]:
    """Extract straight line segments from SVG path `d` containing M/L commands."""
    segs: list[tuple[float, float, float, float]] = []
    cur: tuple[float, float] | None = None
    tokens = re.findall(r"[MLml]|[-+]?(?:\d*\.\d+|\d+)", d or "")
    i = 0
    cmd = ""
    while i < len(tokens):
        tok = tokens[i]
        if tok in ("M", "L", "m", "l"):
            cmd = tok
            i += 1
            continue
        if i + 1 >= len(tokens):
            break
        try:
            x, y = float(tokens[i]), float(tokens[i + 1])
        except ValueError:
            i += 1
            continue
        i += 2
        if cmd in ("m", "l") and cur is not None:
            x, y = cur[0] + x, cur[1] + y
        if cmd in ("M", "m"):
            cur = (x, y)
            cmd = "L" if cmd == "M" else "l"
        elif cmd in ("L", "l") and cur is not None:
            segs.append((cur[0], cur[1], x, y))
            cur = (x, y)
    return segs


def audit_svg(svg_path: Path) -> dict[str, Any]:
    issues: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    try:
        tree = ET.parse(svg_path)
    except ET.ParseError as exc:
        return {
            "passed": False,
            "viewBox": [],
            "unit_count": 0,
            "text_count": 0,
            "label_pill_count": 0,
            "stream_crossing_count": 0,
            "label_unit_overlap_count": 0,
            "active_streams": [],
            "legend_streams": [],
            "issues": [{"code": "XML_PARSE_ERROR", "detail": str(exc)}],
            "warnings": [],
        }

    root = tree.getroot()

    vb_toks = [float(x) for x in re.split(r"[\s,]+", root.attrib.get("viewBox", "").strip()) if x]
    if len(vb_toks) != 4:
        issues.append({"code": "MISSING_VIEWBOX"})
        vb_toks = [0.0, 0.0, 1000.0, 600.0]
    vx, vy, vw, vh = vb_toks

    ids = {el.attrib.get("id") for el in root.iter() if el.attrib.get("id")}
    missing = [lid for lid in REQUIRED_LAYERS if lid not in ids]
    if missing:
        warnings.append({"code": "MISSING_STANDARD_LAYERS", "layers": missing})

    texts = [el for el in root.iter() if local_name(el) == "text"]
    if not texts:
        issues.append({"code": "NO_EDITABLE_TEXT"})
    cjk_risk = [
        t.attrib.get("id", "")
        for t in texts
        if has_cjk("".join(t.itertext())) and not any(h in t.attrib.get("font-family", "").lower() for h in CJK_HINTS)
    ]
    if cjk_risk:
        warnings.append({"code": "CJK_FONT_FALLBACK_RISK", "elements": cjk_risk[:10]})

    unit_boxes: list[tuple[str, str, float, float, float, float]] = []
    label_pills: list[tuple[str, float, float, float, float]] = []
    active_streams: set[str] = set()
    legend_streams: set[str] = set()
    legend_arrows: set[str] = set()
    stream_groups: list[tuple[str, str, str, list[tuple[float, float, float, float]]]] = []

    for el in root.iter():
        if el.attrib.get("data-unit-id"):
            uid = el.attrib.get("id", "")
            raw_uid = el.attrib["data-unit-id"]
            for ch in el:
                if ch.attrib.get("id", "").endswith("-body"):
                    if local_name(ch) == "rect":
                        x, y = float(ch.attrib["x"]), float(ch.attrib["y"])
                        w, h = float(ch.attrib["width"]), float(ch.attrib["height"])
                        unit_boxes.append((uid, raw_uid, x, y, x + w, y + h))
                    elif local_name(ch) == "polygon":
                        pts = [tuple(map(float, p.split(","))) for p in ch.attrib.get("points", "").split() if "," in p]
                        if pts:
                            xs, ys = [p[0] for p in pts], [p[1] for p in pts]
                            unit_boxes.append((uid, raw_uid, min(xs), min(ys), max(xs), max(ys)))
                    break
        if el.attrib.get("data-label-pill") == "true" and local_name(el) == "rect":
            x, y = float(el.attrib["x"]), float(el.attrib["y"])
            w, h = float(el.attrib["width"]), float(el.attrib["height"])
            label_pills.append((f"{x:.1f},{y:.1f}", x, y, x + w, y + h))
        if el.attrib.get("data-stream-type"):
            active_streams.add(el.attrib["data-stream-type"])
            sid = el.attrib.get("data-stream-id", el.attrib.get("id", ""))
            src = el.attrib.get("data-from", "")
            dst = el.attrib.get("data-to", "")
            segs: list[tuple[float, float, float, float]] = []
            for ch in el:
                if local_name(ch) == "path":
                    segs.extend(parse_ml_segments(ch.attrib.get("d", "")))
            stream_groups.append((sid, src, dst, segs))
        if el.attrib.get("data-legend-stream"):
            legend_streams.add(el.attrib["data-legend-stream"])
        if el.attrib.get("data-legend-arrow"):
            legend_arrows.add(el.attrib["data-legend-arrow"])

    overlaps = []
    for i in range(len(unit_boxes)):
        a, _, x1a, y1a, x1b, y1b = unit_boxes[i]
        for j in range(i + 1, len(unit_boxes)):
            b, _, x2a, y2a, x2b, y2b = unit_boxes[j]
            ox, oy = min(x1b, x2b) - max(x1a, x2a), min(y1b, y2b) - max(y1a, y2a)
            if ox > 2.0 and oy > 2.0:
                overlaps.append({"a": a, "b": b, "overlap_px": [round(ox, 1), round(oy, 1)]})
    if overlaps:
        issues.append({"code": "UNIT_OVERLAP", "pairs": overlaps})

    label_unit_overlaps = []
    for pid, lx1, ly1, lx2, ly2 in label_pills:
        for uid, _, ux1, uy1, ux2, uy2 in unit_boxes:
            ox, oy = min(lx2, ux2) - max(lx1, ux1), min(ly2, uy2) - max(ly1, uy1)
            if ox > 3.0 and oy > 3.0:
                label_unit_overlaps.append({"pill": pid, "unit": uid, "overlap_px": [round(ox, 1), round(oy, 1)]})
    if label_unit_overlaps:
        issues.append({"code": "LABEL_UNIT_OVERLAP", "pairs": label_unit_overlaps})

    label_label_overlaps = []
    for i in range(len(label_pills)):
        pa, ax1, ay1, ax2, ay2 = label_pills[i]
        for j in range(i + 1, len(label_pills)):
            pb, bx1, by1, bx2, by2 = label_pills[j]
            ox, oy = min(ax2, bx2) - max(ax1, bx1), min(ay2, by2) - max(ay1, by1)
            if ox > 2.0 and oy > 2.0:
                label_label_overlaps.append({"a": pa, "b": pb, "overlap_px": [round(ox, 1), round(oy, 1)]})
    if label_label_overlaps:
        issues.append({"code": "LABEL_LABEL_OVERLAP", "pairs": label_label_overlaps})

    stream_crossings = []
    for sid, src, dst, segs in stream_groups:
        for uid, raw_uid, ux1, uy1, ux2, uy2 in unit_boxes:
            if raw_uid in (src, dst):
                continue
            for ax, ay, bx, by in segs:
                if abs(ax - bx) < 0.6:
                    lo, hi = min(ay, by), max(ay, by)
                    if (ux1 + 4.0 < ax < ux2 - 4.0) and (hi > uy1 + 4.0 and lo < uy2 - 4.0):
                        stream_crossings.append({"stream": sid, "unit": uid, "axis": "vertical"})
                        break
                elif abs(ay - by) < 0.6:
                    lo, hi = min(ax, bx), max(ax, bx)
                    if (uy1 + 4.0 < ay < uy2 - 4.0) and (hi > ux1 + 4.0 and lo < ux2 - 4.0):
                        stream_crossings.append({"stream": sid, "unit": uid, "axis": "horizontal"})
                        break
    if stream_crossings:
        issues.append({"code": "STREAM_UNIT_CROSSING", "crossings": stream_crossings})

    clipped = [uid for uid, _, xa, ya, xb, yb in unit_boxes if xa < vx - 1 or ya < vy - 1 or xb > vx + vw + 1 or yb > vy + vh + 1]
    if clipped:
        issues.append({"code": "CANVAS_CLIPPING", "units": clipped})

    missing_leg = sorted(active_streams - legend_streams)
    if missing_leg:
        issues.append({"code": "LEGEND_STREAM_DESYNC", "missing_in_legend": missing_leg})

    missing_leg_arrows = sorted(legend_streams - legend_arrows)
    if missing_leg_arrows:
        issues.append({"code": "LEGEND_ARROWHEAD_MISSING", "missing_arrows": missing_leg_arrows})

    return {
        "passed": len(issues) == 0,
        "viewBox": vb_toks,
        "unit_count": len(unit_boxes),
        "text_count": len(texts),
        "label_pill_count": len(label_pills),
        "stream_crossing_count": len(stream_crossings),
        "label_unit_overlap_count": len(label_unit_overlaps),
        "active_streams": sorted(active_streams),
        "legend_streams": sorted(legend_streams),
        "issues": issues,
        "warnings": warnings,
    }


def render_exports(svg_path: Path, out_pdf: Path | None, out_png: Path | None, dpi: int) -> dict[str, Any]:
    res: dict[str, Any] = {"backends_used": {}, "artifacts": {}, "limitations": []}
    if out_pdf:
        out_pdf.parent.mkdir(parents=True, exist_ok=True)
        done = False
        if shutil.which("rsvg-convert"):
            p = subprocess.run(["rsvg-convert", "-f", "pdf", "-o", str(out_pdf), str(svg_path)], capture_output=True, text=True)
            done = p.returncode == 0 and out_pdf.exists() and out_pdf.stat().st_size > 0
            if done:
                res["backends_used"]["pdf"] = "rsvg-convert"
        if not done and shutil.which("inkscape"):
            p = subprocess.run(["inkscape", str(svg_path), f"--export-filename={out_pdf}"], capture_output=True, text=True)
            done = p.returncode == 0 and out_pdf.exists() and out_pdf.stat().st_size > 0
            if done:
                res["backends_used"]["pdf"] = "inkscape"
        if not done:
            try:
                import cairosvg  # type: ignore

                cairosvg.svg2pdf(url=str(svg_path), write_to=str(out_pdf))
                done = out_pdf.exists() and out_pdf.stat().st_size > 0
                if done:
                    res["backends_used"]["pdf"] = "cairosvg"
            except Exception:
                pass
        if not done:
            try:
                import pymupdf  # type: ignore

                if hasattr(pymupdf, "TOOLS"):
                    pymupdf.TOOLS.mupdf_display_errors(False)
                doc = pymupdf.open(str(svg_path))
                out_pdf.write_bytes(doc.convert_to_pdf())
                doc.close()
                done = out_pdf.exists() and out_pdf.stat().st_size > 0
                if done:
                    res["backends_used"]["pdf"] = "pymupdf"
            except Exception as exc:
                res["limitations"].append(f"PDF export error: {exc}")
        if done:
            res["artifacts"]["pdf"] = {"path": str(out_pdf), "bytes": out_pdf.stat().st_size}

    if out_png:
        out_png.parent.mkdir(parents=True, exist_ok=True)
        done = False
        if shutil.which("rsvg-convert"):
            p = subprocess.run(["rsvg-convert", "-f", "png", "-d", str(dpi), "-p", str(dpi), "-o", str(out_png), str(svg_path)], capture_output=True, text=True)
            done = p.returncode == 0 and out_png.exists() and out_png.stat().st_size > 0
            if done:
                res["backends_used"]["png"] = "rsvg-convert"
        if not done and shutil.which("inkscape"):
            p = subprocess.run(["inkscape", str(svg_path), f"--export-dpi={dpi}", f"--export-filename={out_png}"], capture_output=True, text=True)
            done = p.returncode == 0 and out_png.exists() and out_png.stat().st_size > 0
            if done:
                res["backends_used"]["png"] = "inkscape"
        if not done:
            try:
                import cairosvg  # type: ignore

                cairosvg.svg2png(url=str(svg_path), write_to=str(out_png), dpi=dpi)
                done = out_png.exists() and out_png.stat().st_size > 0
                if done:
                    res["backends_used"]["png"] = "cairosvg"
            except Exception:
                pass
        if not done:
            try:
                import pymupdf  # type: ignore

                if hasattr(pymupdf, "TOOLS"):
                    pymupdf.TOOLS.mupdf_display_errors(False)
                doc = pymupdf.open(str(svg_path))
                pix = doc[0].get_pixmap(dpi=dpi, alpha=False)
                pix.save(str(out_png))
                doc.close()
                done = out_png.exists() and out_png.stat().st_size > 0
                if done:
                    res["backends_used"]["png"] = "pymupdf"
            except Exception as exc:
                res["limitations"].append(f"PNG export error: {exc}")
        if done:
            png_meta: dict[str, Any] = {"path": str(out_png), "bytes": out_png.stat().st_size, "dpi": dpi}
            try:
                from PIL import Image, ImageStat  # type: ignore

                with Image.open(out_png) as im:
                    st = ImageStat.Stat(im.convert("RGB"))
                    png_meta["width_px"], png_meta["height_px"] = im.size
                    png_meta["non_blank"] = max(st.stddev) > 2.0
            except Exception:
                pass
            res["artifacts"]["png"] = png_meta
    return res


def main() -> int:
    parser = argparse.ArgumentParser(description="Render apparatus/route SVG to PDF/PNG and audit compliance.")
    parser.add_argument("--svg", required=True, help="Editable SVG path")
    parser.add_argument("--out-pdf", help="Output PDF path")
    parser.add_argument("--out-png", help="Output PNG path")
    parser.add_argument("--dpi", type=int, default=300, help="PNG DPI (default: 300)")
    parser.add_argument("--out-audit", help="Output svg_audit.json path")
    args = parser.parse_args()

    svg_path = Path(args.svg)
    audit = audit_svg(svg_path)
    exp = render_exports(
        svg_path,
        Path(args.out_pdf) if args.out_pdf else None,
        Path(args.out_png) if args.out_png else None,
        args.dpi,
    )
    report = {"ok": audit["passed"], "svg": str(svg_path), "audit": audit, "export": exp}
    if args.out_audit:
        out_a = Path(args.out_audit)
        out_a.parent.mkdir(parents=True, exist_ok=True)
        out_a.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
