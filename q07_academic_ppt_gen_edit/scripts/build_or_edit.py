#!/usr/bin/env python3
"""Phase 2 Build / Surgical Edit: Generate, Patch, Snapshot, Diff & Rollback PPTX (academic-ppt-gen-edit-skill)."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import re
import shutil
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any

NS_P = "http://schemas.openxmlformats.org/presentationml/2006/main"
NS_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
NS_C = "http://schemas.openxmlformats.org/drawingml/2006/chart"


def has_cjk(s: str) -> bool:
    return any(0x2E80 <= ord(c) <= 0x9FFF for c in (s or ""))


def hex_to_rgb_tuple(h: str, default: tuple[int, int, int] = (23, 32, 51)) -> tuple[int, int, int]:
    h = (h or "").strip().lstrip("#")
    if len(h) == 6:
        try:
            return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
        except ValueError:
            pass
    return default


def rel_luminance(rgb: tuple[int, int, int]) -> float:
    def ch(v: int) -> float:
        s = v / 255.0
        return s / 12.92 if s <= 0.03928 else ((s + 0.055) / 1.055) ** 2.4

    r, g, b = rgb
    return 0.2126 * ch(r) + 0.7152 * ch(g) + 0.0722 * ch(b)


def contrast_ratio(c1: tuple[int, int, int], c2: tuple[int, int, int]) -> float:
    l1, l2 = rel_luminance(c1), rel_luminance(c2)
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


def open_presentation_or_potx(path: Path) -> Any:
    """Open .pptx or .potx seamlessly via python-pptx (patches .potx content type in memory)."""
    from pptx import Presentation  # type: ignore

    if path.suffix.lower() != ".potx":
        return Presentation(str(path))
    buf = io.BytesIO()
    with zipfile.ZipFile(path, "r") as zin, zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "[Content_Types].xml":
                txt = data.decode("utf-8", errors="replace")
                txt = txt.replace(
                    "application/vnd.openxmlformats-officedocument.presentationml.template.main+xml",
                    "application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml",
                )
                data = txt.encode("utf-8")
            zout.writestr(item, data)
    buf.seek(0)
    return Presentation(buf)


def canonical_master_sha256(path: Path) -> str:
    """Canonical SHA-256 of slideMasters + their linked theme (invariant across .potx & notesMaster creation)."""
    h = hashlib.sha256()
    with zipfile.ZipFile(path, "r") as zf:
        masters = sorted(n for n in zf.namelist() if n.startswith("ppt/slideMasters/") and n.endswith(".xml"))
        themes: set[str] = set()
        for mp in masters:
            base = mp.rsplit("/", 1)[-1]
            rp = f"ppt/slideMasters/_rels/{base}.rels"
            if rp in zf.namelist():
                try:
                    rroot = ET.fromstring(zf.read(rp))
                    for rel in rroot.findall(f"{{{NS_REL}}}Relationship"):
                        if "theme" in rel.attrib.get("Type", ""):
                            tgt = rel.attrib.get("Target", "")
                            res = ("ppt/" + tgt[3:]) if tgt.startswith("../") else tgt.lstrip("/")
                            if res in zf.namelist():
                                themes.add(res)
                except Exception:
                    pass
        if not themes and "ppt/theme/theme1.xml" in zf.namelist():
            themes.add("ppt/theme/theme1.xml")
        for p in masters + sorted(themes):
            raw = zf.read(p)
            try:
                canon = ET.canonicalize(raw, strip_text=True).encode("utf-8")
            except Exception:
                canon = raw
            h.update(p.encode("utf-8") + b"\x00" + canon + b"\x00")
    return h.hexdigest()


def ordered_slide_parts(zf: zipfile.ZipFile) -> list[str]:
    """Return slide XML part paths in true presentation sldIdLst order."""
    if "ppt/presentation.xml" not in zf.namelist():
        return sorted(n for n in zf.namelist() if re.match(r"^ppt/slides/slide\d+\.xml$", n))
    pres_root = ET.fromstring(zf.read("ppt/presentation.xml"))
    rels_map: dict[str, str] = {}
    if "ppt/_rels/presentation.xml.rels" in zf.namelist():
        rroot = ET.fromstring(zf.read("ppt/_rels/presentation.xml.rels"))
        for rel in rroot.findall(f"{{{NS_REL}}}Relationship"):
            rid = rel.attrib.get("Id", "")
            tgt = rel.attrib.get("Target", "").lstrip("/")
            if tgt.startswith("../"):
                tgt = tgt.replace("../", "", 1)
            if not tgt.startswith("ppt/"):
                tgt = "ppt/" + tgt
            rels_map[rid] = tgt
    out: list[str] = []
    for sld_id in pres_root.findall(f".//{{{NS_P}}}sldIdLst/{{{NS_P}}}sldId"):
        rid = sld_id.attrib.get(f"{{{NS_R}}}id", "")
        tgt = rels_map.get(rid, "")
        if tgt and tgt in zf.namelist():
            out.append(tgt)
    if not out:
        out = sorted(
            (n for n in zf.namelist() if re.match(r"^ppt/slides/slide\d+\.xml$", n)),
            key=lambda s: int(re.search(r"(\d+)\.xml$", s).group(1)),  # type: ignore[union-attr]
        )
    return out


def slide_rels_map(zf: zipfile.ZipFile, slide_part: str) -> dict[str, tuple[str, str]]:
    """Map rId -> (rel_type, resolved_zip_path) for a slide part."""
    base = slide_part.rsplit("/", 1)[-1]
    rels_path = f"ppt/slides/_rels/{base}.rels"
    out: dict[str, tuple[str, str]] = {}
    if rels_path not in zf.namelist():
        return out
    rroot = ET.fromstring(zf.read(rels_path))
    for rel in rroot.findall(f"{{{NS_REL}}}Relationship"):
        rid = rel.attrib.get("Id", "")
        rtype = rel.attrib.get("Type", "")
        tgt = rel.attrib.get("Target", "")
        if tgt.startswith("../"):
            resolved = "ppt/" + tgt[3:]
        elif tgt.startswith("/"):
            resolved = tgt.lstrip("/")
        else:
            resolved = "ppt/slides/" + tgt
        out[rid] = (rtype, resolved)
    return out


def extract_xml_all_text(xml_bytes: bytes) -> dict[str, Any]:
    """Extract text from BOTH <p:sp> shapes AND <a:tbl> native tables."""
    root = ET.fromstring(xml_bytes)
    shape_texts: list[str] = []
    table_texts: list[str] = []
    for sp in root.findall(f".//{{{NS_P}}}sp"):
        tx = " ".join(t.text.strip() for t in sp.findall(f".//{{{NS_A}}}t") if t.text and t.text.strip())
        if tx:
            shape_texts.append(tx)
    tables = root.findall(f".//{{{NS_A}}}tbl")
    for tbl in tables:
        cells = []
        for tc in tbl.findall(f".//{{{NS_A}}}tc"):
            ct = " ".join(t.text.strip() for t in tc.findall(f".//{{{NS_A}}}t") if t.text and t.text.strip())
            if ct:
                cells.append(ct)
        if cells:
            table_texts.append(" | ".join(cells))
    pics = root.findall(f".//{{{NS_P}}}pic")
    charts = root.findall(f".//{{{NS_C}}}chart")
    full = "\n".join(shape_texts + table_texts)
    return {
        "shape_texts": shape_texts,
        "table_texts": table_texts,
        "table_count": len(tables),
        "pic_count": len(pics),
        "chart_count": len(charts),
        "full_text": full,
    }


def extract_notes_text(zf: zipfile.ZipFile, slide_part: str) -> str:
    rels = slide_rels_map(zf, slide_part)
    for _, (rtype, target) in rels.items():
        if "notesSlide" in rtype and target in zf.namelist():
            root = ET.fromstring(zf.read(target))
            txs = []
            for sp in root.findall(f".//{{{NS_P}}}sp"):
                # Skip slide number placeholder in notes
                ph = sp.find(f".//{{{NS_P}}}ph")
                if ph is not None and ph.attrib.get("type") == "sldNum":
                    continue
                t = " ".join(el.text.strip() for el in sp.findall(f".//{{{NS_A}}}t") if el.text and el.text.strip())
                if t:
                    txs.append(t)
            return "\n".join(txs).strip()
    return ""


def read_theme_and_banner(tpl_path: Path | None) -> dict[str, Any]:
    """Read template slide size, theme palette, fonts, and detect dark top header banner (including inside <p:grpSp>)."""
    info: dict[str, Any] = {
        "slide_width_in": 13.333,
        "slide_height_in": 7.5,
        "accent": "1D4ED8",
        "accent2": "0F766E",
        "ink": "172033",
        "muted": "475569",
        "bg": "FFFFFF",
        "surface": "F8FAFC",
        "border": "CBD5E1",
        "latin_font": "Arial",
        "ea_font": "Noto Sans CJK SC",
        "has_dark_header_banner": False,
        "banner_height_in": 0.0,
        "banner_color": "",
        "title_color": "172033",
    }
    if not tpl_path or not tpl_path.is_file():
        return info
    try:
        prs = open_presentation_or_potx(tpl_path)
        sw = prs.slide_width / 914400.0
        sh = prs.slide_height / 914400.0
        info["slide_width_in"] = round(sw, 3)
        info["slide_height_in"] = round(sh, 3)
    except Exception:
        sw, sh = 13.333, 7.5

    try:
        with zipfile.ZipFile(tpl_path, "r") as zf:
            theme_parts = sorted(n for n in zf.namelist() if n.startswith("ppt/theme/theme") and n.endswith(".xml"))
            scheme_colors: dict[str, str] = {}
            if theme_parts:
                troot = ET.fromstring(zf.read(theme_parts[0]))
                cs = troot.find(f".//{{{NS_A}}}clrScheme")
                if cs is not None:
                    for child in cs:
                        tag = child.tag.split("}", 1)[-1]
                        srgb = child.find(f"{{{NS_A}}}srgbClr")
                        sysclr = child.find(f"{{{NS_A}}}sysClr")
                        if srgb is not None and srgb.attrib.get("val"):
                            scheme_colors[tag] = srgb.attrib["val"].upper()
                        elif sysclr is not None and sysclr.attrib.get("lastClr"):
                            scheme_colors[tag] = sysclr.attrib["lastClr"].upper()
                fs = troot.find(f".//{{{NS_A}}}fontScheme")
                if fs is not None:
                    lat = fs.find(f".//{{{NS_A}}}minorFont/{{{NS_A}}}latin")
                    if lat is not None and lat.attrib.get("typeface") and not lat.attrib["typeface"].startswith("+"):
                        info["latin_font"] = lat.attrib["typeface"]
            if scheme_colors.get("accent1"):
                a1 = scheme_colors["accent1"]
                if contrast_ratio(hex_to_rgb_tuple(a1), (255, 255, 255)) >= 3.0:
                    info["accent"] = a1
            if scheme_colors.get("accent2"):
                a2 = scheme_colors["accent2"]
                if contrast_ratio(hex_to_rgb_tuple(a2), (255, 255, 255)) >= 3.0:
                    info["accent2"] = a2
            if scheme_colors.get("dk1"):
                dk = scheme_colors["dk1"]
                if contrast_ratio(hex_to_rgb_tuple(dk), (255, 255, 255)) >= 4.5:
                    info["ink"] = dk
                    info["title_color"] = dk

            # Scan slideMasters AND slideLayouts (including nested <p:grpSp>) for dark top header banner
            scan_parts = [n for n in zf.namelist() if (n.startswith("ppt/slideMasters/slideMaster") or n.startswith("ppt/slideLayouts/slideLayout")) and n.endswith(".xml")]
            for sp_part in scan_parts:
                sroot = ET.fromstring(zf.read(sp_part))
                for sp in sroot.findall(f".//{{{NS_P}}}sp"):
                    xfrm = sp.find(f".//{{{NS_A}}}xfrm")
                    if xfrm is None:
                        continue
                    off = xfrm.find(f"{{{NS_A}}}off")
                    ext = xfrm.find(f"{{{NS_A}}}ext")
                    if off is None or ext is None:
                        continue
                    y_in = int(off.attrib.get("y", "0")) / 914400.0
                    w_in = int(ext.attrib.get("cx", "0")) / 914400.0
                    h_in = int(ext.attrib.get("cy", "0")) / 914400.0
                    if y_in <= 0.35 and w_in >= sw * 0.65 and 0.45 <= h_in <= 1.75:
                        sfill = sp.find(f".//{{{NS_P}}}spPr/{{{NS_A}}}solidFill")
                        if sfill is not None:
                            col_hex = ""
                            sr = sfill.find(f"{{{NS_A}}}srgbClr")
                            sc = sfill.find(f"{{{NS_A}}}schemeClr")
                            if sr is not None:
                                col_hex = sr.attrib.get("val", "").upper()
                            elif sc is not None:
                                col_hex = scheme_colors.get(sc.attrib.get("val", ""), "")
                            if col_hex and rel_luminance(hex_to_rgb_tuple(col_hex)) < 0.28:
                                info["has_dark_header_banner"] = True
                                info["banner_height_in"] = round(y_in + h_in, 3)
                                info["banner_color"] = col_hex
                                info["title_color"] = "FFFFFF"
                                break
                if info["has_dark_header_banner"]:
                    break
    except Exception:
        pass
    return info


def set_run_font(run: Any, font_latin: str, font_ea: str, size_pt: float, bold: bool = False, color_hex: str = "172033") -> None:
    from pptx.dml.color import RGBColor  # type: ignore
    from pptx.oxml.xmlchemy import OxmlElement  # type: ignore
    from pptx.util import Pt  # type: ignore

    run.font.name = font_latin
    run.font.size = Pt(size_pt)
    run.font.bold = bold
    r, g, b = hex_to_rgb_tuple(color_hex)
    run.font.color.rgb = RGBColor(r, g, b)
    rPr = run._r.get_or_add_rPr()
    for tag, tf in (("a:latin", font_latin), ("a:ea", font_ea)):
        el = rPr.find(f"{{{NS_A}}}{tag.split(':')[1]}")
        if el is None:
            el = OxmlElement(tag)
            rPr.append(el)
        el.set("typeface", tf)


def clear_shape_shadow(shape: Any) -> None:
    from pptx.oxml.xmlchemy import OxmlElement  # type: ignore

    spPr = shape._element.spPr
    if spPr is None:
        return
    for old in list(spPr.findall(f"{{{NS_A}}}effectLst")):
        spPr.remove(old)
    spPr.append(OxmlElement("a:effectLst"))


def place_aspect_locked_image(slide: Any, img_path: Path, left_in: float, top_in: float, max_w_in: float, max_h_in: float) -> Any:
    from pptx.util import Inches  # type: ignore

    w_px, h_px = 1600, 900
    try:
        from PIL import Image  # type: ignore

        with Image.open(img_path) as im:
            w_px, h_px = im.size
    except Exception:
        pass
    aspect = max(0.1, float(w_px) / max(1.0, float(h_px)))
    box_aspect = max_w_in / max(0.1, max_h_in)
    if aspect >= box_aspect:
        w = max_w_in
        h = w / aspect
    else:
        h = max_h_in
        w = h * aspect
    x = left_in + (max_w_in - w) / 2.0
    y = top_in + (max_h_in - h) / 2.0
    return slide.shapes.add_picture(str(img_path), Inches(x), Inches(y), width=Inches(w), height=Inches(h))


def set_slide_notes(slide: Any, notes_text: str) -> None:
    if not notes_text or not notes_text.strip():
        return
    ns = slide.notes_slide
    tf = ns.notes_text_frame
    tf.clear()
    lines = [ln for ln in notes_text.strip().splitlines()]
    for i, ln in enumerate(lines):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.text = ln


def pick_blank_layout(prs: Any) -> Any:
    for lo in prs.slide_layouts:
        if "blank" in (lo.name or "").lower():
            return lo
    # Choose layout with fewest placeholders
    return min(prs.slide_layouts, key=lambda lo: len(lo.placeholders))


def clear_existing_slides(prs: Any) -> None:
    sldIdLst = prs.slides._sldIdLst
    for sldId in list(sldIdLst):
        rId = sldId.rId
        prs.part.drop_rel(rId)
        sldIdLst.remove(sldId)


def add_rect(slide: Any, left: float, top: float, w: float, h: float, fill_hex: str, border_hex: str | None = None, radius: bool = False) -> Any:
    from pptx.dml.color import RGBColor  # type: ignore
    from pptx.enum.shapes import MSO_SHAPE  # type: ignore
    from pptx.util import Inches, Pt  # type: ignore

    st = MSO_SHAPE.ROUNDED_RECTANGLE if radius else MSO_SHAPE.RECTANGLE
    sh = slide.shapes.add_shape(st, Inches(left), Inches(top), Inches(w), Inches(h))
    if radius and len(sh.adjustments) > 0:
        sh.adjustments[0] = 0.04 if h > 0.6 else 0.14
    sh.fill.solid()
    sh.fill.fore_color.rgb = RGBColor(*hex_to_rgb_tuple(fill_hex))
    if border_hex:
        sh.line.color.rgb = RGBColor(*hex_to_rgb_tuple(border_hex))
        sh.line.width = Pt(1.0)
    else:
        sh.line.fill.background()
    clear_shape_shadow(sh)
    return sh


def add_textbox_lines(
    slide: Any,
    left: float,
    top: float,
    w: float,
    h: float,
    lines: list[str],
    font_latin: str,
    font_ea: str,
    size_pt: float,
    color_hex: str,
    bold: bool = False,
    bullet_prefix: str = "",
    space_after_pt: float = 4.0,
    align: Any = None,
) -> Any:
    from pptx.util import Inches, Pt  # type: ignore

    tb = slide.shapes.add_textbox(Inches(left), Inches(top), Inches(w), Inches(h))
    tf = tb.text_frame
    tf.word_wrap = True
    tf.margin_left = Inches(0.05)
    tf.margin_right = Inches(0.05)
    tf.margin_top = Inches(0.03)
    tf.margin_bottom = Inches(0.03)
    for idx, ln in enumerate(lines):
        p = tf.paragraphs[0] if idx == 0 else tf.add_paragraph()
        p.space_after = Pt(space_after_pt)
        if align is not None:
            p.alignment = align
        run = p.add_run()
        run.text = (bullet_prefix + ln) if bullet_prefix else ln
        set_run_font(run, font_latin, font_ea, size_pt, bold=bold, color_hex=color_hex)
    return tb


def add_native_table(
    slide: Any,
    left: float,
    top: float,
    w: float,
    h: float,
    headers: list[str],
    rows: list[list[str]],
    theme: dict[str, Any],
) -> Any:
    from pptx.dml.color import RGBColor  # type: ignore
    from pptx.enum.text import MSO_ANCHOR  # type: ignore
    from pptx.util import Inches  # type: ignore

    ncols = max(len(headers), max((len(r) for r in rows), default=1))
    nrows = (1 if headers else 0) + len(rows)
    if nrows == 0 or ncols == 0:
        return None
    row_h = min(0.52, max(0.34, h / max(1, nrows)))
    compact_h = min(h, row_h * nrows)
    tbl_shape = slide.shapes.add_table(nrows, ncols, Inches(left), Inches(top), Inches(w), Inches(compact_h))
    tbl = tbl_shape.table
    col_w = Inches(w / ncols)
    for c in range(ncols):
        tbl.columns[c].width = col_w
    for r_i in range(nrows):
        tbl.rows[r_i].height = Inches(row_h)

    f_lat, f_ea = theme["latin_font"], theme["ea_font"]
    fs = 11.2 if nrows <= 6 and ncols <= 5 else 9.8
    r_offset = 0
    if headers:
        for c in range(ncols):
            cell = tbl.cell(0, c)
            cell.vertical_anchor = MSO_ANCHOR.MIDDLE
            cell.fill.solid()
            cell.fill.fore_color.rgb = RGBColor(*hex_to_rgb_tuple(theme["accent"]))
            tf = cell.text_frame
            tf.word_wrap = True
            p = tf.paragraphs[0]
            run = p.add_run()
            run.text = str(headers[c]) if c < len(headers) else ""
            set_run_font(run, f_lat, f_ea, fs, bold=True, color_hex="FFFFFF")
        r_offset = 1

    for ri, row in enumerate(rows):
        bg = "FFFFFF" if ri % 2 == 0 else "F1F5F9"
        for c in range(ncols):
            cell = tbl.cell(ri + r_offset, c)
            cell.vertical_anchor = MSO_ANCHOR.MIDDLE
            cell.fill.solid()
            cell.fill.fore_color.rgb = RGBColor(*hex_to_rgb_tuple(bg))
            tf = cell.text_frame
            tf.word_wrap = True
            p = tf.paragraphs[0]
            run = p.add_run()
            run.text = str(row[c]) if c < len(row) else ""
            set_run_font(run, f_lat, f_ea, fs, bold=(c == 0), color_hex=theme["ink"])
    return tbl_shape


def render_cover_slide(prs: Any, meta: dict[str, Any], theme: dict[str, Any], footer_text: str = "") -> Any:
    slide = prs.slides.add_slide(pick_blank_layout(prs))
    sw, sh = theme["slide_width_in"], theme["slide_height_in"]
    f_lat, f_ea = theme["latin_font"], theme["ea_font"]
    acc = theme["accent"]

    if not theme["has_dark_header_banner"]:
        add_rect(slide, 0.0, 0.0, sw, 0.22, acc)
        add_rect(slide, 0.0, sh - 0.14, sw, 0.14, theme["accent2"])

    top_y = max(theme["banner_height_in"] + 0.55, 1.55) if theme["has_dark_header_banner"] else 1.55
    title = str(meta.get("title") or "Academic Research Presentation")
    subtitle = str(meta.get("subtitle") or "")
    authors = str(meta.get("authors") or meta.get("presenter") or "")
    affil = str(meta.get("affiliation") or meta.get("venue") or "")
    date_s = str(meta.get("date") or "")

    add_textbox_lines(slide, 0.75, top_y, sw - 1.5, 1.55, [title], f_lat, f_ea, 30.0 if len(title) < 75 else 25.0, theme["ink"], bold=True)
    if subtitle:
        add_textbox_lines(slide, 0.75, top_y + 1.65, sw - 1.5, 0.9, [subtitle], f_lat, f_ea, 16.5, theme["muted"])
    add_rect(slide, 0.75, top_y + 2.65, 2.2, 0.06, acc)
    meta_lines = [x for x in (authors, affil, date_s) if x]
    if meta_lines:
        add_textbox_lines(slide, 0.75, top_y + 2.9, sw - 1.5, 1.4, meta_lines, f_lat, f_ea, 13.5, theme["muted"], space_after_pt=6.0)
    if meta.get("notes"):
        set_slide_notes(slide, str(meta["notes"]))
    return slide


def render_content_slide(
    prs: Any,
    spec: dict[str, Any],
    theme: dict[str, Any],
    slide_idx: int,
    total_slides: int,
    footer_text: str = "",
) -> Any:
    """Zero-jitter academic content slide supporting takeaway, metrics, bullets, table, figure, and badges."""
    from pptx.enum.text import PP_ALIGN  # type: ignore

    slide = prs.slides.add_slide(pick_blank_layout(prs))
    sw, sh = theme["slide_width_in"], theme["slide_height_in"]
    f_lat, f_ea = theme["latin_font"], theme["ea_font"]
    acc, acc2 = theme["accent"], theme["accent2"]

    title = str(spec.get("title") or f"Slide {slide_idx}")
    takeaway = str(spec.get("takeaway") or spec.get("key_message") or "")
    bullets = [str(b).strip() for b in (spec.get("bullets") or spec.get("points") or []) if str(b).strip()]
    metrics = spec.get("metrics") or spec.get("kpis") or []
    table = spec.get("table")
    fig = spec.get("figure") or spec.get("image")
    badges: list[tuple[str, str]] = []
    if spec.get("is_backup"):
        badges.append(("BACKUP / Q&A", "6D28D9"))
    if spec.get("attribution"):
        at = str(spec["attribution"]).lower()
        badges.append(("This Work" if "this" in at else "Prior Work", acc if "this" in at else "475569"))
    if spec.get("visual_type"):
        vt = str(spec["visual_type"]).lower()
        badges.append(("Experimental Data" if "exp" in vt or "data" in vt else "Schematic", acc2 if "exp" in vt or "data" in vt else "B45309"))
    if spec.get("evidence_strength"):
        ev = str(spec["evidence_strength"]).strip()
        ecol = "15803D" if ev.lower().startswith("h") else ("B45309" if ev.lower().startswith("m") else "6D28D9")
        badges.append((f"Evidence: {ev}", ecol))

    # Fixed header coordinates (0.0 mm jitter across entire deck!)
    if theme["has_dark_header_banner"]:
        title_y = max(0.14, (theme["banner_height_in"] - 0.56) / 2.0)
        title_color = "FFFFFF"
        body_top = max(theme["banner_height_in"] + 0.14, 1.12)
    else:
        add_rect(slide, 0.0, 0.0, sw, 0.09, acc)
        title_y = 0.24
        title_color = theme["ink"]
        add_rect(slide, 0.55, 0.92, sw - 1.10, 0.025, theme["border"])
        body_top = 1.05

    title_w = sw - 1.10 - (len(badges) * 1.65 if badges else 0.0)
    add_textbox_lines(slide, 0.55, title_y, max(5.5, title_w), 0.58, [title], f_lat, f_ea, 21.0 if len(title) < 62 else 18.0, title_color, bold=True)

    # Top-right compact semantic badges
    bx = sw - 0.55
    for blbl, bcol in reversed(badges[:3]):
        bw = min(1.85, max(1.05, len(blbl) * 0.085 + 0.28))
        bx -= bw + 0.08
        bg_b = "FFFFFF" if theme["has_dark_header_banner"] else bcol
        fg_b = bcol if theme["has_dark_header_banner"] else "FFFFFF"
        add_rect(slide, bx, title_y + 0.12, bw, 0.30, bg_b, border_hex=bcol if theme["has_dark_header_banner"] else None, radius=True)
        add_textbox_lines(slide, bx, title_y + 0.13, bw, 0.28, [blbl], f_lat, f_ea, 9.2, fg_b, bold=True, align=PP_ALIGN.CENTER)

    cur_y = body_top
    body_bottom = sh - 0.54

    # Takeaway callout strip
    if takeaway:
        add_rect(slide, 0.55, cur_y, sw - 1.10, 0.44, theme["surface"], border_hex=theme["border"], radius=True)
        add_rect(slide, 0.55, cur_y, 0.08, 0.44, acc)
        add_textbox_lines(slide, 0.72, cur_y + 0.06, sw - 1.38, 0.34, [takeaway], f_lat, f_ea, 12.2, theme["ink"], bold=True)
        cur_y += 0.56

    # KPI / Metrics strip (up to 4 cards)
    if metrics:
        mlist = metrics[:4]
        mw = (sw - 1.10 - (len(mlist) - 1) * 0.16) / len(mlist)
        for mi, m in enumerate(mlist):
            mx = 0.55 + mi * (mw + 0.16)
            val = str(m.get("value") or m.get("metric") or "") if isinstance(m, dict) else str(m)
            lbl = str(m.get("label") or m.get("name") or "") if isinstance(m, dict) else ""
            add_rect(slide, mx, cur_y, mw, 0.82, theme["surface"], border_hex=acc, radius=True)
            add_textbox_lines(slide, mx + 0.08, cur_y + 0.08, mw - 0.16, 0.38, [val], f_lat, f_ea, 18.0, acc, bold=True, align=PP_ALIGN.CENTER)
            add_textbox_lines(slide, mx + 0.08, cur_y + 0.48, mw - 0.16, 0.28, [lbl], f_lat, f_ea, 10.0, theme["muted"], align=PP_ALIGN.CENTER)
        cur_y += 0.96

    avail_h = max(1.6, body_bottom - cur_y)
    usable_w = sw - 1.10

    fig_path: Path | None = None
    fig_caption = ""
    if isinstance(fig, dict) and fig.get("path"):
        p_cand = Path(str(fig["path"]))
        if p_cand.is_file():
            fig_path = p_cand
        fig_caption = str(fig.get("caption") or "")
    elif isinstance(fig, str) and Path(fig).is_file():
        fig_path = Path(fig)

    has_table = isinstance(table, dict) and bool(table.get("headers") or table.get("rows"))
    has_fig = fig_path is not None

    # Proportional layout split: never overlap table + figure + bullets
    if has_fig and (has_table or bullets):
        left_w = usable_w * 0.52
        right_x = 0.55 + left_w + 0.24
        right_w = usable_w - left_w - 0.24
        # Right: aspect-locked figure + caption
        cap_h = 0.38 if fig_caption else 0.0
        add_rect(slide, right_x, cur_y, right_w, avail_h, "FFFFFF", border_hex=theme["border"], radius=True)
        place_aspect_locked_image(slide, fig_path, right_x + 0.10, cur_y + 0.10, right_w - 0.20, avail_h - cap_h - 0.20)
        if fig_caption:
            add_textbox_lines(slide, right_x + 0.10, cur_y + avail_h - cap_h, right_w - 0.20, cap_h, [fig_caption], f_lat, f_ea, 9.5, theme["muted"], align=PP_ALIGN.CENTER)
        # Left: bullets + optional table stacked cleanly
        ly = cur_y
        if bullets:
            bh = avail_h * (0.44 if has_table else 1.0)
            fs_b = 12.5 if len(bullets) <= 4 else 11.2
            add_rect(slide, 0.55, ly, left_w, bh - (0.12 if has_table else 0.0), theme["surface"], border_hex=theme["border"], radius=True)
            add_textbox_lines(slide, 0.68, ly + 0.10, left_w - 0.26, bh - 0.24, bullets[:6], f_lat, f_ea, fs_b, theme["ink"], bullet_prefix="\u2022 ", space_after_pt=5.0)
            ly += bh
        if has_table:
            th = max(1.2, cur_y + avail_h - ly)
            hdrs = [str(x) for x in (table.get("headers") or [])]
            rows = [[str(c) for c in r] for r in (table.get("rows") or [])[:6]]
            add_native_table(slide, 0.55, ly, left_w, th, hdrs, rows, theme)
    elif has_fig:
        cap_h = 0.40 if fig_caption else 0.0
        add_rect(slide, 0.55, cur_y, usable_w, avail_h, "FFFFFF", border_hex=theme["border"], radius=True)
        place_aspect_locked_image(slide, fig_path, 0.70, cur_y + 0.12, usable_w - 0.30, avail_h - cap_h - 0.24)
        if fig_caption:
            add_textbox_lines(slide, 0.70, cur_y + avail_h - cap_h, usable_w - 0.30, cap_h, [fig_caption], f_lat, f_ea, 10.2, theme["muted"], align=PP_ALIGN.CENTER)
    elif has_table:
        ly = cur_y
        if bullets:
            bh = min(1.55, avail_h * 0.36)
            add_rect(slide, 0.55, ly, usable_w, bh - 0.10, theme["surface"], border_hex=theme["border"], radius=True)
            add_textbox_lines(slide, 0.70, ly + 0.08, usable_w - 0.30, bh - 0.22, bullets[:3], f_lat, f_ea, 12.2, theme["ink"], bullet_prefix="\u2022 ", space_after_pt=4.0)
            ly += bh
        hdrs = [str(x) for x in (table.get("headers") or [])]
        rows = [[str(c) for c in r] for r in (table.get("rows") or [])[:8]]
        add_native_table(slide, 0.55, ly, usable_w, max(1.4, cur_y + avail_h - ly), hdrs, rows, theme)
    elif bullets:
        # Dense bullets (>=5) -> clean 2-column structured cards to prevent vertical overflow
        if len(bullets) >= 5:
            mid = (len(bullets) + 1) // 2
            cw = (usable_w - 0.24) / 2.0
            fs_b = 12.6 if len(bullets) <= 8 else 11.4
            for ci, grp in enumerate((bullets[:mid], bullets[mid:])):
                cx = 0.55 + ci * (cw + 0.24)
                add_rect(slide, cx, cur_y, cw, avail_h, theme["surface"], border_hex=theme["border"], radius=True)
                add_textbox_lines(slide, cx + 0.16, cur_y + 0.14, cw - 0.32, avail_h - 0.28, grp, f_lat, f_ea, fs_b, theme["ink"], bullet_prefix="\u2022 ", space_after_pt=7.0)
        else:
            add_rect(slide, 0.55, cur_y, usable_w, avail_h, theme["surface"], border_hex=theme["border"], radius=True)
            add_textbox_lines(slide, 0.75, cur_y + 0.18, usable_w - 0.40, avail_h - 0.36, bullets, f_lat, f_ea, 14.5, theme["ink"], bullet_prefix="\u2022 ", space_after_pt=10.0)

    # Consistent footer & page number (i / N)
    f_y = sh - 0.38
    cit = str(spec.get("citation") or footer_text or "")
    if cit:
        add_textbox_lines(slide, 0.55, f_y, sw - 2.1, 0.28, [cit], f_lat, f_ea, 9.0, theme["muted"])
    add_textbox_lines(slide, sw - 1.45, f_y, 0.90, 0.28, [f"{slide_idx} / {total_slides}"], f_lat, f_ea, 9.2, theme["muted"], bold=True, align=PP_ALIGN.RIGHT)

    # 3-part speaker notes (never verbatim duplicate of bullets)
    notes = spec.get("notes")
    if isinstance(notes, dict):
        parts_n = []
        for k, lbl in (("key_message", "Key Message"), ("evidence", "Evidence & Details"), ("transition", "Transition & Pacing")):
            if notes.get(k):
                parts_n.append(f"{lbl}: {notes[k]}")
        notes = "\n".join(parts_n)
    if notes:
        set_slide_notes(slide, str(notes))
    return slide



def replace_text_across_runs(tf: Any, old: str, new: str) -> int:
    """Replace old -> new even when split across multiple XML runs, preserving first-run formatting."""
    hits = 0
    for p in tf.paragraphs:
        full = "".join(r.text for r in p.runs)
        if old in full:
            updated = full.replace(old, new)
            hits += full.count(old)
            if p.runs:
                p.runs[0].text = updated
                for r in p.runs[1:]:
                    r.text = ""
            else:
                p.text = updated
    return hits


def apply_patch(in_pptx: Path, patch: dict[str, Any], out_pptx: Path, snap_dir: Path | None) -> dict[str, Any]:
    if snap_dir:
        snap_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(in_pptx, snap_dir / "before_patch.pptx")

    prs = open_presentation_or_potx(in_pptx)
    theme = read_theme_and_banner(in_pptx)
    ops = list(patch.get("operations") or patch.get("edits") or [])
    records: list[dict[str, Any]] = []
    touched_slides: set[int] = set()

    for oi, op in enumerate(ops):
        kind = str(op.get("op") or op.get("action") or "").strip().lower()
        s_idx = op.get("slide") or op.get("slide_index")
        rec: dict[str, Any] = {"index": oi, "op": kind, "slide": s_idx, "status": "applied"}

        if kind == "replace_text":
            old_s, new_s = str(op.get("old_text") or op.get("find") or ""), str(op.get("new_text") or op.get("replace") or "")
            total_hits = 0
            target_indices = [int(s_idx)] if s_idx is not None else list(range(1, len(prs.slides) + 1))
            for idx in target_indices:
                if not (1 <= idx <= len(prs.slides)):
                    continue
                sl = prs.slides[idx - 1]
                sh_hits = 0
                for sh in sl.shapes:
                    if sh.has_text_frame:
                        sh_hits += replace_text_across_runs(sh.text_frame, old_s, new_s)
                    if sh.has_table:
                        for row in sh.table.rows:
                            for cell in row.cells:
                                sh_hits += replace_text_across_runs(cell.text_frame, old_s, new_s)
                if sh_hits:
                    touched_slides.add(idx)
                    total_hits += sh_hits
            rec["replacements"] = total_hits
            if total_hits == 0:
                rec["status"] = "not_found"

        elif kind == "update_title" and s_idx is not None and 1 <= int(s_idx) <= len(prs.slides):
            idx = int(s_idx)
            sl = prs.slides[idx - 1]
            new_title = str(op.get("new_title") or op.get("title") or op.get("text") or "")
            target_sh = sl.shapes.title
            if target_sh is None:
                # Top-most text box
                tboxes = [sh for sh in sl.shapes if sh.has_text_frame and sh.text_frame.text.strip()]
                target_sh = min(tboxes, key=lambda s: s.top) if tboxes else None
            if target_sh is not None and target_sh.has_text_frame:
                rec["before"] = target_sh.text_frame.text
                p0 = target_sh.text_frame.paragraphs[0]
                if p0.runs:
                    p0.runs[0].text = new_title
                    for r in p0.runs[1:]:
                        r.text = ""
                else:
                    p0.text = new_title
                rec["after"] = new_title
                touched_slides.add(idx)
            else:
                rec["status"] = "not_found"

        elif kind == "update_bullets" and s_idx is not None and 1 <= int(s_idx) <= len(prs.slides):
            idx = int(s_idx)
            sl = prs.slides[idx - 1]
            bullets = [str(b).strip() for b in (op.get("bullets") or []) if str(b).strip()]
            tboxes = [sh for sh in sl.shapes if sh.has_text_frame and sh != sl.shapes.title]
            # Pick largest non-title text frame
            body_sh = max(tboxes, key=lambda s: s.width * s.height) if tboxes else None
            if body_sh is not None and bullets:
                tf = body_sh.text_frame
                # Capture existing font size & color from first run if any
                fs_pt = 13.5
                col_hex = theme["ink"]
                if tf.paragraphs and tf.paragraphs[0].runs:
                    r0 = tf.paragraphs[0].runs[0]
                    if r0.font.size:
                        fs_pt = r0.font.size.pt
                tf.clear()
                for bi, b in enumerate(bullets):
                    p = tf.paragraphs[0] if bi == 0 else tf.add_paragraph()
                    run = p.add_run()
                    run.text = b if b.startswith("\u2022") else f"\u2022 {b}"
                    set_run_font(run, theme["latin_font"], theme["ea_font"], fs_pt, color_hex=col_hex)
                touched_slides.add(idx)
                rec["bullet_count"] = len(bullets)
            else:
                rec["status"] = "not_found"

        elif kind == "update_notes" and s_idx is not None and 1 <= int(s_idx) <= len(prs.slides):
            idx = int(s_idx)
            sl = prs.slides[idx - 1]
            new_notes = str(op.get("notes") or op.get("text") or "")
            set_slide_notes(sl, new_notes)  # Automatically creates notesSlide if missing!
            touched_slides.add(idx)
            rec["chars"] = len(new_notes)

        elif kind == "update_table" and s_idx is not None and 1 <= int(s_idx) <= len(prs.slides):
            idx = int(s_idx)
            sl = prs.slides[idx - 1]
            t_shapes = [sh for sh in sl.shapes if sh.has_table]
            if t_shapes:
                tbl = t_shapes[int(op.get("table_index", 0))].table
                if "cell" in op:
                    r, c = int(op["cell"]["row"]), int(op["cell"]["col"])
                    val = str(op["cell"]["value"])
                    cell = tbl.cell(r, c)
                    p0 = cell.text_frame.paragraphs[0]
                    if p0.runs:
                        p0.runs[0].text = val
                        for run in p0.runs[1:]:
                            run.text = ""
                    else:
                        p0.text = val
                    touched_slides.add(idx)
                elif "rows" in op:
                    new_rows = op["rows"]
                    start_r = 1 if op.get("keep_header", True) and len(tbl.rows) > len(new_rows) else 0
                    for ri, row_vals in enumerate(new_rows):
                        if ri + start_r >= len(tbl.rows):
                            break
                        for ci, v in enumerate(row_vals):
                            if ci >= len(tbl.columns):
                                break
                            p0 = tbl.cell(ri + start_r, ci).text_frame.paragraphs[0]
                            if p0.runs:
                                p0.runs[0].text = str(v)
                                for run in p0.runs[1:]:
                                    run.text = ""
                            else:
                                p0.text = str(v)
                    touched_slides.add(idx)
            else:
                rec["status"] = "not_found"

        elif kind == "swap_figure" and s_idx is not None and 1 <= int(s_idx) <= len(prs.slides):
            idx = int(s_idx)
            sl = prs.slides[idx - 1]
            img_p = Path(str(op.get("image_path") or op.get("path") or ""))
            pics = [sh for sh in sl.shapes if sh.shape_type == 13]  # PICTURE
            if img_p.is_file() and pics:
                old_pic = pics[int(op.get("figure_index", 0))]
                l_in, t_in = old_pic.left / 914400.0, old_pic.top / 914400.0
                w_in, h_in = old_pic.width / 914400.0, old_pic.height / 914400.0
                old_pic._element.getparent().remove(old_pic._element)
                place_aspect_locked_image(sl, img_p, l_in, t_in, w_in, h_in)
                touched_slides.add(idx)
            elif img_p.is_file():
                place_aspect_locked_image(sl, img_p, 7.2, 1.4, 5.4, 4.8)
                touched_slides.add(idx)
            else:
                rec["status"] = "image_not_found"

        elif kind == "add_slide":
            sl_spec = op.get("slide_spec") or op
            render_content_slide(prs, sl_spec, theme, len(prs.slides) + 1, len(prs.slides) + 1)
            touched_slides.add(len(prs.slides))

        else:
            rec["status"] = "unsupported_or_out_of_range"
        records.append(rec)

    out_pptx.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(out_pptx))
    return {
        "mode": "patch",
        "master_preserved": canonical_master_sha256(in_pptx) == canonical_master_sha256(out_pptx),
        "touched_slides": sorted(touched_slides),
        "slide_count": len(prs.slides),
        "change_records": records,
    }


def diff_decks(before_p: Path, after_p: Path) -> dict[str, Any]:
    with zipfile.ZipFile(before_p, "r") as z1, zipfile.ZipFile(after_p, "r") as z2:
        s1, s2 = ordered_slide_parts(z1), ordered_slide_parts(z2)
        diffs = []
        for i in range(max(len(s1), len(s2))):
            t1 = extract_xml_all_text(z1.read(s1[i]))["full_text"] if i < len(s1) else ""
            t2 = extract_xml_all_text(z2.read(s2[i]))["full_text"] if i < len(s2) else ""
            n1 = extract_notes_text(z1, s1[i]) if i < len(s1) else ""
            n2 = extract_notes_text(z2, s2[i]) if i < len(s2) else ""
            if t1 != t2 or n1 != n2:
                diffs.append({"slide": i + 1, "text_changed": t1 != t2, "notes_changed": n1 != n2})
    return {
        "master_preserved": canonical_master_sha256(before_p) == canonical_master_sha256(after_p),
        "before_slides": len(s1),
        "after_slides": len(s2),
        "changed_slides": diffs,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate or surgically edit Academic PPTX.")
    parser.add_argument("--mode", choices=["generate", "patch", "snapshot", "diff", "rollback"], default="generate")
    parser.add_argument("--spec", help="Deck JSON spec (generate mode)")
    parser.add_argument("--template", help="Optional .pptx/.potx template (generate mode)")
    parser.add_argument("--in-pptx", help="Input .pptx (patch/snapshot/diff)")
    parser.add_argument("--other-pptx", help="Second .pptx (diff mode)")
    parser.add_argument("--patch", help="Patch JSON file (patch mode)")
    parser.add_argument("--snapshot-dir", default="/app/work/snapshots")
    parser.add_argument("--out-pptx", help="Output .pptx path")
    parser.add_argument("--out-changes", help="Optional change_records.json path")
    args = parser.parse_args()

    if args.mode == "snapshot":
        src = Path(args.in_pptx)
        sdir = Path(args.snapshot_dir)
        sdir.mkdir(parents=True, exist_ok=True)
        dst = sdir / f"snapshot_{src.name}"
        shutil.copy2(src, dst)
        print(json.dumps({"ok": True, "mode": "snapshot", "snapshot": str(dst)}, ensure_ascii=False))
        return 0

    if args.mode == "rollback":
        sdir = Path(args.snapshot_dir)
        cand = sdir / "before_patch.pptx"
        if not cand.is_file():
            snaps = sorted(sdir.glob("*.pptx"))
            cand = snaps[-1] if snaps else cand
        shutil.copy2(cand, Path(args.out_pptx))
        print(json.dumps({"ok": True, "mode": "rollback", "restored_from": str(cand), "out_pptx": args.out_pptx}, ensure_ascii=False))
        return 0

    if args.mode == "diff":
        rep = diff_decks(Path(args.in_pptx), Path(args.other_pptx))
        print(json.dumps({"ok": True, **rep}, ensure_ascii=False, indent=2))
        return 0

    if args.mode == "patch":
        patch = json.loads(Path(args.patch).read_text(encoding="utf-8-sig"))
        rep = apply_patch(Path(args.in_pptx), patch, Path(args.out_pptx), Path(args.snapshot_dir))
        if args.out_changes:
            cp = Path(args.out_changes)
            cp.parent.mkdir(parents=True, exist_ok=True)
            cp.write_text(json.dumps(rep, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({"ok": True, "out_pptx": args.out_pptx, **rep}, ensure_ascii=False, indent=2))
        return 0

    # Generate mode
    from pptx import Presentation  # type: ignore
    from pptx.util import Inches  # type: ignore

    spec = json.loads(Path(args.spec).read_text(encoding="utf-8-sig"))
    tpl = Path(args.template) if args.template and Path(args.template).is_file() else None
    if tpl:
        prs = open_presentation_or_potx(tpl)
        theme = read_theme_and_banner(tpl)
        clear_existing_slides(prs)
    else:
        prs = Presentation()
        prs.slide_width = Inches(13.333)
        prs.slide_height = Inches(7.5)
        theme = read_theme_and_banner(None)
    if has_cjk(json.dumps(spec, ensure_ascii=False)):
        theme["ea_font"] = "Noto Sans CJK SC"
    cover = spec.get("cover") or {"title": spec.get("title") or "Academic Presentation"}
    slides_spec = spec.get("slides") or []
    footer = str(spec.get("footer") or cover.get("title") or "")[:90]
    total = 1 + len(slides_spec)
    render_cover_slide(prs, cover, theme, footer)
    for idx, sl in enumerate(slides_spec, start=2):
        render_content_slide(prs, sl, theme, idx, total, footer)
    out_p = Path(args.out_pptx)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(out_p))
    print(json.dumps({"ok": True, "mode": "generate", "out_pptx": str(out_p), "slide_count": total}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
