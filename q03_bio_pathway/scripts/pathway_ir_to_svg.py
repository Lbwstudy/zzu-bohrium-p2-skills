#!/usr/bin/env python3
"""SBGN-aligned biological mechanism & pathway IR -> layered editable SVG compiler (Q3 V3).

Stdlib-only CLI tool for biological-mechanism-pathway-skill (Challenge 3).
Compiles a grounded biological pathway IR JSON into a publication-grade 6-layer SVG:
  - layer-background
  - layer-compartments (extracellular, lipid bilayer plasma_membrane, cytoplasm,
                        nested organelles, dashed nuclear envelope + DNA track)
  - layer-edges        (SBGN semantic arrows, explicit vector red blunt T-bar
                        inhibition, PTM badges, orthogonal outer-channel feedback
                        loops, explicit dashed subpaths for PyMuPDF/librsvg parity,
                        shared-port spreading, collision-free pill-backed labels)
  - layer-nodes        (distinct SBGN shapes: receptor straddling bilayer, italic gene,
                        complex with subunit chips, hexagon small_molecule, etc.,
                        plus PTM corner badges and diverging data-expression encoding)
  - layer-annotations  (title, subtitle, species badge)
  - layer-legend       (auto-bilingual wrapping entity + interaction legend +
                        renderer-safe multi-step diverging expression colorbar)

Also emits traceability_map.json and supports live --data-csv expression binding.
"""

from __future__ import annotations

import argparse
import csv
import html
import json
import math
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
SKILL_ROOT = SCRIPT_DIR.parent
DEFAULT_STYLES_PATH = SKILL_ROOT / "references" / "sbgn_pathway_styles.json"

DEFAULT_FONT_STACK = "Arial, Helvetica, Liberation Sans, DejaVu Sans, Noto Sans CJK SC, Microsoft YaHei, sans-serif"

PTM_COLORS: dict[str, tuple[str, str, str]] = {
    "P": ("#FFF3CD", "#B7791F", "#7A4B00"),
    "+P": ("#FFF3CD", "#B7791F", "#7A4B00"),
    "Ub": ("#F3E8FF", "#6A3D9A", "#4A1E7A"),
    "+Ub": ("#F3E8FF", "#6A3D9A", "#4A1E7A"),
    "Ac": ("#E0F2FE", "#0369A1", "#0C4A6E"),
    "Me": ("#DCFCE7", "#15803D", "#14532D"),
    "SUMO": ("#FCE7F3", "#BE185D", "#831843"),
    "OH": ("#FFEDD5", "#C2410C", "#7C2D12"),
}


def esc(text: Any) -> str:
    return html.escape(str(text if text is not None else ""), quote=True)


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
            if text_visual_width(tail, font_size) > max_width and len(lines) >= max_lines - 1:
                trimmed = ""
                for ch in tail:
                    if text_visual_width(trimmed + ch + "…", font_size) > max_width:
                        break
                    trimmed += ch
                lines.append(trimmed + "…")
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
            used_words = sum(len(l.split(" ")) for l in lines)
            tail = " ".join(words[used_words:])
            while tail and text_visual_width(tail + "…", font_size) > max_width and len(tail) > 3:
                tail = tail[:-1]
            lines.append(tail if text_visual_width(tail, font_size) <= max_width else tail.rstrip() + "…")
        else:
            lines.append(cur)
    return lines[:max_lines]


def normalize_pathway_ir(raw: dict[str, Any]) -> dict[str, Any]:
    """Accept canonical Q3 IR fields and common schema aliases without mutating caller."""
    ir = dict(raw)
    nodes: list[dict[str, Any]] = []
    for n in list(raw.get("nodes") or raw.get("entities") or []):
        nn = dict(n)
        if not nn.get("entity_type") and nn.get("type"):
            nn["entity_type"] = nn["type"]
        if not nn.get("compartment"):
            nn["compartment"] = nn.get("location") or nn.get("zone") or "cytoplasm"
        if nn.get("data_value") is None:
            for alt in ("value", "log2fc", "log2FC"):
                if nn.get(alt) is not None:
                    nn["data_value"] = nn[alt]
                    break
        nodes.append(nn)

    edges: list[dict[str, Any]] = []
    for e in list(raw.get("edges") or raw.get("interactions") or []):
        ne = dict(e)
        if not ne.get("source") and ne.get("from"):
            ne["source"] = ne["from"]
        if not ne.get("target") and ne.get("to"):
            ne["target"] = ne["to"]
        if not ne.get("interaction"):
            ne["interaction"] = ne.get("edge_type") or ne.get("relation") or ne.get("kind") or "activation"
        edges.append(ne)

    ir["nodes"] = nodes
    ir["edges"] = edges
    return ir


def hex_to_rgb(hx: str) -> tuple[int, int, int]:
    hx = hx.strip().lstrip("#")
    if len(hx) == 3:
        hx = "".join(c * 2 for c in hx)
    return int(hx[0:2], 16), int(hx[2:4], 16), int(hx[4:6], 16)


def rgb_to_hex(r: int, g: int, b: int) -> str:
    return f"#{max(0, min(255, r)):02X}{max(0, min(255, g)):02X}{max(0, min(255, b)):02X}"


def lerp_hex(c1: str, c2: str, t: float) -> str:
    t = max(0.0, min(1.0, t))
    r1, g1, b1 = hex_to_rgb(c1)
    r2, g2, b2 = hex_to_rgb(c2)
    return rgb_to_hex(
        round(r1 + (r2 - r1) * t),
        round(g1 + (g2 - g1) * t),
        round(b1 + (b2 - b1) * t),
    )


def map_expression_color(val: float, vmin: float, vmax: float, cmap: dict[str, Any]) -> str:
    low = cmap.get("low_hex", "#2166AC")
    mid = cmap.get("mid_hex", "#F7F7F7")
    high = cmap.get("high_hex", "#B2182B")
    if vmax <= vmin:
        return mid
    mid_val = 0.0 if (vmin < 0.0 < vmax) else (vmin + vmax) / 2.0
    if val <= mid_val:
        t = (val - vmin) / max(1e-9, (mid_val - vmin))
        return lerp_hex(low, mid, t)
    t = (val - mid_val) / max(1e-9, (vmax - mid_val))
    return lerp_hex(mid, high, t)


def contrast_text_color(bg_hex: str) -> str:
    r, g, b = hex_to_rgb(bg_hex)
    lum = (0.299 * r + 0.587 * g + 0.114 * b) / 255.0
    return "#FFFFFF" if lum < 0.52 else "#0F172A"


def sample_quad(p0: tuple[float, float], p1: tuple[float, float], p2: tuple[float, float], n: int = 10) -> list[tuple[float, float]]:
    pts: list[tuple[float, float]] = []
    for k in range(1, n + 1):
        t = k / n
        mt = 1.0 - t
        x = mt * mt * p0[0] + 2.0 * mt * t * p1[0] + t * t * p2[0]
        y = mt * mt * p0[1] + 2.0 * mt * t * p1[1] + t * t * p2[1]
        pts.append((x, y))
    return pts


def sample_cubic(
    p0: tuple[float, float],
    p1: tuple[float, float],
    p2: tuple[float, float],
    p3: tuple[float, float],
    n: int = 24,
) -> list[tuple[float, float]]:
    pts: list[tuple[float, float]] = [p0]
    for k in range(1, n + 1):
        t = k / n
        mt = 1.0 - t
        x = (mt**3) * p0[0] + 3.0 * (mt**2) * t * p1[0] + 3.0 * mt * (t**2) * p2[0] + (t**3) * p3[0]
        y = (mt**3) * p0[1] + 3.0 * (mt**2) * t * p1[1] + 3.0 * mt * (t**2) * p2[1] + (t**3) * p3[1]
        pts.append((x, y))
    return pts


def rounded_rect_pts(x: float, y: float, w: float, h: float, rx: float, steps: int = 4) -> list[tuple[float, float]]:
    r = min(rx, w / 2.0, h / 2.0)
    pts: list[tuple[float, float]] = [(x + r, y), (x + w - r, y)]
    for k in range(1, steps + 1):
        a = -math.pi / 2 + (math.pi / 2) * (k / steps)
        pts.append((x + w - r + r * math.cos(a), y + r + r * math.sin(a)))
    pts.append((x + w, y + h - r))
    for k in range(1, steps + 1):
        a = 0.0 + (math.pi / 2) * (k / steps)
        pts.append((x + w - r + r * math.cos(a), y + h - r + r * math.sin(a)))
    pts.append((x + r, y + h))
    for k in range(1, steps + 1):
        a = math.pi / 2 + (math.pi / 2) * (k / steps)
        pts.append((x + r + r * math.cos(a), y + h - r + r * math.sin(a)))
    pts.append((x, y + r))
    for k in range(1, steps + 1):
        a = math.pi + (math.pi / 2) * (k / steps)
        pts.append((x + r + r * math.cos(a), y + r + r * math.sin(a)))
    return pts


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


def render_endpoint_glyph(marker_name: str, x: float, y: float, angle_rad: float, color: str) -> str:
    """Render explicit vector arrowhead / blunt T-bar / binding dot so EVERY SVG engine displays it crisply."""
    ca = math.cos(angle_rad)
    sa = math.sin(angle_rad)
    if marker_name == "marker-tbar":
        px = -sa * 6.5
        py = ca * 6.5
        return (
            f'      <line x1="{x - px:.1f}" y1="{y - py:.1f}" x2="{x + px:.1f}" y2="{y + py:.1f}" '
            f'stroke="{esc(color)}" stroke-width="2.8" stroke-linecap="round"/>'
        )
    if marker_name == "marker-dot":
        return (
            f'      <circle cx="{x:.1f}" cy="{y:.1f}" r="4.0" fill="{esc(color)}" stroke="#FFFFFF" stroke-width="1.0"/>'
        )
    if marker_name == "arrow-uncertain":
        bx = x - ca * 9.0
        by = y - sa * 9.0
        px = -sa * 4.8
        py = ca * 4.8
        return (
            f'      <polyline points="{bx + px:.1f},{by + py:.1f} {x:.1f},{y:.1f} {bx - px:.1f},{by - py:.1f}" '
            f'fill="none" stroke="{esc(color)}" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"/>'
        )
    bx = x - ca * 10.0
    by = y - sa * 10.0
    nx = x - ca * 7.2
    ny = y - sa * 7.2
    px = -sa * 4.6
    py = ca * 4.6
    pts = f"{x:.1f},{y:.1f} {bx + px:.1f},{by + py:.1f} {nx:.1f},{ny:.1f} {bx - px:.1f},{by - py:.1f}"
    return f'      <polygon points="{pts}" fill="{esc(color)}"/>'


def rect_overlap_area(ax1: float, ay1: float, ax2: float, ay2: float, bx1: float, by1: float, bx2: float, by2: float) -> float:
    ox = min(ax2, bx2) - max(ax1, bx1)
    oy = min(ay2, by2) - max(ay1, by1)
    return ox * oy if (ox > 0 and oy > 0) else 0.0


def render_label_pill(
    text: str,
    cx: float,
    cy: float,
    font_size: float,
    font_family: str,
    canvas_w: float,
    node_obstacles: list[tuple[float, float, float, float]],
    placed_pills: list[tuple[float, float, float, float]],
    anchor: str = "middle",
    text_id: str = "",
) -> list[str]:
    """Render collision-free edge label with explicit white pill behind it (renderer-universal)."""
    tw = text_visual_width(text, font_size)
    pw = tw + 11.0
    ph = font_size + 5.5

    def rect_for(cx_c: float, cy_c: float) -> tuple[float, float, float]:
        if anchor == "end":
            rx = cx_c - pw + 3.0
        elif anchor == "start":
            rx = cx_c - 3.0
        else:
            rx = cx_c - pw / 2.0
        rx = max(10.0, min(canvas_w - pw - 10.0, rx))
        ry = cy_c - ph / 2.0
        tx = (rx + pw - 5.5) if anchor == "end" else ((rx + 5.5) if anchor == "start" else (rx + pw / 2.0))
        return rx, ry, tx

    cands = [
        (cx, cy),
        (cx, cy - 13.0),
        (cx, cy + 13.0),
        (cx - 18.0, cy),
        (cx + 18.0, cy),
        (cx, cy - 24.0),
        (cx, cy + 24.0),
    ]

    def score(pt: tuple[float, float]) -> tuple[float, float, float]:
        rx, ry, _ = rect_for(pt[0], pt[1])
        obs = sum(rect_overlap_area(rx, ry, rx + pw, ry + ph, ox1, oy1, ox2, oy2) for ox1, oy1, ox2, oy2 in node_obstacles)
        pil = sum(rect_overlap_area(rx - 2, ry - 2, rx + pw + 2, ry + ph + 2, px1, py1, px2, py2) for px1, py1, px2, py2 in placed_pills)
        dist = math.hypot(pt[0] - cx, pt[1] - cy)
        return (round(obs + pil, 1), round(obs, 1), round(dist, 1))

    best_cx, best_cy = min(cands, key=score)
    rx, ry, tx = rect_for(best_cx, best_cy)
    placed_pills.append((rx, ry, rx + pw, ry + ph))
    tid_attr = f' id="{esc(text_id)}"' if text_id else ""
    return [
        f'      <rect data-edge-label-pill="true" x="{rx:.1f}" y="{ry:.1f}" width="{pw:.1f}" height="{ph:.1f}" rx="3.5" '
        f'fill="#FFFFFF" fill-opacity="0.95" stroke="#CBD5E1" stroke-width="0.7"/>',
        f'      <text{tid_attr} x="{tx:.1f}" y="{best_cy + font_size * 0.34:.1f}" text-anchor="{anchor}" '
        f'font-family="{esc(font_family)}" font-size="{font_size:.1f}" font-weight="600" fill="#1E293B">{esc(text)}</text>',
    ]


def load_csv_updates(csv_path: Path, ir: dict[str, Any]) -> list[str]:
    notes: list[str] = []
    delim = "\t" if csv_path.suffix.lower() == ".tsv" else ","
    with csv_path.open("r", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f, delimiter=delim))
    if not rows:
        return notes
    by_key: dict[str, dict[str, str]] = {}
    for row in rows:
        for key_col in ("id", "node_id", "symbol", "gene", "protein", "entity", "name", "label"):
            val = (row.get(key_col) or "").strip()
            if val:
                by_key[val.lower()] = row
    val_cols = ("data_value", "log2fc", "log2FC", "fold_change", "value", "expression", "score")
    sig_cols = ("sig", "significance", "stars", "p_star")
    updated = 0
    for node in ir.get("nodes", []):
        lookup_keys = [str(node.get("id", "")).lower(), str(node.get("label", "")).lower()]
        if node.get("canonical_symbol"):
            lookup_keys.append(str(node["canonical_symbol"]).lower())
        match = next((by_key[k] for k in lookup_keys if k in by_key), None)
        if not match:
            continue
        for vc in val_cols:
            if vc in match and str(match[vc]).strip() != "":
                try:
                    node["data_value"] = float(str(match[vc]).strip())
                    updated += 1
                    break
                except ValueError:
                    pass
        for sc in sig_cols:
            if sc in match and str(match[sc]).strip() != "":
                node["sig"] = str(match[sc]).strip()
                break
        src = str(node.get("source_ref", "")).strip()
        tag = f"{csv_path.name}"
        if tag not in src:
            node["source_ref"] = f"{src};{tag}" if src else tag
    if updated:
        ir.setdefault("data_encoding", {})["enabled"] = True
        notes.append(f"Refreshed {updated} node expression values from {csv_path.name}.")
    return notes


def normalize_source_refs(raw_ref: Any) -> list[str]:
    if not raw_ref:
        return []
    if isinstance(raw_ref, str):
        return [s.strip() for s in raw_ref.split(";") if s.strip()]
    if isinstance(raw_ref, list):
        out: list[str] = []
        for item in raw_ref:
            if isinstance(item, dict):
                parts = [str(item.get(k, "")) for k in ("file", "locator", "quote") if item.get(k)]
                out.append(":".join(parts))
            else:
                out.append(str(item))
        return [s for s in out if s]
    return [str(raw_ref)]


def build_defs(font_family: str) -> str:
    return f"""  <defs>
    <style type="text/css">
      text {{ font-family: {esc(font_family)}; }}
    </style>
    <filter id="node-shadow" x="-8%" y="-8%" width="118%" height="122%">
      <feDropShadow dx="0" dy="1.4" stdDeviation="1.8" flood-color="#0F172A" flood-opacity="0.10"/>
    </filter>
  </defs>"""


def compile_pathway(raw_ir: dict[str, Any], styles: dict[str, Any], font_family: str) -> tuple[str, dict[str, Any]]:
    font_family = (font_family or DEFAULT_FONT_STACK).replace('"', "'")
    ir = normalize_pathway_ir(raw_ir)

    preset_name = str(ir.get("preset", "Nature"))
    presets = styles.get("journal_presets", {})
    preset = presets.get(preset_name) or presets.get("Nature") or {}

    comp_styles = styles.get("compartment_styles", {})
    ent_styles = styles.get("entity_styles", {})
    int_styles = styles.get("interaction_styles", {})
    cmap = styles.get("expression_colormap", {})

    title_size = float(preset.get("title_size", 15.5))
    comp_label_size = float(preset.get("compartment_label_size", 11.5))
    node_title_size = float(preset.get("node_title_size", 11.0))
    node_sub_size = float(preset.get("node_subtitle_size", 9.0))
    edge_label_size = float(preset.get("edge_label_size", 9.0))
    legend_size = float(preset.get("legend_size", 9.5))

    species = str(ir.get("species", "human")).strip()
    data_enc = ir.get("data_encoding") or {}
    nodes: list[dict[str, Any]] = list(ir.get("nodes", []))
    edges: list[dict[str, Any]] = list(ir.get("edges", []))

    title = str(ir.get("title", "Biological Mechanism & Signaling Pathway"))
    subtitle = str(ir.get("subtitle", ""))
    lang_pref = str(ir.get("language", "")).strip().lower()
    if lang_pref not in ("zh", "en"):
        cjk_tot = count_cjk(title) + sum(count_cjk(str(n.get("label", ""))) for n in nodes)
        lang_pref = "zh" if (cjk_tot >= 4 or preset_name == "Academic_CJK") else "en"

    has_any_data_val = any(n.get("data_value") is not None for n in nodes)
    data_enabled = bool(data_enc.get("enabled", has_any_data_val)) and has_any_data_val
    vmin = float(data_enc.get("vmin", cmap.get("default_vmin", -2.0)))
    vmax = float(data_enc.get("vmax", cmap.get("default_vmax", 2.0)))
    metric_name = str(data_enc.get("metric_name", "log2FC"))

    raw_comps = ir.get("compartments") or []
    comp_list: list[dict[str, Any]] = []
    seen_comp_ids: set[str] = set()
    for c in raw_comps:
        cid = str(c["id"])
        if cid not in seen_comp_ids:
            seen_comp_ids.add(cid)
            comp_list.append(dict(c))
    for n in nodes:
        cid = str(n.get("compartment", "cytoplasm"))
        if cid not in seen_comp_ids:
            seen_comp_ids.add(cid)
            st = comp_styles.get(cid, {})
            lbl_key = "label_zh" if lang_pref == "zh" else "label_en"
            comp_list.append({"id": cid, "label": st.get(lbl_key) or st.get("label_en", cid.replace("_", " ").title())})
    if not comp_list:
        comp_list = [{"id": "cytoplasm", "label": "细胞质" if lang_pref == "zh" else "Cytoplasm"}]

    organelle_ids = {"mitochondria", "er_golgi", "endosome_lysosome"}
    has_cyto = any(c["id"] == "cytoplasm" for c in comp_list)
    band_comps: list[dict[str, Any]] = []
    nested_comps: list[dict[str, Any]] = []
    for c in comp_list:
        parent_id = c.get("parent_id")
        if parent_id or (c["id"] in organelle_ids and has_cyto):
            c = dict(c)
            c["parent_id"] = parent_id or "cytoplasm"
            nested_comps.append(c)
        else:
            band_comps.append(c)

    def band_sort_key(c: dict[str, Any]) -> tuple[int, int]:
        st = comp_styles.get(c["id"], {})
        return (int(st.get("band_order", 2)), comp_list.index(c) if c in comp_list else 99)

    band_comps.sort(key=band_sort_key)
    nested_parent_map = {c["id"]: c["parent_id"] for c in nested_comps}

    band_nodes: dict[str, list[dict[str, Any]]] = {c["id"]: [] for c in band_comps}
    for n in nodes:
        cid = str(n.get("compartment", band_comps[0]["id"]))
        target_band = nested_parent_map.get(cid, cid)
        if target_band not in band_nodes:
            target_band = band_comps[0]["id"]
        band_nodes[target_band].append(n)

    max_cols = 3
    for bn in band_nodes.values():
        if bn:
            max_cols = max(max_cols, max(int(n.get("col", i)) for i, n in enumerate(bn)) + 1)

    feedback_edges = [e for e in edges if str(e.get("interaction", "")).startswith("feedback_")]
    right_channel_w = 142.0 if feedback_edges else 34.0
    left_margin = 34.0
    label_strip_w = 132.0

    # Node sizing
    node_dims: dict[str, tuple[float, float]] = {}
    for n in nodes:
        nid = str(n["id"])
        etype = str(n.get("entity_type", "protein"))
        label = str(n.get("label", nid))
        sub = str(n.get("subtitle", ""))
        subunits = n.get("subunits") or []
        has_dv = data_enabled and (n.get("data_value") is not None)

        base_w = max(148.0, min(215.0, text_visual_width(label, node_title_size) + 48.0))
        if sub:
            base_w = max(base_w, min(215.0, text_visual_width(sub, node_sub_size) + 36.0))
        if subunits:
            chips_w = sum(text_visual_width(str(s), 8.4) + 18.0 for s in subunits) + 30.0
            base_w = max(base_w, min(230.0, chips_w))

        if etype == "receptor":
            base_w = max(154.0, min(195.0, base_w))
            base_h = 88.0
        elif etype == "complex" and subunits:
            base_h = 84.0 if has_dv else 72.0
        elif etype == "small_molecule":
            base_w = max(142.0, base_w)
            base_h = 56.0
        else:
            base_h = 64.0 if has_dv else (58.0 if sub else 48.0)
        node_dims[nid] = (round(base_w, 1), round(base_h, 1))

    col_slot_w = 246.0
    content_left = left_margin + label_strip_w + 18.0
    content_w = max(col_slot_w * max_cols, 760.0)
    canvas_w = max(
        float(preset.get("canvas_width_px", 1140)),
        math.ceil(content_left + content_w + right_channel_w + 20.0),
    )
    band_x = left_margin
    band_w = canvas_w - left_margin - right_channel_w
    usable_left = content_left
    usable_w = (band_x + band_w - 20.0) - usable_left

    header_h = 74.0
    cur_y = header_h + 8.0

    band_rects: dict[str, dict[str, float]] = {}
    node_pos: dict[str, dict[str, float]] = {}

    for comp in band_comps:
        cid = comp["id"]
        bn = band_nodes.get(cid, [])
        rows_map: dict[int, list[dict[str, Any]]] = {}
        for n in bn:
            rows_map.setdefault(int(n.get("row", 0)), []).append(n)
        sorted_rows = sorted(rows_map.keys()) if rows_map else [0]

        if cid == "plasma_membrane":
            band_h = 96.0
            by = cur_y
            band_rects[cid] = {"x": band_x, "y": by, "w": band_w, "h": band_h}
            for r in sorted_rows:
                r_nodes = sorted(rows_map.get(r, []), key=lambda x: int(x.get("col", 0)))
                for i, n in enumerate(r_nodes):
                    nid = str(n["id"])
                    nw, nh = node_dims[nid]
                    col = int(n.get("col", i))
                    cx = usable_left + (col + 0.5) * (usable_w / max_cols)
                    cy = by + band_h / 2.0
                    node_pos[nid] = {
                        "x": round(cx - nw / 2.0, 1),
                        "y": round(cy - nh / 2.0, 1),
                        "w": nw,
                        "h": nh,
                        "cx": round(cx, 1),
                        "cy": round(cy, 1),
                    }
            cur_y += band_h + 12.0
            continue

        top_pad = 30.0
        row_gap = 58.0
        bottom_pad = 38.0 if cid == "nucleus" else 28.0
        row_heights = {
            r: max((node_dims[str(n["id"])][1] for n in rows_map.get(r, [])), default=54.0)
            for r in sorted_rows
        }
        inner_h = sum(row_heights.values()) + max(0, len(sorted_rows) - 1) * row_gap
        band_h = max(112.0, top_pad + inner_h + bottom_pad)
        by = cur_y
        band_rects[cid] = {"x": band_x, "y": by, "w": band_w, "h": band_h}

        ry = by + top_pad
        for r in sorted_rows:
            rh = row_heights[r]
            r_nodes = sorted(rows_map.get(r, []), key=lambda x: int(x.get("col", 0)))
            used_cols: set[int] = set()
            for i, n in enumerate(r_nodes):
                nid = str(n["id"])
                nw, nh = node_dims[nid]
                col = int(n.get("col", i))
                while col in used_cols:
                    col += 1
                used_cols.add(col)
                denom = max(max_cols, max(used_cols) + 1)
                cx = usable_left + (col + 0.5) * (usable_w / denom)
                cy = ry + rh / 2.0
                node_pos[nid] = {
                    "x": round(cx - nw / 2.0, 1),
                    "y": round(cy - nh / 2.0, 1),
                    "w": nw,
                    "h": nh,
                    "cx": round(cx, 1),
                    "cy": round(cy, 1),
                }
            ry += rh + row_gap
        cur_y += band_h + 14.0

    nested_rects: dict[str, dict[str, float]] = {}
    for nc in nested_comps:
        ncid = nc["id"]
        members = [node_pos[str(n["id"])] for n in nodes if str(n.get("compartment")) == ncid and str(n["id"]) in node_pos]
        if members:
            min_x = min(m["x"] for m in members) - 18.0
            min_y = min(m["y"] for m in members) - 28.0
            max_x = max(m["x"] + m["w"] for m in members) + 18.0
            max_y = max(m["y"] + m["h"] for m in members) + 16.0
            nested_rects[ncid] = {
                "x": round(min_x, 1),
                "y": round(min_y, 1),
                "w": round(max_x - min_x, 1),
                "h": round(max_y - min_y, 1),
            }

    used_entities = list(dict.fromkeys(str(n.get("entity_type", "protein")) for n in nodes))
    used_interactions = list(dict.fromkeys(str(e.get("interaction", "activation")) for e in edges))

    # Pre-layout wrapping legend rows so legend NEVER overflows canvas_w
    leg_w = canvas_w - 2 * left_margin
    leg_lbl_key = "label_zh" if lang_pref == "zh" else "label_en"
    ent_placed: list[tuple[str, float, float, str]] = []
    ex_c, ey_row = left_margin + 16.0, 0.0
    for et in used_entities:
        est = ent_styles.get(et, {})
        elbl = str(est.get(leg_lbl_key) or est.get("label_en") or et.title())
        iw = max(120.0, text_visual_width(elbl, legend_size) + 42.0)
        if ex_c > left_margin + 16.0 and (ex_c + iw) > (left_margin + leg_w - 14.0):
            ex_c = left_margin + 16.0
            ey_row += 24.0
        ent_placed.append((et, ex_c, ey_row, elbl))
        ex_c += iw
    ent_rows_h = ey_row + 26.0

    int_placed: list[tuple[str, float, float, str]] = []
    ix_c, iy_row = left_margin + 16.0, 0.0
    for it in used_interactions:
        ist = int_styles.get(it, {})
        ilbl = str(ist.get(leg_lbl_key) or ist.get("label_en") or it.replace("_", " ").title())
        iw = max(130.0, text_visual_width(ilbl, legend_size) + 50.0)
        if ix_c > left_margin + 16.0 and (ix_c + iw) > (left_margin + leg_w - 14.0):
            ix_c = left_margin + 16.0
            iy_row += 24.0
        int_placed.append((it, ix_c, iy_row, ilbl))
        ix_c += iw
    int_rows_h = iy_row + 26.0

    legend_y = cur_y + 6.0
    legend_h = 34.0 + ent_rows_h + int_rows_h + (30.0 if data_enabled else 6.0)
    canvas_h = max(float(preset.get("min_canvas_height_px", 680)), math.ceil(legend_y + legend_h + 24.0))

    # --- SVG Assembly ---
    svg_parts: list[str] = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{int(canvas_w)}" height="{int(canvas_h)}" '
        f'viewBox="0 0 {int(canvas_w)} {int(canvas_h)}" font-family="{esc(font_family)}" '
        f'data-skill="biological-mechanism-pathway-skill" data-species="{esc(species)}" '
        f'data-preset="{esc(preset_name)}" data-language="{esc(lang_pref)}">',
        f'  <metadata><pathway-meta skill="biological-mechanism-pathway-skill" species="{esc(species)}" preset="{esc(preset_name)}" nodes="{len(nodes)}" edges="{len(edges)}"/></metadata>',
        build_defs(font_family),
    ]

    # 1. Layer: background
    bg_color = preset.get("background", "#FFFFFF")
    svg_parts.append('  <g id="layer-background">')
    svg_parts.append(f'    <rect id="canvas-bg" x="0" y="0" width="{int(canvas_w)}" height="{int(canvas_h)}" fill="{esc(bg_color)}"/>')
    svg_parts.append("  </g>")

    # 2. Layer: compartments
    svg_parts.append('  <g id="layer-compartments">')
    for comp in band_comps:
        cid = comp["id"]
        rect = band_rects[cid]
        st = comp_styles.get(cid, {})
        label = str(comp.get("label") or st.get(leg_lbl_key) or st.get("label_en") or cid.title())
        fill = st.get("fill", "#F8FAFC")
        stroke = st.get("stroke", "#CBD5E1")
        lcolor = st.get("label_color", "#334155")
        dash = st.get("stroke_dasharray", "")
        x, y, w, h = rect["x"], rect["y"], rect["w"], rect["h"]

        svg_parts.append(f'    <g id="compartment-{esc(cid)}" data-compartment-id="{esc(cid)}" data-bbox="{x},{y},{w},{h}">')
        if cid == "plasma_membrane":
            bilayer_top = y + 26.0
            bilayer_h = h - 52.0
            bilayer_bot = bilayer_top + bilayer_h
            svg_parts.append(
                f'      <rect id="compartment-{esc(cid)}-bg" x="{x}" y="{bilayer_top}" width="{w}" height="{bilayer_h}" '
                f'rx="8" fill="{esc(st.get("bilayer_fill", "#FCE3BE"))}" stroke="{esc(st.get("bilayer_stroke", "#C6711E"))}" stroke-width="1.4"/>'
            )
            px = x + 12.0
            while px <= x + w - 12.0:
                svg_parts.append(f'      <circle cx="{px:.1f}" cy="{bilayer_top:.1f}" r="4.2" fill="#F6C270" stroke="#B76A1A" stroke-width="0.9"/>')
                svg_parts.append(f'      <circle cx="{px:.1f}" cy="{bilayer_bot:.1f}" r="4.2" fill="#F6C270" stroke="#B76A1A" stroke-width="0.9"/>')
                px += 13.0
            svg_parts.append(
                f'      <rect x="{x + 10}" y="{y + h/2 - 16:.1f}" width="{label_strip_w - 10}" height="32" rx="6" '
                f'fill="#FFF8EB" stroke="#D9822B" stroke-width="1.1"/>'
            )
            lbl_lines = wrap_text(label, label_strip_w - 22, comp_label_size - 1.2, max_lines=2)
            start_ly = y + h / 2.0 - (len(lbl_lines) - 1) * 6.0 + 3.5
            for li, line in enumerate(lbl_lines):
                tid_attr = f' id="compartment-{esc(cid)}-label"' if li == 0 else ""
                svg_parts.append(
                    f'      <text{tid_attr} x="{x + 10 + (label_strip_w - 10)/2:.1f}" y="{start_ly + li * 12.0:.1f}" '
                    f'text-anchor="middle" font-family="{esc(font_family)}" font-size="{comp_label_size - 1.2:.1f}" font-weight="700" fill="{esc(lcolor)}">{esc(line)}</text>'
                )
        elif cid == "nucleus":
            svg_parts.append(f'      <rect id="compartment-{esc(cid)}-bg" x="{x}" y="{y}" width="{w}" height="{h}" rx="18" fill="{esc(fill)}" stroke="none"/>')
            outer_d = polyline_to_path_d(rounded_rect_pts(x, y, w, h, 18.0), dash or "7,4")
            inner_d = polyline_to_path_d(rounded_rect_pts(x + 5, y + 5, w - 10, h - 10, 14.0), "4,4")
            svg_parts.append(f'      <path d="{outer_d}" fill="none" stroke="{esc(stroke)}" stroke-width="2.0" stroke-linecap="round"/>')
            svg_parts.append(f'      <path d="{inner_d}" fill="none" stroke="{esc(stroke)}" stroke-width="1.0" stroke-opacity="0.55" stroke-linecap="round"/>')
            if any(str(n.get("compartment")) == "nucleus" and str(n.get("entity_type")) == "gene" for n in nodes):
                dna_y = y + h - 18.0
                svg_parts.append(f'      <line x1="{usable_left}" y1="{dna_y:.1f}" x2="{x + w - 28:.1f}" y2="{dna_y:.1f}" stroke="#6D56A6" stroke-width="2.0" stroke-opacity="0.45"/>')
                dna_d = polyline_to_path_d([(usable_left, dna_y + 4.0), (x + w - 28.0, dna_y + 4.0)], "3,3")
                svg_parts.append(f'      <path d="{dna_d}" fill="none" stroke="#6D56A6" stroke-width="1.2" stroke-opacity="0.45"/>')
                dna_lbl = "DNA / 染色质启动子区" if lang_pref == "zh" else "DNA / Chromatin Promoter Region"
                svg_parts.append(f'      <text x="{usable_left + 4:.1f}" y="{dna_y - 4:.1f}" font-family="{esc(font_family)}" font-size="8.2" font-style="italic" fill="#5B4494">{esc(dna_lbl)}</text>')
            lbl_lines = wrap_text(label, label_strip_w - 18, comp_label_size, max_lines=2)
            for li, line in enumerate(lbl_lines):
                tid_attr = f' id="compartment-{esc(cid)}-label"' if li == 0 else ""
                svg_parts.append(f'      <text{tid_attr} x="{x + 16}" y="{y + 24 + li * 14:.1f}" font-family="{esc(font_family)}" font-size="{comp_label_size:.1f}" font-weight="700" fill="{esc(lcolor)}">{esc(line)}</text>')
        else:
            svg_parts.append(
                f'      <rect id="compartment-{esc(cid)}-bg" x="{x}" y="{y}" width="{w}" height="{h}" rx="12" '
                f'fill="{esc(fill)}" stroke="{"none" if dash else esc(stroke)}" stroke-width="1.3"/>'
            )
            if dash:
                c_d = polyline_to_path_d(rounded_rect_pts(x, y, w, h, 12.0), dash)
                svg_parts.append(f'      <path d="{c_d}" fill="none" stroke="{esc(stroke)}" stroke-width="1.3" stroke-linecap="round"/>')
            lbl_lines = wrap_text(label, label_strip_w - 16, comp_label_size, max_lines=2)
            for li, line in enumerate(lbl_lines):
                tid_attr = f' id="compartment-{esc(cid)}-label"' if li == 0 else ""
                svg_parts.append(f'      <text{tid_attr} x="{x + 14}" y="{y + 22 + li * 14:.1f}" font-family="{esc(font_family)}" font-size="{comp_label_size:.1f}" font-weight="700" fill="{esc(lcolor)}">{esc(line)}</text>')
        svg_parts.append("    </g>")

    for nc in nested_comps:
        ncid = nc["id"]
        if ncid not in nested_rects:
            continue
        r = nested_rects[ncid]
        st = comp_styles.get(ncid, {})
        label = str(nc.get("label") or st.get(leg_lbl_key) or st.get("label_en") or ncid.title())
        x, y, w, h = r["x"], r["y"], r["w"], r["h"]
        svg_parts.append(f'    <g id="compartment-{esc(ncid)}" data-compartment-id="{esc(ncid)}" data-parent="{esc(nc.get("parent_id", "cytoplasm"))}" data-bbox="{x},{y},{w},{h}">')
        svg_parts.append(f'      <rect id="compartment-{esc(ncid)}-bg" x="{x}" y="{y}" width="{w}" height="{h}" rx="16" fill="{esc(st.get("fill", "#FFF3E8"))}" stroke="{esc(st.get("stroke", "#D96B27"))}" stroke-width="1.6"/>')
        if ncid == "mitochondria":
            in_d = polyline_to_path_d(rounded_rect_pts(x + 5, y + 5, w - 10, h - 10, 12.0), "5,3")
            svg_parts.append(f'      <path d="{in_d}" fill="none" stroke="{esc(st.get("inner_stroke", "#E89A63"))}" stroke-width="1.1" stroke-linecap="round"/>')
        svg_parts.append(f'      <text id="compartment-{esc(ncid)}-label" x="{x + 12}" y="{y + 16}" font-family="{esc(font_family)}" font-size="{comp_label_size - 1.2:.1f}" font-weight="700" fill="{esc(st.get("label_color", "#8C3B0B"))}">{esc(label)}</text>')
        svg_parts.append("    </g>")
    svg_parts.append("  </g>")

    # Pre-scan edge port buckets so multiple edges targeting the same node face never overlap
    in_edge_buckets: dict[tuple[str, str], list[int]] = defaultdict(list)
    edge_target_sides: list[str] = []
    for e_idx, edge in enumerate(edges):
        src_id, tgt_id = str(edge.get("source", "")), str(edge.get("target", ""))
        inter = str(edge.get("interaction", "activation"))
        if src_id not in node_pos or tgt_id not in node_pos:
            edge_target_sides.append("top")
            continue
        sp, tp = node_pos[src_id], node_pos[tgt_id]
        dx, dy = tp["cx"] - sp["cx"], tp["cy"] - sp["cy"]
        if inter.startswith("feedback_"):
            side = "top"
        elif abs(dy) < 28.0:
            side = "left" if dx >= 0 else "right"
        else:
            side = "top" if dy > 0 else "bottom"
        edge_target_sides.append(side)
        in_edge_buckets[(tgt_id, side)].append(e_idx)

    def target_spread(tgt_id: str, side: str, e_idx: int) -> float:
        b = in_edge_buckets.get((tgt_id, side), [])
        n = len(b)
        if n <= 1:
            return 0.0
        pos = b.index(e_idx)
        span = min(0.50, 0.24 * (n - 1))
        return -span / 2.0 + (span * pos / (n - 1))

    node_obstacles = [
        (p["x"] - 4.0, p["y"] - 4.0, p["x"] + p["w"] + 4.0, p["y"] + p["h"] + 4.0)
        for p in node_pos.values()
    ]
    placed_pills: list[tuple[float, float, float, float]] = []

    # 3. Layer: edges (explicit dashed subpaths + shared-port spreading + vector glyphs + collision-free pills)
    svg_parts.append('  <g id="layer-edges">')
    feedback_lane = 0
    for e_idx, edge in enumerate(edges):
        eid = str(edge.get("id", f"e{e_idx + 1}"))
        src_id = str(edge.get("source", ""))
        tgt_id = str(edge.get("target", ""))
        if src_id not in node_pos or tgt_id not in node_pos:
            continue
        sp = node_pos[src_id]
        tp = node_pos[tgt_id]
        inter = str(edge.get("interaction", "activation"))
        verif = str(edge.get("verification", "uncertain" if inter == "uncertain" else "verified"))
        ist = int_styles.get(inter, int_styles.get("activation", {}))
        stroke = ist.get("stroke", "#0072B2")
        sw = float(ist.get("stroke_width", 2.0))
        dash = ist.get("dasharray", "")
        if verif == "uncertain" and not dash:
            dash = "3,3"
        m_end = ist.get("marker_end", "arrow-activate")
        m_start = ist.get("marker_start", "")
        badge = str(edge.get("badge") if edge.get("badge") is not None else ist.get("badge", ""))
        elabel = str(edge.get("label", ""))
        srefs = ";".join(normalize_source_refs(edge.get("source_ref") or edge.get("source_refs")))

        dx = tp["cx"] - sp["cx"]
        dy = tp["cy"] - sp["cy"]
        tside = edge_target_sides[e_idx]
        spread = target_spread(tgt_id, tside, e_idx)
        trim_end = 5.5 if m_end.startswith("arrow-") else 0.0

        if inter.startswith("feedback_"):
            ch_x = band_x + band_w + 34.0 + feedback_lane * 28.0
            top_lane_y = tp["y"] - 18.0 - feedback_lane * 10.0
            feedback_lane += 1
            x1, y1 = sp["x"] + sp["w"], sp["cy"]
            x2 = tp["cx"] + (spread * tp["w"] if spread != 0.0 else tp["w"] * 0.24)
            y2 = tp["y"] - 3.0
            pts: list[tuple[float, float]] = [(x1, y1), (ch_x - 10.0, y1)]
            pts.extend(sample_quad((ch_x - 10.0, y1), (ch_x, y1), (ch_x, y1 - 10.0)))
            pts.append((ch_x, top_lane_y + 10.0))
            pts.extend(sample_quad((ch_x, top_lane_y + 10.0), (ch_x, top_lane_y), (ch_x - 10.0, top_lane_y)))
            pts.append((x2 + 10.0, top_lane_y))
            pts.extend(sample_quad((x2 + 10.0, top_lane_y), (x2, top_lane_y), (x2, top_lane_y + 10.0)))
            pts.append((x2, y2 - trim_end))
            d_path = polyline_to_path_d(pts, dash)
            start_angle = 0.0
            end_angle = math.pi / 2.0
            lx = min(ch_x, canvas_w - 58.0)
            ly = (y1 + top_lane_y) / 2.0
            label_anchor = "middle"
        elif abs(dy) < 28.0:
            y_off = spread * tp["h"]
            if dx >= 0:
                x1, y1 = sp["x"] + sp["w"], sp["cy"]
                x2, y2 = tp["x"] - 3.0, tp["cy"] + y_off
                start_angle = 0.0
                end_angle = 0.0
                end_x = x2 - trim_end
            else:
                x1, y1 = sp["x"], sp["cy"]
                x2, y2 = tp["x"] + tp["w"] + 3.0, tp["cy"] + y_off
                start_angle = math.pi
                end_angle = math.pi
                end_x = x2 + trim_end
            d_path = polyline_to_path_d([(x1, y1), (end_x, y2)], dash)
            lx, ly = (x1 + x2) / 2.0, (y1 + y2) / 2.0 - 12.0
            label_anchor = "middle"
        else:
            x_off = spread * tp["w"]
            if dy > 0:
                x1 = sp["cx"] + max(-sp["w"] * 0.25, min(sp["w"] * 0.25, dx * 0.14))
                y1 = sp["y"] + sp["h"]
                x2 = tp["cx"] - max(-tp["w"] * 0.25, min(tp["w"] * 0.25, dx * 0.14)) + x_off
                y2 = tp["y"] - 3.0
                end_y = y2 - trim_end
            else:
                x1 = sp["cx"] + max(-sp["w"] * 0.25, min(sp["w"] * 0.25, dx * 0.14))
                y1 = sp["y"]
                x2 = tp["cx"] - max(-tp["w"] * 0.25, min(tp["w"] * 0.25, dx * 0.14)) + x_off
                y2 = tp["y"] + tp["h"] + 3.0
                end_y = y2 + trim_end
            cy1 = y1 + (y2 - y1) * 0.45
            cy2 = y2 - (y2 - y1) * 0.45

            # Obstacle-aware edge routing: test direct Bezier vs left/right gutter detours against non-endpoint nodes
            other_obs = [
                (p["x"] - 3.0, p["y"] - 3.0, p["x"] + p["w"] + 3.0, p["y"] + p["h"] + 3.0)
                for nid_o, p in node_pos.items()
                if nid_o not in (src_id, tgt_id)
            ]

            def _hits_obs(pts_cand: list[tuple[float, float]]) -> int:
                hits = 0
                for px_c, py_c in pts_cand[2:-2]:
                    for ox1, oy1, ox2, oy2 in other_obs:
                        if ox1 <= px_c <= ox2 and oy1 <= py_c <= oy2:
                            hits += 1
                            break
                return hits

            direct_pts = sample_cubic((x1, y1), (x1, cy1), (x2, cy2), (x2, end_y), n=28)
            chosen_pts = direct_pts
            used_detour = False
            if _hits_obs(direct_pts) > 0:
                sgn_y = 1.0 if dy > 0 else -1.0
                mid_y1 = y1 + sgn_y * 16.0
                mid_y2 = end_y - sgn_y * 16.0
                detour_cands = []
                for gx in (
                    min(sp["x"], tp["x"]) - 28.0,
                    max(sp["x"] + sp["w"], tp["x"] + tp["w"]) + 28.0,
                    (sp["cx"] + tp["cx"]) / 2.0 - 95.0,
                    (sp["cx"] + tp["cx"]) / 2.0 + 95.0,
                ):
                    if gx < usable_left - 18.0 or gx > band_x + band_w - 14.0:
                        continue
                    dp: list[tuple[float, float]] = [(x1, y1), (x1, mid_y1), (gx, mid_y1), (gx, mid_y2), (x2, mid_y2), (x2, end_y)]
                    # Densify for obstacle check
                    dense: list[tuple[float, float]] = []
                    for k in range(len(dp) - 1):
                        ax_s, ay_s = dp[k]
                        bx_s, by_s = dp[k + 1]
                        for s_i in range(6):
                            t_s = s_i / 6.0
                            dense.append((ax_s + (bx_s - ax_s) * t_s, ay_s + (by_s - ay_s) * t_s))
                    dense.append(dp[-1])
                    path_len = sum(math.hypot(dp[k + 1][0] - dp[k][0], dp[k + 1][1] - dp[k][1]) for k in range(len(dp) - 1))
                    detour_cands.append((_hits_obs(dense), path_len, dp, gx))
                if detour_cands:
                    best_det = min(detour_cands, key=lambda t: (t[0], t[1]))
                    if best_det[0] < _hits_obs(direct_pts):
                        chosen_pts = best_det[2]
                        used_detour = True
                        lx = best_det[3]
                        ly = (y1 + y2) / 2.0

            if used_detour:
                d_path = polyline_to_path_d(chosen_pts, dash)
                start_angle = math.atan2(dy, 0.0)
                end_angle = math.pi / 2.0 if dy > 0 else -math.pi / 2.0
            else:
                if dash:
                    d_path = polyline_to_path_d(direct_pts, dash)
                else:
                    d_path = f"M {x1:.1f} {y1:.1f} C {x1:.1f} {cy1:.1f}, {x2:.1f} {cy2:.1f}, {x2:.1f} {end_y:.1f}"
                start_angle = math.atan2(cy1 - y1, 0.0)
                end_angle = math.atan2(y2 - cy2, 0.0)
                lx = (x1 + x2) / 2.0
                ly = (y1 + y2) / 2.0
            label_anchor = "middle"

        dash_attr = f' data-dasharray="{esc(dash)}"' if dash else ""
        svg_parts.append(
            f'    <g id="edge-{esc(eid)}" data-edge-id="{esc(eid)}" data-source="{esc(src_id)}" '
            f'data-target="{esc(tgt_id)}" data-interaction="{esc(inter)}" '
            f'data-verification="{esc(verif)}" data-marker-end="{esc(m_end)}" '
            f'data-source-ref="{esc(srefs)}">'
        )
        svg_parts.append(
            f'      <path id="edge-{esc(eid)}-path" d="{d_path}" fill="none" stroke="{esc(stroke)}" '
            f'stroke-width="{sw:.1f}" stroke-linecap="round"{dash_attr}/>'
        )
        if m_start:
            svg_parts.append(render_endpoint_glyph(m_start, x1, y1, start_angle + math.pi, stroke))
        if m_end:
            svg_parts.append(render_endpoint_glyph(m_end, x2, y2, end_angle, stroke))

        if badge:
            bfill = ist.get("badge_fill", "#FFFFFF")
            bstroke = ist.get("badge_stroke", stroke)
            bw = max(21.0, text_visual_width(badge, 8.2) + 10.0)
            bx = max(10.0, min(canvas_w - bw - 10.0, lx - bw / 2.0))
            by_b = ly - 17.0 if elabel else ly - 8.5
            svg_parts.append(
                f'      <rect x="{bx:.1f}" y="{by_b:.1f}" width="{bw:.1f}" height="16" rx="8" '
                f'fill="{esc(bfill)}" stroke="{esc(bstroke)}" stroke-width="1.2"/>'
            )
            svg_parts.append(
                f'      <text x="{bx + bw/2:.1f}" y="{by_b + 11.2:.1f}" text-anchor="middle" '
                f'font-family="{esc(font_family)}" font-size="8.2" font-weight="700" fill="{esc(bstroke)}">{esc(badge)}</text>'
            )
            ly_text = by_b + 26.5 if elabel else ly
        else:
            ly_text = ly

        if elabel:
            svg_parts.extend(
                render_label_pill(
                    elabel, lx, ly_text, edge_label_size, font_family, canvas_w,
                    node_obstacles, placed_pills, label_anchor, f"edge-{eid}-label"
                )
            )
        svg_parts.append("    </g>")
    svg_parts.append("  </g>")

    # 4. Layer: nodes
    svg_parts.append('  <g id="layer-nodes">')
    for n in nodes:
        nid = str(n["id"])
        pos = node_pos[nid]
        x, y, w, h, cx, cy = pos["x"], pos["y"], pos["w"], pos["h"], pos["cx"], pos["cy"]
        etype = str(n.get("entity_type", "protein"))
        est = ent_styles.get(etype, ent_styles.get("protein", {}))
        label = str(n.get("label", nid))
        sub = str(n.get("subtitle", ""))
        subunits = n.get("subunits") or []
        ptm_badges = n.get("ptm_badges") or []
        dval = n.get("data_value")
        sig = str(n.get("sig", ""))
        comp_id = str(n.get("compartment", "cytoplasm"))
        srefs = ";".join(normalize_source_refs(n.get("source_ref") or n.get("source_refs")))

        fill = est.get("fill", "#E8F1FA")
        stroke = est.get("stroke", "#0072B2")
        tcolor = est.get("text_color", "#0B2545")
        fstyle = "italic" if etype == "gene" else est.get("font_style", "normal")
        expr_hex = map_expression_color(float(dval), vmin, vmax, cmap) if (data_enabled and dval is not None) else ""

        svg_parts.append(
            f'    <g id="node-{esc(nid)}" data-node-id="{esc(nid)}" data-entity-type="{esc(etype)}" '
            f'data-compartment="{esc(comp_id)}" data-bbox="{x},{y},{w},{h}" '
            f'data-data-value="{esc("" if dval is None else dval)}" data-source-ref="{esc(srefs)}" filter="url(#node-shadow)">'
        )

        if etype == "receptor":
            dome_w = w * 0.56
            dome_x = cx - dome_w / 2.0
            svg_parts.append(
                f'      <path id="node-{esc(nid)}-shape" '
                f'd="M {dome_x:.1f} {y + 18:.1f} C {dome_x:.1f} {y:.1f}, {dome_x + dome_w:.1f} {y:.1f}, {dome_x + dome_w:.1f} {y + 18:.1f} '
                f'L {x + w - 16:.1f} {y + 28:.1f} L {x + w - 16:.1f} {y + h - 22:.1f} '
                f'Q {x + w - 16:.1f} {y + h:.1f} {x + w - 34:.1f} {y + h:.1f} '
                f'L {x + 34:.1f} {y + h:.1f} Q {x + 16:.1f} {y + h:.1f} {x + 16:.1f} {y + h - 22:.1f} '
                f'L {x + 16:.1f} {y + 28:.1f} Z" fill="{esc(fill)}" stroke="{esc(stroke)}" stroke-width="2.0"/>'
            )
            svg_parts.append(f'      <line x1="{x + 22:.1f}" y1="{y + 26:.1f}" x2="{x + 22:.1f}" y2="{y + h - 24:.1f}" stroke="{esc(stroke)}" stroke-width="1.2" stroke-opacity="0.45"/>')
            svg_parts.append(f'      <line x1="{x + w - 22:.1f}" y1="{y + 26:.1f}" x2="{x + w - 22:.1f}" y2="{y + h - 24:.1f}" stroke="{esc(stroke)}" stroke-width="1.2" stroke-opacity="0.45"/>')
        elif etype == "gene":
            ch = 9.0
            pts = (
                f"{x + ch:.1f},{y:.1f} {x + w - ch:.1f},{y:.1f} {x + w:.1f},{y + ch:.1f} "
                f"{x + w:.1f},{y + h - ch:.1f} {x + w - ch:.1f},{y + h:.1f} {x + ch:.1f},{y + h:.1f} "
                f"{x:.1f},{y + h - ch:.1f} {x:.1f},{y + ch:.1f}"
            )
            svg_parts.append(f'      <polygon id="node-{esc(nid)}-shape" points="{pts}" fill="{esc(fill)}" stroke="{esc(stroke)}" stroke-width="1.8"/>')
        elif etype == "complex":
            svg_parts.append(f'      <rect id="node-{esc(nid)}-shape" x="{x}" y="{y}" width="{w}" height="{h}" rx="12" fill="{esc(fill)}" stroke="{esc(stroke)}" stroke-width="2.0"/>')
            svg_parts.append(f'      <rect x="{x + 3.5:.1f}" y="{y + 3.5:.1f}" width="{w - 7:.1f}" height="{h - 7:.1f}" rx="9" fill="none" stroke="{esc(stroke)}" stroke-width="0.9" stroke-opacity="0.65"/>')
        elif etype == "small_molecule":
            dx_h = 15.0
            pts = f"{x + dx_h:.1f},{y:.1f} {x + w - dx_h:.1f},{y:.1f} {x + w:.1f},{cy:.1f} {x + w - dx_h:.1f},{y + h:.1f} {x + dx_h:.1f},{y + h:.1f} {x:.1f},{cy:.1f}"
            svg_parts.append(f'      <polygon id="node-{esc(nid)}-shape" points="{pts}" fill="{esc(fill)}" stroke="{esc(stroke)}" stroke-width="1.8"/>')
        elif etype == "rna":
            sk = 12.0
            pts = f"{x + sk:.1f},{y:.1f} {x + w:.1f},{y:.1f} {x + w - sk:.1f},{y + h:.1f} {x:.1f},{y + h:.1f}"
            svg_parts.append(f'      <polygon id="node-{esc(nid)}-shape" points="{pts}" fill="{esc(fill)}" stroke="{esc(stroke)}" stroke-width="1.7"/>')
        elif etype == "cell_type":
            svg_parts.append(f'      <ellipse id="node-{esc(nid)}-shape" cx="{cx:.1f}" cy="{cy:.1f}" rx="{w/2:.1f}" ry="{h/2:.1f}" fill="{esc(fill)}" stroke="{esc(stroke)}" stroke-width="1.8"/>')
        elif etype == "process":
            svg_parts.append(f'      <rect id="node-{esc(nid)}-shape" x="{x}" y="{y}" width="{w}" height="{h}" rx="{h/2:.1f}" fill="{esc(fill)}" stroke="{esc(stroke)}" stroke-width="2.0"/>')
        else:
            svg_parts.append(f'      <rect id="node-{esc(nid)}-shape" x="{x}" y="{y}" width="{w}" height="{h}" rx="10" fill="{esc(fill)}" stroke="{esc(stroke)}" stroke-width="1.8"/>')

        title_lines = wrap_text(label, w - 26.0, node_title_size, max_lines=2)
        if etype == "complex" and subunits:
            ty = y + 21.0
            for li, tl in enumerate(title_lines):
                tid_attr = f' id="node-{esc(nid)}-title"' if li == 0 else ""
                svg_parts.append(
                    f'      <text{tid_attr} x="{cx:.1f}" y="{ty + li * 13:.1f}" text-anchor="middle" '
                    f'font-family="{esc(font_family)}" font-size="{node_title_size:.1f}" font-weight="700" font-style="{fstyle}" fill="{esc(tcolor)}">{esc(tl)}</text>'
                )
            chip_widths = [max(36.0, text_visual_width(str(su), 8.4) + 12.0) for su in subunits]
            total_cw = sum(chip_widths) + max(0, len(subunits) - 1) * 6.0
            sx = cx - total_cw / 2.0
            sy = y + 32.0
            for su, cw in zip(subunits, chip_widths):
                svg_parts.append(f'      <rect x="{sx:.1f}" y="{sy:.1f}" width="{cw:.1f}" height="17" rx="5" fill="#FFFFFF" stroke="{esc(stroke)}" stroke-width="1.0"/>')
                svg_parts.append(f'      <text x="{sx + cw/2:.1f}" y="{sy + 11.8:.1f}" text-anchor="middle" font-family="{esc(font_family)}" font-size="8.4" font-weight="600" fill="{esc(tcolor)}">{esc(su)}</text>')
                sx += cw + 6.0
        else:
            ty = (cy - 5.0 if sub else cy + 4.0) - (len(title_lines) - 1) * 6.0
            if expr_hex and etype != "receptor":
                ty -= 6.0
            for li, tl in enumerate(title_lines):
                tid_attr = f' id="node-{esc(nid)}-title"' if li == 0 else ""
                svg_parts.append(
                    f'      <text{tid_attr} x="{cx:.1f}" y="{ty + li * 13:.1f}" text-anchor="middle" '
                    f'font-family="{esc(font_family)}" font-size="{node_title_size:.1f}" font-weight="700" font-style="{fstyle}" fill="{esc(tcolor)}">{esc(tl)}</text>'
                )
            if sub:
                sub_lines = wrap_text(sub, w - 24.0, node_sub_size, max_lines=1)
                sy = ty + len(title_lines) * 13.0 + 1.0
                svg_parts.append(f'      <text id="node-{esc(nid)}-subtitle" x="{cx:.1f}" y="{sy:.1f}" text-anchor="middle" font-family="{esc(font_family)}" font-size="{node_sub_size:.1f}" fill="#475569">{esc(sub_lines[0])}</text>')

        if expr_hex:
            val_txt = f"{float(dval):+.1f}{sig}"
            pill_w = max(46.0, text_visual_width(val_txt, 8.2) + 12.0)
            pill_x = cx - pill_w / 2.0
            pill_y = y + h - 19.0
            pill_fg = contrast_text_color(expr_hex)
            svg_parts.append(
                f'      <rect id="node-{esc(nid)}-expr" x="{pill_x:.1f}" y="{pill_y:.1f}" '
                f'width="{pill_w:.1f}" height="15" rx="7.5" fill="{esc(expr_hex)}" stroke="#334155" stroke-width="0.8"/>'
            )
            svg_parts.append(
                f'      <text x="{pill_x + pill_w/2:.1f}" y="{pill_y + 10.6:.1f}" text-anchor="middle" '
                f'font-family="{esc(font_family)}" font-size="8.0" font-weight="700" fill="{esc(pill_fg)}">{esc(val_txt)}</text>'
            )

        for pi, ptm in enumerate(ptm_badges):
            p_txt = str(ptm).strip()
            pfill, pstroke, pfg = PTM_COLORS.get(p_txt, ("#FFF3CD", "#B7791F", "#7A4B00"))
            px = x + w - 8.0 - pi * 20.0
            py = y + (10.0 if etype == "receptor" else 2.0)
            svg_parts.append(f'      <circle cx="{px:.1f}" cy="{py:.1f}" r="9.5" fill="{pfill}" stroke="{pstroke}" stroke-width="1.3"/>')
            svg_parts.append(f'      <text x="{px:.1f}" y="{py + 3.2:.1f}" text-anchor="middle" font-family="{esc(font_family)}" font-size="8.0" font-weight="700" fill="{pfg}">{esc(p_txt)}</text>')

        svg_parts.append("    </g>")
    svg_parts.append("  </g>")

    # 5. Layer: annotations
    svg_parts.append('  <g id="layer-annotations">')
    svg_parts.append(f'    <text id="fig-title" x="{band_x}" y="30" font-family="{esc(font_family)}" font-size="{title_size:.1f}" font-weight="700" fill="#0F172A">{esc(title)}</text>')
    if subtitle:
        svg_parts.append(f'    <text id="fig-subtitle" x="{band_x}" y="50" font-family="{esc(font_family)}" font-size="10.2" fill="#475569">{esc(subtitle)}</text>')
    sp_text = (
        f"物种: {species} | 基因: 斜体 | 蛋白: 正体"
        if lang_pref == "zh"
        else f"Species: {species.capitalize()} | Gene: italic | Protein: upright"
    )
    sp_w = text_visual_width(sp_text, 8.8) + 18.0
    sp_x = canvas_w - 28.0 - sp_w
    svg_parts.append(f'    <rect x="{sp_x:.1f}" y="14" width="{sp_w:.1f}" height="22" rx="11" fill="#F1F5F9" stroke="#CBD5E1" stroke-width="1.0"/>')
    svg_parts.append(f'    <text id="species-badge" x="{sp_x + sp_w/2:.1f}" y="28.5" text-anchor="middle" font-family="{esc(font_family)}" font-size="8.8" font-weight="600" fill="#334155">{esc(sp_text)}</text>')
    svg_parts.append("  </g>")

    # 6. Layer: legend (wrapping rows, explicit dashed lines + vector arrowheads/T-bars, bilingual)
    svg_parts.append('  <g id="layer-legend">')
    svg_parts.append(f'    <rect id="legend-box" x="{left_margin}" y="{legend_y:.1f}" width="{leg_w:.1f}" height="{legend_h:.1f}" rx="10" fill="#F8FAFC" stroke="#CBD5E1" stroke-width="1.2"/>')
    leg_hdr = (
        "图例（与正图实体、交互语义及表达色阶实时同步）"
        if lang_pref == "zh"
        else "Legend (Synced with Rendered Entities, Interactions &amp; Data Encoding)"
    )
    svg_parts.append(f'    <text x="{left_margin + 14}" y="{legend_y + 20:.1f}" font-family="{esc(font_family)}" font-size="{legend_size + 0.5:.1f}" font-weight="700" fill="#0F172A">{leg_hdr}</text>')

    ent_base_y = legend_y + 42.0
    for et, ex, ey_off, elbl in ent_placed:
        ey = ent_base_y + ey_off
        est = ent_styles.get(et, {})
        fill = est.get("fill", "#E8F1FA")
        stroke = est.get("stroke", "#0072B2")
        svg_parts.append(f'    <g data-legend-entity="{esc(et)}">')
        if et == "gene":
            svg_parts.append(f'      <polygon points="{ex+3:.1f},{ey-7:.1f} {ex+17:.1f},{ey-7:.1f} {ex+20:.1f},{ey-4:.1f} {ex+20:.1f},{ey+4:.1f} {ex+17:.1f},{ey+7:.1f} {ex+3:.1f},{ey+7:.1f} {ex:.1f},{ey+4:.1f} {ex:.1f},{ey-4:.1f}" fill="{esc(fill)}" stroke="{esc(stroke)}" stroke-width="1.3"/>')
        elif et == "small_molecule":
            svg_parts.append(f'      <polygon points="{ex+4:.1f},{ey-7:.1f} {ex+16:.1f},{ey-7:.1f} {ex+20:.1f},{ey:.1f} {ex+16:.1f},{ey+7:.1f} {ex+4:.1f},{ey+7:.1f} {ex:.1f},{ey:.1f}" fill="{esc(fill)}" stroke="{esc(stroke)}" stroke-width="1.3"/>')
        elif et == "process":
            svg_parts.append(f'      <rect x="{ex:.1f}" y="{ey-7:.1f}" width="20" height="14" rx="7" fill="{esc(fill)}" stroke="{esc(stroke)}" stroke-width="1.3"/>')
        elif et == "cell_type":
            svg_parts.append(f'      <ellipse cx="{ex+10:.1f}" cy="{ey:.1f}" rx="10" ry="7" fill="{esc(fill)}" stroke="{esc(stroke)}" stroke-width="1.3"/>')
        else:
            svg_parts.append(f'      <rect x="{ex:.1f}" y="{ey-7:.1f}" width="20" height="14" rx="4" fill="{esc(fill)}" stroke="{esc(stroke)}" stroke-width="1.3"/>')
        fstyle = ' font-style="italic"' if et == "gene" else ""
        svg_parts.append(f'      <text x="{ex + 26:.1f}" y="{ey + 3.5:.1f}" font-family="{esc(font_family)}" font-size="{legend_size:.1f}"{fstyle} fill="#1E293B">{esc(elbl)}</text>')
        svg_parts.append("    </g>")

    int_base_y = ent_base_y + ent_rows_h
    for it, ix, iy_off, ilbl in int_placed:
        iy = int_base_y + iy_off
        ist = int_styles.get(it, {})
        stroke = ist.get("stroke", "#0072B2")
        dash = ist.get("dasharray", "")
        m_end = ist.get("marker_end", "arrow-activate")
        m_start = ist.get("marker_start", "")
        end_x = ix + 24.0 if m_end.startswith("arrow-") else ix + 28.0
        l_d = polyline_to_path_d([(ix, iy), (end_x, iy)], dash)
        svg_parts.append(f'    <g data-legend-interaction="{esc(it)}">')
        svg_parts.append(f'      <path d="{l_d}" fill="none" stroke="{esc(stroke)}" stroke-width="2.0" stroke-linecap="round"/>')
        if m_start:
            svg_parts.append(render_endpoint_glyph(m_start, ix, iy, math.pi, stroke))
        if m_end:
            svg_parts.append(render_endpoint_glyph(m_end, ix + 28.0, iy, 0.0, stroke))
        svg_parts.append(f'      <text x="{ix + 36:.1f}" y="{iy + 3.5:.1f}" font-family="{esc(font_family)}" font-size="{legend_size:.1f}" fill="#1E293B">{esc(ilbl)}</text>')
        svg_parts.append("    </g>")

    if data_enabled:
        cy_bar = int_base_y + int_rows_h + 4.0
        bx = left_margin + 16.0
        svg_parts.append('    <g id="legend-expression-colorbar" data-legend-colorbar="true">')
        cb_lbl = f"定量色阶 ({metric_name}):" if lang_pref == "zh" else f"Data Encoding ({metric_name}):"
        svg_parts.append(f'      <text x="{bx:.1f}" y="{cy_bar + 4:.1f}" font-family="{esc(font_family)}" font-size="{legend_size:.1f}" font-weight="700" fill="#1E293B">{esc(cb_lbl)}</text>')
        bar_x = bx + text_visual_width(cb_lbl, legend_size) + 16.0
        svg_parts.append(f'      <text x="{bar_x:.1f}" y="{cy_bar + 4:.1f}" font-family="{esc(font_family)}" font-size="8.8" font-weight="700" fill="#2166AC">{vmin:+.1f}</text>')
        grad_x = bar_x + 28.0
        bar_w = 147.0
        steps = 21
        sw_step = bar_w / steps
        for s in range(steps):
            val_s = vmin + (vmax - vmin) * (s / (steps - 1))
            hx_s = map_expression_color(val_s, vmin, vmax, cmap)
            svg_parts.append(f'      <rect x="{grad_x + s * sw_step:.2f}" y="{cy_bar - 6:.1f}" width="{sw_step + 0.4:.2f}" height="12" fill="{hx_s}"/>')
        svg_parts.append(f'      <rect x="{grad_x:.1f}" y="{cy_bar - 6:.1f}" width="{bar_w:.1f}" height="12" rx="2" fill="none" stroke="#64748B" stroke-width="0.9"/>')
        svg_parts.append(f'      <text x="{grad_x + bar_w + 6:.1f}" y="{cy_bar + 4:.1f}" font-family="{esc(font_family)}" font-size="8.8" font-weight="700" fill="#B2182B">{vmax:+.1f}</text>')
        sig_note = (
            "显著性: * p<0.05, ** p<0.01, *** p<0.001 | PTM 徽标: P (磷酸化), Ub (泛素化)"
            if lang_pref == "zh"
            else "Significance: * p<0.05, ** p<0.01, *** p<0.001 | PTM badges: P (Phosphorylation), Ub (Ubiquitination)"
        )
        svg_parts.append(f'      <text x="{grad_x + bar_w + 46:.1f}" y="{cy_bar + 4:.1f}" font-family="{esc(font_family)}" font-size="8.8" fill="#475569">{esc(sig_note)}</text>')
        svg_parts.append("    </g>")

    svg_parts.append("  </g>")
    svg_parts.append("</svg>\n")

    trace = {
        "skill": "biological-mechanism-pathway-skill",
        "title": title,
        "species": species,
        "preset": preset_name,
        "language": lang_pref,
        "data_encoding": {"enabled": data_enabled, "metric_name": metric_name, "vmin": vmin, "vmax": vmax, "source_ref": data_enc.get("source_ref")},
        "compartments": [{"id": c["id"], "label": c.get("label", c["id"]), "bbox": band_rects.get(c["id"]) or nested_rects.get(c["id"])} for c in comp_list],
        "nodes": [
            {
                "id": str(n["id"]),
                "svg_id": f"node-{n['id']}",
                "label": n.get("label"),
                "canonical_symbol": n.get("canonical_symbol", n.get("label")),
                "aliases": n.get("aliases", []),
                "db_id": n.get("db_id"),
                "entity_type": n.get("entity_type", "protein"),
                "compartment": n.get("compartment", "cytoplasm"),
                "ptm_badges": n.get("ptm_badges", []),
                "data_value": n.get("data_value"),
                "sig": n.get("sig"),
                "source_refs": normalize_source_refs(n.get("source_ref") or n.get("source_refs")),
            }
            for n in nodes
        ],
        "edges": [
            {
                "id": str(e.get("id", f"e{i+1}")),
                "svg_id": f"edge-{e.get('id', f'e{i+1}')}",
                "source": e.get("source"),
                "target": e.get("target"),
                "interaction": e.get("interaction", "activation"),
                "label": e.get("label", ""),
                "verification": e.get("verification", "uncertain" if e.get("interaction") == "uncertain" else "verified"),
                "source_refs": normalize_source_refs(e.get("source_ref") or e.get("source_refs")),
            }
            for i, e in enumerate(edges)
        ],
        "legend_synced": {"entity_types": used_entities, "interaction_types": used_interactions, "colorbar_rendered": data_enabled},
    }
    return "\n".join(svg_parts), trace


def main() -> int:
    parser = argparse.ArgumentParser(description="Compile biological pathway IR JSON into layered editable SVG.")
    parser.add_argument("--ir", required=True, help="Path to pathway_ir.json")
    parser.add_argument("--out-svg", required=True, help="Output editable SVG path")
    parser.add_argument("--out-trace", help="Optional output traceability_map.json path")
    parser.add_argument("--styles", default=str(DEFAULT_STYLES_PATH), help="Path to sbgn_pathway_styles.json")
    parser.add_argument("--data-csv", help="Optional CSV/TSV file to live-refresh node expression values")
    parser.add_argument("--font-family", default=DEFAULT_FONT_STACK, help="Verified CJK/Latin font-family stack")
    args = parser.parse_args()

    ir_path = Path(args.ir)
    if not ir_path.is_file():
        print(json.dumps({"ok": False, "error": f"IR file not found: {ir_path}"}), file=sys.stderr)
        return 1

    ir = json.loads(ir_path.read_text(encoding="utf-8-sig"))
    styles_path = Path(args.styles)
    styles = json.loads(styles_path.read_text(encoding="utf-8-sig")) if styles_path.is_file() else {}

    csv_notes: list[str] = []
    if args.data_csv:
        cp = Path(args.data_csv)
        if cp.is_file():
            csv_notes = load_csv_updates(cp, ir)

    svg_text, trace = compile_pathway(ir, styles, args.font_family)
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
                "nodes": len(trace["nodes"]),
                "edges": len(trace["edges"]),
                "compartments": len(trace["compartments"]),
                "csv_notes": csv_notes,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
