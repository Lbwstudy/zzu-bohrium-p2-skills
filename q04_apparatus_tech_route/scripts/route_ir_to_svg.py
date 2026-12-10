#!/usr/bin/env python3
"""Compile experimental apparatus, step-sequence, or technical-route IR into layered SVG.

Stdlib-only CLI compiler for apparatus-tech-route-skill (Challenge 4).
Uses references/apparatus_symbols.json for 17 vector apparatus stencils, exact
port snapping with shared-port spreading, colorblind-safe stream styles
(material, energy, information, recycle, waste, dependency, uncertain) rendered
via universal explicit dashed subpaths & inline vector arrowheads (100% parity
across librsvg, Inkscape, Chromium, Illustrator, and PyMuPDF), obstacle-free
routing, collision-free label pill placement, and emits the 7 standard layers:
  #layer-background, #layer-stages, #layer-streams, #layer-units,
  #layer-labels, #layer-legend, #layer-provenance
plus traceability_map.json.
"""

from __future__ import annotations

import argparse
import json
import math
from collections import defaultdict
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape as xml_escape

SKILL_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SYMBOLS_PATH = SKILL_ROOT / "references" / "apparatus_symbols.json"


def load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def normalize_ir(raw: dict[str, Any]) -> dict[str, Any]:
    """Normalize schema aliases without mutating the caller's original dict."""
    ir = dict(raw)
    raw_units = raw.get("units") if raw.get("units") is not None else raw.get("nodes", [])
    raw_streams = raw.get("streams") if raw.get("streams") is not None else raw.get("edges", [])
    raw_phases = raw.get("phases") if raw.get("phases") is not None else raw.get("stages", [])

    units: list[dict[str, Any]] = []
    for u in list(raw_units or []):
        nu = dict(u)
        if nu.get("step_number") is None and nu.get("step_no") is not None:
            nu["step_number"] = nu["step_no"]
        if not nu.get("phase_id") and nu.get("stage_id"):
            nu["phase_id"] = nu["stage_id"]
        units.append(nu)

    streams: list[dict[str, Any]] = []
    for s in list(raw_streams or []):
        ns = dict(s)
        if not ns.get("from") and ns.get("source"):
            ns["from"] = ns["source"]
        if not ns.get("to") and ns.get("target"):
            ns["to"] = ns["target"]
        if not ns.get("label") and ns.get("branch_label"):
            ns["label"] = ns["branch_label"]
        st = str(ns.get("stream_type", "material")).lower()
        if ns.get("is_recycle") and st not in ("recycle", "information", "uncertain"):
            ns["stream_type"] = "recycle"
        streams.append(ns)

    phases = [dict(p) for p in list(raw_phases or [])]
    ir["units"] = units
    ir["streams"] = streams
    ir["phases"] = phases
    return ir


def char_w(ch: str) -> float:
    if ch == " ":
        return 0.30
    if 0x2E80 <= ord(ch) <= 0x9FFF or 0xFF00 <= ord(ch) <= 0xFFEF:
        return 1.02
    if ch.isupper():
        return 0.68
    return 0.56


def est_w(text: str, fs: float) -> float:
    return sum(char_w(c) for c in (text or "")) * fs


def count_cjk(text: str) -> int:
    return sum(1 for ch in (text or "") if 0x2E80 <= ord(ch) <= 0x9FFF or 0xFF00 <= ord(ch) <= 0xFFEF)


def wrap_lines(text: str, max_w: float, fs: float, max_lines: int = 2) -> list[str]:
    text = (text or "").strip()
    if not text:
        return []
    if est_w(text, fs) <= max_w:
        return [text]
    toks: list[str] = []
    buf = ""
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
    for t in toks:
        cand = (cur + t) if (cur or t != " ") else ""
        if cur and est_w(cand, fs) > max_w:
            lines.append(cur.strip())
            cur = t.lstrip()
            if len(lines) >= max_lines - 1:
                break
        else:
            cur = cand
    if cur.strip():
        lines.append(cur.strip())
    return lines[:max_lines] or [text]


def polyline_to_path_d(pts: list[tuple[float, float]], dash_spec: str = "") -> str:
    """Convert polyline into solid or explicit-subpath dashed SVG path `d`.

    PyMuPDF ignores CSS/SVG `stroke-dasharray`, so splitting dashed lines into
    explicit `M x1,y1 L x2,y2` subpaths guarantees identical dashes/dots across
    librsvg, Inkscape, Chromium, Illustrator, and PyMuPDF.
    """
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


def rect_dashed_path_d(x: float, y: float, w: float, h: float, dash_spec: str = "6,3") -> str:
    """Explicit dashed perimeter path for callout/zoom frames."""
    pts = [(x, y), (x + w, y), (x + w, y + h), (x, y + h), (x, y)]
    return polyline_to_path_d(pts, dash_spec)


def trim_polyline_end(pts: list[tuple[float, float]], trim_px: float = 7.0) -> list[tuple[float, float]]:
    """Shorten final segment so the stroke terminates cleanly inside the arrowhead base."""
    if len(pts) < 2:
        return list(pts)
    out = list(pts)
    x1, y1 = out[-2]
    x2, y2 = out[-1]
    d = math.hypot(x2 - x1, y2 - y1)
    if d > trim_px + 2.0:
        ux, uy = (x2 - x1) / d, (y2 - y1) / d
        out[-1] = (x2 - ux * trim_px, y2 - uy * trim_px)
    return out


def port_xy(box: dict[str, float], port_spec: dict[str, Any] | None, fallback_side: str, spread_delta: float = 0.0) -> tuple[float, float, str]:
    side = (port_spec or {}).get("side", fallback_side)
    off = float((port_spec or {}).get("offset", 0.5)) + spread_delta
    off = max(0.20, min(0.80, off))
    x, y, w, h = box["x"], box["y"], box["w"], box["h"]
    if side == "left":
        return x, y + h * off, "left"
    if side == "right":
        return x + w, y + h * off, "right"
    if side == "top":
        return x + w * off, y, "top"
    return x + w * off, y + h, "bottom"


def render_unit_stencil(utype: str, x: float, y: float, w: float, h: float, fill: str, stroke: str, uid: str) -> list[str]:
    out: list[str] = []
    cx, cy = x + w / 2.0, y + h / 2.0
    eid = xml_escape(uid)
    if utype == "reactor":
        rx = min(18.0, w * 0.18)
        out.append(
            f'      <rect id="unit-{eid}-body" x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" '
            f'rx="{rx:.1f}" ry="{rx:.1f}" fill="{fill}" stroke="{stroke}" stroke-width="1.8"/>'
        )
        out.append(f'      <line x1="{x + 6:.1f}" y1="{y + 14:.1f}" x2="{x + w - 6:.1f}" y2="{y + 14:.1f}" stroke="{stroke}" stroke-width="0.9" stroke-opacity="0.45"/>')
        out.append(f'      <line x1="{x + 6:.1f}" y1="{y + h - 12:.1f}" x2="{x + w - 6:.1f}" y2="{y + h - 12:.1f}" stroke="{stroke}" stroke-width="0.9" stroke-opacity="0.45"/>')
        # Subtle catalyst-bed ticks in top-right
        bx, by = x + w - 22.0, y + 7.0
        for k in range(3):
            out.append(f'      <line x1="{bx + k * 4.5:.1f}" y1="{by:.1f}" x2="{bx + k * 4.5:.1f}" y2="{by + 5.0:.1f}" stroke="{stroke}" stroke-width="1.1" stroke-opacity="0.65"/>')
    elif utype == "tank":
        rx = min(18.0, w * 0.18)
        out.append(
            f'      <rect id="unit-{eid}-body" x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" '
            f'rx="{rx:.1f}" ry="{rx:.1f}" fill="{fill}" stroke="{stroke}" stroke-width="1.8"/>'
        )
        out.append(f'      <line x1="{x + 6:.1f}" y1="{y + 14:.1f}" x2="{x + w - 6:.1f}" y2="{y + 14:.1f}" stroke="{stroke}" stroke-width="0.9" stroke-opacity="0.45"/>')
        out.append(f'      <line x1="{x + 6:.1f}" y1="{y + h - 12:.1f}" x2="{x + w - 6:.1f}" y2="{y + h - 12:.1f}" stroke="{stroke}" stroke-width="0.9" stroke-opacity="0.45"/>')
        # Liquid level meniscus icon in top-right
        lx, ly = x + w - 24.0, y + 10.0
        out.append(f'      <path d="M {lx:.1f},{ly:.1f} q 4,-3 8,0 t 8,0" fill="none" stroke="{stroke}" stroke-width="1.2" stroke-opacity="0.75"/>')
    elif utype == "pump":
        out.append(f'      <rect id="unit-{eid}-body" x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="10" ry="10" fill="{fill}" stroke="{stroke}" stroke-width="1.7"/>')
        r = 9.5
        icx, icy = x + w - 18.0, y + 16.0
        out.append(f'      <circle cx="{icx:.1f}" cy="{icy:.1f}" r="{r:.1f}" fill="#FFFFFF" stroke="{stroke}" stroke-width="1.3"/>')
        out.append(f'      <polygon points="{icx - 3.8:.1f},{icy - 4.8:.1f} {icx + 5.8:.1f},{icy:.1f} {icx - 3.8:.1f},{icy + 4.8:.1f}" fill="{stroke}"/>')
    elif utype == "valve":
        out.append(f'      <rect id="unit-{eid}-body" x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="8" ry="8" fill="{fill}" stroke="{stroke}" stroke-width="1.6"/>')
        vx, vy = x + w - 20.0, y + 16.0
        out.append(f'      <polygon points="{vx - 7.5:.1f},{vy - 4.5:.1f} {vx:.1f},{vy:.1f} {vx - 7.5:.1f},{vy + 4.5:.1f}" fill="{stroke}" fill-opacity="0.30" stroke="{stroke}" stroke-width="1.1"/>')
        out.append(f'      <polygon points="{vx + 7.5:.1f},{vy - 4.5:.1f} {vx:.1f},{vy:.1f} {vx + 7.5:.1f},{vy + 4.5:.1f}" fill="{stroke}" fill-opacity="0.30" stroke="{stroke}" stroke-width="1.1"/>')
        out.append(f'      <line x1="{vx:.1f}" y1="{vy:.1f}" x2="{vx:.1f}" y2="{vy - 8.5:.1f}" stroke="{stroke}" stroke-width="1.2"/>')
        out.append(f'      <line x1="{vx - 4.5:.1f}" y1="{vy - 8.5:.1f}" x2="{vx + 4.5:.1f}" y2="{vy - 8.5:.1f}" stroke="{stroke}" stroke-width="1.4"/>')
    elif utype == "heater":
        out.append(f'      <rect id="unit-{eid}-body" x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="8" ry="8" fill="{fill}" stroke="{stroke}" stroke-width="1.7"/>')
        zx, zy = x + w - 28.0, y + 14.0
        out.append(f'      <path d="M {zx:.1f},{zy:.1f} l 4,-5 l 4,10 l 4,-10 l 4,10 l 4,-5" fill="none" stroke="{stroke}" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/>')
    elif utype == "cooler":
        out.append(f'      <rect id="unit-{eid}-body" x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="8" ry="8" fill="{fill}" stroke="{stroke}" stroke-width="1.7"/>')
        scx, scy = x + w - 18.0, y + 15.0
        for ang in (0, 60, 120):
            rad = math.radians(ang)
            dx, dy = math.cos(rad) * 7.0, math.sin(rad) * 7.0
            out.append(f'      <line x1="{scx - dx:.1f}" y1="{scy - dy:.1f}" x2="{scx + dx:.1f}" y2="{scy + dy:.1f}" stroke="{stroke}" stroke-width="1.3" stroke-linecap="round"/>')
    elif utype == "filter":
        out.append(f'      <rect id="unit-{eid}-body" x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="8" ry="8" fill="{fill}" stroke="{stroke}" stroke-width="1.7"/>')
        fx, fy = x + w - 25.0, y + 8.0
        out.append(f'      <rect x="{fx:.1f}" y="{fy:.1f}" width="14" height="14" rx="2.5" fill="#FFFFFF" stroke="{stroke}" stroke-width="1.1"/>')
        d_sieve = polyline_to_path_d([(fx + 2.0, fy + 12.0), (fx + 12.0, fy + 2.0)], "2.2,2.0")
        out.append(f'      <path d="{d_sieve}" fill="none" stroke="{stroke}" stroke-width="1.3"/>')
    elif utype == "sensor":
        out.append(f'      <rect id="unit-{eid}-body" x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="12" ry="12" fill="{fill}" stroke="{stroke}" stroke-width="1.6"/>')
        gcx, gcy = x + w - 18.0, y + 15.0
        out.append(f'      <circle cx="{gcx:.1f}" cy="{gcy:.1f}" r="7.5" fill="#FFFFFF" stroke="{stroke}" stroke-width="1.2"/>')
        out.append(f'      <line x1="{gcx:.1f}" y1="{gcy:.1f}" x2="{gcx + 4.5:.1f}" y2="{gcy - 4.0:.1f}" stroke="{stroke}" stroke-width="1.4" stroke-linecap="round"/>')
    elif utype == "detector":
        out.append(f'      <rect id="unit-{eid}-body" x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="8" ry="8" fill="{fill}" stroke="{stroke}" stroke-width="1.6"/>')
        dx, dy = x + w - 27.0, y + 8.0
        out.append(f'      <rect x="{dx:.1f}" y="{dy:.1f}" width="17" height="13" rx="2" fill="#FFFFFF" stroke="{stroke}" stroke-width="1.1"/>')
        out.append(f'      <path d="M {dx + 2:.1f},{dy + 10:.1f} L {dx + 6:.1f},{dy + 10:.1f} L {dx + 8.5:.1f},{dy + 3:.1f} L {dx + 11:.1f},{dy + 10:.1f} L {dx + 15:.1f},{dy + 10:.1f}" fill="none" stroke="{stroke}" stroke-width="1.2" stroke-linejoin="round"/>')
    elif utype == "controller":
        out.append(f'      <rect id="unit-{eid}-body" x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="8" ry="8" fill="{fill}" stroke="{stroke}" stroke-width="1.6"/>')
        cx_i, cy_i = x + w - 23.0, y + 9.0
        out.append(f'      <rect x="{cx_i:.1f}" y="{cy_i:.1f}" width="12" height="12" rx="2" fill="#FFFFFF" stroke="{stroke}" stroke-width="1.2"/>')
        for off in (3.5, 8.5):
            out.append(f'      <line x1="{cx_i - 3:.1f}" y1="{cy_i + off:.1f}" x2="{cx_i:.1f}" y2="{cy_i + off:.1f}" stroke="{stroke}" stroke-width="1.1"/>')
            out.append(f'      <line x1="{cx_i + 12:.1f}" y1="{cy_i + off:.1f}" x2="{cx_i + 15:.1f}" y2="{cy_i + off:.1f}" stroke="{stroke}" stroke-width="1.1"/>')
    elif utype == "stage":
        out.append(f'      <rect id="unit-{eid}-body" x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="8" ry="8" fill="{fill}" stroke="{stroke}" stroke-width="1.6"/>')
        sx, sy = x + w - 18.0, y + 15.0
        out.append(f'      <line x1="{sx - 7:.1f}" y1="{sy:.1f}" x2="{sx + 7:.1f}" y2="{sy:.1f}" stroke="{stroke}" stroke-width="1.2"/>')
        out.append(f'      <line x1="{sx:.1f}" y1="{sy - 7:.1f}" x2="{sx:.1f}" y2="{sy + 7:.1f}" stroke="{stroke}" stroke-width="1.2"/>')
    elif utype == "manifold":
        out.append(f'      <rect id="unit-{eid}-body" x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="8" ry="8" fill="{fill}" stroke="{stroke}" stroke-width="1.6"/>')
        mx, my = x + w - 24.0, y + 15.0
        out.append(f'      <path d="M {mx:.1f},{my:.1f} L {mx + 7:.1f},{my:.1f} M {mx + 7:.1f},{my - 5:.1f} L {mx + 7:.1f},{my + 5:.1f} M {mx + 7:.1f},{my - 5:.1f} L {mx + 14:.1f},{my - 5:.1f} M {mx + 7:.1f},{my + 5:.1f} L {mx + 14:.1f},{my + 5:.1f}" fill="none" stroke="{stroke}" stroke-width="1.3"/>')
    elif utype == "decision":
        pts = f"{cx:.1f},{y:.1f} {x + w:.1f},{cy:.1f} {cx:.1f},{y + h:.1f} {x:.1f},{cy:.1f}"
        out.append(f'      <polygon id="unit-{eid}-body" points="{pts}" fill="{fill}" stroke="{stroke}" stroke-width="1.7"/>')
    elif utype == "terminal":
        rx = round(h / 2.0, 1)
        out.append(f'      <rect id="unit-{eid}-body" x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{rx}" ry="{rx}" fill="{fill}" stroke="{stroke}" stroke-width="1.6"/>')
    elif utype == "inset_zoom":
        # Solid invisible hit-rect for audit + explicit dashed perimeter path for universal PyMuPDF rendering
        out.append(f'      <rect id="unit-{eid}-body" x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="8" ry="8" fill="{fill}" stroke="none"/>')
        out.append(f'      <path d="{rect_dashed_path_d(x, y, w, h, "6,3")}" fill="none" stroke="{stroke}" stroke-width="1.6" stroke-linecap="round"/>')
        lcx, lcy = x + w - 18.0, y + 14.0
        out.append(f'      <circle cx="{lcx:.1f}" cy="{lcy:.1f}" r="5.5" fill="#FFFFFF" stroke="{stroke}" stroke-width="1.3"/>')
        out.append(f'      <line x1="{lcx + 4:.1f}" y1="{lcy + 4:.1f}" x2="{lcx + 8:.1f}" y2="{lcy + 8:.1f}" stroke="{stroke}" stroke-width="1.6" stroke-linecap="round"/>')
    elif utype == "milestone":
        out.append(f'      <rect id="unit-{eid}-body" x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="8" ry="8" fill="{fill}" stroke="{stroke}" stroke-width="2.0"/>')
        out.append(f'      <rect x="{x:.1f}" y="{y:.1f}" width="7" height="{h:.1f}" rx="3" fill="{stroke}"/>')
        mcx, mcy = x + w - 16.0, y + 14.0
        out.append(f'      <circle cx="{mcx:.1f}" cy="{mcy:.1f}" r="6.5" fill="{stroke}"/>')
        out.append(f'      <path d="M {mcx - 3.2:.1f},{mcy + 0.3:.1f} L {mcx - 0.8:.1f},{mcy + 2.8:.1f} L {mcx + 3.5:.1f},{mcy - 2.4:.1f}" fill="none" stroke="#FFFFFF" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/>')
    else:
        out.append(f'      <rect id="unit-{eid}-body" x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="8" ry="8" fill="{fill}" stroke="{stroke}" stroke-width="1.6"/>')
    return out


def rect_overlap_area(ax1: float, ay1: float, ax2: float, ay2: float, bx1: float, by1: float, bx2: float, by2: float) -> float:
    ox = min(ax2, bx2) - max(ax1, bx1)
    oy = min(ay2, by2) - max(ay1, by1)
    if ox > 0 and oy > 0:
        return ox * oy
    return 0.0


def compile_route_svg(raw_ir: dict[str, Any], symbols: dict[str, Any], font_family: str) -> tuple[str, dict[str, Any]]:
    # Sanitize double quotes in font_family so XML attribute strings stay 100% valid
    font_family = (font_family or "'Noto Sans CJK SC', 'DejaVu Sans', Arial, sans-serif").replace('"', "'")
    ir = normalize_ir(raw_ir)

    palette = symbols.get("palette", {})
    unit_defs = symbols.get("unit_types", {})
    stream_defs = symbols.get("stream_types", {})
    phase_palettes = palette.get("phase_palettes", [{"fill": "#EFF6FF", "header": "#1D4ED8", "border": "#93C5FD", "text": "#1E3A8A"}])

    title = str(ir.get("title", "Experimental Apparatus & Technical Route")).strip()
    subtitle = str(ir.get("subtitle", "")).strip()
    mode = str(ir.get("mode", "apparatus")).lower()
    units = list(ir.get("units", []))
    streams = list(ir.get("streams", []))
    phases = list(ir.get("phases", []))

    lang_pref = str(ir.get("language", "")).strip().lower()
    if lang_pref not in ("zh", "en"):
        cjk_total = count_cjk(title) + sum(count_cjk(str(u.get("label", ""))) for u in units)
        lang_pref = "zh" if cjk_total >= 4 else "en"

    fs_title = 15.0
    fs_sub = 11.0
    fs_phase = 12.0
    fs_phase_goal = 9.5
    fs_label = 11.2
    fs_spec = 9.5
    fs_stream = 9.5
    fs_legend = 10.0

    margin = 26.0
    header_h = 46.0 if subtitle else 28.0
    row_gap = 66.0

    # Assign column (rank) & row automatically if x/y not fixed
    unit_by_id = {u["id"]: u for u in units}
    col_of: dict[str, int] = {}
    phase_idx = {p["id"]: i for i, p in enumerate(phases)}

    for u in units:
        if u.get("col") is not None:
            col_of[u["id"]] = int(u["col"])
        elif u.get("phase_id") in phase_idx:
            col_of[u["id"]] = phase_idx[u["phase_id"]]
        elif u.get("step_number") is not None:
            col_of[u["id"]] = int(u["step_number"]) - 1

    if len(col_of) < len(units) and units:
        adj: dict[str, list[str]] = {u["id"]: [] for u in units}
        indeg: dict[str, int] = {u["id"]: 0 for u in units}
        for s in streams:
            a, b = s.get("from"), s.get("to")
            if a in adj and b in adj and s.get("stream_type") not in ("recycle", "uncertain"):
                adj[a].append(b)
                indeg[b] += 1
        q = [uid for uid, d in indeg.items() if d == 0] or [units[0]["id"]]
        for uid in q:
            col_of.setdefault(uid, 0)
        seen: set[str] = set()
        while q:
            u = q.pop(0)
            if u in seen:
                continue
            seen.add(u)
            for v in adj.get(u, []):
                col_of.setdefault(v, col_of[u] + 1)
                q.append(v)
        for u in units:
            col_of.setdefault(u["id"], 0)

    # Size each unit conservatively from label + specs + tag/step badge
    metrics: dict[str, dict[str, Any]] = {}
    for u in units:
        uid = u["id"]
        utype = str(u.get("type", "step_box")).lower()
        udef = unit_defs.get(utype, {"default_w": 156, "default_h": 72, "fill": "#FFFFFF", "stroke": "#1E293B", "ports": {}})
        l_lines = wrap_lines(str(u.get("label", uid)), 180.0, fs_label, max_lines=2)
        spec_str = str(u.get("specs", "")).strip()
        s_lines = wrap_lines(spec_str, 180.0, fs_spec, max_lines=2) if spec_str else []
        tw = max([est_w(ln, fs_label) for ln in l_lines] + [est_w(ln, fs_spec) for ln in s_lines] + [96.0])
        w = max(float(udef.get("default_w", 148)), tw + (52.0 if utype == "decision" else 38.0))
        h = max(float(udef.get("default_h", 64)), len(l_lines) * 16.0 + len(s_lines) * 14.0 + 38.0)
        metrics[uid] = {
            "u": u,
            "utype": utype,
            "udef": udef,
            "l_lines": l_lines,
            "s_lines": s_lines,
            "w": round(w, 1),
            "h": round(h, 1),
        }

    cols_sorted = sorted(set(col_of.values()))
    col_units: dict[int, list[str]] = {c: [] for c in cols_sorted}
    for u in units:
        col_units[col_of[u["id"]]].append(u["id"])
    for c in cols_sorted:
        col_units[c].sort(key=lambda uid: (int(unit_by_id[uid].get("row", 0)), units.index(unit_by_id[uid])))
        max_w = max((metrics[uid]["w"] for uid in col_units[c]), default=156.0)
        for uid in col_units[c]:
            metrics[uid]["w"] = max_w

    # Dynamic inter-column gap sizing based on stream label widths crossing c -> c+1
    gap_after: dict[int, float] = {}
    for idx_c, c in enumerate(cols_sorted[:-1]):
        nc = cols_sorted[idx_c + 1]
        max_lab_w = 0.0
        for s in streams:
            src, dst = s.get("from"), s.get("to")
            if src in col_of and dst in col_of:
                if (col_of[src] == c and col_of[dst] == nc) or (col_of[src] == nc and col_of[dst] == c):
                    slab = str(s.get("label", "")).strip()
                    if slab:
                        max_lab_w = max(max_lab_w, est_w(slab, fs_stream) + 14.0)
        gap_after[c] = round(min(195.0, max(116.0, max_lab_w + 46.0)), 1)

    # Reserve left-bypass gutter if any backward stream targets col 0 when col 0 has >=2 rows
    min_col = cols_sorted[0] if cols_sorted else 0
    needs_left_bypass = any(
        s.get("from") in col_of and s.get("to") in col_of
        and col_of[s["from"]] > col_of[s["to"]] == min_col
        and len(col_units.get(min_col, [])) > 1
        for s in streams
    )
    extra_left_margin = 38.0 if needs_left_bypass else 0.0

    has_phase_goals = any(str(p.get("goal") or p.get("subtitle") or "").strip() for p in phases)
    has_phase_delivs = any(str(p.get("deliverable") or "").strip() for p in phases)
    phase_header_h = 48.0 if has_phase_goals else 34.0
    phase_pad = 16.0 if phases else 0.0
    phase_bottom_extra = 28.0 if has_phase_delivs else 0.0

    top_y = margin + header_h + 26.0 + (phase_header_h + phase_pad if phases else 0.0)
    cur_x = margin + extra_left_margin + phase_pad
    col_x: dict[int, float] = {}
    col_w: dict[int, float] = {}
    for idx_c, c in enumerate(cols_sorted):
        cw = max((metrics[uid]["w"] for uid in col_units[c]), default=156.0)
        col_x[c] = round(cur_x, 1)
        col_w[c] = round(cw, 1)
        g = gap_after.get(c, 116.0)
        cur_x += cw + g + (2 * phase_pad if phases else 0.0)

    col_heights: dict[int, float] = {}
    for c in cols_sorted:
        h_sum = sum(metrics[uid]["h"] for uid in col_units[c]) + max(0, len(col_units[c]) - 1) * row_gap
        col_heights[c] = h_sum
    max_col_h = max(col_heights.values(), default=120.0)

    unit_pos: dict[str, dict[str, float]] = {}
    for c in cols_sorted:
        y_off = (max_col_h - col_heights[c]) / 2.0 if not phases else 0.0
        cy = top_y + y_off
        for uid in col_units[c]:
            m = metrics[uid]
            unit_pos[uid] = {"x": round(col_x[c], 1), "y": round(cy, 1), "w": m["w"], "h": m["h"]}
            cy += m["h"] + row_gap

    # Compute phase swimlanes
    phase_boxes: dict[str, dict[str, float]] = {}
    for p in phases:
        pid = p["id"]
        members = [uid for uid in unit_pos if unit_by_id[uid].get("phase_id") == pid]
        if not members:
            continue
        x0 = min(unit_pos[uid]["x"] for uid in members) - phase_pad
        x1 = max(unit_pos[uid]["x"] + unit_pos[uid]["w"] for uid in members) + phase_pad
        y0 = top_y - phase_header_h - phase_pad
        y1 = top_y + max_col_h + phase_pad + phase_bottom_extra
        phase_boxes[pid] = {"x": round(x0, 1), "y": round(y0, 1), "w": round(x1 - x0, 1), "h": round(y1 - y0, 1)}

    diagram_max_x = max([p["x"] + p["w"] for p in unit_pos.values()] + [b["x"] + b["w"] for b in phase_boxes.values()] + [620.0])
    diagram_max_y = max([p["y"] + p["h"] for p in unit_pos.values()] + [b["y"] + b["h"] for b in phase_boxes.values()] + [260.0])

    # Reserve bottom recycle/feedback lanes
    n_recycle_lanes = sum(
        1
        for s in streams
        if s.get("from") in col_of and s.get("to") in col_of and col_of[s["from"]] > col_of[s["to"]]
        and (bool(phases) or col_of[s["from"]] > col_of[s["to"]] + 1)
    )
    recycle_lane_y = diagram_max_y + 32.0
    after_diagram_y = (recycle_lane_y + max(0, n_recycle_lanes - 1) * 28.0 + 36.0) if n_recycle_lanes > 0 else (diagram_max_y + 24.0)

    active_streams = []
    for s in streams:
        st = str(s.get("stream_type", "material")).lower()
        if st not in active_streams:
            active_streams.append(st)
    active_streams.sort(key=lambda k: stream_defs.get(k, {}).get("legend_order", 99))

    canvas_w = round(max(diagram_max_x + margin + 12.0, est_w(title, fs_title) + 2 * margin + 20.0, 740.0), 1)
    leg_x, leg_y, leg_w = margin, round(after_diagram_y + 6.0, 1), round(canvas_w - 2 * margin, 1)

    leg_label_key = "label_zh" if lang_pref == "zh" else "label_en"
    leg_header = "流向图例：" if lang_pref == "zh" else "Streams:"
    leg_header_w = est_w(leg_header, fs_legend) + 24.0

    leg_placed: list[tuple[str, float, float]] = []
    cx, cy = leg_x + leg_header_w, 0.0
    for st in active_streams:
        sdef = stream_defs.get(st, {})
        lab = str(sdef.get(leg_label_key) or sdef.get("label_en") or st.title())
        iw = 48.0 + est_w(lab, fs_legend)
        if cx > leg_x + leg_header_w and (cx - leg_x + iw) > (leg_w - 16.0):
            cx = leg_x + leg_header_w
            cy += 22.0
        leg_placed.append((st, cx, cy))
        cx += iw + 18.0
    leg_h = round(22.0 + cy + 16.0, 1)
    canvas_h = round(leg_y + leg_h + 36.0, 1)

    width_mm = 175.0
    height_mm = round(width_mm * (canvas_h / canvas_w), 2)

    svg: list[str] = []
    svg.append(
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width_mm}mm" height="{height_mm}mm" '
        f'viewBox="0 0 {canvas_w} {canvas_h}" data-mode="{xml_escape(mode)}">'
    )
    meta = {
        "generator": "apparatus-tech-route-skill/route_ir_to_svg.py",
        "version": "v3",
        "mode": mode,
        "language": lang_pref,
        "title": title,
        "active_streams": active_streams,
        "font_family": font_family,
    }
    svg.append(f"  <metadata>{xml_escape(json.dumps(meta, ensure_ascii=False))}</metadata>")

    # Layer 1: Background
    svg.append('  <g id="layer-background">')
    svg.append(f'    <rect id="canvas-bg" x="0" y="0" width="{canvas_w}" height="{canvas_h}" fill="#FFFFFF"/>')
    svg.append(f'    <text id="figure-title" x="{margin}" y="{margin + fs_title:.1f}" font-family="{xml_escape(font_family)}" font-size="{fs_title:.1f}" font-weight="700" fill="#0F172A">{xml_escape(title)}</text>')
    if subtitle:
        svg.append(f'    <text id="figure-subtitle" x="{margin}" y="{margin + fs_title + 18:.1f}" font-family="{xml_escape(font_family)}" font-size="{fs_sub:.1f}" fill="#475569">{xml_escape(subtitle)}</text>')
    svg.append("  </g>")

    # Layer 2: Stages / Phases swimlanes (flat-bottom header path + optional goal & deliverable)
    phase_header_obstacles: list[tuple[float, float, float, float]] = []
    svg.append('  <g id="layer-stages">')
    for idx_p, p in enumerate(phases):
        pid = p["id"]
        if pid not in phase_boxes:
            continue
        b = phase_boxes[pid]
        pp = phase_palettes[idx_p % len(phase_palettes)]
        bx0, by0, bw, bh = b["x"], b["y"], b["w"], b["h"]
        r = 10.0
        hdr_d = (
            f"M {bx0:.1f},{by0 + r:.1f} Q {bx0:.1f},{by0:.1f} {bx0 + r:.1f},{by0:.1f} "
            f"L {bx0 + bw - r:.1f},{by0:.1f} Q {bx0 + bw:.1f},{by0:.1f} {bx0 + bw:.1f},{by0 + r:.1f} "
            f"L {bx0 + bw:.1f},{by0 + phase_header_h:.1f} L {bx0:.1f},{by0 + phase_header_h:.1f} Z"
        )
        phase_header_obstacles.append((bx0 - 2.0, by0 - 2.0, bx0 + bw + 2.0, by0 + phase_header_h + 4.0))
        svg.append(f'    <g id="phase-{xml_escape(pid)}" data-phase-id="{xml_escape(pid)}" data-source-ref="{xml_escape(str(p.get("source_ref", "")))}">')
        svg.append(f'      <rect x="{bx0}" y="{by0}" width="{bw}" height="{bh}" rx="10" ry="10" fill="{pp["fill"]}" stroke="{pp["border"]}" stroke-width="1.4"/>')
        svg.append(f'      <path d="{hdr_d}" fill="{pp["header"]}"/>')
        svg.append(f'      <text x="{bx0 + 12:.1f}" y="{by0 + 21:.1f}" font-family="{xml_escape(font_family)}" font-size="{fs_phase:.1f}" font-weight="700" fill="#FFFFFF">{xml_escape(str(p.get("label", pid)))}</text>')
        goal_txt = str(p.get("goal") or p.get("subtitle") or "").strip()
        if goal_txt:
            svg.append(f'      <text x="{bx0 + 12:.1f}" y="{by0 + 38:.1f}" font-family="{xml_escape(font_family)}" font-size="{fs_phase_goal:.1f}" fill="#FFFFFF" fill-opacity="0.92">{xml_escape(goal_txt)}</text>')
        deliv_txt = str(p.get("deliverable") or "").strip()
        if deliv_txt:
            dw = min(bw - 20.0, est_w(deliv_txt, 9.0) + 16.0)
            dx = bx0 + (bw - dw) / 2.0
            dy = by0 + bh - 26.0
            svg.append(f'      <rect x="{dx:.1f}" y="{dy:.1f}" width="{dw:.1f}" height="18" rx="9" fill="#FFFFFF" stroke="{pp["border"]}" stroke-width="1.0"/>')
            svg.append(f'      <text x="{dx + dw / 2.0:.1f}" y="{dy + 12.2:.1f}" text-anchor="middle" font-family="{xml_escape(font_family)}" font-size="9.0" font-weight="600" fill="{pp["text"]}">{xml_escape(deliv_txt)}</text>')
        svg.append("    </g>")
    svg.append("  </g>")

    # Pre-compute badge bounding boxes and obstacle boxes for routing & label de-collision
    badge_obstacles: list[tuple[float, float, float, float]] = []
    unit_obstacles: list[tuple[float, float, float, float]] = []
    for u in units:
        uid = u["id"]
        b = unit_pos[uid]
        unit_obstacles.append((b["x"] - 5.0, b["y"] - 5.0, b["x"] + b["w"] + 5.0, b["y"] + b["h"] + 5.0))
        tag_str = str(u.get("tag", "")).strip()
        step_num = u.get("step_number")
        badge_txt = f"Step {step_num}" if step_num is not None else tag_str
        if step_num is not None and tag_str:
            badge_txt = f"Step {step_num} · {tag_str}"
        if badge_txt:
            bw = round(est_w(badge_txt, 9.2) + 12.0, 1)
            bx0, by0 = b["x"] + 6.0, b["y"] - 9.0
            badge_obstacles.append((bx0 - 4.0, by0 - 4.0, bx0 + bw + 4.0, by0 + 17.0 + 4.0))

    # Pre-scan port usage to spread multiple streams sharing the exact same port side+offset
    out_buckets: dict[tuple[str, str, float], list[int]] = defaultdict(list)
    in_buckets: dict[tuple[str, str, float], list[int]] = defaultdict(list)
    stream_ports: list[tuple[dict[str, Any] | None, str, dict[str, Any] | None, str]] = []
    for idx_s, s in enumerate(streams):
        src, dst = str(s.get("from", "")), str(s.get("to", ""))
        if src not in unit_pos or dst not in unit_pos:
            stream_ports.append((None, "right", None, "left"))
            continue
        c1, c2 = col_of[src], col_of[dst]
        b1, b2 = unit_pos[src], unit_pos[dst]
        p1_defs = metrics[src]["udef"].get("ports", {})
        p2_defs = metrics[dst]["udef"].get("ports", {})
        if c1 == c2:
            if b1["y"] < b2["y"]:
                ps1 = p1_defs.get(s.get("from_port") or "bottom") or {"side": "bottom", "offset": 0.5}
                ps2 = p2_defs.get(s.get("to_port") or "top") or {"side": "top", "offset": 0.5}
                fb1, fb2 = "bottom", "top"
            else:
                ps1 = {"side": "top", "offset": 0.5}
                ps2 = {"side": "bottom", "offset": 0.5}
                fb1, fb2 = "top", "bottom"
        elif c1 < c2:
            ps1 = p1_defs.get(s.get("from_port") or "outlet") or {"side": "right", "offset": 0.5}
            ps2 = p2_defs.get(s.get("to_port") or "inlet") or {"side": "left", "offset": 0.5}
            fb1, fb2 = "right", "left"
        else:
            ps1 = p1_defs.get(s.get("from_port") or "bottom") or {"side": "bottom", "offset": 0.5}
            ps2 = p2_defs.get(s.get("to_port") or "bottom") or {"side": "bottom", "offset": 0.5}
            fb1, fb2 = "bottom", "bottom"
        stream_ports.append((ps1, fb1, ps2, fb2))
        s1_side = str(ps1.get("side", fb1))
        s2_side = str(ps2.get("side", fb2))
        out_buckets[(src, s1_side, round(float(ps1.get("offset", 0.5)), 2))].append(idx_s)
        in_buckets[(dst, s2_side, round(float(ps2.get("offset", 0.5)), 2))].append(idx_s)

    def spread_delta(bucket: list[int], idx_s: int) -> float:
        n = len(bucket)
        if n <= 1:
            return 0.0
        pos = bucket.index(idx_s)
        span = min(0.44, 0.16 * (n - 1))
        return -span / 2.0 + (span * pos / (n - 1))

    # Layer 3: Obstacle-avoiding port-snapped orthogonal routing
    stream_items: list[dict[str, Any]] = []
    trace_streams: list[dict[str, Any]] = []
    arrow_obstacles: list[tuple[float, float, float, float]] = []
    svg.append('  <g id="layer-streams">')
    recycle_idx = 0
    gutter_use: dict[tuple[int, int], int] = {}

    def seg_hits_box(ax: float, ay: float, bx: float, by: float, box: dict[str, float], pad: float = 5.0) -> bool:
        x0, y0 = box["x"] - pad, box["y"] - pad
        x1, y1 = box["x"] + box["w"] + pad, box["y"] + box["h"] + pad
        if abs(ax - bx) < 0.5:
            lo, hi = min(ay, by), max(ay, by)
            return (x0 < ax < x1) and (hi > y0 + 1.0 and lo < y1 - 1.0)
        if abs(ay - by) < 0.5:
            lo, hi = min(ax, bx), max(ax, bx)
            return (y0 < ay < y1) and (hi > x0 + 1.0 and lo < x1 - 1.0)
        return False

    def route_hits(pts: list[tuple[float, float]], ignore_ids: set[str]) -> int:
        hits = 0
        for uid_k, box in unit_pos.items():
            if uid_k in ignore_ids:
                continue
            for i in range(len(pts) - 1):
                if seg_hits_box(pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1], box, pad=6.0):
                    hits += 1
        return hits

    def poly_len(pts: list[tuple[float, float]]) -> float:
        return sum(abs(pts[i + 1][0] - pts[i][0]) + abs(pts[i + 1][1] - pts[i][1]) for i in range(len(pts) - 1))

    # Draw zoom_target callout leader lines behind normal streams
    for u in units:
        if str(u.get("type", "")).lower() == "inset_zoom" and u.get("zoom_target") in unit_pos:
            zb = unit_pos[u["id"]]
            tb = unit_pos[u["zoom_target"]]
            zx = zb["x"] if zb["x"] > tb["x"] + tb["w"] else (zb["x"] + zb["w"] if zb["x"] + zb["w"] < tb["x"] else zb["x"] + zb["w"] / 2.0)
            zy = zb["y"] + zb["h"] / 2.0
            tx = tb["x"] + tb["w"] if zx > tb["x"] + tb["w"] else (tb["x"] if zx < tb["x"] else tb["x"] + tb["w"] / 2.0)
            ty = tb["y"] + tb["h"] / 2.0
            zcol = str(u.get("stroke") or palette.get("inset_stroke", "#B45309"))
            d_zoom = polyline_to_path_d([(zx, zy), (tx, ty)], "5,3")
            svg.append(f'    <path id="zoom-callout-{xml_escape(u["id"])}" d="{d_zoom}" fill="none" stroke="{zcol}" stroke-width="1.4"/>')
            svg.append(f'    <circle cx="{tx:.1f}" cy="{ty:.1f}" r="3.5" fill="#FFFFFF" stroke="{zcol}" stroke-width="1.4"/>')

    for idx_s, s in enumerate(streams):
        sid = str(s.get("id") or f"{s['from']}_{s['to']}")
        src, dst = str(s["from"]), str(s["to"])
        if src not in unit_pos or dst not in unit_pos:
            continue
        st = str(s.get("stream_type", "material")).lower()
        sdef = stream_defs.get(st, {"stroke": "#0072B2", "stroke_width": 2.2, "stroke_dasharray": "", "marker": "arrow-material"})
        stroke = str(sdef.get("stroke", "#0072B2"))
        sw = float(sdef.get("stroke_width", 2.2))
        dash_spec = str(sdef.get("stroke_dasharray", "") or "")

        b1, b2 = unit_pos[src], unit_pos[dst]
        c1, c2 = col_of[src], col_of[dst]
        ps1, fb1, ps2, fb2 = stream_ports[idx_s]
        sd1 = spread_delta(out_buckets[(src, str(ps1.get("side", fb1)), round(float(ps1.get("offset", 0.5)), 2))], idx_s)
        sd2 = spread_delta(in_buckets[(dst, str(ps2.get("side", fb2)), round(float(ps2.get("offset", 0.5)), 2))], idx_s)

        if c1 == c2:
            x1, y1, s1 = port_xy(b1, ps1, fb1, sd1)
            x2, y2, s2 = port_xy(b2, ps2, fb2, sd2)
            # Snap vertically if ports are near-aligned horizontally
            if abs(x1 - x2) <= 6.0:
                xm = round((x1 + x2) / 2.0, 1)
                x1, x2 = xm, xm
            end_ux, end_uy = (0.0, 1.0) if y1 < y2 else (0.0, -1.0)
            if abs(x1 - x2) < 0.5:
                pts = [(x1, y1), (x2, y2)]
            else:
                ymid = round((y1 + y2) / 2.0, 1)
                pts = [(x1, y1), (x1, ymid), (x2, ymid), (x2, y2)]
            pref_anchor = ((x1 + x2) / 2.0, (y1 + y2) / 2.0)
        elif c1 > c2:
            cands: list[tuple[list[tuple[float, float]], tuple[float, float], tuple[float, float], bool]] = []
            ly = recycle_lane_y + recycle_idx * 28.0

            # Candidate A: Direct open gutter between adjacent columns (apparatus mode)
            if not phases and c1 == c2 + 1:
                gkey = (c2, c1)
                g_off = (gutter_use.get(gkey, 0) - 0.5) * 14.0 if gutter_use.get(gkey, 0) else 0.0
                gx = (col_x[c2] + col_w[c2] + col_x[c1]) / 2.0 + g_off
                if b1["y"] < b2["y"]:
                    sx, sy = b1["x"] + b1["w"] * 0.24, b1["y"] + b1["h"]
                    y_mid = b1["y"] + b1["h"] + max(20.0, (b2["y"] - (b1["y"] + b1["h"])) * 0.42)
                    tx, ty = b2["x"] + b2["w"], b2["y"] + b2["h"] * 0.35
                    pts_a = [(sx, sy), (sx, y_mid), (gx, y_mid), (gx, ty), (tx, ty)]
                    cands.append((pts_a, (-1.0, 0.0), ((sx + gx) / 2.0, y_mid), False))
                else:
                    sx, sy = b1["x"], b1["y"] + b1["h"] * (0.35 + sd1 * 0.5)
                    tx, ty = b2["x"] + b2["w"], b2["y"] + b2["h"] * (0.72 + sd2 * 0.5)
                    pts_a = [(sx, sy), (gx, sy), (gx, ty), (tx, ty)]
                    cands.append((pts_a, (-1.0, 0.0), (gx, (sy + ty) / 2.0), False))

            # Candidate B: Bottom recycle lane directly up into target bottom
            bx1, by1, _ = port_xy(b1, {"side": "bottom", "offset": 0.5 + sd1 * 0.4}, "bottom")
            bx2, by2, _ = port_xy(b2, {"side": "bottom", "offset": 0.5 + sd2 * 0.4}, "bottom")
            pts_b = [(bx1, by1), (bx1, ly), (bx2, ly), (bx2, by2)]
            cands.append((pts_b, (0.0, -1.0), ((bx1 + bx2) / 2.0, ly), True))

            # Candidate C: Bottom lane -> rise in left-bypass gutter -> target left-lower
            gx_l = max(14.0, col_x[c2] - phase_pad - 20.0)
            tx_l, ty_l = b2["x"], b2["y"] + b2["h"] * 0.74
            pts_c = [(bx1, by1), (bx1, ly), (gx_l, ly), (gx_l, ty_l), (tx_l, ty_l)]
            cands.append((pts_c, (1.0, 0.0), ((bx1 + gx_l) / 2.0, ly), True))

            # Candidate D: Top bypass lane if both are unobstructed above
            top_lane_y = top_y - (phase_header_h + phase_pad + 18.0 if phases else 22.0)
            tx1, ty1 = b1["x"] + b1["w"] * 0.5, b1["y"]
            tx2, ty2 = b2["x"] + b2["w"] * 0.5, b2["y"]
            pts_d = [(tx1, ty1), (tx1, top_lane_y), (tx2, top_lane_y), (tx2, ty2)]
            cands.append((pts_d, (0.0, 1.0), ((tx1 + tx2) / 2.0, top_lane_y), False))

            # Candidate E: Source left -> open gutter drop -> bottom recycle lane -> target bottom
            gx_src = col_x[c1] - phase_pad - 18.0
            sx_l, sy_l = b1["x"], b1["y"] + b1["h"] * 0.72
            pts_e = [(sx_l, sy_l), (gx_src, sy_l), (gx_src, ly), (bx2, ly), (bx2, by2)]
            cands.append((pts_e, (0.0, -1.0), ((gx_src + bx2) / 2.0, ly), True))

            # Candidate F: Source left -> open gutter drop -> bottom recycle lane -> target left-gutter -> target left
            pts_f = [(sx_l, sy_l), (gx_src, sy_l), (gx_src, ly), (gx_l, ly), (gx_l, ty_l), (tx_l, ty_l)]
            cands.append((pts_f, (1.0, 0.0), ((gx_src + gx_l) / 2.0, ly), True))

            best = min(cands, key=lambda item: (route_hits(item[0], {src, dst}), len(item[0]), poly_len(item[0])))
            pts, (end_ux, end_uy), pref_anchor, used_lane = best
            if used_lane:
                recycle_idx += 1
            elif c1 == c2 + 1:
                gutter_use[(c2, c1)] = gutter_use.get((c2, c1), 0) + 1
        else:
            # Forward stream (c1 < c2)
            x1, y1, s1 = port_xy(b1, ps1, fb1, sd1)
            x2, y2, s2 = port_xy(b2, ps2, fb2, sd2)

            # Zero-slant horizontal snapping when right->left ports are nearly aligned
            if s1 == "right" and s2 == "left" and abs(y1 - y2) <= 8.0 and sd1 == 0.0 and sd2 == 0.0:
                lo_y = max(b1["y"] + 12.0, b2["y"] + 12.0)
                hi_y = min(b1["y"] + b1["h"] - 12.0, b2["y"] + b2["h"] - 12.0)
                if lo_y <= hi_y:
                    ym = round(max(lo_y, min(hi_y, (y1 + y2) / 2.0)), 1)
                    y1, y2 = ym, ym

            end_ux, end_uy = (1.0, 0.0) if s2 == "left" else ((-1.0, 0.0) if s2 == "right" else ((0.0, 1.0) if s2 == "top" else (0.0, -1.0)))
            gkey = (c1, c2)
            g_cnt = gutter_use.get(gkey, 0)
            gutter_use[gkey] = g_cnt + 1
            next_c = cols_sorted[cols_sorted.index(c1) + 1] if c1 in cols_sorted and cols_sorted.index(c1) + 1 < len(cols_sorted) else c2
            base_gx = (col_x[c1] + col_w[c1] + col_x[next_c]) / 2.0
            gx_shift = ((g_cnt % 3) - 0.5 * min(g_cnt, 1)) * 12.0 if g_cnt else 0.0
            gx = base_gx + gx_shift

            if abs(y1 - y2) < 0.8 and s1 == "right" and s2 == "left":
                pts = [(x1, y1), (x2, y2)]
                if route_hits(pts, {src, dst}) > 0:
                    # Detour cleanly above or below intermediate blocking columns
                    detour_y = min(box["y"] for box in unit_pos.values()) - 22.0
                    pts = [(x1, y1), (gx, y1), (gx, detour_y), (col_x[c2] - 24.0, detour_y), (col_x[c2] - 24.0, y2), (x2, y2)]
                pref_anchor = ((x1 + x2) / 2.0, y1 - 14.0)
            elif s1 == "top":
                stub_y = min(y1 - 24.0, top_y - 24.0)
                pts = [(x1, y1), (x1, stub_y), (gx, stub_y), (gx, y2), (x2, y2)]
                pref_anchor = ((x1 + gx) / 2.0, stub_y)
            elif s1 == "bottom":
                stub_y = y1 + 22.0
                pts = [(x1, y1), (x1, stub_y), (gx, stub_y), (gx, y2), (x2, y2)]
                pref_anchor = (gx, (stub_y + y2) / 2.0)
            else:
                pts = [(x1, y1), (gx, y1), (gx, y2), (x2, y2)]
                if route_hits(pts, {src, dst}) > 0 and abs(c2 - c1) > 1:
                    detour_y = min(box["y"] for box in unit_pos.values()) - 22.0
                    gx2 = col_x[c2] - 24.0
                    pts = [(x1, y1), (gx, y1), (gx, detour_y), (gx2, detour_y), (gx2, y2), (x2, y2)]
                pref_anchor = (gx, (y1 + y2) / 2.0)

        x2, y2 = pts[-1]
        trimmed_pts = trim_polyline_end(pts, trim_px=7.0)
        path_d = polyline_to_path_d(trimmed_pts, dash_spec)

        sref = str(s.get("source_ref", "unspecified"))
        dash_attr = f' data-dasharray="{xml_escape(dash_spec)}"' if dash_spec else ""
        svg.append(
            f'    <g id="stream-{xml_escape(sid)}" data-stream-id="{xml_escape(sid)}" '
            f'data-from="{xml_escape(src)}" data-to="{xml_escape(dst)}" data-stream-type="{xml_escape(st)}" '
            f'data-source-ref="{xml_escape(sref)}">'
        )
        # Omit marker-end so librsvg/browsers and PyMuPDF both render ONLY our single inline vector arrowhead
        svg.append(
            f'      <path id="stream-{xml_escape(sid)}-path" d="{path_d}" fill="none" stroke="{stroke}" '
            f'stroke-width="{sw}" stroke-linejoin="round" stroke-linecap="round"{dash_attr}/>'
        )
        px_n, py_n = -end_uy, end_ux
        bx, by = x2 - end_ux * 9.5, y2 - end_uy * 9.5
        fill_a = "#FFFFFF" if st == "uncertain" else stroke
        svg.append(
            f'      <polygon points="{x2:.1f},{y2:.1f} {bx + px_n * 4.5:.1f},{by + py_n * 4.5:.1f} {bx - px_n * 4.5:.1f},{by - py_n * 4.5:.1f}" '
            f'fill="{fill_a}" stroke="{stroke}" stroke-width="1.1"/>'
        )
        svg.append("    </g>")
        arrow_obstacles.append((x2 - 8.0, y2 - 8.0, x2 + 8.0, y2 + 8.0))

        slab = str(s.get("label", "")).strip()
        if st == "uncertain" and "?" not in slab:
            slab = f"? {slab}".strip()
        if slab:
            stream_items.append({
                "sid": sid,
                "pts": pts,
                "pref": pref_anchor,
                "slab": slab,
                "stroke": stroke,
            })
        trace_streams.append({
            "svg_id": f"stream-{sid}",
            "stream_id": sid,
            "from": src,
            "to": dst,
            "stream_type": st,
            "label": slab,
            "source_ref": sref,
        })
    svg.append("  </g>")

    # Layer 4: Units
    trace_units: list[dict[str, Any]] = []
    svg.append('  <g id="layer-units">')
    for u in units:
        uid = u["id"]
        m = metrics[uid]
        b = unit_pos[uid]
        udef = m["udef"]
        fill = str(u.get("fill") or udef.get("fill", "#FFFFFF"))
        stroke = str(u.get("stroke") or udef.get("stroke", "#1E293B"))
        tag_str = str(u.get("tag", "")).strip()
        step_num = u.get("step_number")
        sref = str(u.get("source_ref", "unspecified"))
        svg.append(
            f'    <g id="unit-{xml_escape(uid)}" data-unit-id="{xml_escape(uid)}" '
            f'data-unit-type="{xml_escape(m["utype"])}" data-tag="{xml_escape(tag_str)}" '
            f'data-source-ref="{xml_escape(sref)}">'
        )
        svg.extend(render_unit_stencil(m["utype"], b["x"], b["y"], b["w"], b["h"], fill, stroke, uid))

        badge_txt = f"Step {step_num}" if step_num is not None else tag_str
        if step_num is not None and tag_str:
            badge_txt = f"Step {step_num} · {tag_str}"
        if badge_txt:
            bw = round(est_w(badge_txt, 9.2) + 12.0, 1)
            svg.append(f'      <rect x="{b["x"] + 6:.1f}" y="{b["y"] - 9:.1f}" width="{bw:.1f}" height="17" rx="8.5" fill="{palette.get("badge_bg", "#1B365D")}"/>')
            svg.append(f'      <text id="unit-{xml_escape(uid)}-badge" x="{b["x"] + 6 + bw / 2:.1f}" y="{b["y"] + 3:.1f}" text-anchor="middle" font-family="{xml_escape(font_family)}" font-size="9.0" font-weight="700" fill="#FFFFFF">{xml_escape(badge_txt)}</text>')

        cx, cy = b["x"] + b["w"] / 2.0, b["y"] + b["h"] / 2.0
        l_lines, s_lines = m["l_lines"], m["s_lines"]
        tot_h = len(l_lines) * 15.0 + len(s_lines) * 13.0
        ty = cy - tot_h / 2.0 + 12.0
        for idx_l, ln in enumerate(l_lines):
            tid = f' id="unit-{xml_escape(uid)}-label"' if idx_l == 0 else ""
            svg.append(f'      <text{tid} x="{cx:.1f}" y="{ty:.1f}" text-anchor="middle" font-family="{xml_escape(font_family)}" font-size="{fs_label:.1f}" font-weight="600" fill="#0F172A">{xml_escape(ln)}</text>')
            ty += 15.0
        for idx_s, ln in enumerate(s_lines):
            sid_attr = f' id="unit-{xml_escape(uid)}-specs"' if idx_s == 0 else ""
            svg.append(f'      <text{sid_attr} x="{cx:.1f}" y="{ty:.1f}" text-anchor="middle" font-family="{xml_escape(font_family)}" font-size="{fs_spec:.1f}" fill="#475569">{xml_escape(ln)}</text>')
            ty += 13.0
        svg.append("    </g>")
        trace_units.append({
            "svg_id": f"unit-{uid}",
            "unit_id": uid,
            "type": m["utype"],
            "tag": tag_str,
            "step_number": step_num,
            "label": u.get("label", ""),
            "specs": u.get("specs", ""),
            "bbox": b,
            "source_ref": sref,
        })
    svg.append("  </g>")

    # Layer 5: Collision-free stream label pills
    svg.append('  <g id="layer-labels">')
    static_obstacles = unit_obstacles + badge_obstacles + arrow_obstacles + phase_header_obstacles
    placed_pills: list[tuple[float, float, float, float]] = []

    for item in stream_items:
        sid = item["sid"]
        pts = item["pts"]
        px0, py0 = item["pref"]
        slab = item["slab"]
        stroke = item["stroke"]
        ew = round(est_w(slab, fs_stream) + 14.0, 1)
        eh = 18.0

        # Build candidate label centers sorted by segment length descending
        segs: list[tuple[float, tuple[float, float], tuple[float, float]]] = []
        for i in range(len(pts) - 1):
            ax, ay = pts[i]
            bx, by = pts[i + 1]
            sl = math.hypot(bx - ax, by - ay)
            if sl >= 10.0:
                segs.append((sl, (ax, ay), (bx, by)))
        segs.sort(key=lambda t: t[0], reverse=True)

        cands: list[tuple[float, float]] = [(px0, py0)]
        for sl, (ax, ay), (bx, by) in segs:
            mx, my = (ax + bx) / 2.0, (ay + by) / 2.0
            is_h = abs(ay - by) < 1.0
            if is_h:
                cands.extend([(mx, my), (mx, my - 14.0), (mx, my + 14.0)])
                if sl > 70.0:
                    cands.extend([(mx - 22.0, my), (mx + 22.0, my), (mx - 22.0, my - 14.0), (mx + 22.0, my - 14.0)])
            else:
                cands.extend([(mx, my), (mx, my - 16.0), (mx, my + 16.0), (mx + 20.0, my), (mx - 20.0, my)])
        # Vertical nudge fallbacks around preferred anchor
        for dy_n in (-22.0, 22.0, -36.0, 36.0):
            cands.append((px0, py0 + dy_n))

        def score_cand(cx_c: float, cy_c: float) -> tuple[float, float, float, float]:
            rx1, ry1, rx2, ry2 = cx_c - ew / 2.0, cy_c - eh / 2.0, cx_c + ew / 2.0, cy_c + eh / 2.0
            clip_pen = 0.0
            if rx1 < 6.0 or ry1 < 6.0 or rx2 > canvas_w - 6.0 or ry2 > leg_y - 4.0:
                clip_pen = 10000.0
            obs_area = sum(rect_overlap_area(rx1, ry1, rx2, ry2, ox1, oy1, ox2, oy2) for ox1, oy1, ox2, oy2 in static_obstacles)
            pill_area = sum(rect_overlap_area(rx1 - 2.0, ry1 - 2.0, rx2 + 2.0, ry2 + 2.0, qx1, qy1, qx2, qy2) for qx1, qy1, qx2, qy2 in placed_pills)
            dist = math.hypot(cx_c - px0, cy_c - py0)
            return (clip_pen, round(obs_area + pill_area, 1), round(obs_area, 1), round(dist, 1))

        best_cx, best_cy = min(cands, key=lambda pt: score_cand(pt[0], pt[1]))
        placed_pills.append((best_cx - ew / 2.0, best_cy - eh / 2.0, best_cx + ew / 2.0, best_cy + eh / 2.0))
        svg.append(
            f'    <rect data-label-pill="true" x="{best_cx - ew / 2:.1f}" y="{best_cy - eh / 2:.1f}" '
            f'width="{ew:.1f}" height="{eh:.1f}" rx="4.5" fill="#FFFFFF" fill-opacity="0.97" '
            f'stroke="{stroke}" stroke-opacity="0.48" stroke-width="0.8"/>'
        )
        svg.append(
            f'    <text id="stream-{xml_escape(sid)}-label" x="{best_cx:.1f}" y="{best_cy + 3.4:.1f}" '
            f'text-anchor="middle" font-family="{xml_escape(font_family)}" font-size="{fs_stream:.1f}" '
            f'fill="{stroke}">{xml_escape(slab)}</text>'
        )
    svg.append("  </g>")

    # Layer 6: Synchronized Legend (universal dashed path + inline vector arrowhead)
    svg.append(f'  <g id="layer-legend" data-legend-streams="{xml_escape(",".join(active_streams))}">')
    svg.append(f'    <rect id="legend-box" x="{leg_x}" y="{leg_y}" width="{leg_w}" height="{leg_h}" rx="8" fill="#F8FAFC" stroke="#CBD5E1" stroke-width="1.0"/>')
    svg.append(f'    <text x="{leg_x + 12:.1f}" y="{leg_y + 22:.1f}" font-family="{xml_escape(font_family)}" font-size="{fs_legend:.1f}" font-weight="700" fill="#334155">{xml_escape(leg_header)}</text>')
    for st, ix, iy in leg_placed:
        sdef = stream_defs.get(st, {"stroke": "#0072B2", "stroke_width": 2.2})
        l_stroke = str(sdef.get("stroke", "#0072B2"))
        l_sw = float(sdef.get("stroke_width", 2.2))
        l_dash = str(sdef.get("stroke_dasharray", "") or "")
        sy = leg_y + 18.5 + iy
        l_path_d = polyline_to_path_d([(ix, sy), (ix + 25.0, sy)], l_dash)
        dash_attr = f' data-dasharray="{xml_escape(l_dash)}"' if l_dash else ""
        svg.append(f'    <path data-legend-stream="{xml_escape(st)}" d="{l_path_d}" fill="none" stroke="{l_stroke}" stroke-width="{l_sw}" stroke-linecap="round"{dash_attr}/>')
        fill_la = "#FFFFFF" if st == "uncertain" else l_stroke
        tip_x = ix + 33.0
        base_x = tip_x - 8.0
        svg.append(f'    <polygon data-legend-arrow="{xml_escape(st)}" points="{tip_x:.1f},{sy:.1f} {base_x:.1f},{sy - 4.0:.1f} {base_x:.1f},{sy + 4.0:.1f}" fill="{fill_la}" stroke="{l_stroke}" stroke-width="1.0"/>')
        lab = str(sdef.get(leg_label_key) or sdef.get("label_en") or st.title())
        svg.append(f'    <text x="{ix + 40:.1f}" y="{leg_y + 22.0 + iy:.1f}" font-family="{xml_escape(font_family)}" font-size="{fs_legend:.1f}" fill="#1E293B">{xml_escape(lab)}</text>')
    svg.append("  </g>")

    # Layer 7: Provenance footer
    svg.append('  <g id="layer-provenance">')
    prov_txt = str(ir.get("provenance_footer", "Source-bound apparatus / route diagram — verify uncertain (?) links against source text."))
    svg.append(f'    <text id="provenance-footer" x="{margin}" y="{canvas_h - 10:.1f}" font-family="{xml_escape(font_family)}" font-size="9.0" fill="#64748B">{xml_escape(prov_txt)}</text>')
    svg.append("  </g>")
    svg.append("</svg>")

    trace = {
        "schema_version": "1.0",
        "mode": mode,
        "language": lang_pref,
        "title": title,
        "canvas": {"width_px": canvas_w, "height_px": canvas_h, "width_mm": width_mm, "height_mm": height_mm},
        "active_streams": active_streams,
        "units": trace_units,
        "streams": trace_streams,
    }
    return "\n".join(svg) + "\n", trace


def main() -> int:
    parser = argparse.ArgumentParser(description="Compile apparatus/process/technical-route IR into 7-layer editable SVG.")
    parser.add_argument("--ir", required=True, help="Path to route_ir.json")
    parser.add_argument("--out-svg", required=True, help="Output editable SVG path")
    parser.add_argument("--out-trace", help="Optional traceability_map.json path")
    parser.add_argument("--symbols", default=str(DEFAULT_SYMBOLS_PATH), help="Path to apparatus_symbols.json")
    parser.add_argument("--font-family", default="'Noto Sans CJK SC', 'Microsoft YaHei', 'DejaVu Sans', Arial, sans-serif")
    args = parser.parse_args()

    ir = load_json(Path(args.ir))
    symbols = load_json(Path(args.symbols))
    svg_text, trace = compile_route_svg(ir, symbols, args.font_family)

    out_svg = Path(args.out_svg)
    out_svg.parent.mkdir(parents=True, exist_ok=True)
    out_svg.write_text(svg_text, encoding="utf-8")

    if args.out_trace:
        out_t = Path(args.out_trace)
        out_t.parent.mkdir(parents=True, exist_ok=True)
        out_t.write_text(json.dumps(trace, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(json.dumps({
        "ok": True,
        "out_svg": str(out_svg),
        "units": len(trace["units"]),
        "streams": len(trace["streams"]),
        "canvas": trace["canvas"],
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
