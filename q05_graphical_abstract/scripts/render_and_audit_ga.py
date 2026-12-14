#!/usr/bin/env python3
"""Render Graphical Abstract SVG to PDF/PNG (+ optional EPS/TIFF) and run QA audit (Q5).

Stdlib-first CLI tool for graphical-abstract-skill (Challenge 5).
Audits:
  - XML validity, 6-layer structure, selectable <text>
  - 4-Element Narrative Completeness (problem, method, results, conclusion)
  - Zero panel overlap & zero canvas clipping
  - Minimum font-size readability check (>= 7.5 pt)
  - Anti-clutter word-count guard (warns if GA turns into a wall of prose)
  - Legend synchronization with rendered entities & data series groups
  - Source traceability coverage on panels, entities, bars & KPI cards
  - CJK font fallback safety & PNG non-blank verification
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
    "layer-panels",
    "layer-diagrams",
    "layer-charts",
    "layer-annotations",
    "layer-legend",
]
REQUIRED_ROLES = {"problem", "method", "results", "conclusion"}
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


def audit_ga_svg(svg_path: Path) -> dict[str, Any]:
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []

    try:
        tree = ET.parse(svg_path)
        root = tree.getroot()
    except Exception as exc:
        return {"passed": False, "errors": [{"code": "INVALID_XML", "message": str(exc)}], "warnings": [], "metrics": {}}

    vb = parse_viewbox(root.attrib.get("viewBox", ""))
    if vb is None:
        errors.append({"code": "MISSING_VIEWBOX", "message": "Root <svg> missing valid viewBox"})
        vb = (0.0, 0.0, 1280.0, 680.0)
    vx, vy, vw, vh = vb

    found_ids = {el.attrib.get("id") for el in root.iter() if el.attrib.get("id")}
    missing_layers = [lid for lid in REQUIRED_LAYERS if lid not in found_ids]
    if missing_layers:
        warnings.append({"code": "MISSING_STANDARD_LAYERS", "missing": missing_layers})

    texts: list[str] = []
    cjk_present = False
    min_font_seen: float | None = None
    total_words = 0
    texts_missing_font_family = 0

    root_ff = root.attrib.get("font-family", "").strip()
    for el in root.iter():
        if local_name(el) == "text":
            t = "".join(el.itertext()).strip()
            if t:
                texts.append(t)
                total_words += len(re.findall(r"[\u4e00-\u9fff]|[A-Za-z0-9_%\.\-\+]+", t))
                if has_cjk(t):
                    cjk_present = True
                if not (el.attrib.get("font-family", "").strip() or root_ff):
                    texts_missing_font_family += 1
            fs_raw = el.attrib.get("font-size", "")
            m_fs = re.match(r"^([0-9]+(?:\.[0-9]+)?)", fs_raw.strip())
            if m_fs:
                fval = float(m_fs.group(1))
                min_font_seen = fval if min_font_seen is None else min(min_font_seen, fval)

    if not texts:
        errors.append({"code": "NO_EDITABLE_TEXT", "message": "SVG contains no selectable <text> elements"})
    if texts_missing_font_family > 0:
        warnings.append({"code": "EXPLICIT_FONT_FAMILY_MISSING", "count": texts_missing_font_family})
    if min_font_seen is not None and min_font_seen < 7.5:
        warnings.append({"code": "SMALL_FONT_RISK", "min_font_size": min_font_seen})
    if total_words > 260:
        warnings.append({"code": "HIGH_TEXT_DENSITY", "word_count": total_words, "recommended_max": 260})

    raw_lower = svg_path.read_text(encoding="utf-8", errors="replace").lower()
    if cjk_present and not any(h in raw_lower for h in CJK_FONT_HINTS):
        warnings.append({"code": "CJK_FONT_FALLBACK_RISK", "message": "CJK text detected without explicit CJK font stack"})

    # Panels, roles, entities, data groups, traceability
    panel_bboxes: list[tuple[str, tuple[float, float, float, float]]] = []
    roles_found: set[str] = set()
    used_entities: set[str] = set()
    used_groups: set[str] = set()
    entity_bboxes: list[tuple[str, tuple[float, float, float, float]]] = []
    traceable_total = 0
    traceable_covered = 0

    for el in root.iter():
        pid = el.attrib.get("data-panel-id")
        if pid:
            role = el.attrib.get("data-narrative-role", "").lower()
            if role:
                roles_found.add(role)
            traceable_total += 1
            if el.attrib.get("data-source-ref", "").strip():
                traceable_covered += 1
            bb = parse_bbox(el.attrib.get("data-bbox", ""))
            if bb:
                panel_bboxes.append((pid, bb))
                if bb[0] < vx - 2 or bb[1] < vy - 2 or bb[0] + bb[2] > vx + vw + 2 or bb[1] + bb[3] > vy + vh + 2:
                    errors.append({"code": "CANVAS_CLIPPING", "panel_id": pid, "bbox": bb, "viewBox": vb})

        if el.attrib.get("data-entity-type"):
            used_entities.add(el.attrib["data-entity-type"])
            traceable_total += 1
            if el.attrib.get("data-source-ref", "").strip():
                traceable_covered += 1
            ebb = parse_bbox(el.attrib.get("data-entity-bbox", ""))
            if ebb:
                entity_bboxes.append((el.attrib.get("data-entity-id", ""), ebb))

        if el.attrib.get("data-bar-id") or el.attrib.get("data-line-id") or el.attrib.get("data-table-id"):
            if el.attrib.get("data-group"):
                used_groups.add(el.attrib["data-group"])
            traceable_total += 1
            if el.attrib.get("data-source-ref", "").strip():
                traceable_covered += 1

        if el.attrib.get("data-kpi-id"):
            traceable_total += 1
            if el.attrib.get("data-source-ref", "").strip():
                traceable_covered += 1

    # Panel overlap check
    overlaps: list[tuple[str, str]] = []
    for i in range(len(panel_bboxes)):
        for j in range(i + 1, len(panel_bboxes)):
            if boxes_overlap(panel_bboxes[i][1], panel_bboxes[j][1]):
                overlaps.append((panel_bboxes[i][0], panel_bboxes[j][0]))
    if overlaps:
        errors.append({"code": "PANEL_OVERLAP", "pairs": overlaps})

    ent_overlaps: list[tuple[str, str]] = []
    for i in range(len(entity_bboxes)):
        for j in range(i + 1, len(entity_bboxes)):
            if boxes_overlap(entity_bboxes[i][1], entity_bboxes[j][1]):
                ent_overlaps.append((entity_bboxes[i][0], entity_bboxes[j][0]))
    if ent_overlaps:
        errors.append({"code": "ENTITY_NODE_OVERLAP", "pairs": ent_overlaps})

    # 4-element narrative check
    missing_roles = sorted(REQUIRED_ROLES - roles_found)
    if panel_bboxes and missing_roles:
        warnings.append({"code": "INCOMPLETE_FOUR_ELEMENTS", "missing_roles": missing_roles})

    # Bar value right-clip check & Legend overflow check
    bar_clips: list[str] = []
    for el in root.iter():
        if el.attrib.get("data-chart-type") == "bar" and el.attrib.get("data-panel-right"):
            pright = float(el.attrib["data-panel-right"])
            for ch in el.iter():
                if ch.attrib.get("data-bar-val") == "true":
                    vx_b = float(ch.attrib.get("x", "0"))
                    est_w_b = len("".join(ch.itertext())) * 5.2
                    if vx_b + est_w_b > pright - 4.0:
                        bar_clips.append(ch.attrib.get("id", ""))
    if bar_clips:
        errors.append({"code": "BAR_LABEL_CLIP", "elements": bar_clips})

    # Legend sync & overflow check
    leg_entities = {el.attrib["data-legend-entity"] for el in root.iter() if el.attrib.get("data-legend-entity")}
    leg_groups = {el.attrib["data-legend-group"] for el in root.iter() if el.attrib.get("data-legend-group")}
    missing_leg_ent = sorted(used_entities - leg_entities)
    missing_leg_grp = sorted(used_groups - leg_groups)
    if missing_leg_ent or missing_leg_grp:
        errors.append({
            "code": "LEGEND_DESYNC",
            "missing_entities": missing_leg_ent,
            "missing_groups": missing_leg_grp,
        })
    leg_overflows = []
    for el in root.iter():
        if el.attrib.get("data-legend-x") and el.attrib.get("data-legend-w"):
            lx_i = float(el.attrib["data-legend-x"])
            lw_i = float(el.attrib["data-legend-w"])
            if lx_i + lw_i > vx + vw - 20.0:
                leg_overflows.append(el.attrib.get("data-legend-entity") or el.attrib.get("data-legend-group") or "item")
    if leg_overflows:
        errors.append({"code": "LEGEND_OVERFLOW", "items": leg_overflows})

    if traceable_total > 0 and traceable_covered < traceable_total:
        warnings.append({"code": "INCOMPLETE_TRACEABILITY", "traced": traceable_covered, "total": traceable_total})

    return {
        "passed": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "metrics": {
            "viewBox": list(vb),
            "editable_text_count": len(texts),
            "word_count": total_words,
            "min_font_size": min_font_seen,
            "panels_count": len(panel_bboxes),
            "narrative_roles_found": sorted(roles_found),
            "four_elements_complete": len(missing_roles) == 0,
            "legend_synced": not (missing_leg_ent or missing_leg_grp),
            "traceable_covered": traceable_covered,
            "traceable_total": traceable_total,
            "cjk_present": cjk_present,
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
            non_blank = any(lo != hi for lo, hi in rgb.getextrema())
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
        if rsvg and subprocess.run([rsvg, "-f", "pdf", "-o", str(out_pdf), str(svg_path)], capture_output=True).returncode == 0 and out_pdf.is_file():
            results["backends_used"]["pdf"] = "rsvg-convert"
            done = True
        if not done and inkscape and subprocess.run([inkscape, str(svg_path), "--export-type=pdf", f"--export-filename={out_pdf}"], capture_output=True).returncode == 0 and out_pdf.is_file():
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
        if rsvg and subprocess.run([rsvg, "-d", str(dpi), "-p", str(dpi), "-o", str(out_png), str(svg_path)], capture_output=True).returncode == 0 and out_png.is_file():
            results["backends_used"]["png"] = "rsvg-convert"
            done = True
        if not done and inkscape and subprocess.run([inkscape, str(svg_path), "--export-type=png", f"--export-dpi={dpi}", f"--export-filename={out_png}"], capture_output=True).returncode == 0 and out_png.is_file():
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
                doc[0].get_pixmap(dpi=dpi).save(str(out_png))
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
    parser = argparse.ArgumentParser(description="Render Graphical Abstract SVG and run visual/narrative QA audit.")
    parser.add_argument("--svg", required=True, help="Input editable SVG path")
    parser.add_argument("--out-pdf", help="Output PDF path")
    parser.add_argument("--out-png", help="Output PNG path")
    parser.add_argument("--out-eps", help="Optional EPS path")
    parser.add_argument("--out-tiff", help="Optional TIFF path")
    parser.add_argument("--dpi", type=int, default=300, help="Raster preview DPI (default: 300)")
    parser.add_argument("--out-audit", help="Optional audit_report.json path")
    args = parser.parse_args()

    svg_path = Path(args.svg)
    if not svg_path.is_file():
        print(json.dumps({"ok": False, "error": f"SVG not found: {svg_path}"}), file=sys.stderr)
        return 1

    audit = audit_ga_svg(svg_path)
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
    report = {"ok": overall_ok, "svg": str(svg_path), "audit": audit, "export": export_res}

    if args.out_audit:
        oa = Path(args.out_audit)
        oa.parent.mkdir(parents=True, exist_ok=True)
        oa.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if overall_ok else 2


if __name__ == "__main__":
    raise SystemExit(main())
