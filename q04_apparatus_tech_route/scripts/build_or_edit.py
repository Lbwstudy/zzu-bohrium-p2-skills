#!/usr/bin/env python3
"""Phase 2 Build / Edit: Dual-Archetype Apparatus & Technical Route SVG Engine (apparatus-tech-route-skill)."""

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
    "Engineering_Clean": {
        "bg": "#FFFFFF", "ink": "#14213D", "muted": "#4A5568", "border": "#CBD5E1",
        "zone_bg": "#F8FAFC", "zone_accent": "#1D4ED8",
        "equip": {
            "reactor": ("#EFF6FF", "#1D4ED8"),
            "pump": ("#ECFEFF", "#0E7490"),
            "valve": ("#FEF3C7", "#B45309"),
            "sensor": ("#F5F3FF", "#6D28D9"),
            "chamber": ("#F0FDF4", "#15803D"),
            "column": ("#FFF7ED", "#C2410C"),
            "detector": ("#FDF2F8", "#BE185D"),
            "filter": ("#F1F5F9", "#334155"),
            "unit": ("#F8FAFC", "#1E40AF"),
        },
        "flows": {
            "material": ("#1D4ED8", 2.3, "", "arrow"),
            "energy": ("#DC2626", 2.3, "", "arrow"),
            "information": ("#6D28D9", 2.0, "6,4", "open_arrow"),
            "control": ("#0F766E", 2.0, "5,3", "diamond"),
            "recycle": ("#0369A1", 2.1, "8,4", "arrow"),
            "waste": ("#64748B", 1.9, "3,3", "open_arrow"),
            "uncertain": ("#B45309", 1.9, "4,4", "open_arrow"),
        },
        "phase_colors": ["#1D4ED8", "#0F766E", "#6D28D9", "#B45309", "#BE185D", "#334155"],
    },
    "Nature_Tech": {
        "bg": "#FFFFFF", "ink": "#1F2937", "muted": "#4B5563", "border": "#D1D5DB",
        "zone_bg": "#F9FAFB", "zone_accent": "#0F766E",
        "equip": {
            "reactor": ("#E6F4F1", "#0F766E"),
            "pump": ("#E8F1FA", "#1E4E8C"),
            "valve": ("#FEF3E2", "#B45309"),
            "sensor": ("#F3ECFA", "#6D28D9"),
            "chamber": ("#ECFDF5", "#047857"),
            "column": ("#FFF1F2", "#BE123C"),
            "detector": ("#EEF2FF", "#4338CA"),
            "filter": ("#F3F4F6", "#374151"),
            "unit": ("#F8FAFC", "#0F766E"),
        },
        "flows": {
            "material": ("#0F766E", 2.3, "", "arrow"),
            "energy": ("#C2410C", 2.3, "", "arrow"),
            "information": ("#4338CA", 2.0, "6,4", "open_arrow"),
            "control": ("#6D28D9", 2.0, "5,3", "diamond"),
            "recycle": ("#0369A1", 2.1, "8,4", "arrow"),
            "waste": ("#6B7280", 1.9, "3,3", "open_arrow"),
            "uncertain": ("#B45309", 1.9, "4,4", "open_arrow"),
        },
        "phase_colors": ["#0F766E", "#1E4E8C", "#4338CA", "#B45309", "#BE123C", "#374151"],
    },
    "Academic_CJK": {
        "bg": "#FFFFFF", "ink": "#172033", "muted": "#475569", "border": "#CBD5E1",
        "zone_bg": "#F8FAFC", "zone_accent": "#1E40AF",
        "equip": {
            "reactor": ("#EFF6FF", "#1E40AF"),
            "pump": ("#E0F2FE", "#0369A1"),
            "valve": ("#FEF3C7", "#B45309"),
            "sensor": ("#F3E8FF", "#7E22CE"),
            "chamber": ("#DCFCE7", "#15803D"),
            "column": ("#FFEDD5", "#C2410C"),
            "detector": ("#FCE7F3", "#BE185D"),
            "filter": ("#F1F5F9", "#334155"),
            "unit": ("#F8FAFC", "#1E40AF"),
        },
        "flows": {
            "material": ("#1E40AF", 2.3, "", "arrow"),
            "energy": ("#DC2626", 2.3, "", "arrow"),
            "information": ("#7E22CE", 2.0, "6,4", "open_arrow"),
            "control": ("#0F766E", 2.0, "5,3", "diamond"),
            "recycle": ("#0284C7", 2.1, "8,4", "arrow"),
            "waste": ("#64748B", 1.9, "3,3", "open_arrow"),
            "uncertain": ("#D97706", 1.9, "4,4", "open_arrow"),
        },
        "phase_colors": ["#1E40AF", "#0F766E", "#7E22CE", "#C2410C", "#BE185D", "#334155"],
    },
}

EQUIP_LABELS_EN = {
    "reactor": "Reactor / Vessel", "pump": "Pump / Feed", "valve": "Valve / Regulator",
    "sensor": "Sensor / Probe", "chamber": "Chamber / Stage", "column": "Column / Separator",
    "detector": "Detector / Analyzer", "filter": "Filter / Trap", "unit": "Process Unit",
}
EQUIP_LABELS_ZH = {
    "reactor": "反应器/容器", "pump": "泵/进料单元", "valve": "阀门/调节器",
    "sensor": "传感器/探头", "chamber": "腔室/工位", "column": "分离柱/塔",
    "detector": "检测器/分析仪", "filter": "过滤器/捕集器", "unit": "功能单元",
}
FLOW_LABELS_EN = {
    "material": "Material Flow", "energy": "Energy / Thermal", "information": "Data / Signal",
    "control": "Control Loop", "recycle": "Recycle / Return", "waste": "Exhaust / Waste",
    "uncertain": "Inferred / Uncertain",
}
FLOW_LABELS_ZH = {
    "material": "物质流", "energy": "能量/热流", "information": "信号/数据流",
    "control": "控制回路", "recycle": "循环/回流", "waste": "尾气/废液",
    "uncertain": "推测/待定流",
}


def has_cjk(s: str) -> bool:
    return any(0x2E80 <= ord(c) <= 0x9FFF for c in (s or ""))


def norm_equip_type(raw: Any) -> str:
    s = str(raw or "unit").strip().lower().replace("-", "_").replace(" ", "_")
    aliases = {
        "vessel": "reactor", "furnace": "reactor", "oven": "reactor", "mixer": "reactor", "tank": "reactor",
        "compressor": "pump", "blower": "pump", "syringe": "pump", "injector": "pump", "feeder": "pump",
        "regulator": "valve", "mfc": "valve", "controller": "valve", "switch": "valve",
        "probe": "sensor", "thermocouple": "sensor", "gauge": "sensor", "meter": "sensor", "monitor": "sensor",
        "stage": "chamber", "cell": "chamber", "glovebox": "chamber", "holder": "chamber", "incubator": "chamber",
        "separator": "column", "tower": "column", "chromatograph": "column", "condenser": "column", "exchanger": "column",
        "analyzer": "detector", "spectrometer": "detector", "camera": "detector", "microscope": "detector", "ms": "detector", "daq": "detector",
        "trap": "filter", "membrane": "filter", "scrubber": "filter", "dryer": "filter",
    }
    if s in EQUIP_LABELS_EN:
        return s
    for k, v in aliases.items():
        if k in s:
            return v
    return "unit"


def norm_flow_type(raw: Any) -> str:
    s = str(raw or "material").strip().lower().replace("-", "_").replace(" ", "_")
    aliases = {
        "mass": "material", "fluid": "material", "gas": "material", "liquid": "material", "sample": "material", "feed": "material", "product": "material",
        "heat": "energy", "power": "energy", "laser": "energy", "light": "energy", "optical": "energy", "electric": "energy", "thermal": "energy",
        "data": "information", "signal": "information", "telemetry": "information", "readout": "information", "digital": "information",
        "feedback": "control", "pid": "control", "command": "control", "trigger": "control",
        "return": "recycle", "loop": "recycle", "recirculate": "recycle", "reflux": "recycle",
        "exhaust": "waste", "vent": "waste", "drain": "waste", "purge": "waste",
        "inferred": "uncertain", "hypothesized": "uncertain", "optional": "uncertain",
    }
    if s in FLOW_LABELS_EN:
        return s
    for k, v in aliases.items():
        if k in s:
            return v
    return "material"


def draw_equip_shape(etype: str, x: float, y: float, w: float, h: float, fill: str, stroke: str) -> str:
    if etype == "reactor":
        cap = min(14.0, h * 0.18)
        return (
            f'<rect x="{x:.1f}" y="{y + cap/2:.1f}" width="{w:.1f}" height="{h - cap:.1f}" rx="8" fill="{fill}" stroke="{stroke}" stroke-width="2.0"/>'
            f'<ellipse cx="{x + w/2:.1f}" cy="{y + cap/2:.1f}" rx="{w/2:.1f}" ry="{cap/2:.1f}" fill="{fill}" stroke="{stroke}" stroke-width="1.8"/>'
            f'<path d="M {x:.1f},{y + h - cap/2:.1f} A {w/2:.1f},{cap/2:.1f} 0 0 0 {x + w:.1f},{y + h - cap/2:.1f}" fill="none" stroke="{stroke}" stroke-width="1.8"/>'
        )
    if etype == "pump":
        r = 8.5
        cx, cy = x + w - 16, y + 15
        return (
            f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="12" fill="{fill}" stroke="{stroke}" stroke-width="2.0"/>'
            f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r:.1f}" fill="#FFFFFF" stroke="{stroke}" stroke-width="1.4"/>'
            f'<polygon points="{cx - r*0.42:.1f},{cy - r*0.48:.1f} {cx + r*0.62:.1f},{cy:.1f} {cx - r*0.42:.1f},{cy + r*0.48:.1f}" fill="{stroke}"/>'
        )
    if etype == "valve":
        vx, vy = x + w - 28, y + 10
        return (
            f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="10" fill="{fill}" stroke="{stroke}" stroke-width="2.0"/>'
            f'<polygon points="{vx:.1f},{vy:.1f} {vx + 10:.1f},{vy + 6:.1f} {vx:.1f},{vy + 12:.1f}" fill="{stroke}"/>'
            f'<polygon points="{vx + 20:.1f},{vy:.1f} {vx + 10:.1f},{vy + 6:.1f} {vx + 20:.1f},{vy + 12:.1f}" fill="{stroke}"/>'
        )
    if etype == "sensor":
        cx, cy = x + w - 18, y + 16
        return (
            f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="14" fill="{fill}" stroke="{stroke}" stroke-width="2.0"/>'
            f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="8" fill="#FFFFFF" stroke="{stroke}" stroke-width="1.5"/>'
            f'<line x1="{cx - 5:.1f}" y1="{cy:.1f}" x2="{cx + 5:.1f}" y2="{cy:.1f}" stroke="{stroke}" stroke-width="1.4"/>'
        )
    if etype == "chamber":
        return (
            f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="10" fill="{fill}" stroke="{stroke}" stroke-width="2.1"/>'
            f'<rect x="{x + 5:.1f}" y="{y + 5:.1f}" width="{w - 10:.1f}" height="{h - 10:.1f}" rx="6" fill="none" stroke="{stroke}" stroke-width="1.0" stroke-opacity="0.45"/>'
        )
    if etype == "column":
        return (
            f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="16" fill="{fill}" stroke="{stroke}" stroke-width="2.0"/>'
            f'<line x1="{x + 12:.1f}" y1="{y + 12:.1f}" x2="{x + w - 12:.1f}" y2="{y + 12:.1f}" stroke="{stroke}" stroke-width="1.0" stroke-opacity="0.45"/>'
            f'<line x1="{x + 12:.1f}" y1="{y + h - 12:.1f}" x2="{x + w - 12:.1f}" y2="{y + h - 12:.1f}" stroke="{stroke}" stroke-width="1.0" stroke-opacity="0.45"/>'
        )
    if etype == "detector":
        cut = 12.0
        pts = f"{x + cut:.1f},{y:.1f} {x + w:.1f},{y:.1f} {x + w - cut:.1f},{y + h:.1f} {x:.1f},{y + h:.1f}"
        return f'<polygon points="{pts}" fill="{fill}" stroke="{stroke}" stroke-width="2.0" stroke-linejoin="round"/>'
    if etype == "filter":
        return (
            f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="8" fill="{fill}" stroke="{stroke}" stroke-width="2.0"/>'
            f'<line x1="{x + w - 24:.1f}" y1="{y + 8:.1f}" x2="{x + w - 10:.1f}" y2="{y + 22:.1f}" stroke="{stroke}" stroke-width="1.2" stroke-opacity="0.6"/>'
            f'<line x1="{x + w - 18:.1f}" y1="{y + 8:.1f}" x2="{x + w - 10:.1f}" y2="{y + 16:.1f}" stroke="{stroke}" stroke-width="1.2" stroke-opacity="0.6"/>'
        )
    return f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="9" fill="{fill}" stroke="{stroke}" stroke-width="2.0"/>'


def route_orthogonal(a: tuple[float, float, float, float], b: tuple[float, float, float, float], lane_shift: float = 0.0) -> list[tuple[float, float]]:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    acx, acy = ax + aw / 2.0, ay + ah / 2.0
    bcx, bcy = bx + bw / 2.0, by + bh / 2.0
    dx, dy = bcx - acx, bcy - acy
    if abs(dx) >= abs(dy) * 0.7:
        if dx >= 0:
            sx, sy = ax + aw, acy + lane_shift
            tx, ty = bx, bcy + lane_shift
        else:
            sx, sy = ax, acy + lane_shift
            tx, ty = bx + bw, bcy + lane_shift
        if abs(sy - ty) < 4.0:
            return [(sx, sy), (tx, ty)]
        mx = (sx + tx) / 2.0 + lane_shift * 0.6
        return [(sx, sy), (mx, sy), (mx, ty), (tx, ty)]
    else:
        if dy >= 0:
            sx, sy = acx + lane_shift, ay + ah
            tx, ty = bcx + lane_shift, by
        else:
            sx, sy = acx + lane_shift, ay
            tx, ty = bcx + lane_shift, by + bh
        if abs(sx - tx) < 4.0:
            return [(sx, sy), (tx, ty)]
        my = (sy + ty) / 2.0 + lane_shift * 0.6
        return [(sx, sy), (sx, my), (tx, my), (tx, ty)]


def render_legend_block(
    canvas_w: float,
    y_start: float,
    items: list[tuple[str, str, str, str]],
    p: dict[str, Any],
) -> tuple[str, float]:
    """Render multi-row wrapping legend. items: (kind='cat'|'rel', key, label, color_or_style)."""
    if not items:
        return "", y_start
    pad_x = 36.0
    max_x = canvas_w - 36.0
    cx = pad_x + 14.0
    row_h = 26.0
    rows: list[list[tuple[str, str, str, str, float]]] = [[]]
    for kind, key, label, col in items:
        iw = 32.0 + text_width(label, 11.5) + 22.0
        if rows[-1] and cx + iw > max_x - 14.0:
            rows.append([])
            cx = pad_x + 14.0
        rows[-1].append((kind, key, label, col, iw))
        cx += iw
    box_h = 22.0 + len(rows) * row_h + 8.0
    parts = [
        f'<g id="layer-legend">',
        f'<rect x="{pad_x:.1f}" y="{y_start:.1f}" width="{canvas_w - 2*pad_x:.1f}" height="{box_h:.1f}" rx="8" fill="#F8FAFC" stroke="{p["border"]}" stroke-width="1.1"/>',
    ]
    for r_idx, row in enumerate(rows):
        ry = y_start + 24.0 + r_idx * row_h
        rx = pad_x + 16.0
        for kind, key, label, col, iw in row:
            if kind == "cat":
                fill, stroke = p["equip"].get(key, ("#F8FAFC", col))
                parts.append(
                    f'<g data-legend-cat="{esc(key)}">'
                    f'<rect x="{rx:.1f}" y="{ry - 9:.1f}" width="18" height="13" rx="3" fill="{fill}" stroke="{stroke}" stroke-width="1.6"/>'
                    f'<text x="{rx + 24:.1f}" y="{ry + 2:.1f}" font-size="11.5" fill="{p["ink"]}">{esc(label)}</text>'
                    f'</g>'
                )
            else:
                fcol, sw, dash, end_g = p["flows"].get(key, (col, 2.0, "", "arrow"))
                d = polyline_d([(rx, ry - 2), (rx + 22, ry - 2)], dash)
                parts.append(
                    f'<g data-legend-rel="{esc(key)}">'
                    f'<path d="{d}" fill="none" stroke="{fcol}" stroke-width="{sw:.1f}"/>'
                    f'{inline_end_glyph(end_g, rx + 24, ry - 2, 0.0, fcol)}'
                    f'<text x="{rx + 30:.1f}" y="{ry + 2:.1f}" font-size="11.5" fill="{p["ink"]}">{esc(label)}</text>'
                    f'</g>'
                )
            rx += iw
    parts.append("</g>")
    return "\n".join(parts), y_start + box_h


def build_apparatus_svg(spec: dict[str, Any], preset_name: str, font_family: str) -> tuple[str, dict[str, Any]]:
    p = PRESETS.get(preset_name, PRESETS["Engineering_Clean"])
    title = str(spec.get("title") or "Experimental Apparatus & Process Schematic")
    subtitle = str(spec.get("subtitle") or "")
    cjk = has_cjk(title + subtitle + json.dumps(spec, ensure_ascii=False))
    eq_labels = EQUIP_LABELS_ZH if cjk else EQUIP_LABELS_EN
    fl_labels = FLOW_LABELS_ZH if cjk else FLOW_LABELS_EN

    raw_zones = spec.get("zones") or spec.get("containers") or spec.get("stages") or []
    raw_nodes = spec.get("nodes") or spec.get("units") or spec.get("equipment") or spec.get("components") or []
    raw_edges = spec.get("edges") or spec.get("flows") or spec.get("connections") or []

    # Normalize zones
    zones: list[dict[str, Any]] = []
    zone_ids: dict[str, int] = {}
    for idx, z in enumerate(raw_zones):
        zid = str(z.get("id") or f"zone_{idx+1}")
        zones.append({
            "id": zid,
            "label": str(z.get("label") or z.get("title") or z.get("name") or f"Zone {idx+1}"),
            "source_refs": norm_refs(z.get("source_refs") or z.get("source_ref")),
        })
        zone_ids[zid] = idx

    # Normalize nodes
    nodes: list[dict[str, Any]] = []
    for idx, n in enumerate(raw_nodes):
        nid = str(n.get("id") or f"unit_{idx+1}")
        etype = norm_equip_type(n.get("type") or n.get("kind") or n.get("equipment_type") or n.get("category"))
        zref = str(n.get("zone") or n.get("container") or n.get("stage") or (zones[0]["id"] if zones else ""))
        if zref and zref not in zone_ids and zones:
            zref = zones[0]["id"]
        nodes.append({
            "id": nid,
            "label": str(n.get("label") or n.get("name") or n.get("title") or nid),
            "sublabel": str(n.get("sublabel") or n.get("params") or n.get("specs") or n.get("subtitle") or ""),
            "type": etype,
            "zone": zref,
            "step": n.get("step") or n.get("step_number"),
            "col": n.get("col"),
            "row": n.get("row"),
            "source_refs": norm_refs(n.get("source_refs") or n.get("source_ref")),
        })

    # If no zones specified, group into 1 implicit stage or auto-grid
    pad_x = 36.0
    title_lines = wrap_lines(title, 1180.0, 21.0, 2)
    sub_lines = wrap_lines(subtitle, 1180.0, 12.5, 2) if subtitle else []
    header_h = 26.0 + len(title_lines) * 28.0 + (len(sub_lines) * 18.0 + 8.0 if sub_lines else 6.0)
    top_y = header_h + 10.0

    node_w, node_h = 198.0, 76.0
    gap_x, gap_y = 48.0, 42.0
    zone_boxes: list[tuple[dict[str, Any], tuple[float, float, float, float]]] = []
    node_boxes: dict[str, tuple[float, float, float, float]] = {}

    if zones:
        # Place zones horizontally (if <=4) or 2 rows
        z_cols = min(len(zones), 4)
        z_rows = math.ceil(len(zones) / z_cols)
        grouped: dict[str, list[dict[str, Any]]] = {z["id"]: [] for z in zones}
        for n in nodes:
            grouped.setdefault(n["zone"] or zones[0]["id"], []).append(n)
        max_per_zone = max((len(v) for v in grouped.values()), default=1)
        inner_cols = 1 if (z_cols >= 3 and max_per_zone <= 4) else (2 if max_per_zone >= 4 else 1)
        zone_w = inner_cols * node_w + (inner_cols - 1) * 28.0 + 40.0
        canvas_w = max(1240.0, pad_x * 2 + z_cols * zone_w + (z_cols - 1) * 26.0)
        zone_w = (canvas_w - pad_x * 2 - (z_cols - 1) * 26.0) / z_cols
        node_w_eff = min(215.0, (zone_w - 40.0 - (inner_cols - 1) * 24.0) / inner_cols)

        cur_y = top_y
        for zr in range(z_rows):
            row_zones = zones[zr * z_cols:(zr + 1) * z_cols]
            row_max_rows = max((math.ceil(max(1, len(grouped[z["id"]])) / inner_cols) for z in row_zones), default=1)
            zh = 46.0 + row_max_rows * node_h + max(0, row_max_rows - 1) * gap_y + 26.0
            for zc, z in enumerate(row_zones):
                zx = pad_x + zc * (zone_w + 26.0)
                zy = cur_y
                zone_boxes.append((z, (zx, zy, zone_w, zh)))
                z_nodes = grouped[z["id"]]
                for ni, n in enumerate(z_nodes):
                    r_i, c_i = divmod(ni, inner_cols)
                    nx = zx + (zone_w - (inner_cols * node_w_eff + (inner_cols - 1) * 24.0)) / 2.0 + c_i * (node_w_eff + 24.0)
                    ny = zy + 46.0 + r_i * (node_h + gap_y)
                    node_boxes[n["id"]] = (nx, ny, node_w_eff, node_h)
            cur_y += zh + 28.0
        content_bottom = cur_y
    else:
        n_cnt = max(1, len(nodes))
        cols = min(4, max(2, math.ceil(math.sqrt(n_cnt * 1.4))))
        rows = math.ceil(n_cnt / cols)
        canvas_w = max(1240.0, pad_x * 2 + cols * node_w + (cols - 1) * gap_x + 40.0)
        grid_w = cols * node_w + (cols - 1) * gap_x
        start_x = (canvas_w - grid_w) / 2.0
        for ni, n in enumerate(nodes):
            r_i, c_i = divmod(ni, cols)
            nx = start_x + c_i * (node_w + gap_x)
            ny = top_y + 12.0 + r_i * (node_h + gap_y)
            node_boxes[n["id"]] = (nx, ny, node_w, node_h)
        content_bottom = top_y + 12.0 + rows * node_h + max(0, rows - 1) * gap_y + 34.0

    # Normalize edges
    edges: list[dict[str, Any]] = []
    for idx, e in enumerate(raw_edges):
        src = str(e.get("source") or e.get("from") or "")
        tgt = str(e.get("target") or e.get("to") or "")
        if src not in node_boxes or tgt not in node_boxes or src == tgt:
            continue
        ftype = norm_flow_type(e.get("type") or e.get("kind") or e.get("flow_type") or e.get("relation"))
        edges.append({
            "id": str(e.get("id") or f"flow_{idx+1}"),
            "source": src,
            "target": tgt,
            "type": ftype,
            "label": str(e.get("label") or e.get("condition") or e.get("rate") or ""),
            "source_refs": norm_refs(e.get("source_refs") or e.get("source_ref")),
        })

    active_cats = []
    for n in nodes:
        if n["type"] not in active_cats:
            active_cats.append(n["type"])
    active_rels = []
    for e in edges:
        if e["type"] not in active_rels:
            active_rels.append(e["type"])

    leg_items: list[tuple[str, str, str, str]] = []
    for c in active_cats:
        leg_items.append(("cat", c, eq_labels.get(c, c.title()), p["equip"][c][1]))
    for r in active_rels:
        leg_items.append(("rel", r, fl_labels.get(r, r.title()), p["flows"][r][0]))

    legend_svg, legend_bottom = render_legend_block(canvas_w, content_bottom + 8.0, leg_items, p)
    canvas_h = max(620.0, legend_bottom + 24.0)

    parts = [
        f'<?xml version="1.0" encoding="UTF-8"?>',
        f'<svg xmlns="{SVG_NS}" viewBox="0 0 {canvas_w:.0f} {canvas_h:.0f}" width="{canvas_w:.0f}" height="{canvas_h:.0f}" font-family="{esc(font_family)}">',
        f'<rect id="canvas-bg" x="0" y="0" width="{canvas_w:.0f}" height="{canvas_h:.0f}" fill="{p["bg"]}"/>',
        f'<g id="layer-header">',
    ]
    ty = 34.0
    for ln in title_lines:
        parts.append(f'<text id="fig-title" x="{pad_x:.1f}" y="{ty:.1f}" font-size="21" font-weight="700" fill="{p["ink"]}">{esc(ln)}</text>')
        ty += 27.0
    for ln in sub_lines:
        parts.append(f'<text x="{pad_x:.1f}" y="{ty:.1f}" font-size="12.5" fill="{p["muted"]}">{esc(ln)}</text>')
        ty += 18.0
    parts.append(f'<line x1="{pad_x:.1f}" y1="{header_h:.1f}" x2="{canvas_w - pad_x:.1f}" y2="{header_h:.1f}" stroke="{p["border"]}" stroke-width="1.2"/>')
    parts.append("</g>")

    # Zones layer
    parts.append('<g id="layer-zones">')
    for zi, (z, (zx, zy, zw, zh)) in enumerate(zone_boxes):
        accent = p["phase_colors"][zi % len(p["phase_colors"])]
        parts.append(
            f'<g id="{esc(z["id"])}" data-entity-id="{esc(z["id"])}" data-kind="container" data-bbox="{zx:.1f},{zy:.1f},{zw:.1f},{zh:.1f}">'
            f'<rect x="{zx:.1f}" y="{zy:.1f}" width="{zw:.1f}" height="{zh:.1f}" rx="12" fill="{p["zone_bg"]}" stroke="{accent}" stroke-width="1.4" stroke-opacity="0.55"/>'
            f'<rect x="{zx:.1f}" y="{zy:.1f}" width="{zw:.1f}" height="32" rx="12" fill="{accent}" fill-opacity="0.11"/>'
            f'<text x="{zx + 14:.1f}" y="{zy + 21:.1f}" font-size="13" font-weight="700" fill="{accent}">{esc((wrap_lines(z["label"], zw - 28, 13.0, 1) or [""])[0])}</text>'
            f'</g>'
        )
    parts.append("</g>")

    # Edges layer (under nodes? No, over zones, clean orthogonal)
    parts.append('<g id="layer-edges">')
    pair_counts: dict[tuple[str, str], int] = {}
    for e in edges:
        pair = (min(e["source"], e["target"]), max(e["source"], e["target"]))
        ci = pair_counts.get(pair, 0)
        pair_counts[pair] = ci + 1
        shift = (ci - 0.5) * 14.0 if ci > 0 else 0.0
        pts = route_orthogonal(node_boxes[e["source"]], node_boxes[e["target"]], shift)
        fcol, sw, dash, end_g = p["flows"].get(e["type"], ("#1D4ED8", 2.0, "", "arrow"))
        d = polyline_d(pts, dash)
        p1, p2 = pts[-2], pts[-1]
        ang = math.atan2(p2[1] - p1[1], p2[0] - p1[0])
        # Label midpoint on longest segment
        best_i = max(range(len(pts) - 1), key=lambda i: math.hypot(pts[i+1][0] - pts[i][0], pts[i+1][1] - pts[i][1]))
        lx = (pts[best_i][0] + pts[best_i + 1][0]) / 2.0
        ly = (pts[best_i][1] + pts[best_i + 1][1]) / 2.0 - 6.0
        lbl_svg = ""
        if e["label"]:
            lw = text_width(e["label"], 10.5) + 10.0
            lbl_svg = (
                f'<rect x="{lx - lw/2:.1f}" y="{ly - 10:.1f}" width="{lw:.1f}" height="15" rx="4" fill="#FFFFFF" fill-opacity="0.92" stroke="{fcol}" stroke-width="0.6" stroke-opacity="0.35"/>'
                f'<text x="{lx:.1f}" y="{ly + 1:.1f}" text-anchor="middle" font-size="10.5" font-weight="600" fill="{fcol}">{esc(e["label"])}</text>'
            )
        parts.append(
            f'<g id="{esc(e["id"])}" data-edge-id="{esc(e["id"])}" data-relation="{esc(e["type"])}" data-marker-end="{esc(end_g)}">'
            f'<path d="{d}" fill="none" stroke="{fcol}" stroke-width="{sw:.1f}" stroke-linecap="round" stroke-linejoin="round"/>'
            f'{inline_end_glyph(end_g, p2[0], p2[1], ang, fcol)}'
            f'{lbl_svg}'
            f'</g>'
        )
    parts.append("</g>")

    # Nodes layer
    parts.append('<g id="layer-units">')
    for n in nodes:
        nx, ny, nw, nh = node_boxes[n["id"]]
        fill, stroke = p["equip"].get(n["type"], ("#F8FAFC", "#1E40AF"))
        l_lines = wrap_lines(n["label"], nw - 32.0, 12.8, 2)
        s_lines = wrap_lines(n["sublabel"], nw - 26.0, 10.5, 2) if n["sublabel"] else []
        tot_h = len(l_lines) * 16.0 + len(s_lines) * 13.5 + (4.0 if s_lines else 0.0)
        sy = ny + (nh - tot_h) / 2.0 + 13.0
        txt_parts = []
        for idx_l, ln in enumerate(l_lines):
            tid = f'{esc(n["id"])}-label' if idx_l == 0 else f'{esc(n["id"])}-label-{idx_l}'
            txt_parts.append(f'<text id="{tid}" x="{nx + nw/2:.1f}" y="{sy:.1f}" text-anchor="middle" font-size="12.8" font-weight="700" fill="{p["ink"]}">{esc(ln)}</text>')
            sy += 16.0
        if s_lines:
            sy += 2.0
            for sln in s_lines:
                txt_parts.append(f'<text x="{nx + nw/2:.1f}" y="{sy:.1f}" text-anchor="middle" font-size="10.5" fill="{p["muted"]}">{esc(sln)}</text>')
                sy += 13.5
        badge = ""
        if n.get("step") is not None and str(n["step"]).strip():
            badge = (
                f'<circle cx="{nx + 12:.1f}" cy="{ny + 12:.1f}" r="10.5" fill="{stroke}"/>'
                f'<text x="{nx + 12:.1f}" y="{ny + 16:.1f}" text-anchor="middle" font-size="10.5" font-weight="700" fill="#FFFFFF">{esc(n["step"])}</text>'
            )
        parts.append(
            f'<g id="{esc(n["id"])}" data-entity-id="{esc(n["id"])}" data-category="{esc(n["type"])}" '
            f'data-container-id="{esc(n["zone"])}" data-bbox="{nx:.1f},{ny:.1f},{nw:.1f},{nh:.1f}">'
            f'{draw_equip_shape(n["type"], nx, ny, nw, nh, fill, stroke)}'
            f'{"".join(txt_parts)}'
            f'{badge}'
            f'</g>'
        )
    parts.append("</g>")
    parts.append(legend_svg)
    parts.append("</svg>")

    trace = {
        "archetype": "apparatus",
        "preset": preset_name,
        "containers": [{"id": z["id"], "label": z["label"], "source_refs": z["source_refs"]} for z in zones],
        "nodes": [{"id": n["id"], "label": n["label"], "category": n["type"], "source_refs": n["source_refs"]} for n in nodes],
        "edges": [{"id": e["id"], "source": e["source"], "target": e["target"], "relation": e["type"], "source_refs": e["source_refs"]} for e in edges],
        "uncertain_items": [{"id": e["id"], "note": "Inferred/uncertain flow"} for e in edges if e["type"] == "uncertain"],
    }
    return "\n".join(parts) + "\n", trace


def build_tech_route_svg(spec: dict[str, Any], preset_name: str, font_family: str) -> tuple[str, dict[str, Any]]:
    p = PRESETS.get(preset_name, PRESETS["Engineering_Clean"])
    title = str(spec.get("title") or "Technical Route & Phased Research Roadmap")
    subtitle = str(spec.get("subtitle") or "")
    cjk = has_cjk(title + subtitle + json.dumps(spec, ensure_ascii=False))
    fl_labels = FLOW_LABELS_ZH if cjk else FLOW_LABELS_EN

    raw_phases = spec.get("phases") or spec.get("stages") or spec.get("milestones") or []
    raw_edges = spec.get("edges") or spec.get("dependencies") or spec.get("flows") or []

    pad_x = 36.0
    canvas_w = 1280.0
    title_lines = wrap_lines(title, canvas_w - 2 * pad_x, 21.0, 2)
    sub_lines = wrap_lines(subtitle, canvas_w - 2 * pad_x, 12.5, 2) if subtitle else []
    header_h = 26.0 + len(title_lines) * 28.0 + (len(sub_lines) * 18.0 + 8.0 if sub_lines else 6.0)

    parts = [
        f'<?xml version="1.0" encoding="UTF-8"?>',
        f'<svg xmlns="{SVG_NS}" viewBox="0 0 {canvas_w:.0f} __H__" width="{canvas_w:.0f}" height="__H__" font-family="{esc(font_family)}">',
        f'<rect id="canvas-bg" x="0" y="0" width="{canvas_w:.0f}" height="__H__" fill="{p["bg"]}"/>',
        '<g id="layer-header">',
    ]
    ty = 34.0
    for ln in title_lines:
        parts.append(f'<text id="fig-title" x="{pad_x:.1f}" y="{ty:.1f}" font-size="21" font-weight="700" fill="{p["ink"]}">{esc(ln)}</text>')
        ty += 27.0
    for ln in sub_lines:
        parts.append(f'<text x="{pad_x:.1f}" y="{ty:.1f}" font-size="12.5" fill="{p["muted"]}">{esc(ln)}</text>')
        ty += 18.0
    parts.append(f'<line x1="{pad_x:.1f}" y1="{header_h:.1f}" x2="{canvas_w - pad_x:.1f}" y2="{header_h:.1f}" stroke="{p["border"]}" stroke-width="1.2"/>')
    parts.append("</g>")

    cur_y = header_h + 18.0
    lane_w = canvas_w - 2 * pad_x
    left_banner_w = 190.0
    task_area_x = pad_x + left_banner_w + 18.0
    task_area_w = lane_w - left_banner_w - 34.0

    node_boxes: dict[str, tuple[float, float, float, float]] = {}
    trace_containers: list[dict[str, Any]] = []
    trace_nodes: list[dict[str, Any]] = []
    lane_parts: list[str] = ['<g id="layer-phases">']
    task_parts: list[str] = ['<g id="layer-tasks">']

    for pi, ph in enumerate(raw_phases):
        pid = str(ph.get("id") or f"phase_{pi+1}")
        plabel = str(ph.get("label") or ph.get("title") or ph.get("name") or f"Phase {pi+1}")
        goal = str(ph.get("goal") or ph.get("objective") or ph.get("deliverable") or "")
        accent = p["phase_colors"][pi % len(p["phase_colors"])]
        tasks = ph.get("tasks") or ph.get("steps") or ph.get("nodes") or []
        n_t = max(1, len(tasks))
        cols = min(n_t, 4)
        rows = math.ceil(n_t / cols)
        card_gap = 34.0
        card_w = (task_area_w - (cols - 1) * card_gap) / cols
        card_h = 86.0
        lane_h = max(112.0, rows * card_h + (rows - 1) * 18.0 + 30.0)

        trace_containers.append({"id": pid, "label": plabel, "source_refs": norm_refs(ph.get("source_refs") or ph.get("source_ref"))})
        p_lines = wrap_lines(plabel, left_banner_w - 24.0, 14.0, 2)
        g_lines = wrap_lines(goal, left_banner_w - 24.0, 10.8, 3) if goal else []

        lane_parts.append(
            f'<g id="{esc(pid)}" data-entity-id="{esc(pid)}" data-kind="container" data-bbox="{pad_x:.1f},{cur_y:.1f},{lane_w:.1f},{lane_h:.1f}">'
            f'<rect x="{pad_x:.1f}" y="{cur_y:.1f}" width="{lane_w:.1f}" height="{lane_h:.1f}" rx="12" fill="{p["zone_bg"]}" stroke="{accent}" stroke-width="1.5" stroke-opacity="0.6"/>'
            f'<rect x="{pad_x:.1f}" y="{cur_y:.1f}" width="{left_banner_w:.1f}" height="{lane_h:.1f}" rx="12" fill="{accent}" fill-opacity="0.10"/>'
            f'<rect x="{pad_x:.1f}" y="{cur_y:.1f}" width="7" height="{lane_h:.1f}" rx="3" fill="{accent}"/>'
        )
        ly = cur_y + 28.0
        for ln in p_lines:
            lane_parts.append(f'<text x="{pad_x + 18:.1f}" y="{ly:.1f}" font-size="14" font-weight="700" fill="{accent}">{esc(ln)}</text>')
            ly += 18.0
        for gl in g_lines:
            lane_parts.append(f'<text x="{pad_x + 18:.1f}" y="{ly + 4:.1f}" font-size="10.8" fill="{p["muted"]}">{esc(gl)}</text>')
            ly += 15.0
        lane_parts.append("</g>")

        for ti, tk in enumerate(tasks):
            tid = str(tk.get("id") or f"{pid}_t{ti+1}")
            tlabel = str(tk.get("label") or tk.get("title") or tk.get("name") or tid)
            method = str(tk.get("method") or tk.get("sublabel") or tk.get("detail") or "")
            io_tag = str(tk.get("output") or tk.get("deliverable") or tk.get("metric") or "")
            r_i, c_i = divmod(ti, cols)
            cx = task_area_x + c_i * (card_w + card_gap)
            cy = cur_y + 15.0 + r_i * (card_h + 18.0)
            node_boxes[tid] = (cx, cy, card_w, card_h)
            trace_nodes.append({"id": tid, "label": tlabel, "category": "unit", "source_refs": norm_refs(tk.get("source_refs") or tk.get("source_ref"))})

            t_lines = wrap_lines(tlabel, card_w - 22.0, 12.2, 2)
            m_lines = wrap_lines(method, card_w - 22.0, 10.2, 2) if method else []
            task_parts.append(
                f'<g id="{esc(tid)}" data-entity-id="{esc(tid)}" data-category="unit" data-container-id="{esc(pid)}" data-bbox="{cx:.1f},{cy:.1f},{card_w:.1f},{card_h:.1f}">'
                f'<rect x="{cx:.1f}" y="{cy:.1f}" width="{card_w:.1f}" height="{card_h:.1f}" rx="9" fill="#FFFFFF" stroke="{accent}" stroke-width="1.6"/>'
            )
            yy = cy + 20.0
            for li, ln in enumerate(t_lines):
                lid = f'{esc(tid)}-label' if li == 0 else f'{esc(tid)}-label-{li}'
                task_parts.append(f'<text id="{lid}" x="{cx + 11:.1f}" y="{yy:.1f}" font-size="12.2" font-weight="700" fill="{p["ink"]}">{esc(ln)}</text>')
                yy += 15.0
            for ml in m_lines:
                task_parts.append(f'<text x="{cx + 11:.1f}" y="{yy + 1:.1f}" font-size="10.2" fill="{p["muted"]}">{esc(ml)}</text>')
                yy += 13.0
            if io_tag:
                short_tag = (wrap_lines(io_tag, card_w - 26.0, 9.8, 1) or [""])[0]
                tw = min(card_w - 18.0, text_width(short_tag, 9.8) + 12.0)
                task_parts.append(
                    f'<rect x="{cx + 10:.1f}" y="{cy + card_h - 21:.1f}" width="{tw:.1f}" height="15" rx="4" fill="{accent}" fill-opacity="0.12"/>'
                    f'<text x="{cx + 16:.1f}" y="{cy + card_h - 10:.1f}" font-size="9.8" font-weight="600" fill="{accent}">{esc(short_tag)}</text>'
                )
            task_parts.append("</g>")

        cur_y += lane_h + 24.0

    lane_parts.append("</g>")
    task_parts.append("</g>")

    # Cross-phase & intra-phase edges
    edge_parts = ['<g id="layer-edges">']
    active_rels: list[str] = []
    trace_edges: list[dict[str, Any]] = []
    for ei, e in enumerate(raw_edges):
        src = str(e.get("source") or e.get("from") or "")
        tgt = str(e.get("target") or e.get("to") or "")
        if src not in node_boxes or tgt not in node_boxes or src == tgt:
            continue
        ftype = norm_flow_type(e.get("type") or e.get("kind") or e.get("relation") or "material")
        if ftype not in active_rels:
            active_rels.append(ftype)
        eid = str(e.get("id") or f"dep_{ei+1}")
        fcol, sw, dash, end_g = p["flows"].get(ftype, ("#1D4ED8", 2.0, "", "arrow"))
        pts = route_orthogonal(node_boxes[src], node_boxes[tgt], 0.0)
        d = polyline_d(pts, dash)
        p1, p2 = pts[-2], pts[-1]
        ang = math.atan2(p2[1] - p1[1], p2[0] - p1[0])
        edge_parts.append(
            f'<g id="{esc(eid)}" data-edge-id="{esc(eid)}" data-relation="{esc(ftype)}" data-marker-end="{esc(end_g)}">'
            f'<path d="{d}" fill="none" stroke="{fcol}" stroke-width="{sw:.1f}" stroke-linecap="round" stroke-linejoin="round"/>'
            f'{inline_end_glyph(end_g, p2[0], p2[1], ang, fcol)}'
            f'</g>'
        )
        trace_edges.append({"id": eid, "source": src, "target": tgt, "relation": ftype, "source_refs": norm_refs(e.get("source_refs") or e.get("source_ref"))})
    edge_parts.append("</g>")

    leg_items: list[tuple[str, str, str, str]] = [("cat", "unit", "任务/方法模块" if cjk else "Task / Method Module", p["phase_colors"][0])]
    for r in active_rels:
        leg_items.append(("rel", r, fl_labels.get(r, r.title()), p["flows"][r][0]))
    legend_svg, legend_bottom = render_legend_block(canvas_w, cur_y + 2.0, leg_items, p)
    canvas_h = max(620.0, legend_bottom + 24.0)

    parts.extend(lane_parts)
    parts.extend(edge_parts)
    parts.extend(task_parts)
    parts.append(legend_svg)
    parts.append("</svg>")
    svg_str = ("\n".join(parts) + "\n").replace("__H__", f"{canvas_h:.0f}")
    trace = {
        "archetype": "tech_route",
        "preset": preset_name,
        "containers": trace_containers,
        "nodes": trace_nodes,
        "edges": trace_edges,
        "uncertain_items": [],
    }
    return svg_str, trace


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate or edit Apparatus / Tech Route SVG.")
    parser.add_argument("--mode", choices=["generate", "edit"], default="generate")
    parser.add_argument("--spec", "--ir", dest="spec", help="JSON spec path (for generate mode)")
    parser.add_argument("--in-svg", help="Existing SVG path (for edit mode)")
    parser.add_argument("--patch", help="Optional JSON patch file (for edit mode)")
    parser.add_argument("--replace-text", "--text-replace", dest="replace_text", action="append", default=[], help="old=new text replacement")
    parser.add_argument("--recolor", "--color-map", dest="recolor", action="append", default=[], help="#old=#new color replacement")
    parser.add_argument("--preset", default="", help="Engineering_Clean | Nature_Tech | Academic_CJK")
    parser.add_argument("--font-family", default=DEFAULT_FONT)
    parser.add_argument("--out-svg", required=True)
    parser.add_argument("--out-trace", help="Optional traceability_map.json path")
    parser.add_argument("--out-changes", help="Optional change_records.json path (edit mode)")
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
    preset = args.preset or spec.get("preset") or ("Academic_CJK" if has_cjk(json.dumps(spec, ensure_ascii=False)) else "Engineering_Clean")
    arch = str(spec.get("archetype") or spec.get("diagram_type") or ("tech_route" if spec.get("phases") or spec.get("stages") or spec.get("milestones") else "apparatus")).lower()
    if "route" in arch or "road" in arch or "phase" in arch:
        svg_txt, trace = build_tech_route_svg(spec, preset, args.font_family)
    else:
        svg_txt, trace = build_apparatus_svg(spec, preset, args.font_family)

    out_svg.write_text(svg_txt, encoding="utf-8")
    if args.out_trace:
        tp = Path(args.out_trace)
        tp.parent.mkdir(parents=True, exist_ok=True)
        tp.write_text(json.dumps(trace, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "ok": True, "mode": "generate", "archetype": trace["archetype"], "preset": preset,
        "out_svg": str(out_svg), "nodes": len(trace["nodes"]), "edges": len(trace["edges"]),
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
