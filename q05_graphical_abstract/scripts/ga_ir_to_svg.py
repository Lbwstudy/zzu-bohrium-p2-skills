#!/usr/bin/env python3
"""Single-page Graphical Abstract IR -> 6-layer editable SVG compiler (Q5 V3).

Stdlib-only CLI tool for graphical-abstract-skill (Challenge 5).
Compiles a grounded 4-element Graphical Abstract IR JSON (Problem -> Method ->
Results -> Conclusion) into a publication-grade 6-layer SVG:
  - layer-background
  - layer-panels       (numbered 4-panel narrative frames + bold chevron connectors)
  - layer-diagrams     (entity_flow mini-diagrams with typed shapes, universal dashed
                        subpaths, trimmed strokes, wrapped text & inline glyphs)
  - layer-charts       (true data-bound SVG bar charts with dynamic right-margin
                        auto-sizing, universal dashed gridlines, error bars, KPI cards)
  - layer-annotations  (title, subtitle, panel headlines, concise bullet takeaways)
  - layer-legend       (auto-bilingual shape-matched entity + group legend)

Supports deterministic layouts: horizontal_4panel, grid_2x2, hero_top_bottom,
journal aspect-ratio presets (Elsevier, Cell, Nature, ACS_TOC, Academic_CJK),
schema aliases, and live --data-csv refresh for data-bound bar charts.
"""

from __future__ import annotations

import argparse
import csv
import html
import json
import math
import sys
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
SKILL_ROOT = SCRIPT_DIR.parent
DEFAULT_PRESETS_PATH = SKILL_ROOT / "references" / "ga_layout_presets.json"
DEFAULT_FONT_STACK = "Arial, Helvetica, Liberation Sans, DejaVu Sans, Noto Sans CJK SC, Microsoft YaHei, sans-serif"


def esc(val: Any) -> str:
    return html.escape(str(val if val is not None else ""), quote=True)


def count_cjk(text: str) -> int:
    return sum(1 for ch in (text or "") if 0x2E80 <= ord(ch) <= 0x9FFF or 0xF900 <= ord(ch) <= 0xFAFF or 0xFF00 <= ord(ch) <= 0xFFEF)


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


def polyline_to_path_d(pts: list[tuple[float, float]], dash_spec: str = "") -> str:
    """Convert polyline into solid or explicit-subpath dashed SVG path `d` (100% PyMuPDF/librsvg parity)."""
    if len(pts) < 2:
        return ""
    pattern: list[float] = []
    if dash_spec and dash_spec.strip():
        for tok in dash_spec.replace(" ", ",").split(","):
            tok = tok.strip()
            if tok:
                try:
                    val = float(tok)
                    if val > 0:
                        pattern.append(val)
                except ValueError:
                    pass
    if len(pattern) == 1:
        pattern = [pattern[0], pattern[0]]

    if not pattern:
        return "M " + " L ".join(f"{px:.1f},{py:.1f}" for px, py in pts)

    subpaths: list[str] = []
    pat_idx = 0
    rem = pattern[0]
    drawing = True

    for i in range(len(pts) - 1):
        x1, y1 = pts[i]
        x2, y2 = pts[i + 1]
        seg_len = math.hypot(x2 - x1, y2 - y1)
        if seg_len < 1e-4:
            continue
        ux, uy = (x2 - x1) / seg_len, (y2 - y1) / seg_len
        pos = 0.0
        while pos < seg_len - 1e-4:
            step = min(rem, seg_len - pos)
            sx, sy = x1 + ux * pos, y1 + uy * pos
            ex, ey = x1 + ux * (pos + step), y1 + uy * (pos + step)
            if drawing and step >= 0.4:
                subpaths.append(f"M {sx:.1f},{sy:.1f} L {ex:.1f},{ey:.1f}")
            pos += step
            rem -= step
            if rem <= 1e-4:
                pat_idx = (pat_idx + 1) % len(pattern)
                rem = pattern[pat_idx]
                drawing = (pat_idx % 2 == 0)

    return " ".join(subpaths) if subpaths else f"M {pts[0][0]:.1f},{pts[0][1]:.1f} L {pts[-1][0]:.1f},{pts[-1][1]:.1f}"


def normalize_ga_ir(raw: dict[str, Any]) -> dict[str, Any]:
    """Accept canonical Q5 IR fields and common schema aliases without mutating caller."""
    ir = dict(raw)
    raw_panels = raw.get("panels") if raw.get("panels") is not None else raw.get("sections", [])
    panels: list[dict[str, Any]] = []
    for p in list(raw_panels or []):
        np = dict(p)
        if np.get("kpi_cards") is None:
            np["kpi_cards"] = np.get("kpis") if np.get("kpis") is not None else np.get("metrics")
        if np.get("bar_chart") is None:
            np["bar_chart"] = np.get("chart") if np.get("chart") is not None else np.get("bars")
        if np.get("bullets") is None:
            np["bullets"] = np.get("takeaways") if np.get("takeaways") is not None else np.get("points")
        ef = np.get("entity_flow")
        if isinstance(ef, dict):
            ef_c = dict(ef)
            ef_nodes = []
            for en in list(ef_c.get("nodes") or []):
                enn = dict(en)
                if not enn.get("entity_type") and enn.get("type"):
                    enn["entity_type"] = enn["type"]
                ef_nodes.append(enn)
            ef_edges = []
            for ee in list(ef_c.get("edges") or []):
                eee = dict(ee)
                if not eee.get("source") and eee.get("from"):
                    eee["source"] = eee["from"]
                if not eee.get("target") and eee.get("to"):
                    eee["target"] = eee["to"]
                ef_edges.append(eee)
            ef_c["nodes"] = ef_nodes
            ef_c["edges"] = ef_edges
            np["entity_flow"] = ef_c
        panels.append(np)
    ir["panels"] = panels
    return ir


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


def render_legend_swatch(etype: str, x: float, y: float, fill: str, stroke: str) -> str:
    """Render shape-matched mini swatch in layer-legend."""
    w, h = 16.0, 12.0
    cy = y + h / 2.0
    if etype == "molecule":
        dx = 3.5
        pts = f"{x+dx:.1f},{y:.1f} {x+w-dx:.1f},{y:.1f} {x+w:.1f},{cy:.1f} {x+w-dx:.1f},{y+h:.1f} {x+dx:.1f},{y+h:.1f} {x:.1f},{cy:.1f}"
        return f'      <polygon points="{pts}" fill="{esc(fill)}" stroke="{esc(stroke)}" stroke-width="1.2"/>'
    if etype == "cell":
        return f'      <ellipse cx="{x + w/2:.1f}" cy="{cy:.1f}" rx="{w/2:.1f}" ry="{h/2:.1f}" fill="{esc(fill)}" stroke="{esc(stroke)}" stroke-width="1.2"/>'
    if etype == "material":
        ch = 3.0
        pts = f"{x+ch:.1f},{y:.1f} {x+w-ch:.1f},{y:.1f} {x+w:.1f},{y+ch:.1f} {x+w:.1f},{y+h-ch:.1f} {x+w-ch:.1f},{y+h:.1f} {x+ch:.1f},{y+h:.1f} {x:.1f},{y+h-ch:.1f} {x:.1f},{y+ch:.1f}"
        return f'      <polygon points="{pts}" fill="{esc(fill)}" stroke="{esc(stroke)}" stroke-width="1.2"/>'
    if etype == "outcome":
        return f'      <rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{h/2:.1f}" fill="{esc(fill)}" stroke="{esc(stroke)}" stroke-width="1.2"/>'
    if etype == "device":
        return f'      <rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="1.5" fill="{esc(fill)}" stroke="{esc(stroke)}" stroke-width="1.2"/>'
    return f'      <rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="3.5" fill="{esc(fill)}" stroke="{esc(stroke)}" stroke-width="1.2"/>'


def compile_ga(raw_ir: dict[str, Any], cfg: dict[str, Any], font_family: str) -> tuple[str, dict[str, Any]]:
    font_family = (font_family or DEFAULT_FONT_STACK).replace('"', "'")
    ir = normalize_ga_ir(raw_ir)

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

    title = str(ir.get("title", "Graphical Abstract"))
    subtitle = str(ir.get("subtitle", ""))
    panels: list[dict[str, Any]] = list(ir.get("panels", []))

    lang_pref = str(ir.get("language", "")).strip().lower()
    if lang_pref not in ("zh", "en"):
        cjk_tot = count_cjk(title) + sum(count_cjk(str(p.get("title", ""))) for p in panels)
        lang_pref = "zh" if (cjk_tot >= 4 or preset_name == "Academic_CJK") else "en"

    header_h = 68.0
    legend_h = 64.0
    top_y = header_h + 6.0
    bottom_y = canvas_h - legend_h - 14.0

    panel_rects = compute_panel_rects(layout, canvas_w, canvas_h, top_y, bottom_y, len(panels))

    panels_svg: list[str] = []
    diagrams_svg: list[str] = []
    charts_svg: list[str] = []
    annots_svg: list[str] = []

    used_entities: list[str] = []
    used_groups: list[tuple[str, str]] = []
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

    for p_idx, (panel, rect) in enumerate(zip(panels, panel_rects)):
        pid = str(panel.get("id", f"panel_{p_idx + 1}"))
        role = str(panel.get("role", "problem")).lower()
        rcfg = roles_cfg.get(role, roles_cfg.get("problem", {}))
        def_title_key = "default_title_zh" if lang_pref == "zh" else "default_title_en"
        ptitle = str(panel.get("title") or f"{rcfg.get('step_num', f'0{p_idx+1}')}  {rcfg.get(def_title_key, role.title())}")
        headline = str(panel.get("headline", ""))
        psrc = ";".join(normalize_refs(panel.get("source_ref") or panel.get("source_refs")))

        px, py, pw, ph = rect["x"], rect["y"], rect["w"], rect["h"]
        hdr_h = 32.0
        hdr_fill = rcfg.get("header_fill", "#1E3A5F")
        p_fill = rcfg.get("panel_fill", "#F8FAFC")
        p_stroke = rcfg.get("border_stroke", "#CBD5E1")
        accent = rcfg.get("accent", "#0072B2")

        panels_svg.append(
            f'    <g id="{esc(pid)}" data-panel-id="{esc(pid)}" data-narrative-role="{esc(role)}" '
            f'data-bbox="{px},{py},{pw},{ph}" data-source-ref="{esc(psrc)}" filter="url(#card-shadow)">'
        )
        panels_svg.append(
            f'      <rect id="{esc(pid)}-bg" x="{px}" y="{py}" width="{pw}" height="{ph}" rx="12" '
            f'fill="{esc(p_fill)}" stroke="{esc(p_stroke)}" stroke-width="1.6"/>'
        )
        panels_svg.append(
            f'      <path d="M {px + 12:.1f} {py:.1f} L {px + pw - 12:.1f} {py:.1f} '
            f'Q {px + pw:.1f} {py:.1f} {px + pw:.1f} {py + 12:.1f} L {px + pw:.1f} {py + hdr_h:.1f} '
            f'L {px:.1f} {py + hdr_h:.1f} L {px:.1f} {py + 12:.1f} Q {px:.1f} {py:.1f} {px + 12:.1f} {py:.1f} Z" '
            f'fill="{esc(hdr_fill)}"/>'
        )
        panels_svg.append(
            f'      <text id="{esc(pid)}-title" x="{px + 14:.1f}" y="{py + 21.5:.1f}" '
            f'font-family="{esc(font_family)}" font-size="{panel_hdr_size:.1f}" font-weight="700" fill="#FFFFFF">{esc(ptitle)}</text>'
        )
        panels_svg.append("    </g>")

        cur_y = py + hdr_h + 14.0
        inner_x = px + 14.0
        inner_w = pw - 28.0

        if headline:
            hl_lines = wrap_text(headline, inner_w, body_size + 0.4, max_lines=2)
            for li, hl in enumerate(hl_lines):
                tid_attr = f' id="{esc(pid)}-headline"' if li == 0 else ""
                annots_svg.append(
                    f'    <text{tid_attr} x="{inner_x:.1f}" y="{cur_y + li * 14.5 + 8:.1f}" '
                    f'font-family="{esc(font_family)}" font-size="{body_size + 0.4:.1f}" font-weight="700" fill="{esc(hdr_fill)}">{esc(hl)}</text>'
                )
            cur_y += len(hl_lines) * 14.5 + 10.0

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
                nh = min(68.0, avail_h * 0.62)
                ny = cur_y + (avail_h - nh) / 2.0 + 6.0
                for ni, en in enumerate(ef_nodes):
                    nx = inner_x + ni * (nw + gap)
                    ef_pos[str(en["id"])] = {"x": nx, "y": ny, "w": nw, "h": nh, "cx": nx + nw / 2.0, "cy": ny + nh / 2.0}
            else:
                gap = min(34.0, max(24.0, (avail_h - n_cnt * 46.0) / max(1, n_cnt - 1))) if n_cnt > 1 else 28.0
                nh = min(58.0, max(44.0, (avail_h - gap * max(0, n_cnt - 1)) / max(1, n_cnt)))
                nw = min(inner_w - 16.0, 224.0)
                nx = px + (pw - nw) / 2.0
                total_ef_h = n_cnt * nh + max(0, n_cnt - 1) * gap
                start_y = cur_y + max(2.0, (avail_h - total_ef_h) / 2.0)
                for ni, en in enumerate(ef_nodes):
                    ny = start_y + ni * (nh + gap)
                    ef_pos[str(en["id"])] = {"x": nx, "y": ny, "w": nw, "h": nh, "cx": nx + nw / 2.0, "cy": ny + nh / 2.0}

            diagrams_svg.append(f'    <g id="{esc(pid)}-entity-flow" data-panel="{esc(pid)}">')
            edge_label_elems: list[str] = []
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
                    x2, y2 = tp["x"] - 2.0, tp["cy"]
                    end_x, end_y = (x2 - 5.0 if kind not in ("inhibition", "binding") else x2), y2
                    lx, ly = (x1 + x2) / 2.0, min(sp["y"], tp["y"]) - 8.0
                else:
                    x1, y1 = sp["cx"], sp["y"] + sp["h"]
                    x2, y2 = tp["cx"], tp["y"] - 2.0
                    end_x, end_y = x2, (y2 - 5.0 if kind not in ("inhibition", "binding") else y2)
                    lx, ly = x1 + 8.0, (y1 + y2) / 2.0 + 3.0

                stroke = "#C62828" if kind == "inhibition" else ("#6A3D9A" if kind == "binding" else ("#64748B" if verif == "uncertain" else "#334155"))
                dash_spec = "3,3" if verif == "uncertain" else ""
                e_d = polyline_to_path_d([(x1, y1), (end_x, end_y)], dash_spec)
                diagrams_svg.append(
                    f'      <path d="{e_d}" fill="none" stroke="{stroke}" stroke-width="1.9" stroke-linecap="round" data-source-ref="{esc(esrc)}"/>'
                )
                if kind == "inhibition":
                    if horizontal_ef:
                        diagrams_svg.append(f'      <line x1="{x2:.1f}" y1="{y2 - 5.5:.1f}" x2="{x2:.1f}" y2="{y2 + 5.5:.1f}" stroke="{stroke}" stroke-width="2.6" stroke-linecap="round"/>')
                    else:
                        diagrams_svg.append(f'      <line x1="{x2 - 5.5:.1f}" y1="{y2:.1f}" x2="{x2 + 5.5:.1f}" y2="{y2:.1f}" stroke="{stroke}" stroke-width="2.6" stroke-linecap="round"/>')
                elif kind == "binding":
                    diagrams_svg.append(f'      <circle cx="{x1:.1f}" cy="{y1:.1f}" r="3.4" fill="{stroke}" stroke="#FFFFFF" stroke-width="0.9"/>')
                    diagrams_svg.append(f'      <circle cx="{x2:.1f}" cy="{y2:.1f}" r="3.4" fill="{stroke}" stroke="#FFFFFF" stroke-width="0.9"/>')
                elif verif == "uncertain":
                    if horizontal_ef:
                        diagrams_svg.append(f'      <polyline points="{x2 - 7.0:.1f},{y2 - 4.2:.1f} {x2:.1f},{y2:.1f} {x2 - 7.0:.1f},{y2 + 4.2:.1f}" fill="none" stroke="{stroke}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>')
                    else:
                        diagrams_svg.append(f'      <polyline points="{x2 - 4.2:.1f},{y2 - 7.0:.1f} {x2:.1f},{y2:.1f} {x2 + 4.2:.1f},{y2 - 7.0:.1f}" fill="none" stroke="{stroke}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>')
                else:
                    if horizontal_ef:
                        pts = f"{x2:.1f},{y2:.1f} {x2 - 8.5:.1f},{y2 - 4.2:.1f} {x2 - 6.2:.1f},{y2:.1f} {x2 - 8.5:.1f},{y2 + 4.2:.1f}"
                    else:
                        pts = f"{x2:.1f},{y2:.1f} {x2 - 4.2:.1f},{y2 - 8.5:.1f} {x2:.1f},{y2 - 6.2:.1f} {x2 + 4.2:.1f},{y2 - 8.5:.1f}"
                    diagrams_svg.append(f'      <polygon points="{pts}" fill="{stroke}"/>')

                el_txt = str(ee.get("label", "")).strip()
                if verif == "uncertain" and el_txt and "?" not in el_txt:
                    el_txt = f"? {el_txt}"
                if el_txt:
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
                        f'      <text x="{tx:.1f}" y="{ty_lbl:.1f}" text-anchor="{anc}" font-family="{esc(font_family)}" '
                        f'font-size="{caption_size:.1f}" font-weight="600" fill="#1E293B">{esc(el_txt)}</text>'
                    )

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
                max_tw = pos["w"] - (28.0 if etype in ("molecule", "cell", "outcome") else 20.0)
                l_lines = wrap_text(lbl, max_tw, body_size, max_lines=2)
                s_lines = wrap_text(sub, max_tw, caption_size, max_lines=1) if sub else []
                tot_th = len(l_lines) * 12.5 + len(s_lines) * 11.5
                ty = pos["cy"] - tot_th / 2.0 + 9.5
                for li, ln in enumerate(l_lines):
                    tid_attr = f' id="ef-{esc(nid)}-label"' if li == 0 else ""
                    diagrams_svg.append(
                        f'        <text{tid_attr} x="{pos["cx"]:.1f}" y="{ty:.1f}" text-anchor="middle" '
                        f'font-family="{esc(font_family)}" font-size="{body_size:.1f}" font-weight="700" fill="#0F172A">{esc(ln)}</text>'
                    )
                    ty += 12.5
                if s_lines:
                    diagrams_svg.append(
                        f'        <text id="ef-{esc(nid)}-sub" x="{pos["cx"]:.1f}" y="{ty + 1.0:.1f}" text-anchor="middle" '
                        f'font-family="{esc(font_family)}" font-size="{caption_size:.1f}" fill="#475569">{esc(s_lines[0])}</text>'
                    )
                diagrams_svg.append("      </g>")
                trace_entities.append({"panel": pid, "id": nid, "label": lbl, "entity_type": etype, "source_refs": normalize_refs(en.get("source_ref"))})
            diagrams_svg.extend(edge_label_elems)
            diagrams_svg.append("    </g>")
            cur_y += avail_h

        # 2) Data-bound SVG micro-bar chart (dynamic left/right margin auto-sizing!)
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

            raw_max = max((float(s.get("value", 0)) + float(s.get("err", 0)) for s in series), default=100.0)
            max_v = float(bc.get("max_value") or raw_max * 1.15)
            max_v = max(max_v, raw_max * 1.05, 1e-6)

            val_strings = [f"{float(s.get('value', 0)):g}{unit}{(' ' + str(s.get('sig', ''))) if s.get('sig') else ''}" for s in series]
            max_val_w = max((text_visual_width(vs, caption_size) for vs in val_strings), default=36.0)
            max_lbl_w = max((text_visual_width(str(s.get("label", s.get("id", ""))), caption_size) for s in series), default=48.0)

            right_pad = max(56.0, min(cw * 0.34, max_val_w + 18.0))
            label_col_w = min(cw * 0.35, max(54.0, max_lbl_w + 14.0))
            bar_area_x = cx0 + label_col_w + 4.0
            bar_area_w = max(60.0, cw - label_col_w - right_pad - 6.0)

            charts_svg.append(f'    <g id="{esc(pid)}-bar-chart" data-chart-type="bar" data-panel="{esc(pid)}" data-panel-right="{px + pw:.1f}">')
            charts_svg.append(
                f'      <rect x="{cx0:.1f}" y="{cy0:.1f}" width="{cw:.1f}" height="{chart_h:.1f}" rx="8" '
                f'fill="#FFFFFF" stroke="#E2E8F0" stroke-width="1.1"/>'
            )
            ctitle = str(bc.get("title", "Quantitative Results"))
            charts_svg.append(
                f'      <text id="{esc(pid)}-chart-title" x="{cx0 + 10:.1f}" y="{cy0 + 18:.1f}" '
                f'font-family="{esc(font_family)}" font-size="{body_size - 0.3:.1f}" font-weight="700" fill="#1E293B">{esc(ctitle)}</text>'
            )

            inner_chart_h = chart_h - 56.0
            row_h = min(50.0, max(24.0, inner_chart_h / max(1, len(series))))
            bar_h = min(26.0, max(14.0, row_h * 0.58))
            used_bars_h = len(series) * row_h
            top_bar_y = cy0 + 28.0 + max(0.0, (inner_chart_h - used_bars_h) * 0.35)
            axis_bot = top_bar_y + used_bars_h + 6.0

            for frac in (0.0, 0.5, 1.0):
                gx = bar_area_x + frac * bar_area_w
                if frac == 0.0:
                    charts_svg.append(
                        f'      <line x1="{gx:.1f}" y1="{top_bar_y - 4:.1f}" x2="{gx:.1f}" y2="{axis_bot:.1f}" stroke="#475569" stroke-width="1.1"/>'
                    )
                else:
                    g_d = polyline_to_path_d([(gx, top_bar_y - 4.0), (gx, axis_bot)], "3,3")
                    charts_svg.append(f'      <path d="{g_d}" fill="none" stroke="#E2E8F0" stroke-width="1.1"/>')
                tick_val = round(max_v * frac)
                charts_svg.append(
                    f'      <text x="{gx:.1f}" y="{axis_bot + 12:.1f}" text-anchor="middle" '
                    f'font-family="{esc(font_family)}" font-size="{caption_size - 0.6:.1f}" fill="#64748B">{tick_val}{esc(unit)}</text>'
                )
            charts_svg.append(
                f'      <line x1="{bar_area_x:.1f}" y1="{axis_bot:.1f}" x2="{bar_area_x + bar_area_w:.1f}" y2="{axis_bot:.1f}" stroke="#94A3B8" stroke-width="1.0"/>'
            )

            for si, (item, vstr) in enumerate(zip(series, val_strings)):
                sid = str(item.get("id", f"s{si}"))
                lbl = str(item.get("label", sid))
                lbl_fit = wrap_text(lbl, label_col_w - 8.0, caption_size, max_lines=1)[0]
                val = float(item.get("value", 0.0))
                err = float(item.get("err", 0.0))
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
                    f'font-family="{esc(font_family)}" font-size="{caption_size:.1f}" font-weight="600" fill="#334155">{esc(lbl_fit)}</text>'
                )
                charts_svg.append(
                    f'        <rect x="{bar_area_x:.1f}" y="{by:.1f}" width="{bw:.1f}" height="{bar_h:.1f}" rx="3" '
                    f'fill="{esc(bcolor)}" stroke="#1E293B" stroke-width="0.6"/>'
                )
                val_x = bar_area_x + bw + 5.0
                if err > 0:
                    err_px = (err / max_v) * bar_area_w
                    ex1 = max(bar_area_x, bar_area_x + bw - err_px)
                    ex2 = min(bar_area_x + bar_area_w, bar_area_x + bw + err_px)
                    emy = by + bar_h / 2.0
                    charts_svg.append(
                        f'        <line x1="{ex1:.1f}" y1="{emy:.1f}" x2="{ex2:.1f}" y2="{emy:.1f}" stroke="#0F172A" stroke-width="1.1"/>'
                    )
                    charts_svg.append(
                        f'        <line x1="{ex2:.1f}" y1="{emy - 3.5:.1f}" x2="{ex2:.1f}" y2="{emy + 3.5:.1f}" stroke="#0F172A" stroke-width="1.1"/>'
                    )
                    val_x = ex2 + 5.0
                # Guarantee value text stays strictly inside chart card right edge
                est_vw = text_visual_width(vstr, caption_size)
                val_x = min(val_x, cx0 + cw - est_vw - 6.0)
                charts_svg.append(
                    f'        <text id="bar-{esc(sid)}-val" data-bar-val="true" x="{val_x:.1f}" y="{by + bar_h/2 + 3.2:.1f}" '
                    f'font-family="{esc(font_family)}" font-size="{caption_size:.1f}" font-weight="700" fill="#0F172A">{esc(vstr)}</text>'
                )
                charts_svg.append("      </g>")
                trace_metrics.append({"panel": pid, "kind": "bar_series", "id": sid, "label": lbl, "value": val, "unit": unit, "source_refs": normalize_refs(item.get("source_ref"))})

            charts_svg.append("    </g>")
            cur_y = cy0 + chart_h + 10.0

        # 3) KPI callout cards (with wrapped label/note and adaptive value font size)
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
                klbl = wrap_text(str(kc.get("label", "")), kw - 18.0, caption_size, max_lines=1)[0] if kc.get("label") else ""
                kval = str(kc.get("value", ""))
                kv_fs = panel_hdr_size + 3.0
                while kv_fs > 10.5 and text_visual_width(kval, kv_fs) > kw - 18.0:
                    kv_fs -= 1.0
                knote = wrap_text(str(kc.get("note", "")), kw - 18.0, caption_size - 0.3, max_lines=1)[0] if kc.get("note") else ""

                charts_svg.append(f'    <g id="kpi-{esc(kid)}" data-kpi-id="{esc(kid)}" data-source-ref="{esc(ksrc)}">')
                charts_svg.append(
                    f'      <rect x="{kx:.1f}" y="{ky:.1f}" width="{kw:.1f}" height="{kh:.1f}" rx="8" fill="#FFFFFF" stroke="{esc(accent)}" stroke-width="1.5"/>'
                )
                charts_svg.append(f'      <rect x="{kx:.1f}" y="{ky:.1f}" width="4.5" height="{kh:.1f}" rx="2" fill="{esc(accent)}"/>')
                charts_svg.append(
                    f'      <text id="kpi-{esc(kid)}-label" x="{kx + 12:.1f}" y="{ky + 16:.1f}" '
                    f'font-family="{esc(font_family)}" font-size="{caption_size:.1f}" font-weight="600" fill="#475569">{esc(klbl)}</text>'
                )
                charts_svg.append(
                    f'      <text id="kpi-{esc(kid)}-value" x="{kx + 12:.1f}" y="{ky + 38:.1f}" '
                    f'font-family="{esc(font_family)}" font-size="{kv_fs:.1f}" font-weight="800" fill="{esc(hdr_fill)}">{esc(kval)}</text>'
                )
                if knote:
                    charts_svg.append(
                        f'      <text id="kpi-{esc(kid)}-note" x="{kx + 12:.1f}" y="{ky + 52:.1f}" '
                        f'font-family="{esc(font_family)}" font-size="{caption_size - 0.3:.1f}" fill="#64748B">{esc(knote)}</text>'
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
            charts_svg.append(f'      <line x1="{sbx:.1f}" y1="{sby:.1f}" x2="{sbx + 48:.1f}" y2="{sby:.1f}" stroke="#0F172A" stroke-width="2.4"/>')
            charts_svg.append(f'      <line x1="{sbx:.1f}" y1="{sby - 3:.1f}" x2="{sbx:.1f}" y2="{sby + 3:.1f}" stroke="#0F172A" stroke-width="1.5"/>')
            charts_svg.append(f'      <line x1="{sbx + 48:.1f}" y1="{sby - 3:.1f}" x2="{sbx + 48:.1f}" y2="{sby + 3:.1f}" stroke="#0F172A" stroke-width="1.5"/>')
            charts_svg.append(
                f'      <text x="{sbx + 24:.1f}" y="{sby - 5:.1f}" text-anchor="middle" font-family="{esc(font_family)}" '
                f'font-size="{caption_size - 0.3:.1f}" font-weight="600" fill="#0F172A">{esc(scale_bar["label"])}</text>'
            )
            charts_svg.append("    </g>")

        # 5) Concise takeaway bullets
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
                    annots_svg.append(f'    <circle cx="{inner_x + 15:.1f}" cy="{cy_card + card_h/2:.1f}" r="8.5" fill="{esc(accent)}"/>')
                    annots_svg.append(
                        f'    <text x="{inner_x + 15:.1f}" y="{cy_card + card_h/2 + 3.2:.1f}" text-anchor="middle" '
                        f'font-family="{esc(font_family)}" font-size="8.6" font-weight="700" fill="#FFFFFF">{bi + 1}</text>'
                    )
                    t_start = cy_card + card_h / 2.0 - (len(blines) - 1) * 6.5 + 3.4
                    for li, bl in enumerate(blines):
                        tid_attr = f' id="{esc(pid)}-bullet-{bi}"' if li == 0 else ""
                        annots_svg.append(
                            f'    <text{tid_attr} x="{inner_x + 30:.1f}" y="{t_start + li * 13.0:.1f}" '
                            f'font-family="{esc(font_family)}" font-size="{body_size - 0.2:.1f}" font-weight="600" fill="#1E293B">{esc(bl)}</text>'
                        )
            else:
                by_start = py + ph - 10.0 - len(bullets) * 18.5
                for bi, btxt in enumerate(bullets):
                    by = by_start + bi * 18.5 + 10.0
                    blines = wrap_text(str(btxt), inner_w - 14.0, body_size - 0.6, max_lines=1)
                    annots_svg.append(f'    <circle cx="{inner_x + 4:.1f}" cy="{by - 3.2:.1f}" r="2.6" fill="{esc(accent)}"/>')
                    annots_svg.append(
                        f'    <text id="{esc(pid)}-bullet-{bi}" x="{inner_x + 12:.1f}" y="{by:.1f}" '
                        f'font-family="{esc(font_family)}" font-size="{body_size - 0.6:.1f}" fill="#1E293B">{esc(blines[0] if blines else "")}</text>'
                    )

        trace_panels.append({
            "id": pid,
            "role": role,
            "title": ptitle,
            "headline": headline,
            "bbox": rect,
            "source_refs": normalize_refs(panel.get("source_ref") or panel.get("source_refs")),
        })

    # Narrative flow chevron connectors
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
        r0, r1, r2, r3 = panel_rects
        for idx_c, (ra, rb) in enumerate([(r0, r1), (r2, r3)]):
            cx = (ra["x"] + ra["w"] + rb["x"]) / 2.0
            cy = ra["y"] + ra["h"] / 2.0
            panels_svg.append(
                f'    <polygon id="flow-chevron-h-{idx_c+1}" points="{cx - 7:.1f},{cy - 12:.1f} {cx + 7:.1f},{cy:.1f} '
                f'{cx - 7:.1f},{cy + 12:.1f} {cx - 2:.1f},{cy:.1f}" fill="#475569"/>'
            )
        mid_x = canvas_w / 2.0
        mid_y = (r0["y"] + r0["h"] + r2["y"]) / 2.0
        panels_svg.append(
            f'    <polygon id="flow-chevron-v" points="{mid_x - 12:.1f},{mid_y - 6:.1f} {mid_x + 12:.1f},{mid_y - 6:.1f} '
            f'{mid_x:.1f},{mid_y + 8:.1f}" fill="#475569"/>'
        )

    bg_color = preset.get("background", "#FFFFFF")
    svg_parts: list[str] = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{int(canvas_w)}" height="{int(canvas_h)}" '
        f'viewBox="0 0 {int(canvas_w)} {int(canvas_h)}" font-family="{esc(font_family)}" '
        f'data-skill="graphical-abstract-skill" data-preset="{esc(preset_name)}" data-layout="{esc(layout)}" data-language="{esc(lang_pref)}">',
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
        f'    <text id="ga-title" x="28" y="30" font-family="{esc(font_family)}" font-size="{title_size:.1f}" font-weight="800" fill="#0F172A">{esc(title)}</text>',
    ]
    if subtitle:
        svg_parts.append(
            f'    <text id="ga-subtitle" x="28" y="50" font-family="{esc(font_family)}" font-size="{caption_size + 1.0:.1f}" fill="#475569">{esc(subtitle)}</text>'
        )
    pbadge = (
        f"预设: {preset_name} | 布局: {layout} | 色盲安全 Okabe-Ito"
        if lang_pref == "zh"
        else f"Preset: {preset_name} | Layout: {layout} | Colorblind-Safe Okabe-Ito"
    )
    pbw = text_visual_width(pbadge, 8.4) + 18.0
    pbx = canvas_w - 28.0 - pbw
    svg_parts.append(f'    <rect x="{pbx:.1f}" y="13" width="{pbw:.1f}" height="21" rx="10.5" fill="#F1F5F9" stroke="#CBD5E1" stroke-width="1.0"/>')
    svg_parts.append(
        f'    <text id="preset-badge" x="{pbx + pbw/2:.1f}" y="27" text-anchor="middle" '
        f'font-family="{esc(font_family)}" font-size="8.4" font-weight="600" fill="#334155">{esc(pbadge)}</text>'
    )
    svg_parts.extend(annots_svg)
    svg_parts.append("  </g>")

    # Layer 6: Auto-Bilingual Shape-Matched Synchronized Legend
    leg_y = bottom_y + 10.0
    leg_w = canvas_w - 56.0
    leg_lbl_key = "label_zh" if lang_pref == "zh" else "label_en"
    svg_parts.append('  <g id="layer-legend">')
    svg_parts.append(
        f'    <rect id="legend-box" x="28" y="{leg_y:.1f}" width="{leg_w:.1f}" height="{legend_h - 6:.1f}" rx="9" '
        f'fill="#F8FAFC" stroke="#CBD5E1" stroke-width="1.1"/>'
    )
    lx = 42.0
    ly1 = leg_y + 21.0
    ent_hdr = "核心实体:" if lang_pref == "zh" else "Entities:"
    svg_parts.append(f'    <text x="{lx:.1f}" y="{ly1:.1f}" font-family="{esc(font_family)}" font-size="{caption_size + 0.4:.1f}" font-weight="700" fill="#0F172A">{esc(ent_hdr)}</text>')
    lx += text_visual_width(ent_hdr, caption_size + 0.4) + 12.0
    for et in used_entities:
        est = ent_styles.get(et, {})
        elbl = str(est.get(leg_lbl_key) or est.get("label_en") or et.title())
        svg_parts.append(f'    <g data-legend-entity="{esc(et)}">')
        svg_parts.append(render_legend_swatch(et, lx, ly1 - 9.5, est.get("fill", "#E8F1FA"), est.get("stroke", "#0072B2")))
        svg_parts.append(f'      <text x="{lx + 21:.1f}" y="{ly1:.1f}" font-family="{esc(font_family)}" font-size="{caption_size:.1f}" fill="#1E293B">{esc(elbl)}</text>')
        svg_parts.append("    </g>")
        lx += max(106.0, text_visual_width(elbl, caption_size) + 36.0)

    lx2 = 42.0
    ly2 = leg_y + 44.0
    if used_groups:
        grp_hdr = "数据分组:" if lang_pref == "zh" else "Data Series:"
        svg_parts.append(f'    <text x="{lx2:.1f}" y="{ly2:.1f}" font-family="{esc(font_family)}" font-size="{caption_size + 0.4:.1f}" font-weight="700" fill="#0F172A">{esc(grp_hdr)}</text>')
        lx2 += text_visual_width(grp_hdr, caption_size + 0.4) + 12.0
        for gname, ghex in used_groups:
            svg_parts.append(f'    <g data-legend-group="{esc(gname)}">')
            svg_parts.append(f'      <rect x="{lx2:.1f}" y="{ly2 - 9:.1f}" width="14" height="11" rx="2.5" fill="{esc(ghex)}" stroke="#1E293B" stroke-width="0.6"/>')
            svg_parts.append(f'      <text x="{lx2 + 19:.1f}" y="{ly2:.1f}" font-family="{esc(font_family)}" font-size="{caption_size:.1f}" fill="#1E293B">{esc(gname)}</text>')
            svg_parts.append("    </g>")
            lx2 += max(96.0, text_visual_width(gname, caption_size) + 34.0)

    read_note = (
        "阅读顺序: 01 问题 → 02 方法 → 03 核心结果 → 04 结论"
        if lang_pref == "zh"
        else "Reading order: 01 Problem → 02 Method → 03 Core Results → 04 Conclusion"
    )
    read_w = text_visual_width(read_note, caption_size - 0.3)
    if lx2 + read_w <= canvas_w - 54.0:
        svg_parts.append(
            f'    <text x="{canvas_w - 40:.1f}" y="{ly2:.1f}" text-anchor="end" font-family="{esc(font_family)}" '
            f'font-size="{caption_size - 0.3:.1f}" fill="#64748B">{esc(read_note)}</text>'
        )
    svg_parts.append("  </g>")
    svg_parts.append("</svg>\n")

    trace = {
        "skill": "graphical-abstract-skill",
        "title": title,
        "preset": preset_name,
        "layout": layout,
        "language": lang_pref,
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
