#!/usr/bin/env python3
"""Compile a grounded Scientific Schematic IR JSON into a layered, editable SVG.

Stdlib-only deterministic compiler for scientific-schematic-skill (Challenge 1).
Supports:
- Nested containers (depth <= 3) with automatic bounding-box wrapping
- Stage-based LR / TB layouts with parallel-group alignment & zero node overlap
- Conservative CJK + Latin text width estimation and multi-line wrapping
- 8 semantic interaction grammars (causality, activation, inhibition, temporal,
  bidirectional, parallel, containment, uncertain) with custom SVG markers
- Optional CSV data refresh (--data-csv) updating node values/badges & legend
- Automatic data-driven layer-legend synchronization
- Full provenance attributes (data-entity-id, data-source-ref, data-verification)
  and paired traceability_map.json export.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape as xml_escape

SKILL_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PRESETS_PATH = SKILL_ROOT / "references" / "journal_export_presets.json"

DEFAULT_FONT_STACK = (
    "'Noto Sans CJK SC', 'Source Han Sans SC', 'WenQuanYi Micro Hei', "
    "'Microsoft YaHei', 'PingFang SC', 'DejaVu Sans', 'Liberation Sans', Arial, sans-serif"
)


def load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def char_width_em(ch: str) -> float:
    code = ord(ch)
    if ch == " ":
        return 0.30
    if (
        0x2E80 <= code <= 0x9FFF
        or 0xAC00 <= code <= 0xD7AF
        or 0xF900 <= code <= 0xFAFF
        or 0xFE30 <= code <= 0xFE6F
        or 0xFF00 <= code <= 0xFFEF
    ):
        return 1.02
    if ch.isupper():
        return 0.68
    if ch in "ilI1.,:;|!'`":
        return 0.36
    if ch in "mwMW@#%&":
        return 0.84
    return 0.56


def estimate_text_width(text: str, font_size_px: float) -> float:
    if not text:
        return 0.0
    return sum(char_width_em(c) for c in text) * font_size_px


def wrap_text(text: str, max_width_px: float, font_size_px: float, max_lines: int = 3) -> list[str]:
    text = (text or "").strip()
    if not text:
        return []
    if "\n" in text:
        out: list[str] = []
        for seg in text.splitlines():
            seg = seg.strip()
            if seg:
                out.extend(wrap_text(seg, max_width_px, font_size_px, max_lines=max(1, max_lines - len(out))))
            if len(out) >= max_lines:
                break
        return out[:max_lines]
    if estimate_text_width(text, font_size_px) <= max_width_px:
        return [text]
    lines: list[str] = []
    # Split preserving CJK character wrap and Latin word wrap
    tokens: list[str] = []
    buf = ""
    for ch in text:
        if ord(ch) >= 0x2E80:
            if buf:
                tokens.append(buf)
                buf = ""
            tokens.append(ch)
        elif ch.isspace():
            if buf:
                tokens.append(buf)
                buf = ""
            tokens.append(" ")
        else:
            buf += ch
    if buf:
        tokens.append(buf)

    cur = ""
    for tok in tokens:
        cand = (cur + tok) if (cur or tok != " ") else ""
        if cur and estimate_text_width(cand, font_size_px) > max_width_px:
            lines.append(cur.strip())
            cur = tok.lstrip()
            if len(lines) >= max_lines - 1:
                break
        else:
            cur = cand
    if cur.strip():
        lines.append(cur.strip())
    return lines[:max_lines] if lines else [text]


def _norm_refs_list(raw: Any) -> list[dict[str, str]]:
    if not raw:
        return []
    if isinstance(raw, str):
        return [{"file": s.strip(), "locator": ""} for s in raw.split(";") if s.strip()]
    if isinstance(raw, dict):
        return [{"file": str(raw.get("file", "")).strip(), "locator": str(raw.get("locator", "")).strip(), "quote": str(raw.get("quote", "")).strip()}]
    if isinstance(raw, list):
        out: list[dict[str, str]] = []
        for item in raw:
            out.extend(_norm_refs_list(item))
        return out
    return [{"file": str(raw), "locator": ""}]


def normalize_schematic_ir(raw: dict[str, Any]) -> dict[str, Any]:
    """Normalize common LLM-authored IR aliases and source_ref/source_refs formats without mutating caller."""
    ir = dict(raw)
    conts = []
    for ci, c in enumerate(list(ir.get("containers") or []), start=1):
        nc = dict(c)
        nc.setdefault("id", f"c{ci}")
        if not nc.get("label"):
            nc["label"] = nc.get("name") or nc.get("title") or nc["id"]
        if not nc.get("parent_id") and nc.get("parent"):
            nc["parent_id"] = nc["parent"]
        nc["source_refs"] = _norm_refs_list(nc.get("source_refs") or nc.get("source_ref"))
        conts.append(nc)
    ir["containers"] = conts

    nodes = []
    for ni, n in enumerate(list(ir.get("nodes") or []), start=1):
        nn = dict(n)
        nn.setdefault("id", f"n{ni}")
        if not nn.get("label"):
            nn["label"] = nn.get("name") or nn.get("title") or nn["id"]
        if not nn.get("container_id"):
            nn["container_id"] = nn.get("container") or nn.get("parent")
        if not nn.get("category") and nn.get("group"):
            nn["category"] = nn["group"]
        nn["source_refs"] = _norm_refs_list(nn.get("source_refs") or nn.get("source_ref"))
        nodes.append(nn)
    ir["nodes"] = nodes

    edges = []
    for ei, e in enumerate(list(ir.get("edges") or []), start=1):
        ne = dict(e)
        ne.setdefault("id", f"e{ei}")
        if not ne.get("source") and ne.get("from"):
            ne["source"] = ne["from"]
        if not ne.get("target") and ne.get("to"):
            ne["target"] = ne["to"]
        if not ne.get("relation"):
            ne["relation"] = ne.get("type") or ne.get("kind") or "causality"
        ne["source_refs"] = _norm_refs_list(ne.get("source_refs") or ne.get("source_ref"))
        edges.append(ne)
    ir["edges"] = edges
    return ir


def polyline_to_path_d(pts: list[tuple[float, float]], dash_spec: str = "") -> str:
    """Convert polyline into solid or explicit-subpath dashed SVG path `d` for 100% PyMuPDF/librsvg parity."""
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


def format_source_ref(refs: Any) -> str:
    if not refs:
        return "unspecified"
    if isinstance(refs, str):
        return refs.strip() or "unspecified"
    if isinstance(refs, dict):
        refs = [refs]
    parts: list[str] = []
    for r in refs:
        if isinstance(r, str):
            if r.strip():
                parts.append(r.strip())
            continue
        if not isinstance(r, dict):
            continue
        f = str(r.get("file", "")).strip()
        loc = str(r.get("locator", "")).strip()
        if f and loc:
            parts.append(f"{f}:{loc}")
        elif f:
            parts.append(f)
        elif loc:
            parts.append(loc)
    return "; ".join(parts) if parts else "unspecified"


def resolve_palette_tokens(presets_cfg: dict[str, Any], palette_name: str) -> dict[str, dict[str, str]]:
    palettes = presets_cfg.get("palettes", {})
    pal = palettes.get(palette_name) or next(iter(palettes.values()), {})
    mapping: dict[str, dict[str, str]] = {}
    for tok in pal.get("tokens", []):
        name = tok.get("name")
        if name:
            mapping[name] = tok
    return mapping


def apply_csv_data_binding(ir: dict[str, Any], data_csv: Path | None) -> list[dict[str, Any]]:
    """Optionally refresh node values/badges from a CSV table."""
    updates: list[dict[str, Any]] = []
    if not data_csv or not data_csv.exists():
        return updates
    binding = ir.get("data_binding") or {}
    val_field = binding.get("value_field")
    unit = binding.get("value_unit", "")
    cat_field = binding.get("category_field")
    rows: list[dict[str, str]] = []
    with data_csv.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        for idx, row in enumerate(reader, start=2):
            row["_row_num"] = str(idx)
            rows.append(row)
    if not rows:
        return updates
    id_keys = ("node_id", "id", "entity_id", "label", "name")
    by_key: dict[str, dict[str, str]] = {}
    for row in rows:
        for k in id_keys:
            if k in row and row[k].strip():
                by_key[row[k].strip().lower()] = row
    for node in ir.get("nodes", []):
        nid = str(node.get("id", "")).strip().lower()
        nlab = str(node.get("label", "")).strip().lower()
        row = by_key.get(nid) or by_key.get(nlab)
        if not row:
            continue
        if val_field and val_field in row and row[val_field].strip() != "":
            old_val = node.get("value")
            raw_v = row[val_field].strip()
            try:
                num_v: Any = float(raw_v)
                lbl = f"{num_v:g}{(' ' + unit) if unit and not unit.startswith('%') else unit}"
            except ValueError:
                num_v = raw_v
                lbl = f"{raw_v} {unit}".strip()
            node["value"] = num_v
            node["value_label"] = lbl
            ref_entry = {
                "file": data_csv.name,
                "locator": f"row {row['_row_num']}",
                "quote": f"{val_field}={raw_v}",
            }
            node.setdefault("source_refs", []).append(ref_entry)
            updates.append({"node_id": node.get("id"), "field": val_field, "old": old_val, "new": num_v})
        if cat_field and cat_field in row and row[cat_field].strip():
            node["category"] = row[cat_field].strip()
    return updates


def build_markers_defs(relation_styles: dict[str, Any]) -> str:
    parts: list[str] = []
    for rel, st in relation_styles.items():
        color = st.get("stroke", "#1F2937")
        m_end = st.get("marker_end", "")
        m_start = st.get("marker_start", "")
        if m_end == "tbar-inhibition":
            parts.append(
                f'    <marker id="{m_end}" viewBox="0 0 10 12" refX="7" refY="6" '
                f'markerWidth="8" markerHeight="10" orient="auto">'
                f'<line x1="7" y1="1" x2="7" y2="11" stroke="{color}" stroke-width="2.4" stroke-linecap="round"/></marker>'
            )
        elif m_end == "diamond-open":
            parts.append(
                f'    <marker id="{m_end}" viewBox="0 0 12 10" refX="10" refY="5" '
                f'markerWidth="9" markerHeight="8" orient="auto">'
                f'<polygon points="1,5 6,1 11,5 6,9" fill="#FFFFFF" stroke="{color}" stroke-width="1.4"/></marker>'
            )
        elif m_end == "arrow-uncertain":
            parts.append(
                f'    <marker id="{m_end}" viewBox="0 0 10 10" refX="8.5" refY="5" '
                f'markerWidth="8" markerHeight="8" orient="auto">'
                f'<path d="M1,1.5 L8.5,5 L1,8.5 Z" fill="#FFFFFF" stroke="{color}" stroke-width="1.4"/></marker>'
            )
        elif m_end == "arrow-temporal":
            parts.append(
                f'    <marker id="{m_end}" viewBox="0 0 10 10" refX="8.5" refY="5" '
                f'markerWidth="8" markerHeight="8" orient="auto">'
                f'<path d="M1.5,1.5 L8.5,5 L1.5,8.5" fill="none" stroke="{color}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></marker>'
            )
        elif m_end:
            parts.append(
                f'    <marker id="{m_end}" viewBox="0 0 10 10" refX="8.5" refY="5" '
                f'markerWidth="8" markerHeight="8" orient="auto">'
                f'<path d="M0.5,1.2 L9,5 L0.5,8.8 L2.4,5 Z" fill="{color}"/></marker>'
            )
        if m_start:
            parts.append(
                f'    <marker id="{m_start}" viewBox="0 0 10 10" refX="1.5" refY="5" '
                f'markerWidth="8" markerHeight="8" orient="auto">'
                f'<path d="M9.5,1.2 L1,5 L9.5,8.8 L7.6,5 Z" fill="{color}"/></marker>'
            )
    parts.append(
        '    <filter id="soft-shadow" x="-6%" y="-6%" width="114%" height="118%">'
        '<feDropShadow dx="0" dy="1.2" stdDeviation="1.5" flood-color="#0F172A" flood-opacity="0.08"/>'
        "</filter>"
    )
    return "\n".join(parts)


def compute_container_depths(containers: list[dict[str, Any]]) -> dict[str, int]:
    by_id = {c["id"]: c for c in containers}
    depths: dict[str, int] = {}

    def depth(cid: str, seen: set[str]) -> int:
        if cid in depths:
            return depths[cid]
        c = by_id.get(cid)
        if not c or not c.get("parent_id") or c["parent_id"] not in by_id or cid in seen:
            depths[cid] = 0
            return 0
        seen.add(cid)
        d = 1 + depth(c["parent_id"], seen)
        depths[cid] = d
        return d

    for cid in by_id:
        depth(cid, set())
    return depths


def layout_and_compile(
    raw_ir: dict[str, Any],
    presets_cfg: dict[str, Any],
    font_family: str,
    data_csv: Path | None = None,
) -> tuple[str, dict[str, Any]]:
    ir = normalize_schematic_ir(raw_ir)
    font_family = (font_family or DEFAULT_FONT_STACK).replace('"', "'")
    csv_updates = apply_csv_data_binding(ir, data_csv)

    preset_name = str(ir.get("preset", "nature")).lower()
    preset = presets_cfg.get("presets", {}).get(preset_name) or next(iter(presets_cfg["presets"].values()))
    col_key = str(ir.get("column", preset.get("default_column", "double")))
    width_mm = float(preset.get("columns_mm", {}).get(col_key, 183.0))
    px_per_mm = float(presets_cfg.get("units", {}).get("px_per_mm_96dpi", 3.7795275591))
    px_per_pt = float(presets_cfg.get("units", {}).get("px_per_pt_96dpi", 1.3333333333))

    typo = preset.get("typography_pt", {})
    # Use a crisp working coordinate scale (~1.45x physical px so text & padding breathe comfortably,
    # while viewBox maps cleanly into physical width_mm without shrinking fonts below journal minimum)
    fs_title = max(13.0, float(typo.get("title", 9.5)) * px_per_pt * 1.15)
    fs_subtitle = max(10.0, float(typo.get("node_subtitle", 6.5)) * px_per_pt * 1.12)
    fs_cont = max(11.0, float(typo.get("container_header", 8.0)) * px_per_pt * 1.08)
    fs_node = max(11.0, float(typo.get("node_title", 7.5)) * px_per_pt * 1.12)
    fs_sub = max(9.5, float(typo.get("node_subtitle", 6.5)) * px_per_pt * 1.08)
    fs_edge = max(9.5, float(typo.get("edge_label", 6.5)) * px_per_pt * 1.06)
    fs_legend = max(9.5, float(typo.get("legend", 6.5)) * px_per_pt * 1.08)
    fs_foot = max(9.0, float(typo.get("footnote", 6.0)) * px_per_pt * 1.05)

    palette_name = str(ir.get("palette", "okabe_ito_soft"))
    palette = resolve_palette_tokens(presets_cfg, palette_name)
    default_tok = next(iter(palette.values()), {"fill": "#E8F1FA", "stroke": "#0072B2", "text": "#0B2545", "badge": "#0072B2"})
    relation_styles = presets_cfg.get("relation_styles", {})

    layout_cfg = ir.get("layout") or {}
    direction = str(layout_cfg.get("direction", "LR")).upper()
    if direction not in ("LR", "TB"):
        direction = "LR"
    stage_gap = max(64.0, float(layout_cfg.get("stage_gap", 76)))
    node_gap = max(24.0, float(layout_cfg.get("node_gap", 26)))
    cont_pad = max(18.0, float(layout_cfg.get("container_padding", 20)))
    margin = max(24.0, float(layout_cfg.get("margin", 24)))
    cont_header_h = 26.0

    categories = {c["id"]: c for c in ir.get("categories", []) if "id" in c}
    containers = list(ir.get("containers", []))
    cont_by_id = {c["id"]: c for c in containers if "id" in c}
    cont_depths = compute_container_depths(containers)
    nodes = list(ir.get("nodes", []))
    edges = list(ir.get("edges", []))

    # 1. Measure each node's intrinsic size from text + optional badge + shape padding
    node_metrics: dict[str, dict[str, Any]] = {}
    for n in nodes:
        nid = str(n["id"])
        cat = categories.get(n.get("category", ""), {})
        shape = str(n.get("shape") or cat.get("shape") or "rounded").lower()
        max_text_w = 172.0 if shape != "diamond" else 148.0
        title_lines = wrap_text(str(n.get("label", nid)), max_text_w, fs_node, max_lines=2)
        sub_lines = wrap_text(str(n.get("subtitle", "")), max_text_w, fs_sub, max_lines=2) if n.get("subtitle") else []
        val_lbl = str(n.get("value_label") or (f"{n['value']}" if n.get("value") is not None else "")).strip()

        tw = max([estimate_text_width(line, fs_node) for line in title_lines] + [72.0])
        sw = max([estimate_text_width(line, fs_sub) for line in sub_lines] + [0.0])
        bw = (estimate_text_width(val_lbl, fs_sub) + 18.0) if val_lbl else 0.0
        content_w = max(tw, sw, bw)

        content_h = len(title_lines) * (fs_node * 1.32) + len(sub_lines) * (fs_sub * 1.30) + (24.0 if val_lbl else 0.0)
        if shape == "diamond":
            # Exact rhombus inscribed-box geometry (w_in/W + h_in/H <= 0.88) for generous corner clearance
            w = max(240.0, content_w * 2.18 + 44.0)
            h = max(126.0, content_h * 2.40 + 34.0)
        elif shape == "pill":
            w = max(136.0, content_w + 38.0)
            h = max(54.0, content_h + 22.0)
        else:
            w = max(144.0, content_w + 32.0)
            h = max(56.0, content_h + 22.0)

        tok = palette.get(str(cat.get("color_token", "")), default_tok)
        node_metrics[nid] = {
            "node": n,
            "shape": shape,
            "title_lines": title_lines,
            "sub_lines": sub_lines,
            "val_lbl": val_lbl,
            "w": round(w, 1),
            "h": round(h, 1),
            "token": tok,
            "cat_label": str(cat.get("label", n.get("category", "General"))),
        }

    # 2. Group nodes by stage (auto-assign stage via topological distance if missing)
    stage_of: dict[str, int] = {}
    for n in nodes:
        if n.get("stage") is not None:
            stage_of[n["id"]] = int(n["stage"])
    if len(stage_of) < len(nodes):
        adj: dict[str, list[str]] = {n["id"]: [] for n in nodes}
        indeg: dict[str, int] = {n["id"]: 0 for n in nodes}
        for e in edges:
            s, t = e.get("source"), e.get("target")
            if s in adj and t in adj and e.get("relation") not in ("uncertain", "parallel"):
                adj[s].append(t)
                indeg[t] += 1
        queue = [nid for nid, d in indeg.items() if d == 0] or [n["id"] for n in nodes[:1]]
        for nid in queue:
            stage_of.setdefault(nid, 0)
        visited: set[str] = set()
        while queue:
            u = queue.pop(0)
            if u in visited:
                continue
            visited.add(u)
            for v in adj.get(u, []):
                stage_of.setdefault(v, stage_of[u] + 1)
                queue.append(v)
        for n in nodes:
            stage_of.setdefault(n["id"], 0)

    stages_sorted = sorted(set(stage_of.values()))
    stage_nodes: dict[int, list[str]] = {st: [] for st in stages_sorted}
    for n in nodes:
        stage_nodes[stage_of[n["id"]]].append(n["id"])

    # Order nodes inside each stage by container hierarchy so nested containers stay contiguous
    def container_sort_key(nid: str) -> tuple[str, str, int]:
        n = node_metrics[nid]["node"]
        cid = n.get("container_id") or ""
        chain: list[str] = []
        cur = cid
        guard = 0
        while cur and cur in cont_by_id and guard < 5:
            chain.append(cur)
            cur = cont_by_id[cur].get("parent_id") or ""
            guard += 1
        chain.reverse()
        pg = str(n.get("parallel_group") or "")
        return ("/".join(chain), pg, nodes.index(n))

    for st in stages_sorted:
        stage_nodes[st].sort(key=container_sort_key)

    # Equalize non-diamond node widths inside the same stage (LR) or heights (TB); center wider diamonds cleanly
    if direction == "LR":
        for st, nids in stage_nodes.items():
            non_dia = [node_metrics[nid]["w"] for nid in nids if node_metrics[nid]["shape"] != "diamond"]
            base_w = max(non_dia, default=150.0)
            for nid in nids:
                if node_metrics[nid]["shape"] != "diamond":
                    node_metrics[nid]["w"] = base_w
    else:
        for st, nids in stage_nodes.items():
            non_dia = [node_metrics[nid]["h"] for nid in nids if node_metrics[nid]["shape"] != "diamond"]
            base_h = max(non_dia, default=60.0)
            for nid in nids:
                if node_metrics[nid]["shape"] != "diamond":
                    node_metrics[nid]["h"] = base_h

    # Header band height
    title_text = str(ir.get("title", "Scientific Schematic")).strip()
    subtitle_text = str(ir.get("subtitle", "")).strip()
    header_h = 34.0 + (20.0 if subtitle_text else 0.0)
    top_origin = margin + header_h + 24.0  # room for outer containers & top bypass channel
    left_origin = margin + 16.0

    # Extra spacing when transitioning between different containers across stages or within a stage
    def ancestor_set(cid: str | None) -> set[str]:
        res: set[str] = set()
        cur = cid
        guard = 0
        while cur and cur in cont_by_id and guard < 6:
            res.add(cur)
            cur = cont_by_id[cur].get("parent_id")
            guard += 1
        return res

    # 3. Assign initial node coordinates (x, y)
    node_pos: dict[str, dict[str, float]] = {}
    if direction == "LR":
        # Compute stage X offsets with container boundary allowances
        stage_x: dict[int, float] = {}
        cur_x = left_origin
        prev_conts: set[str] = set()
        for idx, st in enumerate(stages_sorted):
            nids = stage_nodes[st]
            cur_conts = set()
            for nid in nids:
                cur_conts |= ancestor_set(node_metrics[nid]["node"].get("container_id"))
            if idx == 0:
                max_depth = max((cont_depths.get(c, 0) + 1 for c in cur_conts), default=0)
                cur_x += max_depth * cont_pad
            else:
                entering = cur_conts - prev_conts
                leaving = prev_conts - cur_conts
                extra = (len(entering) + len(leaving)) * (cont_pad * 0.95)
                cur_x += stage_gap + extra
            stage_x[st] = cur_x
            st_w = max((node_metrics[nid]["w"] for nid in nids), default=150.0)
            cur_x += st_w
            prev_conts = cur_conts

        # Compute per-stage vertical column layout, adding clearance where container headers open
        stage_heights: dict[int, float] = {}
        stage_rel_y: dict[str, float] = {}
        for st in stages_sorted:
            nids = stage_nodes[st]
            y = 0.0
            prev_anc: set[str] = set()
            for i, nid in enumerate(nids):
                anc = ancestor_set(node_metrics[nid]["node"].get("container_id"))
                if i == 0:
                    y += len(anc) * (cont_header_h + 10.0)
                else:
                    diff = anc.symmetric_difference(prev_anc)
                    extra_y = len(diff) * (cont_pad + cont_header_h + 10.0)
                    y += node_gap + extra_y
                stage_rel_y[nid] = y
                y += node_metrics[nid]["h"]
                prev_anc = anc
            stage_heights[st] = y

        max_col_h = max(stage_heights.values(), default=120.0)
        for st in stages_sorted:
            nids = stage_nodes[st]
            st_max_w = max((node_metrics[nid]["w"] for nid in nids), default=150.0)
            col_offset = (max_col_h - stage_heights[st]) / 2.0
            for nid in nids:
                m = node_metrics[nid]
                node_pos[nid] = {
                    "x": round(stage_x[st] + (st_max_w - m["w"]) / 2.0, 1),
                    "y": round(top_origin + col_offset + stage_rel_y[nid], 1),
                    "w": m["w"],
                    "h": m["h"],
                }
    else:
        # TB layout
        stage_y: dict[int, float] = {}
        cur_y = top_origin
        prev_conts = set()
        for idx, st in enumerate(stages_sorted):
            nids = stage_nodes[st]
            cur_conts = set()
            for nid in nids:
                cur_conts |= ancestor_set(node_metrics[nid]["node"].get("container_id"))
            if idx == 0:
                cur_y += len(cur_conts) * (cont_header_h + 10.0)
            else:
                diff = cur_conts.symmetric_difference(prev_conts)
                cur_y += stage_gap + len(diff) * (cont_pad + 12.0)
            stage_y[st] = cur_y
            st_h = max((node_metrics[nid]["h"] for nid in nids), default=60.0)
            cur_y += st_h
            prev_conts = cur_conts

        stage_widths: dict[int, float] = {}
        stage_rel_x: dict[str, float] = {}
        for st in stages_sorted:
            nids = stage_nodes[st]
            x = 0.0
            prev_anc = set()
            for i, nid in enumerate(nids):
                anc = ancestor_set(node_metrics[nid]["node"].get("container_id"))
                if i == 0:
                    x += len(anc) * cont_pad
                else:
                    diff = anc.symmetric_difference(prev_anc)
                    x += node_gap + len(diff) * cont_pad
                stage_rel_x[nid] = x
                x += node_metrics[nid]["w"]
                prev_anc = anc
            stage_widths[st] = x

        max_row_w = max(stage_widths.values(), default=240.0)
        for st in stages_sorted:
            nids = stage_nodes[st]
            row_offset = (max_row_w - stage_widths[st]) / 2.0
            for nid in nids:
                m = node_metrics[nid]
                node_pos[nid] = {
                    "x": round(left_origin + row_offset + stage_rel_x[nid], 1),
                    "y": round(stage_y[st], 1),
                    "w": m["w"],
                    "h": m["h"],
                }

    # 4. Compute nested container bounding boxes bottom-up (deepest first)
    cont_boxes: dict[str, dict[str, float]] = {}
    children_conts: dict[str, list[str]] = {c["id"]: [] for c in containers}
    for c in containers:
        pid = c.get("parent_id")
        if pid and pid in children_conts:
            children_conts[pid].append(c["id"])

    direct_nodes: dict[str, list[str]] = {c["id"]: [] for c in containers}
    for n in nodes:
        cid = n.get("container_id")
        if cid and cid in direct_nodes:
            direct_nodes[cid].append(n["id"])

    def recompute_cont_boxes() -> dict[str, dict[str, float]]:
        boxes: dict[str, dict[str, float]] = {}
        for c in sorted(containers, key=lambda item: cont_depths.get(item["id"], 0), reverse=True):
            cid = c["id"]
            rects: list[tuple[float, float, float, float]] = []
            for nid in direct_nodes.get(cid, []):
                p = node_pos[nid]
                rects.append((p["x"], p["y"], p["x"] + p["w"], p["y"] + p["h"]))
            for child_id in children_conts.get(cid, []):
                if child_id in boxes:
                    cb = boxes[child_id]
                    rects.append((cb["x"], cb["y"], cb["x"] + cb["w"], cb["y"] + cb["h"]))
            if not rects:
                continue
            x0 = min(r[0] for r in rects) - cont_pad
            y0 = min(r[1] for r in rects) - (cont_pad + cont_header_h)
            x1 = max(r[2] for r in rects) + cont_pad
            y1 = max(r[3] for r in rects) + cont_pad
            hdr_w = estimate_text_width(str(c.get("label", cid)), fs_cont) + 32.0
            if (x1 - x0) < hdr_w:
                extra = (hdr_w - (x1 - x0)) / 2.0
                x0 -= extra
                x1 += extra
            boxes[cid] = {
                "x": round(x0, 1),
                "y": round(y0, 1),
                "w": round(x1 - x0, 1),
                "h": round(y1 - y0, 1),
            }
        return boxes

    cont_boxes = recompute_cont_boxes()

    # Resolve any overlap between a container border and external/parent-level nodes not inside that container
    for _pass in range(5):
        moved = False
        for cid, cb in cont_boxes.items():
            for nid, np in node_pos.items():
                if cid in ancestor_set(node_metrics[nid]["node"].get("container_id")):
                    continue
                if np["x"] < cb["x"] + cb["w"] + 12.0 and np["x"] + np["w"] > cb["x"] - 12.0:
                    if np["y"] < cb["y"] + cb["h"] + 22.0 and np["y"] + np["h"] > cb["y"] - 22.0:
                        nc_y = np["y"] + np["h"] / 2.0
                        cc_y = cb["y"] + cb["h"] / 2.0
                        if nc_y <= cc_y:
                            np["y"] = round(cb["y"] - np["h"] - 28.0, 1)
                        else:
                            np["y"] = round(cb["y"] + cb["h"] + 28.0, 1)
                        moved = True
        if moved:
            cont_boxes = recompute_cont_boxes()
        else:
            break

    # Pre-detect backward feedback edges that need TOP bypass (when target has another node directly below it)
    def needs_top_feedback(e_item: dict[str, Any]) -> bool:
        s_id, t_id = str(e_item.get("source", "")), str(e_item.get("target", ""))
        if s_id not in node_pos or t_id not in node_pos:
            return False
        if direction != "LR" or stage_of.get(s_id, 0) <= stage_of.get(t_id, 0):
            return False
        tp = node_pos[t_id]
        for oid, op in node_pos.items():
            if oid == t_id:
                continue
            if op["y"] > tp["y"] + tp["h"] - 4.0 and op["x"] < tp["x"] + tp["w"] and op["x"] + op["w"] > tp["x"]:
                return True
        return False

    n_top_feedback = sum(1 for e in edges if needs_top_feedback(e))
    n_bot_feedback = sum(
        1
        for e in edges
        if direction == "LR" and e.get("source") in stage_of and e.get("target") in stage_of
        and stage_of[e["source"]] > stage_of[e["target"]] and not needs_top_feedback(e)
    )
    top_clearance = (margin + header_h + 18.0) + (n_top_feedback * 26.0 + 18.0 if n_top_feedback > 0 else 0.0)

    # Shift everything if any container pushed past top/left margin (or to make room for top feedback lanes)
    all_x0 = [p["x"] for p in node_pos.values()] + [b["x"] for b in cont_boxes.values()]
    all_y0 = [p["y"] for p in node_pos.values()] + [b["y"] for b in cont_boxes.values()]
    dx_shift = max(0.0, (margin + 8.0) - min(all_x0, default=margin))
    dy_shift = max(0.0, top_clearance - min(all_y0, default=top_origin))
    if dx_shift > 0 or dy_shift > 0:
        for p in node_pos.values():
            p["x"] = round(p["x"] + dx_shift, 1)
            p["y"] = round(p["y"] + dy_shift, 1)
        for b in cont_boxes.values():
            b["x"] = round(b["x"] + dx_shift, 1)
            b["y"] = round(b["y"] + dy_shift, 1)

    diagram_min_y = min([p["y"] for p in node_pos.values()] + [b["y"] for b in cont_boxes.values()] + [top_clearance])
    diagram_max_x = max([p["x"] + p["w"] for p in node_pos.values()] + [b["x"] + b["w"] for b in cont_boxes.values()] + [540.0])
    diagram_max_y = max([p["y"] + p["h"] for p in node_pos.values()] + [b["y"] + b["h"] for b in cont_boxes.values()] + [260.0])
    right_bypass_x = diagram_max_x + 26.0
    if n_top_feedback > 0:
        diagram_max_x = right_bypass_x + 18.0

    # Reserve bottom feedback lanes dynamically based on actual bottom-routed backward edge count
    feedback_lane_y = diagram_max_y + 30.0
    content_bottom_y = (feedback_lane_y + max(0, n_bot_feedback - 1) * 24.0 + 30.0) if n_bot_feedback > 0 else (diagram_max_y + 20.0)

    # 5. Build Data-Driven Legend items from ACTIVE categories & ACTIVE relations
    active_cat_ids: list[str] = []
    for n in nodes:
        cid = str(n.get("category", ""))
        if cid and cid not in active_cat_ids:
            active_cat_ids.append(cid)

    active_rel_ids: list[str] = []
    for e in edges:
        rel = str(e.get("relation", "causality"))
        if rel not in active_rel_ids:
            active_rel_ids.append(rel)

    canvas_w = round(max(diagram_max_x + margin + 12.0, estimate_text_width(title_text, fs_title) + 2 * margin + 24.0, 680.0), 1)

    # Compute legend panel layout (2 rows max: Row 1 Entity Categories, Row 2 Relation Types)
    legend_x = margin
    legend_y = round(content_bottom_y + 10.0, 1)
    legend_w = round(canvas_w - 2 * margin, 1)

    def layout_legend_rows(items: list[tuple[str, float]], start_x: float, max_w: float, row_h: float) -> tuple[list[tuple[str, float, float]], float]:
        placed: list[tuple[str, float, float]] = []
        cx = start_x
        cy = 0.0
        for key, iw in items:
            if cx > start_x and (cx - start_x + iw) > max_w:
                cx = start_x
                cy += row_h
            placed.append((key, cx, cy))
            cx += iw + 18.0
        return placed, (cy + row_h if items else 0.0)

    is_zh = any(0x2E80 <= ord(ch) <= 0x9FFF for ch in (title_text + " ".join(str(n.get("label", "")) for n in nodes)))
    cat_items_w = [(cid, 28.0 + estimate_text_width(str(categories.get(cid, {}).get("label", cid)), fs_legend)) for cid in active_cat_ids]
    rel_items_w = []
    for rel in active_rel_ids:
        rst = relation_styles.get(rel, {})
        rlab = str((rst.get("label_zh") if is_zh else None) or rst.get("label_en") or rel.title())
        rel_items_w.append((rel, 40.0 + estimate_text_width(rlab, fs_legend)))

    cat_placed, cat_h = layout_legend_rows(cat_items_w, legend_x + 92.0, legend_w - 108.0, 22.0)
    rel_placed, rel_h = layout_legend_rows(rel_items_w, legend_x + 92.0, legend_w - 108.0, 22.0)
    legend_h = round(16.0 + cat_h + (8.0 if cat_h and rel_h else 0.0) + rel_h + 6.0, 1)

    footer_notes = [a for a in ir.get("annotations", []) if a.get("placement", "footer") == "footer"]
    footer_h = (len(footer_notes) * 16.0 + 8.0) if footer_notes else 10.0
    canvas_h = round(legend_y + legend_h + footer_h + margin * 0.6, 1)
    height_mm = round(width_mm * (canvas_h / canvas_w), 2)

    # 6. Render SVG layers
    svg_lines: list[str] = []
    provenance_meta = {
        "generator": "scientific-schematic-skill/schematic_ir_to_svg.py",
        "schema_version": ir.get("schema_version", "1.0.0"),
        "preset": preset_name,
        "column": col_key,
        "width_mm": width_mm,
        "height_mm": height_mm,
        "palette": palette_name,
        "font_family": font_family,
        "active_categories": active_cat_ids,
        "active_relations": active_rel_ids,
        "csv_updates": csv_updates,
    }
    svg_lines.append(
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width_mm}mm" height="{height_mm}mm" '
        f'viewBox="0 0 {canvas_w} {canvas_h}" data-preset="{xml_escape(preset_name)}" '
        f'data-palette="{xml_escape(palette_name)}">'
    )
    svg_lines.append(f"  <metadata>{xml_escape(json.dumps(provenance_meta, ensure_ascii=False))}</metadata>")
    svg_lines.append("  <defs>")
    svg_lines.append(build_markers_defs(relation_styles))
    svg_lines.append("  </defs>")

    # Layer 1: Background + Title
    svg_lines.append('  <g id="layer-background">')
    svg_lines.append(f'    <rect id="canvas-bg" x="0" y="0" width="{canvas_w}" height="{canvas_h}" fill="#FFFFFF"/>')
    svg_lines.append(
        f'    <text id="figure-title" x="{margin}" y="{margin + fs_title:.1f}" '
        f'font-family="{xml_escape(font_family)}" font-size="{fs_title:.1f}" font-weight="700" fill="#0F172A">'
        f"{xml_escape(title_text)}</text>"
    )
    if subtitle_text:
        svg_lines.append(
            f'    <text id="figure-subtitle" x="{margin}" y="{margin + fs_title + 17.0:.1f}" '
            f'font-family="{xml_escape(font_family)}" font-size="{fs_subtitle:.1f}" font-weight="400" fill="#475569">'
            f"{xml_escape(subtitle_text)}</text>"
        )
    svg_lines.append("  </g>")

    # Layer 2: Containers (outermost first)
    trace_containers: list[dict[str, Any]] = []
    svg_lines.append('  <g id="layer-containers">')
    for c in sorted(containers, key=lambda item: cont_depths.get(item["id"], 0)):
        cid = c["id"]
        if cid not in cont_boxes:
            continue
        b = cont_boxes[cid]
        tok = palette.get(str(c.get("color_token", "slate")), default_tok)
        dash = ' stroke-dasharray="6,4"' if str(c.get("style", "solid")) == "dashed" else ""
        fill_opacity = "0.35" if cont_depths.get(cid, 0) == 0 else "0.55"
        sref = format_source_ref(c.get("source_refs"))
        plbl = str(c.get("panel_label", "")).strip()
        plbl_attr = f' data-panel-label="{xml_escape(plbl)}"' if plbl else ""
        svg_lines.append(
            f'    <g id="container-{xml_escape(cid)}" data-entity-id="{xml_escape(cid)}" '
            f'data-kind="container" data-bbox="{b["x"]},{b["y"]},{b["w"]},{b["h"]}"{plbl_attr} '
            f'data-verification="{xml_escape(str(c.get("verification", "verified")))}" '
            f'data-source-ref="{xml_escape(sref)}">'
        )
        svg_lines.append(
            f'      <rect id="container-{xml_escape(cid)}-rect" x="{b["x"]}" y="{b["y"]}" '
            f'width="{b["w"]}" height="{b["h"]}" rx="10" ry="10" '
            f'fill="{tok["fill"]}" fill-opacity="{fill_opacity}" stroke="{tok["stroke"]}" '
            f'stroke-width="1.35"{dash}/>'
        )
        hdr_x = b["x"] + 12.0
        if plbl:
            svg_lines.append(
                f'      <rect x="{b["x"] + 8.0:.1f}" y="{b["y"] + 6.0:.1f}" width="18" height="17" rx="4" '
                f'fill="{tok["stroke"]}"/>'
            )
            svg_lines.append(
                f'      <text id="container-{xml_escape(cid)}-panel" x="{b["x"] + 17.0:.1f}" y="{b["y"] + 18.2:.1f}" '
                f'text-anchor="middle" font-family="{xml_escape(font_family)}" font-size="{fs_cont:.1f}" '
                f'font-weight="700" fill="#FFFFFF">{xml_escape(plbl)}</text>'
            )
            hdr_x = b["x"] + 32.0
        svg_lines.append(
            f'      <text id="container-{xml_escape(cid)}-label" x="{hdr_x:.1f}" y="{b["y"] + 18.2:.1f}" '
            f'font-family="{xml_escape(font_family)}" font-size="{fs_cont:.1f}" font-weight="600" '
            f'fill="{tok["text"]}">{xml_escape(str(c.get("label", cid)))}</text>'
        )
        svg_lines.append("    </g>")
        trace_containers.append({
            "svg_id": f"container-{cid}",
            "entity_id": cid,
            "label": c.get("label", cid),
            "bbox": b,
            "source_refs": c.get("source_refs", []),
        })
    svg_lines.append("  </g>")

    # Layer 3: Edges (perimeter-attached routing + separate top sub-layer for de-collided label pills)
    trace_edges: list[dict[str, Any]] = []
    deferred_edge_labels: list[dict[str, Any]] = []
    svg_lines.append('  <g id="layer-edges">')
    feedback_idx = 0
    top_fb_idx = 0
    pair_counts: dict[tuple[str, str], int] = {}

    # Pre-compute forward fan-out slots per source node so multi-branch curves exit cleanly without overlap
    fwd_out_map: dict[str, list[str]] = {}
    for e in edges:
        s_id, t_id = str(e.get("source", "")), str(e.get("target", ""))
        if direction == "LR" and s_id in node_pos and t_id in node_pos and stage_of.get(s_id, 0) < stage_of.get(t_id, 0):
            fwd_out_map.setdefault(s_id, []).append(str(e["id"]))
    for s_id, eids in fwd_out_map.items():
        eids.sort(key=lambda eid_k: next((node_pos[str(ee["target"])]["y"] for ee in edges if str(ee["id"]) == eid_k), 0.0))

    for e in edges:
        eid = str(e["id"])
        src, dst = str(e.get("source", "")), str(e.get("target", ""))
        if src not in node_pos or dst not in node_pos:
            continue
        p1, p2 = node_pos[src], node_pos[dst]
        rel = str(e.get("relation", "causality"))
        rst = relation_styles.get(rel, relation_styles.get("causality", {"stroke": "#1F2937", "stroke_width": 1.6, "marker_end": "arrow-solid"}))
        stroke = rst.get("stroke", "#1F2937")
        sw = float(rst.get("stroke_width", 1.6))
        dash = f' stroke-dasharray="{rst["dasharray"]}"' if rst.get("dasharray") else ""
        m_end = f' marker-end="url(#{rst["marker_end"]})"' if rst.get("marker_end") else ""
        m_start = f' marker-start="url(#{rst["marker_start"]})"' if rst.get("marker_start") else ""

        pair_key = tuple(sorted((src, dst)))
        p_off = pair_counts.get(pair_key, 0)
        pair_counts[pair_key] = p_off + 1
        offset = (p_off * 14.0) if p_off else 0.0

        c1x, c1y = p1["x"] + p1["w"] / 2.0, p1["y"] + p1["h"] / 2.0
        c2x, c2y = p2["x"] + p2["w"] / 2.0, p2["y"] + p2["h"] / 2.0
        st1, st2 = stage_of.get(src, 0), stage_of.get(dst, 0)
        routed_top_fb = False

        if st1 == st2:
            # Vertical / same-stage connection (e.g., inhibition or parallel)
            if c1y < c2y:
                x1, y1 = c1x + offset, p1["y"] + p1["h"]
                x2, y2 = c2x + offset, p2["y"]
            else:
                x1, y1 = c1x + offset, p1["y"]
                x2, y2 = c2x + offset, p2["y"] + p2["h"]
            path_d = f"M {x1:.1f},{y1:.1f} L {x2:.1f},{y2:.1f}"
            lx, ly = (x1 + x2) / 2.0, (y1 + y2) / 2.0
        elif direction == "LR" and st1 > st2 and needs_top_feedback(e):
            # Target has lower obstacle in its column -> route cleanly outside right margin & over TOP lane
            routed_top_fb = True
            lane_y = diagram_min_y - 22.0 - top_fb_idx * 24.0
            rx_lane = right_bypass_x + top_fb_idx * 16.0
            top_fb_idx += 1
            x1, y1 = p1["x"] + p1["w"], c1y
            x2, y2 = c2x, p2["y"]
            r = 10.0
            path_d = (
                f"M {x1:.1f},{y1:.1f} L {rx_lane - r:.1f},{y1:.1f} "
                f"Q {rx_lane:.1f},{y1:.1f} {rx_lane:.1f},{y1 - r:.1f} "
                f"L {rx_lane:.1f},{lane_y + r:.1f} "
                f"Q {rx_lane:.1f},{lane_y:.1f} {rx_lane - r:.1f},{lane_y:.1f} "
                f"L {x2 + r:.1f},{lane_y:.1f} "
                f"Q {x2:.1f},{lane_y:.1f} {x2:.1f},{lane_y + r:.1f} "
                f"L {x2:.1f},{y2:.1f}"
            )
            lx, ly = (x2 + rx_lane) / 2.0, lane_y
        elif direction == "LR" and st1 > st2:
            # Feedback edge routed cleanly underneath the diagram along the dedicated bottom feedback lane
            lane_y = feedback_lane_y + feedback_idx * 20.0
            feedback_idx += 1
            x1, y1 = c1x, p1["y"] + p1["h"]
            x2, y2 = c2x, p2["y"] + p2["h"]
            r = 10.0
            dir_x = -1.0 if x2 < x1 else 1.0
            path_d = (
                f"M {x1:.1f},{y1:.1f} L {x1:.1f},{lane_y - r:.1f} "
                f"Q {x1:.1f},{lane_y:.1f} {x1 + dir_x * r:.1f},{lane_y:.1f} "
                f"L {x2 - dir_x * r:.1f},{lane_y:.1f} "
                f"Q {x2:.1f},{lane_y:.1f} {x2:.1f},{lane_y - r:.1f} "
                f"L {x2:.1f},{y2:.1f}"
            )
            lx, ly = (x1 + x2) / 2.0, lane_y
        elif direction == "LR":
            # Forward LR connection with clean vertical fan-out spacing when a node splits to multiple targets
            fan_list = fwd_out_map.get(src, [eid])
            fan_k = len(fan_list)
            fan_rank = fan_list.index(eid) if eid in fan_list else 0
            fan_dy = (fan_rank - (fan_k - 1) / 2.0) * min(16.0, (p1["h"] * 0.48) / max(1, fan_k))
            x1, y1 = p1["x"] + p1["w"], c1y + fan_dy + offset
            x2, y2 = p2["x"], c2y + offset
            dx = max(24.0, (x2 - x1) * 0.45)
            if abs(y1 - y2) < 4.0:
                path_d = polyline_to_path_d([(x1, y1), (x2, y2)], rst.get("dasharray", ""))
                lx, ly = (x1 + x2) / 2.0, y1 - 8.0
            else:
                if rst.get("dasharray"):
                    c_pts = []
                    for k in range(17):
                        t = k / 16.0
                        mt = 1.0 - t
                        c_pts.append((mt**3 * x1 + 3 * mt**2 * t * (x1 + dx) + 3 * mt * t**2 * (x2 - dx) + t**3 * x2, mt**3 * y1 + 3 * mt**2 * t * y1 + 3 * mt * t**2 * y2 + t**3 * y2))
                    path_d = polyline_to_path_d(c_pts, rst.get("dasharray", ""))
                else:
                    path_d = f"M {x1:.1f},{y1:.1f} C {x1 + dx:.1f},{y1:.1f} {x2 - dx:.1f},{y2:.1f} {x2:.1f},{y2:.1f}"
                # Evaluate true cubic Bezier point (stagger t slightly for multi-branch fan-out so branches never cross pills)
                t_pos = 0.50 if fan_k <= 1 else (0.58 if fan_rank == 0 else 0.44)
                mt = 1.0 - t_pos
                lx = mt**3 * x1 + 3 * mt**2 * t_pos * (x1 + dx) + 3 * mt * t_pos**2 * (x2 - dx) + t_pos**3 * x2
                ly = mt**3 * y1 + 3 * mt**2 * t_pos * y1 + 3 * mt * t_pos**2 * y2 + t_pos**3 * y2
        else:
            # TB forward/backward
            if c1y <= c2y:
                x1, y1 = c1x + offset, p1["y"] + p1["h"]
                x2, y2 = c2x + offset, p2["y"]
            else:
                x1, y1 = c1x + offset, p1["y"]
                x2, y2 = c2x + offset, p2["y"] + p2["h"]
            dy = max(24.0, abs(y2 - y1) * 0.45)
            sign = 1.0 if y2 >= y1 else -1.0
            path_d = f"M {x1:.1f},{y1:.1f} C {x1:.1f},{y1 + sign * dy:.1f} {x2:.1f},{y2 - sign * dy:.1f} {x2:.1f},{y2:.1f}"
            lx, ly = (x1 + x2) / 2.0, (y1 + y2) / 2.0

        sref = format_source_ref(e.get("source_refs"))
        verif = str(e.get("verification", "uncertain" if rel == "uncertain" else "verified"))
        svg_lines.append(
            f'    <g id="edge-{xml_escape(eid)}" data-edge-id="{xml_escape(eid)}" '
            f'data-source="{xml_escape(src)}" data-target="{xml_escape(dst)}" '
            f'data-relation="{xml_escape(rel)}" data-marker-end="{xml_escape(str(rst.get("marker_end", "")))}" '
            f'data-verification="{xml_escape(verif)}" data-source-ref="{xml_escape(sref)}">'
        )
        svg_lines.append(
            f'      <path id="edge-{xml_escape(eid)}-path" d="{path_d}" fill="none" '
            f'stroke="{stroke}" stroke-width="{sw}" stroke-linecap="round"{dash}{m_start}{m_end}/>'
        )
        # Explicit inline vector terminal geometry (BOTH start & end) so arrows, T-bars, diamonds & double arrows render identically in 100% of SVG engines
        end_ang = 0.0
        start_ang = math.pi
        if routed_top_fb:
            end_ang = math.pi / 2.0
            start_ang = math.pi
        elif st1 == st2:
            end_ang = math.pi / 2.0 if c1y < c2y else -math.pi / 2.0
            start_ang = -end_ang
        elif direction == "LR" and st1 > st2:
            end_ang = -math.pi / 2.0
            start_ang = -math.pi / 2.0
        elif direction == "LR":
            end_ang = 0.0
            start_ang = math.pi
        else:
            end_ang = math.pi / 2.0 if c1y <= c2y else -math.pi / 2.0
            start_ang = -end_ang

        def inline_terminal(m_id: str, tx: float, ty: float, ang: float, col: str) -> str:
            ux, uy = math.cos(ang), math.sin(ang)
            px_n, py_n = -uy, ux
            if m_id == "tbar-inhibition":
                return (
                    f'      <line x1="{tx + px_n * 7.2:.1f}" y1="{ty + py_n * 7.2:.1f}" '
                    f'x2="{tx - px_n * 7.2:.1f}" y2="{ty - py_n * 7.2:.1f}" '
                    f'stroke="{col}" stroke-width="2.8" stroke-linecap="round"/>'
                )
            if m_id == "diamond-open":
                mx, my = tx - ux * 5.0, ty - uy * 5.0
                bx, by = tx - ux * 10.0, ty - uy * 10.0
                pts = f"{tx:.1f},{ty:.1f} {mx + px_n * 4.2:.1f},{my + py_n * 4.2:.1f} {bx:.1f},{by:.1f} {mx - px_n * 4.2:.1f},{my - py_n * 4.2:.1f}"
                return f'      <polygon points="{pts}" fill="#FFFFFF" stroke="{col}" stroke-width="1.4"/>'
            if m_id == "arrow-temporal":
                bx, by = tx - ux * 8.5, ty - uy * 8.5
                return (
                    f'      <polyline points="{bx + px_n * 4.5:.1f},{by + py_n * 4.5:.1f} {tx:.1f},{ty:.1f} '
                    f'{bx - px_n * 4.5:.1f},{by - py_n * 4.5:.1f}" fill="none" stroke="{col}" stroke-width="2.0" '
                    f'stroke-linecap="round" stroke-linejoin="round"/>'
                )
            bx, by = tx - ux * 9.5, ty - uy * 9.5
            nx, ny = tx - ux * 6.8, ty - uy * 6.8
            fill_a = "#FFFFFF" if m_id == "arrow-uncertain" else col
            pts = f"{tx:.1f},{ty:.1f} {bx + px_n * 4.6:.1f},{by + py_n * 4.6:.1f} {nx:.1f},{ny:.1f} {bx - px_n * 4.6:.1f},{by - py_n * 4.6:.1f}"
            return f'      <polygon points="{pts}" fill="{fill_a}" stroke="{col}" stroke-width="1.1"/>'

        if rst.get("marker_start"):
            svg_lines.append(inline_terminal(str(rst["marker_start"]), x1, y1, start_ang, stroke))
        if rst.get("marker_end"):
            svg_lines.append(inline_terminal(str(rst["marker_end"]), x2, y2, end_ang, stroke))
        elabel = str(e.get("label", "")).strip()
        if rel == "uncertain" and "?" not in elabel:
            elabel = f"? {elabel}".strip()
        if elabel:
            ew = estimate_text_width(elabel, fs_edge) + 12.0
            eh = fs_edge + 7.0
            deferred_edge_labels.append({"eid": eid, "lx": lx, "ly": ly, "ew": ew, "eh": eh, "stroke": stroke, "text": elabel})
        svg_lines.append("    </g>")
        trace_edges.append({
            "svg_id": f"edge-{eid}",
            "edge_id": eid,
            "source": src,
            "target": dst,
            "relation": rel,
            "label": elabel,
            "verification": verif,
            "source_refs": e.get("source_refs", []),
        })

    # De-collide edge label pills and render them on top of all edge paths
    for i in range(len(deferred_edge_labels)):
        for j in range(i):
            a, b = deferred_edge_labels[i], deferred_edge_labels[j]
            if abs(a["lx"] - b["lx"]) < (a["ew"] + b["ew"]) / 2.0 + 4.0 and abs(a["ly"] - b["ly"]) < (a["eh"] + b["eh"]) / 2.0 + 4.0:
                a["ly"] += (a["eh"] + b["eh"]) / 2.0 + 6.0
    for lb in deferred_edge_labels:
        svg_lines.append(
            f'    <rect id="edge-{xml_escape(lb["eid"])}-label-bg" x="{lb["lx"] - lb["ew"] / 2.0:.1f}" y="{lb["ly"] - lb["eh"] / 2.0:.1f}" '
            f'width="{lb["ew"]:.1f}" height="{lb["eh"]:.1f}" rx="4" ry="4" fill="#FFFFFF" fill-opacity="0.96" '
            f'stroke="{lb["stroke"]}" stroke-opacity="0.35" stroke-width="0.75"/>'
        )
        svg_lines.append(
            f'    <text id="edge-{xml_escape(lb["eid"])}-label" x="{lb["lx"]:.1f}" y="{lb["ly"] + fs_edge * 0.34:.1f}" '
            f'text-anchor="middle" font-family="{xml_escape(font_family)}" font-size="{fs_edge:.1f}" '
            f'fill="{lb["stroke"]}">{xml_escape(lb["text"])}</text>'
        )
    svg_lines.append("  </g>")

    # Layer 4: Nodes (with selectable <text> and standardized IDs for source-preserving edits)
    trace_nodes: list[dict[str, Any]] = []
    svg_lines.append('  <g id="layer-nodes">')
    for n in nodes:
        nid = str(n["id"])
        m = node_metrics[nid]
        p = node_pos[nid]
        tok = m["token"]
        shape = m["shape"]
        sref = format_source_ref(n.get("source_refs"))
        verif = str(n.get("verification", "verified"))
        val_attr = "" if n.get("value") is None else f' data-value="{xml_escape(str(n["value"]))}"'
        dash_attr = ' stroke-dasharray="4,3"' if verif == "uncertain" else ""

        svg_lines.append(
            f'    <g id="node-{xml_escape(nid)}" data-entity-id="{xml_escape(nid)}" '
            f'data-container-id="{xml_escape(str(n.get("container_id") or ""))}" '
            f'data-bbox="{p["x"]},{p["y"]},{p["w"]},{p["h"]}" '
            f'data-category="{xml_escape(str(n.get("category", "")))}" '
            f'data-category-label="{xml_escape(m["cat_label"])}"'
            f'{val_attr} data-verification="{xml_escape(verif)}" data-source-ref="{xml_escape(sref)}">'
        )
        x, y, w, h = p["x"], p["y"], p["w"], p["h"]
        cx, cy = x + w / 2.0, y + h / 2.0
        if shape == "diamond":
            pts = f"{cx:.1f},{y:.1f} {x + w:.1f},{cy:.1f} {cx:.1f},{y + h:.1f} {x:.1f},{cy:.1f}"
            svg_lines.append(
                f'      <polygon id="node-{xml_escape(nid)}-shape" points="{pts}" '
                f'fill="{tok["fill"]}" stroke="{tok["stroke"]}" stroke-width="1.5"{dash_attr} filter="url(#soft-shadow)"/>'
            )
        elif shape == "pill":
            rx = round(h / 2.0, 1)
            svg_lines.append(
                f'      <rect id="node-{xml_escape(nid)}-shape" x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" '
                f'rx="{rx}" ry="{rx}" fill="{tok["fill"]}" stroke="{tok["stroke"]}" stroke-width="1.5"{dash_attr} filter="url(#soft-shadow)"/>'
            )
        elif shape == "rect":
            svg_lines.append(
                f'      <rect id="node-{xml_escape(nid)}-shape" x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" '
                f'rx="2" ry="2" fill="{tok["fill"]}" stroke="{tok["stroke"]}" stroke-width="1.5"{dash_attr} filter="url(#soft-shadow)"/>'
            )
        else:
            svg_lines.append(
                f'      <rect id="node-{xml_escape(nid)}-shape" x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" '
                f'rx="8" ry="8" fill="{tok["fill"]}" stroke="{tok["stroke"]}" stroke-width="1.5"{dash_attr} filter="url(#soft-shadow)"/>'
            )

        # Vertical stack of title lines, subtitle lines, and optional value badge
        title_lines = m["title_lines"]
        sub_lines = m["sub_lines"]
        val_lbl = m["val_lbl"]
        total_content_h = (
            len(title_lines) * (fs_node * 1.28)
            + len(sub_lines) * (fs_sub * 1.26)
            + (20.0 if val_lbl else 0.0)
        )
        cur_ty = cy - total_content_h / 2.0 + fs_node * 0.92
        if len(title_lines) == 1:
            svg_lines.append(
                f'      <text id="node-{xml_escape(nid)}-title" x="{cx:.1f}" y="{cur_ty:.1f}" text-anchor="middle" '
                f'font-family="{xml_escape(font_family)}" font-size="{fs_node:.1f}" font-weight="600" '
                f'fill="{tok["text"]}">{xml_escape(title_lines[0])}</text>'
            )
            cur_ty += fs_node * 1.28
        else:
            svg_lines.append(
                f'      <text id="node-{xml_escape(nid)}-title" x="{cx:.1f}" y="{cur_ty:.1f}" text-anchor="middle" '
                f'font-family="{xml_escape(font_family)}" font-size="{fs_node:.1f}" font-weight="600" fill="{tok["text"]}">'
            )
            for idx_l, line in enumerate(title_lines):
                dy_attr = "0" if idx_l == 0 else f"{fs_node * 1.24:.1f}"
                svg_lines.append(f'        <tspan x="{cx:.1f}" dy="{dy_attr}">{xml_escape(line)}</tspan>')
            svg_lines.append("      </text>")
            cur_ty += len(title_lines) * (fs_node * 1.26)

        if sub_lines:
            if len(sub_lines) == 1:
                svg_lines.append(
                    f'      <text id="node-{xml_escape(nid)}-subtitle" x="{cx:.1f}" y="{cur_ty:.1f}" text-anchor="middle" '
                    f'font-family="{xml_escape(font_family)}" font-size="{fs_sub:.1f}" font-weight="400" '
                    f'fill="#334155">{xml_escape(sub_lines[0])}</text>'
                )
            else:
                svg_lines.append(
                    f'      <text id="node-{xml_escape(nid)}-subtitle" x="{cx:.1f}" y="{cur_ty:.1f}" text-anchor="middle" '
                    f'font-family="{xml_escape(font_family)}" font-size="{fs_sub:.1f}" font-weight="400" fill="#334155">'
                )
                for idx_l, line in enumerate(sub_lines):
                    dy_attr = "0" if idx_l == 0 else f"{fs_sub * 1.22:.1f}"
                    svg_lines.append(f'        <tspan x="{cx:.1f}" dy="{dy_attr}">{xml_escape(line)}</tspan>')
                svg_lines.append("      </text>")
            cur_ty += len(sub_lines) * (fs_sub * 1.26)

        if val_lbl:
            bw = round(estimate_text_width(val_lbl, fs_sub) + 14.0, 1)
            bh = round(fs_sub + 6.0, 1)
            by = round(cur_ty - fs_sub * 0.65, 1)
            svg_lines.append(
                f'      <rect id="node-{xml_escape(nid)}-badge" x="{cx - bw / 2.0:.1f}" y="{by:.1f}" '
                f'width="{bw:.1f}" height="{bh:.1f}" rx="{bh / 2.0:.1f}" ry="{bh / 2.0:.1f}" fill="{tok["badge"]}"/>'
            )
            svg_lines.append(
                f'      <text id="node-{xml_escape(nid)}-badge-text" x="{cx:.1f}" y="{by + bh * 0.72:.1f}" '
                f'text-anchor="middle" font-family="{xml_escape(font_family)}" font-size="{fs_sub - 0.5:.1f}" '
                f'font-weight="600" fill="#FFFFFF">{xml_escape(val_lbl)}</text>'
            )

        svg_lines.append("    </g>")
        trace_nodes.append({
            "svg_id": f"node-{nid}",
            "entity_id": nid,
            "label": n.get("label", nid),
            "category": n.get("category", ""),
            "value": n.get("value"),
            "value_label": val_lbl,
            "verification": verif,
            "bbox": p,
            "source_refs": n.get("source_refs", []),
        })
    svg_lines.append("  </g>")

    # Layer 5: Annotations (footers + optional physical scale bar)
    svg_lines.append('  <g id="layer-annotations">')
    scale_bar = ir.get("scale_bar")
    if isinstance(scale_bar, dict) and scale_bar.get("label"):
        sb_x = canvas_w - margin - 86.0
        sb_y = margin + 22.0
        svg_lines.append(f'    <g id="schematic-scale-bar" data-scale-bar="true" data-source-ref="{xml_escape(str(scale_bar.get("source_ref", "")))}">')
        svg_lines.append(f'      <line x1="{sb_x:.1f}" y1="{sb_y:.1f}" x2="{sb_x + 56.0:.1f}" y2="{sb_y:.1f}" stroke="#0F172A" stroke-width="2.4"/>')
        svg_lines.append(f'      <line x1="{sb_x:.1f}" y1="{sb_y - 3.5:.1f}" x2="{sb_x:.1f}" y2="{sb_y + 3.5:.1f}" stroke="#0F172A" stroke-width="1.5"/>')
        svg_lines.append(f'      <line x1="{sb_x + 56.0:.1f}" y1="{sb_y - 3.5:.1f}" x2="{sb_x + 56.0:.1f}" y2="{sb_y + 3.5:.1f}" stroke="#0F172A" stroke-width="1.5"/>')
        svg_lines.append(f'      <text x="{sb_x + 28.0:.1f}" y="{sb_y - 6.0:.1f}" text-anchor="middle" font-family="{xml_escape(font_family)}" font-size="{fs_foot:.1f}" font-weight="600" fill="#0F172A">{xml_escape(str(scale_bar["label"]))}</text>')
        svg_lines.append("    </g>")
    fy = legend_y + legend_h + 15.0
    for ann in footer_notes:
        aid = str(ann.get("id", "ann"))
        svg_lines.append(
            f'    <text id="ann-{xml_escape(aid)}" x="{margin}" y="{fy:.1f}" '
            f'font-family="{xml_escape(font_family)}" font-size="{fs_foot:.1f}" fill="#64748B">'
            f"{xml_escape(str(ann.get('text', '')))}</text>"
        )
        fy += 15.0
    svg_lines.append("  </g>")

    # Layer 6: Auto-synchronized Legend
    svg_lines.append(
        f'  <g id="layer-legend" data-legend-categories="{xml_escape(",".join(active_cat_ids))}" '
        f'data-legend-relations="{xml_escape(",".join(active_rel_ids))}">'
    )
    svg_lines.append(
        f'    <rect id="legend-box" x="{legend_x}" y="{legend_y}" width="{legend_w}" height="{legend_h}" '
        f'rx="8" ry="8" fill="#F8FAFC" stroke="#CBD5E1" stroke-width="1.0"/>'
    )
    if cat_placed:
        row_y0 = legend_y + 18.0
        ent_hdr = "实体分类:" if is_zh else "Entities:"
        svg_lines.append(
            f'    <text x="{legend_x + 12.0:.1f}" y="{row_y0:.1f}" font-family="{xml_escape(font_family)}" '
            f'font-size="{fs_legend:.1f}" font-weight="700" fill="#334155">{ent_hdr}</text>'
        )
        for cid, ix, iy in cat_placed:
            cat = categories.get(cid, {})
            tok = palette.get(str(cat.get("color_token", "")), default_tok)
            shape = str(cat.get("shape", "rounded")).lower()
            ry = row_y0 + iy
            if shape == "diamond":
                pts = f"{ix + 8:.1f},{ry - 9:.1f} {ix + 16:.1f},{ry - 3.5:.1f} {ix + 8:.1f},{ry + 2:.1f} {ix:.1f},{ry - 3.5:.1f}"
                svg_lines.append(
                    f'    <polygon data-legend-cat="{xml_escape(cid)}" points="{pts}" fill="{tok["fill"]}" stroke="{tok["stroke"]}" stroke-width="1.3"/>'
                )
            elif shape == "pill":
                svg_lines.append(
                    f'    <rect data-legend-cat="{xml_escape(cid)}" x="{ix:.1f}" y="{ry - 9:.1f}" width="18" height="11" rx="5.5" ry="5.5" fill="{tok["fill"]}" stroke="{tok["stroke"]}" stroke-width="1.3"/>'
                )
            else:
                svg_lines.append(
                    f'    <rect data-legend-cat="{xml_escape(cid)}" x="{ix:.1f}" y="{ry - 9:.1f}" width="16" height="11" rx="3" ry="3" fill="{tok["fill"]}" stroke="{tok["stroke"]}" stroke-width="1.3"/>'
                )
            svg_lines.append(
                f'    <text x="{ix + 22.0:.1f}" y="{ry:.1f}" font-family="{xml_escape(font_family)}" '
                f'font-size="{fs_legend:.1f}" fill="#1E293B">{xml_escape(str(cat.get("label", cid)))}</text>'
            )

    if rel_placed:
        row_y1 = legend_y + 18.0 + cat_h + (8.0 if cat_h else 0.0)
        rel_hdr = "关系类型:" if is_zh else "Relations:"
        svg_lines.append(
            f'    <text x="{legend_x + 12.0:.1f}" y="{row_y1:.1f}" font-family="{xml_escape(font_family)}" '
            f'font-size="{fs_legend:.1f}" font-weight="700" fill="#334155">{rel_hdr}</text>'
        )
        for rel, ix, iy in rel_placed:
            rst = relation_styles.get(rel, {"stroke": "#1F2937", "stroke_width": 1.6, "marker_end": "arrow-solid"})
            ry = row_y1 + iy
            r_col = str(rst.get("stroke", "#1F2937"))
            m_end_id = str(rst.get("marker_end") or "")
            m_start_id = str(rst.get("marker_start") or "")
            ly_mid = ry - 3.5
            ld = polyline_to_path_d([(ix, ly_mid), (ix + 28.0, ly_mid)], str(rst.get("dasharray", "")))
            svg_lines.append(
                f'    <path data-legend-rel="{xml_escape(rel)}" d="{ld}" fill="none" stroke="{r_col}" '
                f'stroke-width="{rst.get("stroke_width", 1.6)}" stroke-linecap="round"/>'
            )
            # Explicit inline vector endpoint glyphs on legend relation samples so ALL renderers show T-bars/arrows/diamonds
            if m_start_id:
                svg_lines.append(f'    <polygon points="{ix:.1f},{ly_mid:.1f} {ix + 7.5:.1f},{ly_mid - 3.6:.1f} {ix + 5.5:.1f},{ly_mid:.1f} {ix + 7.5:.1f},{ly_mid + 3.6:.1f}" fill="{r_col}"/>')
            if m_end_id == "tbar-inhibition":
                svg_lines.append(f'    <line x1="{ix + 28.0:.1f}" y1="{ly_mid - 5.5:.1f}" x2="{ix + 28.0:.1f}" y2="{ly_mid + 5.5:.1f}" stroke="{r_col}" stroke-width="2.4" stroke-linecap="round"/>')
            elif m_end_id == "diamond-open":
                svg_lines.append(f'    <polygon points="{ix + 28.0:.1f},{ly_mid:.1f} {ix + 24.0:.1f},{ly_mid - 3.5:.1f} {ix + 20.0:.1f},{ly_mid:.1f} {ix + 24.0:.1f},{ly_mid + 3.5:.1f}" fill="#FFFFFF" stroke="{r_col}" stroke-width="1.3"/>')
            elif m_end_id == "arrow-temporal":
                svg_lines.append(f'    <polyline points="{ix + 21.5:.1f},{ly_mid - 3.8:.1f} {ix + 28.0:.1f},{ly_mid:.1f} {ix + 21.5:.1f},{ly_mid + 3.8:.1f}" fill="none" stroke="{r_col}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>')
            elif m_end_id:
                fill_l = "#FFFFFF" if m_end_id == "arrow-uncertain" else r_col
                svg_lines.append(f'    <polygon points="{ix + 28.0:.1f},{ly_mid:.1f} {ix + 20.5:.1f},{ly_mid - 3.6:.1f} {ix + 22.5:.1f},{ly_mid:.1f} {ix + 20.5:.1f},{ly_mid + 3.6:.1f}" fill="{fill_l}" stroke="{r_col}" stroke-width="1.0"/>')
            rlab = str((rst.get("label_zh") if is_zh else None) or rst.get("label_en") or rel.title())
            svg_lines.append(
                f'    <text x="{ix + 36.0:.1f}" y="{ry:.1f}" font-family="{xml_escape(font_family)}" '
                f'font-size="{fs_legend:.1f}" fill="#1E293B">{xml_escape(rlab)}</text>'
            )
    svg_lines.append("  </g>")
    svg_lines.append("</svg>")

    traceability = {
        "schema_version": "1.0.0",
        "title": title_text,
        "preset": preset_name,
        "column": col_key,
        "canvas": {"width_px": canvas_w, "height_px": canvas_h, "width_mm": width_mm, "height_mm": height_mm},
        "font_family": font_family,
        "active_categories": active_cat_ids,
        "active_relations": active_rel_ids,
        "csv_updates": csv_updates,
        "containers": trace_containers,
        "nodes": trace_nodes,
        "edges": trace_edges,
        "uncertain_items": [
            {"kind": "node", "id": n["id"], "label": n.get("label"), "source_refs": n.get("source_refs", [])}
            for n in nodes
            if str(n.get("verification", "verified")) == "uncertain"
        ]
        + [
            {"kind": "edge", "id": e["id"], "label": e.get("label"), "relation": e.get("relation"), "source_refs": e.get("source_refs", [])}
            for e in edges
            if str(e.get("verification", "verified")) == "uncertain" or e.get("relation") == "uncertain"
        ],
    }
    return "\n".join(svg_lines) + "\n", traceability


def main() -> int:
    parser = argparse.ArgumentParser(description="Compile grounded schematic IR JSON into layered editable SVG.")
    parser.add_argument("--ir", required=True, help="Path to schematic_ir.json")
    parser.add_argument("--out-svg", required=True, help="Output SVG path")
    parser.add_argument("--out-trace", help="Optional traceability_map.json output path")
    parser.add_argument("--presets", default=str(DEFAULT_PRESETS_PATH), help="Path to journal_export_presets.json")
    parser.add_argument("--font-family", default=DEFAULT_FONT_STACK, help="Preferred font-family stack from probe_env_and_case.py")
    parser.add_argument("--data-csv", help="Optional CSV file to live-refresh node values/categories before rendering")
    args = parser.parse_args()

    ir_path = Path(args.ir)
    if not ir_path.exists():
        print(json.dumps({"ok": False, "error": f"IR file not found: {ir_path}"}), file=sys.stderr)
        return 1
    presets_path = Path(args.presets)
    if not presets_path.exists():
        print(json.dumps({"ok": False, "error": f"Presets file not found: {presets_path}"}), file=sys.stderr)
        return 1

    ir = load_json(ir_path)
    presets_cfg = load_json(presets_path)
    data_csv = Path(args.data_csv) if args.data_csv else None

    svg_text, trace = layout_and_compile(ir, presets_cfg, args.font_family, data_csv=data_csv)
    out_svg = Path(args.out_svg)
    out_svg.parent.mkdir(parents=True, exist_ok=True)
    out_svg.write_text(svg_text, encoding="utf-8")

    if args.out_trace:
        out_trace = Path(args.out_trace)
        out_trace.parent.mkdir(parents=True, exist_ok=True)
        out_trace.write_text(json.dumps(trace, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    summary = {
        "ok": True,
        "out_svg": str(out_svg),
        "out_trace": args.out_trace,
        "nodes": len(trace["nodes"]),
        "edges": len(trace["edges"]),
        "containers": len(trace["containers"]),
        "canvas": trace["canvas"],
        "uncertain_count": len(trace["uncertain_items"]),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
