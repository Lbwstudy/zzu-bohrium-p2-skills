#!/usr/bin/env python3
"""Publication-grade Matplotlib editable-SVG chart engine & reusable helper for Challenge 2.

Features:
- Enforces svg.fonttype='none' (editable <text>, never outlined paths) & pdf.fonttype=42.
- Supports 11 chart types: bar, grouped_bar, stacked_bar, line (bar/band error),
  scatter (OLS trendline), box, violin, paired, volcano, survival (Kaplan-Meier), heatmap.
- Native multi-sheet XLSX, banner-header, wide-table melt, and pre-aggregated table support
  via shared inspect_data_table.load_table_file().
- Injects exact data-source-* provenance attributes into Matplotlib SVG DOM via gid post-pass
  and builds bidirectional source_mapping.json verifiable by audit_chart_annotations.py.
- Also importable directly (apply_journal_style, save_traceable_figure) for custom plots.
"""

from __future__ import annotations

import hashlib
import math
import statistics
import textwrap
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from inspect_data_table import load_table_file, parse_number, t_critical_95

SVG_NS = "http://www.w3.org/2000/svg"
ET.register_namespace("", SVG_NS)


def _has_cjk(text: str) -> bool:
    return any(0x2E80 <= ord(ch) <= 0x9FFF for ch in (text or ""))


def _spec_has_cjk(spec: dict[str, Any]) -> bool:
    chunks = [str(spec.get("title", "")), str(spec.get("caption", ""))]
    for p in spec.get("panels", []):
        for k in ("title", "x_label", "y_label", "legend_title", "colorbar_label"):
            chunks.append(str(p.get(k, "")))
    return any(_has_cjk(c) for c in chunks)


def _format_panel_label(pid: str, style: str) -> str:
    if style == "uppercase_bold":
        return pid.upper()
    if style == "parenthesized_lowercase":
        return f"({pid.lower()})"
    return pid.lower()


def _compute_stats(vals: list[float], agg: str, err_type: str) -> tuple[float, float]:
    n = len(vals)
    if n == 0:
        return 0.0, 0.0
    center = statistics.median(vals) if agg == "median" else statistics.fmean(vals)
    if n < 2 or err_type in ("none", "", None):
        return center, 0.0
    sd = statistics.stdev(vals)
    if err_type == "sd":
        return center, sd
    if err_type == "sem":
        return center, sd / math.sqrt(n)
    if err_type in ("ci95", "ci"):
        return center, t_critical_95(n - 1) * (sd / math.sqrt(n))
    return center, 0.0


def _resolve_source(src_name: str, base_dirs: list[Path]) -> Path:
    p = Path(src_name)
    if p.is_absolute() and p.exists():
        return p
    for bd in base_dirs:
        cand = bd / src_name
        if cand.exists():
            return cand.resolve()
    raise FileNotFoundError(f"Data source not found: {src_name} (searched {[str(b) for b in base_dirs]})")


def _filter_rows(rows: list[dict[str, Any]], row_nums: list[int], flt: dict[str, Any] | None) -> tuple[list[dict[str, Any]], list[int]]:
    if not flt:
        return rows, row_nums
    out_r: list[dict[str, Any]] = []
    out_n: list[int] = []
    for r, rn in zip(rows, row_nums):
        ok = True
        for k, allowed in flt.items():
            val = str(r.get(k, "")).strip()
            allowed_list = [str(a).strip() for a in (allowed if isinstance(allowed, list) else [allowed])]
            if val not in allowed_list:
                # Try numeric match (e.g. "2.0" == "2")
                vn = parse_number(val)
                if vn is None or not any(parse_number(a) is not None and abs(vn - float(parse_number(a))) < 1e-9 for a in allowed_list):
                    ok = False
                    break
        if ok:
            out_r.append(r)
            out_n.append(rn)
    return out_r, out_n


def _axis_title(label: str, unit: str) -> str:
    label = (label or "").strip()
    unit = (unit or "").strip()
    if not unit:
        return label
    if f"({unit})" in label or f"[{unit}]" in label:
        return label
    return f"{label} ({unit})"


def _available_mpl_fonts() -> set[str]:
    try:
        from matplotlib import font_manager
        return {f.name for f in font_manager.fontManager.ttflist}
    except Exception:
        return set()


def apply_journal_style(
    preset: dict[str, Any],
    font_override: str | None = None,
    use_cjk: bool = False,
) -> list[str]:
    """Apply publication-grade rcParams (svg.fonttype='none', pdf.fonttype=42, verified fonts)."""
    import matplotlib as mpl

    mpl.use("Agg", force=False)
    installed = _available_mpl_fonts()
    fonts_cfg = preset.get("fonts", {})
    raw_chain: list[str] = []
    if font_override:
        raw_chain.extend([x.strip().strip("'\"") for x in font_override.split(",") if x.strip()])
    if use_cjk:
        raw_chain.extend(fonts_cfg.get("cjk", []))
    raw_chain.extend(fonts_cfg.get("latin", ["DejaVu Sans", "Arial", "Helvetica"]))
    raw_chain.extend(["Noto Sans CJK SC", "Microsoft YaHei", "WenQuanYi Micro Hei", "SimHei", "DejaVu Sans"])

    dedup: list[str] = []
    for f in raw_chain:
        if f.lower() in ("sans-serif", "serif", "monospace"):
            continue
        if f not in dedup and (not installed or f in installed):
            dedup.append(f)
    if not dedup:
        dedup = ["DejaVu Sans"]

    fs = preset.get("font_sizes_pt", {})
    lw = preset.get("line_widths_pt", {})
    cols = preset.get("colors", {})

    mpl.rcParams.update({
        "svg.fonttype": "none",
        "pdf.fonttype": 42,
        "ps.fonttype": 42,
        "font.family": "sans-serif",
        "font.sans-serif": dedup,
        "axes.unicode_minus": False,
        "axes.edgecolor": cols.get("axis", "#1F2933"),
        "axes.linewidth": float(lw.get("axis_spine", 0.65)),
        "axes.labelcolor": cols.get("text", "#111827"),
        "axes.labelsize": float(fs.get("axis_label", 7.5)),
        "axes.titlesize": float(fs.get("panel_title", 8.0)),
        "axes.titlecolor": cols.get("text", "#111827"),
        "axes.facecolor": cols.get("panel_background", "#FFFFFF"),
        "axes.spines.top": not bool(preset.get("despine_top_right", True)),
        "axes.spines.right": not bool(preset.get("despine_top_right", True)),
        "xtick.color": cols.get("axis", "#1F2933"),
        "ytick.color": cols.get("axis", "#1F2933"),
        "xtick.labelsize": float(fs.get("tick_label", 6.5)),
        "ytick.labelsize": float(fs.get("tick_label", 6.5)),
        "xtick.major.width": float(lw.get("tick", 0.55)),
        "ytick.major.width": float(lw.get("tick", 0.55)),
        "xtick.major.size": float(preset.get("tick_length_pt", 2.8)),
        "ytick.major.size": float(preset.get("tick_length_pt", 2.8)),
        "grid.color": cols.get("grid", "#E5E7EB"),
        "grid.linewidth": float(lw.get("grid", 0.4)),
        "legend.fontsize": float(fs.get("legend_text", 6.2)),
        "legend.title_fontsize": float(fs.get("legend_title", 6.5)),
        "legend.frameon": False,
        "figure.facecolor": cols.get("background", "#FFFFFF"),
        "savefig.facecolor": cols.get("background", "#FFFFFF"),
    })
    return dedup


def inject_svg_provenance(svg_path: Path, prim_meta: dict[str, dict[str, Any]], preset_name: str = "") -> int:
    """Post-process Matplotlib SVG to embed data-source-* attributes on traced primitives."""
    tree = ET.parse(svg_path)
    root = tree.getroot()
    if preset_name:
        root.attrib["data-style-preset"] = preset_name
    root.attrib["data-engine"] = "matplotlib"
    tagged = 0
    for el in root.iter():
        eid = el.attrib.get("id", "")
        if eid in prim_meta:
            m = prim_meta[eid]
            el.attrib["data-panel"] = str(m.get("panel", ""))
            el.attrib["data-series"] = str(m.get("series", ""))
            el.attrib["data-x"] = str(m.get("x_value", ""))
            el.attrib["data-value"] = f"{m.get('value', 0):.6g}" if isinstance(m.get("value"), (int, float)) else str(m.get("value", ""))
            el.attrib["data-error"] = f"{m.get('error_value', 0):.6g}"
            el.attrib["data-n"] = str(m.get("n", 0))
            el.attrib["data-source-file"] = str(m.get("source_file", ""))
            if m.get("source_sheet"):
                el.attrib["data-source-sheet"] = str(m["source_sheet"])
            if m.get("source_col"):
                el.attrib["data-source-col"] = str(m["source_col"])
            el.attrib["data-source-rows"] = ",".join(str(r) for r in m.get("source_rows", []))
            tagged += 1
    tree.write(svg_path, encoding="utf-8", xml_declaration=True)
    return tagged


def save_traceable_figure(
    fig: Any,
    out_svg: Path,
    out_pdf: Path | None = None,
    out_png: Path | None = None,
    dpi: int = 300,
    transparent_bg: bool = False,
    prim_meta: dict[str, dict[str, Any]] | None = None,
    preset_name: str = "",
) -> dict[str, Any]:
    """Save figure to editable SVG (+ provenance post-pass), vector PDF, and >=300 DPI PNG."""
    out_svg.parent.mkdir(parents=True, exist_ok=True)
    save_kw = {"transparent": transparent_bg, "bbox_inches": "tight", "pad_inches": 0.08}
    fig.savefig(out_svg, format="svg", **save_kw)
    tagged = inject_svg_provenance(out_svg, prim_meta or {}, preset_name=preset_name) if prim_meta else 0
    exp: dict[str, Any] = {"engine": "matplotlib", "svg_ok": out_svg.exists(), "svg_primitives_tagged": tagged}
    if out_pdf:
        out_pdf.parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(out_pdf, format="pdf", **save_kw)
        exp["pdf_ok"] = out_pdf.exists() and out_pdf.stat().st_size > 100
        exp["pdf_path"] = str(out_pdf)
    if out_png:
        out_png.parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(out_png, format="png", dpi=max(300, int(dpi)), **save_kw)
        exp["png_ok"] = out_png.exists() and out_png.stat().st_size > 100
        exp["png_path"] = str(out_png)
        exp["dpi"] = max(300, int(dpi))
    return exp


def _add_jitter(n: int, spread: float, seed_key: str) -> list[float]:
    """Deterministic reproducible horizontal jitter for raw data point overlays."""
    if n <= 1:
        return [0.0] * n
    h = int(hashlib.sha256(seed_key.encode("utf-8")).hexdigest()[:8], 16)
    offsets: list[float] = []
    for i in range(n):
        # Golden-ratio quasi-random sequence in [-0.5, 0.5]
        u = (((h + i * 2654435761) & 0xFFFFFFFF) / 0xFFFFFFFF) - 0.5
        offsets.append(u * spread)
    return offsets


def _contrast_text_from_rgba(rgba: tuple[float, float, float, float]) -> str:
    """Compute perceptual luminance of an RGBA colormap sample for WCAG-readable text."""
    r, g, b = rgba[0], rgba[1], rgba[2]
    lum = 0.2126 * r + 0.7152 * g + 0.0722 * b
    return "#FFFFFF" if lum < 0.48 else "#111827"


def _draw_sig_brackets(
    ax: Any,
    sigs: list[dict[str, Any]],
    pos_map: dict[tuple[str, str], tuple[float, float]],
    y_top_init: float,
    fs_sig: float,
    lw_sig: float,
    text_col: str,
) -> float:
    """Draw non-overlapping significance brackets using per-x-interval height tracking."""
    if not sigs:
        return y_top_init
    ymin, ymax = ax.get_ylim()
    span = max(1e-6, ymax - ymin)
    step = span * 0.085
    placed_spans: list[tuple[float, float, float]] = []
    max_bracket_y = y_top_init
    for sb in sigs:
        xg = str(sb.get("x_group", ""))
        g1 = str(sb.get("group1", ""))
        g2 = str(sb.get("group2", ""))
        lbl = str(sb.get("label", "*"))
        p1 = pos_map.get((xg, g1)) or pos_map.get((g1, "")) or pos_map.get((g1, g1))
        p2 = pos_map.get((xg, g2)) or pos_map.get((g2, "")) or pos_map.get((g2, g2))
        if not p1 or not p2:
            continue
        x1, y1 = p1
        x2, y2 = p2
        x_lo, x_hi = min(x1, x2), max(x1, x2)
        local_floor = max(y1, y2)
        for sx0, sx1, sy_top in placed_spans:
            if not (x_hi < sx0 - 0.12 or x_lo > sx1 + 0.12):
                local_floor = max(local_floor, sy_top)
        by = local_floor + step * 0.55
        tick_h = span * 0.022
        ax.plot([x1, x1, x2, x2], [by - tick_h, by, by, by - tick_h], color=text_col, lw=lw_sig, clip_on=False)
        ax.text((x1 + x2) / 2.0, by + span * 0.012, lbl, ha="center", va="bottom", fontsize=fs_sig, color=text_col, fontweight="bold")
        top_here = by + step * 0.45
        placed_spans.append((x_lo, x_hi, top_here))
        max_bracket_y = max(max_bracket_y, top_here)
    if max_bracket_y + step * 0.5 > ymax:
        ax.set_ylim(ymin, max_bracket_y + step * 0.65)
    return max_bracket_y


def _extract_panel_records(
    panel: dict[str, Any],
    table: dict[str, Any],
) -> tuple[list[dict[str, Any]], list[int], str, str, str | None, bool]:
    """Return (rows, row_nums, x_col, y_col, hue_col, is_wide_melted)."""
    rows, row_nums = _filter_rows(table["rows"], table["row_numbers_1based"], panel.get("filter"))
    wide_cols = panel.get("wide_columns")
    if wide_cols and isinstance(wide_cols, list):
        id_col = panel.get("id_col")
        melted_rows: list[dict[str, Any]] = []
        melted_rnums: list[int] = []
        for r, rn in zip(rows, row_nums):
            for wc in wide_cols:
                val = parse_number(r.get(wc))
                if val is None:
                    continue
                rec: dict[str, Any] = {
                    "_wide_group": str(wc),
                    "_wide_value": val,
                    "_source_col": str(wc),
                }
                if id_col and id_col in r:
                    rec["_id"] = str(r.get(id_col, ""))
                melted_rows.append(rec)
                melted_rnums.append(rn)
        if id_col and panel.get("type") == "heatmap":
            return melted_rows, melted_rnums, "_wide_group", "_id", "_wide_value", True
        return melted_rows, melted_rnums, "_wide_group", "_wide_value", None, True
    return rows, row_nums, str(panel.get("x", "")), str(panel.get("y", "")), panel.get("hue"), False


def render_matplotlib_spec(
    spec: dict[str, Any],
    styles_cfg: dict[str, Any],
    base_dirs: list[Path],
    out_svg: Path,
    out_pdf: Path | None = None,
    out_png: Path | None = None,
    dpi: int = 300,
    font_override: str | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Render full multi-panel declarative spec using Matplotlib with exact DOM provenance."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.gridspec import GridSpec
    import numpy as np

    preset_name = str(spec.get("style_preset", "Nature"))
    presets = styles_cfg.get("presets", {})
    preset = presets.get(preset_name) or presets.get("Nature") or next(iter(presets.values()))
    use_cjk = preset_name == "Academic_CJK" or _spec_has_cjk(spec)
    font_stack = apply_journal_style(preset, font_override=font_override, use_cjk=use_cjk)

    col_widths = preset.get("column_widths_mm", {"single": 89, "one_and_half": 120, "double": 183})
    col_layout = str(spec.get("column_layout", "double"))
    width_mm = float(spec.get("width_mm") or col_widths.get(col_layout, 183))
    panels = list(spec.get("panels", []))
    layout = spec.get("layout") or {}
    n_rows = int(layout.get("rows", 1))
    n_cols = int(layout.get("cols", max(1, len(panels))))
    default_h_mm = max(72.0, n_rows * 76.0 + (12.0 if spec.get("title") else 0.0))
    height_mm = float(spec.get("height_mm") or default_h_mm)

    fig = plt.figure(figsize=(width_mm / 25.4, height_mm / 25.4), dpi=max(150, int(dpi)))
    gs = GridSpec(
        n_rows,
        n_cols,
        figure=fig,
        width_ratios=layout.get("width_ratios"),
        height_ratios=layout.get("height_ratios"),
        wspace=float(layout.get("wspace", 0.34)),
        hspace=float(layout.get("hspace", 0.42)),
    )

    palette = list(preset.get("palette", ["#0072B2", "#D55E00", "#009E73", "#CC79A7", "#E69F00", "#56B4E9", "#332288", "#4D4D4D"]))
    markers = list(preset.get("markers", ["o", "s", "^", "D", "v", "P", "X", "*"]))
    linestyles = list(preset.get("linestyles", ["-", "--", "-.", ":"]))
    fs = preset.get("font_sizes_pt", {})
    lw = preset.get("line_widths_pt", {})
    cols = preset.get("colors", {})
    text_col = cols.get("text", "#111827")
    err_col = cols.get("error_bar", "#1F2933")
    axis_col = cols.get("axis", "#1F2933")
    panel_lbl_style = str(preset.get("panel_label_style", "lowercase_bold"))

    primitives: list[dict[str, Any]] = []
    prim_meta: dict[str, dict[str, Any]] = {}
    row_to_prims: dict[str, list[str]] = {}
    panel_summaries: list[dict[str, Any]] = []
    source_files_meta: dict[str, dict[str, Any]] = {}

    def register_prim(entry: dict[str, Any]) -> None:
        primitives.append(entry)
        prim_meta[entry["primitive_id"]] = entry
        sf = entry["source_file"]
        sh = entry.get("source_sheet") or ""
        prefix = f"{sf}::{sh}::row_" if sh else f"{sf}::row_"
        for rnum in entry.get("source_rows", []):
            key = f"{prefix}{rnum}"
            row_to_prims.setdefault(key, []).append(entry["primitive_id"])

    for p_idx, panel in enumerate(panels):
        pid = str(panel.get("id", chr(ord("a") + p_idx)))
        ptype = str(panel.get("type", "grouped_bar")).lower()
        gpos = panel.get("grid_pos")
        if isinstance(gpos, list) and len(gpos) >= 2:
            r0, c0 = int(gpos[0]), int(gpos[1])
            rs = int(gpos[2]) if len(gpos) >= 3 else 1
            cs = int(gpos[3]) if len(gpos) >= 4 else 1
            ax = fig.add_subplot(gs[r0 : r0 + rs, c0 : c0 + cs])
        else:
            ax = fig.add_subplot(gs[p_idx // n_cols, p_idx % n_cols])

        src_path = _resolve_source(str(panel["source"]), base_dirs)
        sheet_name = panel.get("sheet")
        header_row = panel.get("header_row")
        table = load_table_file(src_path, sheet=sheet_name, header_row=header_row)
        used_sheet = table.get("sheet")
        source_files_meta[src_path.name] = {
            "path": str(src_path),
            "sha256": table["file_sha256"],
            "sheets_used": sorted(set(source_files_meta.get(src_path.name, {}).get("sheets_used", []) + ([used_sheet] if used_sheet else []))),
        }

        rows, row_nums, x_col, y_col, hue_col, is_wide = _extract_panel_records(panel, table)
        agg = str(panel.get("aggregation", "mean")).lower()
        uses_err_bar = ptype in ("bar", "grouped_bar", "line")
        err_type = str(panel.get("error", "sd" if uses_err_bar else "none")).lower() if uses_err_bar else "none"
        y_err_col = panel.get("y_err_col")
        n_col = panel.get("n_col")
        if y_err_col and uses_err_bar:
            err_type = "precomputed"
        show_points = bool(panel.get("show_points", False))
        show_values = bool(panel.get("show_values", False))

        if preset.get("show_y_grid", True) and ptype not in ("heatmap",):
            ax.yaxis.grid(True, linestyle="-", alpha=0.55, zorder=0)
            ax.set_axisbelow(True)

        p_prim_start = len(primitives)
        pos_map: dict[tuple[str, str], tuple[float, float]] = {}
        max_y_seen = 0.0

        # -------- BAR / GROUPED_BAR / STACKED_BAR --------
        if ptype in ("bar", "grouped_bar", "stacked_bar"):
            x_vals = [str(x) for x in (panel.get("x_order") or list(dict.fromkeys(str(r.get(x_col, "")).strip() for r in rows if str(r.get(x_col, "")).strip() != "")))]
            if hue_col and ptype != "bar":
                hues = [str(h) for h in (panel.get("hue_order") or list(dict.fromkeys(str(r.get(hue_col, "")).strip() for r in rows if str(r.get(hue_col, "")).strip() != "")))]
            else:
                hues = ["_single"]

            grouped: dict[tuple[str, str], dict[str, Any]] = {}
            for r, rn in zip(rows, row_nums):
                xv = str(r.get(x_col, "")).strip()
                hv = str(r.get(hue_col, "")).strip() if (hue_col and ptype != "bar") else "_single"
                yv = parse_number(r.get(y_col))
                if yv is None or xv not in x_vals or hv not in hues:
                    continue
                bucket = grouped.setdefault((xv, hv), {"vals": [], "rows": [], "errs": [], "ns": [], "cols": []})
                bucket["vals"].append(yv)
                bucket["rows"].append(rn)
                if y_err_col and parse_number(r.get(y_err_col)) is not None:
                    bucket["errs"].append(float(parse_number(r.get(y_err_col))))
                if n_col and parse_number(r.get(n_col)) is not None:
                    bucket["ns"].append(int(round(float(parse_number(r.get(n_col))))))
                bucket["cols"].append(str(r.get("_source_col", y_col)))

            x_idx = np.arange(len(x_vals), dtype=float)
            n_h = len(hues)
            total_w = 0.74 if n_h > 1 else 0.56
            bar_w = total_w / n_h if ptype != "stacked_bar" else 0.56
            bottoms = np.zeros(len(x_vals), dtype=float)

            for hi, hv in enumerate(hues):
                col = palette[hi % len(palette)]
                for xi, xv in enumerate(x_vals):
                    b = grouped.get((xv, hv))
                    if not b:
                        continue
                    center, err = _compute_stats(b["vals"], agg, err_type)
                    if y_err_col and b["errs"]:
                        err = statistics.fmean(b["errs"])
                    n_eff = b["ns"][0] if b["ns"] else len(b["vals"])
                    if ptype == "stacked_bar":
                        cx = float(x_idx[xi])
                        bot = float(bottoms[xi])
                        bottoms[xi] += center
                    else:
                        cx = float(x_idx[xi] - total_w / 2.0 + (hi + 0.5) * bar_w)
                        bot = 0.0
                    prim_id = f"prim-{pid}-bar-{xi}-{hi}"
                    bar_col = palette[xi % len(palette)] if (ptype == "bar" and len(hues) == 1) else col
                    bars = ax.bar(
                        cx, center, width=bar_w * 0.9, bottom=bot,
                        color=bar_col, alpha=0.82 if show_points else 0.92,
                        edgecolor=axis_col, linewidth=float(lw.get("bar_edge", 0.55)),
                        label=(hv if (xi == 0 and hv != "_single") else None), zorder=2,
                    )
                    bars[0].set_gid(prim_id)
                    top_y = bot + center
                    if err > 0 and ptype != "stacked_bar":
                        ax.errorbar(cx, center, yerr=err, fmt="none", ecolor=err_col, elinewidth=float(lw.get("error_bar", 0.7)), capsize=2.2, capthick=float(lw.get("error_bar", 0.7)), zorder=3)
                        top_y = max(top_y, center + err)
                    if show_points and ptype != "stacked_bar":
                        jit = _add_jitter(len(b["vals"]), bar_w * 0.48, prim_id)
                        xs_p = [cx + j for j in jit]
                        ax.scatter(xs_p, b["vals"], s=14, color="#FFFFFF", edgecolor=axis_col, linewidths=0.6, zorder=4)
                        top_y = max(top_y, max(b["vals"]))
                    if show_values:
                        val_y = top_y + max(0.02 * max(1.0, top_y), 0.25)
                        ax.text(cx, val_y, f"{center:.3g}", ha="center", va="bottom", fontsize=float(fs.get("annotation", 5.8)), color=text_col)
                        top_y = val_y + max(0.06 * max(1.0, top_y), 0.5)
                    pos_map[(xv, hv)] = (cx, top_y)
                    if hv == "_single":
                        pos_map[(xv, "")] = (cx, top_y)
                    max_y_seen = max(max_y_seen, top_y)
                    register_prim({
                        "primitive_id": prim_id, "panel": pid, "type": ptype,
                        "series": (xv if hv == "_single" else hv), "x_value": xv,
                        "x_col": x_col, "y_col": b["cols"][0], "source_col": b["cols"][0],
                        "hue_col": hue_col, "source_file": src_path.name, "source_sheet": used_sheet,
                        "source_rows": b["rows"], "n": n_eff, "aggregation": agg,
                        "value": round(center, 6), "error_type": err_type, "error_value": round(err, 6),
                        "is_wide": is_wide,
                    })

            ax.set_xticks(x_idx)
            ax.set_xticklabels(x_vals)
            if any(len(x) > 11 for x in x_vals) or panel.get("rotate_x_ticks"):
                plt.setp(ax.get_xticklabels(), rotation=float(panel.get("rotate_x_ticks", 30)), ha="right")
            if hv != "_single" and len(hues) > 1:
                ax.legend(title=panel.get("legend_title") or hue_col, loc=panel.get("legend_loc", "best"))

        # -------- LINE (ERROR BAR OR BAND) --------
        elif ptype == "line":
            hues = [str(h) for h in (panel.get("hue_order") or (list(dict.fromkeys(str(r.get(hue_col, "")).strip() for r in rows if str(r.get(hue_col, "")).strip() != "")) if hue_col else ["Series"]))]
            x_raw_order = panel.get("x_order")
            all_x_str = [str(x) for x in x_raw_order] if x_raw_order else list(dict.fromkeys(str(r.get(x_col, "")).strip() for r in rows if str(r.get(x_col, "")).strip() != ""))
            x_is_num = all(parse_number(x) is not None for x in all_x_str) and len(all_x_str) > 0
            if x_is_num and not x_raw_order:
                all_x_str = sorted(all_x_str, key=lambda s: float(parse_number(s)))
            x_coord = {xv: (float(parse_number(xv)) if x_is_num else float(i)) for i, xv in enumerate(all_x_str)}

            grouped_l: dict[tuple[str, str], dict[str, Any]] = {}
            for r, rn in zip(rows, row_nums):
                xv = str(r.get(x_col, "")).strip()
                hv = str(r.get(hue_col, "")).strip() if hue_col else "Series"
                yv = parse_number(r.get(y_col))
                if yv is None or xv not in x_coord or hv not in hues:
                    continue
                b = grouped_l.setdefault((xv, hv), {"vals": [], "rows": [], "errs": [], "ns": [], "cols": []})
                b["vals"].append(yv)
                b["rows"].append(rn)
                if y_err_col and parse_number(r.get(y_err_col)) is not None:
                    b["errs"].append(float(parse_number(r.get(y_err_col))))
                if n_col and parse_number(r.get(n_col)) is not None:
                    b["ns"].append(int(round(float(parse_number(r.get(n_col))))))
                b["cols"].append(str(r.get("_source_col", y_col)))

            err_style = str(panel.get("error_style", "bar")).lower()
            for hi, hv in enumerate(hues):
                col = palette[hi % len(palette)]
                mk = markers[hi % len(markers)]
                ls = linestyles[hi % len(linestyles)]
                xs_s, ys_s, es_s = [], [], []
                for xi, xv in enumerate(all_x_str):
                    b = grouped_l.get((xv, hv))
                    if not b:
                        continue
                    center, err = _compute_stats(b["vals"], agg, err_type)
                    if y_err_col and b["errs"]:
                        err = statistics.fmean(b["errs"])
                    n_eff = b["ns"][0] if b["ns"] else len(b["vals"])
                    cx = x_coord[xv]
                    xs_s.append(cx)
                    ys_s.append(center)
                    es_s.append(err)
                    prim_id = f"prim-{pid}-pt-{hi}-{xi}"
                    sc = ax.scatter([cx], [center], color=col, marker=mk, s=24, edgecolor="#FFFFFF", linewidths=0.5, zorder=4)
                    sc.set_gid(prim_id)
                    pos_map[(xv, hv)] = (cx, center + err)
                    max_y_seen = max(max_y_seen, center + err)
                    register_prim({
                        "primitive_id": prim_id, "panel": pid, "type": "line_point",
                        "series": hv, "x_value": xv, "x_col": x_col, "y_col": b["cols"][0],
                        "source_col": b["cols"][0], "hue_col": hue_col,
                        "source_file": src_path.name, "source_sheet": used_sheet,
                        "source_rows": b["rows"], "n": n_eff, "aggregation": agg,
                        "value": round(center, 6), "error_type": err_type, "error_value": round(err, 6),
                        "is_wide": is_wide,
                    })
                if xs_s:
                    ax.plot(xs_s, ys_s, color=col, linestyle=ls, linewidth=float(lw.get("data_line", 1.2)), marker=mk, markersize=3.8, label=(hv if hue_col else None), zorder=3)
                    if any(e > 0 for e in es_s):
                        if err_style == "band":
                            lo = [y - e for y, e in zip(ys_s, es_s)]
                            hi_b = [y + e for y, e in zip(ys_s, es_s)]
                            ax.fill_between(xs_s, lo, hi_b, color=col, alpha=0.18, linewidth=0, zorder=2)
                        else:
                            ax.errorbar(xs_s, ys_s, yerr=es_s, fmt="none", ecolor=col, elinewidth=float(lw.get("error_bar", 0.7)), capsize=2.2, zorder=3)
            if not x_is_num:
                ax.set_xticks(range(len(all_x_str)))
                ax.set_xticklabels(all_x_str)
            if hue_col and len(hues) > 1:
                ax.legend(title=panel.get("legend_title") or hue_col, loc=panel.get("legend_loc", "best"))

        # -------- SCATTER (+ OPTIONAL OLS TRENDLINE) --------
        elif ptype == "scatter":
            hues = [str(h) for h in (panel.get("hue_order") or (list(dict.fromkeys(str(r.get(hue_col, "")).strip() for r in rows if str(r.get(hue_col, "")).strip() != "")) if hue_col else ["Series"]))]
            all_xs, all_ys = [], []
            for hi, hv in enumerate(hues):
                col = palette[hi % len(palette)]
                mk = markers[hi % len(markers)]
                first_in_h = True
                for idx_r, (r, rn) in enumerate(zip(rows, row_nums)):
                    if hue_col and str(r.get(hue_col, "")).strip() != hv:
                        continue
                    xv = parse_number(r.get(x_col))
                    yv = parse_number(r.get(y_col))
                    if xv is None or yv is None:
                        continue
                    all_xs.append(xv)
                    all_ys.append(yv)
                    prim_id = f"prim-{pid}-sc-{hi}-{idx_r}"
                    sc = ax.scatter([xv], [yv], color=col, marker=mk, s=22, alpha=0.85, edgecolor="#FFFFFF", linewidths=0.45, label=(hv if (first_in_h and hue_col) else None), zorder=3)
                    sc.set_gid(prim_id)
                    first_in_h = False
                    max_y_seen = max(max_y_seen, yv)
                    register_prim({
                        "primitive_id": prim_id, "panel": pid, "type": "scatter_point",
                        "series": hv, "x_value": xv, "x_col": x_col, "y_col": y_col,
                        "source_col": y_col, "hue_col": hue_col,
                        "source_file": src_path.name, "source_sheet": used_sheet,
                        "source_rows": [rn], "n": 1, "aggregation": "raw",
                        "value": round(yv, 6), "error_type": "none", "error_value": 0.0,
                    })
            if panel.get("trendline") and len(all_xs) >= 3:
                arr_x = np.array(all_xs, dtype=float)
                arr_y = np.array(all_ys, dtype=float)
                slope, intercept = np.polyfit(arr_x, arr_y, 1)
                r_val = float(np.corrcoef(arr_x, arr_y)[0, 1]) if np.std(arr_x) > 0 and np.std(arr_y) > 0 else 0.0
                x_line = np.linspace(float(arr_x.min()), float(arr_x.max()), 50)
                ax.plot(x_line, slope * x_line + intercept, color=axis_col, linestyle="--", linewidth=float(lw.get("data_line", 1.0)), zorder=4)
                ax.text(0.04, 0.94, f"y = {slope:.3g}x + {intercept:.3g}\nR² = {r_val**2:.3f}, n = {len(all_xs)}", transform=ax.transAxes, ha="left", va="top", fontsize=float(fs.get("annotation", 6.0)), color=text_col, bbox=dict(boxstyle="round,pad=0.25", facecolor="#FFFFFF", edgecolor="none", alpha=0.8))
            if hue_col and len(hues) > 1:
                ax.legend(title=panel.get("legend_title") or hue_col, loc=panel.get("legend_loc", "best"))

        # -------- BOX / VIOLIN --------
        elif ptype in ("box", "violin"):
            x_vals = [str(x) for x in (panel.get("x_order") or list(dict.fromkeys(str(r.get(x_col, "")).strip() for r in rows if str(r.get(x_col, "")).strip() != "")))]
            hues = [str(h) for h in (panel.get("hue_order") or (list(dict.fromkeys(str(r.get(hue_col, "")).strip() for r in rows if str(r.get(hue_col, "")).strip() != "")) if hue_col else ["_single"]))]
            grouped_bv: dict[tuple[str, str], dict[str, Any]] = {}
            for r, rn in zip(rows, row_nums):
                xv = str(r.get(x_col, "")).strip()
                hv = str(r.get(hue_col, "")).strip() if hue_col else "_single"
                yv = parse_number(r.get(y_col))
                if yv is None or xv not in x_vals or hv not in hues:
                    continue
                b = grouped_bv.setdefault((xv, hv), {"vals": [], "rows": [], "cols": []})
                b["vals"].append(yv)
                b["rows"].append(rn)
                b["cols"].append(str(r.get("_source_col", y_col)))

            n_h = len(hues)
            total_w = 0.72 if n_h > 1 else 0.52
            bw = total_w / n_h
            for hi, hv in enumerate(hues):
                for xi, xv in enumerate(x_vals):
                    b = grouped_bv.get((xv, hv))
                    if not b or not b["vals"]:
                        continue
                    cx = float(xi - total_w / 2.0 + (hi + 0.5) * bw)
                    col = palette[xi % len(palette)] if hv == "_single" else palette[hi % len(palette)]
                    prim_id = f"prim-{pid}-{ptype}-{xi}-{hi}"
                    vals_arr = b["vals"]
                    med = statistics.median(vals_arr)
                    if ptype == "violin" and len(vals_arr) >= 3:
                        vp = ax.violinplot([vals_arr], positions=[cx], widths=bw * 0.88, showmeans=False, showextrema=False, showmedians=False)
                        body = vp["bodies"][0]
                        body.set_facecolor(col)
                        body.set_edgecolor(axis_col)
                        body.set_linewidth(float(lw.get("box_edge", 0.65)))
                        body.set_alpha(0.68)
                        body.set_gid(prim_id)
                        q1, q3 = float(np.percentile(vals_arr, 25)), float(np.percentile(vals_arr, 75))
                        ax.vlines(cx, q1, q3, color=axis_col, lw=2.2, zorder=4)
                        ax.scatter([cx], [med], color="#FFFFFF", edgecolor=axis_col, s=16, zorder=5)
                    else:
                        bp = ax.boxplot(
                            [vals_arr], positions=[cx], widths=bw * 0.76, patch_artist=True,
                            showfliers=(not show_points),
                            boxprops=dict(facecolor=col, edgecolor=axis_col, linewidth=float(lw.get("box_edge", 0.65)), alpha=0.75),
                            medianprops=dict(color="#111827", linewidth=1.2),
                            whiskerprops=dict(color=axis_col, linewidth=float(lw.get("error_bar", 0.65))),
                            capprops=dict(color=axis_col, linewidth=float(lw.get("error_bar", 0.65))),
                        )
                        bp["boxes"][0].set_gid(prim_id)
                    if show_points:
                        jit = _add_jitter(len(vals_arr), bw * 0.36, prim_id)
                        ax.scatter([cx + j for j in jit], vals_arr, s=12, color="#FFFFFF", edgecolor=axis_col, linewidths=0.55, zorder=5)
                    top_y = max(vals_arr)
                    pos_map[(xv, hv)] = (cx, top_y)
                    if hv == "_single":
                        pos_map[(xv, "")] = (cx, top_y)
                    max_y_seen = max(max_y_seen, top_y)
                    register_prim({
                        "primitive_id": prim_id, "panel": pid, "type": ptype,
                        "series": (xv if hv == "_single" else hv), "x_value": xv,
                        "x_col": x_col, "y_col": b["cols"][0], "source_col": b["cols"][0],
                        "hue_col": hue_col, "source_file": src_path.name, "source_sheet": used_sheet,
                        "source_rows": b["rows"], "n": len(vals_arr), "aggregation": "median",
                        "value": round(med, 6), "error_type": "none", "error_value": 0.0, "is_wide": is_wide,
                    })
            ax.set_xticks(range(len(x_vals)))
            ax.set_xticklabels(x_vals)
            if any(len(x) > 11 for x in x_vals) or panel.get("rotate_x_ticks"):
                plt.setp(ax.get_xticklabels(), rotation=float(panel.get("rotate_x_ticks", 30)), ha="right")
            if hue_col and len(hues) > 1:
                from matplotlib.patches import Patch
                handles = [Patch(facecolor=palette[i % len(palette)], edgecolor=axis_col, label=h) for i, h in enumerate(hues)]
                ax.legend(handles=handles, title=panel.get("legend_title") or hue_col, loc=panel.get("legend_loc", "best"))

        # -------- PAIRED BEFORE/AFTER DOT-LINE --------
        elif ptype == "paired":
            pair_col = str(panel.get("pair_col", "Subject"))
            x_vals = [str(x) for x in (panel.get("x_order") or list(dict.fromkeys(str(r.get(x_col, "")).strip() for r in rows if str(r.get(x_col, "")).strip() != "")))]
            by_pair: dict[str, dict[str, tuple[float, int]]] = {}
            for r, rn in zip(rows, row_nums):
                pid_subj = str(r.get(pair_col, "")).strip()
                xv = str(r.get(x_col, "")).strip()
                yv = parse_number(r.get(y_col))
                if pid_subj and xv in x_vals and yv is not None:
                    by_pair.setdefault(pid_subj, {})[xv] = (yv, rn)
            for s_idx, (subj, mapping_x) in enumerate(by_pair.items()):
                xs_p, ys_p = [], []
                for xi, xv in enumerate(x_vals):
                    if xv in mapping_x:
                        yv, rn = mapping_x[xv]
                        xs_p.append(float(xi))
                        ys_p.append(yv)
                        prim_id = f"prim-{pid}-pair-{s_idx}-{xi}"
                        sc = ax.scatter([xi], [yv], color=palette[xi % len(palette)], edgecolor=axis_col, s=26, zorder=4)
                        sc.set_gid(prim_id)
                        pos_map[(xv, "")] = (float(xi), max(pos_map.get((xv, ""), (float(xi), yv))[1], yv))
                        max_y_seen = max(max_y_seen, yv)
                        register_prim({
                            "primitive_id": prim_id, "panel": pid, "type": "paired_point",
                            "series": subj, "x_value": xv, "x_col": x_col, "y_col": y_col, "source_col": y_col,
                            "hue_col": pair_col, "source_file": src_path.name, "source_sheet": used_sheet,
                            "source_rows": [rn], "n": 1, "aggregation": "raw",
                            "value": round(yv, 6), "error_type": "none", "error_value": 0.0,
                        })
                if len(xs_p) >= 2:
                    ax.plot(xs_p, ys_p, color="#9CA3AF", linewidth=0.8, alpha=0.8, zorder=2)
            ax.set_xticks(range(len(x_vals)))
            ax.set_xticklabels(x_vals)

        # -------- VOLCANO PLOT (BIOINFORMATICS) --------
        elif ptype == "volcano":
            fc_thresh = float(panel.get("fc_thresh", 1.0))
            p_thresh = float(panel.get("p_thresh", 0.05))
            neg_log_thresh = -math.log10(max(1e-300, p_thresh))
            label_col = panel.get("label_col")
            top_n_labels = int(panel.get("top_n_labels", 8))
            is_neglog_already = bool(panel.get("y_is_neglog10", False))

            pts_for_label: list[tuple[float, float, float, str]] = []
            seen_cats: set[str] = set()
            cat_colors = {"Up": palette[1 % len(palette)], "Down": palette[0 % len(palette)], "NS": "#9CA3AF"}
            for idx_r, (r, rn) in enumerate(zip(rows, row_nums)):
                fc = parse_number(r.get(x_col))
                pv = parse_number(r.get(y_col))
                if fc is None or pv is None:
                    continue
                nlogp = pv if is_neglog_already else -math.log10(max(1e-300, pv))
                if fc >= fc_thresh and nlogp >= neg_log_thresh:
                    cat = "Up"
                elif fc <= -fc_thresh and nlogp >= neg_log_thresh:
                    cat = "Down"
                else:
                    cat = "NS"
                lbl_tag = cat if cat not in seen_cats else None
                seen_cats.add(cat)
                prim_id = f"prim-{pid}-volc-{idx_r}"
                sc = ax.scatter([fc], [nlogp], color=cat_colors[cat], s=18 if cat != "NS" else 11, alpha=0.85 if cat != "NS" else 0.55, edgecolor="none", label=lbl_tag, zorder=3 if cat != "NS" else 2)
                sc.set_gid(prim_id)
                if cat != "NS" and label_col and str(r.get(label_col, "")).strip():
                    pts_for_label.append((abs(fc) * nlogp, fc, nlogp, str(r.get(label_col)).strip()))
                register_prim({
                    "primitive_id": prim_id, "panel": pid, "type": "volcano_point",
                    "series": cat, "x_value": round(fc, 6), "x_col": x_col, "y_col": y_col,
                    "source_col": y_col, "hue_col": label_col,
                    "source_file": src_path.name, "source_sheet": used_sheet,
                    "source_rows": [rn], "n": 1, "aggregation": "raw",
                    "value": round(pv, 10), "error_type": "none", "error_value": 0.0,
                })
            ax.axvline(fc_thresh, color=axis_col, linestyle="--", linewidth=0.7, alpha=0.75)
            ax.axvline(-fc_thresh, color=axis_col, linestyle="--", linewidth=0.7, alpha=0.75)
            ax.axhline(neg_log_thresh, color=axis_col, linestyle="--", linewidth=0.7, alpha=0.75)
            ax.margins(x=0.28, y=0.14)
            pts_for_label.sort(reverse=True)
            placed: list[tuple[float, float]] = []
            x_span_v = max(1e-6, ax.get_xlim()[1] - ax.get_xlim()[0])
            y_span_v = max(1e-6, ax.get_ylim()[1] - ax.get_ylim()[0])
            cands_off = [
                (0.03, 0.03), (0.03, 0.09), (0.03, -0.07),
                (0.09, 0.05), (0.09, 0.12), (0.03, 0.16), (0.03, -0.14),
            ]
            for _, fc_v, nlp_v, gname in pts_for_label[:top_n_labels]:
                sgn = 1.0 if fc_v >= 0 else -1.0
                best_pt = (fc_v + sgn * 0.04 * x_span_v, nlp_v + 0.03 * y_span_v)
                best_hits = 999
                for dx_f, dy_f in cands_off:
                    tx_c = fc_v + sgn * dx_f * x_span_v
                    ty_c = nlp_v + dy_f * y_span_v
                    hits = sum(1 for px, py in placed if abs(px - tx_c) < 0.13 * x_span_v and abs(py - ty_c) < 0.075 * y_span_v)
                    if hits < best_hits:
                        best_hits = hits
                        best_pt = (tx_c, ty_c)
                        if hits == 0:
                            break
                ax.annotate(
                    gname, xy=(fc_v, nlp_v), xytext=best_pt,
                    ha="left" if fc_v >= 0 else "right", va="center",
                    fontsize=float(fs.get("annotation", 5.8)), color=text_col,
                    arrowprops=dict(arrowstyle="-", color="#6B7280", lw=0.45),
                )
                placed.append(best_pt)
            # Volcano plots are V-shaped: upper-center is naturally open and avoids colliding with top-left/top-right genes
            ax.legend(title=panel.get("legend_title") or "Regulation", loc=panel.get("legend_loc", "upper center"), ncol=1, fontsize=float(fs.get("legend_text", 5.8)))

        # -------- KAPLAN-MEIER SURVIVAL --------
        elif ptype == "survival":
            event_col = str(panel.get("event_col", "Event"))
            hues = [str(h) for h in (panel.get("hue_order") or (list(dict.fromkeys(str(r.get(hue_col, "")).strip() for r in rows if str(r.get(hue_col, "")).strip() != "")) if hue_col else ["Cohort"]))]
            for hi, hv in enumerate(hues):
                col = palette[hi % len(palette)]
                recs_km: list[tuple[float, int, int]] = []
                for r, rn in zip(rows, row_nums):
                    if hue_col and str(r.get(hue_col, "")).strip() != hv:
                        continue
                    tv = parse_number(r.get(x_col))
                    ev = parse_number(r.get(event_col))
                    if tv is None or ev is None:
                        continue
                    recs_km.append((tv, int(round(ev)), rn))
                recs_km.sort(key=lambda t: t[0])
                n_at_risk = len(recs_km)
                surv = 1.0
                xs_km, ys_km = [0.0], [1.0]
                cens_x, cens_y = [], []
                uniq_times = sorted(set(t[0] for t in recs_km))
                for t_val in uniq_times:
                    at_t = [r for r in recs_km if r[0] == t_val]
                    d_i = sum(1 for r in at_t if r[1] == 1)
                    c_i = sum(1 for r in at_t if r[1] == 0)
                    if d_i > 0 and n_at_risk > 0:
                        surv *= (1.0 - d_i / n_at_risk)
                    xs_km.append(t_val)
                    ys_km.append(surv)
                    if c_i > 0:
                        cens_x.append(t_val)
                        cens_y.append(surv)
                    n_at_risk -= len(at_t)
                prim_id = f"prim-{pid}-km-{hi}"
                ln = ax.step(xs_km, ys_km, where="post", color=col, linewidth=float(lw.get("data_line", 1.3)), label=f"{hv} (n={len(recs_km)})", zorder=3)[0]
                ln.set_gid(prim_id)
                if cens_x:
                    ax.scatter(cens_x, cens_y, marker="+", color=col, s=26, linewidths=0.9, zorder=4)
                register_prim({
                    "primitive_id": prim_id, "panel": pid, "type": "survival_curve",
                    "series": hv, "x_value": "time", "x_col": x_col, "y_col": event_col,
                    "source_col": x_col, "hue_col": hue_col,
                    "source_file": src_path.name, "source_sheet": used_sheet,
                    "source_rows": [r[2] for r in recs_km], "n": len(recs_km), "aggregation": "kaplan_meier",
                    "value": round(surv, 6), "error_type": "none", "error_value": 0.0,
                })
            ax.set_ylim(-0.03, 1.05)
            ax.legend(title=panel.get("legend_title") or hue_col, loc=panel.get("legend_loc", "lower left"))

        # -------- HEATMAP --------
        elif ptype == "heatmap":
            val_col = str(panel.get("value_col") or hue_col or "value")
            x_vals = [str(x) for x in (panel.get("x_order") or list(dict.fromkeys(str(r.get(x_col, "")).strip() for r in rows if str(r.get(x_col, "")).strip() != "")))]
            y_vals = [str(y) for y in (panel.get("y_order") or list(dict.fromkeys(str(r.get(y_col, "")).strip() for r in rows if str(r.get(y_col, "")).strip() != "")))]
            mat = np.full((len(y_vals), len(x_vals)), np.nan, dtype=float)
            cell_rows: dict[tuple[int, int], tuple[list[int], str]] = {}
            for r, rn in zip(rows, row_nums):
                xv = str(r.get(x_col, "")).strip()
                yv = str(r.get(y_col, "")).strip()
                vv = parse_number(r.get(val_col))
                if xv in x_vals and yv in y_vals and vv is not None:
                    xi, yi = x_vals.index(xv), y_vals.index(yv)
                    mat[yi, xi] = vv
                    cell_rows.setdefault((yi, xi), ([], str(r.get("_source_col", val_col))))[0].append(rn)
            cmap_name = str(panel.get("colormap", "viridis"))
            im = ax.imshow(mat, cmap=cmap_name, aspect="auto")
            cbar = fig.colorbar(im, ax=ax, fraction=0.046, pad=0.04)
            cbar_lbl = _axis_title(str(panel.get("colorbar_label", val_col)), str(panel.get("colorbar_unit", "")))
            cbar.set_label(cbar_lbl, fontsize=float(fs.get("axis_label", 7.0)))
            cbar.ax.tick_params(labelsize=float(fs.get("tick_label", 6.0)))
            ax.set_xticks(range(len(x_vals)))
            ax.set_xticklabels(x_vals)
            ax.set_yticks(range(len(y_vals)))
            ax.set_yticklabels(y_vals)
            if any(len(x) > 8 for x in x_vals):
                plt.setp(ax.get_xticklabels(), rotation=35, ha="right")
            finite_vals = mat[np.isfinite(mat)]
            vmin = float(np.min(finite_vals)) if finite_vals.size else 0.0
            vmax = float(np.max(finite_vals)) if finite_vals.size else 1.0
            for yi in range(len(y_vals)):
                for xi in range(len(x_vals)):
                    if math.isnan(mat[yi, xi]):
                        continue
                    v = float(mat[yi, xi])
                    prim_id = f"prim-{pid}-cell-{yi}-{xi}"
                    rect = plt.Rectangle((xi - 0.5, yi - 0.5), 1.0, 1.0, fill=False, edgecolor="#FFFFFF", linewidth=0.45)
                    rect.set_gid(prim_id)
                    ax.add_patch(rect)
                    if panel.get("annotate_cells", len(x_vals) * len(y_vals) <= 64):
                        rgba = im.cmap(im.norm(v))
                        tc = _contrast_text_from_rgba(rgba)
                        ax.text(xi, yi, f"{v:.2g}", ha="center", va="center", fontsize=float(fs.get("annotation", 5.6)), color=tc)
                    rlist, scol = cell_rows.get((yi, xi), ([], val_col))
                    register_prim({
                        "primitive_id": prim_id, "panel": pid, "type": "heatmap_cell",
                        "series": y_vals[yi], "x_value": x_vals[xi], "x_col": x_col, "y_col": scol,
                        "source_col": scol, "hue_col": y_col,
                        "source_file": src_path.name, "source_sheet": used_sheet,
                        "source_rows": rlist, "n": len(rlist), "aggregation": "raw",
                        "value": round(v, 6), "error_type": "none", "error_value": 0.0, "is_wide": is_wide,
                    })

        # -------- FOREST PLOT (95% CI HORIZONTAL) --------
        elif ptype == "forest":
            ci_lo_col = str(panel.get("ci_low_col", "CI_Low"))
            ci_hi_col = str(panel.get("ci_high_col", "CI_High"))
            null_val = float(panel.get("null_value", 0.0))
            x_lo_all = min([null_val] + [parse_number(r.get(ci_lo_col)) or parse_number(r.get(x_col)) or null_val for r in rows])
            x_hi_all = max([null_val] + [parse_number(r.get(ci_hi_col)) or parse_number(r.get(x_col)) or null_val for r in rows])
            span_f = max(1e-3, x_hi_all - x_lo_all)
            ann_x_f = x_hi_all + 0.04 * span_f
            labels_f: list[str] = []
            for yi_f, (r, rn) in enumerate(zip(rows, row_nums)):
                lbl_f = str(r.get(y_col, f"Row {rn}")).strip()
                est = parse_number(r.get(x_col))
                lo = parse_number(r.get(ci_lo_col))
                hi = parse_number(r.get(ci_hi_col))
                if est is None:
                    continue
                lo_v = lo if lo is not None else est
                hi_v = hi if hi is not None else est
                labels_f.append(lbl_f)
                yp = float(len(labels_f) - 1)
                col = palette[yi_f % len(palette)] if not hue_col else palette[0]
                ax.plot([lo_v, hi_v], [yp, yp], color=axis_col, linewidth=float(lw.get("error_bar", 0.85)), zorder=2)
                prim_id = f"prim-{pid}-forest-{yi_f}"
                sc = ax.scatter([est], [yp], marker="D", s=26, color=col, edgecolor=axis_col, linewidths=0.5, zorder=3)
                sc.set_gid(prim_id)
                ax.text(ann_x_f, yp, f"{est:.2f} [{lo_v:.2f}, {hi_v:.2f}]", va="center", ha="left", fontsize=float(fs.get("annotation", 5.6)), color=text_col)
                register_prim({
                    "primitive_id": prim_id, "panel": pid, "type": "forest_estimate",
                    "series": lbl_f, "x_value": lbl_f, "x_col": y_col, "y_col": x_col,
                    "source_col": x_col, "hue_col": hue_col,
                    "source_file": src_path.name, "source_sheet": used_sheet,
                    "source_rows": [rn], "n": 1, "aggregation": "raw",
                    "value": round(est, 6), "error_type": "precomputed", "error_value": round((hi_v - lo_v) / 2.0, 6),
                })
            ax.axvline(null_val, color="#6B7280", linestyle="--", linewidth=0.8, zorder=1)
            ax.set_yticks(range(len(labels_f)))
            ax.set_yticklabels(labels_f)
            ax.invert_yaxis()
            ax.set_xlim(x_lo_all - 0.14 * span_f, x_hi_all + 0.68 * span_f)

        # -------- ROC / PR CURVE WITH AUTO-AUC --------
        elif ptype == "roc":
            hues = [str(h) for h in (panel.get("hue_order") or (list(dict.fromkeys(str(r.get(hue_col, "")).strip() for r in rows if str(r.get(hue_col, "")).strip() != "")) if hue_col else ["Model"]))]
            for hi, hv in enumerate(hues):
                col = palette[hi % len(palette)]
                pts_r: list[tuple[float, float, int]] = []
                for r, rn in zip(rows, row_nums):
                    if hue_col and str(r.get(hue_col, "")).strip() != hv:
                        continue
                    xv = parse_number(r.get(x_col))
                    yv = parse_number(r.get(y_col))
                    if xv is not None and yv is not None:
                        pts_r.append((xv, yv, rn))
                pts_r.sort(key=lambda t: (t[0], t[1]))
                xs_r = [p[0] for p in pts_r]
                ys_r = [p[1] for p in pts_r]
                auc_val = 0.0
                for k in range(1, len(xs_r)):
                    auc_val += (xs_r[k] - xs_r[k - 1]) * (ys_r[k] + ys_r[k - 1]) * 0.5
                prim_id = f"prim-{pid}-roc-{hi}"
                ln = ax.plot(xs_r, ys_r, color=col, linewidth=float(lw.get("data_line", 1.3)), label=f"{hv} (AUC = {auc_val:.3f})", zorder=3)[0]
                ln.set_gid(prim_id)
                register_prim({
                    "primitive_id": prim_id, "panel": pid, "type": "roc_curve",
                    "series": hv, "x_value": "AUC", "x_col": x_col, "y_col": y_col,
                    "source_col": y_col, "hue_col": hue_col,
                    "source_file": src_path.name, "source_sheet": used_sheet,
                    "source_rows": [p[2] for p in pts_r], "n": len(pts_r), "aggregation": "roc_auc",
                    "value": round(auc_val, 6), "error_type": "none", "error_value": 0.0,
                })
            ax.plot([0.0, 1.0], [0.0, 1.0], color="#9CA3AF", linestyle="--", linewidth=0.75, zorder=1)
            ax.set_xlim(-0.02, 1.02)
            ax.set_ylim(-0.02, 1.04)
            ax.legend(title=panel.get("legend_title") or hue_col, loc=panel.get("legend_loc", "lower right"))

        # -------- DUAL-AXIS (PRIMARY Y + SECONDARY Y2) --------
        elif ptype == "dual_axis":
            y2_col = str(panel.get("y2", "Y2"))
            x_vals = [str(r.get(x_col, "")).strip() for r in rows if str(r.get(x_col, "")).strip() != ""]
            y1_vals: list[float] = []
            y2_vals: list[float] = []
            rns_da: list[int] = []
            for r, rn in zip(rows, row_nums):
                v1 = parse_number(r.get(y_col))
                v2 = parse_number(r.get(y2_col))
                if v1 is not None and v2 is not None:
                    y1_vals.append(v1)
                    y2_vals.append(v2)
                    rns_da.append(rn)
            x_idx = np.arange(len(y1_vals), dtype=float)
            c1 = palette[0]
            c2 = palette[1 % len(palette)]
            ln1 = ax.plot(x_idx, y1_vals, marker="o", markersize=3.8, color=c1, linewidth=float(lw.get("data_line", 1.2)), label=str(panel.get("y_label", y_col)), zorder=3)[0]
            ln1.set_gid(f"prim-{pid}-da-y1")
            ax.tick_params(axis="y", colors=c1)
            ax.yaxis.label.set_color(c1)
            ax2 = ax.twinx()
            ax2.spines["top"].set_visible(False)
            ax2.spines["right"].set_color(c2)
            ln2 = ax2.plot(x_idx, y2_vals, marker="s", markersize=3.6, linestyle="--", color=c2, linewidth=float(lw.get("data_line", 1.2)), label=str(panel.get("y2_label", y2_col)), zorder=3)[0]
            ln2.set_gid(f"prim-{pid}-da-y2")
            ax2.set_ylabel(_axis_title(str(panel.get("y2_label", y2_col)), str(panel.get("y2_unit", ""))), color=c2, fontsize=float(fs.get("axis_label", 7.0)))
            ax2.tick_params(axis="y", colors=c2, labelsize=float(fs.get("tick_label", 6.0)))
            ax.set_xticks(x_idx)
            ax.set_xticklabels(x_vals[: len(x_idx)])
            lines_da = [ln1, ln2]
            ax.legend(lines_da, [l.get_label() for l in lines_da], loc=panel.get("legend_loc", "upper left"))
            register_prim({
                "primitive_id": f"prim-{pid}-da-y1", "panel": pid, "type": "dual_axis_y1",
                "series": y_col, "x_value": "series", "x_col": x_col, "y_col": y_col, "source_col": y_col,
                "source_file": src_path.name, "source_sheet": used_sheet, "source_rows": rns_da,
                "n": len(y1_vals), "aggregation": "series", "value": round(y1_vals[-1] if y1_vals else 0.0, 6), "error_type": "none", "error_value": 0.0,
            })
            register_prim({
                "primitive_id": f"prim-{pid}-da-y2", "panel": pid, "type": "dual_axis_y2",
                "series": y2_col, "x_value": "series", "x_col": x_col, "y_col": y2_col, "source_col": y2_col,
                "source_file": src_path.name, "source_sheet": used_sheet, "source_rows": rns_da,
                "n": len(y2_vals), "aggregation": "series", "value": round(y2_vals[-1] if y2_vals else 0.0, 6), "error_type": "none", "error_value": 0.0,
            })

        # -------- COMMON AXIS / TITLE / SIGNIFICANCE / PANEL LABEL --------
        if panel.get("x_scale") == "log":
            ax.set_xscale("log")
        if panel.get("y_scale") == "log":
            ax.set_yscale("log")
        if panel.get("x_lim") and len(panel["x_lim"]) == 2:
            ax.set_xlim(panel["x_lim"][0], panel["x_lim"][1])
        if panel.get("y_lim") and len(panel["y_lim"]) == 2:
            ax.set_ylim(panel["y_lim"][0], panel["y_lim"][1])

        if panel.get("significance"):
            _draw_sig_brackets(ax, panel["significance"], pos_map, max_y_seen, float(fs.get("significance", 6.5)), float(lw.get("significance_bracket", 0.6)), text_col)

        xlbl = _axis_title(str(panel.get("x_label", x_col)), str(panel.get("x_unit", "")))
        ylbl = _axis_title(str(panel.get("y_label", y_col)), str(panel.get("y_unit", "")))
        if ptype == "volcano" and not panel.get("y_label"):
            ylbl = "-log10(p-value)"
        elif ptype == "survival" and not panel.get("y_label"):
            ylbl = "Survival Probability"
        ax.set_xlabel(xlbl)
        ax.set_ylabel(ylbl)

        ptitle = str(panel.get("title", "")).strip()
        err_lbl = str(panel.get("error_label", "")).strip()
        if err_lbl and err_lbl.lower() not in ptitle.lower() and ptype in ("bar", "grouped_bar", "line"):
            ax.set_title(f"{ptitle} ({err_lbl})" if ptitle else err_lbl, pad=6.0)
        elif ptitle:
            ax.set_title(ptitle, pad=6.0)

        plbl = _format_panel_label(pid, panel_lbl_style)
        ax.text(-0.14, 1.07, plbl, transform=ax.transAxes, fontsize=float(fs.get("panel_label", 9.0)), fontweight="bold", va="bottom", ha="left", color=text_col)

        panel_summaries.append({
            "panel_id": pid,
            "type": ptype,
            "source_file": src_path.name,
            "source_sheet": used_sheet,
            "x_label": xlbl,
            "y_label": ylbl,
            "error_type": err_type,
            "error_label": err_lbl,
            "primitive_count": len(primitives) - p_prim_start,
        })

    title_str = str(spec.get("title", "")).strip()
    caption_str = str(spec.get("caption", "")).strip()
    has_hm = any(str(p.get("type", "")).lower() == "heatmap" for p in panels)
    has_da = any(str(p.get("type", "")).lower() == "dual_axis" for p in panels)
    has_forest = any(str(p.get("type", "")).lower() == "forest" for p in panels)
    if title_str:
        top_margin = 0.79 if n_rows == 1 else 0.88
    else:
        top_margin = 0.90 if n_rows == 1 else 0.94
    wrapped_cap = textwrap.fill(caption_str, width=max(70, int(width_mm * 0.72))) if caption_str else ""
    cap_lines = wrapped_cap.count("\n") + 1 if wrapped_cap else 0
    bottom_margin = min(0.24, 0.12 + cap_lines * 0.032) if wrapped_cap else 0.12
    left_margin = 0.15 if has_forest else 0.09
    right_margin = 0.91 if (has_hm or has_da) else 0.97
    wspace_val = (0.72 if has_forest else 0.38) if n_cols > 1 else 0.25
    gs.update(
        left=left_margin,
        right=right_margin,
        top=top_margin,
        bottom=bottom_margin,
        wspace=float(layout.get("wspace", wspace_val)),
        hspace=float(layout.get("hspace", 0.44 if n_rows > 1 else 0.25)),
    )
    if title_str:
        fig.suptitle(title_str, fontsize=float(fs.get("figure_title", 9.2)), fontweight="bold", color=text_col, y=0.98)
    if wrapped_cap:
        fig.text(0.02, 0.012, wrapped_cap, fontsize=max(5.5, float(fs.get("annotation", 6.0)) - 0.3), color=cols.get("muted_text", "#4B5563"), ha="left", va="bottom")

    exp = save_traceable_figure(
        fig,
        out_svg=out_svg,
        out_pdf=out_pdf,
        out_png=out_png,
        dpi=dpi,
        transparent_bg=bool(spec.get("transparent_bg", False)),
        prim_meta=prim_meta,
        preset_name=preset_name,
    )
    plt.close(fig)

    mapping = {
        "schema_version": "2.0",
        "engine": "matplotlib",
        "figure_id": spec.get("figure_id", "figure"),
        "style_preset": preset_name,
        "font_stack_used": font_stack,
        "physical_size_mm": {"width_mm": width_mm, "height_mm": height_mm},
        "entities": spec.get("entities", []),
        "source_files": source_files_meta,
        "panels": panel_summaries,
        "primitive_count": len(primitives),
        "primitives": primitives,
        "row_to_primitives": row_to_prims,
    }
    return mapping, exp
