#!/usr/bin/env python3
"""Phase 2 Builder & Source-Preserving Editor for scientific-data-chart-skill (Q2).

Supports publication-grade Matplotlib SVG generation (svg.fonttype='none' for 100%
editable <text>) across bar, grouped_bar, line, scatter, box, violin, heatmap, and
multi_panel layouts with real CSV/TSV/XLSX binding, error bars, significance brackets,
Okabe-Ito colorblind/grayscale safety, CJK font setup, PLUS source-preserving SVG restyling.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import html
import json
import math
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

SPEC_PATH = Path(__file__).resolve().parent.parent / "references" / "design_spec.json"

SVG_NS = "http://www.w3.org/2000/svg"
ET.register_namespace("", SVG_NS)
DEFAULT_FONT = "Arial, Helvetica, Liberation Sans, DejaVu Sans, Noto Sans CJK SC, Microsoft YaHei, sans-serif"
GEOM_TAGS = {"path", "rect", "circle", "ellipse", "line", "polyline", "polygon"}
GEOM_ATTRS = ("d", "points", "x", "y", "width", "height", "cx", "cy", "r", "rx", "ry", "x1", "y1", "x2", "y2", "transform")


def esc(v: Any) -> str:
    return html.escape(str(v if v is not None else ""), quote=True)


def local_name(el: ET.Element) -> str:
    return el.tag.split("}", 1)[-1] if "}" in el.tag else el.tag


def text_width(s: str, fs: float) -> float:
    w = 0.0
    for ch in (s or ""):
        c = ord(ch)
        if 0x2E80 <= c <= 0x9FFF or 0xF900 <= c <= 0xFAFF or 0xFF00 <= c <= 0xFFEF:
            w += fs * 1.04
        elif ch.isupper():
            w += fs * 0.66
        elif ch in " ilI1.,:;!|'":
            w += fs * 0.35
        else:
            w += fs * 0.56
    return w


def wrap_lines(text: str, max_w: float, fs: float, max_lines: int = 3) -> list[str]:
    text = (text or "").strip()
    if not text:
        return [""]
    if "\n" in text:
        out: list[str] = []
        for seg in text.splitlines():
            if seg.strip():
                out.extend(wrap_lines(seg.strip(), max_w, fs, max(1, max_lines - len(out))))
            if len(out) >= max_lines:
                break
        return out[:max_lines] or [""]
    if text_width(text, fs) <= max_w:
        return [text]
    toks, buf = [], ""
    for ch in text:
        if ord(ch) >= 0x2E80:
            if buf:
                toks.append(buf)
                buf = ""
            toks.append(ch)
        elif ch.isspace():
            if buf:
                toks.append(buf)
                buf = ""
            toks.append(" ")
        else:
            buf += ch
    if buf:
        toks.append(buf)
    lines, cur = [], ""
    for tk in toks:
        cand = (cur + tk) if (cur or tk != " ") else ""
        if cur and text_width(cand, fs) > max_w:
            lines.append(cur.strip())
            cur = tk.lstrip()
            if len(lines) >= max_lines - 1:
                break
        else:
            cur = cand
    if cur.strip():
        lines.append(cur.strip())
    return lines[:max_lines] or [text]


def norm_refs(raw: Any) -> list[str]:
    if not raw:
        return []
    if isinstance(raw, str):
        return [s.strip() for s in raw.split(";") if s.strip()]
    if isinstance(raw, dict):
        f, loc = str(raw.get("file", "")).strip(), str(raw.get("locator", "")).strip()
        s = f"{f}:{loc}" if (f and loc) else (f or loc)
        return [s] if s else []
    if isinstance(raw, list):
        out: list[str] = []
        for x in raw:
            out.extend(norm_refs(x))
        return out
    return [str(raw)]


def polyline_d(pts: list[tuple[float, float]], dash: str = "") -> str:
    if len(pts) < 2:
        return ""
    pat = [float(x) for x in dash.replace(" ", ",").split(",") if x.strip() and float(x) > 0] if dash else []
    if len(pat) == 1:
        pat = [pat[0], pat[0]]
    if not pat:
        return "M " + " L ".join(f"{x:.1f},{y:.1f}" for x, y in pts)
    subs, pi, rem, draw = [], 0, pat[0], True
    for i in range(len(pts) - 1):
        x1, y1 = pts[i]
        x2, y2 = pts[i + 1]
        L = math.hypot(x2 - x1, y2 - y1)
        if L < 1e-4:
            continue
        ux, uy = (x2 - x1) / L, (y2 - y1) / L
        pos = 0.0
        while pos < L - 1e-4:
            step = min(rem, L - pos)
            if draw and step >= 0.4:
                subs.append(f"M {x1 + ux * pos:.1f},{y1 + uy * pos:.1f} L {x1 + ux * (pos + step):.1f},{y1 + uy * (pos + step):.1f}")
            pos += step
            rem -= step
            if rem <= 1e-4:
                pi = (pi + 1) % len(pat)
                rem = pat[pi]
                draw = (pi % 2 == 0)
    return " ".join(subs) or f"M {pts[0][0]:.1f},{pts[0][1]:.1f} L {pts[-1][0]:.1f},{pts[-1][1]:.1f}"


def inline_end_glyph(kind: str, tx: float, ty: float, ang: float, col: str) -> str:
    ux, uy = math.cos(ang), math.sin(ang)
    px, py = -uy, ux
    if kind in ("inhibition", "tbar"):
        return f'<line x1="{tx + px*6.8:.1f}" y1="{ty + py*6.8:.1f}" x2="{tx - px*6.8:.1f}" y2="{ty - py*6.8:.1f}" stroke="{col}" stroke-width="2.6" stroke-linecap="round"/>'
    if kind == "diamond":
        mx, my = tx - ux * 5.0, ty - uy * 5.0
        bx, by = tx - ux * 10.0, ty - uy * 10.0
        return f'<polygon points="{tx:.1f},{ty:.1f} {mx + px*4:.1f},{my + py*4:.1f} {bx:.1f},{by:.1f} {mx - px*4:.1f},{my - py*4:.1f}" fill="#FFFFFF" stroke="{col}" stroke-width="1.4"/>'
    if kind == "chevron":
        bx, by = tx - ux * 8.0, ty - uy * 8.0
        return f'<polyline points="{bx + px*4.2:.1f},{by + py*4.2:.1f} {tx:.1f},{ty:.1f} {bx - px*4.2:.1f},{by - py*4.2:.1f}" fill="none" stroke="{col}" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"/>'
    if kind == "circle":
        return f'<circle cx="{tx:.1f}" cy="{ty:.1f}" r="3.6" fill="{col}" stroke="#FFFFFF" stroke-width="0.9"/>'
    bx, by = tx - ux * 9.0, ty - uy * 9.0
    nx, ny = tx - ux * 6.5, ty - uy * 6.5
    fill = "#FFFFFF" if kind == "open_arrow" else col
    return f'<polygon points="{tx:.1f},{ty:.1f} {bx + px*4.4:.1f},{by + py*4.4:.1f} {nx:.1f},{ny:.1f} {bx - px*4.4:.1f},{by - py*4.4:.1f}" fill="{fill}" stroke="{col}" stroke-width="1.0"/>'


def geom_sha256(root: ET.Element) -> str:
    h = hashlib.sha256()
    idx = 0
    for el in root.iter():
        ln = local_name(el)
        if ln not in GEOM_TAGS or el.attrib.get("id", "") in ("canvas-bg", "bg"):
            continue
        rec = [str(idx), ln] + [f"{a}={el.attrib[a].strip()}" for a in GEOM_ATTRS if a in el.attrib]
        h.update(("|".join(rec) + "\n").encode("utf-8"))
        idx += 1
    return h.hexdigest()


def edit_svg_dom(in_svg: Path, patch: dict[str, Any], out_svg: Path, text_replaces: list[str], color_maps: list[str]) -> dict[str, Any]:
    root = ET.parse(in_svg).getroot()
    g_before = geom_sha256(root)
    font_family = root.attrib.get("font-family") or DEFAULT_FONT
    ops = list(patch.get("operations", []))
    for tr in text_replaces:
        if "=" in tr:
            o, n = tr.split("=", 1)
            ops.append({"op": "replace_text", "old_text": o, "new_text": n})
    for cm in color_maps:
        if "=" in cm:
            o, n = cm.split("=", 1)
            ops.append({"op": "recolor", "old_color": o, "new_color": n})

    def by_id(tid: str) -> ET.Element | None:
        return next((e for e in root.iter() if e.attrib.get("id") == tid), None)

    recs = []
    for idx, op in enumerate(ops):
        kind = str(op.get("op", ""))
        rec: dict[str, Any] = {"index": idx, "op": kind, "status": "applied"}
        if kind == "update_text":
            el = by_id(str(op.get("target_id", "")))
            if el is None:
                rec["status"] = "not_found"
            else:
                rec["before"] = "".join(el.itertext())
                for ch in list(el):
                    el.remove(ch)
                el.text = str(op.get("new_text", ""))
                rec["after"] = el.text
        elif kind == "replace_text":
            o, n = str(op.get("old_text", "")), str(op.get("new_text", ""))
            cnt = 0
            for el in root.iter():
                if local_name(el) in ("text", "tspan") and el.text and o in el.text:
                    el.text = el.text.replace(o, n)
                    cnt += 1
            rec["replacements"] = cnt
            if cnt == 0:
                rec["status"] = "not_found"
        elif kind == "recolor":
            oc, nc = str(op.get("old_color", "")).lower(), str(op.get("new_color", ""))
            cnt = 0
            for el in root.iter():
                for a in ("fill", "stroke"):
                    if el.attrib.get(a, "").lower() == oc:
                        el.attrib[a] = nc
                        cnt += 1
                st = el.attrib.get("style", "")
                if oc and oc in st.lower():
                    el.attrib["style"] = re.sub(re.escape(oc), nc, st, flags=re.IGNORECASE)
                    cnt += 1
            rec["replacements"] = cnt
        elif kind == "update_style":
            el = by_id(str(op.get("target_id", "")))
            if el is None:
                rec["status"] = "not_found"
            else:
                for k, v in (op.get("styles") or {}).items():
                    el.attrib[k] = str(v)
        elif kind == "add_annotation":
            layer = by_id("layer-annotations") or root
            t = ET.SubElement(layer, f"{{{SVG_NS}}}text", {
                "id": str(op.get("id", f"ann-edit-{idx}")),
                "x": str(op.get("x", 28)), "y": str(op.get("y", 42)),
                "font-family": font_family, "font-size": str(op.get("font_size", "9.5")),
                "fill": str(op.get("fill", "#334155")),
            })
            t.text = str(op.get("text", ""))
        elif kind == "delete_element":
            tid = str(op.get("target_id", ""))
            el = by_id(tid)
            par = next((p for p in root.iter() if el in list(p)), None) if el is not None else None
            if el is not None and par is not None:
                par.remove(el)
            else:
                rec["status"] = "not_found"
        recs.append(rec)

    g_after = geom_sha256(root)
    out_svg.parent.mkdir(parents=True, exist_ok=True)
    out_svg.write_text('<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="unicode") + "\n", encoding="utf-8")
    return {
        "ok": True,
        "mode": "edit",
        "in_svg": str(in_svg),
        "out_svg": str(out_svg),
        "geometry_sha256_before": g_before,
        "geometry_sha256_after": g_after,
        "geometry_invariant_verified": g_before == g_after,
        "change_records": recs,
    }


def _f(v: Any, d: float = 0.0) -> float:
    if v is None:
        return d
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip().replace(",", "").rstrip("%")
    try:
        return float(s)
    except ValueError:
        m = re.search(r"[-+]?\d+(?:\.\d+)?", s)
        return float(m.group(0)) if m else d


def load_table_rows(path: Path | None) -> list[dict[str, Any]]:
    if not path or not path.is_file():
        return []
    ext = path.suffix.lower()
    if ext in (".csv", ".tsv"):
        delim = "\t" if ext == ".tsv" else ","
        with path.open("r", encoding="utf-8-sig", newline="") as f:
            return list(csv.DictReader(f, delimiter=delim))
    if ext in (".xlsx", ".xls"):
        try:
            import openpyxl  # type: ignore

            wb = openpyxl.load_workbook(str(path), data_only=True, read_only=True)
            ws = wb[wb.sheetnames[0]]
            all_r = [list(r) for r in ws.iter_rows(values_only=True)]
            wb.close()
            if all_r:
                hdrs = [str(c if c is not None else f"col_{i}") for i, c in enumerate(all_r[0])]
                return [dict(zip(hdrs, r)) for r in all_r[1:]]
        except Exception:
            pass
    return []


def draw_panel_mpl(ax: Any, panel: dict[str, Any], rows: list[dict[str, Any]], pal: list[str], markers: list[str], lstyles: list[Any], fs: float) -> None:
    ctype = str(panel.get("chart_type") or panel.get("type") or "bar").lower()
    x_col = panel.get("x_col")
    y_col = panel.get("y_col")
    err_col = panel.get("err_col")
    g_col = panel.get("group_col")

    # Resolve inline series or CSV columns
    series = panel.get("series") or []
    cats = [str(x) for x in (panel.get("categories") or panel.get("x") or [])]

    if not series and rows and x_col and y_col:
        if g_col:
            groups = []
            for r in rows:
                g = str(r.get(g_col, ""))
                if g not in groups:
                    groups.append(g)
            if not cats:
                for r in rows:
                    xv = str(r.get(x_col, ""))
                    if xv not in cats:
                        cats.append(xv)
            for g in groups:
                g_rows = [r for r in rows if str(r.get(g_col, "")) == g]
                m_val = {str(r.get(x_col, "")): _f(r.get(y_col)) for r in g_rows}
                m_err = {str(r.get(x_col, "")): _f(r.get(err_col)) for r in g_rows} if err_col else {}
                series.append({"name": g, "values": [m_val.get(c, 0.0) for c in cats], "err": [m_err.get(c, 0.0) for c in cats] if err_col else []})
        else:
            cats = [str(r.get(x_col, "")) for r in rows]
            series = [{"name": str(y_col), "values": [_f(r.get(y_col)) for r in rows], "err": [_f(r.get(err_col)) for r in rows] if err_col else []}]

    if ctype in ("bar", "grouped_bar"):
        n_s = max(1, len(series))
        x_idx = list(range(len(cats)))
        bw = min(0.72 / n_s, 0.36 if n_s > 1 else 0.56)
        for si, s in enumerate(series):
            vals = [_f(v) for v in (s.get("values") or s.get("y") or [])]
            errs = [_f(e) for e in (s.get("err") or s.get("yerr") or [])]
            offs = [xi + (si - (n_s - 1) / 2.0) * bw for xi in x_idx[: len(vals)]]
            col = s.get("color") or pal[si % len(pal)]
            ax.bar(offs, vals, width=bw * 0.92, label=s.get("name", f"S{si+1}"), color=col, edgecolor="#1E293B", linewidth=0.7, yerr=errs if any(errs) else None, capsize=3.5, error_kw={"elinewidth": 1.1, "ecolor": "#0F172A"})
            if panel.get("show_values", True):
                for ox, v, e in zip(offs, vals, errs or [0.0] * len(vals)):
                    ax.text(ox, v + e + max(vals + [1.0]) * 0.025, f"{v:g}", ha="center", va="bottom", fontsize=fs - 1.2, fontweight="bold", color="#0F172A")
        ax.set_xticks(x_idx)
        ax.set_xticklabels(cats, fontsize=fs)
    elif ctype == "line":
        for si, s in enumerate(series):
            xv = s.get("x") or cats or list(range(len(s.get("values", []))))
            yv = [_f(v) for v in (s.get("values") or s.get("y") or [])]
            ev = [_f(e) for e in (s.get("err") or s.get("yerr") or [])]
            col = s.get("color") or pal[si % len(pal)]
            ls = lstyles[si % len(lstyles)]
            mk = markers[si % len(markers)]
            if any(ev):
                ax.errorbar(xv[: len(yv)], yv, yerr=ev, label=s.get("name", f"S{si+1}"), color=col, linestyle=ls, marker=mk, markersize=5.2, linewidth=1.9, capsize=3.0)
            else:
                ax.plot(xv[: len(yv)], yv, label=s.get("name", f"S{si+1}"), color=col, linestyle=ls, marker=mk, markersize=5.2, linewidth=1.9)
    elif ctype == "scatter":
        for si, s in enumerate(series):
            xv = [_f(v) for v in (s.get("x") or [])]
            yv = [_f(v) for v in (s.get("y") or s.get("values") or [])]
            col = s.get("color") or pal[si % len(pal)]
            ax.scatter(xv, yv, label=s.get("name", f"S{si+1}"), color=col, marker=markers[si % len(markers)], s=38, alpha=0.85, edgecolors="#0F172A", linewidths=0.5)
    elif ctype in ("box", "violin"):
        data_cols = [[_f(v) for v in (s.get("values") or [])] for s in series]
        lbls = [str(s.get("name", f"G{i+1}")) for i, s in enumerate(series)]
        if ctype == "box":
            bp = ax.boxplot(data_cols, labels=lbls, patch_artist=True, medianprops={"color": "#0F172A", "linewidth": 1.6})
            for pi, box in enumerate(bp["boxes"]):
                box.set_facecolor(pal[pi % len(pal)])
                box.set_alpha(0.75)
        else:
            vp = ax.violinplot(data_cols, showmeans=True, showmedians=True)
            for pi, body in enumerate(vp["bodies"]):
                body.set_facecolor(pal[pi % len(pal)])
                body.set_alpha(0.7)
            ax.set_xticks(range(1, len(lbls) + 1))
            ax.set_xticklabels(lbls, fontsize=fs)
    elif ctype == "heatmap":
        mat = [[_f(c) for c in r] for r in (panel.get("matrix") or [[0]])]
        im = ax.imshow(mat, cmap=panel.get("cmap", "viridis"), aspect="auto")
        if panel.get("x_labels"):
            ax.set_xticks(range(len(panel["x_labels"])))
            ax.set_xticklabels(panel["x_labels"], fontsize=fs - 0.5)
        if panel.get("y_labels"):
            ax.set_yticks(range(len(panel["y_labels"])))
            ax.set_yticklabels(panel["y_labels"], fontsize=fs - 0.5)
        for ri, row in enumerate(mat):
            for ci, val in enumerate(row):
                ax.text(ci, ri, f"{val:g}", ha="center", va="center", fontsize=fs - 1.2, color="#FFFFFF" if val < (max(max(r) for r in mat) * 0.65) else "#0F172A")
        ax.figure.colorbar(im, ax=ax, fraction=0.046, pad=0.04)

    # Significance brackets
    for br in (panel.get("annotations") or panel.get("sig_brackets") or []):
        if isinstance(br, dict) and "x1" in br and "x2" in br and "y" in br:
            x1, x2, y = float(br["x1"]), float(br["x2"]), float(br["y"])
            h_tip = float(br.get("h", max(0.02, abs(y) * 0.03)))
            ax.plot([x1, x1, x2, x2], [y - h_tip, y, y, y - h_tip], color="#0F172A", linewidth=1.1)
            ax.text((x1 + x2) / 2.0, y + h_tip * 0.2, str(br.get("label", "*")), ha="center", va="bottom", fontsize=fs - 0.5, fontweight="bold", color="#0F172A")

    ax.set_title(str(panel.get("title", "")), fontsize=fs + 1.2, fontweight="bold", pad=8, color="#0F172A")
    if panel.get("xlabel"):
        ax.set_xlabel(str(panel["xlabel"]), fontsize=fs, fontweight="600", color="#1E293B")
    if panel.get("ylabel"):
        ax.set_ylabel(str(panel["ylabel"]), fontsize=fs, fontweight="600", color="#1E293B")
    if panel.get("panel_label"):
        ax.text(-0.10, 1.07, str(panel["panel_label"]), transform=ax.transAxes, fontsize=fs + 3.0, fontweight="bold", va="top", color="#0F172A")
    if ctype != "heatmap":
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
        ax.grid(axis="y", linestyle="--", alpha=0.35, color="#94A3B8")
        ax.set_axisbelow(True)
    if len(series) > 1 and ctype in ("bar", "grouped_bar", "line", "scatter"):
        ax.legend(frameon=True, facecolor="#FFFFFF", edgecolor="#CBD5E1", fontsize=fs - 0.8, loc="best")
    if panel.get("ylim"):
        ax.set_ylim(panel["ylim"])


def generate_chart_svg(ir: dict[str, Any], spec: dict[str, Any], font_family: str, out_svg: Path, data_csv: Path | None = None) -> dict[str, Any]:
    import matplotlib  # type: ignore

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt  # type: ignore

    preset_name = str(ir.get("preset", "Nature"))
    p_cfg = spec["presets"].get(preset_name, spec["presets"]["Nature"])
    pal = spec["okabe_ito"]
    fs = float(p_cfg["font_pt"])
    cjk_list = [f.strip().strip("'\"") for f in font_family.split(",") if f.strip()]
    plt.rcParams["svg.fonttype"] = "none"
    plt.rcParams["font.sans-serif"] = cjk_list + ["Microsoft YaHei", "Noto Sans CJK SC", "DejaVu Sans", "Arial"]
    plt.rcParams["axes.unicode_minus"] = False

    rows = load_table_rows(data_csv or (Path(ir["data_csv"]) if ir.get("data_csv") else None))
    panels = list(ir.get("panels") or [ir])
    ncols = min(len(panels), int(ir.get("ncols", 2 if len(panels) > 1 else 1)))
    nrows = math.ceil(len(panels) / max(1, ncols))
    fw = float(ir.get("width_in", p_cfg["width_in"] * (1.28 if ncols > 1 else 1.0)))
    fh = float(ir.get("height_in", p_cfg["height_in"] * (0.95 * nrows)))

    fig, axes = plt.subplots(nrows, ncols, figsize=(fw, fh), squeeze=False)
    for idx, p in enumerate(panels):
        r, c = divmod(idx, ncols)
        draw_panel_mpl(axes[r][c], p, rows, pal, spec["markers"], spec["linestyles"], fs)
    for idx in range(len(panels), nrows * ncols):
        r, c = divmod(idx, ncols)
        axes[r][c].axis("off")

    if ir.get("suptitle") or (len(panels) > 1 and ir.get("title")):
        fig.suptitle(str(ir.get("suptitle") or ir.get("title")), fontsize=float(p_cfg["title_pt"]) + 1.0, fontweight="bold", color="#0F172A", y=0.98)
    if ir.get("footnote"):
        fig.text(0.01, 0.01, str(ir["footnote"]), fontsize=fs - 1.5, color="#475569")

    fig.tight_layout(rect=[0.0, 0.03 if ir.get("footnote") else 0.0, 1.0, 0.93 if (ir.get("suptitle") or len(panels) > 1) else 1.0])
    out_svg.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(str(out_svg), format="svg")
    plt.close(fig)

    trace = {
        "title": str(ir.get("title") or ir.get("suptitle") or "Scientific Data Chart"),
        "preset": preset_name,
        "panels": [{"id": f"panel_{i+1}", "title": str(p.get("title", "")), "source_refs": norm_refs(p.get("source_refs") or p.get("source_ref") or ir.get("source_refs") or ir.get("source_ref") or (data_csv.name if data_csv else ""))} for i, p in enumerate(panels)],
        "rows_bound": len(rows),
    }
    return trace


def main() -> int:
    ap = argparse.ArgumentParser(description="Generate publication data chart SVG or restyle/edit existing SVG (Q2).")
    ap.add_argument("--mode", choices=["generate", "edit"], default="generate")
    ap.add_argument("--ir", "--spec", dest="ir", help="chart_spec.json (generate mode)")
    ap.add_argument("--data-csv", help="Optional real CSV/TSV/XLSX data file")
    ap.add_argument("--in-svg", help="Existing SVG (edit mode)")
    ap.add_argument("--patch", help="edit_patch.json (edit mode)")
    ap.add_argument("--text-replace", "--replace-text", dest="text_replace", action="append", default=[])
    ap.add_argument("--color-map", "--recolor", dest="color_map", action="append", default=[])
    ap.add_argument("--font-family", default=DEFAULT_FONT)
    ap.add_argument("--out-svg", required=True)
    ap.add_argument("--out-trace", help="Output traceability_map.json or change_records.json")
    args = ap.parse_args()

    out_svg = Path(args.out_svg)
    if args.mode == "edit":
        patch = json.loads(Path(args.patch).read_text(encoding="utf-8-sig")) if args.patch and Path(args.patch).is_file() else {}
        res = edit_svg_dom(Path(args.in_svg), patch, out_svg, args.text_replace, args.color_map)
        if args.out_trace:
            Path(args.out_trace).parent.mkdir(parents=True, exist_ok=True)
            Path(args.out_trace).write_text(json.dumps(res, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    ir = json.loads(Path(args.ir).read_text(encoding="utf-8-sig"))
    if isinstance(ir, dict) and "generate_ir_example" in ir and not ir.get("panels"):
        ir = ir["generate_ir_example"]
    spec = json.loads(SPEC_PATH.read_text(encoding="utf-8"))
    trace = generate_chart_svg(ir, spec, args.font_family, out_svg, Path(args.data_csv) if args.data_csv else None)
    if args.out_trace:
        Path(args.out_trace).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out_trace).write_text(json.dumps(trace, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"ok": True, "mode": "generate", "out_svg": str(out_svg), "panels": len(trace["panels"]), "rows_bound": trace["rows_bound"]}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
