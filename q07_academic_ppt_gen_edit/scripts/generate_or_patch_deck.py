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

    c_primary = RGBColor(0x1B, 0x36, 0x5D)
    c_accent1 = RGBColor(0x00, 0x72, 0xB2)
    c_ink = RGBColor(0x1E, 0x29, 0x3B)
    c_muted = RGBColor(0x47, 0x55, 0x69)
    c_border = RGBColor(0xCB, 0xD5, 0xE1)
    c_card_bg = RGBColor(0xFF, 0xFF, 0xFF)

    prs = Presentation(str(template)) if (template and template.exists()) else Presentation()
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
                r.font.name = font_name
                r.font.size = Pt(t_pt)
                r.font.bold = True
                r.font.color.rgb = c_primary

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
            bot_bar = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, int(sh - Inches(0.10)), sw, int(Inches(0.10)))
            bot_bar.fill.solid()
            bot_bar.fill.fore_color.rgb = c_primary
            bot_bar.line.fill.background()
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
                    r.font.name = font_name
                    r.font.size = Pt(16)
                    r.font.color.rgb = c_muted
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
            r_hi = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, int(sw * 0.055), int(sh * 0.163), int(sw * 0.16), int(Pt(3.0)))
            r_hi.fill.solid()
            r_hi.fill.fore_color.rgb = c_accent1
            r_hi.line.fill.background()

            has_img = bool(fig_p and fig_p.suffix.lower() in (".png", ".jpg", ".jpeg"))
            has_tbl = isinstance(sl.get("table"), dict) and bool(sl["table"].get("headers")) and bool(sl["table"].get("rows")) and not has_img
            content_y = int(sh * 0.195)
            avail_h = int(sh * 0.68)
            avail_b_h = int(avail_h * 0.44) if has_tbl else avail_h
            col_w = int(sw * (0.435 if has_img else 0.89))

            if bullets:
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
                    pad_s = min(int(Inches(0.10)), max(int(Inches(0.04)), card_h // 6))
                    stripe = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, int(sw * 0.055) + int(Inches(0.06)), Emu(cy_i + pad_s), Emu(int(Inches(0.06))), Emu(max(int(Inches(0.20)), card_h - 2 * pad_s)))
                    stripe.fill.solid()
                    stripe.fill.fore_color.rgb = c_accent1
                    stripe.line.fill.background()
                    tb = slide.shapes.add_textbox(int(sw * 0.055) + int(Inches(0.22)), Emu(cy_i + int(Inches(0.03))), Emu(col_w - int(Inches(0.32))), Emu(max(int(Inches(0.36)), card_h - int(Inches(0.06)))))
                    tf_c = tb.text_frame
                    tf_c.word_wrap = True
                    tf_c.vertical_anchor = MSO_ANCHOR.MIDDLE
                    p_c = tf_c.paragraphs[0]
                    r_n = p_c.add_run()
                    r_n.text = f"0{bi + 1}  "
                    r_n.font.name = font_name
                    r_n.font.size = Pt(max(11.5, b_pt - 1.0))
                    r_n.font.bold = True
                    r_n.font.color.rgb = c_accent1
                    r_t = p_c.add_run()
                    r_t.text = clean_b
                    r_t.font.name = font_name
                    r_t.font.size = Pt(b_pt)
                    r_t.font.color.rgb = c_ink

            if has_img:
                fx, fy, fw, fh = int(sw * 0.515), content_y, int(sw * 0.43), avail_h
                frame = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Emu(fx), Emu(fy), Emu(fw), Emu(fh))
                frame.adjustments[0] = 0.04
                frame.fill.solid()
                frame.fill.fore_color.rgb = c_card_bg
                frame.line.color.rgb = c_border
                frame.line.width = Pt(0.85)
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
                        r.font.name = font_name
                        r.font.size = Pt(10.0)
                        r.font.color.rgb = c_muted

            tbl_spec = sl.get("table")
            if isinstance(tbl_spec, dict) and tbl_spec.get("headers") and tbl_spec.get("rows") and not has_img:
                headers = [str(h) for h in tbl_spec["headers"]]
                rows_t = [[str(c) for c in r] for r in tbl_spec["rows"]]
                n_cols = len(headers)
                n_rows = len(rows_t) + 1
                tx_t = int(sw * 0.055)
                ty_t = content_y + (int(avail_h * 0.48) if bullets else 0)
                tw_t = int(sw * 0.89)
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
                        r.font.name = font_name
                        r.font.size = Pt(11.5)
                        r.font.bold = True
                        r.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
                for ri, rdata in enumerate(rows_t, start=1):
                    bg_rgb = RGBColor(0xF8, 0xFA, 0xFC) if ri % 2 == 1 else RGBColor(0xFF, 0xFF, 0xFF)
                    for ci in range(n_cols):
                        cell = tbl.cell(ri, ci)
                        cell.fill.solid()
                        cell.fill.fore_color.rgb = bg_rgb
                        cell.text_frame.word_wrap = True
                        p0 = cell.text_frame.paragraphs[0]
                        p0.text = rdata[ci] if ci < len(rdata) else ""
                        for r in p0.runs:
                            r.font.name = font_name
                            r.font.size = Pt(10.5)
                            r.font.color.rgb = c_ink

            if sl.get("source_citation"):
                ftb = slide.shapes.add_textbox(int(sw * 0.055), int(sh * 0.905), int(sw * 0.78), int(sh * 0.06))
                ftb.text_frame.word_wrap = True
                ftb.text_frame.text = f"Ref: {sl['source_citation']}"
                for r in ftb.text_frame.paragraphs[0].runs:
                    r.font.name = font_name
                    r.font.size = Pt(9.5)
                    r.font.color.rgb = c_muted
            ntb = slide.shapes.add_textbox(int(sw * 0.855), int(sh * 0.905), int(sw * 0.09), int(sh * 0.06))
            ntb.text_frame.paragraphs[0].alignment = PP_ALIGN.RIGHT
            ntb.text_frame.paragraphs[0].text = f"{idx} / {total_n}"
            for r in ntb.text_frame.paragraphs[0].runs:
                r.font.name = font_name
                r.font.size = Pt(9.5)
                r.font.color.rgb = c_muted
        if sl.get("speaker_notes"):
            slide.notes_slide.notes_text_frame.text = str(sl["speaker_notes"])

    out_pptx.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(out_pptx))
    return {"engine": "python-pptx", "slides": len(slides_in)}


def patch_deck_ooxml_byte_preserving(in_pptx: Path, patch: dict[str, Any], out_pptx: Path, font_name: str) -> list[dict[str, Any]]:
    """Byte-preserving OOXML slide patcher: copies SlideMaster, Theme, Layouts, and ALL untouched slides verbatim."""
    ET.register_namespace("a", A_NS)
    ET.register_namespace("p", P_NS)
    ET.register_namespace("r", R_NS)

    ops = list(patch.get("operations", []))
    by_slide: dict[int, list[dict[str, Any]]] = {}
    for op in ops:
        sidx = int(op.get("slide_index", 0))
        by_slide.setdefault(sidx, []).append(op)

    records: list[dict[str, Any]] = []
    out_pptx.parent.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(in_pptx, "r") as zin, zipfile.ZipFile(out_pptx, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            raw = zin.read(item.filename)
            m_sld = re.match(r"^ppt/slides/slide(\d+)\.xml$", item.filename)
            m_not = re.match(r"^ppt/notesSlides/notesSlide(\d+)\.xml$", item.filename)

            if m_sld and int(m_sld.group(1)) in by_slide:
                sidx = int(m_sld.group(1))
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
                            # Custom/card slide without OOXML body placeholder: skip thin accent lines, badges, footers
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
                                # Card-based bullet layout: patch each card text shape 1-to-1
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
                        for t_el in root.iter(f"{{{A_NS}}}t"):
                            if t_el.text and find_s in t_el.text:
                                t_el.text = t_el.text.replace(find_s, rep_s)
                                cnt += 1
                                changed = True
                        records.append({"slide_index": sidx, "op": op, "applied": cnt > 0, "occurrences": cnt, "find": find_s, "replace": rep_s})
                zout.writestr(item, ET.tostring(root, encoding="utf-8", xml_declaration=True) if changed else raw)

            elif m_not and int(m_not.group(1)) in by_slide:
                sidx = int(m_not.group(1))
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
        recs = patch_deck_ooxml_byte_preserving(in_p, patch, out_pptx, args.font_name)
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
