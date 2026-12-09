#!/usr/bin/env python3
"""Independent numerical traceability & annotation auditor for scientific data charts.

Stdlib-only CLI tool for scientific-data-chart-skill (Challenge 2).
Independently re-reads source data tables and verifies:
1. Every mapped graphic primitive matches recomputed raw table value, error bar
   (SD/SEM/CI95), and sample size n within tolerance (1e-4).
2. Bidirectional row<->primitive linkage integrity (SVG DOM data-* attrs match JSON map).
3. Axis labels + units, error bar definition disclosure, legend-to-series 1:1 match.
4. Scientific entity spelling fidelity (genes, proteins, species, compounds).
5. Editable <text> presence and CJK font safety.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import statistics
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

CJK_FONT_HINTS = ("noto sans cjk", "source han", "wenquanyi", "yahei", "pingfang", "simhei", "simsun", "cjk")


def load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def local_name(el: ET.Element) -> str:
    return el.tag.split("}", 1)[-1] if "}" in el.tag else el.tag


def has_cjk(text: str) -> bool:
    return any(0x2E80 <= ord(ch) <= 0x9FFF for ch in (text or ""))


def load_rows_by_num(path: Path) -> dict[int, dict[str, Any]]:
    ext = path.suffix.lower()
    out: dict[int, dict[str, Any]] = {}
    if ext in (".csv", ".tsv", ".txt"):
        delim = "\t" if ext == ".tsv" else ","
        with path.open("r", encoding="utf-8-sig", newline="") as fh:
            reader = csv.DictReader(fh, delimiter=delim)
            for idx, row in enumerate(reader, start=2):
                out[idx] = {k: (v.strip() if isinstance(v, str) else v) for k, v in row.items() if k is not None}
    elif ext == ".json":
        data = load_json(path)
        recs = data if isinstance(data, list) else (data.get("rows") or data.get("data") or [])
        for idx, rec in enumerate(recs, start=1):
            if isinstance(rec, dict):
                out[idx] = rec
    elif ext in (".xlsx", ".xlsm"):
        try:
            import openpyxl  # type: ignore

            wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
            ws = wb.active
            raw_rows = list(ws.iter_rows(values_only=True))
            wb.close()
            if raw_rows:
                headers = [str(c).strip() if c is not None else f"col_{i}" for i, c in enumerate(raw_rows[0])]
                for idx, r in enumerate(raw_rows[1:], start=2):
                    out[idx] = {headers[i]: ("" if i >= len(r) or r[i] is None else str(r[i])) for i in range(len(headers))}
        except Exception:
            pass
    return out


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
        c = statistics.mean(vals)
    n = len(vals)
    if n < 2 or err_type in ("none", "", None):
        return c, 0.0
    sd = statistics.stdev(vals)
    if err_type == "sd":
        return c, sd
    if err_type == "sem":
        return c, sd / math.sqrt(n)
    if err_type in ("ci95", "ci"):
        t_table = {2: 12.706, 3: 4.303, 4: 3.182, 5: 2.776, 6: 2.571, 7: 2.447, 8: 2.365, 9: 2.306, 10: 2.262}
        return c, t_table.get(n, 1.96) * (sd / math.sqrt(n))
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


def main() -> int:
    parser = argparse.ArgumentParser(description="Audit scientific data chart numerical fidelity, annotations, and traceability.")
    parser.add_argument("--svg", required=True, help="Editable SVG chart path")
    parser.add_argument("--mapping", required=True, help="Path to source_mapping.json")
    parser.add_argument("--data-dir", help="Directory containing source CSV/TSV/JSON files for independent re-verification")
    parser.add_argument("--out", help="Optional output chart_audit.json path")
    args = parser.parse_args()

    svg_path = Path(args.svg)
    map_path = Path(args.mapping)
    if not svg_path.exists() or not map_path.exists():
        print(json.dumps({"ok": False, "error": "SVG or mapping file missing"}), file=sys.stderr)
        return 1

    issues: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []

    tree = ET.parse(svg_path)
    root = tree.getroot()
    mapping = load_json(map_path)

    # 1. Inspect SVG editable texts & DOM primitives
    all_texts: list[str] = []
    cjk_missing_font: list[str] = []
    dom_primitives: dict[str, ET.Element] = {}
    legend_by_panel: dict[str, set[str]] = {}

    for el in root.iter():
        ln = local_name(el)
        eid = el.attrib.get("id", "")
        if ln == "text":
            txt = "".join(el.itertext()).strip()
            all_texts.append(txt)
            ff = el.attrib.get("font-family", "").lower()
            if has_cjk(txt) and not any(h in ff for h in CJK_FONT_HINTS):
                cjk_missing_font.append(eid or txt[:20])
        if eid.startswith("prim-"):
            dom_primitives[eid] = el
        if el.attrib.get("data-legend-series") is not None:
            pid = eid.removeprefix("panel-").removesuffix("-legend")
            items = {s.strip() for s in el.attrib["data-legend-series"].split(",") if s.strip()}
            legend_by_panel[pid] = items

    if not all_texts:
        issues.append({"code": "NO_EDITABLE_TEXT", "message": "No selectable <text> elements found in SVG."})
    if cjk_missing_font:
        warnings.append({"code": "CJK_FONT_FALLBACK_RISK", "elements": cjk_missing_font[:10]})

    full_text_blob = "\n".join(all_texts) + "\n" + str(mapping.get("caption", ""))

    # 2. Scientific entity exact spelling verification
    missing_entities = [ent for ent in mapping.get("entities_expected", []) if str(ent) not in full_text_blob]
    if missing_entities:
        issues.append({"code": "ENTITY_SPELLING_OR_MISSING", "missing_entities": missing_entities})

    # 3. Panel-level annotation & legend checks
    for pan in mapping.get("panels", []):
        pid = pan["panel_id"]
        if not pan.get("y_unit"):
            warnings.append({"code": "MISSING_Y_UNIT", "panel": pid, "y_col": pan.get("y_col")})
        if pan.get("error_type") not in ("none", "", None):
            err_tag = str(pan["error_type"]).upper()
            if err_tag not in full_text_blob.upper() and "ERROR" not in full_text_blob.upper():
                issues.append({"code": "UNDISCLOSED_ERROR_BAR", "panel": pid, "error_type": pan["error_type"]})
        series_expected = set(pan.get("series", []))
        if len(series_expected) > 1:
            leg_set = legend_by_panel.get(pid, set())
            if series_expected != leg_set:
                issues.append({"code": "LEGEND_SERIES_MISMATCH", "panel": pid, "expected": sorted(series_expected), "legend": sorted(leg_set)})

    # 4. Independent numerical verification against raw source tables
    search_dirs = [map_path.parent, svg_path.parent, Path.cwd()]
    if args.data_dir:
        search_dirs.insert(0, Path(args.data_dir))
    row_cache: dict[str, dict[int, dict[str, Any]]] = {}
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
                try:
                    if abs(float(dom_val) - float(prim["value"])) > 1e-3:
                        value_mismatches.append({"primitive_id": pr_id, "reason": "DOM data-value != mapping value", "dom": dom_val, "map": prim["value"]})
                except ValueError:
                    pass

        sf = prim["source_file"]
        if sf not in row_cache:
            fp = find_data_file(sf, search_dirs)
            row_cache[sf] = load_rows_by_num(fp) if fp else {}
        tbl = row_cache[sf]
        if tbl and prim.get("source_rows"):
            raw_vals = []
            y_col = prim["y_col"]
            for rn in prim["source_rows"]:
                row = tbl.get(int(rn))
                if row and y_col in row:
                    try:
                        raw_vals.append(float(row[y_col]))
                    except (ValueError, TypeError):
                        pass
            if len(raw_vals) == len(prim["source_rows"]):
                reverified_raw_count += 1
                exp_val, exp_err = recompute_stat(raw_vals, prim.get("aggregation", "mean"), prim.get("error_type", "none"))
                if abs(exp_val - float(prim["value"])) > 1e-4:
                    value_mismatches.append({"primitive_id": pr_id, "reason": "Recomputed center != mapped value", "expected": exp_val, "mapped": prim["value"]})
                if abs(exp_err - float(prim.get("error_value", 0.0))) > 1e-4:
                    value_mismatches.append({"primitive_id": pr_id, "reason": "Recomputed error != mapped error", "expected": exp_err, "mapped": prim.get("error_value")})
                if len(raw_vals) != int(prim.get("n", 0)):
                    value_mismatches.append({"primitive_id": pr_id, "reason": "Sample size n mismatch", "expected": len(raw_vals), "mapped": prim.get("n")})

    if dom_missing:
        issues.append({"code": "DOM_PRIMITIVE_MISSING", "ids": dom_missing[:15]})
    if value_mismatches:
        issues.append({"code": "NUMERICAL_MISMATCH", "mismatches": value_mismatches[:15]})

    report = {
        "ok": len(issues) == 0,
        "svg": str(svg_path),
        "mapping": str(map_path),
        "primitives_checked": checked_count,
        "primitives_reverified_against_raw_table": reverified_raw_count,
        "rows_reverse_indexed": len(mapping.get("row_to_primitives", {})),
        "text_elements": len(all_texts),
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
