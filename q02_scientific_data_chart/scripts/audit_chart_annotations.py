#!/usr/bin/env python3
"""Independent numerical traceability, annotation, and visual-export auditor (Challenge 2).

Stdlib-first CLI tool for scientific-data-chart-skill.
Supports both full source-traced mode (--mapping provided) and standalone third-party SVG audit:
1. Multi-sheet & banner-aware independent raw-table recomputation (via inspect_data_table)
   verifying every mapped primitive's center value, error bar (SD/SEM/CI95/IQR), and sample size n.
2. Bidirectional row<->primitive linkage integrity (SVG DOM data-* attrs match source_mapping.json).
3. Axis labels + units, error bar definition disclosure, scientific entity spelling fidelity.
4. Editable <text> check + outlined-glyph path trap detection (svg.fonttype='path' guard) + CJK font safety.
5. Geometry-invariance proof check (--changes) and PNG resolution/non-blank sanity check (--png).
"""

from __future__ import annotations

import argparse
import json
import math
import re
import statistics
import struct
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

SCRIPT_DIR = str(Path(__file__).resolve().parent)
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

from inspect_data_table import load_rows_by_num, parse_number, t_critical_95

CJK_FONT_HINTS = ("noto sans cjk", "source han", "wenquanyi", "yahei", "pingfang", "simhei", "simsun", "cjk", "dengxian", "kaiti")
GLYPH_ID_PAT = re.compile(r"^(DejaVu|Liberation|Arial|Helvetica|STIX|CM|Nimbus|Noto).*-([0-9a-fA-F]{2,4})$")


def load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def local_name(el: ET.Element) -> str:
    return el.tag.split("}", 1)[-1] if "}" in el.tag else el.tag


def has_cjk(text: str) -> bool:
    return any(0x2E80 <= ord(ch) <= 0x9FFF for ch in (text or ""))


def recompute_stat(vals: list[float], agg: str, err_type: str) -> tuple[float, float]:
    if not vals:
        return 0.0, 0.0
    if agg == "median":
        c = statistics.median(vals)
    elif agg == "sum":
        c = sum(vals)
    elif agg == "max":
        c = max(vals)
    elif agg == "min":
        c = min(vals)
    elif agg == "raw":
        c = vals[0]
    else:
        c = statistics.fmean(vals)
    n = len(vals)
    if n < 2 or err_type in ("none", "", None, "precomputed"):
        return c, 0.0
    sd = statistics.stdev(vals)
    if err_type == "sd":
        return c, sd
    if err_type == "sem":
        return c, sd / math.sqrt(n)
    if err_type in ("ci95", "ci"):
        return c, t_critical_95(n - 1) * (sd / math.sqrt(n))
    if err_type == "iqr":
        sv = sorted(vals)
        q1 = statistics.median(sv[: max(1, len(sv) // 2)])
        q3 = statistics.median(sv[len(sv) // 2 :])
        return c, q3 - q1
    return c, 0.0


def find_data_file(name: str, search_dirs: list[Path]) -> Path | None:
    p = Path(name)
    if p.is_absolute() and p.exists():
        return p
    for d in search_dirs:
        cand = d / name
        if cand.exists():
            return cand
    return None


def inspect_png_quality(png_path: Path, expected_width_mm: float | None = None, min_dpi: int = 300) -> dict[str, Any]:
    """Read PNG dimensions from IHDR (stdlib) and optionally verify non-blank pixel variance (PIL)."""
    info: dict[str, Any] = {"path": str(png_path), "exists": png_path.exists()}
    if not png_path.exists():
        return info
    raw = png_path.read_bytes()
    info["bytes"] = len(raw)
    if len(raw) >= 24 and raw[:8] == b"\x89PNG\r\n\x1a\n":
        w, h = struct.unpack(">II", raw[16:24])
        info["width_px"] = w
        info["height_px"] = h
        if expected_width_mm and expected_width_mm > 0:
            est_dpi = round(w / (expected_width_mm / 25.4), 1)
            info["estimated_dpi"] = est_dpi
            info["meets_min_dpi"] = est_dpi >= (min_dpi * 0.92)
    try:
        from PIL import Image, ImageStat  # type: ignore
        with Image.open(png_path) as im:
            rgb = im.convert("RGB")
            st = ImageStat.Stat(rgb)
            info["channel_stddev"] = [round(x, 2) for x in st.stddev]
            info["non_blank"] = max(st.stddev) > 2.0
    except Exception:
        pass
    return info


def main() -> int:
    parser = argparse.ArgumentParser(description="Audit scientific data chart numerical fidelity, annotations, traceability, and export quality.")
    parser.add_argument("--svg", required=True, help="Editable SVG chart path")
    parser.add_argument("--mapping", help="Optional path to source_mapping.json (omit for standalone third-party SVG audit)")
    parser.add_argument("--data-dir", help="Directory containing source CSV/TSV/XLSX/JSON files for independent re-verification")
    parser.add_argument("--png", help="Optional rendered PNG path for resolution & non-blank verification")
    parser.add_argument("--min-dpi", type=int, default=300, help="Minimum expected raster DPI for --png (default: 300)")
    parser.add_argument("--changes", help="Optional change_records.json from restyle_or_edit_svg.py to verify geometry invariance")
    parser.add_argument("--entity", action="append", default=[], help="Expected scientific entity string to verify verbatim (repeatable)")
    parser.add_argument("--out", help="Optional output chart_audit.json path")
    args = parser.parse_args()

    svg_path = Path(args.svg)
    if not svg_path.exists():
        print(json.dumps({"ok": False, "error": f"SVG file missing: {svg_path}"}), file=sys.stderr)
        return 1

    issues: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []

    tree = ET.parse(svg_path)
    root = tree.getroot()
    mapping: dict[str, Any] = {}
    if args.mapping:
        map_path = Path(args.mapping)
        if not map_path.exists():
            print(json.dumps({"ok": False, "error": f"Mapping file missing: {map_path}"}), file=sys.stderr)
            return 1
        mapping = load_json(map_path)

    # 1. Inspect SVG editable texts, glyph-outline traps, CJK fonts, and DOM primitives
    all_texts: list[str] = []
    cjk_missing_font: list[str] = []
    outlined_glyph_ids: list[str] = []
    dom_primitives: dict[str, ET.Element] = {}
    legend_by_panel: dict[str, set[str]] = {}
    text_boxes: list[tuple[float, float, float, float, str]] = []

    def _parse_translate(tf_str: str) -> tuple[float, float]:
        m = re.search(r"translate\(\s*([+-]?[0-9.eE+-]+)(?:[\s,]+([+-]?[0-9.eE+-]+))?\s*\)", tf_str or "")
        if not m:
            return 0.0, 0.0
        return float(m.group(1)), float(m.group(2) or 0.0)

    def _walk_svg(el: ET.Element, acc_tx: float = 0.0, acc_ty: float = 0.0) -> None:
        dx, dy = _parse_translate(el.attrib.get("transform", ""))
        cur_tx, cur_ty = acc_tx + dx, acc_ty + dy
        ln = local_name(el)
        eid = el.attrib.get("id", "")
        if ln == "path" and eid and GLYPH_ID_PAT.match(eid):
            outlined_glyph_ids.append(eid)
        if ln == "text":
            txt = "".join(el.itertext()).strip()
            all_texts.append(txt)
            ff = (el.attrib.get("font-family", "") + " " + el.attrib.get("style", "")).lower()
            if has_cjk(txt) and not any(h in ff for h in CJK_FONT_HINTS):
                cjk_missing_font.append(eid or txt[:20])
            tx = parse_number(el.attrib.get("x")) or 0.0
            ty = parse_number(el.attrib.get("y")) or 0.0
            fs_raw = el.attrib.get("font-size", "8")
            fs_m = re.match(r"([0-9.]+)", fs_raw)
            fs_px = float(fs_m.group(1)) if fs_m else 8.0
            if txt and ("rotate(" not in el.attrib.get("transform", "")):
                abs_x = cur_tx + tx
                abs_y = cur_ty + ty
                w_est = max(fs_px, len(txt) * fs_px * 0.52)
                text_boxes.append((abs_x, abs_y - fs_px, abs_x + w_est, abs_y, txt[:24]))
        if eid.startswith("prim-"):
            dom_primitives[eid] = el
        if el.attrib.get("data-legend-series") is not None:
            pid = eid.removeprefix("panel-").removesuffix("-legend")
            items = {s.strip() for s in el.attrib["data-legend-series"].split(",") if s.strip()}
            legend_by_panel[pid] = items
        for ch in el:
            _walk_svg(ch, cur_tx, cur_ty)

    _walk_svg(root)

    if not all_texts:
        issues.append({"code": "NO_EDITABLE_TEXT", "message": "No selectable <text> elements found in SVG."})
    if outlined_glyph_ids:
        issues.append({"code": "OUTLINED_TEXT_PATHS_DETECTED", "count": len(outlined_glyph_ids), "sample": outlined_glyph_ids[:6], "message": "Text appears converted to vector paths; set svg.fonttype='none'."})
    if cjk_missing_font:
        warnings.append({"code": "CJK_FONT_FALLBACK_RISK", "elements": cjk_missing_font[:10]})

    # Text overlap heuristic (only when multiple explicit coordinate texts exist)
    overlaps = 0
    for i in range(min(len(text_boxes), 120)):
        ax0, ay0, ax1, ay1, _ = text_boxes[i]
        for j in range(i + 1, min(len(text_boxes), 120)):
            bx0, by0, bx1, by1, _ = text_boxes[j]
            ix = min(ax1, bx1) - max(ax0, bx0)
            iy = min(ay1, by1) - max(ay0, by0)
            if ix > 3.0 and iy > 3.0:
                overlaps += 1
    if overlaps > 3:
        warnings.append({"code": "POTENTIAL_TEXT_OVERLAPS", "overlap_pairs": overlaps})

    full_text_blob = "\n".join(all_texts) + "\n" + str(mapping.get("caption", ""))

    # 2. Scientific entity exact spelling verification
    expected_entities = list(dict.fromkeys(
        list(mapping.get("entities_expected", []))
        + list(mapping.get("entities", []))
        + list(args.entity)
    ))
    missing_entities = [ent for ent in expected_entities if str(ent) not in full_text_blob]
    if missing_entities:
        issues.append({"code": "ENTITY_SPELLING_OR_MISSING", "missing_entities": missing_entities})

    # 3. Panel-level annotation & legend checks
    for pan in mapping.get("panels", []):
        pid = pan["panel_id"]
        y_lbl_txt = str(pan.get("y_label", ""))
        has_unit = bool(pan.get("y_unit")) or ("(" in y_lbl_txt and ")" in y_lbl_txt) or ("[" in y_lbl_txt and "]" in y_lbl_txt) or (pan.get("type") in ("volcano", "survival", "heatmap", "roc", "forest"))
        if not has_unit:
            warnings.append({"code": "MISSING_Y_UNIT", "panel": pid, "y_label": y_lbl_txt})
        et = pan.get("error_type")
        if et not in ("none", "", None, "precomputed"):
            err_tag = str(et).upper()
            if err_tag not in full_text_blob.upper() and "ERROR" not in full_text_blob.upper():
                issues.append({"code": "UNDISCLOSED_ERROR_BAR", "panel": pid, "error_type": et})
        series_expected = set(pan.get("series", []))
        if len(series_expected) > 1 and pid in legend_by_panel:
            if series_expected != legend_by_panel[pid]:
                issues.append({"code": "LEGEND_SERIES_MISMATCH", "panel": pid, "expected": sorted(series_expected), "legend": sorted(legend_by_panel[pid])})

    # 4. Independent multi-sheet numerical verification against raw source tables
    search_dirs = [svg_path.parent, Path.cwd()]
    if args.mapping:
        search_dirs.insert(0, Path(args.mapping).parent)
    if args.data_dir:
        search_dirs.insert(0, Path(args.data_dir))

    row_cache: dict[tuple[str, str | None], dict[int, dict[str, Any]]] = {}
    checked_count = 0
    reverified_raw_count = 0
    dom_missing: list[str] = []
    value_mismatches: list[dict[str, Any]] = []

    for prim in mapping.get("primitives", []):
        pr_id = prim["primitive_id"]
        checked_count += 1
        dom_el = dom_primitives.get(pr_id)
        if dom_el is None:
            dom_missing.append(pr_id)
        else:
            dom_val = dom_el.attrib.get("data-value")
            if dom_val is not None:
                dv = parse_number(dom_val)
                if dv is not None and abs(dv - float(prim["value"])) > 1e-3:
                    value_mismatches.append({"primitive_id": pr_id, "reason": "DOM data-value != mapping value", "dom": dom_val, "map": prim["value"]})

        sf = prim["source_file"]
        sh = prim.get("source_sheet")
        cache_key = (sf, sh)
        if cache_key not in row_cache:
            fp = find_data_file(sf, search_dirs)
            row_cache[cache_key] = load_rows_by_num(fp, sheet=sh) if fp else {}
        tbl = row_cache[cache_key]
        agg_mode = str(prim.get("aggregation", "mean"))
        if tbl and prim.get("source_rows") and agg_mode not in ("kaplan_meier", "roc_auc", "series"):
            raw_vals: list[float] = []
            col_name = prim.get("source_col") or prim.get("y_col")
            for rn in prim["source_rows"]:
                row = tbl.get(int(rn))
                if row and col_name in row:
                    nv = parse_number(row[col_name])
                    if nv is not None:
                        raw_vals.append(nv)
            if len(raw_vals) == len(prim["source_rows"]) and raw_vals:
                reverified_raw_count += 1
                err_mode = str(prim.get("error_type", "none"))
                exp_val, exp_err = recompute_stat(raw_vals, agg_mode, err_mode)
                if abs(exp_val - float(prim["value"])) > 1e-4:
                    value_mismatches.append({"primitive_id": pr_id, "reason": "Recomputed center != mapped value", "expected": exp_val, "mapped": prim["value"]})
                if err_mode not in ("none", "", "precomputed") and abs(exp_err - float(prim.get("error_value", 0.0))) > 1e-4:
                    value_mismatches.append({"primitive_id": pr_id, "reason": "Recomputed error != mapped error", "expected": exp_err, "mapped": prim.get("error_value")})
                if err_mode != "precomputed" and len(raw_vals) != int(prim.get("n", 0)):
                    value_mismatches.append({"primitive_id": pr_id, "reason": "Sample size n mismatch", "expected": len(raw_vals), "mapped": prim.get("n")})

    if dom_missing:
        issues.append({"code": "DOM_PRIMITIVE_MISSING", "ids": dom_missing[:15]})
    if value_mismatches:
        issues.append({"code": "NUMERICAL_MISMATCH", "mismatches": value_mismatches[:15]})

    # 5. Geometry invariance verification from change_records.json
    geom_check: dict[str, Any] | None = None
    if args.changes:
        chg_path = Path(args.changes)
        if chg_path.exists():
            chg = load_json(chg_path)
            inv = chg.get("geometry_invariant_verified")
            geom_check = {
                "geometry_invariant_verified": inv,
                "geometry_sha256_before": chg.get("geometry_sha256_before"),
                "geometry_sha256_after": chg.get("geometry_sha256_after"),
            }
            if inv is False:
                issues.append({"code": "GEOMETRY_DRIFT_ON_EDIT", "message": "Data geometry hash changed during source-preserving edit."})

    # 6. Optional PNG quality & DPI check
    png_check: dict[str, Any] | None = None
    if args.png:
        exp_w = (mapping.get("physical_size_mm") or {}).get("width_mm")
        png_check = inspect_png_quality(Path(args.png), expected_width_mm=exp_w, min_dpi=args.min_dpi)
        if not png_check.get("exists"):
            issues.append({"code": "PNG_MISSING", "path": args.png})
        elif png_check.get("meets_min_dpi") is False:
            warnings.append({"code": "PNG_BELOW_MIN_DPI", "estimated_dpi": png_check.get("estimated_dpi"), "min_dpi": args.min_dpi})
        if png_check.get("non_blank") is False:
            issues.append({"code": "PNG_BLANK_RENDER", "path": args.png})

    report = {
        "schema_version": "2.0",
        "ok": len(issues) == 0,
        "svg": str(svg_path),
        "mapping": str(args.mapping) if args.mapping else None,
        "engine": mapping.get("engine", root.attrib.get("data-engine", "external")),
        "primitives_checked": checked_count,
        "primitives_reverified_against_raw_table": reverified_raw_count,
        "rows_reverse_indexed": len(mapping.get("row_to_primitives", {})),
        "text_elements": len(all_texts),
        "outlined_glyph_paths": len(outlined_glyph_ids),
        "geometry_invariance": geom_check,
        "png_quality": png_check,
        "issues": issues,
        "warnings": warnings,
    }
    if args.out:
        out_p = Path(args.out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
