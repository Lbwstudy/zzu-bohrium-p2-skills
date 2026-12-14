#!/usr/bin/env python3
"""Phase 2 Builder & Source-Preserving Editor for scientific-schematic-skill (Q1)."""

from __future__ import annotations

import argparse
import csv
import hashlib
import html
import json
import math
import re
import sys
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


def normalize_ir(raw: dict[str, Any]) -> dict[str, Any]:
    ir = dict(raw)
    conts = []
    for i, c in enumerate(list(ir.get("containers") or []), 1):
        nc = dict(c)
        nc.setdefault("id", f"c{i}")
        nc["label"] = str(nc.get("label") or nc.get("name") or nc.get("title") or nc["id"])
        nc["parent_id"] = nc.get("parent_id") or nc.get("parent") or ""
        nc["source_refs"] = norm_refs(nc.get("source_refs") or nc.get("source_ref"))
        conts.append(nc)
    ir["containers"] = conts

    nodes = []
    for i, n in enumerate(list(ir.get("nodes") or []), 1):
        nn = dict(n)
        nn.setdefault("id", f"n{i}")
        nn["label"] = str(nn.get("label") or nn.get("name") or nn.get("title") or nn["id"])
        nn["container_id"] = str(nn.get("container_id") or nn.get("container") or nn.get("parent") or "")
        nn["category"] = str(nn.get("category") or nn.get("group") or "default")
        nn["source_refs"] = norm_refs(nn.get("source_refs") or nn.get("source_ref"))
        nodes.append(nn)
    ir["nodes"] = nodes

    edges = []
    for i, e in enumerate(list(ir.get("edges") or []), 1):
        ne = dict(e)
        ne.setdefault("id", f"e{i}")
        ne["source"] = str(ne.get("source") or ne.get("from") or "")
        ne["target"] = str(ne.get("target") or ne.get("to") or "")
        ne["relation"] = str(ne.get("relation") or ne.get("type") or ne.get("kind") or "causality").lower()
        ne["source_refs"] = norm_refs(ne.get("source_refs") or ne.get("source_ref"))
        edges.append(ne)
    ir["edges"] = edges
    return ir


def compile_schematic(raw_ir: dict[str, Any], spec: dict[str, Any], font_family: str, data_csv: Path | None = None) -> tuple[str, dict[str, Any]]:
    ir = normalize_ir(raw_ir)
    font_family = (font_family or DEFAULT_FONT).replace('"', "'")
    pal = spec["palette"]
    rels = spec["relations"]
    tok_keys = list(pal.keys())

    # Optional CSV binding
    if data_csv and data_csv.is_file():
        delim = "\t" if data_csv.suffix.lower() == ".tsv" else ","
        with data_csv.open("r", encoding="utf-8-sig", newline="") as f:
            rows = list(csv.DictReader(f, delimiter=delim))
        by_k = {}
        for r in rows:
            for k in ("id", "node_id", "label", "name"):
                if r.get(k):
                    by_k[str(r[k]).strip().lower()] = r
        val_f = (ir.get("data_binding") or {}).get("value_field", "value")
        unit = (ir.get("data_binding") or {}).get("value_unit", "")
        for n in ir["nodes"]:
            row = by_k.get(n["id"].lower()) or by_k.get(n["label"].lower())
            if row and row.get(val_f):
                n["value"] = row[val_f]
                n["value_label"] = f"{row[val_f]}{unit}"
                n["source_refs"].append(f"{data_csv.name}:{n['label']}")

    cats = {c["id"]: c for c in (ir.get("categories") or []) if c.get("id")}
    nodes, edges, containers = ir["nodes"], ir["edges"], ir["containers"]
    cont_by_id = {c["id"]: c for c in containers}
    title = str(ir.get("title", "Scientific Schematic"))
    subtitle = str(ir.get("subtitle", ""))
    is_zh = any(0x2E80 <= ord(c) <= 0x9FFF for c in title + " ".join(n["label"] for n in nodes))

    # Assign stages via explicit stage or BFS
    stage_of: dict[str, int] = {}
    for n in nodes:
        if n.get("stage") is not None:
            stage_of[n["id"]] = int(n["stage"])
    if len(stage_of) < len(nodes):
        adj = {n["id"]: [] for n in nodes}
        indeg = {n["id"]: 0 for n in nodes}
        for e in edges:
            if e["source"] in adj and e["target"] in adj and e["relation"] not in ("uncertain", "parallel"):
                adj[e["source"]].append(e["target"])
                indeg[e["target"]] += 1
        q = [nid for nid, d in indeg.items() if d == 0] or ([nodes[0]["id"]] if nodes else [])
        for nid in q:
            stage_of.setdefault(nid, 0)
        seen = set()
        while q:
            u = q.pop(0)
            if u in seen:
                continue
            seen.add(u)
            for v in adj[u]:
                stage_of.setdefault(v, stage_of[u] + 1)
                q.append(v)
        for n in nodes:
            stage_of.setdefault(n["id"], 0)

    stages = sorted(set(stage_of.values()))
    by_st: dict[int, list[dict[str, Any]]] = {s: [] for s in stages}
    for n in nodes:
        by_st[stage_of[n["id"]]].append(n)
    for s in stages:
        by_st[s].sort(key=lambda n: (n["container_id"], nodes.index(n)))

    # Measure nodes
    nmeta: dict[str, dict[str, Any]] = {}
    for idx_n, n in enumerate(nodes):
        cat = cats.get(n["category"], {})
        ctok = str(cat.get("color_token") or tok_keys[list(cats.keys()).index(n["category"]) % len(tok_keys)] if n["category"] in cats else tok_keys[idx_n % len(tok_keys)])
        tok = pal.get(ctok, pal["blue"])
        shape = str(n.get("shape") or cat.get("shape") or "rounded").lower()
        t_lines = wrap_lines(n["label"], 168.0, 11.5, 2)
        s_lines = wrap_lines(str(n.get("subtitle", "")), 168.0, 9.5, 2) if n.get("subtitle") else []
        v_lbl = str(n.get("value_label") or (n["value"] if n.get("value") is not None else "")).strip()
        cw = max([text_width(l, 11.5) for l in t_lines] + [text_width(l, 9.5) for l in s_lines] + [text_width(v_lbl, 9.2) + 18 if v_lbl else 0.0, 86.0])
        ch = len(t_lines) * 15.0 + len(s_lines) * 12.5 + (22.0 if v_lbl else 0.0)
        w = max(144.0, cw + 34.0) if shape != "diamond" else max(210.0, cw * 1.9 + 36.0)
        h = max(54.0, ch + 22.0) if shape != "diamond" else max(106.0, ch * 2.1 + 26.0)
        nmeta[n["id"]] = {"n": n, "tok": tok, "shape": shape, "t_lines": t_lines, "s_lines": s_lines, "v_lbl": v_lbl, "w": round(w, 1), "h": round(h, 1), "cat_label": str(cat.get("label", n["category"]))}

    # Layout LR with clean container padding
    margin = 28.0
    top_y = margin + 42.0 + (18.0 if subtitle else 0.0) + 34.0
    stage_gap, node_gap, cont_pad = 84.0, 28.0, 24.0
    pos: dict[str, dict[str, float]] = {}
    cur_x = margin + cont_pad
    prev_cs: set[str] = set()
    for si, s in enumerate(stages):
        st_nodes = by_st[s]
        cur_cs = {n["container_id"] for n in st_nodes if n["container_id"] in cont_by_id}
        if si > 0 and (cur_cs != prev_cs):
            cur_x += cont_pad * 1.2
        col_w = max((nmeta[n["id"]]["w"] for n in st_nodes), default=150.0)
        cur_y = top_y
        prev_c = None
        for n in st_nodes:
            cid = n["container_id"]
            if prev_c is not None and cid != prev_c:
                cur_y += cont_pad * 1.4
            m = nmeta[n["id"]]
            nx = cur_x + (col_w - m["w"]) / 2.0
            pos[n["id"]] = {"x": round(nx, 1), "y": round(cur_y, 1), "w": m["w"], "h": m["h"], "cx": round(nx + m["w"] / 2, 1), "cy": round(cur_y + m["h"] / 2, 1)}
            cur_y += m["h"] + node_gap
            prev_c = cid
        cur_x += col_w + stage_gap
        prev_cs = cur_cs

    # Center shorter columns vertically
    if pos:
        max_b = max(p["y"] + p["h"] for p in pos.values())
        for s in stages:
            st_ids = [n["id"] for n in by_st[s]]
            if not st_ids:
                continue
            lo = min(pos[i]["y"] for i in st_ids)
            hi = max(pos[i]["y"] + pos[i]["h"] for i in st_ids)
            dy = (max_b - top_y - (hi - lo)) / 2.0
            if dy > 4.0 and not any(by_st[s][k]["container_id"] for k in range(len(by_st[s]))):
                for i in st_ids:
                    pos[i]["y"] = round(pos[i]["y"] + dy, 1)
                    pos[i]["cy"] = round(pos[i]["cy"] + dy, 1)

    # Container bounding boxes (bottom-up)
    cboxes: dict[str, dict[str, float]] = {}
    for c in containers:
        cid = c["id"]
        m_ids = [n["id"] for n in nodes if n["container_id"] == cid and n["id"] in pos]
        if m_ids:
            x1 = min(pos[i]["x"] for i in m_ids) - cont_pad
            y1 = min(pos[i]["y"] for i in m_ids) - cont_pad - 20.0
            x2 = max(pos[i]["x"] + pos[i]["w"] for i in m_ids) + cont_pad
            y2 = max(pos[i]["y"] + pos[i]["h"] for i in m_ids) + cont_pad
            cboxes[cid] = {"x": round(x1, 1), "y": round(y1, 1), "w": round(x2 - x1, 1), "h": round(y2 - y1, 1)}

    diag_max_x = max([p["x"] + p["w"] for p in pos.values()] + [b["x"] + b["w"] for b in cboxes.values()] + [680.0])
    diag_max_y = max([p["y"] + p["h"] for p in pos.values()] + [b["y"] + b["h"] for b in cboxes.values()] + [300.0])
    has_fb = any(stage_of.get(e["source"], 0) > stage_of.get(e["target"], 0) for e in edges)
    fb_lane_y = diag_max_y + 28.0
    canvas_w = round(max(760.0, diag_max_x + margin + 20.0), 1)
    leg_y = round(fb_lane_y + (36.0 if has_fb else 0.0) + 14.0, 1)
    leg_w = canvas_w - 2 * margin

    active_cats = []
    for n in nodes:
        if n["category"] not in active_cats:
            active_cats.append(n["category"])
    active_rels = []
    for e in edges:
        if e["relation"] not in active_rels:
            active_rels.append(e["relation"])

    # Build legend rows
    leg_svg = []
    lx0 = margin + 92.0
    ly = leg_y + 20.0
    if active_cats:
        eh = "实体分类:" if is_zh else "Entities:"
        leg_svg.append(f'    <text x="{margin + 12:.1f}" y="{ly:.1f}" font-family="{esc(font_family)}" font-size="9.5" font-weight="700" fill="#334155">{eh}</text>')
        cx = lx0
        for ci, cid in enumerate(active_cats):
            cat = cats.get(cid, {})
            lbl = str(cat.get("label", cid))
            tok = pal.get(str(cat.get("color_token", tok_keys[ci % len(tok_keys)])), pal["blue"])
            iw = max(84.0, 26.0 + text_width(lbl, 9.5) + 14.0)
            if cx > lx0 and cx + iw > margin + leg_w - 12.0:
                cx = lx0
                ly += 22.0
            leg_svg.append(f'    <rect data-legend-cat="{esc(cid)}" x="{cx:.1f}" y="{ly - 9:.1f}" width="16" height="11" rx="3" fill="{tok["fill"]}" stroke="{tok["stroke"]}" stroke-width="1.3"/>')
            leg_svg.append(f'    <text x="{cx + 22:.1f}" y="{ly:.1f}" font-family="{esc(font_family)}" font-size="9.5" fill="#1E293B">{esc(lbl)}</text>')
            cx += iw
        ly += 24.0
    if active_rels:
        rh = "关系类型:" if is_zh else "Relations:"
        leg_svg.append(f'    <text x="{margin + 12:.1f}" y="{ly:.1f}" font-family="{esc(font_family)}" font-size="9.5" font-weight="700" fill="#334155">{rh}</text>')
        cx = lx0
        for rel in active_rels:
            rst = rels.get(rel, rels["causality"])
            rlbl = rst["zh"] if is_zh else rst["en"]
            iw = max(108.0, 40.0 + text_width(rlbl, 9.5) + 14.0)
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
        f'  <metadata><schematic-meta skill="scientific-schematic-skill" nodes="{len(nodes)}" edges="{len(edges)}"/></metadata>',
        '  <g id="layer-background">',
        f'    <rect id="canvas-bg" x="0" y="0" width="{canvas_w}" height="{canvas_h}" fill="#FFFFFF"/>',
        f'    <text id="figure-title" x="{margin}" y="{margin + 18:.1f}" font-family="{esc(font_family)}" font-size="16.5" font-weight="700" fill="#0F172A">{esc(title)}</text>',
    ]
    if subtitle:
        svg.append(f'    <text id="figure-subtitle" x="{margin}" y="{margin + 36:.1f}" font-family="{esc(font_family)}" font-size="10.5" fill="#475569">{esc(subtitle)}</text>')
    svg.append('  </g>')

    # Containers
    svg.append('  <g id="layer-containers">')
    for c in containers:
        cid = c["id"]
        if cid not in cboxes:
            continue
        b = cboxes[cid]
        tok = pal.get(str(c.get("color_token", "slate")), pal["slate"])
        svg.append(f'    <g id="container-{esc(cid)}" data-entity-id="{esc(cid)}" data-kind="container" data-bbox="{b["x"]},{b["y"]},{b["w"]},{b["h"]}" data-source-ref="{esc("; ".join(c["source_refs"]))}">')
        svg.append(f'      <rect x="{b["x"]}" y="{b["y"]}" width="{b["w"]}" height="{b["h"]}" rx="10" fill="{tok["fill"]}" fill-opacity="0.45" stroke="{tok["stroke"]}" stroke-width="1.5"/>')
        svg.append(f'      <text x="{b["x"] + 12:.1f}" y="{b["y"] + 18:.1f}" font-family="{esc(font_family)}" font-size="11.0" font-weight="700" fill="{tok["text"]}">{esc(c["label"])}</text>')
        svg.append('    </g>')
    svg.append('  </g>')

    # Edges
    svg.append('  <g id="layer-edges">')
    lbl_pills = []
    fb_i = 0
    for e in edges:
        s, t = e["source"], e["target"]
        if s not in pos or t not in pos:
            continue
        p1, p2 = pos[s], pos[t]
        rel = e["relation"]
        rst = rels.get(rel, rels["causality"])
        st1, st2 = stage_of[s], stage_of[t]
        if st1 == st2:
            if p1["cy"] < p2["cy"]:
                pts = [(p1["cx"], p1["y"] + p1["h"]), (p2["cx"], p2["y"])]
                ang_e, ang_s = math.pi / 2, -math.pi / 2
            else:
                pts = [(p1["cx"], p1["y"]), (p2["cx"], p2["y"] + p2["h"])]
                ang_e, ang_s = -math.pi / 2, math.pi / 2
            lx, ly_e = (pts[0][0] + pts[-1][0]) / 2, (pts[0][1] + pts[-1][1]) / 2
        elif st1 > st2:
            ly_fb = fb_lane_y + fb_i * 22.0
            fb_i += 1
            pts = [(p1["cx"], p1["y"] + p1["h"]), (p1["cx"], ly_fb), (p2["cx"], ly_fb), (p2["cx"], p2["y"] + p2["h"])]
            ang_e, ang_s = -math.pi / 2, math.pi / 2
            lx, ly_e = (p1["cx"] + p2["cx"]) / 2, ly_fb
        else:
            x1, y1 = p1["x"] + p1["w"], p1["cy"]
            x2, y2 = p2["x"], p2["cy"]
            dx = max(24.0, (x2 - x1) * 0.45)
            pts = [( (1-k/14)**3*x1 + 3*(1-k/14)**2*(k/14)*(x1+dx) + 3*(1-k/14)*(k/14)**2*(x2-dx) + (k/14)**3*x2,
                     (1-k/14)**3*y1 + 3*(1-k/14)**2*(k/14)*y1 + 3*(1-k/14)*(k/14)**2*y2 + (k/14)**3*y2 ) for k in range(15)]
            ang_e, ang_s = 0.0, math.pi
            lx, ly_e = pts[7][0], pts[7][1] - (8.0 if abs(y1 - y2) < 4 else 0.0)

        pd = polyline_d(pts, rst.get("dash", ""))
        svg.append(f'    <g id="edge-{esc(e["id"])}" data-edge-id="{esc(e["id"])}" data-relation="{esc(rel)}" data-marker-end="{esc(rst.get("end", ""))}" data-source-ref="{esc("; ".join(e["source_refs"]))}">')
        svg.append(f'      <path d="{pd}" fill="none" stroke="{rst["stroke"]}" stroke-width="1.8" stroke-linecap="round"/>')
        if rst.get("start"):
            svg.append("      " + inline_end_glyph(rst["start"], pts[0][0], pts[0][1], ang_s, rst["stroke"]))
        if rst.get("end"):
            svg.append("      " + inline_end_glyph(rst["end"], pts[-1][0], pts[-1][1], ang_e, rst["stroke"]))
        svg.append('    </g>')
        elbl = str(e.get("label", "")).strip()
        if rel == "uncertain" and "?" not in elbl:
            elbl = f"? {elbl}".strip()
        if elbl:
            ew = text_width(elbl, 9.2) + 12.0
            lbl_pills.append({"lx": lx, "ly": ly_e, "ew": ew, "eh": 16.5, "col": rst["stroke"], "txt": elbl})

    for i in range(len(lbl_pills)):
        for j in range(i):
            a, b = lbl_pills[i], lbl_pills[j]
            if abs(a["lx"] - b["lx"]) < (a["ew"] + b["ew"]) / 2 + 4 and abs(a["ly"] - b["ly"]) < 18:
                a["ly"] += 20.0
    for lb in lbl_pills:
        svg.append(f'    <rect x="{lb["lx"] - lb["ew"]/2:.1f}" y="{lb["ly"] - lb["eh"]/2:.1f}" width="{lb["ew"]:.1f}" height="{lb["eh"]:.1f}" rx="4" fill="#FFFFFF" fill-opacity="0.95" stroke="{lb["col"]}" stroke-opacity="0.4" stroke-width="0.8"/>')
        svg.append(f'    <text x="{lb["lx"]:.1f}" y="{lb["ly"] + 3.2:.1f}" text-anchor="middle" font-family="{esc(font_family)}" font-size="9.2" fill="{lb["col"]}">{esc(lb["txt"])}</text>')
    svg.append('  </g>')

    # Nodes
    svg.append('  <g id="layer-nodes">')
    for n in nodes:
        nid = n["id"]
        p, m = pos[nid], nmeta[nid]
        tok = m["tok"]
        svg.append(f'    <g id="node-{esc(nid)}" data-entity-id="{esc(nid)}" data-container-id="{esc(n["container_id"])}" data-category="{esc(n["category"])}" data-bbox="{p["x"]},{p["y"]},{p["w"]},{p["h"]}" data-source-ref="{esc("; ".join(n["source_refs"]))}">')
        if m["shape"] == "diamond":
            pts_d = f'{p["cx"]:.1f},{p["y"]:.1f} {p["x"]+p["w"]:.1f},{p["cy"]:.1f} {p["cx"]:.1f},{p["y"]+p["h"]:.1f} {p["x"]:.1f},{p["cy"]:.1f}'
            svg.append(f'      <polygon id="node-{esc(nid)}-shape" points="{pts_d}" fill="{tok["fill"]}" stroke="{tok["stroke"]}" stroke-width="1.6"/>')
        else:
            rx = round(p["h"] / 2, 1) if m["shape"] == "pill" else (2 if m["shape"] == "rect" else 8)
            svg.append(f'      <rect id="node-{esc(nid)}-shape" x="{p["x"]}" y="{p["y"]}" width="{p["w"]}" height="{p["h"]}" rx="{rx}" fill="{tok["fill"]}" stroke="{tok["stroke"]}" stroke-width="1.6"/>')
        tot_h = len(m["t_lines"]) * 14.5 + len(m["s_lines"]) * 12.0 + (20.0 if m["v_lbl"] else 0.0)
        ty = p["cy"] - tot_h / 2.0 + 10.5
        for li, tl in enumerate(m["t_lines"]):
            svg.append(f'      <text id="node-{esc(nid)}-title{li}" x="{p["cx"]:.1f}" y="{ty:.1f}" text-anchor="middle" font-family="{esc(font_family)}" font-size="11.5" font-weight="600" fill="{tok["text"]}">{esc(tl)}</text>')
            ty += 14.5
        for sl in m["s_lines"]:
            svg.append(f'      <text x="{p["cx"]:.1f}" y="{ty:.1f}" text-anchor="middle" font-family="{esc(font_family)}" font-size="9.5" fill="#334155">{esc(sl)}</text>')
            ty += 12.0
        if m["v_lbl"]:
            bw = round(text_width(m["v_lbl"], 9.0) + 14.0, 1)
            by = ty - 6.0
            svg.append(f'      <rect x="{p["cx"] - bw/2:.1f}" y="{by:.1f}" width="{bw}" height="15.5" rx="7.7" fill="{tok["badge"]}"/>')
            svg.append(f'      <text x="{p["cx"]:.1f}" y="{by + 11.0:.1f}" text-anchor="middle" font-family="{esc(font_family)}" font-size="9.0" font-weight="600" fill="#FFFFFF">{esc(m["v_lbl"])}</text>')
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
        "containers": [{"id": c["id"], "label": c["label"], "source_refs": c["source_refs"]} for c in containers],
        "nodes": [{"id": n["id"], "label": n["label"], "source_refs": n["source_refs"]} for n in nodes],
        "edges": [{"id": e["id"], "relation": e["relation"], "source_refs": e["source_refs"]} for e in edges],
        "uncertain_items": [{"kind": "edge", "id": e["id"], "label": e.get("label", "")} for e in edges if e["relation"] == "uncertain"],
    }
    return "\n".join(svg), trace


def main() -> int:
    ap = argparse.ArgumentParser(description="Generate or source-preservingly edit scientific schematic SVG (Q1).")
    ap.add_argument("--mode", choices=["generate", "edit"], default="generate")
    ap.add_argument("--ir", "--spec", dest="ir", help="schematic_ir.json (generate mode)")
    ap.add_argument("--in-svg", help="Existing SVG (edit mode)")
    ap.add_argument("--patch", help="edit_patch.json (edit mode)")
    ap.add_argument("--text-replace", "--replace-text", dest="text_replace", action="append", default=[])
    ap.add_argument("--color-map", "--recolor", dest="color_map", action="append", default=[])
    ap.add_argument("--data-csv", help="Optional CSV/TSV for live value binding")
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
    if isinstance(ir, dict) and "generate_ir_example" in ir and not ir.get("nodes"):
        ir = ir["generate_ir_example"]
    spec = json.loads(SPEC_PATH.read_text(encoding="utf-8"))
    svg_txt, trace = compile_schematic(ir, spec, args.font_family, Path(args.data_csv) if args.data_csv else None)
    out_svg.parent.mkdir(parents=True, exist_ok=True)
    out_svg.write_text(svg_txt, encoding="utf-8")
    if args.out_trace:
        Path(args.out_trace).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out_trace).write_text(json.dumps(trace, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"ok": True, "mode": "generate", "out_svg": str(out_svg), "nodes": len(trace["nodes"]), "edges": len(trace["edges"])}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
