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
            layouts_info.append({"layout_index": idx, "file": lf, "name": lname, "type": ltype, "placeholders": phs})

    aspect = round(cx / max(1, cy), 4)
    return {
        "ok": True,
        "schema_version": "1.0",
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
        "wcag_contrast_vs_lt1": wcag_matrix,
        "theme_fonts": fonts,
        "safe_content_box_emu": {
            "title": {"x": int(cx * 0.055), "y": int(cy * 0.055), "cx": int(cx * 0.89), "cy": int(cy * 0.12)},
            "body": {"x": int(cx * 0.055), "y": int(cy * 0.20), "cx": int(cx * 0.89), "cy": int(cy * 0.66)},
            "footer": {"x": int(cx * 0.055), "y": int(cy * 0.905), "cx": int(cx * 0.78), "cy": int(cy * 0.06)},
            "slide_num": {"x": int(cx * 0.85), "y": int(cy * 0.905), "cx": int(cx * 0.10), "cy": int(cy * 0.06)},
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
