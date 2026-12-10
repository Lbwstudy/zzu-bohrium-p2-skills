#!/usr/bin/env python3
"""Deep OOXML PPTX Template Contract Extractor (Challenge 9).

Stdlib-only CLI tool inspecting any target .pptx/.potx template to emit template_contract.json:
- Slide size (EMU, inches, mm, aspect ratio)
- SlideMaster & Theme SHA-256 fingerprints
- Theme color palette (dk1/lt1/dk2/lt2/accent1..6) + WCAG 2.1 contrast matrix
- Theme major/minor Latin & East Asian (CJK) font declarations
- Complete SlideLayout catalog with placeholder idx, type, and exact bounding boxes.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

EMU_PER_INCH = 914400.0
EMU_PER_MM = 36000.0


def hex_to_rgb(h: str) -> tuple[int, int, int]:
    h = h.strip().lstrip("#")
    if len(h) != 6:
        return (0, 0, 0)
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def rel_luminance(rgb: tuple[int, int, int]) -> float:
    vals = []
    for c in rgb:
        s = c / 255.0
        vals.append(s / 12.92 if s <= 0.03928 else ((s + 0.055) / 1.055) ** 2.4)
    return 0.2126 * vals[0] + 0.7152 * vals[1] + 0.0722 * vals[2]


def wcag_contrast(hex1: str, hex2: str) -> float:
    l1 = rel_luminance(hex_to_rgb(hex1))
    l2 = rel_luminance(hex_to_rgb(hex2))
    hi, lo = max(l1, l2), min(l1, l2)
    return round((hi + 0.05) / (lo + 0.05), 2)


def infer_layout_role(lname: str, ltype: str, phs: list[dict[str, Any]], idx: int) -> str:
    low = (lname or "").lower()
    lt = (ltype or "").lower()
    ph_types = {str(p.get("type", "")) for p in phs}
    if lt in ("title", "titleonly") and ("ctrTitle" in ph_types or "title" in low or idx == 0):
        return "title"
    if "sec" in lt or "section" in low or "divider" in low:
        return "section"
    if "two" in lt or "two" in low or "compar" in low or "2col" in low:
        return "two_column"
    if "blank" in lt or "blank" in low or not phs:
        return "blank"
    if "title" in ph_types and ("body" in ph_types or "obj" in ph_types or len(phs) >= 2):
        return "content"
    return "content" if idx == 1 else "other"


def extract_color_hex(el: ET.Element) -> str | None:
    for ch in el:
        if ch.tag.endswith("}srgbClr") and ch.attrib.get("val"):
            return ch.attrib["val"].upper()
        if ch.tag.endswith("}sysClr") and ch.attrib.get("lastClr"):
            return ch.attrib["lastClr"].upper()
    return None


def inspect_template(tpl_path: Path) -> dict[str, Any]:
    with zipfile.ZipFile(tpl_path, "r") as zf:
        names = set(zf.namelist())
        pres_root = ET.fromstring(zf.read("ppt/presentation.xml"))
        sld_sz = next((e for e in pres_root.iter() if e.tag.endswith("}sldSz")), None)
        cx = int(sld_sz.attrib.get("cx", 12192000)) if sld_sz is not None else 12192000
        cy = int(sld_sz.attrib.get("cy", 6858000)) if sld_sz is not None else 6858000

        # Master & Theme hashes
        master_hashes = {}
        for n in sorted(names):
            if (n.startswith("ppt/slideMasters/") or n.startswith("ppt/theme/")) and n.endswith(".xml"):
                master_hashes[n] = hashlib.sha256(zf.read(n)).hexdigest()

        # Theme colors & fonts
        colors: dict[str, str] = {}
        fonts = {"major_latin": "", "major_ea": "", "minor_latin": "", "minor_ea": ""}
        theme_file = next((n for n in sorted(names) if re.match(r"^ppt/theme/theme\d+\.xml$", n)), None)
        if theme_file:
            troot = ET.fromstring(zf.read(theme_file))
            clr_scheme = next((e for e in troot.iter() if e.tag.endswith("}clrScheme")), None)
            if clr_scheme is not None:
                for ch in clr_scheme:
                    cname = ch.tag.split("}", 1)[-1]
                    hx = extract_color_hex(ch)
                    if hx:
                        colors[cname] = hx
            for fn_tag, pref in (("majorFont", "major"), ("minorFont", "minor")):
                fnode = next((e for e in troot.iter() if e.tag.endswith("}" + fn_tag)), None)
                if fnode is not None:
                    for ch in fnode:
                        if ch.tag.endswith("}latin"):
                            fonts[f"{pref}_latin"] = ch.attrib.get("typeface", "")
                        elif ch.tag.endswith("}ea"):
                            fonts[f"{pref}_ea"] = ch.attrib.get("typeface", "")

        bg_hex = colors.get("lt1", "FFFFFF")
        wcag_matrix = {k: {"hex": f"#{v}", "contrast_vs_lt1": wcag_contrast(v, bg_hex), "passes_AA_normal": wcag_contrast(v, bg_hex) >= 4.5, "passes_AA_large": wcag_contrast(v, bg_hex) >= 3.0} for k, v in colors.items()}

        # SlideLayouts & Placeholders
        layout_files = sorted(
            [n for n in names if re.match(r"^ppt/slideLayouts/slideLayout\d+\.xml$", n)],
            key=lambda s: int(re.search(r"slideLayout(\d+)\.xml$", s).group(1)),  # type: ignore[union-attr]
        )
        layouts_info = []
        for idx, lf in enumerate(layout_files):
            lroot = ET.fromstring(zf.read(lf))
            csld = next((e for e in lroot.iter() if e.tag.endswith("}cSld")), None)
            lname = csld.attrib.get("name", f"Layout {idx}") if csld is not None else f"Layout {idx}"
            ltype = lroot.attrib.get("type", "")
            phs = []
            for sp in lroot.iter():
                if not sp.tag.endswith("}sp"):
                    continue
                ph = next((e for e in sp.iter() if e.tag.endswith("}ph")), None)
                if ph is None:
                    continue
                xfrm = next((e for e in sp.iter() if e.tag.endswith("}xfrm")), None)
                bbox = None
                if xfrm is not None:
                    off = next((e for e in xfrm if e.tag.endswith("}off")), None)
                    ext = next((e for e in xfrm if e.tag.endswith("}ext")), None)
                    if off is not None and ext is not None:
                        bbox = {
                            "x": int(off.attrib.get("x", 0)),
                            "y": int(off.attrib.get("y", 0)),
                            "cx": int(ext.attrib.get("cx", 0)),
                            "cy": int(ext.attrib.get("cy", 0)),
                        }
                phs.append({"type": ph.attrib.get("type", "body"), "idx": ph.attrib.get("idx", "0"), "bbox_emu": bbox})
            role_guess = infer_layout_role(lname, ltype, phs, idx)
            layouts_info.append({"layout_index": idx, "file": lf, "name": lname, "type": ltype, "role_guess": role_guess, "placeholders": phs})

        # Build semantic layout map + extract real content layout safe boxes
        role_map: dict[str, dict[str, Any]] = {}
        for lo in layouts_info:
            rg = lo["role_guess"]
            if rg not in role_map and rg in ("title", "section", "content", "two_column", "blank"):
                role_map[rg] = {"layout_index": lo["layout_index"], "name": lo["name"], "type": lo["type"]}
        if "title" not in role_map and layouts_info:
            role_map["title"] = {"layout_index": 0, "name": layouts_info[0]["name"], "type": layouts_info[0]["type"]}
        if "content" not in role_map and layouts_info:
            c_idx = 1 if len(layouts_info) > 1 else 0
            role_map["content"] = {"layout_index": c_idx, "name": layouts_info[c_idx]["name"], "type": layouts_info[c_idx]["type"]}

        safe_title = {"x": int(cx * 0.055), "y": int(cy * 0.048), "cx": int(cx * 0.89), "cy": int(cy * 0.115)}
        safe_body = {"x": int(cx * 0.055), "y": int(cy * 0.195), "cx": int(cx * 0.89), "cy": int(cy * 0.675)}
        safe_footer = {"x": int(cx * 0.055), "y": int(cy * 0.905), "cx": int(cx * 0.78), "cy": int(cy * 0.055)}
        safe_snum = {"x": int(cx * 0.85), "y": int(cy * 0.905), "cx": int(cx * 0.10), "cy": int(cy * 0.055)}

        content_lo = layouts_info[role_map["content"]["layout_index"]] if layouts_info else None
        if content_lo:
            for ph in content_lo["placeholders"]:
                bb = ph.get("bbox_emu")
                if not bb or bb["cx"] <= 0 or bb["cy"] <= 0:
                    continue
                pt = ph.get("type", "")
                if pt == "title":
                    safe_title = {
                        "x": max(int(cx * 0.03), min(bb["x"], int(cx * 0.20))),
                        "y": max(int(cy * 0.02), min(bb["y"], int(cy * 0.14))),
                        "cx": min(bb["cx"], int(cx * 0.94)),
                        "cy": max(int(cy * 0.09), min(bb["cy"], int(cy * 0.16))),
                    }
                elif pt in ("body", "obj"):
                    safe_body = {
                        "x": max(int(cx * 0.03), bb["x"]),
                        "y": max(safe_title["y"] + safe_title["cy"] + int(cy * 0.02), bb["y"]),
                        "cx": min(bb["cx"], int(cx * 0.94)),
                        "cy": min(bb["cy"], int(cy * 0.88) - max(safe_title["y"] + safe_title["cy"] + int(cy * 0.02), bb["y"])),
                    }

        is_dark_theme = rel_luminance(hex_to_rgb(bg_hex)) < 0.35

        # Detect non-placeholder logos/banners on slideMaster & content slideLayout so adapted slides never overlap them
        master_decorations: list[dict[str, Any]] = []
        dec_sources: list[str] = []
        master_files = sorted(n for n in names if re.match(r"^ppt/slideMasters/slideMaster\d+\.xml$", n))
        if master_files:
            dec_sources.append(master_files[0])
        if content_lo and content_lo.get("file"):
            dec_sources.append(content_lo["file"])
        for df in dec_sources:
            droot = ET.fromstring(zf.read(df))
            sp_tree = droot.find(".//{http://schemas.openxmlformats.org/presentationml/2006/main}spTree")
            if sp_tree is None:
                continue
            for ch in list(sp_tree):
                tag_l = ch.tag.split("}", 1)[-1]
                if tag_l not in ("pic", "sp"):
                    continue
                if tag_l == "sp" and next((e for e in ch.iter() if e.tag.endswith("}ph")), None) is not None:
                    continue
                xfrm = next((e for e in ch.iter() if e.tag.endswith("}xfrm")), None)
                if xfrm is None:
                    continue
                off = next((e for e in xfrm if e.tag.endswith("}off")), None)
                ext = next((e for e in xfrm if e.tag.endswith("}ext")), None)
                if off is None or ext is None:
                    continue
                dx, dy = int(off.attrib.get("x", 0)), int(off.attrib.get("y", 0))
                dcx, dcy = int(ext.attrib.get("cx", 0)), int(ext.attrib.get("cy", 0))
                if dcx <= 0 or dcy <= 0 or (dcx >= cx * 0.92 and dcy >= cy * 0.92):
                    continue
                if tag_l == "sp":
                    sp_pr = next((e for e in ch if e.tag.endswith("}spPr")), None)
                    has_fill = sp_pr is not None and any(
                        e.tag.endswith("}solidFill") or e.tag.endswith("}gradFill") for e in sp_pr
                    )
                    if not has_fill:
                        continue
                kind = "logo" if tag_l == "pic" else "banner"
                zone = "other"
                if dy <= cy * 0.20 and dcy <= cy * 0.25:
                    zone = "top_right" if (dx >= cx * 0.55 and dcx <= cx * 0.40) else ("top_left" if dx <= cx * 0.35 and dcx <= cx * 0.40 else "top")
                elif dy >= cy * 0.80 and dcy <= cy * 0.20:
                    zone = "bottom"
                elif dx <= cx * 0.22 and dcx <= cx * 0.28 and dcy >= cy * 0.40:
                    zone = "left"
                dec_entry = {
                    "source": df,
                    "kind": kind,
                    "zone": zone,
                    "bbox_emu": {"x": dx, "y": dy, "cx": dcx, "cy": dcy},
                }
                master_decorations.append(dec_entry)
                pad_emu = int(cx * 0.015)
                if zone == "top_right":
                    max_right = max(safe_title["x"] + int(cx * 0.30), dx - pad_emu)
                    if safe_title["x"] + safe_title["cx"] > max_right:
                        safe_title["cx"] = max(int(cx * 0.35), max_right - safe_title["x"])
                elif zone == "top_left":
                    min_left = min(int(cx * 0.35), dx + dcx + pad_emu)
                    if safe_title["x"] < min_left:
                        delta = min_left - safe_title["x"]
                        safe_title["x"] = min_left
                        safe_title["cx"] = max(int(cx * 0.35), safe_title["cx"] - delta)
                elif zone == "top":
                    min_top = min(int(cy * 0.22), dy + dcy + int(cy * 0.012))
                    if safe_title["y"] < min_top:
                        safe_title["y"] = min_top
                        safe_body["y"] = max(safe_body["y"], safe_title["y"] + safe_title["cy"] + int(cy * 0.02))
                elif zone == "bottom":
                    max_bot = max(int(cy * 0.75), dy - int(cy * 0.012))
                    if safe_footer["y"] + safe_footer["cy"] > max_bot:
                        safe_footer["y"] = max(int(cy * 0.78), max_bot - safe_footer["cy"])
                        safe_snum["y"] = safe_footer["y"]
                        safe_body["cy"] = max(int(cy * 0.35), safe_footer["y"] - int(cy * 0.025) - safe_body["y"])
                elif zone == "left":
                    min_x = min(int(cx * 0.32), dx + dcx + pad_emu)
                    for box in (safe_title, safe_body, safe_footer):
                        if box["x"] < min_x:
                            d_x = min_x - box["x"]
                            box["x"] = min_x
                            box["cx"] = max(int(cx * 0.40), box["cx"] - d_x)

    aspect = round(cx / max(1, cy), 4)
    return {
        "ok": True,
        "schema_version": "1.1",
        "template_path": str(tpl_path),
        "slide_size": {
            "cx_emu": cx,
            "cy_emu": cy,
            "width_in": round(cx / EMU_PER_INCH, 3),
            "height_in": round(cy / EMU_PER_INCH, 3),
            "width_mm": round(cx / EMU_PER_MM, 1),
            "height_mm": round(cy / EMU_PER_MM, 1),
            "aspect_ratio": aspect,
            "aspect_label": "16:9" if abs(aspect - 16 / 9) < 0.05 else ("4:3" if abs(aspect - 4 / 3) < 0.05 else "custom"),
        },
        "master_and_theme_hashes": master_hashes,
        "theme_colors": colors,
        "effective_bg_hex": bg_hex,
        "is_dark_theme": is_dark_theme,
        "wcag_contrast_vs_lt1": wcag_matrix,
        "theme_fonts": fonts,
        "master_decorations": master_decorations,
        "recommended_layout_map": role_map,
        "safe_content_box_emu": {
            "title": safe_title,
            "body": safe_body,
            "footer": safe_footer,
            "slide_num": safe_snum,
        },
        "aspect_migration_guidance": {
            "target_aspect": "16:9" if abs(aspect - 16 / 9) < 0.05 else ("4:3" if abs(aspect - 4 / 3) < 0.05 else "custom"),
            "lock_image_aspect_ratio": True,
            "max_allowed_distortion_pct": 2.0,
            "reflow_strategy": "Use two-column or side-by-side figure+bullets when migrating 4:3 -> 16:9; never stretch images non-uniformly.",
        },
        "layouts": layouts_info,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Extract deep OOXML template contract (masters, layouts, placeholders, theme colors/WCAG, fonts).")
    parser.add_argument("--template", required=True, help="Path to target template .pptx/.potx")
    parser.add_argument("--out", required=True, help="Output template_contract.json path")
    args = parser.parse_args()

    tpl_path = Path(args.template)
    if not tpl_path.exists():
        print(json.dumps({"ok": False, "error": f"Template not found: {tpl_path}"}), file=sys.stderr)
        return 1

    contract = inspect_template(tpl_path)
    op = Path(args.out)
    op.parent.mkdir(parents=True, exist_ok=True)
    op.write_text(json.dumps(contract, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "ok": True,
        "out": str(op),
        "aspect": contract["slide_size"]["aspect_label"],
        "layouts": len(contract["layouts"]),
        "theme_colors": len(contract["theme_colors"]),
        "major_font": contract["theme_fonts"]["major_latin"],
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
