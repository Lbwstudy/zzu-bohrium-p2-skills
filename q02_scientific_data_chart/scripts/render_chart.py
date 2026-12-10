#!/usr/bin/env python3
"""Render source-bound, multi-panel scientific data charts with bidirectional traceability.

Stdlib-first CLI tool for scientific-data-chart-skill (Challenge 2, workorder: source_value_chart).
Supports:
- Chart types: bar, grouped_bar, stacked_bar, line (with SD/SEM/CI95 error bars or bands),
  scatter (with hue + optional linear trendline), box, heatmap
- Multi-panel grids (a/b/c or A/B/C) styled by references/journal_styles.json
  (Nature, Science, Cell, IEEE, Academic_CJK)
- Exact primitive-to-row bidirectional mapping (source_mapping.json) + embedded SVG
  data-* attributes on every bar/point/box/cell/error-bar
- Real editable SVG (<text> preserved, never outlined) + real PDF & >=300 DPI PNG export
  via rsvg-convert / inkscape / cairosvg / pymupdf (or optional matplotlib engine).
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import shutil
import statistics
import subprocess
import sys
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape as xml_escape

SKILL_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_STYLES_PATH = SKILL_ROOT / "references" / "journal_styles.json"

PX_PER_MM = 3.7795275591
PX_PER_PT = 1.3333333333


def load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def try_float(val: Any) -> float | None:
    if val is None:
        return None
    s = str(val).strip()
    if s == "" or s.lower() in ("na", "nan", "null", "none", "-"):
        return None
    try:
        v = float(s)
        return v if math.isfinite(v) else None
    except ValueError:
        return None


def load_xlsx_rows(path: Path, sheet_name: str | None = None) -> tuple[list[str], list[dict[str, Any]]]:
    """Minimal stdlib XLSX reader (falls back cleanly when openpyxl/pandas are absent)."""
    try:
        import openpyxl  # type: ignore

        wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
        ws = wb[sheet_name] if (sheet_name and sheet_name in wb.sheetnames) else wb.active
        raw_rows = list(ws.iter_rows(values_only=True))
        wb.close()
        if not raw_rows:
            return [], []
        headers = [str(c).strip() if c is not None else f"col_{i}" for i, c in enumerate(raw_rows[0])]
        rows = []
        for idx, r in enumerate(raw_rows[1:], start=2):
            d = {headers[i]: ("" if i >= len(r) or r[i] is None else str(r[i])) for i in range(len(headers))}
            d["_row_num"] = idx
            rows.append(d)
        return headers, rows
    except Exception:
        pass
    # Pure stdlib zip+XML fallback for first worksheet
    with zipfile.ZipFile(path, "r") as zf:
        shared: list[str] = []
        if "xl/sharedStrings.xml" in zf.namelist():
            sroot = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in sroot.iter():
                if si.tag.endswith("}si"):
                    shared.append("".join(t.text or "" for t in si.iter() if t.tag.endswith("}t")))
        sheet_files = sorted(n for n in zf.namelist() if n.startswith("xl/worksheets/sheet") and n.endswith(".xml"))
        if not sheet_files:
            return [], []
        root = ET.fromstring(zf.read(sheet_files[0]))
        grid: list[list[str]] = []
        for row_el in root.iter():
            if not row_el.tag.endswith("}row"):
                continue
            vals: list[str] = []
            for c in row_el:
                if not c.tag.endswith("}c"):
                    continue
                ctype = c.attrib.get("t", "")
                v_el = next((ch for ch in c if ch.tag.endswith("}v")), None)
                is_el = next((ch for ch in c if ch.tag.endswith("}is")), None)
                if ctype == "s" and v_el is not None and v_el.text is not None:
                    vals.append(shared[int(v_el.text)])
                elif is_el is not None:
                    vals.append("".join(t.text or "" for t in is_el.iter() if t.tag.endswith("}t")))
                elif v_el is not None and v_el.text is not None:
                    vals.append(v_el.text)
                else:
                    vals.append("")
            if vals:
                grid.append(vals)
        if not grid:
            return [], []
        headers = [h.strip() or f"col_{i}" for i, h in enumerate(grid[0])]
        rows = []
        for idx, r in enumerate(grid[1:], start=2):
            d = {headers[i]: (r[i] if i < len(r) else "") for i in range(len(headers))}
            d["_row_num"] = idx
            rows.append(d)
        return headers, rows


def load_table(source_path: Path, sheet: str | None = None, header_row: int | None = None) -> tuple[list[str], list[dict[str, Any]]]:
    """Canonical multi-sheet & banner-aware table loader shared with inspect_data_table."""
    script_dir = str(Path(__file__).resolve().parent)
    if script_dir not in sys.path:
        sys.path.insert(0, script_dir)
    from inspect_data_table import load_table_file

    tbl = load_table_file(source_path, sheet=sheet, header_row=header_row)
    rows: list[dict[str, Any]] = []
    for rn, rec in zip(tbl["row_numbers_1based"], tbl["rows"]):
        item = dict(rec)
        item["_row_num"] = rn
        rows.append(item)
    return list(tbl["columns"]), rows


def resolve_source_path(source_str: str, base_dirs: list[Path]) -> Path:
    p = Path(source_str)
    if p.is_absolute() and p.exists():
        return p
    for d in base_dirs:
        cand = d / source_str
        if cand.exists():
            return cand
    raise FileNotFoundError(f"Source data file not found: {source_str} (searched {[str(d) for d in base_dirs]})")


def filter_rows(rows: list[dict[str, Any]], filt: dict[str, Any] | None) -> list[dict[str, Any]]:
    if not filt:
        return rows
    out = []
    for r in rows:
        keep = True
        for col, allowed in filt.items():
            rv = r.get(col)
            allowed_list = allowed if isinstance(allowed, list) else [allowed]
            allowed_str = {str(a).strip() for a in allowed_list}
            rv_f = try_float(rv)
            allowed_f = {try_float(a) for a in allowed_list if try_float(a) is not None}
            if str(rv).strip() not in allowed_str and not (rv_f is not None and rv_f in allowed_f):
                keep = False
                break
        if keep:
            out.append(r)
    return out


def compute_stat(vals: list[float], agg: str, err_type: str) -> tuple[float, float]:
    if not vals:
        return 0.0, 0.0
    if agg == "median":
        center = statistics.median(vals)
    elif agg == "sum":
        center = sum(vals)
    elif agg == "max":
        center = max(vals)
    elif agg == "min":
        center = min(vals)
    else:
        center = statistics.mean(vals)

    n = len(vals)
    if n < 2 or err_type in ("none", "", None):
        return center, 0.0
    sd = statistics.stdev(vals)
    if err_type == "sd":
        return center, sd
    if err_type == "sem":
        return center, sd / math.sqrt(n)
    if err_type in ("ci95", "ci"):
        # t_0.975 approximation for small n (fallback 1.96 for large n)
        t_table = {2: 12.706, 3: 4.303, 4: 3.182, 5: 2.776, 6: 2.571, 7: 2.447, 8: 2.365, 9: 2.306, 10: 2.262}
        t_crit = t_table.get(n, 1.96)
        return center, t_crit * (sd / math.sqrt(n))
    return center, 0.0


def nice_ticks(vmin: float, vmax: float, count: int = 5) -> list[float]:
    if vmax <= vmin:
        vmax = vmin + 1.0
    span = vmax - vmin
    raw_step = span / max(1, count)
    mag = 10 ** math.floor(math.log10(raw_step))
    norm = raw_step / mag
    if norm <= 1.2:
        step = 1.0 * mag
    elif norm <= 2.5:
        step = 2.0 * mag
    elif norm <= 5.5:
        step = 5.0 * mag
    else:
        step = 10.0 * mag
    start = math.ceil(vmin / step - 1e-9) * step
    ticks = []
    cur = start
    guard = 0
    while cur <= vmax + 1e-9 and guard < 20:
        ticks.append(round(cur, 8))
        cur += step
        guard += 1
    return ticks if ticks else [vmin, vmax]


def fmt_num(v: float) -> str:
    if abs(v - round(v)) < 1e-7 and abs(v) < 1e7:
        return str(int(round(v)))
    return f"{v:.3g}"


def format_axis_label(label: str, unit: str) -> str:
    label = (label or "").strip()
    unit = (unit or "").strip()
    if not unit:
        return label
    if f"({unit})" in label or f"[{unit}]" in label:
        return label
    return f"{label} ({unit})"


def draw_marker_svg(marker: str, cx: float, cy: float, r: float, fill: str, stroke: str, extra_attrs: str) -> str:
    if marker == "s":
        return f'<rect x="{cx - r:.2f}" y="{cy - r:.2f}" width="{2 * r:.2f}" height="{2 * r:.2f}" fill="{fill}" stroke="{stroke}" stroke-width="0.9" {extra_attrs}/>'
    if marker == "^":
        pts = f"{cx:.2f},{cy - r * 1.15:.2f} {cx + r * 1.1:.2f},{cy + r * 0.95:.2f} {cx - r * 1.1:.2f},{cy + r * 0.95:.2f}"
        return f'<polygon points="{pts}" fill="{fill}" stroke="{stroke}" stroke-width="0.9" {extra_attrs}/>'
    if marker == "D":
        pts = f"{cx:.2f},{cy - r * 1.15:.2f} {cx + r * 1.15:.2f},{cy:.2f} {cx:.2f},{cy + r * 1.15:.2f} {cx - r * 1.15:.2f},{cy:.2f}"
        return f'<polygon points="{pts}" fill="{fill}" stroke="{stroke}" stroke-width="0.9" {extra_attrs}/>'
    return f'<circle cx="{cx:.2f}" cy="{cy:.2f}" r="{r:.2f}" fill="{fill}" stroke="{stroke}" stroke-width="0.9" {extra_attrs}/>'


def heat_color(t: float) -> str:
    # Viridis-like perceptually uniform RGB interpolation (0..1)
    t = max(0.0, min(1.0, t))
    stops = [
        (0.0, (68, 1, 84)),
        (0.25, (59, 82, 139)),
        (0.50, (33, 145, 140)),
        (0.75, (94, 201, 98)),
        (1.0, (253, 231, 37)),
    ]
    for i in range(len(stops) - 1):
        t0, c0 = stops[i]
        t1, c1 = stops[i + 1]
        if t <= t1:
            f = (t - t0) / max(1e-9, t1 - t0)
            rgb = tuple(int(round(c0[k] + f * (c1[k] - c0[k]))) for k in range(3))
            return f"#{rgb[0]:02x}{rgb[1]:02x}{rgb[2]:02x}"
    return "#fde725"


def render_native_svg(
    spec: dict[str, Any],
    styles_cfg: dict[str, Any],
    base_dirs: list[Path],
    font_override: str | None = None,
) -> tuple[str, dict[str, Any]]:
    preset_name = str(spec.get("style_preset", "Nature"))
    presets = styles_cfg.get("presets", {})
    preset = presets.get(preset_name) or presets.get("Nature") or next(iter(presets.values()))

    col_layout = str(spec.get("column_layout", "double"))
    width_mm = float(spec.get("width_mm") or preset.get("column_widths_mm", {}).get(col_layout, 183))
    height_mm = float(spec.get("height_mm") or 92)
    scale = 1.35  # working viewBox pixels per 96dpi px for crisp legibility
    canvas_w = round(width_mm * PX_PER_MM * scale, 1)
    canvas_h = round(height_mm * PX_PER_MM * scale, 1)

    fonts_cfg = preset.get("fonts", {})
    font_list = list(fonts_cfg.get("cjk", [])) + list(fonts_cfg.get("latin", []))
    dedup_fonts = []
    for f in font_list:
        if f not in dedup_fonts:
            dedup_fonts.append(f)
    font_family = font_override or ", ".join(f"'{f}'" if " " in f else f for f in dedup_fonts)

    fs_pt = preset.get("font_sizes_pt", {})
    fs_fig_title = float(fs_pt.get("figure_title", 8.5)) * PX_PER_PT * scale
    fs_pan_lbl = float(fs_pt.get("panel_label", 8.5)) * PX_PER_PT * scale
    fs_pan_title = float(fs_pt.get("panel_title", 7.5)) * PX_PER_PT * scale
    fs_axis = float(fs_pt.get("axis_label", 7.0)) * PX_PER_PT * scale
    fs_tick = float(fs_pt.get("tick_label", 6.0)) * PX_PER_PT * scale
    fs_leg = float(fs_pt.get("legend_text", 6.0)) * PX_PER_PT * scale
    fs_sig = float(fs_pt.get("significance", 6.5)) * PX_PER_PT * scale

    lw_pt = preset.get("line_widths_pt", {})
    lw_axis = float(lw_pt.get("axis_spine", 0.6)) * PX_PER_PT * scale
    lw_grid = float(lw_pt.get("grid", 0.35)) * PX_PER_PT * scale
    lw_data = float(lw_pt.get("data_line", 1.1)) * PX_PER_PT * scale
    lw_err = float(lw_pt.get("error_bar", 0.65)) * PX_PER_PT * scale
    lw_bar = float(lw_pt.get("bar_edge", 0.5)) * PX_PER_PT * scale

    palette = list(preset.get("palette", ["#0072B2", "#D55E00", "#009E73", "#CC79A7", "#E69F00", "#56B4E9"]))
    markers = list(preset.get("markers", ["o", "s", "^", "D", "v"]))
    colors = preset.get("colors", {})
    bg_color = "none" if spec.get("transparent_bg") else colors.get("background", "#FFFFFF")
    axis_col = colors.get("axis", "#1F2933")
    text_col = colors.get("text", "#111827")
    muted_col = colors.get("muted_text", "#4B5563")
    grid_col = colors.get("grid", "#E5E7EB")
    err_col = colors.get("error_bar", "#1F2933")

    panels = list(spec.get("panels", []))
    layout = spec.get("layout") or {}
    n_rows = int(layout.get("rows", 1))
    n_cols = int(layout.get("cols", max(1, len(panels))))

    title_str = str(spec.get("title", "")).strip()
    caption_str = str(spec.get("caption", "")).strip()
    top_pad = 40.0 if title_str else 18.0
    bottom_pad = 24.0 if not caption_str else 34.0
    side_pad = 20.0
    col_gap = 28.0
    row_gap = 28.0

    cell_w = (canvas_w - 2 * side_pad - (n_cols - 1) * col_gap) / max(1, n_cols)
    cell_h = (canvas_h - top_pad - bottom_pad - (n_rows - 1) * row_gap) / max(1, n_rows)

    svg: list[str] = []
    meta = {
        "generator": "scientific-data-chart-skill/render_chart.py",
        "figure_id": spec.get("figure_id", "figure"),
        "style_preset": preset_name,
        "width_mm": width_mm,
        "height_mm": height_mm,
        "font_family": font_family,
        "dpi": spec.get("dpi", 300),
    }
    svg.append(
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width_mm}mm" height="{height_mm}mm" '
        f'viewBox="0 0 {canvas_w} {canvas_h}" data-style-preset="{xml_escape(preset_name)}" '
        f'data-figure-id="{xml_escape(str(spec.get("figure_id", "figure")))}">'
    )
    svg.append(f"  <metadata>{xml_escape(json.dumps(meta, ensure_ascii=False))}</metadata>")

    svg.append('  <g id="layer-background">')
    if bg_color != "none":
        svg.append(f'    <rect id="canvas-bg" x="0" y="0" width="{canvas_w}" height="{canvas_h}" fill="{bg_color}"/>')
    if title_str:
        svg.append(
            f'    <text id="figure-title" x="{canvas_w / 2.0:.1f}" y="{24.0:.1f}" text-anchor="middle" '
            f'font-family="{xml_escape(font_family)}" font-size="{fs_fig_title:.1f}" font-weight="700" '
            f'fill="{text_col}">{xml_escape(title_str)}</text>'
        )
    svg.append("  </g>")

    primitives_map: list[dict[str, Any]] = []
    reverse_row_map: dict[str, list[str]] = {}
    panel_summaries: list[dict[str, Any]] = []
    table_cache: dict[tuple[str, str | None], tuple[list[str], list[dict[str, Any]]]] = {}

    def register_prim(entry: dict[str, Any]) -> None:
        primitives_map.append(entry)
        sf = entry["source_file"]
        for rn in entry.get("source_rows", []):
            key = f"{sf}:row{rn}"
            reverse_row_map.setdefault(key, []).append(entry["primitive_id"])

    svg.append('  <g id="layer-panels">')
    for idx_p, pan in enumerate(panels):
        pid = str(pan.get("id") or chr(ord("a") + idx_p))
        r_idx = idx_p // n_cols
        c_idx = idx_p % n_cols
        ox = side_pad + c_idx * (cell_w + col_gap)
        oy = top_pad + r_idx * (cell_h + row_gap)

        src_rel = str(pan["source"])
        sheet = pan.get("sheet")
        hdr_row = pan.get("header_row")
        src_path = resolve_source_path(src_rel, base_dirs)
        ckey = (str(src_path), str(sheet) if sheet else None)
        if ckey not in table_cache:
            table_cache[ckey] = load_table(src_path, sheet, int(hdr_row) if hdr_row else None)
        headers, all_rows = table_cache[ckey]
        rows = filter_rows(all_rows, pan.get("filter"))

        ctype = str(pan.get("type", "grouped_bar")).lower()
        x_col = str(pan["x"])
        y_col = str(pan["y"])
        hue_col = pan.get("hue")
        agg = str(pan.get("aggregation", "mean")).lower()
        err_type = str(pan.get("error", "sd")).lower()
        err_label = str(pan.get("error_label", f"{agg} ± {err_type.upper()}" if err_type != "none" else agg))

        # Plot box margins inside panel cell
        m_left = 68.0
        m_right = 22.0 if ctype != "heatmap" else 56.0
        m_top = 44.0
        m_bottom = 58.0
        px0 = ox + m_left
        py0 = oy + m_top
        pw = max(100.0, cell_w - m_left - m_right)
        ph = max(80.0, cell_h - m_top - m_bottom)

        panel_lbl = pid.upper() if preset.get("panel_label_style") == "uppercase_bold" else pid.lower()
        svg.append(f'    <g id="panel-{xml_escape(pid)}" data-panel-id="{xml_escape(pid)}" data-chart-type="{xml_escape(ctype)}" data-source-file="{xml_escape(src_path.name)}">')
        svg.append(
            f'      <text id="panel-{xml_escape(pid)}-label" x="{ox + 6:.1f}" y="{oy + 16:.1f}" '
            f'font-family="{xml_escape(font_family)}" font-size="{fs_pan_lbl:.1f}" font-weight="700" fill="{text_col}">'
            f"{xml_escape(panel_lbl)}</text>"
        )
        ptitle = str(pan.get("title", "")).strip()
        if ptitle:
            svg.append(
                f'      <text id="panel-{xml_escape(pid)}-title" x="{px0 + pw / 2.0:.1f}" y="{oy + 16:.1f}" text-anchor="middle" '
                f'font-family="{xml_escape(font_family)}" font-size="{fs_pan_title:.1f}" font-weight="600" fill="{text_col}">'
                f"{xml_escape(ptitle)}</text>"
            )

        # Series & X ordering
        if hue_col:
            hues = list(pan.get("hue_order") or [])
            for r in rows:
                hv = str(r.get(hue_col, "")).strip()
                if hv and hv not in hues:
                    hues.append(hv)
        else:
            hues = [str(pan.get("series_label", y_col))]

        hue_color = {h: palette[i % len(palette)] for i, h in enumerate(hues)}
        hue_marker = {h: markers[i % len(markers)] for i, h in enumerate(hues)}

        # Axes helper
        def draw_axes_and_grid(y_min: float, y_max: float, x_ticks: list[tuple[float, str]]) -> list[float]:
            yt = nice_ticks(y_min, y_max, count=5)
            for tv in yt:
                ty = py0 + ph - ((tv - y_min) / max(1e-9, y_max - y_min)) * ph
                if preset.get("show_y_grid", True):
                    segs = []
                    gx_c = px0
                    while gx_c < px0 + pw - 0.5:
                        gx_e = min(px0 + pw, gx_c + 3.0)
                        segs.append(f"M {gx_c:.1f},{ty:.1f} L {gx_e:.1f},{ty:.1f}")
                        gx_c += 6.0
                    svg.append(
                        f'      <path d="{" ".join(segs)}" fill="none" stroke="{grid_col}" stroke-width="{lw_grid:.2f}"/>'
                    )
                svg.append(f'      <line x1="{px0 - 4:.1f}" y1="{ty:.1f}" x2="{px0:.1f}" y2="{ty:.1f}" stroke="{axis_col}" stroke-width="{lw_axis:.2f}"/>')
                svg.append(
                    f'      <text x="{px0 - 8:.1f}" y="{ty + fs_tick * 0.35:.1f}" text-anchor="end" '
                    f'font-family="{xml_escape(font_family)}" font-size="{fs_tick:.1f}" fill="{text_col}">{xml_escape(fmt_num(tv))}</text>'
                )
            # Spines
            svg.append(f'      <line x1="{px0:.1f}" y1="{py0:.1f}" x2="{px0:.1f}" y2="{py0 + ph:.1f}" stroke="{axis_col}" stroke-width="{lw_axis:.2f}"/>')
            svg.append(f'      <line x1="{px0:.1f}" y1="{py0 + ph:.1f}" x2="{px0 + pw:.1f}" y2="{py0 + ph:.1f}" stroke="{axis_col}" stroke-width="{lw_axis:.2f}"/>')
            if not preset.get("despine_top_right", True):
                svg.append(f'      <line x1="{px0:.1f}" y1="{py0:.1f}" x2="{px0 + pw:.1f}" y2="{py0:.1f}" stroke="{axis_col}" stroke-width="{lw_axis:.2f}"/>')
                svg.append(f'      <line x1="{px0 + pw:.1f}" y1="{py0:.1f}" x2="{px0 + pw:.1f}" y2="{py0 + ph:.1f}" stroke="{axis_col}" stroke-width="{lw_axis:.2f}"/>')
            rotate_x = any(len(tlab) > 10 for _, tlab in x_ticks)
            for tx, tlab in x_ticks:
                svg.append(f'      <line x1="{tx:.1f}" y1="{py0 + ph:.1f}" x2="{tx:.1f}" y2="{py0 + ph + 4:.1f}" stroke="{axis_col}" stroke-width="{lw_axis:.2f}"/>')
                if rotate_x:
                    ty_lbl = py0 + ph + 8.0 + fs_tick * 0.6
                    svg.append(
                        f'      <text x="{tx:.1f}" y="{ty_lbl:.1f}" text-anchor="end" transform="rotate(-30 {tx:.1f} {ty_lbl:.1f})" '
                        f'font-family="{xml_escape(font_family)}" font-size="{fs_tick:.1f}" fill="{text_col}">{xml_escape(tlab)}</text>'
                    )
                else:
                    svg.append(
                        f'      <text x="{tx:.1f}" y="{py0 + ph + 4 + fs_tick * 1.15:.1f}" text-anchor="middle" '
                        f'font-family="{xml_escape(font_family)}" font-size="{fs_tick:.1f}" fill="{text_col}">{xml_escape(tlab)}</text>'
                    )
            # Axis labels with units
            xl = format_axis_label(str(pan.get("x_label", x_col)), str(pan.get("x_unit", "")))
            yl = format_axis_label(str(pan.get("y_label", y_col)), str(pan.get("y_unit", "")))
            xl_y = py0 + ph + (52.0 if rotate_x else 42.0)
            svg.append(
                f'      <text id="panel-{xml_escape(pid)}-xlabel" x="{px0 + pw / 2.0:.1f}" y="{xl_y:.1f}" text-anchor="middle" '
                f'font-family="{xml_escape(font_family)}" font-size="{fs_axis:.1f}" font-weight="600" fill="{text_col}">{xml_escape(xl)}</text>'
            )
            svg.append(
                f'      <text id="panel-{xml_escape(pid)}-ylabel" x="{ox + 18.0:.1f}" y="{py0 + ph / 2.0:.1f}" text-anchor="middle" '
                f'transform="rotate(-90 {ox + 18.0:.1f} {py0 + ph / 2.0:.1f})" '
                f'font-family="{xml_escape(font_family)}" font-size="{fs_axis:.1f}" font-weight="600" fill="{text_col}">{xml_escape(yl)}</text>'
            )
            return yt

        def draw_legend(series_list: list[str], mode: str = "rect") -> None:
            if not series_list or (not hue_col and len(series_list) <= 1):
                return
            loc = str(pan.get("legend_loc", "upper left"))
            ltitle = str(pan.get("legend_title", "")).strip()
            item_h = fs_leg * 1.45
            max_txt = max([len(s) for s in series_list] + ([len(ltitle)] if ltitle else [0]))
            leg_w = max(84.0, max_txt * fs_leg * 0.64 + 34.0)
            leg_h = (item_h if ltitle else 0.0) + len(series_list) * item_h + 10.0
            lx = (px0 + pw - leg_w - 8.0) if "right" in loc else (px0 + 8.0)
            ly = (py0 + ph - leg_h - 8.0) if "lower" in loc else (py0 + 6.0)
            svg.append(f'      <g id="panel-{xml_escape(pid)}-legend" data-legend-series="{xml_escape(",".join(series_list))}">')
            svg.append(
                f'        <rect x="{lx:.1f}" y="{ly:.1f}" width="{leg_w:.1f}" height="{leg_h:.1f}" rx="4" ry="4" '
                f'fill="#FFFFFF" fill-opacity="0.90" stroke="#CBD5E1" stroke-width="0.7"/>'
            )
            cy = ly + 12.0
            if ltitle:
                svg.append(
                    f'        <text x="{lx + 8:.1f}" y="{cy:.1f}" font-family="{xml_escape(font_family)}" '
                    f'font-size="{fs_leg:.1f}" font-weight="700" fill="{text_col}">{xml_escape(ltitle)}</text>'
                )
                cy += item_h
            for s in series_list:
                col = hue_color[s]
                if mode == "line":
                    svg.append(f'        <line data-legend-item="{xml_escape(s)}" x1="{lx + 8:.1f}" y1="{cy - 3:.1f}" x2="{lx + 24:.1f}" y2="{cy - 3:.1f}" stroke="{col}" stroke-width="{lw_data:.2f}"/>')
                    svg.append("        " + draw_marker_svg(hue_marker[s], lx + 16.0, cy - 3.0, 3.0, col, "#FFFFFF", ""))
                else:
                    svg.append(f'        <rect data-legend-item="{xml_escape(s)}" x="{lx + 8:.1f}" y="{cy - 8.5:.1f}" width="12" height="8.5" rx="1.5" fill="{col}" stroke="{axis_col}" stroke-width="0.5"/>')
                svg.append(
                    f'        <text x="{lx + 28:.1f}" y="{cy:.1f}" font-family="{xml_escape(font_family)}" '
                    f'font-size="{fs_leg:.1f}" fill="{text_col}">{xml_escape(s)}</text>'
                )
                cy += item_h
            svg.append("      </g>")

        # Chart-type specific rendering
        panel_n_set: set[int] = set()

        if ctype in ("bar", "grouped_bar", "stacked_bar", "line", "box"):
            x_order = [str(x) for x in (pan.get("x_order") or [])]
            for r in rows:
                xv = str(r.get(x_col, "")).strip()
                if xv and xv not in x_order:
                    x_order.append(xv)

            # Group rows by (x_val, hue_val)
            grouped: dict[tuple[str, str], list[tuple[int, float]]] = {}
            for r in rows:
                xv = str(r.get(x_col, "")).strip()
                hv = str(r.get(hue_col, "")).strip() if hue_col else hues[0]
                yv = try_float(r.get(y_col))
                if yv is not None:
                    grouped.setdefault((xv, hv), []).append((int(r["_row_num"]), yv))

            stats_map: dict[tuple[str, str], dict[str, Any]] = {}
            all_y_bounds: list[float] = []
            for xv in x_order:
                stack_sum = 0.0
                for hv in hues:
                    pairs = grouped.get((xv, hv), [])
                    vals = [p[1] for p in pairs]
                    rnums = [p[0] for p in pairs]
                    if vals:
                        center, err = compute_stat(vals, agg, err_type)
                        stats_map[(xv, hv)] = {"center": center, "err": err, "n": len(vals), "rows": rnums, "vals": vals}
                        panel_n_set.add(len(vals))
                        if ctype == "stacked_bar":
                            stack_sum += center
                            all_y_bounds.append(stack_sum)
                        elif ctype == "box":
                            all_y_bounds.extend(vals)
                        else:
                            all_y_bounds.extend([center + err, max(0.0, center - err) if "bar" in ctype else center - err])

            y_lim = pan.get("y_lim")
            if isinstance(y_lim, list) and len(y_lim) == 2:
                y_min, y_max = float(y_lim[0]), float(y_lim[1])
            else:
                y_min = 0.0 if "bar" in ctype else min(all_y_bounds + [0.0])
                raw_max = max(all_y_bounds + [1.0])
                y_max = raw_max * 1.18 if raw_max > 0 else 1.0

            def map_y(val: float) -> float:
                return py0 + ph - ((val - y_min) / max(1e-9, y_max - y_min)) * ph

            n_x = max(1, len(x_order))
            if ctype == "line":
                x_centers = {xv: px0 + (0.08 + 0.84 * (i / max(1, n_x - 1))) * pw if n_x > 1 else px0 + pw / 2.0 for i, xv in enumerate(x_order)}
            else:
                slot_w = pw / n_x
                x_centers = {xv: px0 + (i + 0.5) * slot_w for i, xv in enumerate(x_order)}

            draw_axes_and_grid(y_min, y_max, [(x_centers[xv], xv) for xv in x_order])

            bar_centers: dict[tuple[str, str], tuple[float, float]] = {}  # (x, h) -> (cx, top_y_with_err)

            if ctype in ("bar", "grouped_bar"):
                slot_w = pw / n_x
                group_w = slot_w * 0.72
                bw = group_w / max(1, len(hues))
                for xi, xv in enumerate(x_order):
                    gx0 = x_centers[xv] - group_w / 2.0
                    for hi, hv in enumerate(hues):
                        st = stats_map.get((xv, hv))
                        if not st:
                            continue
                        bx = gx0 + hi * bw
                        y_top = map_y(st["center"])
                        y_base = map_y(max(y_min, 0.0))
                        bh = max(0.5, y_base - y_top)
                        prim_id = f"prim-{pid}-bar-{xi}-{hi}"
                        row_str = ",".join(str(rn) for rn in st["rows"])
                        col = hue_color[hv]
                        svg.append(
                            f'      <rect id="{xml_escape(prim_id)}" x="{bx:.2f}" y="{y_top:.2f}" width="{bw - 1.5:.2f}" height="{bh:.2f}" '
                            f'fill="{col}" stroke="{axis_col}" stroke-width="{lw_bar:.2f}" '
                            f'data-panel="{xml_escape(pid)}" data-series="{xml_escape(hv)}" data-x="{xml_escape(xv)}" '
                            f'data-value="{st["center"]:.6g}" data-error="{st["err"]:.6g}" data-error-type="{xml_escape(err_type)}" '
                            f'data-n="{st["n"]}" data-source-file="{xml_escape(src_path.name)}" data-source-rows="{row_str}"/>'
                        )
                        cx = bx + (bw - 1.5) / 2.0
                        top_err_y = y_top
                        if st["err"] > 0:
                            ye1 = map_y(st["center"] + st["err"])
                            ye2 = map_y(st["center"] - st["err"])
                            top_err_y = ye1
                            cap = min(5.0, bw * 0.25)
                            svg.append(f'      <line x1="{cx:.2f}" y1="{ye1:.2f}" x2="{cx:.2f}" y2="{ye2:.2f}" stroke="{err_col}" stroke-width="{lw_err:.2f}"/>')
                            svg.append(f'      <line x1="{cx - cap:.2f}" y1="{ye1:.2f}" x2="{cx + cap:.2f}" y2="{ye1:.2f}" stroke="{err_col}" stroke-width="{lw_err:.2f}"/>')
                            svg.append(f'      <line x1="{cx - cap:.2f}" y1="{ye2:.2f}" x2="{cx + cap:.2f}" y2="{ye2:.2f}" stroke="{err_col}" stroke-width="{lw_err:.2f}"/>')
                        bar_centers[(xv, hv)] = (cx, top_err_y)
                        register_prim({
                            "primitive_id": prim_id,
                            "panel": pid,
                            "type": ctype,
                            "series": hv,
                            "x_value": xv,
                            "x_col": x_col,
                            "y_col": y_col,
                            "hue_col": hue_col,
                            "source_file": src_path.name,
                            "source_rows": st["rows"],
                            "raw_values": st["vals"],
                            "aggregation": agg,
                            "value": round(st["center"], 6),
                            "error_type": err_type,
                            "error_value": round(st["err"], 6),
                            "n": st["n"],
                        })
                # Significance brackets
                sig_level = 0
                for sig in pan.get("significance", []):
                    xg = str(sig.get("x_group", ""))
                    g1, g2 = str(sig.get("group1", "")), str(sig.get("group2", ""))
                    if (xg, g1) in bar_centers and (xg, g2) in bar_centers:
                        x1, y1 = bar_centers[(xg, g1)]
                        x2, y2 = bar_centers[(xg, g2)]
                        by = min(y1, y2) - 8.0 - sig_level * 15.0
                        sig_level += 1
                        svg.append(
                            f'      <path d="M {x1:.1f},{by + 4:.1f} L {x1:.1f},{by:.1f} L {x2:.1f},{by:.1f} L {x2:.1f},{by + 4:.1f}" '
                            f'fill="none" stroke="{axis_col}" stroke-width="{lw_axis:.2f}" data-sig-source="{xml_escape(str(sig.get("source_note", "")))}"/>'
                        )
                        svg.append(
                            f'      <text x="{(x1 + x2) / 2.0:.1f}" y="{by - 2.5:.1f}" text-anchor="middle" '
                            f'font-family="{xml_escape(font_family)}" font-size="{fs_sig:.1f}" font-weight="600" fill="{text_col}">'
                            f"{xml_escape(str(sig.get('label', '*')))}</text>"
                        )
                draw_legend(hues, mode="rect")

            elif ctype == "stacked_bar":
                slot_w = pw / n_x
                bw = slot_w * 0.52
                for xi, xv in enumerate(x_order):
                    cum = 0.0
                    for hi, hv in enumerate(hues):
                        st = stats_map.get((xv, hv))
                        if not st:
                            continue
                        y0_px = map_y(cum)
                        cum += st["center"]
                        y1_px = map_y(cum)
                        prim_id = f"prim-{pid}-sbar-{xi}-{hi}"
                        row_str = ",".join(str(rn) for rn in st["rows"])
                        svg.append(
                            f'      <rect id="{xml_escape(prim_id)}" x="{x_centers[xv] - bw / 2.0:.2f}" y="{y1_px:.2f}" width="{bw:.2f}" height="{max(0.5, y0_px - y1_px):.2f}" '
                            f'fill="{hue_color[hv]}" stroke="{axis_col}" stroke-width="{lw_bar:.2f}" '
                            f'data-panel="{xml_escape(pid)}" data-series="{xml_escape(hv)}" data-x="{xml_escape(xv)}" '
                            f'data-value="{st["center"]:.6g}" data-n="{st["n"]}" data-source-file="{xml_escape(src_path.name)}" data-source-rows="{row_str}"/>'
                        )
                        register_prim({
                            "primitive_id": prim_id, "panel": pid, "type": ctype, "series": hv, "x_value": xv,
                            "x_col": x_col, "y_col": y_col, "hue_col": hue_col, "source_file": src_path.name,
                            "source_rows": st["rows"], "raw_values": st["vals"], "aggregation": agg,
                            "value": round(st["center"], 6), "error_type": "none", "error_value": 0.0, "n": st["n"],
                        })
                draw_legend(hues, mode="rect")

            elif ctype == "line":
                err_style = str(pan.get("error_style", "bar")).lower()
                for hi, hv in enumerate(hues):
                    pts_info = []
                    for xi, xv in enumerate(x_order):
                        st = stats_map.get((xv, hv))
                        if st:
                            pts_info.append((xi, xv, x_centers[xv], map_y(st["center"]), st))
                    if not pts_info:
                        continue
                    col = hue_color[hv]
                    if err_style == "band":
                        upper = " ".join(f"{pt[2]:.2f},{map_y(pt[4]['center'] + pt[4]['err']):.2f}" for pt in pts_info)
                        lower = " ".join(f"{pt[2]:.2f},{map_y(pt[4]['center'] - pt[4]['err']):.2f}" for pt in reversed(pts_info))
                        svg.append(f'      <polygon points="{upper} {lower}" fill="{col}" fill-opacity="0.18" stroke="none"/>')
                    d_str = " ".join(("M" if i == 0 else "L") + f" {pt[2]:.2f},{pt[3]:.2f}" for i, pt in enumerate(pts_info))
                    svg.append(f'      <path id="prim-{xml_escape(pid)}-line-{hi}" d="{d_str}" fill="none" stroke="{col}" stroke-width="{lw_data:.2f}" data-series="{xml_escape(hv)}"/>')
                    for xi, xv, cx, cy, st in pts_info:
                        prim_id = f"prim-{pid}-pt-{hi}-{xi}"
                        row_str = ",".join(str(rn) for rn in st["rows"])
                        if err_style != "band" and st["err"] > 0:
                            ye1 = map_y(st["center"] + st["err"])
                            ye2 = map_y(st["center"] - st["err"])
                            svg.append(f'      <line x1="{cx:.2f}" y1="{ye1:.2f}" x2="{cx:.2f}" y2="{ye2:.2f}" stroke="{col}" stroke-width="{lw_err:.2f}"/>')
                            svg.append(f'      <line x1="{cx - 3.5:.2f}" y1="{ye1:.2f}" x2="{cx + 3.5:.2f}" y2="{ye1:.2f}" stroke="{col}" stroke-width="{lw_err:.2f}"/>')
                            svg.append(f'      <line x1="{cx - 3.5:.2f}" y1="{ye2:.2f}" x2="{cx + 3.5:.2f}" y2="{ye2:.2f}" stroke="{col}" stroke-width="{lw_err:.2f}"/>')
                        attrs = (
                            f'id="{xml_escape(prim_id)}" data-panel="{xml_escape(pid)}" data-series="{xml_escape(hv)}" '
                            f'data-x="{xml_escape(xv)}" data-value="{st["center"]:.6g}" data-error="{st["err"]:.6g}" '
                            f'data-error-type="{xml_escape(err_type)}" data-n="{st["n"]}" '
                            f'data-source-file="{xml_escape(src_path.name)}" data-source-rows="{row_str}"'
                        )
                        svg.append("      " + draw_marker_svg(hue_marker[hv], cx, cy, 4.0, col, "#FFFFFF", attrs))
                        register_prim({
                            "primitive_id": prim_id, "panel": pid, "type": "line_point", "series": hv, "x_value": xv,
                            "x_col": x_col, "y_col": y_col, "hue_col": hue_col, "source_file": src_path.name,
                            "source_rows": st["rows"], "raw_values": st["vals"], "aggregation": agg,
                            "value": round(st["center"], 6), "error_type": err_type, "error_value": round(st["err"], 6), "n": st["n"],
                        })
                draw_legend(hues, mode="line")

            elif ctype == "box":
                slot_w = pw / n_x
                bw = min(38.0, (slot_w * 0.65) / max(1, len(hues)))
                for xi, xv in enumerate(x_order):
                    gx0 = x_centers[xv] - (bw * len(hues)) / 2.0
                    for hi, hv in enumerate(hues):
                        st = stats_map.get((xv, hv))
                        if not st or not st["vals"]:
                            continue
                        sv = sorted(st["vals"])
                        q2 = statistics.median(sv)
                        lo_half = sv[: max(1, len(sv) // 2)]
                        hi_half = sv[len(sv) // 2 :]
                        q1 = statistics.median(lo_half)
                        q3 = statistics.median(hi_half)
                        wmin, wmax = sv[0], sv[-1]
                        bx = gx0 + hi * bw
                        cx = bx + bw / 2.0
                        col = hue_color[hv]
                        prim_id = f"prim-{pid}-box-{xi}-{hi}"
                        row_str = ",".join(str(rn) for rn in st["rows"])
                        svg.append(f'      <line x1="{cx:.2f}" y1="{map_y(wmax):.2f}" x2="{cx:.2f}" y2="{map_y(wmin):.2f}" stroke="{axis_col}" stroke-width="{lw_err:.2f}"/>')
                        svg.append(
                            f'      <rect id="{xml_escape(prim_id)}" x="{bx + 1.5:.2f}" y="{map_y(q3):.2f}" width="{bw - 3:.2f}" height="{max(1.5, map_y(q1) - map_y(q3)):.2f}" '
                            f'fill="{col}" fill-opacity="0.72" stroke="{axis_col}" stroke-width="{lw_bar:.2f}" '
                            f'data-panel="{xml_escape(pid)}" data-series="{xml_escape(hv)}" data-x="{xml_escape(xv)}" '
                            f'data-value="{q2:.6g}" data-n="{st["n"]}" data-source-file="{xml_escape(src_path.name)}" data-source-rows="{row_str}"/>'
                        )
                        svg.append(f'      <line x1="{bx + 1.5:.2f}" y1="{map_y(q2):.2f}" x2="{bx + bw - 1.5:.2f}" y2="{map_y(q2):.2f}" stroke="#111827" stroke-width="{lw_data:.2f}"/>')
                        register_prim({
                            "primitive_id": prim_id, "panel": pid, "type": "box", "series": hv, "x_value": xv,
                            "x_col": x_col, "y_col": y_col, "hue_col": hue_col, "source_file": src_path.name,
                            "source_rows": st["rows"], "raw_values": st["vals"], "aggregation": "median",
                            "value": round(q2, 6), "error_type": "iqr", "error_value": round(q3 - q1, 6), "n": st["n"],
                        })
                draw_legend(hues, mode="rect")

        elif ctype == "scatter":
            pts = []
            for r in rows:
                xf, yf = try_float(r.get(x_col)), try_float(r.get(y_col))
                if xf is not None and yf is not None:
                    hv = str(r.get(hue_col, "")).strip() if hue_col else hues[0]
                    pts.append((int(r["_row_num"]), xf, yf, hv))
            xs = [p[1] for p in pts] or [0.0, 1.0]
            ys = [p[2] for p in pts] or [0.0, 1.0]
            x_min, x_max = min(xs), max(xs)
            y_min, y_max = (float(pan["y_lim"][0]), float(pan["y_lim"][1])) if pan.get("y_lim") else (min(ys), max(ys))
            dx_pad = max(1e-6, (x_max - x_min) * 0.08)
            dy_pad = max(1e-6, (y_max - y_min) * 0.10)
            x_min -= dx_pad
            x_max += dx_pad
            if not pan.get("y_lim"):
                y_min -= dy_pad
                y_max += dy_pad
            xt = nice_ticks(x_min, x_max, 5)
            draw_axes_and_grid(y_min, y_max, [(px0 + ((t - x_min) / max(1e-9, x_max - x_min)) * pw, fmt_num(t)) for t in xt])
            for idx_pt, (rn, xf, yf, hv) in enumerate(pts):
                cx = px0 + ((xf - x_min) / max(1e-9, x_max - x_min)) * pw
                cy = py0 + ph - ((yf - y_min) / max(1e-9, y_max - y_min)) * ph
                prim_id = f"prim-{pid}-sc-{idx_pt}"
                col = hue_color.get(hv, palette[0])
                attrs = (
                    f'id="{xml_escape(prim_id)}" data-panel="{xml_escape(pid)}" data-series="{xml_escape(hv)}" '
                    f'data-x="{xf:.6g}" data-value="{yf:.6g}" data-n="1" '
                    f'data-source-file="{xml_escape(src_path.name)}" data-source-rows="{rn}"'
                )
                svg.append("      " + draw_marker_svg(hue_marker.get(hv, "o"), cx, cy, 4.0, col, "#FFFFFF", attrs))
                register_prim({
                    "primitive_id": prim_id, "panel": pid, "type": "scatter", "series": hv, "x_value": xf,
                    "x_col": x_col, "y_col": y_col, "hue_col": hue_col, "source_file": src_path.name,
                    "source_rows": [rn], "raw_values": [yf], "aggregation": "raw",
                    "value": round(yf, 6), "error_type": "none", "error_value": 0.0, "n": 1,
                })
            panel_n_set.add(len(pts))
            draw_legend(hues, mode="rect")

        elif ctype == "heatmap":
            z_col = str(pan.get("value", y_col))
            x_cats = list(dict.fromkeys(str(r.get(x_col, "")).strip() for r in rows if str(r.get(x_col, "")).strip()))
            y_cats = list(dict.fromkeys(str(r.get(y_col, "")).strip() for r in rows if str(r.get(y_col, "")).strip()))
            grid_vals: dict[tuple[str, str], tuple[int, float]] = {}
            for r in rows:
                xv, yv, zv = str(r.get(x_col, "")).strip(), str(r.get(y_col, "")).strip(), try_float(r.get(z_col))
                if xv and yv and zv is not None:
                    grid_vals[(xv, yv)] = (int(r["_row_num"]), zv)
            all_z = [v[1] for v in grid_vals.values()] or [0.0, 1.0]
            zmin, zmax = min(all_z), max(all_z)
            cw = pw / max(1, len(x_cats))
            ch = ph / max(1, len(y_cats))
            for xi, xv in enumerate(x_cats):
                svg.append(f'      <text x="{px0 + (xi + 0.5) * cw:.1f}" y="{py0 + ph + 14:.1f}" text-anchor="middle" font-family="{xml_escape(font_family)}" font-size="{fs_tick:.1f}" fill="{text_col}">{xml_escape(xv)}</text>')
            for yi, yv in enumerate(y_cats):
                svg.append(f'      <text x="{px0 - 6:.1f}" y="{py0 + (yi + 0.5) * ch + fs_tick * 0.35:.1f}" text-anchor="end" font-family="{xml_escape(font_family)}" font-size="{fs_tick:.1f}" fill="{text_col}">{xml_escape(yv)}</text>')
                for xi, xv in enumerate(x_cats):
                    entry = grid_vals.get((xv, yv))
                    if not entry:
                        continue
                    rn, zv = entry
                    t = (zv - zmin) / max(1e-9, zmax - zmin)
                    col = heat_color(t)
                    prim_id = f"prim-{pid}-hm-{yi}-{xi}"
                    cx0, cy0 = px0 + xi * cw, py0 + yi * ch
                    svg.append(
                        f'      <rect id="{xml_escape(prim_id)}" x="{cx0:.2f}" y="{cy0:.2f}" width="{cw:.2f}" height="{ch:.2f}" '
                        f'fill="{col}" stroke="#FFFFFF" stroke-width="0.8" data-panel="{xml_escape(pid)}" '
                        f'data-x="{xml_escape(xv)}" data-y="{xml_escape(yv)}" data-value="{zv:.6g}" '
                        f'data-source-file="{xml_escape(src_path.name)}" data-source-rows="{rn}"/>'
                    )
                    txt_c = "#111827" if t > 0.6 else "#FFFFFF"
                    svg.append(f'      <text x="{cx0 + cw / 2:.1f}" y="{cy0 + ch / 2 + fs_tick * 0.35:.1f}" text-anchor="middle" font-family="{xml_escape(font_family)}" font-size="{fs_tick:.1f}" fill="{txt_c}">{fmt_num(zv)}</text>')
                    register_prim({
                        "primitive_id": prim_id, "panel": pid, "type": "heatmap_cell", "series": yv, "x_value": xv,
                        "x_col": x_col, "y_col": z_col, "hue_col": y_col, "source_file": src_path.name,
                        "source_rows": [rn], "raw_values": [zv], "aggregation": "raw",
                        "value": round(zv, 6), "error_type": "none", "error_value": 0.0, "n": 1,
                    })

        # Panel footnote disclosing error bar type and sample size n
        note_parts = []
        if err_type != "none" and ctype in ("bar", "grouped_bar", "line"):
            note_parts.append(err_label)
        if pan.get("show_n", True) and panel_n_set:
            n_desc = f"n = {next(iter(panel_n_set))}" if len(panel_n_set) == 1 else f"n = {min(panel_n_set)}–{max(panel_n_set)}"
            note_parts.append(n_desc)
        if note_parts:
            svg.append(
                f'      <text id="panel-{xml_escape(pid)}-note" x="{px0 + pw / 2.0:.1f}" y="{oy + 33:.1f}" text-anchor="middle" '
                f'font-family="{xml_escape(font_family)}" font-size="{fs_tick:.1f}" fill="{muted_col}">'
                f"{xml_escape(' | '.join(note_parts))}</text>"
            )

        svg.append("    </g>")
        panel_summaries.append({
            "panel_id": pid,
            "type": ctype,
            "source_file": src_path.name,
            "x_col": x_col,
            "x_unit": pan.get("x_unit", ""),
            "y_col": y_col,
            "y_unit": pan.get("y_unit", ""),
            "hue_col": hue_col,
            "series": hues,
            "error_type": err_type,
            "error_label": err_label,
            "n_values": sorted(panel_n_set),
        })
    svg.append("  </g>")

    svg.append('  <g id="layer-annotations">')
    if caption_str:
        short_cap = caption_str if len(caption_str) <= 135 else caption_str[:132] + "..."
        svg.append(
            f'    <text id="figure-caption-note" x="{side_pad:.1f}" y="{canvas_h - 10.0:.1f}" '
            f'font-family="{xml_escape(font_family)}" font-size="{fs_tick * 0.92:.1f}" fill="{muted_col}">'
            f"{xml_escape(short_cap)}</text>"
        )
    svg.append("  </g>")
    svg.append("</svg>")

    mapping = {
        "schema_version": "1.0",
        "figure_id": spec.get("figure_id", "figure"),
        "style_preset": preset_name,
        "entities_expected": spec.get("entities", []),
        "caption": caption_str,
        "panels": panel_summaries,
        "primitive_count": len(primitives_map),
        "primitives": primitives_map,
        "row_to_primitives": reverse_row_map,
    }
    return "\n".join(svg) + "\n", mapping


def export_svg_outputs(svg_path: Path, out_pdf: Path | None, out_png: Path | None, dpi: int) -> dict[str, Any]:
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
            res["artifacts"]["png"] = {"path": str(out_png), "bytes": out_png.stat().st_size, "dpi": dpi}
    return res


def _matplotlib_available() -> bool:
    try:
        import matplotlib  # noqa: F401
        return True
    except Exception:
        return False


def main() -> int:
    parser = argparse.ArgumentParser(description="Render source-bound scientific data chart with bidirectional traceability (Matplotlib + pure-SVG dual engine).")
    parser.add_argument("--spec", required=True, help="Path to chart_spec.json")
    parser.add_argument("--data-dir", help="Optional directory containing source CSV/TSV/XLSX/JSON files")
    parser.add_argument("--styles", default=str(DEFAULT_STYLES_PATH), help="Path to journal_styles.json")
    parser.add_argument("--font-family", help="Optional verified font-family stack from probe_env_and_case.py")
    parser.add_argument("--engine", choices=["auto", "matplotlib", "svg"], default="auto", help="Chart rendering backend (default: auto -> matplotlib when available, else pure svg)")
    parser.add_argument("--out-svg", required=True, help="Output editable SVG path")
    parser.add_argument("--out-pdf", help="Output PDF path")
    parser.add_argument("--out-png", help="Output PNG path")
    parser.add_argument("--out-map", required=True, help="Output bidirectional source_mapping.json path")
    parser.add_argument("--dpi", type=int, default=300, help="Raster DPI for PNG preview")
    args = parser.parse_args()

    spec_path = Path(args.spec)
    styles_path = Path(args.styles)
    spec = load_json(spec_path)
    styles_cfg = load_json(styles_path)

    base_dirs = [spec_path.parent]
    if args.data_dir:
        base_dirs.insert(0, Path(args.data_dir))
    base_dirs.append(Path.cwd())

    out_svg = Path(args.out_svg)
    out_pdf = Path(args.out_pdf) if args.out_pdf else None
    out_png = Path(args.out_png) if args.out_png else None
    out_map = Path(args.out_map)

    use_mpl = (args.engine == "matplotlib") or (args.engine == "auto" and _matplotlib_available())
    engine_used = "svg"
    if use_mpl:
        script_dir = str(Path(__file__).resolve().parent)
        if script_dir not in sys.path:
            sys.path.insert(0, script_dir)
        try:
            from mpl_chart_engine import render_matplotlib_spec
            mapping, exp = render_matplotlib_spec(
                spec=spec,
                styles_cfg=styles_cfg,
                base_dirs=base_dirs,
                out_svg=out_svg,
                out_pdf=out_pdf,
                out_png=out_png,
                dpi=args.dpi,
                font_override=args.font_family,
            )
            engine_used = "matplotlib"
        except Exception as exc:
            if args.engine == "matplotlib":
                print(json.dumps({"ok": False, "error": f"Matplotlib engine failed: {exc}"}, ensure_ascii=False), file=sys.stderr)
                return 1
            # Graceful fallback to pure-SVG engine in auto mode
            svg_text, mapping = render_native_svg(spec, styles_cfg, base_dirs, font_override=args.font_family)
            out_svg.parent.mkdir(parents=True, exist_ok=True)
            out_svg.write_text(svg_text, encoding="utf-8")
            exp = export_svg_outputs(out_svg, out_pdf, out_png, args.dpi)
            exp.setdefault("limitations", []).append(f"Matplotlib fallback triggered: {exc}")
            engine_used = "svg"
    else:
        svg_text, mapping = render_native_svg(spec, styles_cfg, base_dirs, font_override=args.font_family)
        out_svg.parent.mkdir(parents=True, exist_ok=True)
        out_svg.write_text(svg_text, encoding="utf-8")
        exp = export_svg_outputs(out_svg, out_pdf, out_png, args.dpi)
        engine_used = "svg"

    out_map.parent.mkdir(parents=True, exist_ok=True)
    out_map.write_text(json.dumps(mapping, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(json.dumps({
        "ok": True,
        "engine": engine_used,
        "out_svg": str(out_svg),
        "out_map": str(out_map),
        "panels": len(mapping["panels"]),
        "primitives": mapping["primitive_count"],
        "rows_linked": len(mapping["row_to_primitives"]),
        "export": exp,
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
