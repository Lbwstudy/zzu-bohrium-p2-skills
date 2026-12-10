#!/usr/bin/env python3
"""Universal source-preserving SVG journal restyler, label patcher, and exporter (Challenge 2).

Works on BOTH self-generated traced SVGs AND arbitrary third-party SVGs (Matplotlib, R/ggplot2,
Inkscape, Illustrator, GraphPad Prism):
- Mathematical geometry invariance proof: computes canonical geometry_sha256_before &
  geometry_sha256_after across all shape geometry attributes (d, points, x/y/width/height,
  cx/cy/r/rx/ry, x1/y1/x2/y2, transform) proving ZERO drift in bound data coordinates.
- Dual-mode color remapping:
  1) Exact `data-series` mapping when present;
  2) Universal chromatic color clustering (both XML attributes and inline style="...") for
     external SVGs without custom metadata, plus explicit `--color-map "#old=#new"` overrides.
- Universal font & text editing:
  * Updates font-family in XML attrs, inline styles, and <style> CSS blocks;
  * Supports `--text-patch "id=New"` AND `--text-replace "Old=New"` (for ID-less external SVGs);
  * Supports `--font-scale`, `--line-width-scale`, and universal `--transparent-bg`.
- Direct re-export to vector PDF & >=300 DPI PNG via `--out-pdf` / `--out-png` / `--dpi`.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path
from typing import Any

SVG_NS = "http://www.w3.org/2000/svg"
ET.register_namespace("", SVG_NS)

SKILL_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_STYLES_PATH = SKILL_ROOT / "references" / "journal_styles.json"

GEOM_TAGS = {"path", "rect", "circle", "ellipse", "line", "polyline", "polygon"}
GEOM_ATTRS = ("d", "points", "x", "y", "width", "height", "cx", "cy", "r", "rx", "ry", "x1", "y1", "x2", "y2", "transform")

NAMED_COLORS = {
    "red": "#ff0000", "blue": "#0000ff", "green": "#008000", "orange": "#ffa500",
    "purple": "#800080", "cyan": "#00ffff", "magenta": "#ff00ff", "teal": "#008080",
    "navy": "#000080", "maroon": "#800000", "olive": "#808000", "coral": "#ff7f50",
    "steelblue": "#4682b4", "crimson": "#dc143c", "forestgreen": "#228b22",
    "royalblue": "#4169e1", "darkorange": "#ff8c00", "dodgerblue": "#1e90ff",
    "salmon": "#fa8072", "gold": "#ffd700", "indigo": "#4b0082", "tomato": "#ff6347",
}


def load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def local_name(el: ET.Element) -> str:
    return el.tag.split("}", 1)[-1] if "}" in el.tag else el.tag


def normalize_color(raw: str | None) -> str | None:
    if not raw:
        return None
    s = raw.strip().lower()
    if s in ("none", "transparent", "") or s.startswith("url("):
        return None
    if s in NAMED_COLORS:
        return NAMED_COLORS[s]
    m_hex6 = re.fullmatch(r"#([0-9a-f]{6})", s)
    if m_hex6:
        return f"#{m_hex6.group(1)}"
    m_hex3 = re.fullmatch(r"#([0-9a-f])([0-9a-f])([0-9a-f])", s)
    if m_hex3:
        return f"#{m_hex3.group(1)*2}{m_hex3.group(2)*2}{m_hex3.group(3)*2}"
    m_rgb = re.fullmatch(r"rgb\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*\)", s)
    if m_rgb:
        r, g, b = (min(255, int(m_rgb.group(i))) for i in (1, 2, 3))
        return f"#{r:02x}{g:02x}{b:02x}"
    return None


def is_chromatic(hex_col: str) -> bool:
    """Return True if color is chromatic (not pure black/white/neutral gray)."""
    h = hex_col.lstrip("#")
    if len(h) != 6:
        return False
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    chroma = max(r, g, b) - min(r, g, b)
    return chroma >= 22


def parse_style(style_str: str) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for part in (style_str or "").split(";"):
        part = part.strip()
        if ":" in part:
            k, v = part.split(":", 1)
            out.append((k.strip().lower(), v.strip()))
    return out


def serialize_style(pairs: list[tuple[str, str]]) -> str:
    return "; ".join(f"{k}: {v}" for k, v in pairs)


def compute_geometry_sha256(root: ET.Element) -> str:
    """Hash canonical geometry of every drawable shape to mathematically prove zero coordinate drift."""
    h = hashlib.sha256()
    idx = 0
    for el in root.iter():
        tag = local_name(el)
        if tag not in GEOM_TAGS:
            continue
        eid = el.attrib.get("id", "")
        if eid in ("canvas-bg", "background", "bg"):
            continue
        rec = [str(idx), tag]
        for a in GEOM_ATTRS:
            if a in el.attrib:
                rec.append(f"{a}={el.attrib[a].strip()}")
        h.update(("|".join(rec) + "\n").encode("utf-8"))
        idx += 1
    return h.hexdigest()


def _detect_background_elements(root: ET.Element) -> list[ET.Element]:
    """Identify canvas background rect/path elements across own SVGs and Matplotlib SVGs."""
    cands: list[ET.Element] = []
    for el in root.iter():
        eid = el.attrib.get("id", "")
        tag = local_name(el)
        if eid in ("canvas-bg", "background", "bg"):
            cands.append(el)
            return cands
        # Matplotlib root figure patch is typically <g id="patch_1"><path style="fill: #ffffff".../></g>
        if eid == "patch_1" and tag == "g":
            for ch in el:
                if local_name(ch) in ("path", "rect"):
                    st = dict(parse_style(ch.attrib.get("style", "")))
                    fill = normalize_color(st.get("fill") or ch.attrib.get("fill"))
                    if fill == "#ffffff":
                        cands.append(ch)
                        return cands
    # Fallback: first white rect with width/height near 100% or full viewBox
    for el in list(root)[:4]:
        if local_name(el) == "rect":
            st = dict(parse_style(el.attrib.get("style", "")))
            fill = normalize_color(st.get("fill") or el.attrib.get("fill"))
            if fill == "#ffffff":
                cands.append(el)
                break
    return cands


def _reexport_svg(svg_path: Path, out_pdf: Path | None, out_png: Path | None, dpi: int) -> dict[str, Any]:
    """Re-export modified SVG to vector PDF and >=300 DPI PNG using available system/Python backends."""
    res: dict[str, Any] = {"backends_used": {}, "limitations": []}
    rsvg = shutil.which("rsvg-convert")
    inkscape = shutil.which("inkscape")

    def _convert_svg_to_pdf(target_pdf: Path) -> bool:
        target_pdf.parent.mkdir(parents=True, exist_ok=True)
        if rsvg:
            p = subprocess.run([rsvg, "-f", "pdf", "-o", str(target_pdf), str(svg_path)], capture_output=True, text=True)
            if p.returncode == 0 and target_pdf.exists() and target_pdf.stat().st_size > 100:
                res["backends_used"]["pdf"] = "rsvg-convert"
                return True
        if inkscape:
            p = subprocess.run([inkscape, str(svg_path), "--export-type=pdf", f"--export-filename={target_pdf}"], capture_output=True, text=True)
            if p.returncode == 0 and target_pdf.exists() and target_pdf.stat().st_size > 100:
                res["backends_used"]["pdf"] = "inkscape"
                return True
        try:
            import cairosvg  # type: ignore
            cairosvg.svg2pdf(url=str(svg_path), write_to=str(target_pdf))
            if target_pdf.exists() and target_pdf.stat().st_size > 100:
                res["backends_used"]["pdf"] = "cairosvg"
                return True
        except Exception:
            pass
        try:
            import pymupdf  # type: ignore
            if hasattr(pymupdf, "TOOLS"):
                pymupdf.TOOLS.mupdf_display_errors(False)
            doc = pymupdf.open(str(svg_path))
            pdf_bytes = doc.convert_to_pdf()
            target_pdf.write_bytes(pdf_bytes)
            doc.close()
            if target_pdf.exists() and target_pdf.stat().st_size > 100:
                res["backends_used"]["pdf"] = "pymupdf"
                return True
        except Exception as exc:
            res["limitations"].append(f"PDF export unavailable: {exc}")
        return False

    if out_pdf:
        res["pdf_ok"] = _convert_svg_to_pdf(out_pdf)
        res["pdf_path"] = str(out_pdf)

    if out_png:
        out_png.parent.mkdir(parents=True, exist_ok=True)
        done = False
        if rsvg:
            p = subprocess.run([rsvg, "-d", str(dpi), "-p", str(dpi), "-o", str(out_png), str(svg_path)], capture_output=True, text=True)
            if p.returncode == 0 and out_png.exists() and out_png.stat().st_size > 100:
                res["backends_used"]["png"] = "rsvg-convert"
                done = True
        if not done and inkscape:
            p = subprocess.run([inkscape, str(svg_path), "--export-type=png", f"--export-dpi={dpi}", f"--export-filename={out_png}"], capture_output=True, text=True)
            if p.returncode == 0 and out_png.exists() and out_png.stat().st_size > 100:
                res["backends_used"]["png"] = "inkscape"
                done = True
        if not done:
            try:
                import cairosvg  # type: ignore
                cairosvg.svg2png(url=str(svg_path), write_to=str(out_png), dpi=dpi)
                if out_png.exists() and out_png.stat().st_size > 100:
                    res["backends_used"]["png"] = "cairosvg"
                    done = True
            except Exception:
                pass
        if not done:
            try:
                import pymupdf  # type: ignore
                if hasattr(pymupdf, "TOOLS"):
                    pymupdf.TOOLS.mupdf_display_errors(False)
                doc = pymupdf.open(str(svg_path))
                page = doc[0]
                zoom = max(1.0, float(dpi) / 72.0)
                pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
                pix.save(str(out_png))
                doc.close()
                if out_png.exists() and out_png.stat().st_size > 100:
                    res["backends_used"]["png"] = "pymupdf"
                    done = True
            except Exception as exc:
                res["limitations"].append(f"PNG export unavailable: {exc}")
        res["png_ok"] = done
        res["png_path"] = str(out_png)
        res["dpi"] = dpi
    return res


def main() -> int:
    parser = argparse.ArgumentParser(description="Universal source-preserving SVG restyler & label patcher with geometry-invariance verification.")
    parser.add_argument("--in-svg", required=True, help="Existing editable SVG path (own or third-party)")
    parser.add_argument("--out-svg", required=True, help="Output modified SVG path")
    parser.add_argument("--preset", help="Target journal preset name from journal_styles.json (Nature, Science, Cell, IEEE, Academic_CJK)")
    parser.add_argument("--styles", default=str(DEFAULT_STYLES_PATH), help="Path to journal_styles.json")
    parser.add_argument("--color-map", action="append", default=[], help="Explicit color remap '#old=#new' (repeatable)")
    parser.add_argument("--text-patch", action="append", default=[], help="Target text replacement by element id: 'element_id=New Text' (repeatable)")
    parser.add_argument("--text-replace", action="append", default=[], help="Global text replacement by content (for ID-less third-party SVGs): 'Old Text=New Text' (repeatable)")
    parser.add_argument("--font-family", help="Explicit override font-family stack")
    parser.add_argument("--font-scale", type=float, default=None, help="Multiply existing text font-sizes by this factor (e.g., 1.1)")
    parser.add_argument("--line-width-scale", type=float, default=None, help="Multiply stroke-widths by this factor (e.g., 1.2)")
    parser.add_argument("--transparent-bg", action="store_true", help="Switch canvas background to transparent")
    parser.add_argument("--out-pdf", help="Optional re-exported PDF path")
    parser.add_argument("--out-png", help="Optional re-exported PNG path")
    parser.add_argument("--dpi", type=int, default=300, help="Raster DPI for --out-png (default: 300)")
    parser.add_argument("--out-changes", help="Output change_records.json path")
    args = parser.parse_args()

    in_svg = Path(args.in_svg)
    if not in_svg.exists():
        print(json.dumps({"ok": False, "error": f"Input SVG not found: {in_svg}"}, ensure_ascii=False), file=sys.stderr)
        return 1

    tree = ET.parse(in_svg)
    root = tree.getroot()
    geom_before = compute_geometry_sha256(root)
    changes: list[dict[str, Any]] = []

    explicit_cmap: dict[str, str] = {}
    for item in args.color_map:
        if "=" in item:
            k, v = item.split("=", 1)
            nk, nv = normalize_color(k), normalize_color(v)
            if nk and nv:
                explicit_cmap[nk] = nv

    preset: dict[str, Any] | None = None
    if args.preset:
        styles_cfg = load_json(Path(args.styles))
        presets = styles_cfg.get("presets", {})
        if args.preset not in presets:
            print(json.dumps({"ok": False, "error": f"Unknown preset '{args.preset}'. Available: {list(presets.keys())}"}, ensure_ascii=False), file=sys.stderr)
            return 1
        preset = presets[args.preset]

    # Build color mapping: 1) data-series if present, 2) universal chromatic color clustering
    series_colors: dict[str, str] = {}
    color_remap: dict[str, str] = dict(explicit_cmap)
    recolored = 0
    retyped = 0

    if preset is not None:
        old_preset = root.attrib.get("data-style-preset", "external_or_unknown")
        palette = list(preset.get("palette", []))
        series_names: list[str] = []
        for el in root.iter():
            sv = el.attrib.get("data-series")
            if sv and sv not in series_names:
                series_names.append(sv)
        if series_names:
            series_colors = {s: palette[i % len(palette)] for i, s in enumerate(series_names)}
        else:
            # Universal chromatic color clustering for third-party SVGs (Matplotlib, R, Inkscape)
            freq: Counter[str] = Counter()
            for el in root.iter():
                if local_name(el) not in GEOM_TAGS:
                    continue
                for attr in ("fill", "stroke"):
                    nc = normalize_color(el.attrib.get(attr))
                    if nc and is_chromatic(nc):
                        freq[nc] += 1
                for sk, sv in parse_style(el.attrib.get("style", "")):
                    if sk in ("fill", "stroke"):
                        nc = normalize_color(sv)
                        if nc and is_chromatic(nc):
                            freq[nc] += 1
            for idx_c, (old_hex, _) in enumerate(freq.most_common()):
                if old_hex not in color_remap and palette:
                    color_remap[old_hex] = palette[idx_c % len(palette)].lower()

        # Apply data-series colors first
        if series_colors:
            for el in root.iter():
                sv = el.attrib.get("data-series")
                if not sv or sv not in series_colors:
                    continue
                new_col = series_colors[sv]
                changed_el = False
                for attr in ("fill", "stroke"):
                    nc = normalize_color(el.attrib.get(attr))
                    if nc and is_chromatic(nc):
                        el.attrib[attr] = new_col
                        changed_el = True
                if "style" in el.attrib:
                    pairs = parse_style(el.attrib["style"])
                    new_pairs = []
                    for sk, sval in pairs:
                        if sk in ("fill", "stroke"):
                            nc = normalize_color(sval)
                            if nc and is_chromatic(nc):
                                sval = new_col
                                changed_el = True
                        new_pairs.append((sk, sval))
                    if changed_el:
                        el.attrib["style"] = serialize_style(new_pairs)
                if changed_el:
                    recolored += 1

        # Apply font-family from preset (unless overridden explicitly later)
        fonts_cfg = preset.get("fonts", {})
        font_list = fonts_cfg.get("cjk") if args.preset == "Academic_CJK" else fonts_cfg.get("latin", ["DejaVu Sans", "Arial", "sans-serif"])
        target_font = args.font_family or ", ".join(font_list)
        root.attrib["data-style-preset"] = args.preset

        for el in root.iter():
            tag = local_name(el)
            if tag in ("text", "tspan"):
                if "font-family" in el.attrib or tag == "text":
                    el.attrib["font-family"] = target_font
                    retyped += 1
                if "style" in el.attrib:
                    pairs = parse_style(el.attrib["style"])
                    found_ff = False
                    new_pairs = []
                    for sk, sval in pairs:
                        if sk == "font-family":
                            new_pairs.append((sk, target_font))
                            found_ff = True
                        elif sk == "font":
                            # Matplotlib shorthand: font: 700 9px 'DejaVu Sans'
                            sval = re.sub(r"(\d+(?:\.\d+)?(?:px|pt)\s+).*$", rf"\1{target_font}", sval)
                            new_pairs.append((sk, sval))
                            found_ff = True
                        else:
                            new_pairs.append((sk, sval))
                    if found_ff:
                        el.attrib["style"] = serialize_style(new_pairs)
                        retyped += 1
            elif tag == "style" and el.text:
                el.text = re.sub(r"font-family\s*:[^;\}]+", f"font-family: {target_font}", el.text)

        changes.append({
            "op": "switch_journal_preset",
            "mode": "data_series" if series_colors else "universal_color_clustering",
            "before_preset": old_preset,
            "after_preset": args.preset,
            "palette_mapping": series_colors if series_colors else color_remap,
            "font_family_after": target_font,
            "elements_recolored": recolored,
            "text_elements_updated": retyped,
        })

    # Apply color_remap (either from universal clustering or explicit --color-map)
    if color_remap:
        cmap_hits = 0
        for el in root.iter():
            if local_name(el) not in GEOM_TAGS:
                continue
            changed_el = False
            for attr in ("fill", "stroke"):
                nc = normalize_color(el.attrib.get(attr))
                if nc and nc in color_remap:
                    el.attrib[attr] = color_remap[nc]
                    changed_el = True
            if "style" in el.attrib:
                pairs = parse_style(el.attrib["style"])
                new_pairs = []
                for sk, sval in pairs:
                    if sk in ("fill", "stroke"):
                        nc = normalize_color(sval)
                        if nc and nc in color_remap:
                            sval = color_remap[nc]
                            changed_el = True
                    new_pairs.append((sk, sval))
                if changed_el:
                    el.attrib["style"] = serialize_style(new_pairs)
            if changed_el:
                cmap_hits += 1
        recolored += cmap_hits
        if changes and changes[-1].get("op") == "switch_journal_preset":
            changes[-1]["elements_recolored"] = recolored
        elif explicit_cmap:
            changes.append({"op": "explicit_color_map", "mapping": explicit_cmap, "elements_recolored": cmap_hits})

    # Standalone --font-family when no --preset given
    if args.font_family and preset is None:
        ff_hits = 0
        for el in root.iter():
            if local_name(el) in ("text", "tspan"):
                el.attrib["font-family"] = args.font_family
                ff_hits += 1
        changes.append({"op": "override_font_family", "after": args.font_family, "elements_updated": ff_hits})

    # Optional --font-scale & --line-width-scale
    if args.font_scale is not None and args.font_scale > 0:
        fs_hits = 0
        for el in root.iter():
            if local_name(el) in ("text", "tspan"):
                if "font-size" in el.attrib:
                    m = re.match(r"^([0-9.]+)(.*)$", el.attrib["font-size"].strip())
                    if m:
                        el.attrib["font-size"] = f"{float(m.group(1)) * args.font_scale:.2f}{m.group(2)}"
                        fs_hits += 1
                if "style" in el.attrib:
                    def _scale_px(m_obj: re.Match[str]) -> str:
                        return f"{float(m_obj.group(1)) * args.font_scale:.2f}{m_obj.group(2)}"
                    new_st, n_sub = re.subn(r"(\d+(?:\.\d+)?)(px|pt)", _scale_px, el.attrib["style"])
                    if n_sub:
                        el.attrib["style"] = new_st
                        fs_hits += 1
        changes.append({"op": "scale_fonts", "factor": args.font_scale, "elements_updated": fs_hits})

    if args.line_width_scale is not None and args.line_width_scale > 0:
        lw_hits = 0
        for el in root.iter():
            if local_name(el) not in GEOM_TAGS:
                continue
            if "stroke-width" in el.attrib:
                m = re.match(r"^([0-9.]+)(.*)$", el.attrib["stroke-width"].strip())
                if m:
                    el.attrib["stroke-width"] = f"{float(m.group(1)) * args.line_width_scale:.3g}{m.group(2)}"
                    lw_hits += 1
            if "style" in el.attrib and "stroke-width" in el.attrib["style"]:
                new_st, n_sub = re.subn(
                    r"(stroke-width\s*:\s*)([0-9.]+)",
                    lambda m_obj: f"{m_obj.group(1)}{float(m_obj.group(2)) * args.line_width_scale:.3g}",
                    el.attrib["style"],
                )
                if n_sub:
                    el.attrib["style"] = new_st
                    lw_hits += 1
        changes.append({"op": "scale_line_widths", "factor": args.line_width_scale, "elements_updated": lw_hits})

    # Universal transparent background
    if args.transparent_bg:
        bg_els = _detect_background_elements(root)
        for bg_el in bg_els:
            old_f = bg_el.attrib.get("fill") or bg_el.attrib.get("style", "")
            if "style" in bg_el.attrib:
                pairs = [(k, ("none" if k == "fill" else v)) for k, v in parse_style(bg_el.attrib["style"])]
                bg_el.attrib["style"] = serialize_style(pairs)
            else:
                bg_el.attrib["fill"] = "none"
            changes.append({"op": "transparent_bg", "target_id": bg_el.attrib.get("id", "<bg>"), "before": old_f, "after": "none"})

    # Exact ID text patch
    for item in args.text_patch:
        if "=" not in item:
            continue
        tid, new_txt = item.split("=", 1)
        tid = tid.strip()
        found = next((el for el in root.iter() if el.attrib.get("id") == tid), None)
        if found is not None:
            old_txt = "".join(found.itertext())
            for ch in list(found):
                found.remove(ch)
            found.text = new_txt
            changes.append({"op": "update_text_by_id", "target_id": tid, "before": old_txt, "after": new_txt, "applied": True})
        else:
            changes.append({"op": "update_text_by_id", "target_id": tid, "applied": False, "error": "id not found"})

    # Content-based text replace (works on ANY third-party SVG without IDs!)
    for item in args.text_replace:
        if "=" not in item:
            continue
        old_sub, new_sub = item.split("=", 1)
        hits = 0
        for el in root.iter():
            if local_name(el) in ("text", "tspan"):
                if el.text and old_sub in el.text:
                    el.text = el.text.replace(old_sub, new_sub)
                    hits += 1
                if el.tail and old_sub in el.tail:
                    el.tail = el.tail.replace(old_sub, new_sub)
                    hits += 1
        changes.append({"op": "replace_text_content", "before": old_sub, "after": new_sub, "matches_replaced": hits, "applied": hits > 0})

    geom_after = compute_geometry_sha256(root)
    geom_invariant = geom_before == geom_after

    out_svg = Path(args.out_svg)
    out_svg.parent.mkdir(parents=True, exist_ok=True)
    tree.write(out_svg, encoding="utf-8", xml_declaration=True)

    exp_info: dict[str, Any] = {}
    if args.out_pdf or args.out_png:
        exp_info = _reexport_svg(
            out_svg,
            Path(args.out_pdf) if args.out_pdf else None,
            Path(args.out_png) if args.out_png else None,
            args.dpi,
        )

    payload = {
        "ok": geom_invariant,
        "in_svg": str(in_svg),
        "out_svg": str(out_svg),
        "geometry_sha256_before": geom_before,
        "geometry_sha256_after": geom_after,
        "geometry_invariant_verified": geom_invariant,
        "change_records": changes,
        "export": exp_info,
    }
    if args.out_changes:
        out_c = Path(args.out_changes)
        out_c.parent.mkdir(parents=True, exist_ok=True)
        out_c.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0 if geom_invariant else 2


if __name__ == "__main__":
    raise SystemExit(main())
