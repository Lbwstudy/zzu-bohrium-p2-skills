#!/usr/bin/env python3
"""Compile experimental apparatus, step-sequence, or technical-route IR into layered SVG.

Stdlib-only CLI compiler for apparatus-tech-route-skill (Challenge 4).
Uses references/apparatus_symbols.json for vector apparatus stencils, exact port
snapping, colorblind-safe stream styles (material, energy, information, recycle,
waste, dependency, uncertain), and emits the 7 standard layers documented in
flow_conventions.md:
  #layer-background, #layer-stages, #layer-streams, #layer-units,
  #layer-labels, #layer-legend, #layer-provenance
plus traceability_map.json.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape as xml_escape

SKILL_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SYMBOLS_PATH = SKILL_ROOT / "references" / "apparatus_symbols.json"


def load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8-sig"))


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


def port_xy(box: dict[str, float], port_spec: dict[str, Any] | None, fallback_side: str) -> tuple[float, float, str]:
    side = (port_spec or {}).get("side", fallback_side)
    off = float((port_spec or {}).get("offset", 0.5))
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
    if utype in ("reactor", "tank"):
        # Cylindrical pressure vessel / tank with domed top & bottom caps
        rx = min(18.0, w * 0.18)
        out.append(
            f'      <rect id="unit-{eid}-body" x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" '
            f'rx="{rx:.1f}" ry="{rx:.1f}" fill="{fill}" stroke="{stroke}" stroke-width="1.8"/>'
        )
        out.append(f'      <line x1="{x + 6:.1f}" y1="{y + 14:.1f}" x2="{x + w - 6:.1f}" y2="{y + 14:.1f}" stroke="{stroke}" stroke-width="0.9" stroke-opacity="0.45"/>')
        out.append(f'      <line x1="{x + 6:.1f}" y1="{y + h - 12:.1f}" x2="{x + w - 6:.1f}" y2="{y + h - 12:.1f}" stroke="{stroke}" stroke-width="0.9" stroke-opacity="0.45"/>')
    elif utype == "pump":
        # Rounded housing + circular pump impeller icon in upper portion
        out.append(f'      <rect id="unit-{eid}-body" x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="10" ry="10" fill="{fill}" stroke="{stroke}" stroke-width="1.7"/>')
        r = 10.0
        icx, icy = x + w - 18.0, y + 16.0
        out.append(f'      <circle cx="{icx:.1f}" cy="{icy:.1f}" r="{r:.1f}" fill="#FFFFFF" stroke="{stroke}" stroke-width="1.3"/>')
        out.append(f'      <polygon points="{icx - 4:.1f},{icy - 5:.1f} {icx + 6:.1f},{icy:.1f} {icx - 4:.1f},{icy + 5:.1f}" fill="{stroke}"/>')
    elif utype == "valve":
        out.append(f'      <rect id="unit-{eid}-body" x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="8" ry="8" fill="{fill}" stroke="{stroke}" stroke-width="1.6"/>')
        vx, vy = x + w - 20.0, y + 15.0
        out.append(f'      <polygon points="{vx - 8:.1f},{vy - 5:.1f} {vx:.1f},{vy:.1f} {vx - 8:.1f},{vy + 5:.1f} {vx + 8:.1f},{vy - 5:.1f} {vx:.1f},{vy:.1f} {vx + 8:.1f},{vy + 5:.1f}" fill="{stroke}" fill-opacity="0.25" stroke="{stroke}" stroke-width="1.2"/>')
    elif utype in ("heater", "cooler"):
        out.append(f'      <rect id="unit-{eid}-body" x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="8" ry="8" fill="{fill}" stroke="{stroke}" stroke-width="1.7"/>')
        zx, zy = x + w - 28.0, y + 14.0
        out.append(f'      <path d="M {zx:.1f},{zy:.1f} l 4,-5 l 4,10 l 4,-10 l 4,10 l 4,-5" fill="none" stroke="{stroke}" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/>')
    elif utype == "decision":
        pts = f"{cx:.1f},{y:.1f} {x + w:.1f},{cy:.1f} {cx:.1f},{y + h:.1f} {x:.1f},{cy:.1f}"
        out.append(f'      <polygon id="unit-{eid}-body" points="{pts}" fill="{fill}" stroke="{stroke}" stroke-width="1.7"/>')
    elif utype == "terminal":
        rx = round(h / 2.0, 1)
        out.append(f'      <rect id="unit-{eid}-body" x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{rx}" ry="{rx}" fill="{fill}" stroke="{stroke}" stroke-width="1.6"/>')
    elif utype == "inset_zoom":
        out.append(f'      <rect id="unit-{eid}-body" x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="10" ry="10" fill="{fill}" stroke="{stroke}" stroke-width="1.6" stroke-dasharray="6,3"/>')
    elif utype == "milestone":
        out.append(f'      <rect id="unit-{eid}-body" x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="8" ry="8" fill="{fill}" stroke="{stroke}" stroke-width="2.0"/>')
        out.append(f'      <rect x="{x:.1f}" y="{y:.1f}" width="7" height="{h:.1f}" rx="3" fill="{stroke}"/>')
    else:
        out.append(f'      <rect id="unit-{eid}-body" x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="8" ry="8" fill="{fill}" stroke="{stroke}" stroke-width="1.6"/>')
    return out


def compile_route_svg(ir: dict[str, Any], symbols: dict[str, Any], font_family: str) -> tuple[str, dict[str, Any]]:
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

    fs_title = 15.0
    fs_sub = 11.0
    fs_phase = 12.0
    fs_label = 11.2
    fs_spec = 9.5
    fs_stream = 9.5
    fs_legend = 10.0

    margin = 26.0
    header_h = 46.0 if subtitle else 28.0
    col_gap = 78.0
    row_gap = 34.0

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

    if len(col_of) < len(units):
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
        l_lines = wrap_lines(str(u.get("label", uid)), 175.0, fs_label, max_lines=2)
        spec_str = str(u.get("specs", "")).strip()
        s_lines = wrap_lines(spec_str, 175.0, fs_spec, max_lines=2) if spec_str else []
        tw = max([est_w(ln, fs_label) for ln in l_lines] + [est_w(ln, fs_spec) for ln in s_lines] + [92.0])
        w = max(float(udef.get("default_w", 148)), tw + (48.0 if utype == "decision" else 34.0))
        h = max(float(udef.get("default_h", 64)), len(l_lines) * 16.0 + len(s_lines) * 14.0 + 36.0)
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

    # Place units in columns with room for phase swimlane headers if phases present
    phase_header_h = 34.0 if phases else 0.0
    phase_pad = 16.0 if phases else 0.0
    top_y = margin + header_h + 22.0 + phase_header_h + phase_pad
    cur_x = margin + phase_pad
    col_x: dict[int, float] = {}
    col_w: dict[int, float] = {}
    for c in cols_sorted:
        cw = max((metrics[uid]["w"] for uid in col_units[c]), default=156.0)
        col_x[c] = cur_x
        col_w[c] = cw
        cur_x += cw + col_gap + (2 * phase_pad if phases else 0.0)

    # Ensure generous inter-row gap in apparatus mode so vertical labels & mid-gutter bypasses stay crisp
    if not phases and row_gap < 58.0:
        row_gap = 58.0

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
        y1 = top_y + max_col_h + phase_pad
        phase_boxes[pid] = {"x": round(x0, 1), "y": round(y0, 1), "w": round(x1 - x0, 1), "h": round(y1 - y0, 1)}

    diagram_max_x = max([p["x"] + p["w"] for p in unit_pos.values()] + [b["x"] + b["w"] for b in phase_boxes.values()] + [620.0])
    diagram_max_y = max([p["y"] + p["h"] for p in unit_pos.values()] + [b["y"] + b["h"] for b in phase_boxes.values()] + [260.0])

    # Reserve bottom recycle/feedback lanes: roadmaps route cross-phase feedback along bottom; apparatus routes adjacent pairs in mid-gutter
    n_recycle_lanes = sum(
        1
        for s in streams
        if s.get("from") in col_of and s.get("to") in col_of and col_of[s["from"]] > col_of[s["to"]]
        and (bool(phases) or col_of[s["from"]] > col_of[s["to"]] + 1)
    )
    recycle_lane_y = diagram_max_y + 30.0
    after_diagram_y = (recycle_lane_y + max(0, n_recycle_lanes - 1) * 26.0 + 34.0) if n_recycle_lanes > 0 else (diagram_max_y + 22.0)

    active_streams = []
    for s in streams:
        st = str(s.get("stream_type", "material")).lower()
        if st not in active_streams:
            active_streams.append(st)
    active_streams.sort(key=lambda k: stream_defs.get(k, {}).get("legend_order", 99))

    canvas_w = round(max(diagram_max_x + margin + 12.0, est_w(title, fs_title) + 2 * margin + 20.0, 720.0), 1)
    leg_x, leg_y, leg_w = margin, round(after_diagram_y + 6.0, 1), round(canvas_w - 2 * margin, 1)

    # Legend items placement
    leg_placed: list[tuple[str, float, float]] = []
    cx, cy = leg_x + 90.0, 0.0
    for st in active_streams:
        sdef = stream_defs.get(st, {})
        lab = str(sdef.get("label_en") or st.title())
        iw = 42.0 + est_w(lab, fs_legend)
        if cx > leg_x + 90.0 and (cx - leg_x + iw) > (leg_w - 16.0):
            cx = leg_x + 90.0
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
        "mode": mode,
        "title": title,
        "active_streams": active_streams,
        "font_family": font_family,
    }
    svg.append(f"  <metadata>{xml_escape(json.dumps(meta, ensure_ascii=False))}</metadata>")
    svg.append("  <defs>")
    for st, sdef in stream_defs.items():
        mid = sdef.get("marker", f"arrow-{st}")
        col = sdef.get("stroke", "#1E293B")
        if st == "uncertain":
            svg.append(
                f'    <marker id="{mid}" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="8" markerHeight="8" orient="auto">'
                f'<path d="M1,1.5 L8.5,5 L1,8.5 Z" fill="#FFFFFF" stroke="{col}" stroke-width="1.4"/></marker>'
            )
        else:
            svg.append(
                f'    <marker id="{mid}" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="8" markerHeight="8" orient="auto">'
                f'<path d="M0.5,1.2 L9,5 L0.5,8.8 L2.4,5 Z" fill="{col}"/></marker>'
            )
    svg.append("  </defs>")

    # Layer 1: Background
    svg.append('  <g id="layer-background">')
    svg.append(f'    <rect id="canvas-bg" x="0" y="0" width="{canvas_w}" height="{canvas_h}" fill="#FFFFFF"/>')
    svg.append(f'    <text id="figure-title" x="{margin}" y="{margin + fs_title:.1f}" font-family="{xml_escape(font_family)}" font-size="{fs_title:.1f}" font-weight="700" fill="#0F172A">{xml_escape(title)}</text>')
    if subtitle:
        svg.append(f'    <text id="figure-subtitle" x="{margin}" y="{margin + fs_title + 18:.1f}" font-family="{xml_escape(font_family)}" font-size="{fs_sub:.1f}" fill="#475569">{xml_escape(subtitle)}</text>')
    svg.append("  </g>")

    # Layer 2: Stages / Phases swimlanes
    svg.append('  <g id="layer-stages">')
    for idx_p, p in enumerate(phases):
        pid = p["id"]
        if pid not in phase_boxes:
            continue
        b = phase_boxes[pid]
        pp = phase_palettes[idx_p % len(phase_palettes)]
        svg.append(f'    <g id="phase-{xml_escape(pid)}" data-phase-id="{xml_escape(pid)}" data-source-ref="{xml_escape(str(p.get("source_ref", "")))}">')
        svg.append(f'      <rect x="{b["x"]}" y="{b["y"]}" width="{b["w"]}" height="{b["h"]}" rx="10" ry="10" fill="{pp["fill"]}" stroke="{pp["border"]}" stroke-width="1.4"/>')
        svg.append(f'      <rect x="{b["x"]}" y="{b["y"]}" width="{b["w"]}" height="{phase_header_h:.1f}" rx="10" ry="10" fill="{pp["header"]}"/>')
        svg.append(f'      <text x="{b["x"] + 12:.1f}" y="{b["y"] + 21:.1f}" font-family="{xml_escape(font_family)}" font-size="{fs_phase:.1f}" font-weight="700" fill="#FFFFFF">{xml_escape(str(p.get("label", pid)))}</text>')
        svg.append("    </g>")
    svg.append("  </g>")

    # Layer 3: Obstacle-avoiding port-snapped orthogonal routing & collect labels for Layer 5
    stream_labels: list[tuple[str, float, float, str, str]] = []
    trace_streams: list[dict[str, Any]] = []
    svg.append('  <g id="layer-streams">')
    recycle_idx = 0
    gutter_use: dict[tuple[int, int], int] = {}

    def seg_hits_box(ax: float, ay: float, bx: float, by: float, box: dict[str, float], pad: float = 4.0) -> bool:
        x0, y0 = box["x"] - pad, box["y"] - pad
        x1, y1 = box["x"] + box["w"] + pad, box["y"] + box["h"] + pad
        if abs(ax - bx) < 0.5:  # vertical segment
            lo, hi = min(ay, by), max(ay, by)
            return (x0 < ax < x1) and (hi > y0 + 1.0 and lo < y1 - 1.0)
        if abs(ay - by) < 0.5:  # horizontal segment
            lo, hi = min(ax, bx), max(ax, bx)
            return (y0 < ay < y1) and (hi > x0 + 1.0 and lo < x1 - 1.0)
        return False

    def route_hits(pts: list[tuple[float, float]], ignore_ids: set[str]) -> int:
        hits = 0
        for uid_k, box in unit_pos.items():
            if uid_k in ignore_ids:
                continue
            for i in range(len(pts) - 1):
                if seg_hits_box(pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1], box, pad=4.0):
                    hits += 1
        return hits

    def poly_len(pts: list[tuple[float, float]]) -> float:
        return sum(abs(pts[i + 1][0] - pts[i][0]) + abs(pts[i + 1][1] - pts[i][1]) for i in range(len(pts) - 1))

    for s in streams:
        sid = str(s.get("id") or f"{s['from']}_{s['to']}")
        src, dst = str(s["from"]), str(s["to"])
        if src not in unit_pos or dst not in unit_pos:
            continue
        st = str(s.get("stream_type", "material")).lower()
        sdef = stream_defs.get(st, {"stroke": "#0072B2", "stroke_width": 2.2, "stroke_dasharray": "", "marker": "arrow-material"})
        stroke = str(sdef.get("stroke", "#0072B2"))
        sw = float(sdef.get("stroke_width", 2.2))
        dash = f' stroke-dasharray="{sdef["stroke_dasharray"]}"' if sdef.get("stroke_dasharray") else ""
        mid = sdef.get("marker", f"arrow-{st}")

        b1, b2 = unit_pos[src], unit_pos[dst]
        p1_defs = metrics[src]["udef"].get("ports", {})
        p2_defs = metrics[dst]["udef"].get("ports", {})
        c1, c2 = col_of[src], col_of[dst]

        if c1 == c2:
            # Same-column vertical flow (including vertical recycle like P-2 -> H-1)
            if b1["y"] < b2["y"]:
                x1, y1, _ = port_xy(b1, p1_defs.get(s.get("from_port") or "bottom"), "bottom")
                x2, y2, _ = port_xy(b2, p2_defs.get(s.get("to_port") or "top"), "top")
                end_ux, end_uy = 0.0, 1.0
            else:
                x1, y1, _ = port_xy(b1, {"side": "top", "offset": 0.5}, "top")
                x2, y2, _ = port_xy(b2, {"side": "bottom", "offset": 0.5}, "bottom")
                end_ux, end_uy = 0.0, -1.0
            pts = [(x1, y1), (x2, y2)]
            lx, lby = (x1 + x2) / 2.0, (y1 + y2) / 2.0
        elif c1 > c2:
            # Backward / recycle stream: score obstacle-free orthogonal candidates automatically
            cands: list[tuple[list[tuple[float, float]], tuple[float, float], tuple[float, float], bool]] = []
            ly = recycle_lane_y + recycle_idx * 26.0

            # Candidate A: Direct open gutter between adjacent columns (apparatus mode only; roadmaps keep clean bottom feedback loop)
            if not phases and c1 == c2 + 1:
                gkey = (c2, c1)
                g_off = (gutter_use.get(gkey, 0) - 0.5) * 14.0 if gutter_use.get(gkey, 0) else 0.0
                gx = (col_x[c2] + col_w[c2] + col_x[c1]) / 2.0 + g_off
                if b1["y"] < b2["y"]:
                    # Source is above target (e.g. R-1 -> P-2): exit bottom-left into mid-gutter -> turn to P-2 right
                    sx, sy = b1["x"] + b1["w"] * 0.22, b1["y"] + b1["h"]
                    y_mid = b1["y"] + b1["h"] + max(18.0, (b2["y"] - (b1["y"] + b1["h"])) * 0.36)
                    tx, ty = b2["x"] + b2["w"], b2["y"] + b2["h"] * 0.35
                    pts_a = [(sx, sy), (sx, y_mid), (gx, y_mid), (gx, ty), (tx, ty)]
                    cands.append((pts_a, (-1.0, 0.0), ((sx + gx) / 2.0, y_mid), False))
                else:
                    # Source is below target (e.g. PLC-1 -> H-1): exit left -> rise in open gutter -> enter right-lower
                    sx, sy = b1["x"], b1["y"] + b1["h"] * 0.35
                    tx, ty = b2["x"] + b2["w"], b2["y"] + b2["h"] * 0.72
                    pts_a = [(sx, sy), (gx, sy), (gx, ty), (tx, ty)]
                    cands.append((pts_a, (-1.0, 0.0), (gx, (sy + ty) / 2.0), False))

            # Candidate B: Bottom recycle lane directly up into target bottom
            bx1, by1, _ = port_xy(b1, {"side": "bottom", "offset": 0.5}, "bottom")
            bx2, by2, _ = port_xy(b2, {"side": "bottom", "offset": 0.5}, "bottom")
            pts_b = [(bx1, by1), (bx1, ly), (bx2, ly), (bx2, by2)]
            cands.append((pts_b, (0.0, -1.0), ((bx1 + bx2) / 2.0, ly), True))

            # Candidate C: Bottom lane -> rise in open gutter LEFT of target -> enter target left-lower (avoids unit under target!)
            gx_l = col_x[c2] - 24.0
            tx_l, ty_l = b2["x"], b2["y"] + b2["h"] * 0.76
            pts_c = [(bx1, by1), (bx1, ly), (gx_l, ly), (gx_l, ty_l), (tx_l, ty_l)]
            cands.append((pts_c, (1.0, 0.0), ((bx1 + gx_l) / 2.0, ly), True))

            # Choose zero-collision (minimum obstacle hit, then shortest) candidate
            best = min(cands, key=lambda item: (route_hits(item[0], {src, dst}), len(item[0]), poly_len(item[0])))
            pts, (end_ux, end_uy), (lx, lby), used_lane = best
            if used_lane:
                recycle_idx += 1
            elif c1 == c2 + 1:
                gutter_use[(c2, c1)] = gutter_use.get((c2, c1), 0) + 1
            x2, y2 = pts[-1]
        else:
            # Forward stream (c1 < c2): route cleanly through open inter-column gutter, never piercing stacked units
            x1, y1, s1 = port_xy(b1, p1_defs.get(s.get("from_port") or "outlet"), "right")
            x2, y2, s2 = port_xy(b2, p2_defs.get(s.get("to_port") or "inlet"), "left")
            end_ux, end_uy = (1.0, 0.0) if s2 == "left" else ((-1.0, 0.0) if s2 == "right" else ((0.0, 1.0) if s2 == "top" else (0.0, -1.0)))
            gkey = (c1, c2)
            g_cnt = gutter_use.get(gkey, 0)
            gutter_use[gkey] = g_cnt + 1
            gx = (col_x[c1] + col_w[c1] + col_x[c2]) / 2.0 + (g_cnt * 10.0 if g_cnt else 0.0)
            if abs(y1 - y2) < 4.0 and s1 == "right" and s2 == "left":
                pts = [(x1, y1), (x2, y2)]
                lx, lby = (x1 + x2) / 2.0, y1 - 10.0
            elif s1 in ("bottom", "top"):
                # Step vertically out of source border into inter-row gutter, then turn in open inter-column gutter
                stub_y = (y1 + 20.0) if s1 == "bottom" else (y1 - 20.0)
                pts = [(x1, y1), (x1, stub_y), (gx, stub_y), (gx, y2), (x2, y2)]
                lx, lby = gx, (stub_y + y2) / 2.0
            else:
                pts = [(x1, y1), (gx, y1), (gx, y2), (x2, y2)]
                lx, lby = gx, (y1 + y2) / 2.0

        path_d = "M " + " L ".join(f"{px:.1f},{py:.1f}" for px, py in pts)
        x2, y2 = pts[-1]

        sref = str(s.get("source_ref", "unspecified"))
        svg.append(
            f'    <g id="stream-{xml_escape(sid)}" data-stream-id="{xml_escape(sid)}" '
            f'data-from="{xml_escape(src)}" data-to="{xml_escape(dst)}" data-stream-type="{xml_escape(st)}" '
            f'data-source-ref="{xml_escape(sref)}">'
        )
        svg.append(
            f'      <path id="stream-{xml_escape(sid)}-path" d="{path_d}" fill="none" stroke="{stroke}" '
            f'stroke-width="{sw}" stroke-linejoin="round" stroke-linecap="round"{dash} marker-end="url(#{mid})"/>'
        )
        # Explicit inline vector arrowhead so direction renders crisply in 100% of SVG engines (including MuPDF)
        px_n, py_n = -end_uy, end_ux
        bx, by = x2 - end_ux * 9.5, y2 - end_uy * 9.5
        fill_a = "#FFFFFF" if st == "uncertain" else stroke
        svg.append(
            f'      <polygon points="{x2:.1f},{y2:.1f} {bx + px_n * 4.5:.1f},{by + py_n * 4.5:.1f} {bx - px_n * 4.5:.1f},{by - py_n * 4.5:.1f}" '
            f'fill="{fill_a}" stroke="{stroke}" stroke-width="1.1"/>'
        )
        svg.append("    </g>")

        slab = str(s.get("label", "")).strip()
        if st == "uncertain" and "?" not in slab:
            slab = f"? {slab}".strip()
        if slab:
            stream_labels.append((sid, lx, lby, slab, stroke))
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

        # Top-left badge: Step N and/or unit tag (P-1, R-1)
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

    # Layer 5: Stream labels with white halo pills (de-collided against other pills)
    svg.append('  <g id="layer-labels">')
    placed_pills: list[tuple[float, float, float, float]] = []
    for sid, lx, ly, slab, stroke in stream_labels:
        ew = round(est_w(slab, fs_stream) + 12.0, 1)
        eh = 17.0
        for px, py, pw, ph in placed_pills:
            if abs(lx - px) < (ew + pw) / 2.0 + 3.0 and abs(ly - py) < (eh + ph) / 2.0 + 3.0:
                ly += (eh + ph) / 2.0 + 4.0
        placed_pills.append((lx, ly, ew, eh))
        svg.append(f'    <rect x="{lx - ew / 2:.1f}" y="{ly - eh / 2:.1f}" width="{ew:.1f}" height="{eh:.1f}" rx="4" fill="#FFFFFF" fill-opacity="0.96" stroke="{stroke}" stroke-opacity="0.38" stroke-width="0.75"/>')
        svg.append(f'    <text id="stream-{xml_escape(sid)}-label" x="{lx:.1f}" y="{ly + 3.4:.1f}" text-anchor="middle" font-family="{xml_escape(font_family)}" font-size="{fs_stream:.1f}" fill="{stroke}">{xml_escape(slab)}</text>')
    svg.append("  </g>")

    # Layer 6: Synchronized Legend
    svg.append(f'  <g id="layer-legend" data-legend-streams="{xml_escape(",".join(active_streams))}">')
    svg.append(f'    <rect id="legend-box" x="{leg_x}" y="{leg_y}" width="{leg_w}" height="{leg_h}" rx="8" fill="#F8FAFC" stroke="#CBD5E1" stroke-width="1.0"/>')
    svg.append(f'    <text x="{leg_x + 12:.1f}" y="{leg_y + 22:.1f}" font-family="{xml_escape(font_family)}" font-size="{fs_legend:.1f}" font-weight="700" fill="#334155">Streams:</text>')
    for st, ix, iy in leg_placed:
        sdef = stream_defs.get(st, {"stroke": "#0072B2", "stroke_width": 2.2, "marker": "arrow-material"})
        ry = leg_y + 22.0 + iy
        dash = f' stroke-dasharray="{sdef["stroke_dasharray"]}"' if sdef.get("stroke_dasharray") else ""
        mid = sdef.get("marker", f"arrow-{st}")
        svg.append(f'    <line data-legend-stream="{xml_escape(st)}" x1="{ix:.1f}" y1="{ry - 3.5:.1f}" x2="{ix + 30:.1f}" y2="{ry - 3.5:.1f}" stroke="{sdef["stroke"]}" stroke-width="{sdef.get("stroke_width", 2.2)}"{dash} marker-end="url(#{mid})"/>')
        lab = str(sdef.get("label_en") or st.title())
        svg.append(f'    <text x="{ix + 36:.1f}" y="{ry:.1f}" font-family="{xml_escape(font_family)}" font-size="{fs_legend:.1f}" fill="#1E293B">{xml_escape(lab)}</text>')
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
