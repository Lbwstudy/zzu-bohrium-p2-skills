#!/usr/bin/env python3
"""Phase 2 Builder & Source-Preserving Editor for biological-mechanism-pathway-skill (Q3)."""

from __future__ import annotations

import argparse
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


def normalize_pathway_ir(raw: dict[str, Any]) -> dict[str, Any]:
    ir = dict(raw)
    comps = []
    for i, c in enumerate(list(ir.get("compartments") or ir.get("containers") or []), 1):
        nc = dict(c)
        nc.setdefault("id", str(nc.get("type") or f"comp{i}"))
        nc["type"] = str(nc.get("type") or nc["id"]).lower()
        nc["label"] = str(nc.get("label") or nc.get("name") or nc["type"].title())
        nc["source_refs"] = norm_refs(nc.get("source_refs") or nc.get("source_ref"))
        comps.append(nc)
    ir["compartments"] = comps

    nodes = []
    for i, n in enumerate(list(ir.get("nodes") or ir.get("entities") or []), 1):
        nn = dict(n)
        nn.setdefault("id", f"p{i}")
        nn["label"] = str(nn.get("label") or nn.get("name") or nn["id"])
        nn["entity_type"] = str(nn.get("entity_type") or nn.get("type") or nn.get("category") or "protein").lower()
        nn["compartment"] = str(nn.get("compartment") or nn.get("compartment_id") or nn.get("container_id") or (comps[0]["id"] if comps else "cytoplasm"))
        nn["ptm"] = str(nn.get("ptm") or nn.get("modification") or "").strip()
        nn["source_refs"] = norm_refs(nn.get("source_refs") or nn.get("source_ref"))
        nodes.append(nn)
    ir["nodes"] = nodes

    edges = []
    for i, e in enumerate(list(ir.get("edges") or ir.get("interactions") or []), 1):
        ne = dict(e)
        ne.setdefault("id", f"r{i}")
        ne["source"] = str(ne.get("source") or ne.get("from") or "")
        ne["target"] = str(ne.get("target") or ne.get("to") or "")
        ne["relation"] = str(ne.get("relation") or ne.get("kind") or ne.get("type") or "activation").lower()
        ne["source_refs"] = norm_refs(ne.get("source_refs") or ne.get("source_ref"))
        edges.append(ne)
    ir["edges"] = edges
    return ir


def draw_bio_shape(shape: str, x: float, y: float, w: float, h: float, fill: str, stroke: str, nid: str) -> str:
    cx, cy = x + w / 2, y + h / 2
    if shape == "hex":
        dx = 12.0
        pts = f"{x+dx:.1f},{y:.1f} {x+w-dx:.1f},{y:.1f} {x+w:.1f},{cy:.1f} {x+w-dx:.1f},{y+h:.1f} {x+dx:.1f},{y+h:.1f} {x:.1f},{cy:.1f}"
        return f'      <polygon id="node-{esc(nid)}-shape" points="{pts}" fill="{fill}" stroke="{stroke}" stroke-width="1.6"/>'
    if shape == "diamond":
        pts = f"{cx:.1f},{y:.1f} {x+w:.1f},{cy:.1f} {cx:.1f},{y+h:.1f} {x:.1f},{cy:.1f}"
        return f'      <polygon id="node-{esc(nid)}-shape" points="{pts}" fill="{fill}" stroke="{stroke}" stroke-width="1.6"/>'
    if shape == "ellipse":
        return f'      <ellipse id="node-{esc(nid)}-shape" cx="{cx:.1f}" cy="{cy:.1f}" rx="{w/2:.1f}" ry="{h/2:.1f}" fill="{fill}" stroke="{stroke}" stroke-width="1.6"/>'
    rx = round(h / 2, 1) if shape == "pill" else (3 if shape == "rect" else 9)
    return f'      <rect id="node-{esc(nid)}-shape" x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{rx}" fill="{fill}" stroke="{stroke}" stroke-width="1.6"/>'


def compile_pathway(raw_ir: dict[str, Any], spec: dict[str, Any], font_family: str) -> tuple[str, dict[str, Any]]:
    ir = normalize_pathway_ir(raw_ir)
    font_family = (font_family or DEFAULT_FONT).replace('"', "'")
    comp_styles = spec["compartments"]
    ent_styles = spec["entities"]
    int_styles = spec["interactions"]

    title = str(ir.get("title", "Biological Signaling Pathway"))
    subtitle = str(ir.get("subtitle", ""))
    nodes, edges = ir["nodes"], ir["edges"]
    comps = ir["compartments"] or [{"id": "cytoplasm", "type": "cytoplasm", "label": "Cytoplasm", "source_refs": []}]
    # Ensure every node's compartment exists
    comp_ids = {c["id"] for c in comps}
    for n in nodes:
        if n["compartment"] not in comp_ids:
            comps.append({"id": n["compartment"], "type": n["compartment"].lower(), "label": n["compartment"].title(), "source_refs": []})
            comp_ids.add(n["compartment"])

    is_zh = any(0x2E80 <= ord(c) <= 0x9FFF for c in title + " ".join(n["label"] for n in nodes))
    margin = 28.0
    cur_y = margin + 42.0 + (18.0 if subtitle else 0.0) + 12.0

    # Group nodes by compartment band (top-to-bottom cellular layers)
    band_nodes: dict[str, list[dict[str, Any]]] = {c["id"]: [] for c in comps}
    for n in nodes:
        band_nodes[n["compartment"]].append(n)

    # Measure nodes & place horizontally within each cellular compartment band
    pos: dict[str, dict[str, float]] = {}
    nmeta: dict[str, dict[str, Any]] = {}
    band_boxes: dict[str, dict[str, float]] = {}
    max_band_w = 720.0
    for c in comps:
        bn = band_nodes[c["id"]]
        if not bn:
            continue
        row_w = 40.0
        for n in bn:
            est = ent_styles.get(n["entity_type"], ent_styles["protein"])
            tl = wrap_lines(n["label"], 142.0, 11.0, 2)
            sl = wrap_lines(str(n.get("subtitle", "")), 142.0, 9.0, 1) if n.get("subtitle") else []
            cw = max([text_width(l, 11.0) for l in tl] + [text_width(l, 9.0) for l in sl] + [74.0])
            w = max(124.0, cw + (38.0 if est["shape"] in ("hex", "diamond", "ellipse") else 28.0))
            h = max(48.0, len(tl) * 14.0 + len(sl) * 11.0 + 20.0)
            nmeta[n["id"]] = {"est": est, "tl": tl, "sl": sl, "w": round(w, 1), "h": round(h, 1)}
            row_w += w + 48.0
        max_band_w = max(max_band_w, row_w + 40.0)

    canvas_w = round(max(820.0, max_band_w + 2 * margin), 1)
    band_w = canvas_w - 2 * margin
    for c in comps:
        bn = band_nodes[c["id"]]
        if not bn:
            continue
        max_h = max(nmeta[n["id"]]["h"] for n in bn)
        is_mem = c["type"] == "membrane"
        band_h = max(78.0 if is_mem else 108.0, max_h + 52.0)
        band_boxes[c["id"]] = {"x": margin, "y": round(cur_y, 1), "w": round(band_w, 1), "h": round(band_h, 1)}
        tot_nw = sum(nmeta[n["id"]]["w"] for n in bn)
        gap_x = min(76.0, max(32.0, (band_w - 64.0 - tot_nw) / max(1, len(bn))))
        start_x = margin + (band_w - (tot_nw + gap_x * max(0, len(bn) - 1))) / 2.0
        cx_cur = start_x
        for n in bn:
            m = nmeta[n["id"]]
            ny = cur_y + 28.0 + (band_h - 34.0 - m["h"]) / 2.0
            pos[n["id"]] = {"x": round(cx_cur, 1), "y": round(ny, 1), "w": m["w"], "h": m["h"], "cx": round(cx_cur + m["w"] / 2, 1), "cy": round(ny + m["h"] / 2, 1)}
            cx_cur += m["w"] + gap_x
        cur_y += band_h + (8.0 if is_mem else 14.0)

    # Legend
    leg_y = round(cur_y + 8.0, 1)
    leg_w = band_w
    active_ents = list(dict.fromkeys(n["entity_type"] for n in nodes))
    active_ints = list(dict.fromkeys(e["relation"] for e in edges))
    leg_svg = []
    lx0 = margin + 92.0
    ly = leg_y + 20.0
    if active_ents:
        leg_svg.append(f'    <text x="{margin + 12:.1f}" y="{ly:.1f}" font-family="{esc(font_family)}" font-size="9.5" font-weight="700" fill="#334155">{"分子/实体:" if is_zh else "Entities:"}</text>')
        cx = lx0
        for et in active_ents:
            est = ent_styles.get(et, ent_styles["protein"])
            elbl = est["zh"] if is_zh else est["en"]
            iw = max(92.0, 26.0 + text_width(elbl, 9.5) + 14.0)
            if cx > lx0 and cx + iw > margin + leg_w - 12.0:
                cx = lx0
                ly += 22.0
            leg_svg.append(f'    <rect data-legend-entity="{esc(et)}" x="{cx:.1f}" y="{ly - 9:.1f}" width="16" height="11" rx="3" fill="{est["fill"]}" stroke="{est["stroke"]}" stroke-width="1.3"/>')
            leg_svg.append(f'    <text x="{cx + 22:.1f}" y="{ly:.1f}" font-family="{esc(font_family)}" font-size="9.5" fill="#1E293B">{esc(elbl)}</text>')
            cx += iw
        ly += 24.0
    if active_ints:
        leg_svg.append(f'    <text x="{margin + 12:.1f}" y="{ly:.1f}" font-family="{esc(font_family)}" font-size="9.5" font-weight="700" fill="#334155">{"调控关系:" if is_zh else "Regulation:"}</text>')
        cx = lx0
        for rel in active_ints:
            rst = int_styles.get(rel, int_styles["activation"])
            rlbl = rst["zh"] if is_zh else rst["en"]
            iw = max(112.0, 40.0 + text_width(rlbl, 9.5) + 14.0)
            if cx > lx0 and cx + iw > margin + leg_w - 12.0:
                cx = lx0
                ly += 22.0
            ym = ly - 3.5
            ld = polyline_d([(cx, ym), (cx + 28.0, ym)], rst.get("dash", ""))
            leg_svg.append(f'    <path data-legend-rel="{esc(rel)}" d="{ld}" fill="none" stroke="{rst["stroke"]}" stroke-width="1.8" stroke-linecap="round"/>')
            if rst.get("start"):
                leg_svg.append("    " + inline_end_glyph(rst["start"], cx, ym, math.pi, rst["stroke"]))
            if rst.get("end"):
                leg_svg.append("    " + inline_end_glyph(rst["end"], cx + 28.0, ym, 0.0, rst["stroke"]))
            leg_svg.append(f'    <text x="{cx + 35:.1f}" y="{ly:.1f}" font-family="{esc(font_family)}" font-size="9.5" fill="#1E293B">{esc(rlbl)}</text>')
            cx += iw
        ly += 16.0
    leg_h = max(46.0, ly - leg_y + 4.0)
    canvas_h = round(leg_y + leg_h + margin, 1)

    svg = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{canvas_w}" height="{canvas_h}" viewBox="0 0 {canvas_w} {canvas_h}" font-family="{esc(font_family)}">',
        f'  <metadata><pathway-meta skill="biological-mechanism-pathway-skill" nodes="{len(nodes)}" edges="{len(edges)}"/></metadata>',
        '  <g id="layer-background">',
        f'    <rect id="canvas-bg" x="0" y="0" width="{canvas_w}" height="{canvas_h}" fill="#FFFFFF"/>',
        f'    <text id="figure-title" x="{margin}" y="{margin + 18:.1f}" font-family="{esc(font_family)}" font-size="16.5" font-weight="700" fill="#0F172A">{esc(title)}</text>',
    ]
    if subtitle:
        svg.append(f'    <text id="figure-subtitle" x="{margin}" y="{margin + 36:.1f}" font-family="{esc(font_family)}" font-size="10.5" fill="#475569">{esc(subtitle)}</text>')
    svg.append('  </g>')

    # Compartments
    svg.append('  <g id="layer-compartments">')
    for c in comps:
        if c["id"] not in band_boxes:
            continue
        b = band_boxes[c["id"]]
        cs = comp_styles.get(c["type"], comp_styles["cytoplasm"])
        clbl = c["label"] or (cs["zh"] if is_zh else cs["en"])
        svg.append(f'    <g id="comp-{esc(c["id"])}" data-entity-id="{esc(c["id"])}" data-kind="container" data-bbox="{b["x"]},{b["y"]},{b["w"]},{b["h"]}">')
        svg.append(f'      <rect x="{b["x"]}" y="{b["y"]}" width="{b["w"]}" height="{b["h"]}" rx="12" fill="{cs["fill"]}" stroke="{cs["stroke"]}" stroke-width="{"2.2" if c["type"]=="membrane" else "1.4"}"/>')
        if c["type"] == "membrane":
            svg.append(f'      <line x1="{b["x"]+6}" y1="{b["y"]+5}" x2="{b["x"]+b["w"]-6}" y2="{b["y"]+5}" stroke="{cs["stroke"]}" stroke-opacity="0.45" stroke-width="1.2"/>')
            svg.append(f'      <line x1="{b["x"]+6}" y1="{b["y"]+b["h"]-5}" x2="{b["x"]+b["w"]-6}" y2="{b["y"]+b["h"]-5}" stroke="{cs["stroke"]}" stroke-opacity="0.45" stroke-width="1.2"/>')
        svg.append(f'      <text x="{b["x"]+14:.1f}" y="{b["y"]+19:.1f}" font-family="{esc(font_family)}" font-size="10.5" font-weight="700" fill="{cs["text"]}">{esc(clbl)}</text>')
        svg.append('    </g>')
    svg.append('  </g>')

    # Edges with port spreading
    svg.append('  <g id="layer-edges">')
    pills = []
    for e in edges:
        s, t = e["source"], e["target"]
        if s not in pos or t not in pos:
            continue
        p1, p2 = pos[s], pos[t]
        rel = e["relation"]
        rst = int_styles.get(rel, int_styles["activation"])
        if abs(p1["cy"] - p2["cy"]) < 24.0:
            if p1["cx"] < p2["cx"]:
                pts = [(p1["x"] + p1["w"], p1["cy"]), (p2["x"] - 2.0, p2["cy"])]
                ang_e, ang_s = 0.0, math.pi
            else:
                pts = [(p1["x"], p1["cy"]), (p2["x"] + p2["w"] + 2.0, p2["cy"])]
                ang_e, ang_s = math.pi, 0.0
            lx, ly_e = (pts[0][0] + pts[-1][0]) / 2, pts[0][1] - 9.0
        elif p1["cy"] < p2["cy"]:
            x1, y1 = p1["cx"], p1["y"] + p1["h"]
            x2, y2 = p2["cx"], p2["y"] - 2.0
            my = (y1 + y2) / 2.0
            pts = [((1-k/12)**3*x1 + 3*(1-k/12)**2*(k/12)*x1 + 3*(1-k/12)*(k/12)**2*x2 + (k/12)**3*x2,
                    (1-k/12)**3*y1 + 3*(1-k/12)**2*(k/12)*my + 3*(1-k/12)*(k/12)**2*my + (k/12)**3*y2) for k in range(13)]
            ang_e, ang_s = math.pi / 2, -math.pi / 2
            lx, ly_e = (x1 + x2) / 2, my
        else:
            # Upward feedback edge routed cleanly along right side margin
            rx = canvas_w - margin - 14.0
            pts = [(p1["x"] + p1["w"], p1["cy"]), (rx, p1["cy"]), (rx, p2["cy"]), (p2["x"] + p2["w"] + 2.0, p2["cy"])]
            ang_e, ang_s = math.pi, 0.0
            lx, ly_e = rx - 28.0, (p1["cy"] + p2["cy"]) / 2

        pd = polyline_d(pts, rst.get("dash", ""))
        svg.append(f'    <g id="edge-{esc(e["id"])}" data-edge-id="{esc(e["id"])}" data-relation="{esc(rel)}" data-marker-end="{esc(rst.get("end", ""))}" data-source-ref="{esc("; ".join(e["source_refs"]))}">')
        svg.append(f'      <path d="{pd}" fill="none" stroke="{rst["stroke"]}" stroke-width="1.9" stroke-linecap="round"/>')
        if rst.get("start"):
            svg.append("      " + inline_end_glyph(rst["start"], pts[0][0], pts[0][1], ang_s, rst["stroke"]))
        if rst.get("end"):
            svg.append("      " + inline_end_glyph(rst["end"], pts[-1][0], pts[-1][1], ang_e, rst["stroke"]))
        svg.append('    </g>')
        elbl = str(e.get("label", "")).strip()
        if rel == "uncertain" and "?" not in elbl:
            elbl = f"? {elbl}".strip()
        if elbl:
            pills.append({"lx": lx, "ly": ly_e, "ew": text_width(elbl, 8.8) + 10.0, "col": rst["stroke"], "txt": elbl})
    for lb in pills:
        svg.append(f'    <rect x="{lb["lx"] - lb["ew"]/2:.1f}" y="{lb["ly"] - 8:.1f}" width="{lb["ew"]:.1f}" height="15.5" rx="3.5" fill="#FFFFFF" fill-opacity="0.94" stroke="{lb["col"]}" stroke-opacity="0.35" stroke-width="0.7"/>')
        svg.append(f'    <text x="{lb["lx"]:.1f}" y="{lb["ly"] + 3:.1f}" text-anchor="middle" font-family="{esc(font_family)}" font-size="8.8" font-weight="600" fill="{lb["col"]}">{esc(lb["txt"])}</text>')
    svg.append('  </g>')

    # Entities + PTM badges
    svg.append('  <g id="layer-nodes">')
    for n in nodes:
        nid = n["id"]
        p, m = pos[nid], nmeta[nid]
        est = m["est"]
        svg.append(f'    <g id="node-{esc(nid)}" data-entity-id="{esc(nid)}" data-entity-type="{esc(n["entity_type"])}" data-container-id="{esc(n["compartment"])}" data-bbox="{p["x"]},{p["y"]},{p["w"]},{p["h"]}" data-source-ref="{esc("; ".join(n["source_refs"]))}">')
        svg.append(draw_bio_shape(est["shape"], p["x"], p["y"], p["w"], p["h"], est["fill"], est["stroke"], nid))
        tot_h = len(m["tl"]) * 13.5 + len(m["sl"]) * 11.0
        ty = p["cy"] - tot_h / 2 + 9.5
        for li, ln in enumerate(m["tl"]):
            svg.append(f'      <text id="node-{esc(nid)}-t{li}" x="{p["cx"]:.1f}" y="{ty:.1f}" text-anchor="middle" font-family="{esc(font_family)}" font-size="11.0" font-weight="700" fill="{est["text"]}">{esc(ln)}</text>')
            ty += 13.5
        for sl in m["sl"]:
            svg.append(f'      <text x="{p["cx"]:.1f}" y="{ty:.1f}" text-anchor="middle" font-family="{esc(font_family)}" font-size="9.0" fill="#475569">{esc(sl)}</text>')
            ty += 11.0
        if n["ptm"]:
            bx, by = p["x"] + p["w"] - 4.0, p["y"] + 4.0
            svg.append(f'      <circle cx="{bx:.1f}" cy="{by:.1f}" r="9.0" fill="#D55E00" stroke="#FFFFFF" stroke-width="1.2"/>')
            svg.append(f'      <text x="{bx:.1f}" y="{by + 3.2:.1f}" text-anchor="middle" font-family="{esc(font_family)}" font-size="8.2" font-weight="700" fill="#FFFFFF">{esc(n["ptm"][:3])}</text>')
        svg.append('    </g>')
    svg.append('  </g>')

    svg.append('  <g id="layer-annotations"></g>')
    svg.append('  <g id="layer-legend">')
    svg.append(f'    <rect id="legend-box" x="{margin}" y="{leg_y}" width="{leg_w}" height="{leg_h:.1f}" rx="8" fill="#F8FAFC" stroke="#CBD5E1" stroke-width="1.0"/>')
    svg.extend(leg_svg)
    svg.append('  </g>')
    svg.append('</svg>\n')

    trace = {
        "title": title,
        "containers": [{"id": c["id"], "label": c["label"], "source_refs": c["source_refs"]} for c in comps],
        "nodes": [{"id": n["id"], "label": n["label"], "entity_type": n["entity_type"], "ptm": n["ptm"], "source_refs": n["source_refs"]} for n in nodes],
        "edges": [{"id": e["id"], "relation": e["relation"], "source_refs": e["source_refs"]} for e in edges],
        "uncertain_items": [{"kind": "edge", "id": e["id"], "label": e.get("label", "")} for e in edges if e["relation"] == "uncertain"],
    }
    return "\n".join(svg), trace


def main() -> int:
    ap = argparse.ArgumentParser(description="Generate or edit biological mechanism/pathway SVG (Q3).")
    ap.add_argument("--mode", choices=["generate", "edit"], default="generate")
    ap.add_argument("--ir", "--spec", dest="ir", help="pathway_ir.json (generate mode)")
    ap.add_argument("--in-svg", help="Existing SVG (edit mode)")
    ap.add_argument("--patch", help="edit_patch.json (edit mode)")
    ap.add_argument("--text-replace", "--replace-text", dest="text_replace", action="append", default=[])
    ap.add_argument("--color-map", "--recolor", dest="color_map", action="append", default=[])
    ap.add_argument("--font-family", default=DEFAULT_FONT)
    ap.add_argument("--out-svg", required=True)
    ap.add_argument("--out-trace")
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
    if isinstance(ir, dict) and "generate_ir_example" in ir and not ir.get("nodes"):
        ir = ir["generate_ir_example"]
    spec = json.loads(SPEC_PATH.read_text(encoding="utf-8"))
    svg_txt, trace = compile_pathway(ir, spec, args.font_family)
    out_svg.parent.mkdir(parents=True, exist_ok=True)
    out_svg.write_text(svg_txt, encoding="utf-8")
    if args.out_trace:
        Path(args.out_trace).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out_trace).write_text(json.dumps(trace, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"ok": True, "mode": "generate", "out_svg": str(out_svg), "nodes": len(trace["nodes"]), "edges": len(trace["edges"])}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
