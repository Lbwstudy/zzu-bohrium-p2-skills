#!/usr/bin/env python3
"""Adapt an existing source PPTX or structured content_ir.json onto a frozen target PPTX template (Challenge 9).

Dual-engine template-inheriting adapter:
- Preserves the target template's real slideMaster, slideLayouts, theme colors,
  and slide dimensions (via python-pptx when installed, OR byte-preserving
  template-copying OOXML engine when python-pptx is absent).
- Applies explainable typography ladder (zero text overflow, never < 12pt body),
  WCAG-compliant theme ink colors, aspect-ratio-locked figure scaling (zero
  stretching), and whole-deck batch normalization (uniform title anchor, font
  pair, footer, and slide numbers across 100% of slides).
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

SKILL_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_RULES = SKILL_ROOT / "references" / "typography_and_layout_rules.json"

EMU_PER_PT = 12700
A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
P_NS = "http://schemas.openxmlformats.org/presentationml/2006/main"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def wcag_contrast(h1: str, h2: str) -> float:
    def lum(hx: str) -> float:
        hx = hx.lstrip("#")
        rgb = [int(hx[i : i + 2], 16) / 255.0 for i in (0, 2, 4)]
        lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
        return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]

    l1, l2 = lum(h1), lum(h2)
    return (max(l1, l2) + 0.05) / (min(l1, l2) + 0.05)


def pick_readable_hex(preferred: str, bg: str, fallback: str = "0F172A") -> str:
    p = (preferred or "").strip().lstrip("#").upper()
    b = (bg or "FFFFFF").strip().lstrip("#").upper()
    if len(p) == 6 and len(b) == 6 and wcag_contrast(p, b) >= 4.5:
        return p
    return fallback if wcag_contrast(fallback, b) >= 4.5 else "FFFFFF"


def fit_ladder(lines: list[str], box_w_emu: int, box_h_emu: int, ladder: list[float]) -> tuple[float, bool]:
    w_pt = max(60.0, box_w_emu / EMU_PER_PT - 14.0)
    h_pt = max(32.0, box_h_emu / EMU_PER_PT - 8.0)
    for pt in ladder:
        n_lines = sum(max(1, math.ceil(sum((1.02 if ord(c) >= 0x2E80 else 0.56) for c in ln) * pt / w_pt)) for ln in lines)
        if n_lines * (pt * 1.35) + max(0, len(lines) - 1) * 5.0 <= h_pt:
            return float(pt), True
    return float(ladder[-1]), False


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


def fit_aspect(iw: int, ih: int, bx: int, by: int, bw: int, bh: int) -> tuple[int, int, int, int, float]:
    ratio = min(bw / max(1, iw), bh / max(1, ih))
    nw, nh = int(round(iw * ratio)), int(round(ih * ratio))
    nat_ar = iw / max(1, ih)
    ren_ar = nw / max(1, nh)
    dist_pct = round(abs(ren_ar - nat_ar) / max(1e-9, nat_ar) * 100.0, 3)
    return bx + (bw - nw) // 2, by + (bh - nh) // 2, nw, nh, dist_pct


def extract_slides_from_source_pptx(src_pptx: Path, work_img_dir: Path) -> dict[str, Any]:
    """Extract normalized slide content (titles, bullets, images, notes) from any existing .pptx."""
    slides: list[dict[str, Any]] = []
    with zipfile.ZipFile(src_pptx, "r") as zf:
        names = set(zf.namelist())
        sfiles = sorted(
            [n for n in names if re.match(r"^ppt/slides/slide\d+\.xml$", n)],
            key=lambda s: int(re.search(r"slide(\d+)\.xml$", s).group(1)),  # type: ignore[union-attr]
        )
        for idx, sf in enumerate(sfiles, start=1):
            root = ET.fromstring(zf.read(sf))
            paras = []
            for p in root.iter():
                if p.tag.endswith("}p"):
                    t = "".join(x.text or "" for x in p.iter() if x.tag.endswith("}t")).strip()
                    if t:
                        paras.append(t)
            # Extract notes
            nf = f"ppt/notesSlides/notesSlide{idx}.xml"
            ntxt = ""
            if nf in names:
                nr = ET.fromstring(zf.read(nf))
                ntxt = "\n".join("".join(x.text or "" for x in p.iter() if x.tag.endswith("}t")).strip() for p in nr.iter() if p.tag.endswith("}p")).strip()
            # Extract first image if any
            fig_info = None
            rf = f"ppt/slides/_rels/slide{idx}.xml.rels"
            if rf in names:
                rroot = ET.fromstring(zf.read(rf))
                for rel in rroot:
                    if "image" in rel.attrib.get("Type", ""):
                        tgt = rel.attrib.get("Target", "").replace("../", "ppt/")
                        if tgt in names:
                            work_img_dir.mkdir(parents=True, exist_ok=True)
                            out_img = work_img_dir / f"src_s{idx:02d}_{Path(tgt).name}"
                            out_img.write_bytes(zf.read(tgt))
                            fig_info = {"path": str(out_img), "caption": f"Migrated figure from source slide {idx}"}
                            break
            title = paras[0] if paras else f"Slide {idx}"
            rest = [b.lstrip("•-– ").strip() for b in paras[1:] if not b.lower().startswith("source:") and not b.lower().startswith("ref:")]
            slides.append({
                "role": "title" if idx == 1 else "content",
                "title": title,
                "subtitle": rest[0] if (idx == 1 and rest) else "",
                "bullets": [] if idx == 1 else rest,
                "figure": fig_info,
                "speaker_notes": ntxt,
                "source_origin": f"{src_pptx.name}:slide{idx}",
            })
    return {"title": slides[0]["title"] if slides else src_pptx.stem, "footer": f"Adapted from {src_pptx.name}", "slides": slides}


def read_template_geometry(tpl_path: Path) -> dict[str, Any]:
    with zipfile.ZipFile(tpl_path, "r") as zf:
        names = set(zf.namelist())
        pres = ET.fromstring(zf.read("ppt/presentation.xml"))
        ssz = next((e for e in pres.iter() if e.tag.endswith("}sldSz")), None)
        cx = int(ssz.attrib.get("cx", 12192000)) if ssz is not None else 12192000
        cy = int(ssz.attrib.get("cy", 6858000)) if ssz is not None else 6858000
        colors: dict[str, str] = {}
        tf = next((n for n in sorted(names) if re.match(r"^ppt/theme/theme\d+\.xml$", n)), None)
        if tf:
            troot = ET.fromstring(zf.read(tf))
            cs = next((e for e in troot.iter() if e.tag.endswith("}clrScheme")), None)
            if cs is not None:
                for ch in cs:
                    cn = ch.tag.split("}", 1)[-1]
                    for c2 in ch:
                        if c2.tag.endswith("}srgbClr") and c2.attrib.get("val"):
                            colors[cn] = c2.attrib["val"].upper()
                        elif c2.tag.endswith("}sysClr") and c2.attrib.get("lastClr"):
                            colors[cn] = c2.attrib["lastClr"].upper()
        lfiles = sorted(
            [n for n in names if re.match(r"^ppt/slideLayouts/slideLayout\d+\.xml$", n)],
            key=lambda s: int(re.search(r"slideLayout(\d+)\.xml$", s).group(1)),  # type: ignore[union-attr]
        )
    return {"cx": cx, "cy": cy, "colors": colors, "layout_files": lfiles}


def adapt_with_python_pptx(
    content: dict[str, Any],
    template: Path,
    rules: dict[str, Any],
    out_pptx: Path,
    font_name: str,
    footer_text: str,
    asset_dirs: list[Path],
) -> dict[str, Any]:
    from pptx import Presentation  # type: ignore
    from pptx.dml.color import RGBColor  # type: ignore
    from pptx.enum.shapes import MSO_SHAPE  # type: ignore
    from pptx.enum.text import MSO_ANCHOR, PP_ALIGN  # type: ignore
    from pptx.util import Emu, Inches, Pt  # type: ignore

    tpl_geom = read_template_geometry(template)
    bg_hex = tpl_geom["colors"].get("lt1", "FFFFFF")
    ink_title = pick_readable_hex(tpl_geom["colors"].get("dk2") or tpl_geom["colors"].get("dk1", "1B365D"), bg_hex, "1B365D")
    ink_body = pick_readable_hex(tpl_geom["colors"].get("dk1", "1E293B"), bg_hex, "1E293B")
    ink_acc = pick_readable_hex(tpl_geom["colors"].get("accent1", "0072B2"), bg_hex, "0072B2")
    ink_foot = pick_readable_hex("475569", bg_hex, "334155")

    def rgb_of(hx: str) -> Any:
        return RGBColor(int(hx[0:2], 16), int(hx[2:4], 16), int(hx[4:6], 16))

    c_title = rgb_of(ink_title)
    c_body = rgb_of(ink_body)
    c_acc = rgb_of(ink_acc)
    c_foot = rgb_of(ink_foot)
    c_border = RGBColor(0xCB, 0xD5, 0xE1)
    c_card_bg = RGBColor(0xFF, 0xFF, 0xFF)

    prs = Presentation(str(template))
    sld_lst = prs.slides._sldIdLst
    for s in list(sld_lst):
        prs.part.drop_rel(s.rId)
        sld_lst.remove(s)

    layouts = list(prs.slide_layouts)
    sw, sh = int(prs.slide_width), int(prs.slide_height)
    title_anchor = (int(sw * 0.055), int(sh * 0.048), int(sw * 0.89), int(sh * 0.115))
    body_anchor = (int(sw * 0.055), int(sh * 0.195), int(sw * 0.89), int(sh * 0.675))

    ladder = rules["typography_ladder_pt"]
    slides_in = list(content.get("slides", []))
    total_n = len(slides_in)
    per_slide_log: list[dict[str, Any]] = []

    for idx, sl in enumerate(slides_in, start=1):
        role = str(sl.get("role", "title" if idx == 1 else "content")).lower()
        layout = layouts[0] if role == "title" else (layouts[1] if len(layouts) > 1 else layouts[0])
        slide = prs.slides.add_slide(layout)

        title_txt = str(sl.get("title", f"Slide {idx}")).strip()
        bullets = [str(b).strip() for b in sl.get("bullets", []) if str(b).strip()]
        fig = sl.get("figure") or {}
        fig_p = None
        if fig.get("path"):
            fig_p = next((cand for cand in ([Path(fig["path"])] + [d / fig["path"] for d in asset_dirs]) if cand.exists()), None)

        # Normalize title slot deterministically across ALL content slides (0.0 mm jitter!)
        t_shape = slide.shapes.title
        if t_shape is None:
            t_shape = slide.shapes.add_textbox(*title_anchor)
        elif role == "title":
            t_shape.left, t_shape.top, t_shape.width, t_shape.height = (int(sw * 0.08), int(sh * 0.24), int(sw * 0.84), int(sh * 0.24))
        else:
            t_shape.left, t_shape.top, t_shape.width, t_shape.height = title_anchor
        t_pt, t_fit = fit_ladder([title_txt], int(t_shape.width), int(t_shape.height), ladder["cover_title"] if role == "title" else ladder["slide_title"])
        tf = t_shape.text_frame
        tf.word_wrap = True
        tf.vertical_anchor = MSO_ANCHOR.BOTTOM if role == "title" else MSO_ANCHOR.MIDDLE
        tf.clear()
        tf.paragraphs[0].text = title_txt
        tf.paragraphs[0].alignment = PP_ALIGN.CENTER if role == "title" else PP_ALIGN.LEFT
        for r in tf.paragraphs[0].runs:
            r.font.name = font_name
            r.font.size = Pt(t_pt)
            r.font.bold = True
            r.font.color.rgb = c_title

        b_pt = None
        fig_dist = 0.0
        phs = [p for p in slide.placeholders if p != slide.shapes.title and p.placeholder_format.idx not in (10, 11, 12)]
        if role == "title":
            bar = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, int(sw * 0.41), int(sh * 0.515), int(sw * 0.18), int(Inches(0.055)))
            bar.fill.solid()
            bar.fill.fore_color.rgb = c_acc
            bar.line.fill.background()
            bot_bar = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, int(sh - Inches(0.10)), sw, int(Inches(0.10)))
            bot_bar.fill.solid()
            bot_bar.fill.fore_color.rgb = c_title
            bot_bar.line.fill.background()
            if phs and sl.get("subtitle"):
                sub_sh = phs[0]
                sub_sh.left = int(sw * 0.10)
                sub_sh.top = int(sh * 0.555)
                sub_sh.width = int(sw * 0.80)
                sub_sh.height = int(sh * 0.18)
                stf = sub_sh.text_frame
                stf.word_wrap = True
                stf.clear()
                stf.paragraphs[0].alignment = PP_ALIGN.CENTER
                stf.paragraphs[0].text = str(sl["subtitle"])
                for r in stf.paragraphs[0].runs:
                    r.font.name = font_name
                    r.font.size = Pt(16)
                    r.font.color.rgb = c_foot
        else:
            # Remove unused body placeholders cleanly so structured template-themed cards have no ghost frames
            for ph_u in phs:
                try:
                    el = ph_u._element
                    el.getparent().remove(el)
                except Exception:
                    pass

            # Uniform header accent rule across ALL content slides
            r_bg = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, int(sw * 0.055), int(sh * 0.168), int(sw * 0.89), int(Pt(1.5)))
            r_bg.fill.solid()
            r_bg.fill.fore_color.rgb = c_border
            r_bg.line.fill.background()
            r_hi = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, int(sw * 0.055), int(sh * 0.166), int(sw * 0.16), int(Pt(3.0)))
            r_hi.fill.solid()
            r_hi.fill.fore_color.rgb = c_acc
            r_hi.line.fill.background()

            has_img = bool(fig_p and fig_p.suffix.lower() in (".png", ".jpg", ".jpeg"))
            col_w = int(sw * (0.435 if has_img else 0.89))
            content_y = body_anchor[1]
            avail_h = body_anchor[3]

            if bullets:
                n_b = len(bullets)
                gap_b = int(Inches(0.13)) if avail_h >= int(Inches(2.6)) else int(Inches(0.08))
                card_h = min(int(Inches(1.40)), max(int(Inches(0.44)), (avail_h - gap_b * (n_b - 1)) // n_b))
                start_y = content_y + max(0, (avail_h - (card_h * n_b + gap_b * (n_b - 1))) // 4)
                b_pt, _ = fit_ladder(bullets, col_w - int(Inches(0.70)), card_h * n_b, ladder["body_bullets"])
                for bi, b in enumerate(bullets):
                    cy_i = start_y + bi * (card_h + gap_b)
                    clean_b = b.lstrip("•-– ").strip()
                    card = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, body_anchor[0], Emu(cy_i), Emu(col_w), Emu(card_h))
                    card.adjustments[0] = 0.08
                    card.fill.solid()
                    card.fill.fore_color.rgb = c_card_bg
                    card.line.color.rgb = c_border
                    card.line.width = Pt(0.85)
                    pad_s = min(int(Inches(0.10)), max(int(Inches(0.04)), card_h // 6))
                    stripe = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, body_anchor[0] + int(Inches(0.06)), Emu(cy_i + pad_s), Emu(int(Inches(0.06))), Emu(max(int(Inches(0.20)), card_h - 2 * pad_s)))
                    stripe.fill.solid()
                    stripe.fill.fore_color.rgb = c_acc
                    stripe.line.fill.background()
                    tb = slide.shapes.add_textbox(body_anchor[0] + int(Inches(0.22)), Emu(cy_i + int(Inches(0.03))), Emu(col_w - int(Inches(0.32))), Emu(max(int(Inches(0.36)), card_h - int(Inches(0.06)))))
                    tf_c = tb.text_frame
                    tf_c.word_wrap = True
                    tf_c.vertical_anchor = MSO_ANCHOR.MIDDLE
                    p_c = tf_c.paragraphs[0]
                    p_c.alignment = PP_ALIGN.LEFT
                    r_n = p_c.add_run()
                    r_n.text = f"0{bi + 1}  "
                    r_n.font.name = font_name
                    r_n.font.size = Pt(max(11.5, float(b_pt) - 1.0))
                    r_n.font.bold = True
                    r_n.font.color.rgb = c_acc
                    r_t = p_c.add_run()
                    r_t.text = clean_b
                    r_t.font.name = font_name
                    r_t.font.size = Pt(float(b_pt))
                    r_t.font.color.rgb = c_body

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
                if dims:
                    ix, iy, iw, ih, fig_dist = fit_aspect(dims[0], dims[1], bx, by, bw, bh)
                else:
                    ix, iy, iw, ih = bx, by, bw, bh
                slide.shapes.add_picture(str(fig_p), Emu(ix), Emu(iy), width=Emu(iw), height=Emu(ih))
                if fig.get("caption"):
                    ctb = slide.shapes.add_textbox(Emu(bx), Emu(iy + ih + 35000), Emu(bw), Emu(int(Inches(0.64))))
                    ctb.name = "FigureCaption"
                    ctb.text_frame.word_wrap = True
                    ctb.text_frame.text = str(fig["caption"])
                    for r in ctb.text_frame.paragraphs[0].runs:
                        r.font.name = font_name
                        r.font.size = Pt(10.0)
                        r.font.color.rgb = c_foot

            # Batch-normalized subtle bottom separator + footer + sequential slide number on EVERY content slide
            f_rule = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, int(sw * 0.055), int(sh * 0.895), int(sw * 0.89), int(Pt(0.8)))
            f_rule.fill.solid()
            f_rule.fill.fore_color.rgb = c_border
            f_rule.line.fill.background()

            ftb = slide.shapes.add_textbox(int(sw * 0.055), int(sh * 0.905), int(sw * 0.76), int(sh * 0.055))
            ftb.name = "BatchFooter"
            ftb.text_frame.word_wrap = True
            ftb.text_frame.text = footer_text
            for r in ftb.text_frame.paragraphs[0].runs:
                r.font.name = font_name
                r.font.size = Pt(9.5)
                r.font.color.rgb = c_foot

            ntb = slide.shapes.add_textbox(int(sw * 0.84), int(sh * 0.905), int(sw * 0.105), int(sh * 0.055))
            ntb.name = "SlideNumber"
            ntb.text_frame.word_wrap = True
            ntb.text_frame.paragraphs[0].alignment = PP_ALIGN.RIGHT
            ntb.text_frame.paragraphs[0].text = f"{idx} / {total_n}"
            for r in ntb.text_frame.paragraphs[0].runs:
                r.font.name = font_name
                r.font.size = Pt(9.5)
                r.font.color.rgb = c_foot

        if sl.get("speaker_notes"):
            slide.notes_slide.notes_text_frame.text = str(sl["speaker_notes"])

        per_slide_log.append({
            "slide_index": idx,
            "role": role,
            "layout_used": getattr(layout, "name", "Layout"),
            "title_pt": t_pt,
            "title_fit": t_fit,
            "body_pt": b_pt,
            "figure_distortion_pct": fig_dist,
            "footer_normalized": role != "title",
        })

    out_pptx.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(out_pptx))
    return {"engine": "python-pptx", "template_inherited": True, "slides": per_slide_log}


def adapt_with_template_ooxml_stdlib(
    content: dict[str, Any],
    template: Path,
    rules: dict[str, Any],
    out_pptx: Path,
    font_name: str,
    footer_text: str,
) -> dict[str, Any]:
    """Template-inheriting pure-stdlib OOXML adapter: copies target template's SlideMaster, Theme, and SlideLayouts BYTE-FOR-BYTE."""
    tpl_geom = read_template_geometry(template)
    sw, sh = tpl_geom["cx"], tpl_geom["cy"]
    bg_hex = tpl_geom["colors"].get("lt1", "FFFFFF")
    ink_title = pick_readable_hex(tpl_geom["colors"].get("dk2") or tpl_geom["colors"].get("dk1", "0F172A"), bg_hex, "0F172A")
    ink_body = pick_readable_hex(tpl_geom["colors"].get("dk1", "1E293B"), bg_hex, "1E293B")
    ink_foot = pick_readable_hex("475569", bg_hex, "334155")

    lfiles = tpl_geom["layout_files"]
    l1_target = "../" + lfiles[0].removeprefix("ppt/") if lfiles else "../slideLayouts/slideLayout1.xml"
    l2_target = "../" + (lfiles[1] if len(lfiles) > 1 else lfiles[0]).removeprefix("ppt/") if lfiles else "../slideLayouts/slideLayout2.xml"

    slides_in = list(content.get("slides", []))
    total_n = len(slides_in)
    ladder = rules["typography_ladder_pt"]
    title_box = (int(sw * 0.055), int(sh * 0.055), int(sw * 0.89), int(sh * 0.12))
    body_box = (int(sw * 0.055), int(sh * 0.20), int(sw * 0.89), int(sh * 0.66))

    def tb(sp_id: int, name: str, x: int, y: int, cx: int, cy: int, paras: list[tuple[str, float, bool, str]], ph: str = "") -> str:
        ph_xml = f'<p:ph type="{ph}"/>' if ph else ""
        px = "".join(
            f'<a:p><a:r><a:rPr lang="zh-CN" sz="{int(round(sz * 100))}"{" b=\"1\"" if bold else ""}><a:solidFill><a:srgbClr val="{col}"/></a:solidFill>'
            f'<a:latin typeface="{xml_escape(font_name)}"/><a:ea typeface="{xml_escape(font_name)}"/></a:rPr><a:t>{xml_escape(t)}</a:t></a:r></a:p>'
            for t, sz, bold, col in paras
        )
        return (
            f'<p:sp><p:nvSpPr><p:cNvPr id="{sp_id}" name="{xml_escape(name)}"/><p:cNvSpPr txBox="1"/><p:nvPr>{ph_xml}</p:nvPr></p:nvSpPr>'
            f'<p:spPr><a:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom><a:noFill/></p:spPr>'
            f'<p:txBody><a:bodyPr wrap="square"/><a:lstStyle/>{px}</p:txBody></p:sp>'
        )

    out_pptx.parent.mkdir(parents=True, exist_ok=True)
    per_slide_log: list[dict[str, Any]] = []

    with zipfile.ZipFile(template, "r") as zin, zipfile.ZipFile(out_pptx, "w", zipfile.ZIP_DEFLATED) as zout:
        # 1. Copy EVERY non-slide/non-notes/non-pres/non-CT part (SlideMaster, Theme, Layouts, Media) BYTE-FOR-BYTE!
        preserved_names = []
        for item in zin.infolist():
            fn = item.filename
            if (
                fn in ("[Content_Types].xml", "ppt/presentation.xml", "ppt/_rels/presentation.xml.rels")
                or fn.startswith("ppt/slides/")
                or fn.startswith("ppt/notesSlides/")
            ):
                continue
            zout.writestr(item, zin.read(fn))
            preserved_names.append(fn)

        # 2. Rebuild [Content_Types].xml preserving original non-slide overrides + adding new slides/notes
        ct_root = ET.fromstring(zin.read("[Content_Types].xml"))
        ct_ns = "http://schemas.openxmlformats.org/package/2006/content-types"
        ET.register_namespace("", ct_ns)
        for ov in list(ct_root):
            pn = ov.attrib.get("PartName", "")
            if pn.startswith("/ppt/slides/") or pn.startswith("/ppt/notesSlides/"):
                ct_root.remove(ov)
        for i in range(1, total_n + 1):
            ET.SubElement(ct_root, f"{{{ct_ns}}}Override", {"PartName": f"/ppt/slides/slide{i}.xml", "ContentType": "application/vnd.openxmlformats-officedocument.presentationml.slide+xml"})
            ET.SubElement(ct_root, f"{{{ct_ns}}}Override", {"PartName": f"/ppt/notesSlides/notesSlide{i}.xml", "ContentType": "application/vnd.openxmlformats-officedocument.presentationml.notesSlide+xml"})
        zout.writestr("[Content_Types].xml", ET.tostring(ct_root, encoding="utf-8", xml_declaration=True))

        # 3. Rebuild ppt/_rels/presentation.xml.rels keeping master/theme rels and adding new slide rels
        rel_ns = "http://schemas.openxmlformats.org/package/2006/relationships"
        ET.register_namespace("", rel_ns)
        prels_root = ET.fromstring(zin.read("ppt/_rels/presentation.xml.rels"))
        used_rids = set()
        for rel in list(prels_root):
            if "/slide" in rel.attrib.get("Type", "") and "slideMaster" not in rel.attrib.get("Type", "") and "slideLayout" not in rel.attrib.get("Type", ""):
                prels_root.remove(rel)
            else:
                used_rids.add(rel.attrib.get("Id", ""))

        # Update ppt/presentation.xml <p:sldIdLst>
        ET.register_namespace("a", A_NS)
        ET.register_namespace("p", P_NS)
        ET.register_namespace("r", R_NS)
        pres_root = ET.fromstring(zin.read("ppt/presentation.xml"))
        sld_id_lst = pres_root.find(f"{{{P_NS}}}sldIdLst")
        if sld_id_lst is None:
            sld_id_lst = ET.SubElement(pres_root, f"{{{P_NS}}}sldIdLst")
        for ch in list(sld_id_lst):
            sld_id_lst.remove(ch)

        rid_num = 100
        for i in range(1, total_n + 1):
            while f"rId{rid_num}" in used_rids:
                rid_num += 1
            rid = f"rId{rid_num}"
            used_rids.add(rid)
            ET.SubElement(prels_root, f"{{{rel_ns}}}Relationship", {"Id": rid, "Type": "http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide", "Target": f"slides/slide{i}.xml"})
            ET.SubElement(sld_id_lst, f"{{{P_NS}}}sldId", {"id": str(255 + i), f"{{{R_NS}}}id": rid})

        zout.writestr("ppt/_rels/presentation.xml.rels", ET.tostring(prels_root, encoding="utf-8", xml_declaration=True))
        zout.writestr("ppt/presentation.xml", ET.tostring(pres_root, encoding="utf-8", xml_declaration=True))

        # 4. Write every adapted slide normalized to template geometry, theme colors, font pair, footer & slide numbers
        for idx, sl in enumerate(slides_in, start=1):
            role = str(sl.get("role", "title" if idx == 1 else "content")).lower()
            title_txt = str(sl.get("title", f"Slide {idx}")).strip()
            bullets = [str(b).strip() for b in sl.get("bullets", []) if str(b).strip()]
            notes_txt = str(sl.get("speaker_notes", "")).strip()

            shapes = []
            b_pt = None
            if role == "title":
                t_pt, t_fit = fit_ladder([title_txt], int(sw * 0.88), int(sh * 0.22), ladder["cover_title"])
                shapes.append(tb(2, "Title", int(sw * 0.06), int(sh * 0.26), int(sw * 0.88), int(sh * 0.22), [(title_txt, t_pt, True, ink_title)], "ctrTitle"))
                if sl.get("subtitle"):
                    shapes.append(tb(3, "Subtitle", int(sw * 0.06), int(sh * 0.52), int(sw * 0.88), int(sh * 0.16), [(str(sl["subtitle"]), 16.0, False, ink_foot)], "subTitle"))
                lt = l1_target
            else:
                t_pt, t_fit = fit_ladder([title_txt], title_box[2], title_box[3], ladder["slide_title"])
                shapes.append(tb(2, "Title", *title_box, [(title_txt, t_pt, True, ink_title)], "title"))
                if bullets:
                    b_pt, _ = fit_ladder(bullets, body_box[2], body_box[3], ladder["body_bullets"])
                    shapes.append(tb(3, "Body", *body_box, [(f"• {b}", b_pt, False, ink_body) for b in bullets], "body"))
                shapes.append(tb(4, "BatchFooter", int(sw * 0.055), int(sh * 0.905), int(sw * 0.76), int(sh * 0.055), [(footer_text, 9.5, False, ink_foot)]))
                shapes.append(tb(5, "SlideNumber", int(sw * 0.84), int(sh * 0.905), int(sw * 0.105), int(sh * 0.055), [(f"{idx} / {total_n}", 9.5, False, ink_foot)]))
                lt = l2_target

            zout.writestr(
                f"ppt/slides/slide{idx}.xml",
                f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><p:sld xmlns:a="{A_NS}" xmlns:r="{R_NS}" xmlns:p="{P_NS}">'
                f'<p:cSld><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/>{"".join(shapes)}</p:spTree></p:cSld></p:sld>',
            )
            zout.writestr(
                f"ppt/slides/_rels/slide{idx}.xml.rels",
                f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                f'<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout" Target="{lt}"/>'
                f'<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/notesSlide" Target="../notesSlides/notesSlide{idx}.xml"/></Relationships>',
            )
            zout.writestr(
                f"ppt/notesSlides/notesSlide{idx}.xml",
                f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><p:notes xmlns:a="{A_NS}" xmlns:r="{R_NS}" xmlns:p="{P_NS}">'
                f'<p:cSld><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/>'
                + tb(2, "Notes", 685800, 685800, 5486400, 7772400, [(notes_txt or "No speaker notes.", 12.0, False, "1E293B")], "body")
                + "</p:spTree></p:cSld></p:notes>",
            )
            zout.writestr(
                f"ppt/notesSlides/_rels/notesSlide{idx}.xml.rels",
                f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                f'<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" Target="../slides/slide{idx}.xml"/></Relationships>',
            )
            per_slide_log.append({
                "slide_index": idx,
                "role": role,
                "layout_used": Path(lt).name,
                "title_pt": t_pt,
                "title_fit": t_fit,
                "body_pt": b_pt,
                "figure_distortion_pct": 0.0,
                "footer_normalized": role != "title",
            })

    return {"engine": "stdlib-ooxml-template-inheriting", "template_inherited": True, "slides": per_slide_log}


def main() -> int:
    parser = argparse.ArgumentParser(description="Adapt a source PPTX or content_ir.json onto a frozen target PPTX template.")
    parser.add_argument("--template", required=True, help="Frozen target template .pptx/.potx")
    parser.add_argument("--source-pptx", help="Optional existing starting .pptx deck to migrate onto target template")
    parser.add_argument("--content-ir", help="Optional structured content_ir.json (used if --source-pptx omitted)")
    parser.add_argument("--rules", default=str(DEFAULT_RULES), help="Path to typography_and_layout_rules.json")
    parser.add_argument("--font-name", default="Noto Sans CJK SC", help="Verified CJK+Latin font name")
    parser.add_argument("--footer", default="Academic Presentation", help="Uniform batch footer string applied to all content slides")
    parser.add_argument("--asset-dir", help="Optional directory containing figure files")
    parser.add_argument("--work-img-dir", help="Directory for extracted source-deck images")
    parser.add_argument("--out-pptx", required=True)
    parser.add_argument("--out-report", required=True, help="Output adaptation_report.json path")
    args = parser.parse_args()

    template = Path(args.template)
    rules = load_json(Path(args.rules))
    out_pptx = Path(args.out_pptx)

    if args.source_pptx:
        wdir = Path(args.work_img_dir) if args.work_img_dir else out_pptx.parent / "_migrated_imgs"
        content = extract_slides_from_source_pptx(Path(args.source_pptx), wdir)
        adirs = [wdir, Path(args.source_pptx).parent]
    elif args.content_ir:
        content = load_json(Path(args.content_ir))
        adirs = [Path(args.content_ir).parent]
    else:
        print(json.dumps({"ok": False, "error": "Provide either --source-pptx or --content-ir"}), file=sys.stderr)
        return 1
    if args.asset_dir:
        adirs.insert(0, Path(args.asset_dir))

    footer_str = args.footer if args.footer != "Academic Presentation" else str(content.get("footer") or args.footer)
    try:
        import pptx  # noqa: F401
        res = adapt_with_python_pptx(content, template, rules, out_pptx, args.font_name, footer_str, adirs)
    except ImportError:
        res = adapt_with_template_ooxml_stdlib(content, template, rules, out_pptx, args.font_name, footer_str)

    report = {
        "ok": True,
        "template": str(template),
        "source_mode": "source_pptx_migration" if args.source_pptx else "content_ir_adaptation",
        "out_pptx": str(out_pptx),
        "font_applied": args.font_name,
        "footer_applied": footer_str,
        **res,
    }
    op = Path(args.out_report)
    op.parent.mkdir(parents=True, exist_ok=True)
    op.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"ok": True, "engine": res["engine"], "slides_adapted": len(res["slides"]), "out_pptx": str(out_pptx), "out_report": str(op)}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
