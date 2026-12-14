#!/usr/bin/env python3
"""Whole-deck Template Fidelity, Batch Consistency, WCAG Contrast, Aspect-Ratio & Export Auditor (Challenge 9).

Independently audits the adapted .pptx against the frozen target template .pptx:
1. True Master & Theme Inheritance (SHA-256 fingerprint match on slideMasters/* and theme/*)
2. Whole-Deck Batch Consistency across ALL slides 1..N (title anchor jitter <= 2.0 mm,
   uniform font family across 100% of slides, footer & slide number presence on all content slides)
3. WCAG 2.1 Text Contrast >= 4.5:1 against template background lt1
4. Zero Image Aspect-Ratio Distortion (<= 2.0% on every embedded PNG/JPEG)
5. Zero Text-Box Overflow + Real LibreOffice (soffice) PDF/PNG rendering & page-count parity.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import shutil
import struct
import subprocess
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape as xml_escape

EMU_PER_MM = 36000.0
EMU_PER_PT = 12700.0


def wcag_contrast(h1: str, h2: str) -> float:
    def lum(hx: str) -> float:
        hx = hx.lstrip("#")
        rgb = [int(hx[i : i + 2], 16) / 255.0 for i in (0, 2, 4)]
        lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
        return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]

    l1, l2 = lum(h1), lum(h2)
    return round((max(l1, l2) + 0.05) / (min(l1, l2) + 0.05), 2)


def canonical_xml_hash(raw: bytes) -> str:
    try:
        canon = ET.canonicalize(xml_data=raw.decode("utf-8"), strip_text=True)
        return hashlib.sha256(canon.encode("utf-8")).hexdigest()
    except Exception:
        return hashlib.sha256(raw).hexdigest()


def _ordered_slide_parts(zf: zipfile.ZipFile) -> list[str]:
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


def _resolve_rel_target(target: str) -> str:
    t = (target or "").strip().lstrip("/")
    if t.startswith("../"):
        return "ppt/" + t[3:]
    if not t.startswith("ppt/"):
        return "ppt/slides/" + t
    return t


def master_theme_hashes(pptx_path: Path) -> tuple[dict[str, str], str]:
    hashes = {}
    bg_hex = "FFFFFF"
    with zipfile.ZipFile(pptx_path, "r") as zf:
        for n in sorted(zf.namelist()):
            if (n.startswith("ppt/slideMasters/") or n.startswith("ppt/theme/")) and n.endswith(".xml"):
                raw = zf.read(n)
                hashes[n] = canonical_xml_hash(raw)
                if n.startswith("ppt/theme/"):
                    root = ET.fromstring(raw)
                    lt1 = next((e for e in root.iter() if e.tag.endswith("}lt1")), None)
                    if lt1 is not None:
                        for c in lt1:
                            if c.tag.endswith("}srgbClr") and c.attrib.get("val"):
                                bg_hex = c.attrib["val"].upper()
                            elif c.tag.endswith("}sysClr") and c.attrib.get("lastClr"):
                                bg_hex = c.attrib["lastClr"].upper()
    return hashes, bg_hex


def _master_top_banner_fills(tpl_path: Path) -> list[tuple[int, int, int, int, str]]:
    """Return list of (x, y, cx, cy, fill_hex) for colored top-banner shapes on slideMaster/content layout."""
    banners: list[tuple[int, int, int, int, str]] = []
    with zipfile.ZipFile(tpl_path, "r") as zf:
        names = set(zf.namelist())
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
        for n in sorted(names):
            if not (n.startswith("ppt/slideMasters/") or n.startswith("ppt/slideLayouts/")) or not n.endswith(".xml"):
                continue
            root = ET.fromstring(zf.read(n))
            for sp in root.iter():
                if not sp.tag.endswith("}sp"):
                    continue
                if next((e for e in sp.iter() if e.tag.endswith("}ph")), None) is not None:
                    continue
                xfrm = next((e for e in sp.iter() if e.tag.endswith("}xfrm")), None)
                sp_pr = next((e for e in sp if e.tag.endswith("}spPr")), None)
                if xfrm is None or sp_pr is None:
                    continue
                off = next((e for e in xfrm if e.tag.endswith("}off")), None)
                ext = next((e for e in xfrm if e.tag.endswith("}ext")), None)
                if off is None or ext is None:
                    continue
                sf = next((e for e in sp_pr if e.tag.endswith("}solidFill")), None)
                if sf is None:
                    continue
                hx = None
                for c in sf:
                    if c.tag.endswith("}srgbClr") and c.attrib.get("val"):
                        hx = c.attrib["val"].upper()
                    elif c.tag.endswith("}schemeClr") and c.attrib.get("val"):
                        sv = c.attrib["val"]
                        alias = {"bg1": "lt1", "tx1": "dk1", "bg2": "lt2", "tx2": "dk2"}.get(sv, sv)
                        hx = colors.get(alias)
                if hx:
                    banners.append((
                        int(off.attrib.get("x", 0)),
                        int(off.attrib.get("y", 0)),
                        int(ext.attrib.get("cx", 0)),
                        int(ext.attrib.get("cy", 0)),
                        hx,
                    ))
    return banners


def extract_fill_hex(el: ET.Element, default_hex: str) -> str:
    sp_pr = next((c for c in el if c.tag.endswith("}spPr") or c.tag.endswith("}tcPr")), None)
    if sp_pr is not None:
        sf = next((c for c in sp_pr if c.tag.endswith("}solidFill")), None)
        if sf is not None:
            clr = next((c for c in sf if c.tag.endswith("}srgbClr")), None)
            if clr is not None and clr.attrib.get("val"):
                return clr.attrib["val"].upper()
    return default_hex


def count_source_elements(src_pptx: Path) -> dict[str, int]:
    slides_n = 0
    tables_n = 0
    imgs_n = 0
    notes_n = 0
    with zipfile.ZipFile(src_pptx, "r") as zf:
        names = set(zf.namelist())
        sfiles = _ordered_slide_parts(zf)
        slides_n = len(sfiles)
        for idx, sf in enumerate(sfiles, start=1):
            root = ET.fromstring(zf.read(sf))
            tables_n += sum(1 for el in root.iter() if el.tag.endswith("}tbl"))
            rf = f"ppt/slides/_rels/{Path(sf).name}.rels"
            rels_list = list(ET.fromstring(zf.read(rf))) if rf in names else []
            imgs_n += sum(1 for rel in rels_list if "image" in rel.attrib.get("Type", ""))
            nf = next((_resolve_rel_target(rel.attrib.get("Target", "")) for rel in rels_list if "notesSlide" in rel.attrib.get("Type", "")), f"ppt/notesSlides/notesSlide{idx}.xml")
            if nf in names:
                nroot = ET.fromstring(zf.read(nf))
                ntxt = "".join(t.text or "" for t in nroot.iter() if t.tag.endswith("}t")).strip()
                if ntxt and ntxt != "No speaker notes.":
                    notes_n += 1
    return {"slides": slides_n, "tables": tables_n, "figures": imgs_n, "notes": notes_n}


def find_soffice() -> str | None:
    env_p = os.environ.get("SOFFICE_PATH")
    if env_p and Path(env_p).exists():
        return env_p
    hit = shutil.which("soffice") or shutil.which("libreoffice")
    if hit:
        return hit
    for cand in (
        Path(r"C:\Program Files\LibreOffice\program\soffice.exe"),
        Path(r"C:\Program Files (x86)\LibreOffice\program\soffice.exe"),
    ):
        if cand.exists():
            return str(cand)
    return None


def render_previews(pptx_path: Path, out_pdf: Path | None, out_png_dir: Path | None, slide_summaries: list[dict[str, Any]]) -> dict[str, Any]:
    res: dict[str, Any] = {"soffice_available": False, "preview_mode": "none", "pdf": None, "pngs": [], "limitations": []}
    soffice = find_soffice()
    if soffice and out_pdf:
        res["soffice_available"] = True
        out_pdf.parent.mkdir(parents=True, exist_ok=True)
        import tempfile
        with tempfile.TemporaryDirectory(prefix="lo_prof_") as prof_dir:
            prof_uri = Path(prof_dir).resolve().as_uri()
            p = subprocess.run(
                [soffice, f"-env:UserInstallation={prof_uri}", "--headless", "--convert-to", "pdf", "--outdir", str(out_pdf.parent), str(pptx_path)],
                capture_output=True,
                text=True,
                timeout=120,
            )
        conv = out_pdf.parent / f"{pptx_path.stem}.pdf"
        if p.returncode == 0 and conv.exists():
            if conv.resolve() != out_pdf.resolve():
                shutil.move(str(conv), str(out_pdf))
            res["preview_mode"] = "libreoffice_soffice"
            res["pdf"] = {"path": str(out_pdf), "bytes": out_pdf.stat().st_size}
            if out_png_dir:
                out_png_dir.mkdir(parents=True, exist_ok=True)
                try:
                    import pymupdf  # type: ignore

                    doc = pymupdf.open(str(out_pdf))
                    res["pdf"]["page_count"] = len(doc)
                    for i, pg in enumerate(doc, start=1):
                        pp = out_png_dir / f"slide_{i:02d}.png"
                        pg.get_pixmap(dpi=150, alpha=False).save(str(pp))
                        res["pngs"].append(str(pp))
                    doc.close()
                except Exception:
                    pass
            return res

    res["limitations"].append("LibreOffice (soffice) unavailable in current environment; produced honest OOXML wireframe review preview via PyMuPDF.")
    try:
        import pymupdf  # type: ignore

        if out_pdf:
            out_pdf.parent.mkdir(parents=True, exist_ok=True)
            doc_out = pymupdf.open()
            if out_png_dir:
                out_png_dir.mkdir(parents=True, exist_ok=True)
            for sl in slide_summaries:
                svg = [
                    '<svg xmlns="http://www.w3.org/2000/svg" width="960" height="540" viewBox="0 0 960 540">',
                    '<rect width="960" height="540" fill="#FFFFFF" stroke="#CBD5E1" stroke-width="2"/>',
                    '<rect width="960" height="56" fill="#1E3A5F"/>',
                    f'<text x="26" y="35" font-family="DejaVu Sans, Arial, sans-serif" font-size="18" font-weight="700" fill="#FFFFFF">Slide {sl["slide_index"]}: {xml_escape(sl["title"][:70])}</text>',
                ]
                y = 96
                for para in sl["paragraphs"][1:9]:
                    svg.append(f'<text x="34" y="{y}" font-family="DejaVu Sans, Arial, sans-serif" font-size="13" fill="#1E293B">{xml_escape(para[:105])}</text>')
                    y += 32
                svg.append("</svg>")
                sdoc = pymupdf.open(stream="\n".join(svg).encode("utf-8"), filetype="svg")
                tpdf = pymupdf.open("pdf", sdoc.convert_to_pdf())
                doc_out.insert_pdf(tpdf)
                if out_png_dir:
                    pp = out_png_dir / f"slide_{sl['slide_index']:02d}.png"
                    sdoc[0].get_pixmap(dpi=120, alpha=False).save(str(pp))
                    res["pngs"].append(str(pp))
                tpdf.close()
                sdoc.close()
            doc_out.save(str(out_pdf))
            res["preview_mode"] = "ooxml_wireframe_preview_soffice_unavailable"
            res["pdf"] = {"path": str(out_pdf), "bytes": out_pdf.stat().st_size, "page_count": len(doc_out)}
            doc_out.close()
    except Exception as exc:
        res["limitations"].append(f"Wireframe fallback error: {exc}")
    return res


def main() -> int:
    parser = argparse.ArgumentParser(description="Audit adapted PPTX for template master inheritance, batch consistency, WCAG contrast, figure aspect ratio, and overflow.")
    parser.add_argument("--pptx", required=True, help="Adapted output .pptx path")
    parser.add_argument("--template", required=True, help="Frozen target template .pptx path")
    parser.add_argument("--source-pptx", help="Optional original starting .pptx to verify content/table/figure preservation")
    parser.add_argument("--out-pdf", help="Output rendered PDF path")
    parser.add_argument("--out-png-dir", help="Output directory for per-slide PNGs")
    parser.add_argument("--out-audit", required=True, help="Output template_fidelity_audit.json path")
    args = parser.parse_args()

    pptx_path = Path(args.pptx)
    tpl_path = Path(args.template)
    issues: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []

    tpl_hashes, bg_hex = master_theme_hashes(tpl_path)
    out_hashes, _ = master_theme_hashes(pptx_path)
    master_banners = _master_top_banner_fills(tpl_path)
    mismatched_masters = [k for k, v in tpl_hashes.items() if out_hashes.get(k) != v]
    template_inherited = len(mismatched_masters) == 0 and bool(tpl_hashes)
    if not template_inherited:
        issues.append({"code": "TEMPLATE_MASTER_NOT_INHERITED", "mismatched_parts": mismatched_masters})

    title_xs: list[float] = []
    title_ys: list[float] = []
    fonts_per_slide: list[dict[str, Any]] = []
    low_contrast: list[dict[str, Any]] = []
    distorted_imgs: list[dict[str, Any]] = []
    overflow_slides: list[dict[str, Any]] = []
    missing_footers: list[int] = []
    slide_summaries: list[dict[str, Any]] = []
    total_tables = 0
    total_figures = 0
    slides_with_notes = 0
    layouts_used: list[str] = []

    with zipfile.ZipFile(pptx_path, "r") as zf:
        names = set(zf.namelist())
        sfiles = _ordered_slide_parts(zf)
        for idx, sf in enumerate(sfiles, start=1):
            root = ET.fromstring(zf.read(sf))
            s_fonts: set[str] = set()
            paras_all: list[str] = []
            has_footer_or_num = False

            # Track layout used & speaker notes via actual slide .rels
            rels_f = f"ppt/slides/_rels/{Path(sf).name}.rels"
            rels_list = list(ET.fromstring(zf.read(rels_f))) if rels_f in names else []
            for rel in rels_list:
                if "slideLayout" in rel.attrib.get("Type", ""):
                    layouts_used.append(Path(rel.attrib.get("Target", "")).name)
                    break

            nf = next((_resolve_rel_target(rel.attrib.get("Target", "")) for rel in rels_list if "notesSlide" in rel.attrib.get("Type", "")), f"ppt/notesSlides/notesSlide{idx}.xml")
            if nf in names:
                nroot = ET.fromstring(zf.read(nf))
                ntxt = "".join(t.text or "" for t in nroot.iter() if t.tag.endswith("}t")).strip()
                if ntxt and ntxt != "No speaker notes.":
                    slides_with_notes += 1

            for sp in root.iter():
                if not sp.tag.endswith("}sp"):
                    continue
                nv = next((e for e in sp.iter() if e.tag.endswith("}cNvPr")), None)
                sp_name = (nv.attrib.get("name", "") if nv is not None else "").lower()
                ph = next((e for e in sp.iter() if e.tag.endswith("}ph")), None)
                ph_type = ph.attrib.get("type", "") if ph is not None else ""
                if "footer" in sp_name or "number" in sp_name or ph_type in ("ftr", "sldNum"):
                    has_footer_or_num = True

                local_bg = extract_fill_hex(sp, bg_hex)
                off = next((e for e in sp.iter() if e.tag.endswith("}off")), None)
                ext = next((e for e in sp.iter() if e.tag.endswith("}ext")), None)
                if local_bg == bg_hex and off is not None and ext is not None:
                    sx, sy = int(off.attrib.get("x", 0)), int(off.attrib.get("y", 0))
                    scx, scy = int(ext.attrib.get("cx", 0)), int(ext.attrib.get("cy", 0))
                    for bx, by, bcx, bcy, bhx in master_banners:
                        if sx >= bx - 100000 and sy >= by - 100000 and (sx + scx) <= (bx + bcx + 100000) and (sy + scy) <= (by + bcy + 100000):
                            local_bg = bhx
                            break
                if idx > 1 and (ph_type == "title" or sp_name == "title") and off is not None:
                    title_xs.append(int(off.attrib.get("x", 0)) / EMU_PER_MM)
                    title_ys.append(int(off.attrib.get("y", 0)) / EMU_PER_MM)

                paras: list[str] = []
                para_sz: list[tuple[str, float]] = []
                found_sz: list[float] = []
                for p in sp.iter():
                    if p.tag.endswith("}p"):
                        t = "".join(x.text or "" for x in p.iter() if x.tag.endswith("}t")).strip()
                        if t:
                            p_szs = []
                            for rp in p.iter():
                                if rp.tag.endswith("}rPr") and rp.attrib.get("sz"):
                                    try:
                                        p_szs.append(int(rp.attrib["sz"]) / 100.0)
                                    except ValueError:
                                        pass
                            if "footer" not in sp_name and "number" not in sp_name and ph_type not in ("ftr", "sldNum"):
                                paras.append(t)
                            para_sz.append((t, max(p_szs) if p_szs else 14.0))
                    elif p.tag.endswith("}rPr"):
                        r_sz = 14.0
                        if p.attrib.get("sz"):
                            try:
                                r_sz = int(p.attrib["sz"]) / 100.0
                                found_sz.append(r_sz)
                            except ValueError:
                                pass
                        for ch in p:
                            if ch.tag.endswith("}latin") or ch.tag.endswith("}ea"):
                                tf_name = ch.attrib.get("typeface", "").strip()
                                if tf_name:
                                    s_fonts.add(tf_name)
                            elif ch.tag.endswith("}solidFill"):
                                clr = next((c for c in ch if c.tag.endswith("}srgbClr")), None)
                                if clr is not None and clr.attrib.get("val"):
                                    hx = clr.attrib["val"].upper()
                                    cr = wcag_contrast(hx, local_bg)
                                    req = 3.0 if r_sz >= 18.0 else 4.5
                                    if cr < req:
                                        low_contrast.append({"slide": idx, "color": f"#{hx}", "bg": f"#{local_bg}", "contrast": cr, "min_required": req})
                max_sz = max(found_sz) if found_sz else 14.0
                if paras:
                    paras_all.extend(paras)
                    if ext is not None and ext.attrib.get("cx") and ext.attrib.get("cy"):
                        raw_cx, raw_cy = int(ext.attrib["cx"]), int(ext.attrib["cy"])
                        if raw_cx > 0 and raw_cy > 0:
                            wp = max(40.0, raw_cx / EMU_PER_PT - 10.0)
                            hp = max(24.0, raw_cy / EMU_PER_PT - 6.0)
                            need_h = sum(
                                max(1, math.ceil(sum((1.02 if ord(c) >= 0x2E80 else 0.56) for c in ln) * sz_p / wp)) * (sz_p * 1.32)
                                for ln, sz_p in para_sz
                            )
                            if need_h > hp * 1.18:
                                overflow_slides.append({"slide": idx, "text_head": paras[0][:40], "font_pt": max_sz})

            # Audit native tables (<a:tbl>) contrast & fonts against cell fill
            for tbl in root.iter():
                if not tbl.tag.endswith("}tbl"):
                    continue
                total_tables += 1
                for tc in tbl.iter():
                    if not tc.tag.endswith("}tc"):
                        continue
                    cell_bg = extract_fill_hex(tc, bg_hex)
                    for rpr in tc.iter():
                        if not rpr.tag.endswith("}rPr"):
                            continue
                        r_sz = int(rpr.attrib["sz"]) / 100.0 if rpr.attrib.get("sz") else 12.0
                        for ch in rpr:
                            if ch.tag.endswith("}latin") or ch.tag.endswith("}ea"):
                                tfn = ch.attrib.get("typeface", "").strip()
                                if tfn:
                                    s_fonts.add(tfn)
                            elif ch.tag.endswith("}solidFill"):
                                clr = next((c for c in ch if c.tag.endswith("}srgbClr")), None)
                                if clr is not None and clr.attrib.get("val"):
                                    hx = clr.attrib["val"].upper()
                                    cr = wcag_contrast(hx, cell_bg)
                                    req = 3.0 if r_sz >= 18.0 else 4.5
                                    if cr < req:
                                        low_contrast.append({"slide": idx, "color": f"#{hx}", "bg": f"#{cell_bg}", "contrast": cr, "min_required": req})

            # Check embedded pictures aspect-ratio fidelity
            rid_to_target = {}
            for rel in rels_list:
                rid_to_target[rel.attrib.get("Id", "")] = _resolve_rel_target(rel.attrib.get("Target", ""))
            for pic in root.iter():
                if not pic.tag.endswith("}pic"):
                    continue
                total_figures += 1
                blip = next((e for e in pic.iter() if e.tag.endswith("}blip")), None)
                ext = next((e for e in pic.iter() if e.tag.endswith("}ext")), None)
                if blip is not None and ext is not None:
                    rid = next((v for k, v in blip.attrib.items() if k.endswith("}embed")), "")
                    tgt = rid_to_target.get(rid, "")
                    if tgt in names:
                        raw_img = zf.read(tgt)
                        iw = ih = None
                        try:
                            import io
                            from PIL import Image  # type: ignore

                            with Image.open(io.BytesIO(raw_img)) as im:
                                iw, ih = im.size
                        except Exception:
                            if raw_img[:8] == b"\x89PNG\r\n\x1a\n" and len(raw_img) >= 24:
                                iw, ih = struct.unpack(">II", raw_img[16:24])
                        if iw and ih:
                            rw, rh = int(ext.attrib.get("cx", 1)), int(ext.attrib.get("cy", 1))
                            dist = abs((rw / max(1, rh)) - (iw / max(1, ih))) / max(1e-9, iw / max(1, ih)) * 100.0
                            if dist > 2.0:
                                distorted_imgs.append({"slide": idx, "image": tgt, "distortion_pct": round(dist, 2)})

            if idx > 1 and not has_footer_or_num:
                missing_footers.append(idx)
            fonts_per_slide.append({"slide": idx, "fonts": sorted(s_fonts)})
            slide_summaries.append({"slide_index": idx, "title": paras_all[0] if paras_all else f"Slide {idx}", "paragraphs": paras_all})

    jitter_x = round(max(title_xs) - min(title_xs), 2) if len(title_xs) >= 2 else 0.0
    jitter_y = round(max(title_ys) - min(title_ys), 2) if len(title_ys) >= 2 else 0.0
    if jitter_x > 2.0 or jitter_y > 2.0:
        issues.append({"code": "BATCH_TITLE_JITTER_EXCEEDED", "jitter_x_mm": jitter_x, "jitter_y_mm": jitter_y, "limit_mm": 2.0})
    if low_contrast:
        issues.append({"code": "WCAG_CONTRAST_FAILURE", "violations": low_contrast[:10]})
    if distorted_imgs:
        issues.append({"code": "IMAGE_ASPECT_DISTORTION", "images": distorted_imgs})
    if overflow_slides:
        issues.append({"code": "TEXT_OVERFLOW_RISK", "details": overflow_slides})
    if missing_footers:
        warnings.append({"code": "INCONSISTENT_BATCH_FOOTER", "slides_missing_footer": missing_footers})

    all_font_sets = {tuple(f["fonts"]) for f in fonts_per_slide if f["fonts"]}
    if len(all_font_sets) > 1:
        warnings.append({"code": "MIXED_FONTS_ACROSS_SLIDES", "per_slide": fonts_per_slide})

    source_parity = None
    if args.source_pptx and Path(args.source_pptx).is_file():
        src_cnt = count_source_elements(Path(args.source_pptx))
        out_cnt = {"slides": len(slide_summaries), "tables": total_tables, "figures": total_figures, "notes": slides_with_notes}
        source_parity = {
            "source": src_cnt,
            "adapted": out_cnt,
            "slides_preserved": out_cnt["slides"] >= src_cnt["slides"],
            "tables_preserved": out_cnt["tables"] >= src_cnt["tables"],
            "figures_preserved": out_cnt["figures"] >= src_cnt["figures"],
            "notes_preserved": out_cnt["notes"] >= src_cnt["notes"],
        }
        if not (source_parity["slides_preserved"] and source_parity["tables_preserved"] and source_parity["figures_preserved"]):
            issues.append({"code": "SOURCE_CONTENT_LOSS", "parity": source_parity})
        if not source_parity["notes_preserved"]:
            warnings.append({"code": "SOURCE_NOTES_DROPPED", "parity": source_parity})

    empty_slides = [
        sl["slide_index"] for sl in slide_summaries
        if not sl["paragraphs"] and total_tables == 0 and total_figures == 0
    ]
    if empty_slides:
        warnings.append({"code": "EMPTY_SLIDE", "slides": empty_slides})

    render_res = render_previews(pptx_path, Path(args.out_pdf) if args.out_pdf else None, Path(args.out_png_dir) if args.out_png_dir else None, slide_summaries)
    if render_res.get("pdf") and render_res["pdf"].get("page_count") != len(slide_summaries):
        issues.append({"code": "EXPORT_PAGE_COUNT_MISMATCH", "pptx_slides": len(slide_summaries), "pdf_pages": render_res["pdf"].get("page_count")})

    report = {
        "ok": len(issues) == 0,
        "pptx": str(pptx_path),
        "template": str(tpl_path),
        "slide_count": len(slide_summaries),
        "template_master_inherited": template_inherited,
        "content_metrics": {
            "table_count": total_tables,
            "figure_count": total_figures,
            "slides_with_notes": slides_with_notes,
            "notes_coverage_pct": round(100.0 * slides_with_notes / max(1, len(slide_summaries)), 1),
            "layouts_used": sorted(set(layouts_used)),
        },
        "source_parity": source_parity,
        "batch_consistency": {
            "title_jitter_mm": {"x": jitter_x, "y": jitter_y},
            "unique_font_profiles": len(all_font_sets),
            "slides_missing_footer": missing_footers,
        },
        "wcag_bg_hex": f"#{bg_hex}",
        "render": render_res,
        "issues": issues,
        "warnings": warnings,
    }
    op = Path(args.out_audit)
    op.parent.mkdir(parents=True, exist_ok=True)
    op.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
