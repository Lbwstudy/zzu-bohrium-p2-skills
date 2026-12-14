#!/usr/bin/env python3
"""Phase 2 Build / Edit: Publication Graphical Abstract SVG Engine (graphical-abstract-skill)."""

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


PRESETS: dict[str, dict[str, Any]] = {
    "Journal_Modern": {
        "bg": "#FFFFFF", "ink": "#0F172A", "muted": "#475569", "border": "#CBD5E1",
        "panel_bg": "#F8FAFC", "card_bg": "#FFFFFF",
        "accents": ["#1D4ED8", "#0F766E", "#7C3AED", "#B45309"],
        "bar_colors": ["#1D4ED8", "#0F766E", "#64748B", "#D97706", "#BE185D"],
        "kpi_bg": "#EFF6FF",
    },
    "Nature_GA": {
        "bg": "#FFFFFF", "ink": "#18212F", "muted": "#4B5563", "border": "#D1D5DB",
        "panel_bg": "#F9FAFB", "card_bg": "#FFFFFF",
        "accents": ["#0F766E", "#1E4E8C", "#B45309", "#6D28D9"],
        "bar_colors": ["#0F766E", "#1E4E8C", "#94A3B8", "#C2410C", "#6D28D9"],
        "kpi_bg": "#ECFDF5",
    },
    "Academic_CJK": {
        "bg": "#FFFFFF", "ink": "#172033", "muted": "#475569", "border": "#CBD5E1",
        "panel_bg": "#F8FAFC", "card_bg": "#FFFFFF",
        "accents": ["#1E40AF", "#0F766E", "#7E22CE", "#C2410C"],
        "bar_colors": ["#1E40AF", "#0F766E", "#64748B", "#D97706", "#BE185D"],
        "kpi_bg": "#EFF6FF",
    },
}


def has_cjk(s: str) -> bool:
    return any(0x2E80 <= ord(c) <= 0x9FFF for c in (s or ""))


def safe_float(val: Any, default: float = 0.0) -> float:
    if isinstance(val, (int, float)):
        return float(val) if math.isfinite(float(val)) else default
    if val is None:
        return default
    s = str(val).strip().replace(",", "")
    m = re.search(r"[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?", s)
    if not m:
        return default
    try:
        v = float(m.group(0))
        return v if math.isfinite(v) else default
    except ValueError:
        return default


def load_csv_bars(csv_path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with csv_path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        if not reader.fieldnames or len(reader.fieldnames) < 2:
            return rows
        k_lbl, k_val = reader.fieldnames[0], reader.fieldnames[1]
        for r in reader:
            lbl = str(r.get(k_lbl, "")).strip()
            if lbl:
                rows.append({"label": lbl, "value": safe_float(r.get(k_val), 0.0)})
    return rows


def compute_panel_rects(layout: str, n_panels: int, canvas_w: float, top_y: float, body_h: float, pad_x: float) -> list[tuple[float, float, float, float]]:
    usable_w = canvas_w - 2 * pad_x
    gap = 22.0
    if layout == "grid_2x2" or (n_panels == 4 and layout == "2x2"):
        pw = (usable_w - gap) / 2.0
        ph = (body_h - gap) / 2.0
        return [
            (pad_x, top_y, pw, ph),
            (pad_x + pw + gap, top_y, pw, ph),
            (pad_x, top_y + ph + gap, pw, ph),
            (pad_x + pw + gap, top_y + ph + gap, pw, ph),
        ][:n_panels]
    if layout == "hero_top_bottom" and n_panels >= 3:
        top_h = body_h * 0.48
        bot_h = body_h - top_h - gap
        bot_n = n_panels - 1
        bw = (usable_w - (bot_n - 1) * gap) / bot_n
        rects = [(pad_x, top_y, usable_w, top_h)]
        for i in range(bot_n):
            rects.append((pad_x + i * (bw + gap), top_y + top_h + gap, bw, bot_h))
        return rects
    # Default: horizontal_4panel / horizontal_3panel (single row)
    n = max(1, n_panels)
    pw = (usable_w - (n - 1) * gap) / n
    return [(pad_x + i * (pw + gap), top_y, pw, body_h) for i in range(n)]


def render_panel_content(
    panel: dict[str, Any],
    pid: str,
    px: float,
    py: float,
    pw: float,
    ph: float,
    accent: str,
    p: dict[str, Any],
    csv_bars: list[dict[str, Any]] | None,
) -> tuple[str, list[str]]:
    """Render panel internal modules with strict vertical budget so NOTHING overflows."""
    inner_x = px + 14.0
    inner_w = pw - 28.0
    cur_y = py + 44.0
    bottom_limit = py + ph - 12.0
    parts: list[str] = []
    used_mods: list[str] = []

    bullets = [str(b).strip() for b in (panel.get("bullets") or panel.get("points") or []) if str(b).strip()]
    kpis = panel.get("kpi_cards") or panel.get("kpis") or panel.get("metrics") or []
    table = panel.get("comparison_table") or panel.get("table")
    bar_chart = panel.get("bar_chart") or panel.get("bars")
    if isinstance(bar_chart, list):
        bar_chart = {"items": bar_chart}
    if bar_chart is None and csv_bars and panel.get("use_data_csv"):
        bar_chart = {"items": csv_bars, "unit": ""}
    line_chart = panel.get("line_chart")
    flow = panel.get("entity_flow") or panel.get("flow") or panel.get("entities")
    scale_bar = panel.get("scale_bar")

    # Pre-calculate reserved heights from bottom up so visual modules never collide
    reserve_scale = 26.0 if scale_bar else 0.0
    reserve_kpi = 60.0 if kpis else 0.0
    reserve_tbl = 0.0
    tbl_rows: list[list[str]] = []
    tbl_hdrs: list[str] = []
    if isinstance(table, dict):
        tbl_hdrs = [str(x) for x in (table.get("headers") or table.get("columns") or [])]
        raw_r = table.get("rows") or table.get("entries") or []
        for r in raw_r[:4]:
            if isinstance(r, dict):
                tbl_rows.append([str(r.get(h, "")) for h in tbl_hdrs])
            elif isinstance(r, list):
                tbl_rows.append([str(c) for c in r])
        if tbl_hdrs or tbl_rows:
            reserve_tbl = 22.0 + (len(tbl_rows) + (1 if tbl_hdrs else 0)) * 20.0 + 10.0

    # 1. Bullets (compact, top of panel)
    if bullets:
        used_mods.append("bullets")
        has_heavy = bool(bar_chart or line_chart or flow or reserve_tbl > 0)
        max_b = 3 if has_heavy else 5
        max_ln = 3 if has_heavy else 4
        for b in bullets[:max_b]:
            blines = wrap_lines(b, inner_w - 14.0, 11.2, max_ln)
            if cur_y + len(blines) * 15.0 > bottom_limit - reserve_kpi - reserve_tbl - reserve_scale - 16.0:
                break
            parts.append(f'<circle cx="{inner_x + 4:.1f}" cy="{cur_y + 6:.1f}" r="2.8" fill="{accent}"/>')
            for bl in blines:
                parts.append(f'<text x="{inner_x + 12:.1f}" y="{cur_y + 10:.1f}" font-size="11.2" fill="{p["ink"]}">{esc(bl)}</text>')
                cur_y += 15.0
            cur_y += 4.0
        cur_y += 4.0

    # Available vertical height for primary visual (entity_flow / bar_chart / line_chart)
    avail_vis_h = bottom_limit - cur_y - reserve_tbl - reserve_kpi - reserve_scale - 6.0

    # 2. Entity flow inside panel
    if flow and avail_vis_h >= 62.0:
        used_mods.append("entity_flow")
        items = flow if isinstance(flow, list) else (flow.get("nodes") or flow.get("steps") or [])
        items = items[:4]
        n_f = len(items)
        if n_f > 0:
            box_h = min(44.0, (avail_vis_h - (n_f - 1) * 18.0) / n_f)
            box_h = max(28.0, box_h)
            step_gap = 18.0 if n_f > 1 else 0.0
            for fi, it in enumerate(items):
                lbl = str(it.get("label") or it.get("name") or it) if isinstance(it, dict) else str(it)
                sub = str(it.get("sublabel") or it.get("detail") or "") if isinstance(it, dict) else ""
                fy = cur_y + fi * (box_h + step_gap)
                if fy + box_h > bottom_limit - reserve_tbl - reserve_kpi - reserve_scale:
                    break
                parts.append(
                    f'<rect x="{inner_x:.1f}" y="{fy:.1f}" width="{inner_w:.1f}" height="{box_h:.1f}" rx="7" fill="#FFFFFF" stroke="{accent}" stroke-width="1.4"/>'
                    f'<text x="{inner_x + inner_w/2:.1f}" y="{fy + (box_h/2 + 4 if not sub else box_h/2 - 1):.1f}" text-anchor="middle" font-size="11.4" font-weight="700" fill="{p["ink"]}">{esc((wrap_lines(lbl, inner_w - 16, 11.4, 1) or [""])[0])}</text>'
                )
                if sub and box_h >= 34.0:
                    parts.append(f'<text x="{inner_x + inner_w/2:.1f}" y="{fy + box_h/2 + 12:.1f}" text-anchor="middle" font-size="9.6" fill="{p["muted"]}">{esc((wrap_lines(sub, inner_w - 16, 9.6, 1) or [""])[0])}</text>')
                if fi < n_f - 1 and fy + box_h + step_gap <= bottom_limit - reserve_tbl - reserve_kpi - reserve_scale:
                    ax = inner_x + inner_w / 2.0
                    y1, y2 = fy + box_h + 2.0, fy + box_h + step_gap - 3.0
                    parts.append(
                        f'<line x1="{ax:.1f}" y1="{y1:.1f}" x2="{ax:.1f}" y2="{y2:.1f}" stroke="{accent}" stroke-width="1.8"/>'
                        f'{inline_end_glyph("arrow", ax, y2 + 2.0, math.pi / 2.0, accent)}'
                    )
            cur_y += n_f * box_h + max(0, n_f - 1) * step_gap + 10.0

    # 3. Bar chart (strictly bounded by avail_vis_h)
    avail_bc_h = bottom_limit - cur_y - reserve_tbl - reserve_kpi - reserve_scale - 6.0
    if isinstance(bar_chart, dict) and avail_bc_h >= 78.0:
        items = bar_chart.get("items") or bar_chart.get("bars") or bar_chart.get("values") or bar_chart.get("data") or []
        if items:
            used_mods.append("bar_chart")
            bc_title = str(bar_chart.get("title") or "")
            unit = str(bar_chart.get("unit") or "")
            ch_h = min(150.0, avail_bc_h)
            top_pad = 18.0 if bc_title else 8.0
            bot_pad = 24.0
            plot_y = cur_y + top_pad
            plot_h = max(36.0, ch_h - top_pad - bot_pad)
            parts.append(f'<rect x="{inner_x:.1f}" y="{cur_y:.1f}" width="{inner_w:.1f}" height="{ch_h:.1f}" rx="7" fill="#FFFFFF" stroke="{p["border"]}" stroke-width="1.0"/>')
            if bc_title:
                parts.append(f'<text x="{inner_x + 8:.1f}" y="{cur_y + 13:.1f}" font-size="10.2" font-weight="700" fill="{p["muted"]}">{esc((wrap_lines(bc_title, inner_w - 16, 10.2, 1) or [""])[0])}</text>')
            vals = [safe_float(it.get("value") if isinstance(it, dict) else it, 0.0) for it in items[:6]]
            vmax = max(max(vals, default=1.0), 1e-6)
            n_b = len(vals)
            slot_w = (inner_w - 20.0) / max(1, n_b)
            bw = min(38.0, slot_w * 0.62)
            base_y = plot_y + plot_h
            parts.append(f'<line x1="{inner_x + 10:.1f}" y1="{base_y:.1f}" x2="{inner_x + inner_w - 10:.1f}" y2="{base_y:.1f}" stroke="{p["border"]}" stroke-width="1.0"/>')
            for bi, it in enumerate(items[:6]):
                val = vals[bi]
                lbl = str(it.get("label") or it.get("name") or f"B{bi+1}") if isinstance(it, dict) else f"B{bi+1}"
                bh = max(3.0, (val / vmax) * (plot_h - 14.0))
                bx = inner_x + 10.0 + bi * slot_w + (slot_w - bw) / 2.0
                by = base_y - bh
                bcol = str(it.get("color")) if isinstance(it, dict) and it.get("color") else p["bar_colors"][bi % len(p["bar_colors"])]
                parts.append(
                    f'<rect x="{bx:.1f}" y="{by:.1f}" width="{bw:.1f}" height="{bh:.1f}" rx="3" fill="{bcol}"/>'
                    f'<text x="{bx + bw/2:.1f}" y="{by - 3:.1f}" text-anchor="middle" font-size="9.5" font-weight="700" fill="{p["ink"]}">{val:g}{esc(unit)}</text>'
                    f'<text x="{bx + bw/2:.1f}" y="{base_y + 13:.1f}" text-anchor="middle" font-size="9.2" fill="{p["muted"]}">{esc((wrap_lines(lbl, slot_w - 2, 9.2, 1) or [""])[0])}</text>'
                )
            cur_y += ch_h + 8.0

    # 4. Line chart (optional)
    avail_lc_h = bottom_limit - cur_y - reserve_tbl - reserve_kpi - reserve_scale - 6.0
    if isinstance(line_chart, dict) and avail_lc_h >= 78.0:
        series = line_chart.get("series") or []
        if series:
            used_mods.append("line_chart")
            ch_h = min(136.0, avail_lc_h)
            parts.append(f'<rect x="{inner_x:.1f}" y="{cur_y:.1f}" width="{inner_w:.1f}" height="{ch_h:.1f}" rx="7" fill="#FFFFFF" stroke="{p["border"]}" stroke-width="1.0"/>')
            px0, py0, pw0, ph0 = inner_x + 24.0, cur_y + 16.0, inner_w - 36.0, ch_h - 34.0
            parts.append(f'<line x1="{px0:.1f}" y1="{py0 + ph0:.1f}" x2="{px0 + pw0:.1f}" y2="{py0 + ph0:.1f}" stroke="{p["border"]}" stroke-width="1.0"/>')
            parts.append(f'<line x1="{px0:.1f}" y1="{py0:.1f}" x2="{px0:.1f}" y2="{py0 + ph0:.1f}" stroke="{p["border"]}" stroke-width="1.0"/>')
            all_y = [safe_float(v) for s in series for v in (s.get("values") or s.get("y") or [])]
            ymin, ymax = min(all_y, default=0.0), max(all_y, default=1.0)
            if abs(ymax - ymin) < 1e-6:
                ymax = ymin + 1.0
            for si, s in enumerate(series[:3]):
                ys = [safe_float(v) for v in (s.get("values") or s.get("y") or [])]
                if len(ys) < 2:
                    continue
                scol = str(s.get("color") or p["bar_colors"][si % len(p["bar_colors"])])
                pts = [(px0 + (i / (len(ys) - 1)) * pw0, py0 + ph0 - ((v - ymin) / (ymax - ymin)) * ph0) for i, v in enumerate(ys)]
                parts.append(f'<path d="{polyline_d(pts)}" fill="none" stroke="{scol}" stroke-width="2.0"/>')
                for pt in pts:
                    parts.append(f'<circle cx="{pt[0]:.1f}" cy="{pt[1]:.1f}" r="2.6" fill="{scol}"/>')
            cur_y += ch_h + 8.0

    # 5. Comparison table (strictly fits reserved height)
    if reserve_tbl > 0 and cur_y + reserve_tbl <= bottom_limit - reserve_kpi - reserve_scale + 4.0:
        used_mods.append("comparison_table")
        ncols = max(len(tbl_hdrs), max((len(r) for r in tbl_rows), default=1))
        cw = inner_w / max(1, ncols)
        t_title = str(table.get("title") or "") if isinstance(table, dict) else ""
        if t_title:
            parts.append(f'<text x="{inner_x + 2:.1f}" y="{cur_y + 12:.1f}" font-size="10.0" font-weight="700" fill="{p["muted"]}">{esc((wrap_lines(t_title, inner_w - 4, 10.0, 1) or [""])[0])}</text>')
            cur_y += 16.0
        if tbl_hdrs:
            parts.append(f'<rect x="{inner_x:.1f}" y="{cur_y:.1f}" width="{inner_w:.1f}" height="20" rx="4" fill="{accent}" fill-opacity="0.14"/>')
            for ci, htxt in enumerate(tbl_hdrs[:ncols]):
                parts.append(f'<text x="{inner_x + ci*cw + 6:.1f}" y="{cur_y + 13.5:.1f}" font-size="9.6" font-weight="700" fill="{accent}">{esc((wrap_lines(htxt, cw - 10, 9.6, 1) or [""])[0])}</text>')
            cur_y += 20.0
        for ri, row in enumerate(tbl_rows):
            bg_r = "#FFFFFF" if ri % 2 == 0 else "#F1F5F9"
            parts.append(f'<rect x="{inner_x:.1f}" y="{cur_y:.1f}" width="{inner_w:.1f}" height="20" fill="{bg_r}" stroke="{p["border"]}" stroke-width="0.6"/>')
            for ci, cell in enumerate(row[:ncols]):
                fw = "700" if ci == 0 else "400"
                parts.append(f'<text x="{inner_x + ci*cw + 6:.1f}" y="{cur_y + 13.5:.1f}" font-size="9.5" font-weight="{fw}" fill="{p["ink"]}">{esc((wrap_lines(cell, cw - 10, 9.5, 1) or [""])[0])}</text>')
            cur_y += 20.0
        cur_y += 8.0

    # 6. KPI cards (anchored neatly near bottom above scale bar)
    if kpis:
        used_mods.append("kpi_cards")
        klist = kpis[:3]
        ky = max(cur_y, bottom_limit - reserve_scale - 54.0)
        kw = (inner_w - (len(klist) - 1) * 8.0) / len(klist)
        for ki, kp in enumerate(klist):
            val = str(kp.get("value") or kp.get("metric") or "") if isinstance(kp, dict) else str(kp)
            lbl = str(kp.get("label") or kp.get("name") or "") if isinstance(kp, dict) else ""
            kx = inner_x + ki * (kw + 8.0)
            parts.append(
                f'<rect x="{kx:.1f}" y="{ky:.1f}" width="{kw:.1f}" height="50" rx="7" fill="{p["kpi_bg"]}" stroke="{accent}" stroke-width="1.2"/>'
                f'<text x="{kx + kw/2:.1f}" y="{ky + 23:.1f}" text-anchor="middle" font-size="15.0" font-weight="800" fill="{accent}">{esc((wrap_lines(val, kw - 10, 15.0, 1) or [""])[0])}</text>'
                f'<text x="{kx + kw/2:.1f}" y="{ky + 40:.1f}" text-anchor="middle" font-size="9.5" fill="{p["muted"]}">{esc((wrap_lines(lbl, kw - 10, 9.5, 1) or [""])[0])}</text>'
            )

    # 7. Scale bar (optional)
    if scale_bar:
        used_mods.append("scale_bar")
        sy = bottom_limit - 12.0
        slbl = str(scale_bar.get("label") if isinstance(scale_bar, dict) else scale_bar)
        parts.append(
            f'<line x1="{inner_x + inner_w - 76:.1f}" y1="{sy:.1f}" x2="{inner_x + inner_w - 6:.1f}" y2="{sy:.1f}" stroke="{p["ink"]}" stroke-width="3.0"/>'
            f'<text x="{inner_x + inner_w - 41:.1f}" y="{sy - 5:.1f}" text-anchor="middle" font-size="9.5" font-weight="600" fill="{p["ink"]}">{esc(slbl)}</text>'
        )

    return "\n".join(parts), used_mods


def build_ga_svg(spec: dict[str, Any], preset_name: str, font_family: str, csv_bars: list[dict[str, Any]] | None) -> tuple[str, dict[str, Any]]:
    p = PRESETS.get(preset_name, PRESETS["Journal_Modern"])
    title = str(spec.get("title") or "Graphical Abstract")
    subtitle = str(spec.get("subtitle") or spec.get("takeaway") or "")
    cjk = has_cjk(title + subtitle + json.dumps(spec, ensure_ascii=False))
    layout = str(spec.get("layout") or "horizontal_4panel").lower()

    raw_panels = spec.get("panels") or spec.get("sections") or spec.get("stages") or []
    if not raw_panels:
        raw_panels = [{"id": "p1", "title": "Overview", "bullets": [subtitle or title]}]

    canvas_w = 1360.0 if layout.startswith("horizontal") and len(raw_panels) >= 4 else 1240.0
    pad_x = 32.0
    title_lines = wrap_lines(title, canvas_w - 2 * pad_x, 21.5, 2)
    sub_lines = wrap_lines(subtitle, canvas_w - 2 * pad_x, 12.5, 2) if subtitle else []
    header_h = 26.0 + len(title_lines) * 28.0 + (len(sub_lines) * 18.0 + 8.0 if sub_lines else 6.0)
    top_y = header_h + 14.0
    body_h = 460.0 if layout == "grid_2x2" else 420.0

    rects = compute_panel_rects(layout, len(raw_panels), canvas_w, top_y, body_h, pad_x)
    parts = [
        f'<?xml version="1.0" encoding="UTF-8"?>',
        f'<svg xmlns="{SVG_NS}" viewBox="0 0 {canvas_w:.0f} __H__" width="{canvas_w:.0f}" height="__H__" font-family="{esc(font_family)}">',
        f'<rect id="canvas-bg" x="0" y="0" width="{canvas_w:.0f}" height="__H__" fill="{p["bg"]}"/>',
        '<g id="layer-header">',
    ]
    ty = 34.0
    for li, ln in enumerate(title_lines):
        tid = "ga-title" if li == 0 else f"ga-title-{li}"
        parts.append(f'<text id="{tid}" x="{pad_x:.1f}" y="{ty:.1f}" font-size="21.5" font-weight="800" fill="{p["ink"]}">{esc(ln)}</text>')
        ty += 28.0
    for ln in sub_lines:
        parts.append(f'<text x="{pad_x:.1f}" y="{ty:.1f}" font-size="12.5" fill="{p["muted"]}">{esc(ln)}</text>')
        ty += 18.0
    parts.append(f'<line x1="{pad_x:.1f}" y1="{header_h:.1f}" x2="{canvas_w - pad_x:.1f}" y2="{header_h:.1f}" stroke="{p["border"]}" stroke-width="1.3"/>')
    parts.append("</g>")

    parts.append('<g id="layer-panels">')
    trace_panels: list[dict[str, Any]] = []
    legend_entries: list[tuple[str, str, str]] = []
    for idx, (panel, (px, py, pw, ph)) in enumerate(zip(raw_panels, rects)):
        pid = str(panel.get("id") or f"panel_{idx+1}")
        step_tag = str(panel.get("step") or f"0{idx+1}")
        heading = str(panel.get("title") or panel.get("heading") or f"Stage {idx+1}")
        role = str(panel.get("role") or f"stage_{idx+1}")
        accent = p["accents"][idx % len(p["accents"])]
        legend_entries.append((role, heading, accent))
        inner_svg, used_mods = render_panel_content(panel, pid, px, py, pw, ph, accent, p, csv_bars)
        hdr_txt = (wrap_lines(heading, pw - 58.0, 13.5, 1) or [""])[0]
        parts.append(
            f'<g id="{esc(pid)}" data-entity-id="{esc(pid)}" data-category="{esc(role)}" data-bbox="{px:.1f},{py:.1f},{pw:.1f},{ph:.1f}">'
            f'<rect x="{px:.1f}" y="{py:.1f}" width="{pw:.1f}" height="{ph:.1f}" rx="12" fill="{p["panel_bg"]}" stroke="{accent}" stroke-width="1.6" stroke-opacity="0.7"/>'
            f'<rect x="{px:.1f}" y="{py:.1f}" width="{pw:.1f}" height="34" rx="12" fill="{accent}"/>'
            f'<rect x="{px:.1f}" y="{py + 22:.1f}" width="{pw:.1f}" height="12" fill="{accent}"/>'
            f'<rect x="{px + 10:.1f}" y="{py + 7:.1f}" width="26" height="20" rx="5" fill="#FFFFFF" fill-opacity="0.22"/>'
            f'<text x="{px + 23:.1f}" y="{py + 21:.1f}" text-anchor="middle" font-size="11.2" font-weight="800" fill="#FFFFFF">{esc(step_tag)}</text>'
            f'<text id="{esc(pid)}-title" x="{px + 44:.1f}" y="{py + 22:.1f}" font-size="13.5" font-weight="700" fill="#FFFFFF">{esc(hdr_txt)}</text>'
            f'{inner_svg}'
            f'</g>'
        )
        trace_panels.append({
            "id": pid, "title": heading, "role": role, "modules": used_mods,
            "source_refs": norm_refs(panel.get("source_refs") or panel.get("source_ref")),
        })

    # Narrative chevrons between horizontal panels
    if layout.startswith("horizontal") and len(rects) > 1:
        for i in range(len(rects) - 1):
            ax = rects[i][0] + rects[i][2] + 3.0
            ay = rects[i][1] + rects[i][3] / 2.0
            parts.append(
                f'<polygon points="{ax:.1f},{ay - 9:.1f} {ax + 15:.1f},{ay:.1f} {ax:.1f},{ay + 9:.1f}" fill="{p["accents"][i % len(p["accents"])]}" fill-opacity="0.75"/>'
            )
    parts.append("</g>")

    # Multi-row wrapping legend synced to panel roles
    leg_y = top_y + body_h + 14.0
    max_x = canvas_w - pad_x
    rows: list[list[tuple[str, str, str, float]]] = [[]]
    cx = pad_x + 14.0
    for role, lbl, col in legend_entries:
        short_l = (wrap_lines(lbl, 240.0, 11.2, 1) or [""])[0]
        iw = 24.0 + text_width(short_l, 11.2) + 22.0
        if rows[-1] and cx + iw > max_x - 14.0:
            rows.append([])
            cx = pad_x + 14.0
        rows[-1].append((role, short_l, col, iw))
        cx += iw
    leg_h = 18.0 + len(rows) * 24.0 + 8.0
    parts.append('<g id="layer-legend">')
    parts.append(f'<rect x="{pad_x:.1f}" y="{leg_y:.1f}" width="{canvas_w - 2*pad_x:.1f}" height="{leg_h:.1f}" rx="8" fill="#F8FAFC" stroke="{p["border"]}" stroke-width="1.1"/>')
    for ri, row in enumerate(rows):
        ry = leg_y + 22.0 + ri * 24.0
        rx = pad_x + 14.0
        for role, short_l, col, iw in row:
            parts.append(
                f'<g data-legend-cat="{esc(role)}">'
                f'<rect x="{rx:.1f}" y="{ry - 9:.1f}" width="14" height="12" rx="3" fill="{col}"/>'
                f'<text x="{rx + 20:.1f}" y="{ry + 1.5:.1f}" font-size="11.2" fill="{p["ink"]}">{esc(short_l)}</text>'
                f'</g>'
            )
            rx += iw
    parts.append("</g>")

    # Optional bottom takeaway footer
    footer_note = str(spec.get("footer_note") or spec.get("caption") or "")
    bot_y = leg_y + leg_h + 10.0
    if footer_note:
        parts.append(f'<text x="{pad_x:.1f}" y="{bot_y + 10:.1f}" font-size="10.8" fill="{p["muted"]}">{esc((wrap_lines(footer_note, canvas_w - 2*pad_x, 10.8, 1) or [""])[0])}</text>')
        bot_y += 22.0
    canvas_h = max(580.0, bot_y + 12.0)
    parts.append("</svg>")
    svg_str = ("\n".join(parts) + "\n").replace("__H__", f"{canvas_h:.0f}")
    trace = {"layout": layout, "preset": preset_name, "panels": trace_panels, "uncertain_items": []}
    return svg_str, trace


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate or edit Publication Graphical Abstract SVG.")
    parser.add_argument("--mode", choices=["generate", "edit"], default="generate")
    parser.add_argument("--spec", "--ir", dest="spec", help="JSON spec path (generate mode)")
    parser.add_argument("--data-csv", help="Optional CSV file to bind into panel bar_chart")
    parser.add_argument("--in-svg", help="Existing SVG path (edit mode)")
    parser.add_argument("--patch", help="Optional JSON patch file (edit mode)")
    parser.add_argument("--replace-text", "--text-replace", dest="replace_text", action="append", default=[])
    parser.add_argument("--recolor", "--color-map", dest="recolor", action="append", default=[])
    parser.add_argument("--preset", default="", help="Journal_Modern | Nature_GA | Academic_CJK")
    parser.add_argument("--font-family", default=DEFAULT_FONT)
    parser.add_argument("--out-svg", required=True)
    parser.add_argument("--out-trace", help="Optional traceability_map.json path")
    parser.add_argument("--out-changes", help="Optional change_records.json path")
    args = parser.parse_args()

    out_svg = Path(args.out_svg)
    out_svg.parent.mkdir(parents=True, exist_ok=True)

    if args.mode == "edit":
        if not args.in_svg or not Path(args.in_svg).is_file():
            raise SystemExit("--in-svg is required in edit mode")
        patch = json.loads(Path(args.patch).read_text(encoding="utf-8-sig")) if args.patch and Path(args.patch).is_file() else {}
        report = edit_svg_dom(Path(args.in_svg), patch, out_svg, args.replace_text, args.recolor)
        if args.out_changes:
            cp = Path(args.out_changes)
            cp.parent.mkdir(parents=True, exist_ok=True)
            cp.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({"ok": True, "mode": "edit", "out_svg": str(out_svg), **report}, ensure_ascii=False, indent=2))
        return 0

    if not args.spec or not Path(args.spec).is_file():
        raise SystemExit("--spec is required in generate mode")
    spec = json.loads(Path(args.spec).read_text(encoding="utf-8-sig"))
    preset = args.preset or spec.get("preset") or ("Academic_CJK" if has_cjk(json.dumps(spec, ensure_ascii=False)) else "Journal_Modern")
    csv_bars = load_csv_bars(Path(args.data_csv)) if args.data_csv and Path(args.data_csv).is_file() else None
    svg_txt, trace = build_ga_svg(spec, preset, args.font_family, csv_bars)
    out_svg.write_text(svg_txt, encoding="utf-8")
    if args.out_trace:
        tp = Path(args.out_trace)
        tp.parent.mkdir(parents=True, exist_ok=True)
        tp.write_text(json.dumps(trace, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"ok": True, "mode": "generate", "layout": trace["layout"], "preset": preset, "out_svg": str(out_svg), "panels": len(trace["panels"])}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
