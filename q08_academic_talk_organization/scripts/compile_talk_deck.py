#!/usr/bin/env python3
"""Compile an audience- & time-calibrated talk_plan.json into an editable .pptx (Main + Backup Slides) + evidence_and_qa_map.json (Challenge 8)."""

from __future__ import annotations

import argparse
import json
import math
import zipfile
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape as xml_escape

EMU_PER_PT = 12700
A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
P_NS = "http://schemas.openxmlformats.org/presentationml/2006/main"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"

STRENGTH_HEX = {
    "strong": "047857",
    "moderate": "0369A1",
    "exploratory": "B45309",
    "limited": "991B1B",
}


def load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def choose_font_size(lines: list[str], w_emu: int, h_emu: int, base_pt: float, min_pt: float = 12.0) -> float:
    w_pt = max(60.0, w_emu / EMU_PER_PT - 14.0)
    h_pt = max(36.0, h_emu / EMU_PER_PT - 10.0)
    for pt in [base_pt, base_pt - 1.5, base_pt - 3.0, min_pt]:
        pt = max(min_pt, pt)
        n_lines = sum(max(1, math.ceil(sum((1.02 if ord(c) >= 0x2E80 else 0.56) for c in ln) * pt / w_pt)) for ln in lines)
        if n_lines * (pt * 1.38) + max(0, len(lines) - 1) * 5.0 <= h_pt:
            return round(pt, 1)
    return min_pt


def flatten_talk_slides(plan: dict[str, Any]) -> list[dict[str, Any]]:
    slides: list[dict[str, Any]] = []
    for sl in plan.get("main_slides", []):
        item = dict(sl)
        item["_track"] = "main"
        slides.append(item)
    backups = list(plan.get("backup_slides", []))
    if backups:
        slides.append({
            "_track": "backup_divider",
            "role": "section_divider",
            "title": "Backup Slides — Prepared Q&A Evidence",
            "subtitle": f"Targeted support for {len(plan.get('qa_bank', []))} anticipated committee questions",
            "bullets": [f"[{b.get('id', 'B')}] {b.get('title', '')}" for b in backups],
            "speaker_notes": "Keep these slides after the Thank You / Conclusion slide; jump directly by backup ID when challenged during Q&A.",
            "source_refs": [],
        })
        for b in backups:
            item = dict(b)
            item["_track"] = "backup"
            item["title"] = f"[{b.get('id', 'Backup')}] {b.get('title', '')}"
            slides.append(item)
    return slides


STRENGTH_STYLE = {
    "strong": ("047857", "ECFDF5", "6EE7B7"),
    "moderate": ("0369A1", "E0F2FE", "7DD3FC"),
    "exploratory": ("92400E", "FEF3C7", "FCD34D"),
    "limited": ("991B1B", "FEE2E2", "FCA5A5"),
}


def compile_pptx_python(plan: dict[str, Any], all_slides: list[dict[str, Any]], template: Path | None, out_pptx: Path, font_name: str) -> str:
    from pptx import Presentation  # type: ignore
    from pptx.dml.color import RGBColor  # type: ignore
    from pptx.enum.shapes import MSO_SHAPE  # type: ignore
    from pptx.enum.text import MSO_ANCHOR, PP_ALIGN  # type: ignore
    from pptx.util import Emu, Inches, Pt  # type: ignore

    c_primary = RGBColor(0x1B, 0x36, 0x5D)
    c_accent1 = RGBColor(0x00, 0x72, 0xB2)
    c_accent2 = RGBColor(0x04, 0x78, 0x57)
    c_ink = RGBColor(0x1E, 0x29, 0x3B)
    c_muted = RGBColor(0x47, 0x55, 0x69)
    c_border = RGBColor(0xCB, 0xD5, 0xE1)
    c_card_bg = RGBColor(0xFF, 0xFF, 0xFF)

    def rgb_of(hx: str) -> Any:
        return RGBColor(int(hx[0:2], 16), int(hx[2:4], 16), int(hx[4:6], 16))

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
    total_n = len(all_slides)

    for idx, sl in enumerate(all_slides, start=1):
        role = str(sl.get("role", "content")).lower()
        track = str(sl.get("_track", "main"))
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
                t_sh.top = int(sh * 0.065)
                t_sh.width = int(sw * 0.62)
                t_sh.height = int(sh * 0.115)
            tw = int(t_sh.width) if int(t_sh.width) > 0 else int(sw * 0.84)
            th = int(t_sh.height) if int(t_sh.height) > 0 else int(sh * (0.24 if role == "title" else 0.115))
            tf = t_sh.text_frame
            tf.word_wrap = True
            tf.vertical_anchor = MSO_ANCHOR.BOTTOM if role == "title" else MSO_ANCHOR.MIDDLE
            tf.clear()
            tf.paragraphs[0].text = title
            tf.paragraphs[0].alignment = PP_ALIGN.CENTER if role == "title" else PP_ALIGN.LEFT
            t_pt = choose_font_size([title], tw, th, 30.0 if role == "title" else 20.5, 15.0)
            for r in tf.paragraphs[0].runs:
                r.font.name = font_name
                r.font.size = Pt(t_pt)
                r.font.bold = True
                r.font.color.rgb = c_primary

        phs = [p for p in slide.placeholders if p != slide.shapes.title and p.placeholder_format.idx not in (10, 11, 12)]
        bullets = [str(b).strip() for b in sl.get("bullets", []) if str(b).strip()]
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
            # Remove unused layout body placeholders cleanly
            for ph_u in phs:
                try:
                    el = ph_u._element
                    el.getparent().remove(el)
                except Exception:
                    pass

            # Header divider rule (distinct emerald accent for Backup track)
            acc_col = c_accent2 if track in ("backup", "backup_divider") else c_accent1
            r_bg = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, int(sw * 0.055), int(sh * 0.185), int(sw * 0.89), int(Pt(1.5)))
            r_bg.fill.solid()
            r_bg.fill.fore_color.rgb = c_border
            r_bg.line.fill.background()
            r_hi = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, int(sw * 0.055), int(sh * 0.183), int(sw * 0.16), int(Pt(3.0)))
            r_hi.fill.solid()
            r_hi.fill.fore_color.rgb = acc_col
            r_hi.line.fill.background()

            # Top-right pill badge: Evidence Strength & Pacing (or BACKUP TRACK badge)
            ev_s = str(sl.get("evidence_strength", "")).lower()
            t_sec = sl.get("time_sec")
            badge_parts = []
            if track == "backup":
                badge_parts.append("BACKUP Q&A")
            elif track == "backup_divider":
                badge_parts.append("Q&A APPENDIX")
            if ev_s:
                badge_parts.append(f"Evidence: {ev_s.upper()}")
            if t_sec:
                badge_parts.append(f"~{int(t_sec)}s")
            if badge_parts:
                fg_h, bg_h, bd_h = STRENGTH_STYLE.get(ev_s, ("1B365D", "EFF6FF", "93C5FD"))
                pill = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, int(sw * 0.69), int(sh * 0.068), int(sw * 0.255), int(sh * 0.065))
                pill.adjustments[0] = 0.45
                pill.fill.solid()
                pill.fill.fore_color.rgb = rgb_of(bg_h)
                pill.line.color.rgb = rgb_of(bd_h)
                pill.line.width = Pt(1.0)
                ptf = pill.text_frame
                ptf.word_wrap = True
                ptf.vertical_anchor = MSO_ANCHOR.MIDDLE
                ptf.paragraphs[0].alignment = PP_ALIGN.CENTER
                ptf.paragraphs[0].text = "  |  ".join(badge_parts)
                for r in ptf.paragraphs[0].runs:
                    r.font.name = font_name
                    r.font.size = Pt(9.5)
                    r.font.bold = True
                    r.font.color.rgb = rgb_of(fg_h)

            content_y = int(sh * 0.215)
            content_bottom = int(sh * 0.875)

            # Render key Claim / Subtitle callout box if present
            claim_txt = str(sl.get("claim") or (sl.get("subtitle") if role == "section_divider" else "")).strip()
            if claim_txt:
                cl_h = int(sh * 0.11)
                cl_box = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, int(sw * 0.055), Emu(content_y), int(sw * 0.89), Emu(cl_h))
                cl_box.adjustments[0] = 0.10
                cl_box.fill.solid()
                cl_box.fill.fore_color.rgb = RGBColor(0xEF, 0xF6, 0xFF) if track == "main" else RGBColor(0xEC, 0xFD, 0xF5)
                cl_box.line.color.rgb = acc_col
                cl_box.line.width = Pt(0.9)
                cl_tb = slide.shapes.add_textbox(int(sw * 0.072), Emu(content_y + int(Inches(0.05))), int(sw * 0.855), Emu(cl_h - int(Inches(0.10))))
                cl_tf = cl_tb.text_frame
                cl_tf.word_wrap = True
                cl_tf.vertical_anchor = MSO_ANCHOR.MIDDLE
                cl_p = cl_tf.paragraphs[0]
                r_tag = cl_p.add_run()
                r_tag.text = "Core Claim: " if track == "main" else "Scope: "
                r_tag.font.name = font_name
                r_tag.font.size = Pt(12.5)
                r_tag.font.bold = True
                r_tag.font.color.rgb = acc_col
                r_val = cl_p.add_run()
                r_val.text = claim_txt
                r_val.font.name = font_name
                r_val.font.size = Pt(12.5)
                r_val.font.bold = True
                r_val.font.color.rgb = c_primary
                content_y += cl_h + int(Inches(0.18))

            # Optional KPI metrics strip on talk slides
            metrics = list(sl.get("metrics") or [])
            if metrics:
                kpi_h = int(sh * 0.155)
                k = len(metrics[:4])
                gap_k = int(Inches(0.16))
                cw = (int(sw * 0.89) - gap_k * (k - 1)) // k
                for mi, m in enumerate(metrics[:4]):
                    mx = int(sw * 0.055) + mi * (cw + gap_k)
                    kb = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Emu(mx), Emu(content_y), Emu(cw), Emu(kpi_h))
                    kb.adjustments[0] = 0.10
                    kb.fill.solid()
                    kb.fill.fore_color.rgb = c_card_bg
                    kb.line.color.rgb = c_border
                    kb.line.width = Pt(0.9)
                    ktb = slide.shapes.add_textbox(Emu(mx + int(Inches(0.10))), Emu(content_y + int(Inches(0.06))), Emu(cw - int(Inches(0.20))), Emu(kpi_h - int(Inches(0.10))))
                    ktf = ktb.text_frame
                    ktf.word_wrap = True
                    ktf.vertical_anchor = MSO_ANCHOR.MIDDLE
                    p1 = ktf.paragraphs[0]
                    p1.alignment = PP_ALIGN.CENTER
                    p1.text = str(m.get("value", ""))
                    for r in p1.runs:
                        r.font.name = font_name
                        r.font.size = Pt(21)
                        r.font.bold = True
                        r.font.color.rgb = acc_col
                    p2 = ktf.add_paragraph()
                    p2.alignment = PP_ALIGN.CENTER
                    p2.text = str(m.get("label", ""))
                    for r in p2.runs:
                        r.font.name = font_name
                        r.font.size = Pt(10.5)
                        r.font.color.rgb = c_ink
                content_y += kpi_h + int(Inches(0.14))

            # Render structured numbered point cards cleanly inside strict [content_y, content_bottom] bounds
            if bullets:
                avail_h = max(int(Inches(1.4)), content_bottom - content_y)
                n_b = len(bullets)
                gap_b = int(Inches(0.13)) if avail_h >= int(Inches(2.6)) else int(Inches(0.08))
                card_h = min(int(Inches(1.38)), max(int(Inches(0.44)), (avail_h - gap_b * (n_b - 1)) // n_b))
                total_h = card_h * n_b + gap_b * (n_b - 1)
                start_y = content_y + max(0, (avail_h - total_h) // 4)
                b_pt = choose_font_size(bullets, int(sw * 0.82), card_h * n_b, 15.0 if card_h >= int(Inches(0.75)) else 13.0, 11.5)
                for bi, b in enumerate(bullets):
                    cy_i = start_y + bi * (card_h + gap_b)
                    clean_b = b.lstrip("•-– ").strip()
                    card = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, int(sw * 0.055), Emu(cy_i), int(sw * 0.89), Emu(card_h))
                    card.adjustments[0] = 0.08
                    card.fill.solid()
                    card.fill.fore_color.rgb = c_card_bg
                    card.line.color.rgb = c_border
                    card.line.width = Pt(0.85)
                    pad_s = min(int(Inches(0.10)), max(int(Inches(0.04)), card_h // 6))
                    stripe = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, int(sw * 0.055) + int(Inches(0.06)), Emu(cy_i + pad_s), Emu(int(Inches(0.06))), Emu(max(int(Inches(0.20)), card_h - 2 * pad_s)))
                    stripe.fill.solid()
                    stripe.fill.fore_color.rgb = acc_col
                    stripe.line.fill.background()
                    tb_c = slide.shapes.add_textbox(int(sw * 0.055) + int(Inches(0.24)), Emu(cy_i + int(Inches(0.03))), int(sw * 0.89) - int(Inches(0.36)), Emu(max(int(Inches(0.36)), card_h - int(Inches(0.06)))))
                    tf_c = tb_c.text_frame
                    tf_c.word_wrap = True
                    tf_c.vertical_anchor = MSO_ANCHOR.MIDDLE
                    p_c = tf_c.paragraphs[0]
                    p_c.alignment = PP_ALIGN.LEFT
                    r_idx = p_c.add_run()
                    r_idx.text = f"0{bi + 1}  "
                    r_idx.font.name = font_name
                    r_idx.font.size = Pt(max(11.5, b_pt - 1.0))
                    r_idx.font.bold = True
                    r_idx.font.color.rgb = acc_col
                    r_val = p_c.add_run()
                    r_val.text = clean_b
                    r_val.font.name = font_name
                    r_val.font.size = Pt(b_pt)
                    r_val.font.color.rgb = c_ink

            refs = [str(r.get("locator", r)) if isinstance(r, dict) else str(r) for r in sl.get("source_refs", [])]
            if refs:
                ftb = slide.shapes.add_textbox(int(sw * 0.055), int(sh * 0.905), int(sw * 0.78), int(sh * 0.06))
                ftb.text_frame.word_wrap = True
                ftb.text_frame.text = "Source: " + " | ".join(refs[:3])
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
    return "python-pptx"


def compile_pptx_stdlib(all_slides: list[dict[str, Any]], out_pptx: Path, font_name: str) -> str:
    sw, sh = 12192000, 6858000
    n = max(1, len(all_slides))
    ct_ov = [
        '<Override PartName="/ppt/presentation.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"/>',
        '<Override PartName="/ppt/slideMasters/slideMaster1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideMaster+xml"/>',
        '<Override PartName="/ppt/slideLayouts/slideLayout1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideLayout+xml"/>',
        '<Override PartName="/ppt/slideLayouts/slideLayout2.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideLayout+xml"/>',
        '<Override PartName="/ppt/theme/theme1.xml" ContentType="application/vnd.openxmlformats-officedocument.theme+xml"/>',
    ]
    pids, prels = [], [
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster" Target="slideMasters/slideMaster1.xml"/>',
        '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/theme" Target="theme/theme1.xml"/>',
    ]
    for i in range(1, n + 1):
        ct_ov.append(f'<Override PartName="/ppt/slides/slide{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/>')
        ct_ov.append(f'<Override PartName="/ppt/notesSlides/notesSlide{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.notesSlide+xml"/>')
        pids.append(f'<p:sldId id="{255 + i}" r:id="rId{i + 2}"/>')
        prels.append(f'<Relationship Id="rId{i + 2}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" Target="slides/slide{i}.xml"/>')

    def tb(sp_id: int, name: str, x: int, y: int, cx: int, cy: int, paras: list[tuple[str, int, bool, str]], ph: str = "") -> str:
        ph_xml = f'<p:ph type="{ph}"/>' if ph else ""
        px = "".join(
            f'<a:p><a:r><a:rPr lang="zh-CN" sz="{int(sz * 100)}"{" b=\"1\"" if bold else ""}><a:solidFill><a:srgbClr val="{col}"/></a:solidFill>'
            f'<a:latin typeface="{xml_escape(font_name)}"/><a:ea typeface="{xml_escape(font_name)}"/></a:rPr><a:t>{xml_escape(t)}</a:t></a:r></a:p>'
            for t, sz, bold, col in paras
        )
        return (
            f'<p:sp><p:nvSpPr><p:cNvPr id="{sp_id}" name="{xml_escape(name)}"/><p:cNvSpPr txBox="1"/><p:nvPr>{ph_xml}</p:nvPr></p:nvSpPr>'
            f'<p:spPr><a:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom><a:noFill/></p:spPr>'
            f'<p:txBody><a:bodyPr wrap="square"/><a:lstStyle/>{px}</p:txBody></p:sp>'
        )

    out_pptx.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out_pptx, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>' + "".join(ct_ov) + "</Types>")
        zf.writestr("_rels/.rels", '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="ppt/presentation.xml"/></Relationships>')
        zf.writestr("ppt/presentation.xml", f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><p:presentation xmlns:a="{A_NS}" xmlns:r="{R_NS}" xmlns:p="{P_NS}"><p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rId1"/></p:sldMasterIdLst><p:sldIdLst>{"".join(pids)}</p:sldIdLst><p:sldSz cx="{sw}" cy="{sh}"/><p:notesSz cx="6858000" cy="9144000"/></p:presentation>')
        zf.writestr("ppt/_rels/presentation.xml.rels", '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' + "".join(prels) + "</Relationships>")
        zf.writestr("ppt/theme/theme1.xml", f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><a:theme xmlns:a="{A_NS}" name="TalkTheme"><a:themeElements><a:clrScheme name="Talk"><a:dk1><a:srgbClr val="0F172A"/></a:dk1><a:lt1><a:srgbClr val="FFFFFF"/></a:lt1><a:dk2><a:srgbClr val="1E3A5F"/></a:dk2><a:lt2><a:srgbClr val="F8FAFC"/></a:lt2><a:accent1><a:srgbClr val="0072B2"/></a:accent1><a:accent2><a:srgbClr val="009E73"/></a:accent2><a:accent3><a:srgbClr val="D55E00"/></a:accent3><a:accent4><a:srgbClr val="AA3377"/></a:accent4><a:accent5><a:srgbClr val="E69F00"/></a:accent5><a:accent6><a:srgbClr val="56B4E9"/></a:accent6><a:hlink><a:srgbClr val="0072B2"/></a:hlink><a:folHlink><a:srgbClr val="6D28D9"/></a:folHlink></a:clrScheme><a:fontScheme name="Std"><a:majorFont><a:latin typeface="{xml_escape(font_name)}"/><a:ea typeface="{xml_escape(font_name)}"/><a:cs typeface="{xml_escape(font_name)}"/></a:majorFont><a:minorFont><a:latin typeface="{xml_escape(font_name)}"/><a:ea typeface="{xml_escape(font_name)}"/><a:cs typeface="{xml_escape(font_name)}"/></a:minorFont></a:fontScheme><a:fmtScheme name="Std"><a:fillStyleLst><a:solidFill><a:schemeClr val="phClr"/></a:solidFill><a:solidFill><a:schemeClr val="phClr"/></a:solidFill><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:fillStyleLst><a:lnStyleLst><a:ln w="9525"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln><a:ln w="12700"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln><a:ln w="19050"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln></a:lnStyleLst><a:effectStyleLst><a:effectStyle><a:effectLst/></a:effectStyle><a:effectStyle><a:effectLst/></a:effectStyle><a:effectStyle><a:effectLst/></a:effectStyle></a:effectStyleLst><a:bgFillStyleLst><a:solidFill><a:schemeClr val="phClr"/></a:solidFill><a:solidFill><a:schemeClr val="phClr"/></a:solidFill><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:bgFillStyleLst></a:fmtScheme></a:themeElements></a:theme>')
        zf.writestr("ppt/slideMasters/slideMaster1.xml", f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><p:sldMaster xmlns:a="{A_NS}" xmlns:r="{R_NS}" xmlns:p="{P_NS}"><p:cSld><p:bg><p:bgPr><a:solidFill><a:srgbClr val="FFFFFF"/></a:solidFill><a:effectLst/></p:bgPr></p:bg><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/></p:spTree></p:cSld><p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1" accent2="accent2" accent3="accent3" accent4="accent4" accent5="accent5" accent6="accent6" hlink="hlink" folHlink="folHlink"/><p:sldLayoutIdLst><p:sldLayoutId id="2147483649" r:id="rId1"/><p:sldLayoutId id="2147483650" r:id="rId2"/></p:sldLayoutIdLst></p:sldMaster>')
        zf.writestr("ppt/slideMasters/_rels/slideMaster1.xml.rels", '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout" Target="../slideLayouts/slideLayout1.xml"/><Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout" Target="../slideLayouts/slideLayout2.xml"/><Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/theme" Target="../theme/theme1.xml"/></Relationships>')
        lrels = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster" Target="../slideMasters/slideMaster1.xml"/></Relationships>'
        for li, (ln, lt) in enumerate([("Title Slide", "title"), ("Title and Content", "obj")], start=1):
            zf.writestr(f"ppt/slideLayouts/slideLayout{li}.xml", f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><p:sldLayout xmlns:a="{A_NS}" xmlns:r="{R_NS}" xmlns:p="{P_NS}" type="{lt}"><p:cSld name="{ln}"><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/></p:spTree></p:cSld></p:sldLayout>')
            zf.writestr(f"ppt/slideLayouts/_rels/slideLayout{li}.xml.rels", lrels)

        for idx, sl in enumerate(all_slides, start=1):
            role = str(sl.get("role", "content")).lower()
            title = str(sl.get("title", f"Slide {idx}")).strip()
            bullets = [str(b).strip() for b in sl.get("bullets", []) if str(b).strip()]
            notes = str(sl.get("speaker_notes", "")).strip()
            ev_s = str(sl.get("evidence_strength", "")).lower()
            t_sec = sl.get("time_sec")
            shapes = []
            if role == "title":
                shapes.append(tb(2, "Title", 731520, 1828800, 10728960, 1371600, [(title, 30, True, "0F172A")], "ctrTitle"))
                if sl.get("subtitle"):
                    shapes.append(tb(3, "Subtitle", 731520, 3429000, 10728960, 1143000, [(str(sl["subtitle"]), 16, False, "475569")], "subTitle"))
                lt = "../slideLayouts/slideLayout1.xml"
            else:
                t_pt = int(round(choose_font_size([title], 10820400, 822960, 21.0, 15.0)))
                shapes.append(tb(2, "Title", 685800, 411480, 10820400, 822960, [(title, t_pt, True, "0F172A")], "title"))
                badge = " | ".join(([f"Evidence: {ev_s.upper()}"] if ev_s else []) + ([f"Pace: ~{int(t_sec)}s"] if t_sec else []))
                if badge:
                    shapes.append(tb(5, "EvidenceBadge", 7400000, 137160, 4100000, 274320, [(badge, 10, True, STRENGTH_HEX.get(ev_s, "334155"))]))
                if bullets:
                    b_pt = int(round(choose_font_size(bullets, 10820400, 4480560, 16.0, 12.0)))
                    shapes.append(tb(3, "Body", 685800, 1463040, 10820400, 4480560, [(f"• {b}", b_pt, False, "1E293B") for b in bullets], "body"))
                refs = [str(r.get("locator", r)) if isinstance(r, dict) else str(r) for r in sl.get("source_refs", [])]
                if refs:
                    shapes.append(tb(4, "SourceFooter", 685800, 6172200, 10820400, 457200, [("Source: " + " | ".join(refs[:3]), 10, False, "64748B")]))
                lt = "../slideLayouts/slideLayout2.xml"

            zf.writestr(f"ppt/slides/slide{idx}.xml", f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><p:sld xmlns:a="{A_NS}" xmlns:r="{R_NS}" xmlns:p="{P_NS}"><p:cSld><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/>{"".join(shapes)}</p:spTree></p:cSld></p:sld>')
            zf.writestr(f"ppt/slides/_rels/slide{idx}.xml.rels", f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout" Target="{lt}"/><Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/notesSlide" Target="../notesSlides/notesSlide{idx}.xml"/></Relationships>')
            zf.writestr(f"ppt/notesSlides/notesSlide{idx}.xml", f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><p:notes xmlns:a="{A_NS}" xmlns:r="{R_NS}" xmlns:p="{P_NS}"><p:cSld><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/>' + tb(2, "Notes", 685800, 685800, 5486400, 7772400, [(notes or "No speaker notes.", 12, False, "1E293B")], "body") + "</p:spTree></p:cSld></p:notes>")
            zf.writestr(f"ppt/notesSlides/_rels/notesSlide{idx}.xml.rels", f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" Target="../slides/slide{idx}.xml"/></Relationships>')
    return "stdlib-ooxml"


def main() -> int:
    parser = argparse.ArgumentParser(description="Compile talk_plan.json into Main + Backup editable .pptx and evidence_and_qa_map.json.")
    parser.add_argument("--plan", required=True)
    parser.add_argument("--template")
    parser.add_argument("--font-name", default="Noto Sans CJK SC")
    parser.add_argument("--out-pptx", required=True)
    parser.add_argument("--out-map", required=True)
    args = parser.parse_args()

    plan = load_json(Path(args.plan))
    all_slides = flatten_talk_slides(plan)
    out_pptx = Path(args.out_pptx)
    tpl = Path(args.template) if args.template else None

    try:
        import pptx  # noqa: F401
        engine = compile_pptx_python(plan, all_slides, tpl, out_pptx, args.font_name)
    except ImportError:
        engine = compile_pptx_stdlib(all_slides, out_pptx, args.font_name)

    ev_qa_map = {
        "schema_version": "1.0",
        "title": plan.get("title", ""),
        "report_goal": plan.get("report_goal", ""),
        "audience_type": plan.get("audience_type", ""),
        "duration_minutes": plan.get("duration_minutes", 0),
        "engine": engine,
        "main_slide_count": len(plan.get("main_slides", [])),
        "backup_slide_count": len(plan.get("backup_slides", [])),
        "total_slides": len(all_slides),
        "slides": [
            {
                "slide_index": idx,
                "track": sl["_track"],
                "role": sl.get("role", "content"),
                "title": sl.get("title", ""),
                "claim": sl.get("claim", ""),
                "evidence_strength": sl.get("evidence_strength", ""),
                "time_sec": sl.get("time_sec", 0),
                "source_refs": sl.get("source_refs", []),
            }
            for idx, sl in enumerate(all_slides, start=1)
        ],
        "qa_bank": plan.get("qa_bank", []),
    }
    op = Path(args.out_map)
    op.parent.mkdir(parents=True, exist_ok=True)
    op.write_text(json.dumps(ev_qa_map, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"ok": True, "engine": engine, "out_pptx": str(out_pptx), "main_slides": ev_qa_map["main_slide_count"], "backup_slides": ev_qa_map["backup_slide_count"], "total_slides": ev_qa_map["total_slides"]}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
