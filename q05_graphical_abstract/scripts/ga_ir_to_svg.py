#!/usr/bin/env python3
"""Single-page Graphical Abstract IR -> 6-layer editable SVG compiler (Q5).

Stdlib-only CLI tool for graphical-abstract-skill (Challenge 5).
Compiles a grounded 4-element Graphical Abstract IR JSON (Problem -> Method ->
Results -> Conclusion) into a publication-grade 6-layer SVG:
  - layer-background
  - layer-panels       (numbered 4-panel narrative frames + bold chevron connectors)
  - layer-diagrams     (entity_flow mini-diagrams with typed scientific shapes & arrows)
  - layer-charts       (true data-bound SVG bar charts with error bars, KPI cards, scale bars)
  - layer-annotations  (title, subtitle, panel headlines, concise bullet takeaways)
  - layer-legend       (synchronized colorblind-safe group/entity legend & provenance footer)

Supports deterministic layouts: horizontal_4panel, grid_2x2, hero_top_bottom,
journal aspect-ratio presets (Elsevier, Cell, Nature, ACS_TOC, Academic_CJK),
and live --data-csv refresh for data-bound bar charts.
"""

from __future__ import annotations

import argparse
import csv
import html
import json
import sys
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
SKILL_ROOT = SCRIPT_DIR.parent
DEFAULT_PRESETS_PATH = SKILL_ROOT / "references" / "ga_layout_presets.json"
DEFAULT_FONT_STACK = "Arial, Helvetica, Liberation Sans, DejaVu Sans, Noto Sans CJK SC, Microsoft YaHei, sans-serif"


def esc(val: Any) -> str:
    return html.escape(str(val if val is not None else ""), quote=True)


def text_visual_width(text: str, font_size: float) -> float:
    w = 0.0
    for ch in text:
        code = ord(ch)
        if 0x2E80 <= code <= 0x9FFF or 0xF900 <= code <= 0xFAFF or 0xFF00 <= code <= 0xFFEF:
            w += font_size * 1.02
        elif ch.isupper():
            w += font_size * 0.64
        elif ch in " ilI1.,:;!|":
            w += font_size * 0.34
        else:
            w += font_size * 0.54
    return w


def wrap_text(text: str, max_width: float, font_size: float, max_lines: int = 2) -> list[str]:
    text = (text or "").strip()
    if not text:
        return []
    if text_visual_width(text, font_size) <= max_width:
        return [text]
    words = text.split(" ")
    if len(words) == 1:
        lines: list[str] = []
        cur = ""
        for ch in text:
            if cur and text_visual_width(cur + ch, font_size) > max_width:
                lines.append(cur)
                cur = ch
                if len(lines) >= max_lines - 1:
                    break
            else:
                cur += ch
        rem_idx = sum(len(l) for l in lines)
        tail = text[rem_idx:]
        if tail:
            if len(lines) >= max_lines - 1 and text_visual_width(tail, font_size) > max_width:
                tr = ""
                for ch in tail:
                    if text_visual_width(tr + ch + "…", font_size) > max_width:
                        break
                    tr += ch
                lines.append(tr + "…")
            else:
                lines.append(tail)
        return lines[:max_lines]

    lines = []
    cur = ""
    for w in words:
        cand = f"{cur} {w}".strip()
        if cur and text_visual_width(cand, font_size) > max_width:
            lines.append(cur)
            cur = w
            if len(lines) >= max_lines - 1:
                break
        else:
            cur = cand
    if cur:
        if len(lines) == max_lines - 1:
            used = sum(len(l.split(" ")) for l in lines)
            tail = " ".join(words[used:])
            while tail and text_visual_width(tail + "…", font_size) > max_width and len(tail) > 3:
                tail = tail[:-1]
            lines.append(tail if text_visual_width(tail, font_size) <= max_width else tail.rstrip() + "…")
        else:
            lines.append(cur)
    return lines[:max_lines]


def normalize_refs(raw: Any) -> list[str]:
    if not raw:
        return []
    if isinstance(raw, str):
        return [s.strip() for s in raw.split(";") if s.strip()]
    if isinstance(raw, list):
        return [str(x).strip() for x in raw if str(x).strip()]
    return [str(raw)]


def load_csv_refresh(csv_path: Path, ir: dict[str, Any]) -> list[str]:
    notes: list[str] = []
    delim = "\t" if csv_path.suffix.lower() == ".tsv" else ","
    with csv_path.open("r", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f, delimiter=delim))
    if not rows:
        return notes
    by_key: dict[str, dict[str, str]] = {}
    for row in rows:
        for kcol in ("id", "group", "label", "condition", "name", "series"):
            v = (row.get(kcol) or "").strip()
            if v:
                by_key[v.lower()] = row
    updated = 0
    for panel in ir.get("panels", []):
        bc = panel.get("bar_chart")
        if not isinstance(bc, dict):
            continue
        for item in bc.get("series", []):
            keys = [str(item.get("id", "")).lower(), str(item.get("label", "")).lower(), str(item.get("group", "")).lower()]
            match = next((by_key[k] for k in keys if k in by_key), None)
            if not match:
                continue
            for vcol in ("value", "mean", "score", "closure", "rate", "result"):
                if vcol in match and str(match[vcol]).strip():
                    try:
                        item["value"] = float(str(match[vcol]).strip())
                        updated += 1
                        break
                    except ValueError:
                        pass
            for ecol in ("err", "sd", "sem", "std", "error"):
                if ecol in match and str(match[ecol]).strip():
                    try:
                        item["err"] = float(str(match[ecol]).strip())
                        break
                    except ValueError:
                        pass
            item["source_ref"] = f"{csv_path.name}:{item.get('label')}"
    if updated:
        notes.append(f"Refreshed {updated} bar chart series values from {csv_path.name}.")
    return notes


def build_defs(font_family: str) -> str:
    return f"""  <defs>
    <style type="text/css">
      text {{ font-family: {esc(font_family)}; }}
    </style>
    <filter id="card-shadow" x="-6%" y="-6%" width="114%" height="118%">
      <feDropShadow dx="0" dy="1.5" stdDeviation="2.0" flood-color="#0F172A" flood-opacity="0.08"/>
    </filter>
    <marker id="ga-arrow" viewBox="0 0 12 10" refX="10" refY="5" markerWidth="8" markerHeight="7" orient="auto">
      <path d="M 0.5 1 L 11 5 L 0.5 9 L 2.8 5 Z" fill="#334155"/>
    </marker>
    <marker id="ga-tbar" viewBox="0 0 12 14" refX="7" refY="7" markerWidth="8.5" markerHeight="9.5" orient="auto">
      <line x1="7" y1="1.5" x2="7" y2="12.5" stroke="#C62828" stroke-width="2.5" stroke-linecap="round"/>
    </marker>
    <marker id="ga-dot" viewBox="0 0 10 10" refX="5" refY="5" markerWidth="6" markerHeight="6" orient="auto">
      <circle cx="5" cy="5" r="3.2" fill="#6A3D9A" stroke="#FFFFFF" stroke-width="0.9"/>
    </marker>
    <marker id="ga-uncertain" viewBox="0 0 12 10" refX="10" refY="5" markerWidth="8" markerHeight="7" orient="auto">
      <path d="M 1 1.5 L 10.5 5 L 1 8.5" fill="none" stroke="#64748B" stroke-width="1.8" stroke-linecap="round"/>
    </marker>
  </defs>"""


def compute_panel_rects(layout: str, canvas_w: float, canvas_h: float, top_y: float, bottom_y: float, n_panels: int) -> list[dict[str, float]]:
    margin_x = 28.0
    usable_w = canvas_w - 2 * margin_x
    usable_h = bottom_y - top_y

    if layout == "grid_2x2" and n_panels == 4:
        gap_x = 30.0
        gap_y = 26.0
        pw = (usable_w - gap_x) / 2.0
        ph = (usable_h - gap_y) / 2.0
        return [
            {"x": round(margin_x, 1), "y": round(top_y, 1), "w": round(pw, 1), "h": round(ph, 1)},
            {"x": round(margin_x + pw + gap_x, 1), "y": round(top_y, 1), "w": round(pw, 1), "h": round(ph, 1)},
            {"x": round(margin_x, 1), "y": round(top_y + ph + gap_y, 1), "w": round(pw, 1), "h": round(ph, 1)},
            {"x": round(margin_x + pw + gap_x, 1), "y": round(top_y + ph + gap_y, 1), "w": round(pw, 1), "h": round(ph, 1)},
        ]

    if layout == "hero_top_bottom" and n_panels == 4:
        # Top row: Problem (35%) + Method Hero (65%); Bottom row: Results (55%) + Conclusion (45%)
        gap_x = 28.0
        gap_y = 24.0
        ph1 = usable_h * 0.50 - gap_y / 2.0
        ph2 = usable_h * 0.50 - gap_y / 2.0
        w_p1 = (usable_w - gap_x) * 0.38
        w_p2 = (usable_w - gap_x) * 0.62
        w_p3 = (usable_w - gap_x) * 0.56
        w_p4 = (usable_w - gap_x) * 0.44
        return [
            {"x": round(margin_x, 1), "y": round(top_y, 1), "w": round(w_p1, 1), "h": round(ph1, 1)},
            {"x": round(margin_x + w_p1 + gap_x, 1), "y": round(top_y, 1), "w": round(w_p2, 1), "h": round(ph1, 1)},
            {"x": round(margin_x, 1), "y": round(top_y + ph1 + gap_y, 1), "w": round(w_p3, 1), "h": round(ph2, 1)},
            {"x": round(margin_x + w_p3 + gap_x, 1), "y": round(top_y + ph1 + gap_y, 1), "w": round(w_p4, 1), "h": round(ph2, 1)},
        ]

    # Default: horizontal_4panel (left -> right sequential narrative)
    gap_x = 24.0
    pw = (usable_w - gap_x * max(0, n_panels - 1)) / max(1, n_panels)
    return [
        {"x": round(margin_x + i * (pw + gap_x), 1), "y": round(top_y, 1), "w": round(pw, 1), "h": round(usable_h, 1)}
        for i in range(n_panels)
    ]


def render_entity_shape(
    etype: str, x: float, y: float, w: float, h: float, fill: str, stroke: str, node_id: str
) -> str:
    cx, cy = x + w / 2.0, y + h / 2.0
    if etype == "molecule":
        dx = 12.0
        pts = f"{x+dx:.1f},{y:.1f} {x+w-dx:.1f},{y:.1f} {x+w:.1f},{cy:.1f} {x+w-dx:.1f},{y+h:.1f} {x+dx:.1f},{y+h:.1f} {x:.1f},{cy:.1f}"
        return f'      <polygon id="ef-{esc(node_id)}-shape" points="{pts}" fill="{esc(fill)}" stroke="{esc(stroke)}" stroke-width="1.6"/>'
    if etype == "cell":
        return f'      <ellipse id="ef-{esc(node_id)}-shape" cx="{cx:.1f}" cy="{cy:.1f}" rx="{w/2:.1f}" ry="{h/2:.1f}" fill="{esc(fill)}" stroke="{esc(stroke)}" stroke-width="1.6"/>'
    if etype == "material":
        ch = 8.0
        pts = f"{x+ch:.1f},{y:.1f} {x+w-ch:.1f},{y:.1f} {x+w:.1f},{y+ch:.1f} {x+w:.1f},{y+h-ch:.1f} {x+w-ch:.1f},{y+h:.1f} {x+ch:.1f},{y+h:.1f} {x:.1f},{y+h-ch:.1f} {x:.1f},{y+ch:.1f}"
        return f'      <polygon id="ef-{esc(node_id)}-shape" points="{pts}" fill="{esc(fill)}" stroke="{esc(stroke)}" stroke-width="1.6"/>'
    if etype == "outcome":
        return f'      <rect id="ef-{esc(node_id)}-shape" x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{h/2:.1f}" fill="{esc(fill)}" stroke="{esc(stroke)}" stroke-width="1.7"/>'
    if etype == "device":
        return f'      <rect id="ef-{esc(node_id)}-shape" x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="3" fill="{esc(fill)}" stroke="{esc(stroke)}" stroke-width="1.6"/>'
    return f'      <rect id="ef-{esc(node_id)}-shape" x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="9" fill="{esc(fill)}" stroke="{esc(stroke)}" stroke-width="1.6"/>'


def compile_ga(ir: dict[str, Any], cfg: dict[str, Any], font_family: str) -> tuple[str, dict[str, Any]]:
    preset_name = str(ir.get("preset", "Nature"))
    presets = cfg.get("journal_presets", {})
    preset = presets.get(preset_name) or presets.get("Nature") or {}

    roles_cfg = cfg.get("narrative_roles", {})
    ent_styles = cfg.get("entity_styles", {})
    palette_series = (cfg.get("colorblind_safe_palette") or {}).get("series", [])

    canvas_w = float(ir.get("canvas_width_px") or preset.get("canvas_width_px", 1280))
    canvas_h = float(ir.get("canvas_height_px") or preset.get("canvas_height_px", 680))
    layout = str(ir.get("layout") or preset.get("recommended_layout", "horizontal_4panel"))

    title_size = float(preset.get("title_size", 17.5))
    panel_hdr_size = float(preset.get("panel_header_size", 12.5))
    body_size = float(preset.get("body_size", 10.2))
    caption_size = float(preset.get("caption_size", 8.8))

    panels: list[dict[str, Any]] = list(ir.get("panels", []))
    header_h = 68.0
    legend_h = 62.0
    top_y = header_h + 6.0
    bottom_y = canvas_h - legend_h - 14.0

    panel_rects = compute_panel_rects(layout, canvas_w, canvas_h, top_y, bottom_y, len(panels))

    panels_svg: list[str] = []
    diagrams_svg: list[str] = []
    charts_svg: list[str] = []
    annots_svg: list[str] = []

    used_entities: list[str] = []
    used_groups: list[tuple[str, str]] = []  # (group_name, hex)
    group_color_map: dict[str, str] = {}
    trace_panels: list[dict[str, Any]] = []
    trace_entities: list[dict[str, Any]] = []
    trace_metrics: list[dict[str, Any]] = []

    def get_group_color(gname: str) -> str:
        if gname in group_color_map:
            return group_color_map[gname]
        idx = len(group_color_map) % max(1, len(palette_series))
        hx = palette_series[idx]["fill"] if palette_series else "#0072B2"
        group_color_map[gname] = hx
        used_groups.append((gname, hx))
        return hx

    # Render each panel
    for p_idx, (panel, rect) in enumerate(zip(panels, panel_rects)):
        pid = str(panel.get("id", f"panel_{p_idx + 1}"))
        role = str(panel.get("role", "problem")).lower()
        rcfg = roles_cfg.get(role, roles_cfg.get("problem", {}))
        ptitle = str(panel.get("title") or f"{rcfg.get('step_num', f'0{p_idx+1}')}  {rcfg.get('default_title_en', role.title())}")
        headline = str(panel.get("headline", ""))
        psrc = ";".join(normalize_refs(panel.get("source_ref") or panel.get("source_refs")))

        px, py, pw, ph = rect["x"], rect["y"], rect["w"], rect["h"]
        hdr_h = 32.0
        hdr_fill = rcfg.get("header_fill", "#1E3A5F")
        p_fill = rcfg.get("panel_fill", "#F8FAFC")
        p_stroke = rcfg.get("border_stroke", "#CBD5E1")
        accent = rcfg.get("accent", "#0072B2")

        # Panel frame
        panels_svg.append(
            f'    <g id="{esc(pid)}" data-panel-id="{esc(pid)}" data-narrative-role="{esc(role)}" '
            f'data-bbox="{px},{py},{pw},{ph}" data-source-ref="{esc(psrc)}" filter="url(#card-shadow)">'
        )
        panels_svg.append(
            f'      <rect id="{esc(pid)}-bg" x="{px}" y="{py}" width="{pw}" height="{ph}" rx="12" '
            f'fill="{esc(p_fill)}" stroke="{esc(p_stroke)}" stroke-width="1.6"/>'
        )
        # Colored header bar (rounded top)
        panels_svg.append(
            f'      <path d="M {px + 12:.1f} {py:.1f} L {px + pw - 12:.1f} {py:.1f} '
            f'Q {px + pw:.1f} {py:.1f} {px + pw:.1f} {py + 12:.1f} L {px + pw:.1f} {py + hdr_h:.1f} '
            f'L {px:.1f} {py + hdr_h:.1f} L {px:.1f} {py + 12:.1f} Q {px:.1f} {py:.1f} {px + 12:.1f} {py:.1f} Z" '
            f'fill="{esc(hdr_fill)}"/>'
        )
        panels_svg.append(
            f'      <text id="{esc(pid)}-title" x="{px + 14:.1f}" y="{py + 21.5:.1f}" '
            f'font-size="{panel_hdr_size:.1f}" font-weight="700" fill="#FFFFFF">{esc(ptitle)}</text>'
        )
        panels_svg.append("    </g>")

        # Inner layout cursor
        cur_y = py + hdr_h + 14.0
        inner_x = px + 14.0
        inner_w = pw - 28.0

        # Panel headline
        if headline:
            hl_lines = wrap_text(headline, inner_w, body_size + 0.4, max_lines=2)
            for li, hl in enumerate(hl_lines):
                tid_attr = f' id="{esc(pid)}-headline"' if li == 0 else ""
                annots_svg.append(
                    f'    <text{tid_attr} x="{inner_x:.1f}" y="{cur_y + li * 14.5 + 8:.1f}" '
                    f'font-size="{body_size + 0.4:.1f}" font-weight="700" fill="{esc(hdr_fill)}">{esc(hl)}</text>'
                )
            cur_y += len(hl_lines) * 14.5 + 10.0

        # Reserve bottom space for bullets + optional scale bar
        bullets = panel.get("bullets") or []
        scale_bar = panel.get("scale_bar")
        bullets_h = len(bullets) * 19.0 + (8.0 if bullets else 0.0)
        scale_h = 22.0 if scale_bar else 0.0
        content_bottom = py + ph - 12.0 - bullets_h - scale_h
        avail_h = max(90.0, content_bottom - cur_y)

        # 1) Entity Flow mini-diagram
        ef = panel.get("entity_flow")
        if isinstance(ef, dict) and ef.get("nodes"):
            ef_nodes = ef["nodes"]
            ef_edges = ef.get("edges") or []
            n_cnt = len(ef_nodes)
            horizontal_ef = (pw >= 420.0 and n_cnt <= 4)
            ef_pos: dict[str, dict[str, float]] = {}

            if horizontal_ef:
                gap = 46.0
                nw = min(155.0, (inner_w - gap * (n_cnt - 1)) / n_cnt)
                nh = min(64.0, avail_h * 0.60)
                ny = cur_y + (avail_h - nh) / 2.0 + 6.0
                for ni, en in enumerate(ef_nodes):
                    nx = inner_x + ni * (nw + gap)
                    ef_pos[str(en["id"])] = {"x": nx, "y": ny, "w": nw, "h": nh, "cx": nx + nw / 2.0, "cy": ny + nh / 2.0}
            else:
                gap = 28.0
                nh = min(56.0, max(42.0, (avail_h - gap * max(0, n_cnt - 1)) / max(1, n_cnt)))
                nw = min(inner_w - 16.0, 220.0)
                nx = px + (pw - nw) / 2.0
                total_ef_h = n_cnt * nh + max(0, n_cnt - 1) * gap
                start_y = cur_y + max(2.0, (avail_h - total_ef_h) / 2.0)
                for ni, en in enumerate(ef_nodes):
                    ny = start_y + ni * (nh + gap)
                    ef_pos[str(en["id"])] = {"x": nx, "y": ny, "w": nw, "h": nh, "cx": nx + nw / 2.0, "cy": ny + nh / 2.0}

            diagrams_svg.append(f'    <g id="{esc(pid)}-entity-flow" data-panel="{esc(pid)}">')
            edge_label_elems: list[str] = []
            # Edges first
            for ei, ee in enumerate(ef_edges):
                sid, tid = str(ee.get("source", "")), str(ee.get("target", ""))
                if sid not in ef_pos or tid not in ef_pos:
                    continue
                sp, tp = ef_pos[sid], ef_pos[tid]
                kind = str(ee.get("kind", "activation"))
                verif = str(ee.get("verification", "uncertain" if kind == "uncertain" else "verified"))
                esrc = ";".join(normalize_refs(ee.get("source_ref")))
                if horizontal_ef:
                    x1, y1 = sp["x"] + sp["w"], sp["cy"]
                    x2, y2 = tp["x"] - 4.0, tp["cy"]
                    lx, ly = (x1 + x2) / 2.0, min(sp["y"], tp["y"]) - 8.0
                else:
                    x1, y1 = sp["cx"], sp["y"] + sp["h"]
                    x2, y2 = tp["cx"], tp["y"] - 4.0
                    lx, ly = x1 + 8.0, (y1 + y2) / 2.0 + 3.0

                stroke = "#C62828" if kind == "inhibition" else ("#6A3D9A" if kind == "binding" else ("#64748B" if verif == "uncertain" else "#334155"))
                dash_attr = ' stroke-dasharray="3,3"' if verif == "uncertain" else ""
                diagrams_svg.append(
                    f'      <line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" '
                    f'stroke="{stroke}" stroke-width="1.9"{dash_attr} data-source-ref="{esc(esrc)}"/>'
                )
                # Explicit vector endpoint glyph (universal across all SVG renderers)
                if kind == "inhibition":
                    if horizontal_ef:
                        diagrams_svg.append(f'      <line x1="{x2:.1f}" y1="{y2 - 5.5:.1f}" x2="{x2:.1f}" y2="{y2 + 5.5:.1f}" stroke="{stroke}" stroke-width="2.6" stroke-linecap="round"/>')
                    else:
                        diagrams_svg.append(f'      <line x1="{x2 - 5.5:.1f}" y1="{y2:.1f}" x2="{x2 + 5.5:.1f}" y2="{y2:.1f}" stroke="{stroke}" stroke-width="2.6" stroke-linecap="round"/>')
                elif kind == "binding":
                    diagrams_svg.append(f'      <circle cx="{x1:.1f}" cy="{y1:.1f}" r="3.4" fill="{stroke}" stroke="#FFFFFF" stroke-width="0.9"/>')
                    diagrams_svg.append(f'      <circle cx="{x2:.1f}" cy="{y2:.1f}" r="3.4" fill="{stroke}" stroke="#FFFFFF" stroke-width="0.9"/>')
                else:
                    if horizontal_ef:
                        pts = f"{x2 + 2.0:.1f},{y2:.1f} {x2 - 7.0:.1f},{y2 - 4.2:.1f} {x2 - 5.0:.1f},{y2:.1f} {x2 - 7.0:.1f},{y2 + 4.2:.1f}"
                    else:
                        pts = f"{x2:.1f},{y2 + 2.0:.1f} {x2 - 4.2:.1f},{y2 - 7.0:.1f} {x2:.1f},{y2 - 5.0:.1f} {x2 + 4.2:.1f},{y2 - 7.0:.1f}"
                    diagrams_svg.append(f'      <polygon points="{pts}" fill="{stroke}"/>')
                if ee.get("label"):
                    el_txt = str(ee["label"])
                    ew = text_visual_width(el_txt, caption_size) + 8.0
                    eh = caption_size + 4.5
                    if horizontal_ef:
                        rx, tx, anc = lx - ew / 2.0, lx, "middle"
                        ry, ty_lbl = ly - eh / 2.0, ly + caption_size * 0.34
                    else:
                        rx, tx, anc = lx - 2.0, lx + 2.0, "start"
                        ry, ty_lbl = ly - eh / 2.0 - 2.0, ly + 1.2
                    edge_label_elems.append(
                        f'      <rect x="{rx:.1f}" y="{ry:.1f}" width="{ew:.1f}" height="{eh:.1f}" rx="3" '
                        f'fill="#FFFFFF" fill-opacity="0.94" stroke="#E2E8F0" stroke-width="0.6"/>'
                    )
                    edge_label_elems.append(
                        f'      <text x="{tx:.1f}" y="{ty_lbl:.1f}" text-anchor="{anc}" font-size="{caption_size:.1f}" '
                        f'font-weight="600" fill="#1E293B">{esc(el_txt)}</text>'
                    )

            # Nodes
            for en in ef_nodes:
                nid = str(en["id"])
                pos = ef_pos[nid]
                etype = str(en.get("entity_type", "material"))
                if etype not in used_entities:
                    used_entities.append(etype)
                est = ent_styles.get(etype, ent_styles.get("material", {}))
                nsrc = ";".join(normalize_refs(en.get("source_ref")))
                diagrams_svg.append(
                    f'      <g id="ef-{esc(nid)}" data-entity-id="{esc(nid)}" data-entity-type="{esc(etype)}" '
                    f'data-source-ref="{esc(nsrc)}">'
                )
                diagrams_svg.append(
                    render_entity_shape(etype, pos["x"], pos["y"], pos["w"], pos["h"], est.get("fill", "#E8F1FA"), est.get("stroke", "#0072B2"), nid)
                )
                lbl = str(en.get("label", nid))
                sub = str(en.get("sub", ""))
                ty = pos["cy"] - 3.5 if sub else pos["cy"] + 3.5
                diagrams_svg.append(
                    f'        <text id="ef-{esc(nid)}-label" x="{pos["cx"]:.1f}" y="{ty:.1f}" text-anchor="middle" '
                    f'font-size="{body_size:.1f}" font-weight="700" fill="#0F172A">{esc(lbl)}</text>'
                )
                if sub:
                    diagrams_svg.append(
                        f'        <text id="ef-{esc(nid)}-sub" x="{pos["cx"]:.1f}" y="{ty + 13.5:.1f}" text-anchor="middle" '
                        f'font-size="{caption_size:.1f}" fill="#475569">{esc(sub)}</text>'
                    )
                diagrams_svg.append("      </g>")
                trace_entities.append({"panel": pid, "id": nid, "label": lbl, "entity_type": etype, "source_refs": normalize_refs(en.get("source_ref"))})
            diagrams_svg.extend(edge_label_elems)
            diagrams_svg.append("    </g>")
            cur_y += avail_h

        # 2) Data-bound SVG micro-bar chart
        bc = panel.get("bar_chart")
        kpi_cards = panel.get("kpi_cards") or []
        kpi_h_needed = 68.0 if kpi_cards else 0.0
        if isinstance(bc, dict) and bc.get("series"):
            series = bc["series"]
            chart_h = max(118.0, avail_h - kpi_h_needed - 8.0)
            cx0 = inner_x
            cy0 = cur_y
            cw = inner_w
            unit = str(bc.get("unit", ""))
            max_v = float(bc.get("max_value") or max((float(s.get("value", 0)) + float(s.get("err", 0)) for s in series), default=100.0) * 1.18)
            max_v = max(max_v, 1e-6)

            charts_svg.append(f'    <g id="{esc(pid)}-bar-chart" data-chart-type="bar" data-panel="{esc(pid)}">')
            charts_svg.append(
                f'      <rect x="{cx0:.1f}" y="{cy0:.1f}" width="{cw:.1f}" height="{chart_h:.1f}" rx="8" '
                f'fill="#FFFFFF" stroke="#E2E8F0" stroke-width="1.1"/>'
            )
            ctitle = str(bc.get("title", "Quantitative Results"))
            charts_svg.append(
                f'      <text id="{esc(pid)}-chart-title" x="{cx0 + 10:.1f}" y="{cy0 + 18:.1f}" '
                f'font-size="{body_size - 0.3:.1f}" font-weight="700" fill="#1E293B">{esc(ctitle)}</text>'
            )
            # Horizontal bars for crisp label readability + subtle gridlines & x-axis ticks
            label_col_w = min(84.0, cw * 0.34)
            bar_area_x = cx0 + label_col_w + 6.0
            bar_area_w = cw - label_col_w - 64.0
            top_bar_y = cy0 + 30.0
            inner_chart_h = chart_h - 56.0
            row_h = min(54.0, max(24.0, inner_chart_h / max(1, len(series))))
            bar_h = min(24.0, max(13.0, row_h * 0.56))
            # Center bars vertically inside chart area when tall
            used_bars_h = len(series) * row_h
            top_bar_y = cy0 + 28.0 + max(0.0, (inner_chart_h - used_bars_h) * 0.35)

            # Vertical baseline axis + subtle 0 / 50% / 100% gridlines
            axis_bot = top_bar_y + used_bars_h + 6.0
            for frac in (0.0, 0.5, 1.0):
                gx = bar_area_x + frac * bar_area_w
                gstroke = "#475569" if frac == 0.0 else "#E2E8F0"
                gdash = "" if frac == 0.0 else ' stroke-dasharray="3,3"'
                charts_svg.append(
                    f'      <line x1="{gx:.1f}" y1="{top_bar_y - 4:.1f}" x2="{gx:.1f}" y2="{axis_bot:.1f}" '
                    f'stroke="{gstroke}" stroke-width="1.1"{gdash}/>'
                )
                tick_val = round(max_v * frac)
                charts_svg.append(
                    f'      <text x="{gx:.1f}" y="{axis_bot + 12:.1f}" text-anchor="middle" '
                    f'font-size="{caption_size - 0.6:.1f}" fill="#64748B">{tick_val}{esc(unit)}</text>'
                )
            charts_svg.append(
                f'      <line x1="{bar_area_x:.1f}" y1="{axis_bot:.1f}" x2="{bar_area_x + bar_area_w:.1f}" y2="{axis_bot:.1f}" '
                f'stroke="#94A3B8" stroke-width="1.0"/>'
            )
            for si, item in enumerate(series):
                sid = str(item.get("id", f"s{si}"))
                lbl = str(item.get("label", sid))
                val = float(item.get("value", 0.0))
                err = float(item.get("err", 0.0))
                sig = str(item.get("sig", ""))
                grp = str(item.get("group", lbl))
                bcolor = get_group_color(grp)
                ssrc = ";".join(normalize_refs(item.get("source_ref")))
                by = top_bar_y + si * row_h + (row_h - bar_h) / 2.0
                bw = max(2.0, (val / max_v) * bar_area_w)

                charts_svg.append(
                    f'      <g id="bar-{esc(sid)}" data-bar-id="{esc(sid)}" data-group="{esc(grp)}" '
                    f'data-value="{val}" data-unit="{esc(unit)}" data-source-ref="{esc(ssrc)}">'
                )
                charts_svg.append(
                    f'        <text x="{bar_area_x - 6:.1f}" y="{by + bar_h/2 + 3.2:.1f}" text-anchor="end" '
                    f'font-size="{caption_size:.1f}" font-weight="600" fill="#334155">{esc(lbl)}</text>'
                )
                charts_svg.append(
                    f'        <rect x="{bar_area_x:.1f}" y="{by:.1f}" width="{bw:.1f}" height="{bar_h:.1f}" rx="3" '
                    f'fill="{esc(bcolor)}" stroke="#1E293B" stroke-width="0.6"/>'
                )
                val_x = bar_area_x + bw + 5.0
                if err > 0:
                    err_px = (err / max_v) * bar_area_w
                    ex1 = max(bar_area_x, bar_area_x + bw - err_px)
                    ex2 = min(bar_area_x + bar_area_w + 8.0, bar_area_x + bw + err_px)
                    emy = by + bar_h / 2.0
                    charts_svg.append(
                        f'        <line x1="{ex1:.1f}" y1="{emy:.1f}" x2="{ex2:.1f}" y2="{emy:.1f}" stroke="#0F172A" stroke-width="1.1"/>'
                    )
                    charts_svg.append(
                        f'        <line x1="{ex2:.1f}" y1="{emy - 3.5:.1f}" x2="{ex2:.1f}" y2="{emy + 3.5:.1f}" stroke="#0F172A" stroke-width="1.1"/>'
                    )
                    val_x = ex2 + 5.0
                vstr = f"{val:g}{unit}{(' ' + sig) if sig else ''}"
                charts_svg.append(
                    f'        <text id="bar-{esc(sid)}-val" x="{val_x:.1f}" y="{by + bar_h/2 + 3.2:.1f}" '
                    f'font-size="{caption_size:.1f}" font-weight="700" fill="#0F172A">{esc(vstr)}</text>'
                )
                charts_svg.append("      </g>")
                trace_metrics.append({"panel": pid, "kind": "bar_series", "id": sid, "label": lbl, "value": val, "unit": unit, "source_refs": normalize_refs(item.get("source_ref"))})

            charts_svg.append("    </g>")
            cur_y = cy0 + chart_h + 10.0

        # 3) KPI callout cards
        if kpi_cards:
            k_cnt = len(kpi_cards)
            kgap = 10.0
            kw = (inner_w - kgap * (k_cnt - 1)) / max(1, k_cnt)
            kh = 60.0
            ky = cur_y + 2.0
            for ki, kc in enumerate(kpi_cards):
                kid = str(kc.get("id", f"kpi_{pid}_{ki}"))
                kx = inner_x + ki * (kw + kgap)
                ksrc = ";".join(normalize_refs(kc.get("source_ref")))
                charts_svg.append(
                    f'    <g id="kpi-{esc(kid)}" data-kpi-id="{esc(kid)}" data-source-ref="{esc(ksrc)}">'
                )
                charts_svg.append(
                    f'      <rect x="{kx:.1f}" y="{ky:.1f}" width="{kw:.1f}" height="{kh:.1f}" rx="8" '
                    f'fill="#FFFFFF" stroke="{esc(accent)}" stroke-width="1.5"/>'
                )
                charts_svg.append(
                    f'      <rect x="{kx:.1f}" y="{ky:.1f}" width="4.5" height="{kh:.1f}" rx="2" fill="{esc(accent)}"/>'
                )
                charts_svg.append(
                    f'      <text id="kpi-{esc(kid)}-label" x="{kx + 12:.1f}" y="{ky + 16:.1f}" '
                    f'font-size="{caption_size:.1f}" font-weight="600" fill="#475569">{esc(kc.get("label", ""))}</text>'
                )
                charts_svg.append(
                    f'      <text id="kpi-{esc(kid)}-value" x="{kx + 12:.1f}" y="{ky + 38:.1f}" '
                    f'font-size="{panel_hdr_size + 3.0:.1f}" font-weight="800" fill="{esc(hdr_fill)}">{esc(kc.get("value", ""))}</text>'
                )
                if kc.get("note"):
                    charts_svg.append(
                        f'      <text id="kpi-{esc(kid)}-note" x="{kx + 12:.1f}" y="{ky + 52:.1f}" '
                        f'font-size="{caption_size - 0.3:.1f}" fill="#64748B">{esc(kc.get("note", ""))}</text>'
                    )
                charts_svg.append("    </g>")
                trace_metrics.append({"panel": pid, "kind": "kpi_card", "id": kid, "label": kc.get("label"), "value": kc.get("value"), "source_refs": normalize_refs(kc.get("source_ref"))})
            cur_y = ky + kh + 10.0

        # 4) Optional Scale Bar
        if isinstance(scale_bar, dict) and scale_bar.get("label"):
            sby = py + ph - 12.0 - bullets_h - 14.0
            sbx = px + pw - 96.0
            charts_svg.append(
                f'    <g id="{esc(pid)}-scalebar" data-scale-bar="true" data-source-ref="{esc(scale_bar.get("source_ref", ""))}">'
            )
            charts_svg.append(
                f'      <line x1="{sbx:.1f}" y1="{sby:.1f}" x2="{sbx + 48:.1f}" y2="{sby:.1f}" stroke="#0F172A" stroke-width="2.4"/>'
            )
            charts_svg.append(
                f'      <line x1="{sbx:.1f}" y1="{sby - 3:.1f}" x2="{sbx:.1f}" y2="{sby + 3:.1f}" stroke="#0F172A" stroke-width="1.5"/>'
            )
            charts_svg.append(
                f'      <line x1="{sbx + 48:.1f}" y1="{sby - 3:.1f}" x2="{sbx + 48:.1f}" y2="{sby + 3:.1f}" stroke="#0F172A" stroke-width="1.5"/>'
            )
            charts_svg.append(
                f'      <text x="{sbx + 24:.1f}" y="{sby - 5:.1f}" text-anchor="middle" font-size="{caption_size - 0.3:.1f}" '
                f'font-weight="600" fill="#0F172A">{esc(scale_bar["label"])}</text>'
            )
            charts_svg.append("    </g>")

        # 5) Concise takeaway bullets (styled as crisp takeaway cards when panel has no diagram/chart!)
        if bullets:
            is_takeaway_only = (not ef) and (not bc)
            if is_takeaway_only:
                card_y = cur_y + 6.0
                card_gap = 8.0
                avail_b = max(48.0, (py + ph - 14.0) - card_y)
                card_h = min(54.0, max(26.0, (avail_b - card_gap * max(0, len(bullets) - 1)) / max(1, len(bullets))))
                for bi, btxt in enumerate(bullets):
                    cy_card = card_y + bi * (card_h + card_gap)
                    blines = wrap_text(str(btxt), inner_w - 34.0, body_size - 0.2, max_lines=2)
                    annots_svg.append(
                        f'    <rect x="{inner_x:.1f}" y="{cy_card:.1f}" width="{inner_w:.1f}" height="{card_h:.1f}" rx="8" '
                        f'fill="#FFFFFF" stroke="{esc(p_stroke)}" stroke-width="1.1"/>'
                    )
                    annots_svg.append(
                        f'    <circle cx="{inner_x + 15:.1f}" cy="{cy_card + card_h/2:.1f}" r="8.5" fill="{esc(accent)}"/>'
                    )
                    annots_svg.append(
                        f'    <text x="{inner_x + 15:.1f}" y="{cy_card + card_h/2 + 3.2:.1f}" text-anchor="middle" '
                        f'font-size="8.6" font-weight="700" fill="#FFFFFF">{bi + 1}</text>'
                    )
                    t_start = cy_card + card_h / 2.0 - (len(blines) - 1) * 6.5 + 3.4
                    for li, bl in enumerate(blines):
                        tid_attr = f' id="{esc(pid)}-bullet-{bi}"' if li == 0 else ""
                        annots_svg.append(
                            f'    <text{tid_attr} x="{inner_x + 30:.1f}" y="{t_start + li * 13.0:.1f}" '
                            f'font-size="{body_size - 0.2:.1f}" font-weight="600" fill="#1E293B">{esc(bl)}</text>'
                        )
            else:
                by_start = py + ph - 10.0 - len(bullets) * 18.5
                for bi, btxt in enumerate(bullets):
                    by = by_start + bi * 18.5 + 10.0
                    blines = wrap_text(str(btxt), inner_w - 14.0, body_size - 0.6, max_lines=1)
                    annots_svg.append(
                        f'    <circle cx="{inner_x + 4:.1f}" cy="{by - 3.2:.1f}" r="2.6" fill="{esc(accent)}"/>'
                    )
                    annots_svg.append(
                        f'    <text id="{esc(pid)}-bullet-{bi}" x="{inner_x + 12:.1f}" y="{by:.1f}" '
                        f'font-size="{body_size - 0.6:.1f}" fill="#1E293B">{esc(blines[0] if blines else "")}</text>'
                    )

        trace_panels.append({
            "id": pid,
            "role": role,
            "title": ptitle,
            "headline": headline,
            "bbox": rect,
            "source_refs": normalize_refs(panel.get("source_ref") or panel.get("source_refs")),
        })

    # Narrative flow chevron connectors between panels
    if layout == "horizontal_4panel" and len(panel_rects) >= 2:
        for i in range(len(panel_rects) - 1):
            r1, r2 = panel_rects[i], panel_rects[i + 1]
            cx = (r1["x"] + r1["w"] + r2["x"]) / 2.0
            cy = r1["y"] + r1["h"] / 2.0
            panels_svg.append(
                f'    <polygon id="flow-chevron-{i+1}" points="{cx - 7:.1f},{cy - 12:.1f} {cx + 7:.1f},{cy:.1f} '
                f'{cx - 7:.1f},{cy + 12:.1f} {cx - 2:.1f},{cy:.1f}" fill="#475569"/>'
            )
    elif layout in {"grid_2x2", "hero_top_bottom"} and len(panel_rects) == 4:
        # 0 -> 1 right chevron, 1 -> 2 diagonal/down indicator, 2 -> 3 right chevron
        r0, r1, r2, r3 = panel_rects
        for idx_c, (ra, rb) in enumerate([(r0, r1), (r2, r3)]):
            cx = (ra["x"] + ra["w"] + rb["x"]) / 2.0
            cy = ra["y"] + ra["h"] / 2.0
            panels_svg.append(
                f'    <polygon id="flow-chevron-h-{idx_c+1}" points="{cx - 7:.1f},{cy - 12:.1f} {cx + 7:.1f},{cy:.1f} '
                f'{cx - 7:.1f},{cy + 12:.1f} {cx - 2:.1f},{cy:.1f}" fill="#475569"/>'
            )
        # Downward transition chevron between top and bottom rows
        mid_x = canvas_w / 2.0
        mid_y = (r0["y"] + r0["h"] + r2["y"]) / 2.0
        panels_svg.append(
            f'    <polygon id="flow-chevron-v" points="{mid_x - 12:.1f},{mid_y - 6:.1f} {mid_x + 12:.1f},{mid_y - 6:.1f} '
            f'{mid_x:.1f},{mid_y + 8:.1f}" fill="#475569"/>'
        )

    # Assemble 6-layer SVG
    title = str(ir.get("title", "Graphical Abstract"))
    subtitle = str(ir.get("subtitle", ""))
    bg_color = preset.get("background", "#FFFFFF")

    svg_parts: list[str] = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{int(canvas_w)}" height="{int(canvas_h)}" '
        f'viewBox="0 0 {int(canvas_w)} {int(canvas_h)}" '
        f'data-skill="graphical-abstract-skill" data-preset="{esc(preset_name)}" data-layout="{esc(layout)}">',
        f'  <metadata><ga-meta skill="graphical-abstract-skill" preset="{esc(preset_name)}" layout="{esc(layout)}" panels="{len(panels)}"/></metadata>',
        build_defs(font_family),
        '  <g id="layer-background">',
        f'    <rect id="canvas-bg" x="0" y="0" width="{int(canvas_w)}" height="{int(canvas_h)}" fill="{esc(bg_color)}"/>',
        "  </g>",
        '  <g id="layer-panels">',
        *panels_svg,
        "  </g>",
        '  <g id="layer-diagrams">',
        *diagrams_svg,
        "  </g>",
        '  <g id="layer-charts">',
        *charts_svg,
        "  </g>",
        '  <g id="layer-annotations">',
        f'    <text id="ga-title" x="28" y="30" font-size="{title_size:.1f}" font-weight="800" fill="#0F172A">{esc(title)}</text>',
    ]
    if subtitle:
        svg_parts.append(
            f'    <text id="ga-subtitle" x="28" y="50" font-size="{caption_size + 1.0:.1f}" fill="#475569">{esc(subtitle)}</text>'
        )
    # Preset badge top-right
    pbadge = f"Preset: {preset_name} | Layout: {layout} | Colorblind-Safe Okabe-Ito"
    pbw = text_visual_width(pbadge, 8.4) + 18.0
    pbx = canvas_w - 28.0 - pbw
    svg_parts.append(
        f'    <rect x="{pbx:.1f}" y="13" width="{pbw:.1f}" height="21" rx="10.5" fill="#F1F5F9" stroke="#CBD5E1" stroke-width="1.0"/>'
    )
    svg_parts.append(
        f'    <text id="preset-badge" x="{pbx + pbw/2:.1f}" y="27" text-anchor="middle" font-size="8.4" font-weight="600" fill="#334155">{esc(pbadge)}</text>'
    )
    svg_parts.extend(annots_svg)
    svg_parts.append("  </g>")

    # Layer 6: Synchronized Legend strip at bottom
    leg_y = bottom_y + 10.0
    leg_w = canvas_w - 56.0
    svg_parts.append('  <g id="layer-legend">')
    svg_parts.append(
        f'    <rect id="legend-box" x="28" y="{leg_y:.1f}" width="{leg_w:.1f}" height="{legend_h - 6:.1f}" rx="9" '
        f'fill="#F8FAFC" stroke="#CBD5E1" stroke-width="1.1"/>'
    )
    # Row 1: Entities + Series groups
    lx = 42.0
    ly1 = leg_y + 21.0
    svg_parts.append(
        f'    <text x="{lx:.1f}" y="{ly1:.1f}" font-size="{caption_size + 0.4:.1f}" font-weight="700" fill="#0F172A">Entities:</text>'
    )
    lx += 58.0
    for et in used_entities:
        est = ent_styles.get(et, {})
        elbl = est.get("label_en", et.title())
        svg_parts.append(f'    <g data-legend-entity="{esc(et)}">')
        svg_parts.append(
            f'      <rect x="{lx:.1f}" y="{ly1 - 9:.1f}" width="14" height="11" rx="3" '
            f'fill="{esc(est.get("fill", "#E8F1FA"))}" stroke="{esc(est.get("stroke", "#0072B2"))}" stroke-width="1.2"/>'
        )
        svg_parts.append(
            f'      <text x="{lx + 19:.1f}" y="{ly1:.1f}" font-size="{caption_size:.1f}" fill="#1E293B">{esc(elbl)}</text>'
        )
        svg_parts.append("    </g>")
        lx += max(108.0, text_visual_width(elbl, caption_size) + 34.0)

    # Row 2: Data groups + narrative reading guide
    lx2 = 42.0
    ly2 = leg_y + 43.0
    if used_groups:
        svg_parts.append(
            f'    <text x="{lx2:.1f}" y="{ly2:.1f}" font-size="{caption_size + 0.4:.1f}" font-weight="700" fill="#0F172A">Data Series:</text>'
        )
        lx2 += 76.0
        for gname, ghex in used_groups:
            svg_parts.append(f'    <g data-legend-group="{esc(gname)}">')
            svg_parts.append(
                f'      <rect x="{lx2:.1f}" y="{ly2 - 9:.1f}" width="14" height="11" rx="2.5" fill="{esc(ghex)}" stroke="#1E293B" stroke-width="0.6"/>'
            )
            svg_parts.append(
                f'      <text x="{lx2 + 19:.1f}" y="{ly2:.1f}" font-size="{caption_size:.1f}" fill="#1E293B">{esc(gname)}</text>'
            )
            svg_parts.append("    </g>")
            lx2 += max(96.0, text_visual_width(gname, caption_size) + 34.0)
    svg_parts.append(
        f'    <text x="{canvas_w - 40:.1f}" y="{ly2:.1f}" text-anchor="end" font-size="{caption_size - 0.3:.1f}" '
        f'fill="#64748B">Reading order: 01 Problem → 02 Method → 03 Core Results → 04 Conclusion</text>'
    )
    svg_parts.append("  </g>")
    svg_parts.append("</svg>\n")

    trace = {
        "skill": "graphical-abstract-skill",
        "title": title,
        "preset": preset_name,
        "layout": layout,
        "panels": trace_panels,
        "entities": trace_entities,
        "metrics": trace_metrics,
        "legend_synced": {
            "entity_types": used_entities,
            "data_groups": [g for g, _ in used_groups],
        },
    }
    return "\n".join(svg_parts), trace


def main() -> int:
    parser = argparse.ArgumentParser(description="Compile Graphical Abstract IR JSON into 6-layer editable SVG.")
    parser.add_argument("--ir", required=True, help="Path to ga_ir.json")
    parser.add_argument("--out-svg", required=True, help="Output editable SVG path")
    parser.add_argument("--out-trace", help="Optional output traceability_map.json path")
    parser.add_argument("--presets", default=str(DEFAULT_PRESETS_PATH), help="Path to ga_layout_presets.json")
    parser.add_argument("--data-csv", help="Optional CSV/TSV file to live-refresh bar chart values")
    parser.add_argument("--font-family", default=DEFAULT_FONT_STACK, help="Verified CJK/Latin font-family stack")
    args = parser.parse_args()

    ir_path = Path(args.ir)
    if not ir_path.is_file():
        print(json.dumps({"ok": False, "error": f"IR file not found: {ir_path}"}), file=sys.stderr)
        return 1

    ir = json.loads(ir_path.read_text(encoding="utf-8-sig"))
    cfg_path = Path(args.presets)
    cfg = json.loads(cfg_path.read_text(encoding="utf-8-sig")) if cfg_path.is_file() else {}

    csv_notes: list[str] = []
    if args.data_csv:
        cp = Path(args.data_csv)
        if cp.is_file():
            csv_notes = load_csv_refresh(cp, ir)

    svg_text, trace = compile_ga(ir, cfg, args.font_family)
    out_svg = Path(args.out_svg)
    out_svg.parent.mkdir(parents=True, exist_ok=True)
    out_svg.write_text(svg_text, encoding="utf-8")

    if args.out_trace:
        trace["csv_refresh_notes"] = csv_notes
        ot = Path(args.out_trace)
        ot.parent.mkdir(parents=True, exist_ok=True)
        ot.write_text(json.dumps(trace, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    print(
        json.dumps(
            {
                "ok": True,
                "out_svg": str(out_svg),
                "out_trace": args.out_trace,
                "panels": len(trace["panels"]),
                "entities": len(trace["entities"]),
                "metrics": len(trace["metrics"]),
                "csv_notes": csv_notes,
            },
            indent=2,
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
