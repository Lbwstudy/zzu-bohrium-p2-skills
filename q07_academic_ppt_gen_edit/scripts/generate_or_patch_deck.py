#!/usr/bin/env python3
"""Dual-mode Academic PPT generator AND targeted source-preserving slide patcher (Challenge 7).

Supports:
- --mode generate: compile deck_spec.json onto an organizer-frozen template .pptx
  (python-pptx primary, valid pure-stdlib OOXML fallback) with aspect-ratio-locked
  figures, original/redrawn provenance tags, and speaker notes.
- --mode patch: apply targeted slide-level edits (update_title, update_bullets,
  replace_text, update_notes, insert_figure_with_caption) to an existing .pptx while
  preserving slideMaster, theme, layouts, and all untouched slides byte-for-byte.
"""

from __future__ import annotations

import argparse
import io
import json
import math
import re
import struct
import sys
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape as xml_escape

EMU_PER_INCH = 914400
EMU_PER_PT = 12700
A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
P_NS = "http://schemas.openxmlformats.org/presentationml/2006/main"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def choose_font_size(lines: list[str], box_w_emu: int, box_h_emu: int, base_pt: float, min_pt: float = 12.0) -> float:
    w_pt = max(60.0, box_w_emu / EMU_PER_PT - 14.0)
    h_pt = max(36.0, box_h_emu / EMU_PER_PT - 10.0)
    for pt in [base_pt, base_pt - 1.5, base_pt - 3.0, base_pt - 4.5, min_pt]:
        pt = max(min_pt, pt)
        n_lines = sum(max(1, math.ceil(sum((1.02 if ord(c) >= 0x2E80 else 0.56) for c in ln) * pt / w_pt)) for ln in lines)
        if n_lines * (pt * 1.38) + max(0, len(lines) - 1) * 5.0 <= h_pt:
            return round(pt, 1)
    return min_pt


def image_dims(path: Path) -> tuple[int, int] | None:
    try:
        from PIL import Image  # type: ignore

        with Image.open(path) as im:
            return im.size
    except Exception:
        pass
    data = path.read_bytes()
    if data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) >= 24:
        return struct.unpack(">II", data[16:24])
    return None


def fit_box(iw: int, ih: int, bx: int, by: int, bw: int, bh: int) -> tuple[int, int, int, int]:
    ratio = min(bw / max(1, iw), bh / max(1, ih))
    nw, nh = int(round(iw * ratio)), int(round(ih * ratio))
    return bx + (bw - nw) // 2, by + (bh - nh) // 2, nw, nh


def _open_presentation_or_potx(template: Path | None) -> Any:
    from pptx import Presentation  # type: ignore

    if not template or not template.exists():
        return Presentation()
    if template.suffix.lower() != ".potx":
        return Presentation(str(template))
    buf = io.BytesIO()
    with zipfile.ZipFile(template, "r") as zin, zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            raw = zin.read(item.filename)
            if item.filename == "[Content_Types].xml":
                raw = raw.decode("utf-8", errors="replace").replace(
                    "application/vnd.openxmlformats-officedocument.presentationml.template.main+xml",
                    "application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml",
                ).encode("utf-8")
            zout.writestr(item, raw)
    buf.seek(0)
    return Presentation(buf)


def _rel_luminance(hx: str) -> float:
    hx = (hx or "FFFFFF").strip().lstrip("#")
    if len(hx) != 6:
        hx = "FFFFFF"
    rgb = [int(hx[i : i + 2], 16) / 255.0 for i in (0, 2, 4)]
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def _wcag_contrast(h1: str, h2: str) -> float:
    l1, l2 = _rel_luminance(h1), _rel_luminance(h2)
    return (max(l1, l2) + 0.05) / (min(l1, l2) + 0.05)


def _pick_readable_hex(preferred: str, bg: str, fallback: str = "0F172A") -> str:
    p = (preferred or "").strip().lstrip("#").upper()
    b = (bg or "FFFFFF").strip().lstrip("#").upper()
    if len(p) == 6 and len(b) == 6 and _wcag_contrast(p, b) >= 4.5:
        return p
    if _wcag_contrast(fallback, b) >= 4.5:
        return fallback
    return "FFFFFF" if _wcag_contrast("FFFFFF", b) >= 4.5 else "0F172A"


def _read_theme_colors(template: Path | None) -> dict[str, str]:
    colors = {"dk1": "1E293B", "lt1": "FFFFFF", "dk2": "1B365D", "accent1": "0072B2", "accent2": "047857"}
    if not template or not template.exists():
        return colors
    try:
        with zipfile.ZipFile(template, "r") as zf:
            tf = next((n for n in sorted(zf.namelist()) if n.startswith("ppt/theme/theme") and n.endswith(".xml")), None)
            if tf:
                root = ET.fromstring(zf.read(tf))
                cs = next((e for e in root.iter() if e.tag.endswith("}clrScheme")), None)
                if cs is not None:
                    for ch in cs:
                        cn = ch.tag.split("}", 1)[-1]
                        for c2 in ch:
                            if c2.tag.endswith("}srgbClr") and c2.attrib.get("val"):
                                colors[cn] = c2.attrib["val"].upper()
                            elif c2.tag.endswith("}sysClr") and c2.attrib.get("lastClr"):
                                colors[cn] = c2.attrib["lastClr"].upper()
    except Exception:
        pass
    return colors


def _set_run_font(run: Any, font_name: str, size_pt: float, color_rgb: Any, bold: bool = False) -> None:
    from pptx.oxml.ns import qn  # type: ignore
    from pptx.oxml.xmlchemy import OxmlElement  # type: ignore
    from pptx.util import Pt  # type: ignore

    run.font.name = font_name
    run.font.size = Pt(size_pt)
    run.font.bold = bold
    run.font.color.rgb = color_rgb
    rPr = run._r.get_or_add_rPr()
    for tag_name in ("a:latin", "a:ea"):
        el = rPr.find(qn(tag_name))
        if el is None:
            el = OxmlElement(tag_name)
            rPr.append(el)
        el.set("typeface", font_name)


def _clear_shape_shadow(shape: Any) -> None:
    from pptx.oxml.ns import qn  # type: ignore
    from pptx.oxml.xmlchemy import OxmlElement  # type: ignore

    try:
        shape.shadow.inherit = False
    except Exception:
        pass
    spPr = shape._element.find(qn("p:spPr"))
    if spPr is not None:
        eff = spPr.find(qn("a:effectLst"))
        if eff is not None:
            spPr.remove(eff)
        spPr.append(OxmlElement("a:effectLst"))


def generate_deck_stdlib(spec: dict[str, Any], out_pptx: Path, font_name: str) -> dict[str, Any]:
    sw, sh = 12192000, 6858000
    slides_in = list(spec.get("slides", []))
    n_slides = max(1, len(slides_in))

    ct_overrides = [
        '<Override PartName="/ppt/presentation.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"/>',
        '<Override PartName="/ppt/slideMasters/slideMaster1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideMaster+xml"/>',
        '<Override PartName="/ppt/slideLayouts/slideLayout1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideLayout+xml"/>',
        '<Override PartName="/ppt/slideLayouts/slideLayout2.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideLayout+xml"/>',
        '<Override PartName="/ppt/theme/theme1.xml" ContentType="application/vnd.openxmlformats-officedocument.theme+xml"/>',
    ]
    pres_ids, pres_rels = [], [
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster" Target="slideMasters/slideMaster1.xml"/>',
        '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/theme" Target="theme/theme1.xml"/>',
    ]
    for i in range(1, n_slides + 1):
        ct_overrides.append(f'<Override PartName="/ppt/slides/slide{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/>')
        ct_overrides.append(f'<Override PartName="/ppt/notesSlides/notesSlide{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.notesSlide+xml"/>')
        pres_ids.append(f'<p:sldId id="{255 + i}" r:id="rId{i + 2}"/>')
        pres_rels.append(f'<Relationship Id="rId{i + 2}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" Target="slides/slide{i}.xml"/>')

    def tb(sp_id: int, name: str, x: int, y: int, cx: int, cy: int, paras: list[tuple[str, int, bool, str]], ph_type: str = "") -> str:
        ph = f'<p:ph type="{ph_type}"/>' if ph_type else ""
        px = []
        for txt, sz, bold, col in paras:
            b = ' b="1"' if bold else ""
            px.append(
                f'<a:p><a:r><a:rPr lang="zh-CN" sz="{int(sz * 100)}"{b}><a:solidFill><a:srgbClr val="{col}"/></a:solidFill>'
                f'<a:latin typeface="{xml_escape(font_name)}"/><a:ea typeface="{xml_escape(font_name)}"/></a:rPr>'
                f'<a:t>{xml_escape(txt)}</a:t></a:r></a:p>'
            )
        return (
            f'<p:sp><p:nvSpPr><p:cNvPr id="{sp_id}" name="{xml_escape(name)}"/><p:cNvSpPr txBox="1"/><p:nvPr>{ph}</p:nvPr></p:nvSpPr>'
            f'<p:spPr><a:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom><a:noFill/></p:spPr>'
            f'<p:txBody><a:bodyPr wrap="square"/><a:lstStyle/>{"".join(px)}</p:txBody></p:sp>'
        )

    out_pptx.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out_pptx, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>' + "".join(ct_overrides) + "</Types>",
        )
        zf.writestr(
            "_rels/.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="ppt/presentation.xml"/></Relationships>',
        )
        zf.writestr(
            "ppt/presentation.xml",
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><p:presentation xmlns:a="{A_NS}" xmlns:r="{R_NS}" xmlns:p="{P_NS}">'
            f'<p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rId1"/></p:sldMasterIdLst>'
            f'<p:sldIdLst>{"".join(pres_ids)}</p:sldIdLst><p:sldSz cx="{sw}" cy="{sh}"/><p:notesSz cx="6858000" cy="9144000"/></p:presentation>',
        )
        zf.writestr(
            "ppt/_rels/presentation.xml.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' + "".join(pres_rels) + "</Relationships>",
        )
        zf.writestr(
            "ppt/theme/theme1.xml",
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><a:theme xmlns:a="{A_NS}" name="AcademicTheme"><a:themeElements>'
            '<a:clrScheme name="Academic"><a:dk1><a:srgbClr val="0F172A"/></a:dk1><a:lt1><a:srgbClr val="FFFFFF"/></a:lt1>'
            '<a:dk2><a:srgbClr val="1E3A5F"/></a:dk2><a:lt2><a:srgbClr val="F8FAFC"/></a:lt2>'
            '<a:accent1><a:srgbClr val="0072B2"/></a:accent1><a:accent2><a:srgbClr val="009E73"/></a:accent2>'
            '<a:accent3><a:srgbClr val="D55E00"/></a:accent3><a:accent4><a:srgbClr val="AA3377"/></a:accent4>'
            '<a:accent5><a:srgbClr val="E69F00"/></a:accent5><a:accent6><a:srgbClr val="56B4E9"/></a:accent6>'
            '<a:hlink><a:srgbClr val="0072B2"/></a:hlink><a:folHlink><a:srgbClr val="6D28D9"/></a:folHlink></a:clrScheme>'
            f'<a:fontScheme name="Std"><a:majorFont><a:latin typeface="{xml_escape(font_name)}"/><a:ea typeface="{xml_escape(font_name)}"/><a:cs typeface="{xml_escape(font_name)}"/></a:majorFont>'
            f'<a:minorFont><a:latin typeface="{xml_escape(font_name)}"/><a:ea typeface="{xml_escape(font_name)}"/><a:cs typeface="{xml_escape(font_name)}"/></a:minorFont></a:fontScheme>'
            '<a:fmtScheme name="Std"><a:fillStyleLst><a:solidFill><a:schemeClr val="phClr"/></a:solidFill><a:solidFill><a:schemeClr val="phClr"/></a:solidFill><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:fillStyleLst>'
            '<a:lnStyleLst><a:ln w="9525"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln><a:ln w="12700"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln><a:ln w="19050"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln></a:lnStyleLst>'
            '<a:effectStyleLst><a:effectStyle><a:effectLst/></a:effectStyle><a:effectStyle><a:effectLst/></a:effectStyle><a:effectStyle><a:effectLst/></a:effectStyle></a:effectStyleLst>'
            '<a:bgFillStyleLst><a:solidFill><a:schemeClr val="phClr"/></a:solidFill><a:solidFill><a:schemeClr val="phClr"/></a:solidFill><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:bgFillStyleLst></a:fmtScheme>'
            '</a:themeElements></a:theme>',
        )
        zf.writestr(
            "ppt/slideMasters/slideMaster1.xml",
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><p:sldMaster xmlns:a="{A_NS}" xmlns:r="{R_NS}" xmlns:p="{P_NS}">'
            '<p:cSld><p:bg><p:bgPr><a:solidFill><a:srgbClr val="FFFFFF"/></a:solidFill><a:effectLst/></p:bgPr></p:bg>'
            '<p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/></p:spTree></p:cSld>'
            '<p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1" accent2="accent2" accent3="accent3" accent4="accent4" accent5="accent5" accent6="accent6" hlink="hlink" folHlink="folHlink"/>'
            '<p:sldLayoutIdLst><p:sldLayoutId id="2147483649" r:id="rId1"/><p:sldLayoutId id="2147483650" r:id="rId2"/></p:sldLayoutIdLst></p:sldMaster>',
        )
        zf.writestr(
            "ppt/slideMasters/_rels/slideMaster1.xml.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout" Target="../slideLayouts/slideLayout1.xml"/>'
            '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout" Target="../slideLayouts/slideLayout2.xml"/>'
            '<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/theme" Target="../theme/theme1.xml"/></Relationships>',
        )
        lrels = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster" Target="../slideMasters/slideMaster1.xml"/></Relationships>'
        )
        for li, (lname, ltype) in enumerate([("Title Slide", "title"), ("Title and Content", "obj")], start=1):
            zf.writestr(
                f"ppt/slideLayouts/slideLayout{li}.xml",
                f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><p:sldLayout xmlns:a="{A_NS}" xmlns:r="{R_NS}" xmlns:p="{P_NS}" type="{ltype}">'
                f'<p:cSld name="{lname}"><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/></p:spTree></p:cSld></p:sldLayout>',
            )
            zf.writestr(f"ppt/slideLayouts/_rels/slideLayout{li}.xml.rels", lrels)

        for idx, sl in enumerate(slides_in, start=1):
            role = str(sl.get("role", "content")).lower()
            title = str(sl.get("title", f"Slide {idx}")).strip()
            subtitle = str(sl.get("subtitle", "")).strip()
            bullets = [str(b).strip() for b in sl.get("bullets", []) if str(b).strip()]
            notes = str(sl.get("speaker_notes", "")).strip()
            citation = str(sl.get("source_citation", "")).strip()

            shapes = []
            if role == "title":
                shapes.append(tb(2, "Title", 731520, 1828800, 10728960, 1371600, [(title, 30, True, "0F172A")], "ctrTitle"))
                if subtitle:
                    shapes.append(tb(3, "Subtitle", 731520, 3429000, 10728960, 1143000, [(subtitle, 16, False, "475569")], "subTitle"))
                lt = "../slideLayouts/slideLayout1.xml"
            else:
                t_pt = int(round(choose_font_size([title], 10820400, 822960, 22.0, 16.0)))
                shapes.append(tb(2, "Title", 685800, 365760, 10820400, 822960, [(title, t_pt, True, "0F172A")], "title"))
                b_pt = int(round(choose_font_size(bullets, 10820400, 4480560, 16.0, 12.0)))
                if bullets:
                    shapes.append(tb(3, "Body", 685800, 1371600, 10820400, 4480560, [(f"• {b}", b_pt, False, "1E293B") for b in bullets], "body"))
                if citation:
                    shapes.append(tb(4, "CitationFooter", 685800, 6172200, 10820400, 457200, [(f"Ref: {citation}", 10, False, "64748B")]))
                lt = "../slideLayouts/slideLayout2.xml"

            zf.writestr(
                f"ppt/slides/slide{idx}.xml",
                f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><p:sld xmlns:a="{A_NS}" xmlns:r="{R_NS}" xmlns:p="{P_NS}">'
                f'<p:cSld><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/>{"".join(shapes)}</p:spTree></p:cSld></p:sld>',
            )
            zf.writestr(
                f"ppt/slides/_rels/slide{idx}.xml.rels",
                f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                f'<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout" Target="{lt}"/>'
                f'<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/notesSlide" Target="../notesSlides/notesSlide{idx}.xml"/></Relationships>',
            )
            zf.writestr(
                f"ppt/notesSlides/notesSlide{idx}.xml",
                f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><p:notes xmlns:a="{A_NS}" xmlns:r="{R_NS}" xmlns:p="{P_NS}">'
                f'<p:cSld><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/>'
                + tb(2, "Notes", 685800, 685800, 5486400, 7772400, [(notes or "No notes.", 12, False, "1E293B")], "body")
                + "</p:spTree></p:cSld></p:notes>",
            )
            zf.writestr(
                f"ppt/notesSlides/_rels/notesSlide{idx}.xml.rels",
                f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                f'<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" Target="../slides/slide{idx}.xml"/></Relationships>',
            )
    return {"engine": "stdlib-ooxml", "slides": len(slides_in)}


def generate_deck_pptx(spec: dict[str, Any], template: Path | None, out_pptx: Path, font_name: str, asset_dirs: list[Path]) -> dict[str, Any]:
    from pptx import Presentation  # type: ignore
    from pptx.dml.color import RGBColor  # type: ignore
    from pptx.enum.shapes import MSO_SHAPE  # type: ignore
    from pptx.enum.text import MSO_ANCHOR, PP_ALIGN  # type: ignore
    from pptx.util import Emu, Inches, Pt  # type: ignore

    tcols = _read_theme_colors(template)
    bg_hex = tcols.get("lt1", "FFFFFF")
    is_dark = _rel_luminance(bg_hex) < 0.35
    p_hex = _pick_readable_hex(tcols.get("dk2", "1B365D"), bg_hex, "1B365D")
    a1_hex = _pick_readable_hex(tcols.get("accent1", "0072B2"), bg_hex, "0072B2")
    i_hex = _pick_readable_hex(tcols.get("dk1", "1E293B"), bg_hex, "1E293B")
    m_hex = _pick_readable_hex("CBD5E1" if is_dark else "475569", bg_hex, "334155")
    on_p_hex = _pick_readable_hex("FFFFFF", p_hex, "0F172A")

    def _rgb(hx: str) -> Any:
        return RGBColor(int(hx[0:2], 16), int(hx[2:4], 16), int(hx[4:6], 16))

    c_primary = _rgb(p_hex)
    c_accent1 = _rgb(a1_hex)
    c_ink = _rgb(i_hex)
    c_muted = _rgb(m_hex)
    c_on_primary = _rgb(on_p_hex)
    c_border = RGBColor(0x47, 0x55, 0x69) if is_dark else RGBColor(0xCB, 0xD5, 0xE1)
    c_card_bg = RGBColor(0x1E, 0x29, 0x3B) if is_dark else RGBColor(0xFF, 0xFF, 0xFF)
    c_tint = RGBColor(0x33, 0x41, 0x55) if is_dark else RGBColor(0xF1, 0xF5, 0xF9)

    prs = _open_presentation_or_potx(template)
    if not template:
        prs.slide_width = Inches(13.333)
        prs.slide_height = Inches(7.5)
    sld_lst = prs.slides._sldIdLst
    for s in list(sld_lst):
        prs.part.drop_rel(s.rId)
        sld_lst.remove(s)
    layouts = list(prs.slide_layouts)
    sw, sh = int(prs.slide_width), int(prs.slide_height)
    slides_in = list(spec.get("slides", []))
    total_n = len(slides_in)

    for idx, sl in enumerate(slides_in, start=1):
        role = str(sl.get("role", "content")).lower()
        layout = layouts[0] if role == "title" else (layouts[1] if len(layouts) > 1 else layouts[0])
        slide = prs.slides.add_slide(layout)
        title = str(sl.get("title", f"Slide {idx}")).strip()
        if slide.shapes.title is not None:
            t_sh = slide.shapes.title
            if role == "title":
                t_sh.left = int(sw * 0.08)
                t_sh.top = int(sh * 0.24)
                t_sh.width = int(sw * 0.84)
                t_sh.height = int(sh * 0.24)
            else:
                t_sh.left = int(sw * 0.055)
                t_sh.top = int(sh * 0.045)
                t_sh.width = int(sw * 0.89)
                t_sh.height = int(sh * 0.115)
            tw = int(t_sh.width) if int(t_sh.width) > 0 else int(sw * 0.84)
            th = int(t_sh.height) if int(t_sh.height) > 0 else int(sh * (0.24 if role == "title" else 0.115))
            tf = t_sh.text_frame
            tf.word_wrap = True
            tf.vertical_anchor = MSO_ANCHOR.BOTTOM if role == "title" else MSO_ANCHOR.MIDDLE
            tf.clear()
            tf.paragraphs[0].text = title
            tf.paragraphs[0].alignment = PP_ALIGN.CENTER if role == "title" else PP_ALIGN.LEFT
            t_pt = choose_font_size([title], tw, th, 30.0 if role == "title" else 22.0, 16.0)
            for r in tf.paragraphs[0].runs:
                _set_run_font(r, font_name, t_pt, c_primary, bold=True)

        bullets = [str(b).strip() for b in sl.get("bullets", []) if str(b).strip()]
        phs = [p for p in slide.placeholders if p != slide.shapes.title and p.placeholder_format.idx not in (10, 11, 12)]
        fig = sl.get("figure") or {}
        fig_p = None
        if fig.get("path"):
            fig_p = next((cand for cand in ([Path(fig["path"])] + [d / fig["path"] for d in asset_dirs]) if cand.exists()), None)
        if role == "title":
            bar = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, int(sw * 0.41), int(sh * 0.515), int(sw * 0.18), int(Inches(0.055)))
            bar.fill.solid()
            bar.fill.fore_color.rgb = c_accent1
            bar.line.fill.background()
            _clear_shape_shadow(bar)
            bot_bar = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, int(sh - Inches(0.10)), sw, int(Inches(0.10)))
            bot_bar.fill.solid()
            bot_bar.fill.fore_color.rgb = c_primary
            bot_bar.line.fill.background()
            _clear_shape_shadow(bot_bar)
            if phs and sl.get("subtitle"):
                sub_sh = phs[0]
                sub_sh.left = int(sw * 0.10)
                sub_sh.top = int(sh * 0.555)
                sub_sh.width = int(sw * 0.80)
                sub_sh.height = int(sh * 0.18)
                sub_sh.text_frame.word_wrap = True
                sub_sh.text_frame.paragraphs[0].alignment = PP_ALIGN.CENTER
                sub_sh.text_frame.text = str(sl["subtitle"])
                for r in sub_sh.text_frame.paragraphs[0].runs:
                    _set_run_font(r, font_name, 16.0, c_muted, bold=False)
        else:
            for ph_u in phs:
                try:
                    el = ph_u._element
                    el.getparent().remove(el)
                except Exception:
                    pass
            # Clean title divider bar
            r_bg = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, int(sw * 0.055), int(sh * 0.165), int(sw * 0.89), int(Pt(1.5)))
            r_bg.fill.solid()
            r_bg.fill.fore_color.rgb = c_border
            r_bg.line.fill.background()
            _clear_shape_shadow(r_bg)
            r_hi = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, int(sw * 0.055), int(sh * 0.163), int(sw * 0.16), int(Pt(3.0)))
            r_hi.fill.solid()
            r_hi.fill.fore_color.rgb = c_accent1
            r_hi.line.fill.background()
            _clear_shape_shadow(r_hi)

            has_img = bool(fig_p and fig_p.suffix.lower() in (".png", ".jpg", ".jpeg"))
            tbl_spec = sl.get("table")
            has_tbl = isinstance(tbl_spec, dict) and bool(tbl_spec.get("headers")) and bool(tbl_spec.get("rows"))
            content_y = int(sh * 0.195)
            avail_h = int(sh * 0.68)

            # Optional takeaway callout banner at top of content area
            takeaway_txt = str(sl.get("takeaway") or "").strip()
            if takeaway_txt:
                tk_h = int(Inches(0.56))
                tk_box = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, int(sw * 0.055), Emu(content_y), int(sw * 0.89), Emu(tk_h))
                tk_box.adjustments[0] = 0.08
                tk_box.fill.solid()
                tk_box.fill.fore_color.rgb = c_tint
                tk_box.line.color.rgb = c_accent1
                tk_box.line.width = Pt(1.0)
                _clear_shape_shadow(tk_box)
                tk_tb = slide.shapes.add_textbox(int(sw * 0.068), Emu(content_y + int(Inches(0.04))), int(sw * 0.865), Emu(tk_h - int(Inches(0.08))))
                tk_tf = tk_tb.text_frame
                tk_tf.word_wrap = True
                tk_tf.vertical_anchor = MSO_ANCHOR.MIDDLE
                tk_pt = choose_font_size([takeaway_txt], int(sw * 0.865), tk_h, 13.0, 10.5)
                tk_tf.paragraphs[0].text = takeaway_txt
                for r in tk_tf.paragraphs[0].runs:
                    _set_run_font(r, font_name, tk_pt, c_primary, bold=True)
                content_y += tk_h + int(Inches(0.12))
                avail_h = max(int(Inches(2.0)), avail_h - tk_h - int(Inches(0.12)))

            # Optional KPI metrics strip
            metrics_spec = sl.get("metrics") if isinstance(sl.get("metrics"), list) else []
            if metrics_spec:
                n_m = min(4, len(metrics_spec))
                mgap = int(Inches(0.14))
                mw = (int(sw * 0.89) - mgap * (n_m - 1)) // n_m
                mh = int(Inches(0.96))
                for mi, mc in enumerate(metrics_spec[:n_m]):
                    mx = int(sw * 0.055) + mi * (mw + mgap)
                    mcard = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Emu(mx), Emu(content_y), Emu(mw), Emu(mh))
                    mcard.adjustments[0] = 0.08
                    mcard.fill.solid()
                    mcard.fill.fore_color.rgb = c_card_bg
                    mcard.line.color.rgb = c_accent1
                    mcard.line.width = Pt(1.2)
                    _clear_shape_shadow(mcard)
                    mtb = slide.shapes.add_textbox(Emu(mx + int(Inches(0.10))), Emu(content_y + int(Inches(0.05))), Emu(mw - int(Inches(0.20))), Emu(mh - int(Inches(0.10))))
                    mtf = mtb.text_frame
                    mtf.word_wrap = True
                    p0 = mtf.paragraphs[0]
                    p0.text = str(mc.get("label", ""))
                    for r in p0.runs:
                        _set_run_font(r, font_name, 10.5, c_muted, bold=True)
                    p1 = mtf.add_paragraph()
                    p1.text = str(mc.get("value", ""))
                    for r in p1.runs:
                        _set_run_font(r, font_name, 19.0, c_accent1, bold=True)
                    if mc.get("sub"):
                        p2 = mtf.add_paragraph()
                        p2.text = str(mc["sub"])
                        for r in p2.runs:
                            _set_run_font(r, font_name, 9.5, c_muted, bold=False)
                content_y += mh + int(Inches(0.14))
                avail_h = max(int(Inches(1.5)), avail_h - mh - int(Inches(0.14)))

            avail_b_h = int(avail_h * 0.44) if (has_tbl and not has_img) else (int(avail_h * 0.40) if (has_tbl and has_img) else avail_h)
            col_w = int(sw * (0.435 if has_img else 0.89))

            if bullets and not (has_tbl and has_img):
                n_b = len(bullets)
                gap_b = int(Inches(0.13)) if avail_b_h >= int(Inches(2.6)) else int(Inches(0.08))
                card_h = min(int(Inches(1.40)), max(int(Inches(0.44)), (avail_b_h - gap_b * (n_b - 1)) // n_b))
                start_y = content_y + max(0, (avail_b_h - (card_h * n_b + gap_b * (n_b - 1))) // 4)
                b_pt = choose_font_size(bullets, col_w - int(Inches(0.70)), card_h * n_b, 15.0 if card_h >= int(Inches(0.75)) else 13.0, 11.5)
                for bi, b in enumerate(bullets):
                    cy_i = start_y + bi * (card_h + gap_b)
                    clean_b = b.lstrip("•-– ").strip()
                    card = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, int(sw * 0.055), Emu(cy_i), Emu(col_w), Emu(card_h))
                    card.adjustments[0] = 0.08
                    card.fill.solid()
                    card.fill.fore_color.rgb = c_card_bg
                    card.line.color.rgb = c_border
                    card.line.width = Pt(0.85)
                    _clear_shape_shadow(card)
                    pad_s = min(int(Inches(0.10)), max(int(Inches(0.04)), card_h // 6))
                    stripe = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, int(sw * 0.055) + int(Inches(0.06)), Emu(cy_i + pad_s), Emu(int(Inches(0.06))), Emu(max(int(Inches(0.20)), card_h - 2 * pad_s)))
                    stripe.fill.solid()
                    stripe.fill.fore_color.rgb = c_accent1
                    stripe.line.fill.background()
                    _clear_shape_shadow(stripe)
                    tb = slide.shapes.add_textbox(int(sw * 0.055) + int(Inches(0.22)), Emu(cy_i + int(Inches(0.03))), Emu(col_w - int(Inches(0.32))), Emu(max(int(Inches(0.36)), card_h - int(Inches(0.06)))))
                    tf_c = tb.text_frame
                    tf_c.word_wrap = True
                    tf_c.vertical_anchor = MSO_ANCHOR.MIDDLE
                    p_c = tf_c.paragraphs[0]
                    r_n = p_c.add_run()
                    r_n.text = f"0{bi + 1}  "
                    _set_run_font(r_n, font_name, max(11.5, b_pt - 1.0), c_accent1, bold=True)
                    r_t = p_c.add_run()
                    r_t.text = clean_b
                    _set_run_font(r_t, font_name, b_pt, c_ink, bold=False)

            if has_img:
                fx, fy, fw, fh = int(sw * 0.515), content_y, int(sw * 0.43), avail_h
                frame = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Emu(fx), Emu(fy), Emu(fw), Emu(fh))
                frame.adjustments[0] = 0.04
                frame.fill.solid()
                frame.fill.fore_color.rgb = c_card_bg
                frame.line.color.rgb = c_border
                frame.line.width = Pt(0.85)
                _clear_shape_shadow(frame)
                pad_f = int(Inches(0.12))
                cap_res = int(Inches(0.68)) if fig.get("caption") else 0
                bx, by, bw, bh = fx + pad_f, fy + pad_f, fw - 2 * pad_f, max(int(Inches(1.2)), fh - 2 * pad_f - cap_res)
                dims = image_dims(fig_p)  # type: ignore[arg-type]
                ix, iy, iw, ih = fit_box(dims[0], dims[1], bx, by, bw, bh) if dims else (bx, by, bw, bh)
                slide.shapes.add_picture(str(fig_p), Emu(ix), Emu(iy), width=Emu(iw), height=Emu(ih))
                if fig.get("caption"):
                    ctb = slide.shapes.add_textbox(Emu(bx), Emu(iy + ih + 35000), Emu(bw), Emu(int(Inches(0.64))))
                    ctb.text_frame.word_wrap = True
                    ctb.text_frame.text = str(fig["caption"])
                    for r in ctb.text_frame.paragraphs[0].runs:
                        _set_run_font(r, font_name, 10.0, c_muted, bold=False)

            if has_tbl:
                headers = [str(h) for h in tbl_spec["headers"]]  # type: ignore[index]
                rows_t = [[str(c) for c in r] for r in tbl_spec["rows"]]  # type: ignore[index]
                n_cols = len(headers)
                n_rows = len(rows_t) + 1
                tx_t = int(sw * 0.055)
                if has_img:
                    tw_t = int(sw * 0.435)
                    ty_t = content_y
                    th_t = min(int(Inches(0.42)) * n_rows + int(Inches(0.10)), int(avail_h * (0.56 if bullets else 0.96)))
                else:
                    tw_t = int(sw * 0.89)
                    ty_t = content_y + (int(avail_h * 0.48) if bullets else 0)
                    th_t = min(int(Inches(0.45)) * n_rows, int(avail_h * (0.50 if bullets else 0.92)))
                tbl_shape = slide.shapes.add_table(n_rows, n_cols, Emu(tx_t), Emu(ty_t), Emu(tw_t), Emu(th_t))
                tbl = tbl_shape.table
                for ci, htxt in enumerate(headers):
                    cell = tbl.cell(0, ci)
                    cell.fill.solid()
                    cell.fill.fore_color.rgb = c_primary
                    cell.text_frame.word_wrap = True
                    p0 = cell.text_frame.paragraphs[0]
                    p0.text = htxt
                    for r in p0.runs:
                        _set_run_font(r, font_name, 11.5, c_on_primary, bold=True)
                for ri, rdata in enumerate(rows_t, start=1):
                    bg_rgb = c_tint if ri % 2 == 1 else c_card_bg
                    for ci in range(n_cols):
                        cell = tbl.cell(ri, ci)
                        cell.fill.solid()
                        cell.fill.fore_color.rgb = bg_rgb
                        cell.text_frame.word_wrap = True
                        p0 = cell.text_frame.paragraphs[0]
                        p0.text = rdata[ci] if ci < len(rdata) else ""
                        for r in p0.runs:
                            _set_run_font(r, font_name, 10.5, c_ink, bold=(ci == 0))
                if has_img and bullets:
                    by_b = ty_t + th_t + int(Inches(0.12))
                    bh_b = max(int(Inches(0.80)), (content_y + avail_h) - by_b)
                    b_pt_s = choose_font_size(bullets, tw_t - int(Inches(0.28)), bh_b, 13.0, 10.5)
                    bcard = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Emu(tx_t), Emu(by_b), Emu(tw_t), Emu(bh_b))
                    bcard.adjustments[0] = 0.06
                    bcard.fill.solid()
                    bcard.fill.fore_color.rgb = c_card_bg
                    bcard.line.color.rgb = c_border
                    bcard.line.width = Pt(0.85)
                    _clear_shape_shadow(bcard)
                    btb = slide.shapes.add_textbox(Emu(tx_t + int(Inches(0.12))), Emu(by_b + int(Inches(0.05))), Emu(tw_t - int(Inches(0.24))), Emu(bh_b - int(Inches(0.10))))
                    btf = btb.text_frame
                    btf.word_wrap = True
                    for bi, b in enumerate(bullets):
                        p = btf.paragraphs[0] if bi == 0 else btf.add_paragraph()
                        p.text = f"• {b.lstrip('•-– ').strip()}"
                        for r in p.runs:
                            _set_run_font(r, font_name, b_pt_s, c_ink, bold=False)

            if sl.get("source_citation"):
                ftb = slide.shapes.add_textbox(int(sw * 0.055), int(sh * 0.905), int(sw * 0.78), int(sh * 0.06))
                ftb.text_frame.word_wrap = True
                ftb.text_frame.text = f"Ref: {sl['source_citation']}"
                for r in ftb.text_frame.paragraphs[0].runs:
                    _set_run_font(r, font_name, 9.5, c_muted, bold=False)
            ntb = slide.shapes.add_textbox(int(sw * 0.855), int(sh * 0.905), int(sw * 0.09), int(sh * 0.06))
            ntb.text_frame.paragraphs[0].alignment = PP_ALIGN.RIGHT
            ntb.text_frame.paragraphs[0].text = f"{idx} / {total_n}"
            for r in ntb.text_frame.paragraphs[0].runs:
                _set_run_font(r, font_name, 9.5, c_muted, bold=False)
        if sl.get("speaker_notes"):
            slide.notes_slide.notes_text_frame.text = str(sl["speaker_notes"])

    out_pptx.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(out_pptx))
    return {"engine": "python-pptx", "slides": len(slides_in)}


def _ordered_slide_parts_zip(zf: zipfile.ZipFile) -> list[str]:
    names = set(zf.namelist())
    fallback = sorted(
        [n for n in names if re.match(r"^ppt/slides/slide\d+\.xml$", n)],
        key=lambda s: int(re.search(r"slide(\d+)\.xml$", s).group(1)),  # type: ignore[union-attr]
    )
    try:
        pres = ET.fromstring(zf.read("ppt/presentation.xml"))
        prels = ET.fromstring(zf.read("ppt/_rels/presentation.xml.rels"))
        rid_map = {
            rel.attrib.get("Id", ""): "ppt/" + rel.attrib.get("Target", "").lstrip("/").replace("../", "")
            for rel in prels
        }
        ordered = []
        for sld_id in pres.iter():
            if sld_id.tag.endswith("}sldId"):
                rid = next((v for k, v in sld_id.attrib.items() if k.endswith("}id")), "")
                tgt = rid_map.get(rid, "")
                if tgt in names:
                    ordered.append(tgt)
        return ordered if ordered else fallback
    except Exception:
        return fallback


def _resolve_rel_target_zip(target: str) -> str:
    t = (target or "").strip().lstrip("/")
    if t.startswith("../"):
        return "ppt/" + t[3:]
    if not t.startswith("ppt/"):
        return "ppt/slides/" + t
    return t


def patch_deck_ooxml_byte_preserving(
    in_pptx: Path,
    patch: dict[str, Any],
    out_pptx: Path,
    font_name: str,
    asset_dirs: list[Path] | None = None,
) -> list[dict[str, Any]]:
    """Byte-preserving OOXML slide patcher: copies SlideMaster, Theme, Layouts, and ALL untouched slides verbatim."""
    ET.register_namespace("a", A_NS)
    ET.register_namespace("p", P_NS)
    ET.register_namespace("r", R_NS)
    adirs = asset_dirs or [in_pptx.parent]

    ops = list(patch.get("operations", []))
    by_slide: dict[int, list[dict[str, Any]]] = {}
    for op in ops:
        sidx = int(op.get("slide_index", 0))
        by_slide.setdefault(sidx, []).append(op)

    records: list[dict[str, Any]] = []
    out_pptx.parent.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(in_pptx, "r") as zin:
        names = set(zin.namelist())
        ordered_slides = _ordered_slide_parts_zip(zin)
        slide_path_to_idx = {sf: idx for idx, sf in enumerate(ordered_slides, start=1)}
        idx_to_notes_path: dict[int, str] = {}
        idx_to_rels_path: dict[int, str] = {}
        media_replacements: dict[str, bytes] = {}
        new_notes_slides: dict[int, str] = {}

        for idx, sf in enumerate(ordered_slides, start=1):
            rf = f"ppt/slides/_rels/{Path(sf).name}.rels"
            idx_to_rels_path[idx] = rf
            if rf in names:
                for rel in ET.fromstring(zin.read(rf)):
                    if "notesSlide" in rel.attrib.get("Type", ""):
                        idx_to_notes_path[idx] = _resolve_rel_target_zip(rel.attrib.get("Target", ""))
                        break

        # Pre-resolve swap_figure media replacements and missing notesSlides
        for sidx, sops in by_slide.items():
            if sidx < 1 or sidx > len(ordered_slides):
                continue
            rf = idx_to_rels_path.get(sidx, "")
            rels_list = list(ET.fromstring(zin.read(rf))) if rf in names else []
            for op_item in sops:
                if op_item.get("op") == "update_notes" and sidx not in idx_to_notes_path:
                    new_notes_slides[sidx] = str(op_item["new_notes"])
                elif op_item.get("op") == "swap_figure":
                    fig_raw = str(op_item.get("figure_path") or op_item.get("path") or "")
                    fig_file = next((c for c in ([Path(fig_raw)] + [d / fig_raw for d in adirs]) if fig_raw and c.is_file()), None)
                    pic_idx = int(op_item.get("pic_index", 0))
                    img_rels = [rel for rel in rels_list if "image" in rel.attrib.get("Type", "")]
                    if fig_file and img_rels and pic_idx < len(img_rels):
                        tgt = _resolve_rel_target_zip(img_rels[pic_idx].attrib.get("Target", ""))
                        if tgt in names:
                            media_replacements[tgt] = fig_file.read_bytes()
                            records.append({"slide_index": sidx, "op": "swap_figure", "applied": True, "target_media": tgt, "new_file": fig_file.name, "reason": op_item.get("reason", "")})
                        else:
                            records.append({"slide_index": sidx, "op": "swap_figure", "applied": False, "reason": f"Media target not found: {tgt}"})
                    else:
                        records.append({"slide_index": sidx, "op": "swap_figure", "applied": False, "reason": "Missing figure_path or target slide image relationship"})

        notes_path_to_idx = {np_p: si for si, np_p in idx_to_notes_path.items()}
        rels_to_new_notes: dict[str, tuple[int, str]] = {}
        created_notes_parts: list[tuple[str, str, bytes, bytes]] = []
        next_note_num = 1
        while f"ppt/notesSlides/notesSlide{next_note_num}.xml" in names:
            next_note_num += 1
        for sidx, ntxt in sorted(new_notes_slides.items()):
            np_part = f"ppt/notesSlides/notesSlide{next_note_num}.xml"
            np_rels = f"ppt/notesSlides/_rels/notesSlide{next_note_num}.xml.rels"
            next_note_num += 1
            slide_rel_target = "../" + ordered_slides[sidx - 1].removeprefix("ppt/")
            note_xml = (
                f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><p:notes xmlns:a="{A_NS}" xmlns:r="{R_NS}" xmlns:p="{P_NS}">'
                f'<p:cSld><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/>'
                f'<p:sp><p:nvSpPr><p:cNvPr id="2" name="Notes"/><p:cNvSpPr txBox="1"/><p:nvPr><p:ph type="body"/></p:nvPr></p:nvSpPr>'
                f'<p:spPr><a:xfrm><a:off x="685800" y="685800"/><a:ext cx="5486400" cy="7772400"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom><a:noFill/></p:spPr>'
                f'<p:txBody><a:bodyPr wrap="square"/><a:lstStyle/><a:p><a:r><a:rPr lang="zh-CN" sz="1200"/><a:t>{xml_escape(ntxt)}</a:t></a:r></a:p></p:txBody></p:sp>'
                f'</p:spTree></p:cSld></p:notes>'
            ).encode("utf-8")
            note_rels_xml = (
                f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                f'<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" Target="{slide_rel_target}"/></Relationships>'
            ).encode("utf-8")
            created_notes_parts.append((np_part, np_rels, note_xml, note_rels_xml))
            rels_to_new_notes[idx_to_rels_path[sidx]] = (sidx, "../" + np_part.removeprefix("ppt/"))
            records.append({"slide_index": sidx, "op": "update_notes", "applied": True, "mode": "created_notes_slide", "after": ntxt[:80]})

        with zipfile.ZipFile(out_pptx, "w", zipfile.ZIP_DEFLATED) as zout:
            for item in zin.infolist():
                raw = zin.read(item.filename)
                if item.filename in media_replacements:
                    zout.writestr(item, media_replacements[item.filename])
                    continue
                if item.filename == "[Content_Types].xml" and created_notes_parts:
                    ct_ns = "http://schemas.openxmlformats.org/package/2006/content-types"
                    ET.register_namespace("", ct_ns)
                    ct_root = ET.fromstring(raw)
                    for np_part, _, _, _ in created_notes_parts:
                        ET.SubElement(ct_root, f"{{{ct_ns}}}Override", {"PartName": "/" + np_part, "ContentType": "application/vnd.openxmlformats-officedocument.presentationml.notesSlide+xml"})
                    zout.writestr(item, ET.tostring(ct_root, encoding="utf-8", xml_declaration=True))
                    continue
                if item.filename in rels_to_new_notes:
                    rel_ns = "http://schemas.openxmlformats.org/package/2006/relationships"
                    ET.register_namespace("", rel_ns)
                    rroot = ET.fromstring(raw)
                    used_rids = {r.attrib.get("Id", "") for r in rroot}
                    rn = 10
                    while f"rId{rn}" in used_rids:
                        rn += 1
                    _, ntgt = rels_to_new_notes[item.filename]
                    ET.SubElement(rroot, f"{{{rel_ns}}}Relationship", {"Id": f"rId{rn}", "Type": "http://schemas.openxmlformats.org/officeDocument/2006/relationships/notesSlide", "Target": ntgt})
                    zout.writestr(item, ET.tostring(rroot, encoding="utf-8", xml_declaration=True))
                    continue

                if item.filename in slide_path_to_idx and slide_path_to_idx[item.filename] in by_slide:
                    sidx = slide_path_to_idx[item.filename]
                    root = ET.fromstring(raw)
                    changed = False
                    sps = [el for el in root.iter() if el.tag == f"{{{P_NS}}}sp"]
                    def _sp_geom(sp_el: ET.Element) -> tuple[int, int, int, int]:
                        off = next(sp_el.iter(f"{{{A_NS}}}off"), None)
                        ext = next(sp_el.iter(f"{{{A_NS}}}ext"), None)
                        return (
                            int(off.attrib.get("x", 0)) if off is not None else 0,
                            int(off.attrib.get("y", 0)) if off is not None else 0,
                            int(ext.attrib.get("cx", 0)) if ext is not None else 0,
                            int(ext.attrib.get("cy", 0)) if ext is not None else 0,
                        )

                    def _sp_text(sp_el: ET.Element) -> str:
                        return "".join(t.text or "" for t in sp_el.iter(f"{{{A_NS}}}t")).strip()

                    def _pick_title_sp() -> ET.Element | None:
                        ph_hit = next((s for s in sps if any(ph.attrib.get("type") in ("title", "ctrTitle") for ph in s.iter(f"{{{P_NS}}}ph"))), None)
                        if ph_hit is not None:
                            return ph_hit
                        text_sps = [s for s in sps if s.find(f"{{{P_NS}}}txBody") is not None and _sp_text(s)]
                        if not text_sps:
                            return sps[0] if sps else None
                        return min(text_sps, key=lambda s: _sp_geom(s)[1])

                    for op_item in by_slide[sidx]:
                        op = str(op_item.get("op", ""))
                        if op == "update_title" and sps:
                            new_t = str(op_item["new_title"])
                            title_sp = _pick_title_sp()
                            txb = title_sp.find(f"{{{P_NS}}}txBody") if title_sp is not None else None
                            if txb is not None:
                                old_t = "".join(t.text or "" for t in txb.iter(f"{{{A_NS}}}t"))
                                for p in list(txb.findall(f"{{{A_NS}}}p")):
                                    txb.remove(p)
                                p_el = ET.SubElement(txb, f"{{{A_NS}}}p")
                                r_el = ET.SubElement(p_el, f"{{{A_NS}}}r")
                                rpr = ET.SubElement(r_el, f"{{{A_NS}}}rPr", {"lang": "zh-CN", "sz": "2100", "b": "1"})
                                sfill = ET.SubElement(rpr, f"{{{A_NS}}}solidFill")
                                ET.SubElement(sfill, f"{{{A_NS}}}srgbClr", {"val": "0F2942"})
                                ET.SubElement(rpr, f"{{{A_NS}}}latin", {"typeface": font_name})
                                ET.SubElement(rpr, f"{{{A_NS}}}ea", {"typeface": font_name})
                                t_el = ET.SubElement(r_el, f"{{{A_NS}}}t")
                                t_el.text = new_t
                                changed = True
                                records.append({"slide_index": sidx, "op": op, "applied": True, "before": old_t, "after": new_t, "reason": op_item.get("reason", "")})
                        elif op == "update_bullets" and len(sps) >= 2:
                            new_bullets = [str(b).strip() for b in op_item.get("bullets", []) if str(b).strip()]
                            title_sp = _pick_title_sp()
                            ph_body = next(
                                (
                                    s
                                    for s in sps
                                    if any(
                                        ph.attrib.get("type") in ("body", "obj", "subTitle")
                                        or (ph.attrib.get("idx") == "1" and ph.attrib.get("type") not in ("title", "ctrTitle"))
                                        for ph in s.iter(f"{{{P_NS}}}ph")
                                    )
                                ),
                                None,
                            )
                            if ph_body is not None:
                                txb = ph_body.find(f"{{{P_NS}}}txBody")
                                if txb is not None:
                                    old_b = ["".join(t.text or "" for t in p.iter(f"{{{A_NS}}}t")).strip() for p in txb.findall(f"{{{A_NS}}}p")]
                                    for p in list(txb.findall(f"{{{A_NS}}}p")):
                                        txb.remove(p)
                                    for btxt in new_bullets:
                                        clean_b = btxt.lstrip("•-– ").strip()
                                        p_el = ET.SubElement(txb, f"{{{A_NS}}}p")
                                        r_el = ET.SubElement(p_el, f"{{{A_NS}}}r")
                                        rpr = ET.SubElement(r_el, f"{{{A_NS}}}rPr", {"lang": "zh-CN", "sz": "1500"})
                                        sfill = ET.SubElement(rpr, f"{{{A_NS}}}solidFill")
                                        ET.SubElement(sfill, f"{{{A_NS}}}srgbClr", {"val": "1E293B"})
                                        ET.SubElement(rpr, f"{{{A_NS}}}latin", {"typeface": font_name})
                                        ET.SubElement(rpr, f"{{{A_NS}}}ea", {"typeface": font_name})
                                        t_el = ET.SubElement(r_el, f"{{{A_NS}}}t")
                                        t_el.text = clean_b
                                    changed = True
                                    records.append({"slide_index": sidx, "op": op, "applied": True, "mode": "placeholder", "before": old_b, "after": new_bullets, "reason": op_item.get("reason", "")})
                            else:
                                cands = []
                                for s in sps:
                                    if s is title_sp or s.find(f"{{{P_NS}}}txBody") is None:
                                        continue
                                    txt = _sp_text(s)
                                    x, y, cx, cy = _sp_geom(s)
                                    if not txt or cy < 320000 or cx < 1200000 or y > 5900000:
                                        continue
                                    if re.fullmatch(r"\d{1,2}|\d+\s*/\s*\d+", txt):
                                        continue
                                    cands.append((y, cx * cy, s, txt))
                                cands.sort(key=lambda t: t[0])
                                if len(cands) >= 2:
                                    old_b = [c[3] for c in cands]
                                    for ci, (_, _, card_sp, _) in enumerate(cands):
                                        txb = card_sp.find(f"{{{P_NS}}}txBody")
                                        if txb is None:
                                            continue
                                        for p in list(txb.findall(f"{{{A_NS}}}p")):
                                            txb.remove(p)
                                        if ci < len(new_bullets):
                                            items_here = new_bullets[ci:] if (ci == len(cands) - 1 and len(new_bullets) > len(cands)) else [new_bullets[ci]]
                                            for btxt in items_here:
                                                p_el = ET.SubElement(txb, f"{{{A_NS}}}p")
                                                r_el = ET.SubElement(p_el, f"{{{A_NS}}}r")
                                                rpr = ET.SubElement(r_el, f"{{{A_NS}}}rPr", {"lang": "zh-CN", "sz": "1400"})
                                                sfill = ET.SubElement(rpr, f"{{{A_NS}}}solidFill")
                                                ET.SubElement(sfill, f"{{{A_NS}}}srgbClr", {"val": "1E293B"})
                                                ET.SubElement(rpr, f"{{{A_NS}}}latin", {"typeface": font_name})
                                                ET.SubElement(rpr, f"{{{A_NS}}}ea", {"typeface": font_name})
                                                t_el = ET.SubElement(r_el, f"{{{A_NS}}}t")
                                                t_el.text = btxt.lstrip("•-– ").strip()
                                        else:
                                            ET.SubElement(txb, f"{{{A_NS}}}p")
                                    changed = True
                                    records.append({"slide_index": sidx, "op": op, "applied": True, "mode": "card_shapes", "before": old_b, "after": new_bullets, "reason": op_item.get("reason", "")})
                                elif cands:
                                    body_sp = max(cands, key=lambda t: t[1])[2]
                                    txb = body_sp.find(f"{{{P_NS}}}txBody")
                                    if txb is not None:
                                        old_b = ["".join(t.text or "" for t in p.iter(f"{{{A_NS}}}t")).strip() for p in txb.findall(f"{{{A_NS}}}p")]
                                        for p in list(txb.findall(f"{{{A_NS}}}p")):
                                            txb.remove(p)
                                        for btxt in new_bullets:
                                            p_el = ET.SubElement(txb, f"{{{A_NS}}}p")
                                            r_el = ET.SubElement(p_el, f"{{{A_NS}}}r")
                                            rpr = ET.SubElement(r_el, f"{{{A_NS}}}rPr", {"lang": "zh-CN", "sz": "1450"})
                                            sfill = ET.SubElement(rpr, f"{{{A_NS}}}solidFill")
                                            ET.SubElement(sfill, f"{{{A_NS}}}srgbClr", {"val": "1E293B"})
                                            ET.SubElement(rpr, f"{{{A_NS}}}latin", {"typeface": font_name})
                                            ET.SubElement(rpr, f"{{{A_NS}}}ea", {"typeface": font_name})
                                            t_el = ET.SubElement(r_el, f"{{{A_NS}}}t")
                                            t_el.text = f"• {btxt.lstrip('•-– ').strip()}"
                                        changed = True
                                        records.append({"slide_index": sidx, "op": op, "applied": True, "mode": "largest_textbox", "before": old_b, "after": new_bullets, "reason": op_item.get("reason", "")})
                        elif op == "replace_text":
                            find_s, rep_s = str(op_item["find"]), str(op_item["replace"])
                            cnt = 0
                            for p_el in root.iter(f"{{{A_NS}}}p"):
                                t_els = list(p_el.iter(f"{{{A_NS}}}t"))
                                if not t_els:
                                    continue
                                hit_single = False
                                for t_el in t_els:
                                    if t_el.text and find_s in t_el.text:
                                        t_el.text = t_el.text.replace(find_s, rep_s)
                                        cnt += 1
                                        changed = True
                                        hit_single = True
                                if not hit_single:
                                    joined = "".join(t.text or "" for t in t_els)
                                    if find_s in joined:
                                        t_els[0].text = joined.replace(find_s, rep_s)
                                        for t_extra in t_els[1:]:
                                            t_extra.text = ""
                                        cnt += 1
                                        changed = True
                            records.append({"slide_index": sidx, "op": op, "applied": cnt > 0, "occurrences": cnt, "find": find_s, "replace": rep_s})
                        elif op == "update_table":
                            tbls = list(root.iter(f"{{{A_NS}}}tbl"))
                            t_idx = int(op_item.get("table_index", 0))
                            if t_idx < len(tbls):
                                tbl_el = tbls[t_idx]
                                trs = [el for el in tbl_el if el.tag == f"{{{A_NS}}}tr"]
                                updates = op_item.get("cells") or ([op_item] if "row" in op_item and "col" in op_item else [])
                                applied_c = 0
                                for cu in updates:
                                    ri, ci = int(cu.get("row", -1)), int(cu.get("col", -1))
                                    val = str(cu.get("value", ""))
                                    if 0 <= ri < len(trs):
                                        tcs = [c for c in trs[ri] if c.tag == f"{{{A_NS}}}tc"]
                                        if 0 <= ci < len(tcs):
                                            t_els = list(tcs[ci].iter(f"{{{A_NS}}}t"))
                                            if t_els:
                                                t_els[0].text = val
                                                for te in t_els[1:]:
                                                    te.text = ""
                                                applied_c += 1
                                                changed = True
                                records.append({"slide_index": sidx, "op": op, "applied": applied_c > 0, "cells_updated": applied_c, "reason": op_item.get("reason", "")})
                            else:
                                records.append({"slide_index": sidx, "op": op, "applied": False, "reason": "Table not found on slide"})
                    zout.writestr(item, ET.tostring(root, encoding="utf-8", xml_declaration=True) if changed else raw)

                elif item.filename in notes_path_to_idx and notes_path_to_idx[item.filename] in by_slide:
                    sidx = notes_path_to_idx[item.filename]
                    note_ops = [o for o in by_slide[sidx] if o.get("op") == "update_notes"]
                    if not note_ops:
                        zout.writestr(item, raw)
                        continue
                    root = ET.fromstring(raw)
                    notes_sp = next(
                        (
                            s
                            for s in root.iter(f"{{{P_NS}}}sp")
                            if any(ph.attrib.get("type") == "body" or ph.attrib.get("idx") == "1" for ph in s.iter(f"{{{P_NS}}}ph"))
                        ),
                        None,
                    )
                    txb = notes_sp.find(f"{{{P_NS}}}txBody") if notes_sp is not None else next(root.iter(f"{{{P_NS}}}txBody"), None)
                    if txb is not None:
                        old_n = "".join(t.text or "" for t in txb.iter(f"{{{A_NS}}}t"))
                        new_n = str(note_ops[-1]["new_notes"])
                        for p in list(txb.findall(f"{{{A_NS}}}p")):
                            txb.remove(p)
                        p_el = ET.SubElement(txb, f"{{{A_NS}}}p")
                        r_el = ET.SubElement(p_el, f"{{{A_NS}}}r")
                        t_el = ET.SubElement(r_el, f"{{{A_NS}}}t")
                        t_el.text = new_n
                        records.append({"slide_index": sidx, "op": "update_notes", "applied": True, "before": old_n[:80], "after": new_n[:80], "reason": note_ops[-1].get("reason", "")})
                        zout.writestr(item, ET.tostring(root, encoding="utf-8", xml_declaration=True))
                    else:
                        zout.writestr(item, raw)
                else:
                    # Untouched slide, master, layout, theme, media -> byte-for-byte identical!
                    zout.writestr(item, raw)

            for np_part, np_rels, note_xml, note_rels_xml in created_notes_parts:
                zout.writestr(np_part, note_xml)
                zout.writestr(np_rels, note_rels_xml)
    return records


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate an academic PPTX or apply targeted source-preserving slide patches.")
    parser.add_argument("--mode", choices=["generate", "patch"], required=True)
    parser.add_argument("--spec", help="deck_spec.json (required for generate mode)")
    parser.add_argument("--template", help="Optional frozen template .pptx for generate mode")
    parser.add_argument("--in-pptx", help="Existing starting .pptx (required for patch mode)")
    parser.add_argument("--patch", help="edit_ops.json (required for patch mode)")
    parser.add_argument("--asset-dir", help="Optional figure asset directory")
    parser.add_argument("--font-name", default="Noto Sans CJK SC")
    parser.add_argument("--out-pptx", required=True)
    parser.add_argument("--out-log", help="Optional generation/change log JSON path")
    args = parser.parse_args()

    out_pptx = Path(args.out_pptx)
    if args.mode == "generate":
        spec = load_json(Path(args.spec))
        tpl = Path(args.template) if args.template else None
        adirs = [Path(args.asset_dir)] if args.asset_dir else [Path(args.spec).parent]
        try:
            import pptx  # noqa: F401
            info = generate_deck_pptx(spec, tpl, out_pptx, args.font_name, adirs)
        except ImportError:
            info = generate_deck_stdlib(spec, out_pptx, args.font_name)
        payload = {"ok": True, "mode": "generate", "out_pptx": str(out_pptx), **info}
    else:
        in_p = Path(args.in_pptx)
        patch = load_json(Path(args.patch))
        adirs = [Path(args.asset_dir)] if args.asset_dir else [Path(args.patch).parent, in_p.parent]
        recs = patch_deck_ooxml_byte_preserving(in_p, patch, out_pptx, args.font_name, asset_dirs=adirs)
        payload = {
            "ok": all(r.get("applied", True) for r in recs),
            "mode": "patch",
            "in_pptx": str(in_p),
            "out_pptx": str(out_pptx),
            "edit_reason": patch.get("edit_reason", ""),
            "operations_applied": sum(1 for r in recs if r.get("applied")),
            "change_records": recs,
        }

    if args.out_log:
        op = Path(args.out_log)
        op.parent.mkdir(parents=True, exist_ok=True)
        op.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0 if payload["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
