#!/usr/bin/env python3
"""Compile a grounded paper-to-PPT deck_plan.json into an editable .pptx + evidence_map.json.

Dual-engine CLI tool for paper-to-academic-ppt-skill (Challenge 6):
- Primary engine (Harbor): python-pptx opening the organizer-frozen template .pptx
  directly, preserving slideMaster, slideLayouts, theme colors/fonts, placeholder
  inheritance, aspect-ratio-locked figures, and non-redundant speaker notes.
- Fallback engine (stdlib-only): genuine OpenXML (.pptx ZIP) builder generating valid
  slideMaster, slideLayouts, theme1.xml, slides, and notesSlides so local testing and
  restricted environments run cleanly without crashes.
"""

from __future__ import annotations

import argparse
import json
import math
import struct
import sys
import zipfile
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape as xml_escape

EMU_PER_INCH = 914400
EMU_PER_PT = 12700


def load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def image_dimensions(img_path: Path) -> tuple[int, int] | None:
    """Read PNG/JPEG pixel dimensions with stdlib (or PIL if available)."""
    try:
        from PIL import Image  # type: ignore

        with Image.open(img_path) as im:
            return im.size
    except Exception:
        pass
    data = img_path.read_bytes()
    if data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) >= 24:
        w, h = struct.unpack(">II", data[16:24])
        return w, h
    return None


def fit_aspect_box(img_w: int, img_h: int, box_x: int, box_y: int, box_w: int, box_h: int) -> tuple[int, int, int, int]:
    """Scale image strictly preserving aspect ratio inside bounding box (zero distortion)."""
    if img_w <= 0 or img_h <= 0:
        return box_x, box_y, box_w, box_h
    ratio = min(box_w / img_w, box_h / img_h)
    nw = int(round(img_w * ratio))
    nh = int(round(img_h * ratio))
    nx = box_x + (box_w - nw) // 2
    ny = box_y + (box_h - nh) // 2
    return nx, ny, nw, nh


def choose_font_size(lines: list[str], box_w_emu: int, box_h_emu: int, base_pt: float, min_pt: float = 12.0) -> float:
    """Quantitative CJK+Latin text-box fitter selecting an explainable font size without overflow."""
    w_pt = max(60.0, box_w_emu / EMU_PER_PT - 14.0)
    h_pt = max(36.0, box_h_emu / EMU_PER_PT - 10.0)
    for pt in [base_pt, base_pt - 1.5, base_pt - 3.0, base_pt - 4.5, min_pt]:
        pt = max(min_pt, pt)
        total_lines = 0
        for ln in lines:
            est_w = sum((1.02 if ord(c) >= 0x2E80 else 0.56) for c in ln) * pt
            total_lines += max(1, math.ceil(est_w / w_pt))
        need_h = total_lines * (pt * 1.38) + max(0, len(lines) - 1) * 5.0
        if need_h <= h_pt:
            return round(pt, 1)
    return min_pt


def format_evidence_footer(refs: list[dict[str, Any]]) -> str:
    if not refs:
        return ""
    parts = []
    for r in refs[:3]:
        loc = str(r.get("locator", "")).strip()
        attr = str(r.get("attribution", "this_work")).strip()
        etype = str(r.get("evidence_type", "")).strip()
        tag = f"{loc}"
        if attr == "prior_work":
            tag += " [Prior Work]"
        elif etype == "schematic_diagram":
            tag += " [Schematic]"
        parts.append(tag)
    return "Source: " + " | ".join(p for p in parts if p)


def read_theme_accents(template_path: Path | None) -> tuple[str, str, str]:
    """Read (dk2_primary, accent1, accent2) hex strings from template theme1.xml with WCAG-safe academic fallbacks."""
    dk2, acc1, acc2 = "1B365D", "0072B2", "047857"
    if not template_path or not template_path.exists():
        return dk2, acc1, acc2
    try:
        import xml.etree.ElementTree as ET

        with zipfile.ZipFile(template_path, "r") as zf:
            tf = next((n for n in sorted(zf.namelist()) if n.startswith("ppt/theme/theme") and n.endswith(".xml")), None)
            if tf:
                root = ET.fromstring(zf.read(tf))
                cs = next((e for e in root.iter() if e.tag.endswith("}clrScheme")), None)
                if cs is not None:
                    got: dict[str, str] = {}
                    for ch in cs:
                        cn = ch.tag.split("}", 1)[-1]
                        for c2 in ch:
                            if c2.tag.endswith("}srgbClr") and c2.attrib.get("val"):
                                got[cn] = c2.attrib["val"].upper()
                            elif c2.tag.endswith("}sysClr") and c2.attrib.get("lastClr"):
                                got[cn] = c2.attrib["lastClr"].upper()
                    if got.get("dk2"):
                        dk2 = got["dk2"]
                    if got.get("accent1"):
                        acc1 = got["accent1"]
                    if got.get("accent2"):
                        acc2 = got["accent2"]
    except Exception:
        pass
    return dk2, acc1, acc2


def hex_to_rgb_tuple(hx: str) -> tuple[int, int, int]:
    h = hx.lstrip("#").upper()
    if len(h) != 6:
        return (0x1B, 0x36, 0x5D)
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def build_with_python_pptx(
    plan: dict[str, Any],
    template_path: Path | None,
    out_pptx: Path,
    font_name: str,
    asset_dirs: list[Path],
) -> dict[str, Any]:
    from pptx import Presentation  # type: ignore
    from pptx.dml.color import RGBColor  # type: ignore
    from pptx.enum.shapes import MSO_SHAPE  # type: ignore
    from pptx.enum.text import MSO_ANCHOR, PP_ALIGN  # type: ignore
    from pptx.util import Emu, Inches, Pt  # type: ignore

    dk2_hex, acc1_hex, acc2_hex = read_theme_accents(template_path)
    c_primary = RGBColor(*hex_to_rgb_tuple(dk2_hex))
    c_accent1 = RGBColor(*hex_to_rgb_tuple(acc1_hex))
    c_accent2 = RGBColor(*hex_to_rgb_tuple(acc2_hex))
    c_ink = RGBColor(0x1E, 0x29, 0x3B)
    c_muted = RGBColor(0x47, 0x55, 0x69)
    c_border = RGBColor(0xCB, 0xD5, 0xE1)
    c_card_bg = RGBColor(0xFF, 0xFF, 0xFF)
    c_tint = RGBColor(0xF1, 0xF5, 0xF9)

    prs = Presentation(str(template_path)) if (template_path and template_path.exists()) else Presentation()
    if not template_path:
        prs.slide_width = Inches(13.333)
        prs.slide_height = Inches(7.5)

    # Clear template sample slides while preserving SlideMaster, SlideLayouts, and Theme!
    sld_id_lst = prs.slides._sldIdLst
    for sld_id in list(sld_id_lst):
        rId = sld_id.rId
        prs.part.drop_rel(rId)
        sld_id_lst.remove(sld_id)

    layouts = list(prs.slide_layouts)

    def content_body_phs(ly: Any) -> list[Any]:
        out_phs = []
        for ph in ly.placeholders:
            idx_num = ph.placeholder_format.idx
            ptype = str(ph.placeholder_format.type)
            if idx_num in (0, 10, 11, 12):
                continue
            if any(tok in ptype for tok in ("TITLE", "SUBTITLE", "DATE", "FOOTER", "SLIDE_NUMBER")):
                continue
            out_phs.append(ph)
        return out_phs

    def pick_layout(role: str, has_figure: bool) -> Any:
        if role == "title" and layouts:
            return layouts[0]
        content_layouts = layouts[1:] if len(layouts) > 1 else layouts
        for ly in content_layouts:
            if len(content_body_phs(ly)) >= 1:
                return ly
        return layouts[1] if len(layouts) > 1 else layouts[0]

    def drop_shape(sh_obj: Any) -> None:
        try:
            el = sh_obj._element
            el.getparent().remove(el)
        except Exception:
            pass

    def add_point_cards(slide_obj: Any, items: list[str], x: int, y: int, w: int, h: int, accent_rgb: Any) -> None:
        n = len(items)
        if n <= 0:
            return
        gap = int(Inches(0.13)) if h >= int(Inches(2.6)) else int(Inches(0.08))
        max_card_h = int(Inches(1.40))
        fit_h = max(int(Inches(0.42)), (h - gap * (n - 1)) // n)
        card_h = min(max_card_h, fit_h)
        total_h = card_h * n + gap * (n - 1)
        start_y = y + max(0, (h - total_h) // 4)
        b_pt = choose_font_size(items, w - int(Inches(0.72)), card_h * n, 15.0 if card_h >= int(Inches(0.75)) else 13.0, 11.5)
        for bi, raw_b in enumerate(items):
            cy_i = start_y + bi * (card_h + gap)
            clean_b = raw_b.lstrip("•-– ").strip()
            # Clean white card container
            card = slide_obj.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Emu(x), Emu(cy_i), Emu(w), Emu(card_h))
            card.adjustments[0] = 0.08
            card.fill.solid()
            card.fill.fore_color.rgb = c_card_bg
            card.line.color.rgb = c_border
            card.line.width = Pt(0.85)
            # Left theme accent stripe
            pad_s = min(int(Inches(0.10)), max(int(Inches(0.04)), card_h // 6))
            bar = slide_obj.shapes.add_shape(MSO_SHAPE.RECTANGLE, Emu(x + int(Inches(0.06))), Emu(cy_i + pad_s), Emu(int(Inches(0.06))), Emu(max(int(Inches(0.20)), card_h - 2 * pad_s)))
            bar.fill.solid()
            bar.fill.fore_color.rgb = accent_rgb
            bar.line.fill.background()
            # Index tag + text box
            tb = slide_obj.shapes.add_textbox(Emu(x + int(Inches(0.22))), Emu(cy_i + int(Inches(0.03))), Emu(w - int(Inches(0.32))), Emu(max(int(Inches(0.36)), card_h - int(Inches(0.06)))))
            tf_c = tb.text_frame
            tf_c.word_wrap = True
            tf_c.vertical_anchor = MSO_ANCHOR.MIDDLE
            p_c = tf_c.paragraphs[0]
            p_c.alignment = PP_ALIGN.LEFT
            r_num = p_c.add_run()
            r_num.text = f"0{bi + 1}  "
            r_num.font.name = font_name
            r_num.font.size = Pt(max(11.5, b_pt - 1.0))
            r_num.font.bold = True
            r_num.font.color.rgb = accent_rgb
            r_txt = p_c.add_run()
            r_txt.text = clean_b
            r_txt.font.name = font_name
            r_txt.font.size = Pt(b_pt)
            r_txt.font.color.rgb = c_ink

    def add_kpi_strip(slide_obj: Any, metrics: list[dict[str, Any]], x: int, y: int, w: int, h: int) -> None:
        m_items = metrics[:4]
        k = len(m_items)
        if k <= 0:
            return
        gap = int(Inches(0.16))
        cw = (w - gap * (k - 1)) // k
        palette_cols = [c_accent1, c_accent2, c_primary, RGBColor(0x9A, 0x34, 0x12)]
        for mi, m in enumerate(m_items):
            mx = x + mi * (cw + gap)
            col_m = palette_cols[mi % len(palette_cols)]
            box = slide_obj.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Emu(mx), Emu(y), Emu(cw), Emu(h))
            box.adjustments[0] = 0.10
            box.fill.solid()
            box.fill.fore_color.rgb = c_card_bg
            box.line.color.rgb = c_border
            box.line.width = Pt(0.9)
            top_bar = slide_obj.shapes.add_shape(MSO_SHAPE.RECTANGLE, Emu(mx + int(Inches(0.12))), Emu(y), Emu(cw - int(Inches(0.24))), Emu(int(Inches(0.055))))
            top_bar.fill.solid()
            top_bar.fill.fore_color.rgb = col_m
            top_bar.line.fill.background()
            tb = slide_obj.shapes.add_textbox(Emu(mx + int(Inches(0.12))), Emu(y + int(Inches(0.06))), Emu(cw - int(Inches(0.24))), Emu(h - int(Inches(0.10))))
            tf_m = tb.text_frame
            tf_m.word_wrap = True
            tf_m.vertical_anchor = MSO_ANCHOR.MIDDLE
            p1 = tf_m.paragraphs[0]
            p1.alignment = PP_ALIGN.CENTER
            p1.text = str(m.get("value", ""))
            for r in p1.runs:
                r.font.name = font_name
                r.font.size = Pt(22)
                r.font.bold = True
                r.font.color.rgb = col_m
            lbl_s = str(m.get("label", "")).strip()
            if lbl_s:
                p2 = tf_m.add_paragraph()
                p2.alignment = PP_ALIGN.CENTER
                p2.space_before = Pt(3)
                p2.text = lbl_s
                for r in p2.runs:
                    r.font.name = font_name
                    r.font.size = Pt(11)
                    r.font.bold = True
                    r.font.color.rgb = c_ink
            sub_s = str(m.get("sub", "")).strip()
            if sub_s:
                p3 = tf_m.add_paragraph()
                p3.alignment = PP_ALIGN.CENTER
                p3.text = sub_s
                for r in p3.runs:
                    r.font.name = font_name
                    r.font.size = Pt(9.5)
                    r.font.color.rgb = c_muted

    def add_native_table(slide_obj: Any, tbl_spec: dict[str, Any], x: int, y: int, w: int, h: int) -> int:
        headers = [str(c) for c in tbl_spec.get("headers", [])]
        rows = [[str(c) for c in r] for r in tbl_spec.get("rows", [])]
        if not headers or not rows:
            return 0
        n_rows = 1 + len(rows)
        n_cols = len(headers)
        actual_h = min(h, int(Inches(0.38 * n_rows + 0.08)))
        t_shape = slide_obj.shapes.add_table(n_rows, n_cols, Emu(x), Emu(y), Emu(w), Emu(actual_h))
        tbl = t_shape.table
        row_h = actual_h // n_rows
        for r_obj in tbl.rows:
            r_obj.height = Emu(row_h)
        for ci, htxt in enumerate(headers):
            cell = tbl.cell(0, ci)
            cell.fill.solid()
            cell.fill.fore_color.rgb = c_tint
            cell.vertical_anchor = MSO_ANCHOR.MIDDLE
            p = cell.text_frame.paragraphs[0]
            p.text = htxt
            for r in p.runs:
                r.font.name = font_name
                r.font.size = Pt(11.5)
                r.font.bold = True
                r.font.color.rgb = c_primary
        for ri, row in enumerate(rows, start=1):
            is_ours = any(tok in " ".join(row).lower() for tok in ("this work", "ours", "本文", "sparseattn"))
            bg_c = RGBColor(0xE8, 0xF1, 0xFA) if is_ours else (c_card_bg if ri % 2 == 1 else RGBColor(0xF8, 0xFA, 0xFC))
            for ci in range(n_cols):
                val = row[ci] if ci < len(row) else ""
                cell = tbl.cell(ri, ci)
                cell.fill.solid()
                cell.fill.fore_color.rgb = bg_c
                cell.vertical_anchor = MSO_ANCHOR.MIDDLE
                p = cell.text_frame.paragraphs[0]
                p.text = val
                for r in p.runs:
                    r.font.name = font_name
                    r.font.size = Pt(11.0)
                    r.font.bold = is_ours
                    r.font.color.rgb = c_primary if is_ours else c_ink
        return actual_h

    sw, sh = int(prs.slide_width), int(prs.slide_height)
    slides_meta: list[dict[str, Any]] = []

    for idx, sl in enumerate(plan.get("slides", []), start=1):
        role = str(sl.get("role", "content")).lower()
        fig = sl.get("figure") or {}
        fig_path = None
        if fig.get("path"):
            p = Path(fig["path"])
            if p.exists():
                fig_path = p
            else:
                for d in asset_dirs:
                    if (d / fig["path"]).exists():
                        fig_path = d / fig["path"]
                        break

        layout = pick_layout(role, bool(fig_path))
        slide = prs.slides.add_slide(layout)

        title_txt = str(sl.get("title", f"Slide {idx}")).strip()
        bullets = [str(b).strip() for b in sl.get("bullets", []) if str(b).strip()]
        subtitle_txt = str(sl.get("subtitle", "")).strip()
        metrics = list(sl.get("metrics") or [])
        tbl_spec = sl.get("table") or {}
        takeaway = str(sl.get("takeaway", "")).strip()

        # Populate title placeholder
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
            p0 = tf.paragraphs[0]
            p0.text = title_txt
            p0.alignment = PP_ALIGN.CENTER if role == "title" else PP_ALIGN.LEFT
            t_pt = choose_font_size([title_txt], tw, th, 32.0 if role == "title" else 22.0, 16.0)
            for run in p0.runs:
                run.font.name = font_name
                run.font.size = Pt(t_pt)
                run.font.bold = True
                run.font.color.rgb = c_primary

        # Find body placeholders
        body_phs = [ph for ph in slide.placeholders if ph != slide.shapes.title and ph.placeholder_format.idx not in (10, 11, 12)]
        if role == "title":
            # Crisp academic accent bar strictly centered between cover title & subtitle + bottom ribbon
            accent_bar = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, int(sw * 0.41), int(sh * 0.515), int(sw * 0.18), int(Inches(0.055)))
            accent_bar.fill.solid()
            accent_bar.fill.fore_color.rgb = c_accent1
            accent_bar.line.fill.background()
            bot_bar = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, int(sh - Inches(0.10)), sw, int(Inches(0.10)))
            bot_bar.fill.solid()
            bot_bar.fill.fore_color.rgb = c_primary
            bot_bar.line.fill.background()
            if body_phs and subtitle_txt:
                sub_sh = body_phs[0]
                sub_sh.left = int(sw * 0.10)
                sub_sh.top = int(sh * 0.555)
                sub_sh.width = int(sw * 0.80)
                sub_sh.height = int(sh * 0.18)
                tf = sub_sh.text_frame
                tf.word_wrap = True
                tf.clear()
                tf.paragraphs[0].alignment = PP_ALIGN.CENTER
                tf.paragraphs[0].text = subtitle_txt
                for run in tf.paragraphs[0].runs:
                    run.font.name = font_name
                    run.font.size = Pt(16)
                    run.font.color.rgb = c_muted
        else:
            # Clean title divider rule with bold theme lead segment
            rule_bg = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, int(sw * 0.055), int(sh * 0.165), int(sw * 0.89), int(Pt(1.5)))
            rule_bg.fill.solid()
            rule_bg.fill.fore_color.rgb = c_border
            rule_bg.line.fill.background()
            rule_hi = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, int(sw * 0.055), int(sh * 0.163), int(sw * 0.16), int(Pt(3.0)))
            rule_hi.fill.solid()
            rule_hi.fill.fore_color.rgb = c_accent1
            rule_hi.line.fill.background()

            # Remove unused layout body placeholders cleanly so structured cards/figures never collide with ghost boxes
            for ph_u in body_phs:
                drop_shape(ph_u)

            content_y = int(sh * 0.195)
            content_bottom = int(sh * 0.875)

            if takeaway:
                tk_h = int(sh * 0.095)
                tk_box = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, int(sw * 0.055), Emu(content_y), int(sw * 0.89), Emu(tk_h))
                tk_box.adjustments[0] = 0.12
                tk_box.fill.solid()
                tk_box.fill.fore_color.rgb = RGBColor(0xEF, 0xF6, 0xFF)
                tk_box.line.color.rgb = c_accent1
                tk_box.line.width = Pt(0.85)
                tk_tb = slide.shapes.add_textbox(int(sw * 0.070), Emu(content_y + int(Inches(0.05))), int(sw * 0.86), Emu(tk_h - int(Inches(0.10))))
                tk_tf = tk_tb.text_frame
                tk_tf.word_wrap = True
                tk_tf.vertical_anchor = MSO_ANCHOR.MIDDLE
                tk_tf.paragraphs[0].text = takeaway
                for r in tk_tf.paragraphs[0].runs:
                    r.font.name = font_name
                    r.font.size = Pt(13.0)
                    r.font.bold = True
                    r.font.color.rgb = c_primary
                content_y += tk_h + int(Inches(0.14))

            if metrics:
                kpi_h = int(sh * 0.165)
                add_kpi_strip(slide, metrics, int(sw * 0.055), content_y, int(sw * 0.89), kpi_h)
                content_y += kpi_h + int(Inches(0.14))

            avail_h = max(int(Inches(1.8)), content_bottom - content_y)
            has_img = bool(fig_path and fig_path.suffix.lower() in (".png", ".jpg", ".jpeg"))
            has_tbl = bool(tbl_spec.get("headers") and tbl_spec.get("rows"))

            if has_img:
                # Left structured cards + Right framed figure panel
                if bullets:
                    add_point_cards(slide, bullets, int(sw * 0.055), content_y, int(sw * 0.435), avail_h, c_accent1)
                fx, fy, fw, fh = int(sw * 0.515), content_y, int(sw * 0.43), avail_h
                frame = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Emu(fx), Emu(fy), Emu(fw), Emu(fh))
                frame.adjustments[0] = 0.04
                frame.fill.solid()
                frame.fill.fore_color.rgb = c_card_bg
                frame.line.color.rgb = c_border
                frame.line.width = Pt(0.85)
                pad_f = int(Inches(0.12))
                cap = str(fig.get("caption", "")).strip()
                cap_reserve = int(Inches(0.68)) if cap else 0
                bx, by, bw, bh = fx + pad_f, fy + pad_f, fw - 2 * pad_f, max(int(Inches(1.2)), fh - 2 * pad_f - cap_reserve)
                dims = image_dimensions(fig_path)  # type: ignore[arg-type]
                if dims:
                    ix, iy, iw, ih = fit_aspect_box(dims[0], dims[1], bx, by, bw, bh)
                else:
                    ix, iy, iw, ih = bx, by, bw, bh
                slide.shapes.add_picture(str(fig_path), Emu(ix), Emu(iy), width=Emu(iw), height=Emu(ih))
                if cap:
                    ctb = slide.shapes.add_textbox(Emu(bx), Emu(iy + ih + 35000), Emu(bw), Emu(int(Inches(0.64))))
                    ctf = ctb.text_frame
                    ctf.word_wrap = True
                    ctf.paragraphs[0].text = cap
                    for run in ctf.paragraphs[0].runs:
                        run.font.name = font_name
                        run.font.size = Pt(10.0)
                        run.font.color.rgb = c_muted
            elif has_tbl:
                tbl_max_h = min(int(avail_h * 0.46), int(Inches(1.85))) if bullets else avail_h
                used_tbl_h = add_native_table(slide, tbl_spec, int(sw * 0.055), content_y, int(sw * 0.89), tbl_max_h)
                if bullets:
                    rem_y = content_y + used_tbl_h + int(Inches(0.16))
                    rem_h = max(int(Inches(1.25)), content_bottom - rem_y)
                    add_point_cards(slide, bullets, int(sw * 0.055), rem_y, int(sw * 0.89), rem_h, c_accent2)
            elif bullets:
                add_point_cards(slide, bullets, int(sw * 0.055), content_y, int(sw * 0.89), avail_h, c_accent1)

        # Evidence citation footer + subtle bottom slide number
        ev_footer = format_evidence_footer(sl.get("evidence_refs", []))
        if ev_footer and role != "title":
            ftb = slide.shapes.add_textbox(int(sw * 0.055), int(sh * 0.905), int(sw * 0.80), int(sh * 0.06))
            ftf = ftb.text_frame
            ftf.word_wrap = True
            ftf.paragraphs[0].text = ev_footer
            for run in ftf.paragraphs[0].runs:
                run.font.name = font_name
                run.font.size = Pt(9.5)
                run.font.color.rgb = c_muted
        if role != "title":
            ntb = slide.shapes.add_textbox(int(sw * 0.865), int(sh * 0.905), int(sw * 0.08), int(sh * 0.06))
            ntf = ntb.text_frame
            ntf.paragraphs[0].alignment = PP_ALIGN.RIGHT
            ntf.paragraphs[0].text = f"{idx} / {len(plan.get('slides', []))}"
            for run in ntf.paragraphs[0].runs:
                run.font.name = font_name
                run.font.size = Pt(9.5)
                run.font.color.rgb = c_muted

        # Speaker notes (non-redundant 3-part notes)
        notes_txt = str(sl.get("speaker_notes", "")).strip()
        if notes_txt:
            ns = slide.notes_slide
            ns.notes_text_frame.text = notes_txt

        slides_meta.append({
            "slide_index": idx,
            "role": role,
            "layout_name": getattr(layout, "name", "Layout"),
            "title": title_txt,
            "bullet_count": len(bullets),
            "figure_inserted": str(fig_path) if fig_path else None,
            "evidence_refs": sl.get("evidence_refs", []),
            "has_speaker_notes": bool(notes_txt),
        })

    out_pptx.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(out_pptx))
    return {"engine": "python-pptx", "template_used": str(template_path) if template_path else None, "slides": slides_meta}


def build_with_stdlib_ooxml(plan: dict[str, Any], out_pptx: Path, font_name: str) -> dict[str, Any]:
    """Pure-stdlib valid OpenXML (.pptx) generator with real SlideMaster, Layouts, Theme, Slides & Notes."""
    sw, sh = 12192000, 6858000  # 13.333 x 7.5 in (16:9)
    slides_in = list(plan.get("slides", []))
    n_slides = max(1, len(slides_in))

    ct_overrides = [
        '<Override PartName="/ppt/presentation.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"/>',
        '<Override PartName="/ppt/slideMasters/slideMaster1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideMaster+xml"/>',
        '<Override PartName="/ppt/slideLayouts/slideLayout1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideLayout+xml"/>',
        '<Override PartName="/ppt/slideLayouts/slideLayout2.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideLayout+xml"/>',
        '<Override PartName="/ppt/theme/theme1.xml" ContentType="application/vnd.openxmlformats-officedocument.theme+xml"/>',
    ]
    pres_sld_ids = []
    pres_rels = [
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster" Target="slideMasters/slideMaster1.xml"/>',
        '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/theme" Target="theme/theme1.xml"/>',
    ]
    for i in range(1, n_slides + 1):
        ct_overrides.append(f'<Override PartName="/ppt/slides/slide{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/>')
        ct_overrides.append(f'<Override PartName="/ppt/notesSlides/notesSlide{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.notesSlide+xml"/>')
        pres_sld_ids.append(f'<p:sldId id="{255 + i}" r:id="rId{i + 2}"/>')
        pres_rels.append(f'<Relationship Id="rId{i + 2}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" Target="slides/slide{i}.xml"/>')

    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        + "".join(ct_overrides)
        + "</Types>"
    )
    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="ppt/presentation.xml"/>'
        "</Relationships>"
    )
    presentation_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<p:presentation xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
        'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">'
        '<p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rId1"/></p:sldMasterIdLst>'
        f'<p:sldIdLst>{"".join(pres_sld_ids)}</p:sldIdLst>'
        f'<p:sldSz cx="{sw}" cy="{sh}"/>'
        '<p:notesSz cx="6858000" cy="9144000"/>'
        "</p:presentation>"
    )
    presentation_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        + "".join(pres_rels)
        + "</Relationships>"
    )
    theme_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<a:theme xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" name="AcademicClean">'
        '<a:themeElements>'
        '<a:clrScheme name="Academic">'
        '<a:dk1><a:srgbClr val="0F172A"/></a:dk1><a:lt1><a:srgbClr val="FFFFFF"/></a:lt1>'
        '<a:dk2><a:srgbClr val="1E3A5F"/></a:dk2><a:lt2><a:srgbClr val="F8FAFC"/></a:lt2>'
        '<a:accent1><a:srgbClr val="0072B2"/></a:accent1><a:accent2><a:srgbClr val="009E73"/></a:accent2>'
        '<a:accent3><a:srgbClr val="D55E00"/></a:accent3><a:accent4><a:srgbClr val="AA3377"/></a:accent4>'
        '<a:accent5><a:srgbClr val="E69F00"/></a:accent5><a:accent6><a:srgbClr val="56B4E9"/></a:accent6>'
        '<a:hlink><a:srgbClr val="0072B2"/></a:hlink><a:folHlink><a:srgbClr val="6D28D9"/></a:folHlink>'
        '</a:clrScheme>'
        f'<a:fontScheme name="AcademicFont"><a:majorFont><a:latin typeface="{xml_escape(font_name)}"/><a:ea typeface="{xml_escape(font_name)}"/><a:cs typeface="{xml_escape(font_name)}"/></a:majorFont>'
        f'<a:minorFont><a:latin typeface="{xml_escape(font_name)}"/><a:ea typeface="{xml_escape(font_name)}"/><a:cs typeface="{xml_escape(font_name)}"/></a:minorFont></a:fontScheme>'
        '<a:fmtScheme name="Basic"><a:fillStyleLst><a:solidFill><a:schemeClr val="phClr"/></a:solidFill><a:solidFill><a:schemeClr val="phClr"/></a:solidFill><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:fillStyleLst>'
        '<a:lnStyleLst><a:ln w="9525"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln><a:ln w="12700"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln><a:ln w="19050"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln></a:lnStyleLst>'
        '<a:effectStyleLst><a:effectStyle><a:effectLst/></a:effectStyle><a:effectStyle><a:effectLst/></a:effectStyle><a:effectStyle><a:effectLst/></a:effectStyle></a:effectStyleLst>'
        '<a:bgFillStyleLst><a:solidFill><a:schemeClr val="phClr"/></a:solidFill><a:solidFill><a:schemeClr val="phClr"/></a:solidFill><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:bgFillStyleLst></a:fmtScheme>'
        '</a:themeElements></a:theme>'
    )
    slide_master_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<p:sldMaster xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
        'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">'
        '<p:cSld><p:bg><p:bgPr><a:solidFill><a:srgbClr val="FFFFFF"/></a:solidFill><a:effectLst/></p:bgPr></p:bg>'
        '<p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/></p:spTree></p:cSld>'
        '<p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1" accent2="accent2" accent3="accent3" accent4="accent4" accent5="accent5" accent6="accent6" hlink="hlink" folHlink="folHlink"/>'
        '<p:sldLayoutIdLst><p:sldLayoutId id="2147483649" r:id="rId1"/><p:sldLayoutId id="2147483650" r:id="rId2"/></p:sldLayoutIdLst>'
        '</p:sldMaster>'
    )
    slide_master_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout" Target="../slideLayouts/slideLayout1.xml"/>'
        '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout" Target="../slideLayouts/slideLayout2.xml"/>'
        '<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/theme" Target="../theme/theme1.xml"/>'
        "</Relationships>"
    )
    layout_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster" Target="../slideMasters/slideMaster1.xml"/>'
        "</Relationships>"
    )

    def make_layout_xml(name: str, ltype: str) -> str:
        return (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<p:sldLayout xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" type="{ltype}">'
            f'<p:cSld name="{xml_escape(name)}"><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/></p:spTree></p:cSld></p:sldLayout>'
        )

    def make_textbox_xml(sp_id: int, name: str, x: int, y: int, cx: int, cy: int, paras: list[tuple[str, int, bool, str]], ph_type: str = "") -> str:
        ph_xml = f'<p:ph type="{ph_type}"/>' if ph_type else ""
        p_xml = []
        for txt, sz_pt, bold, hex_col in paras:
            b_attr = ' b="1"' if bold else ""
            p_xml.append(
                f'<a:p><a:r><a:rPr lang="zh-CN" sz="{int(sz_pt * 100)}"{b_attr}>'
                f'<a:solidFill><a:srgbClr val="{hex_col}"/></a:solidFill>'
                f'<a:latin typeface="{xml_escape(font_name)}"/><a:ea typeface="{xml_escape(font_name)}"/>'
                f'</a:rPr><a:t>{xml_escape(txt)}</a:t></a:r></a:p>'
            )
        return (
            f'<p:sp><p:nvSpPr><p:cNvPr id="{sp_id}" name="{xml_escape(name)}"/><p:cNvSpPr txBox="1"/><p:nvPr>{ph_xml}</p:nvPr></p:nvSpPr>'
            f'<p:spPr><a:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>'
            f'<a:prstGeom prst="rect"><a:avLst/></a:prstGeom><a:noFill/></p:spPr>'
            f'<p:txBody><a:bodyPr wrap="square"/><a:lstStyle/>{"".join(p_xml)}</p:txBody></p:sp>'
        )

    slides_meta: list[dict[str, Any]] = []
    out_pptx.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out_pptx, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", root_rels)
        zf.writestr("ppt/presentation.xml", presentation_xml)
        zf.writestr("ppt/_rels/presentation.xml.rels", presentation_rels)
        zf.writestr("ppt/theme/theme1.xml", theme_xml)
        zf.writestr("ppt/slideMasters/slideMaster1.xml", slide_master_xml)
        zf.writestr("ppt/slideMasters/_rels/slideMaster1.xml.rels", slide_master_rels)
        zf.writestr("ppt/slideLayouts/slideLayout1.xml", make_layout_xml("Title Slide", "title"))
        zf.writestr("ppt/slideLayouts/_rels/slideLayout1.xml.rels", layout_rels)
        zf.writestr("ppt/slideLayouts/slideLayout2.xml", make_layout_xml("Title and Content", "obj"))
        zf.writestr("ppt/slideLayouts/_rels/slideLayout2.xml.rels", layout_rels)

        for idx, sl in enumerate(slides_in, start=1):
            role = str(sl.get("role", "content")).lower()
            title_txt = str(sl.get("title", f"Slide {idx}")).strip()
            subtitle_txt = str(sl.get("subtitle", "")).strip()
            bullets = [str(b).strip() for b in sl.get("bullets", []) if str(b).strip()]
            notes_txt = str(sl.get("speaker_notes", "")).strip()
            ev_footer = format_evidence_footer(sl.get("evidence_refs", []))

            shapes: list[str] = []
            if role == "title":
                shapes.append(make_textbox_xml(2, "Title", 731520, 1828800, 10728960, 1371600, [(title_txt, 30, True, "0F172A")], ph_type="ctrTitle"))
                if subtitle_txt:
                    shapes.append(make_textbox_xml(3, "Subtitle", 731520, 3429000, 10728960, 1143000, [(subtitle_txt, 16, False, "475569")], ph_type="subTitle"))
                layout_target = "../slideLayouts/slideLayout1.xml"
                layout_name = "Title Slide"
            else:
                t_pt = int(round(choose_font_size([title_txt], 10728960, 822960, 22.0, 16.0)))
                shapes.append(make_textbox_xml(2, "Title", 685800, 365760, 10820400, 822960, [(title_txt, t_pt, True, "0F172A")], ph_type="title"))
                b_pt = int(round(choose_font_size(bullets, 10820400, 4480560, 16.0, 12.0)))
                if bullets:
                    shapes.append(make_textbox_xml(3, "Body", 685800, 1371600, 10820400, 4480560, [(f"• {b}", b_pt, False, "1E293B") for b in bullets], ph_type="body"))
                if ev_footer:
                    shapes.append(make_textbox_xml(4, "EvidenceFooter", 685800, 6172200, 10820400, 457200, [(ev_footer, 10, False, "64748B")]))
                layout_target = "../slideLayouts/slideLayout2.xml"
                layout_name = "Title and Content"

            slide_xml = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<p:sld xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">'
                '<p:cSld><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/>'
                + "".join(shapes)
                + "</p:spTree></p:cSld></p:sld>"
            )
            slide_rels = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                f'<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout" Target="{layout_target}"/>'
                f'<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/notesSlide" Target="../notesSlides/notesSlide{idx}.xml"/>'
                "</Relationships>"
            )
            notes_xml = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<p:notes xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">'
                '<p:cSld><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/>'
                + make_textbox_xml(2, "Notes", 685800, 685800, 5486400, 7772400, [(notes_txt or "No speaker notes.", 12, False, "1E293B")], ph_type="body")
                + "</p:spTree></p:cSld></p:notes>"
            )
            notes_rels = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                f'<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" Target="../slides/slide{idx}.xml"/>'
                "</Relationships>"
            )
            zf.writestr(f"ppt/slides/slide{idx}.xml", slide_xml)
            zf.writestr(f"ppt/slides/_rels/slide{idx}.xml.rels", slide_rels)
            zf.writestr(f"ppt/notesSlides/notesSlide{idx}.xml", notes_xml)
            zf.writestr(f"ppt/notesSlides/_rels/notesSlide{idx}.xml.rels", notes_rels)

            slides_meta.append({
                "slide_index": idx,
                "role": role,
                "layout_name": layout_name,
                "title": title_txt,
                "bullet_count": len(bullets),
                "figure_inserted": None,
                "evidence_refs": sl.get("evidence_refs", []),
                "has_speaker_notes": bool(notes_txt),
            })

    return {"engine": "stdlib-ooxml", "template_used": None, "slides": slides_meta}


def main() -> int:
    parser = argparse.ArgumentParser(description="Compile paper-to-PPT deck_plan.json into editable .pptx and evidence_map.json.")
    parser.add_argument("--plan", required=True, help="Path to deck_plan.json")
    parser.add_argument("--template", help="Optional organizer-frozen template .pptx")
    parser.add_argument("--asset-dir", help="Optional directory containing extracted paper figures")
    parser.add_argument("--font-name", default="Noto Sans CJK SC", help="Verified font name from probe_env_and_case.py")
    parser.add_argument("--out-pptx", required=True, help="Output .pptx path")
    parser.add_argument("--out-evidence", required=True, help="Output evidence_map.json path")
    args = parser.parse_args()

    plan_path = Path(args.plan)
    plan = load_json(plan_path)
    template_path = Path(args.template) if args.template else None
    asset_dirs = [plan_path.parent, Path.cwd()]
    if args.asset_dir:
        asset_dirs.insert(0, Path(args.asset_dir))

    out_pptx = Path(args.out_pptx)
    try:
        import pptx  # noqa: F401
        meta = build_with_python_pptx(plan, template_path, out_pptx, args.font_name, asset_dirs)
    except ImportError:
        meta = build_with_stdlib_ooxml(plan, out_pptx, args.font_name)

    evidence_map = {
        "schema_version": "1.0",
        "deck_title": plan.get("title", ""),
        "source_paper": plan.get("source_paper", ""),
        "engine": meta["engine"],
        "template_used": meta["template_used"],
        "slide_count": len(meta["slides"]),
        "slides": meta["slides"],
    }
    out_ev = Path(args.out_evidence)
    out_ev.parent.mkdir(parents=True, exist_ok=True)
    out_ev.write_text(json.dumps(evidence_map, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(json.dumps({"ok": True, "out_pptx": str(out_pptx), "out_evidence": str(out_ev), "engine": meta["engine"], "slides": len(meta["slides"])}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
