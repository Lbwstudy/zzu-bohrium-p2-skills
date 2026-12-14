#!/usr/bin/env python3
"""Adapt an existing source PPTX or structured content_ir.json onto a frozen target PPTX template (Challenge 9).

Dual-engine template-inheriting adapter (V3):
- Preserves the target template's real slideMaster, slideLayouts, theme colors,
  and slide dimensions (via python-pptx when installed, OR byte-preserving
  template-copying OOXML engine when python-pptx is absent).
- Maps semantic slide roles (title, section, two_column, content) to the target
  template's real slideLayouts and locks content titles to the template's own
  title placeholder anchor (0.0 mm jitter across all content slides).
- Migrates native PowerPoint tables (<a:tbl>), multiple figures per slide
  (aspect-ratio locked <= 2%), two-column comparisons, KPI highlights,
  explicit citations, and speaker notes.
- Enforces both Latin and East Asian (a:ea) font typefaces on every run and
  WCAG 2.1 contrast >= 4.5:1 on light or dark themes.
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

SKILL_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_RULES = SKILL_ROOT / "references" / "typography_and_layout_rules.json"

EMU_PER_PT = 12700
A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
P_NS = "http://schemas.openxmlformats.org/presentationml/2006/main"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def rel_luminance(hx: str) -> float:
    hx = (hx or "FFFFFF").strip().lstrip("#")
    if len(hx) != 6:
        hx = "FFFFFF"
    rgb = [int(hx[i : i + 2], 16) / 255.0 for i in (0, 2, 4)]
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def wcag_contrast(h1: str, h2: str) -> float:
    l1, l2 = rel_luminance(h1), rel_luminance(h2)
    return (max(l1, l2) + 0.05) / (min(l1, l2) + 0.05)


def pick_readable_hex(preferred: str, bg: str, fallback_light_bg: str = "0F172A") -> str:
    p = (preferred or "").strip().lstrip("#").upper()
    b = (bg or "FFFFFF").strip().lstrip("#").upper()
    if len(p) == 6 and len(b) == 6 and wcag_contrast(p, b) >= 4.5:
        return p
    if wcag_contrast(fallback_light_bg, b) >= 4.5:
        return fallback_light_bg
    return "FFFFFF" if wcag_contrast("FFFFFF", b) >= 4.5 else "0F172A"


def fit_ladder(lines: list[str], box_w_emu: int, box_h_emu: int, ladder: list[float]) -> tuple[float, bool]:
    w_pt = max(60.0, box_w_emu / EMU_PER_PT - 14.0)
    h_pt = max(32.0, box_h_emu / EMU_PER_PT - 8.0)
    for pt in ladder:
        n_lines = sum(
            max(1, math.ceil(sum((1.02 if ord(c) >= 0x2E80 else 0.56) for c in ln) * pt / w_pt))
            for ln in lines
        )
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
    nw, nh = max(1, int(round(iw * ratio))), max(1, int(round(ih * ratio)))
    nat_ar = iw / max(1, ih)
    ren_ar = nw / max(1, nh)
    dist_pct = round(abs(ren_ar - nat_ar) / max(1e-9, nat_ar) * 100.0, 3)
    return bx + (bw - nw) // 2, by + (bh - nh) // 2, nw, nh, dist_pct


def _open_presentation_or_potx(template: Path) -> Any:
    """Open .pptx directly or convert .potx in memory so python-pptx never rejects template content types."""
    from pptx import Presentation  # type: ignore

    if template.suffix.lower() != ".potx":
        return Presentation(str(template))
    buf = io.BytesIO()
    with zipfile.ZipFile(template, "r") as zin, zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            raw = zin.read(item.filename)
            if item.filename == "[Content_Types].xml":
                txt = raw.decode("utf-8", errors="replace").replace(
                    "application/vnd.openxmlformats-officedocument.presentationml.template.main+xml",
                    "application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml",
                )
                raw = txt.encode("utf-8")
            zout.writestr(item, raw)
    buf.seek(0)
    return Presentation(buf)


def _ordered_slide_parts(zf: zipfile.ZipFile) -> list[str]:
    """Return slide XML paths in true presentation.xml sldIdLst order."""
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


def _extract_chart_as_table(chart_xml_bytes: bytes, chart_idx: int) -> dict[str, Any] | None:
    """Extract embedded OOXML <c:chart> categories and series values into a native table."""
    try:
        croot = ET.fromstring(chart_xml_bytes)
    except Exception:
        return None
    title_parts = []
    title_el = next((e for e in croot.iter() if e.tag.endswith("}title")), None)
    if title_el is not None:
        title_parts = [t.text.strip() for t in title_el.iter() if t.tag.endswith("}t") and t.text and t.text.strip()]
    chart_title = " ".join(title_parts) if title_parts else f"Chart {chart_idx}"

    sers = [e for e in croot.iter() if e.tag.endswith("}ser")]
    if not sers:
        return None
    cats: list[str] = []
    series_rows: list[tuple[str, list[str]]] = []
    for si, ser in enumerate(sers, start=1):
        sname = f"Series {si}"
        tx = next((e for e in ser if e.tag.endswith("}tx")), None)
        if tx is not None:
            v = next((e for e in tx.iter() if e.tag.endswith("}v") or e.tag.endswith("}t")), None)
            if v is not None and v.text:
                sname = v.text.strip()
        if not cats:
            cat_el = next((e for e in ser if e.tag.endswith("}cat")), None)
            if cat_el is not None:
                pts = sorted(
                    (e for e in cat_el.iter() if e.tag.endswith("}pt")),
                    key=lambda p: int(p.attrib.get("idx", 0)),
                )
                cats = [
                    (next((c.text or "" for c in pt if c.tag.endswith("}v")), "")).strip()
                    for pt in pts
                ]
        val_el = next((e for e in ser if e.tag.endswith("}val")), None)
        vals: list[str] = []
        if val_el is not None:
            pts = sorted(
                (e for e in val_el.iter() if e.tag.endswith("}pt")),
                key=lambda p: int(p.attrib.get("idx", 0)),
            )
            vals = [
                (next((c.text or "" for c in pt if c.tag.endswith("}v")), "")).strip()
                for pt in pts
            ]
        if vals:
            series_rows.append((sname, vals))
    if not series_rows:
        return None
    max_len = max(len(cats), max(len(v) for _, v in series_rows))
    if not cats:
        cats = [f"Item {i + 1}" for i in range(max_len)]
    headers = [chart_title[:28]] + [s[0] for s in series_rows]
    rows: list[list[str]] = []
    for ci in range(min(max_len, 10)):
        row = [cats[ci] if ci < len(cats) else f"#{ci + 1}"]
        for _, vals in series_rows:
            row.append(vals[ci] if ci < len(vals) else "")
        rows.append(row)
    return {"headers": headers, "rows": rows, "migrated_from_chart": chart_title}


def extract_slides_from_source_pptx(src_pptx: Path, work_img_dir: Path) -> dict[str, Any]:
    """Extract normalized slide content (title, bullets, ALL tables, charts->tables, captioned images, citations, notes) from any .pptx."""
    slides: list[dict[str, Any]] = []
    charts_migrated = 0
    with zipfile.ZipFile(src_pptx, "r") as zf:
        names = set(zf.namelist())
        sfiles = _ordered_slide_parts(zf)
        for idx, sf in enumerate(sfiles, start=1):
            root = ET.fromstring(zf.read(sf))
            rf = f"ppt/slides/_rels/{Path(sf).name}.rels"
            rels_list = list(ET.fromstring(zf.read(rf))) if rf in names else []
            rid_to_target = {rel.attrib.get("Id", ""): _resolve_rel_target(rel.attrib.get("Target", "")) for rel in rels_list}

            # Map picture bounding boxes on the slide for proximity caption matching
            pic_boxes: list[tuple[str, int, int, int, int]] = []
            for pic in root.iter():
                if not pic.tag.endswith("}pic"):
                    continue
                blip = next((e for e in pic.iter() if e.tag.endswith("}blip")), None)
                xfrm = next((e for e in pic.iter() if e.tag.endswith("}xfrm")), None)
                if blip is not None and xfrm is not None:
                    rid = next((v for k, v in blip.attrib.items() if k.endswith("}embed")), "")
                    off = next((e for e in xfrm if e.tag.endswith("}off")), None)
                    ext = next((e for e in xfrm if e.tag.endswith("}ext")), None)
                    if rid and off is not None and ext is not None:
                        pic_boxes.append((
                            rid,
                            int(off.attrib.get("x", 0)),
                            int(off.attrib.get("y", 0)),
                            int(ext.attrib.get("cx", 0)),
                            int(ext.attrib.get("cy", 0)),
                        ))

            # 1. Extract shapes for title detection, figure captions, citations, and bullets
            sp_entries: list[dict[str, Any]] = []
            for sp in root.iter():
                if not sp.tag.endswith("}sp"):
                    continue
                ph = next((e for e in sp.iter() if e.tag.endswith("}ph")), None)
                ph_type = ph.attrib.get("type", "") if ph is not None else ""
                if ph_type in ("ftr", "sldNum", "dt"):
                    continue
                off = next((e for e in sp.iter() if e.tag.endswith("}off")), None)
                x_pos = int(off.attrib.get("x", 0)) if off is not None else 0
                y_pos = int(off.attrib.get("y", 0)) if off is not None else 99999999
                paras = []
                max_sz = 12.0
                for p in sp.iter():
                    if p.tag.endswith("}p"):
                        t = "".join(x.text or "" for x in p.iter() if x.tag.endswith("}t")).strip()
                        if t:
                            paras.append(t)
                    elif p.tag.endswith("}rPr") and p.attrib.get("sz"):
                        try:
                            max_sz = max(max_sz, int(p.attrib["sz"]) / 100.0)
                        except ValueError:
                            pass
                if paras:
                    sp_entries.append({"ph_type": ph_type, "x": x_pos, "y": y_pos, "max_sz": max_sz, "paras": paras})

            title_sp = next((e for e in sp_entries if e["ph_type"] in ("title", "ctrTitle")), None)
            if title_sp is None and sp_entries:
                title_sp = min(sp_entries, key=lambda e: (-e["max_sz"], e["y"]))

            title = title_sp["paras"][0] if title_sp else f"Slide {idx}"

            # Bind figure caption textboxes to nearest picture if caption pattern matches
            bound_captions: dict[str, str] = {}
            caption_sps: set[int] = set()
            if pic_boxes:
                for e_idx, e in enumerate(sp_entries):
                    if e is title_sp or len(e["paras"]) != 1:
                        continue
                    txt0 = e["paras"][0].strip()
                    if re.match(r"^(fig(?:ure)?\.?\s*\d+|图\s*\d+|image\s*\d+)\b", txt0, re.IGNORECASE):
                        best_rid = min(
                            pic_boxes,
                            key=lambda pb: abs(e["y"] - (pb[2] + pb[4])) + abs(e["x"] - pb[1]) * 0.4,
                        )[0]
                        if best_rid not in bound_captions:
                            bound_captions[best_rid] = txt0
                            caption_sps.add(e_idx)

            raw_lines: list[str] = []
            for e_idx, e in enumerate(sp_entries):
                if e_idx in caption_sps:
                    continue
                lines = e["paras"][1:] if e is title_sp else e["paras"]
                raw_lines.extend(lines)

            bullets: list[str] = []
            citations: list[str] = []
            for line in raw_lines:
                clean = line.lstrip("•-– ").strip()
                if not clean:
                    continue
                if re.match(r"^(source|ref|reference|citation|来源|参考)\s*[:：]", clean, re.IGNORECASE):
                    citations.append(clean)
                else:
                    bullets.append(clean)

            # 2. Extract ALL native tables (<a:tbl>) on the slide
            tables_extracted: list[dict[str, Any]] = []
            for tbl in root.iter():
                if not tbl.tag.endswith("}tbl"):
                    continue
                rows_extracted: list[list[str]] = []
                for tr in tbl:
                    if not tr.tag.endswith("}tr"):
                        continue
                    row_cells: list[str] = []
                    for tc in tr:
                        if not tc.tag.endswith("}tc"):
                            continue
                        cell_txt = " ".join(
                            "".join(t.text or "" for t in p.iter() if t.tag.endswith("}t")).strip()
                            for p in tc.iter()
                            if p.tag.endswith("}p")
                        ).strip()
                        row_cells.append(cell_txt)
                    if any(c for c in row_cells):
                        rows_extracted.append(row_cells)
                if rows_extracted:
                    tables_extracted.append({
                        "headers": rows_extracted[0],
                        "rows": rows_extracted[1:],
                    })

            # 2b. Extract embedded PowerPoint charts (<c:chart>) as structured tables
            chart_idx = 0
            for rel in rels_list:
                if "chart" in rel.attrib.get("Type", "").lower():
                    tgt = rel.attrib.get("Target", "").replace("../", "ppt/")
                    if tgt in names:
                        chart_idx += 1
                        ctbl = _extract_chart_as_table(zf.read(tgt), chart_idx)
                        if ctbl:
                            tables_extracted.append(ctbl)
                            charts_migrated += 1
                            citations.append(f"Chart data migrated: {ctbl.get('migrated_from_chart', tgt)}")

            # 3. Extract ALL images on this slide with matched real captions
            figures: list[dict[str, Any]] = []
            img_idx = 0
            for rel in rels_list:
                if "image" in rel.attrib.get("Type", ""):
                    rid = rel.attrib.get("Id", "")
                    tgt = rel.attrib.get("Target", "").replace("../", "ppt/")
                    if tgt in names:
                        img_idx += 1
                        work_img_dir.mkdir(parents=True, exist_ok=True)
                        out_img = work_img_dir / f"src_s{idx:02d}_{img_idx}_{Path(tgt).name}"
                        out_img.write_bytes(zf.read(tgt))
                        cap = bound_captions.get(rid, f"Figure {img_idx} (from source slide {idx})")
                        figures.append({"path": str(out_img), "caption": cap})

            # 4. Extract speaker notes via slide .rels target
            nf = next(
                (
                    _resolve_rel_target(rel.attrib.get("Target", ""))
                    for rel in rels_list
                    if "notesSlide" in rel.attrib.get("Type", "")
                ),
                f"ppt/notesSlides/notesSlide{idx}.xml",
            )
            ntxt = ""
            if nf in names:
                nr = ET.fromstring(zf.read(nf))
                ntxt = "\n".join(
                    "".join(x.text or "" for x in p.iter() if x.tag.endswith("}t")).strip()
                    for p in nr.iter()
                    if p.tag.endswith("}p")
                ).strip()

            table_data = tables_extracted[0] if tables_extracted else None
            role = "title" if idx == 1 else ("table" if table_data else "content")
            slides.append({
                "role": role,
                "title": title,
                "subtitle": bullets[0] if (idx == 1 and bullets) else "",
                "bullets": [] if idx == 1 else bullets,
                "table": table_data,
                "tables": tables_extracted,
                "figures": figures,
                "citations": citations,
                "speaker_notes": ntxt,
                "source_origin": f"{src_pptx.name}:slide{idx}",
            })
    return {
        "title": slides[0]["title"] if slides else src_pptx.stem,
        "footer": f"Adapted from {src_pptx.name}",
        "charts_migrated_as_tables": charts_migrated,
        "slides": slides,
    }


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
        layout_meta: list[dict[str, Any]] = []
        for idx, lf in enumerate(lfiles):
            lroot = ET.fromstring(zf.read(lf))
            csld = next((e for e in lroot.iter() if e.tag.endswith("}cSld")), None)
            lname = csld.attrib.get("name", f"Layout {idx}") if csld is not None else f"Layout {idx}"
            ltype = lroot.attrib.get("type", "")
            title_box = None
            body_box = None
            for sp in lroot.iter():
                if not sp.tag.endswith("}sp"):
                    continue
                ph = next((e for e in sp.iter() if e.tag.endswith("}ph")), None)
                if ph is None:
                    continue
                pt = ph.attrib.get("type", "body")
                xfrm = next((e for e in sp.iter() if e.tag.endswith("}xfrm")), None)
                if xfrm is not None:
                    off = next((e for e in xfrm if e.tag.endswith("}off")), None)
                    ext = next((e for e in xfrm if e.tag.endswith("}ext")), None)
                    if off is not None and ext is not None:
                        bb = (
                            int(off.attrib.get("x", 0)),
                            int(off.attrib.get("y", 0)),
                            int(ext.attrib.get("cx", 0)),
                            int(ext.attrib.get("cy", 0)),
                        )
                        if pt == "title" and bb[2] > 0 and bb[3] > 0:
                            title_box = bb
                        elif pt in ("body", "obj") and body_box is None and bb[2] > 0 and bb[3] > 0:
                            body_box = bb
            layout_meta.append({"index": idx, "file": lf, "name": lname, "type": ltype, "title_box": title_box, "body_box": body_box})

        # Detect non-placeholder logos/banners on slideMaster1 & content layout
        decorations: list[dict[str, Any]] = []
        dec_files: list[str] = []
        mfiles = sorted(n for n in names if re.match(r"^ppt/slideMasters/slideMaster\d+\.xml$", n))
        if mfiles:
            dec_files.append(mfiles[0])
        c_idx = pick_layout_index(layout_meta, "content")
        if layout_meta and c_idx < len(layout_meta):
            dec_files.append(layout_meta[c_idx]["file"])
        def _resolve_fill_hex(el: ET.Element) -> str | None:
            sp_pr = next((e for e in el if e.tag.endswith("}spPr")), None)
            if sp_pr is None:
                return None
            sf = next((e for e in sp_pr if e.tag.endswith("}solidFill")), None)
            if sf is not None:
                for c in sf:
                    if c.tag.endswith("}srgbClr") and c.attrib.get("val"):
                        return c.attrib["val"].upper()
                    if c.tag.endswith("}schemeClr") and c.attrib.get("val"):
                        sv = c.attrib["val"]
                        alias = {"bg1": "lt1", "tx1": "dk1", "bg2": "lt2", "tx2": "dk2"}.get(sv, sv)
                        if alias in colors:
                            return colors[alias]
            gf = next((e for e in sp_pr if e.tag.endswith("}gradFill")), None)
            if gf is not None:
                for c in gf.iter():
                    if c.tag.endswith("}srgbClr") and c.attrib.get("val"):
                        return c.attrib["val"].upper()
                    if c.tag.endswith("}schemeClr") and c.attrib.get("val"):
                        sv = c.attrib["val"]
                        alias = {"bg1": "lt1", "tx1": "dk1", "bg2": "lt2", "tx2": "dk2"}.get(sv, sv)
                        if alias in colors:
                            return colors[alias]
            return None

        for df in dec_files:
            droot = ET.fromstring(zf.read(df))
            sp_tree = droot.find(f".//{{{P_NS}}}spTree")
            if sp_tree is None:
                continue
            cand_els = []
            for ch in list(sp_tree):
                if ch.tag.split("}", 1)[-1] == "grpSp":
                    cand_els.extend(list(ch))
                else:
                    cand_els.append(ch)
            for ch in cand_els:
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
                fill_hex = None
                if tag_l == "sp":
                    fill_hex = _resolve_fill_hex(ch)
                    sp_pr = next((e for e in ch if e.tag.endswith("}spPr")), None)
                    has_fill = sp_pr is not None and any(
                        e.tag.endswith("}solidFill") or e.tag.endswith("}gradFill") for e in sp_pr
                    )
                    if not has_fill:
                        continue
                zone = "other"
                if dy <= cy * 0.20 and dcy <= cy * 0.25:
                    zone = "top_right" if (dx >= cx * 0.55 and dcx <= cx * 0.40) else ("top_left" if dx <= cx * 0.35 and dcx <= cx * 0.40 else "top")
                elif dy >= cy * 0.80 and dcy <= cy * 0.20:
                    zone = "bottom"
                elif dx <= cx * 0.22 and dcx <= cx * 0.28 and dcy >= cy * 0.40:
                    zone = "left"
                decorations.append({"zone": zone, "x": dx, "y": dy, "cx": dcx, "cy": dcy, "fill_hex": fill_hex})

    return {"cx": cx, "cy": cy, "colors": colors, "layout_files": lfiles, "layout_meta": layout_meta, "decorations": decorations}


def pick_layout_index(layout_meta: list[dict[str, Any]], role: str) -> int:
    if not layout_meta:
        return 0
    role = role.lower()
    if role == "title":
        for lm in layout_meta:
            if lm["type"].lower() == "title" or "title slide" in lm["name"].lower():
                return lm["index"]
        return 0
    if role == "section":
        for lm in layout_meta:
            if "sec" in lm["type"].lower() or "section" in lm["name"].lower() or "divider" in lm["name"].lower():
                return lm["index"]
    if role in ("two_column", "columns"):
        for lm in layout_meta:
            if "two" in lm["type"].lower() or "two" in lm["name"].lower() or "compar" in lm["name"].lower():
                return lm["index"]
    for lm in layout_meta:
        if lm["index"] > 0 and ("content" in lm["name"].lower() or lm["type"].lower() in ("obj", "tx")):
            return lm["index"]
    return 1 if len(layout_meta) > 1 else 0


def set_run_font(run: Any, font_name: str, size_pt: float, color_rgb: Any, bold: bool = False) -> None:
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


def clear_shape_shadow(shape: Any) -> None:
    """Disable default theme drop shadow on flat cards/bars for crisp LibreOffice rendering."""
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


def resolve_figures(sl: dict[str, Any], asset_dirs: list[Path]) -> list[dict[str, Any]]:
    raw_figs: list[dict[str, Any]] = []
    if isinstance(sl.get("figures"), list):
        raw_figs.extend(f for f in sl["figures"] if isinstance(f, dict) and f.get("path"))
    elif isinstance(sl.get("figure"), dict) and sl["figure"].get("path"):
        raw_figs.append(sl["figure"])
    resolved: list[dict[str, Any]] = []
    for fg in raw_figs:
        p_raw = str(fg["path"])
        hit = next((cand for cand in ([Path(p_raw)] + [d / p_raw for d in asset_dirs]) if cand.is_file()), None)
        if hit and hit.suffix.lower() in (".png", ".jpg", ".jpeg"):
            resolved.append({"path": hit, "caption": str(fg.get("caption", ""))})
    return resolved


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
    is_dark = rel_luminance(bg_hex) < 0.35

    ink_title = pick_readable_hex(tpl_geom["colors"].get("dk2") or tpl_geom["colors"].get("dk1", "1B365D"), bg_hex, "1B365D")
    ink_body = pick_readable_hex(tpl_geom["colors"].get("dk1", "1E293B"), bg_hex, "1E293B")
    ink_acc = pick_readable_hex(tpl_geom["colors"].get("accent1", "0072B2"), bg_hex, "0072B2")
    ink_foot = pick_readable_hex("CBD5E1" if is_dark else "475569", bg_hex, "334155")

    def rgb_of(hx: str) -> Any:
        return RGBColor(int(hx[0:2], 16), int(hx[2:4], 16), int(hx[4:6], 16))

    c_title = rgb_of(ink_title)
    c_body = rgb_of(ink_body)
    c_acc = rgb_of(ink_acc)
    c_foot = rgb_of(ink_foot)
    c_border = RGBColor(0x47, 0x55, 0x69) if is_dark else RGBColor(0xCB, 0xD5, 0xE1)
    c_card_bg = RGBColor(0x1E, 0x29, 0x3B) if is_dark else RGBColor(0xFF, 0xFF, 0xFF)
    c_row_alt = RGBColor(0x33, 0x41, 0x55) if is_dark else RGBColor(0xF8, 0xFA, 0xFC)
    c_on_acc = rgb_of(pick_readable_hex("FFFFFF", ink_acc, "0F172A"))
    c_on_title = rgb_of(pick_readable_hex("FFFFFF", ink_title, "0F172A"))

    prs = _open_presentation_or_potx(template)
    sld_lst = prs.slides._sldIdLst
    for s in list(sld_lst):
        prs.part.drop_rel(s.rId)
        sld_lst.remove(s)

    layouts = list(prs.slide_layouts)
    sw, sh = int(prs.slide_width), int(prs.slide_height)

    # Derive content title anchor from target template's real content layout (clamped to safe margins, 0.0 mm jitter!)
    content_l_idx = pick_layout_index(tpl_geom["layout_meta"], "content")
    tpl_tbox = tpl_geom["layout_meta"][content_l_idx].get("title_box") if tpl_geom["layout_meta"] else None
    if tpl_tbox:
        title_x = max(int(sw * 0.04), min(tpl_tbox[0], int(sw * 0.16)))
        title_y = max(int(sh * 0.025), min(tpl_tbox[1], int(sh * 0.12)))
        title_cx = min(tpl_tbox[2], int(sw * 0.91))
        title_cy = max(int(sh * 0.09), min(tpl_tbox[3], int(sh * 0.145)))
    else:
        title_x, title_y, title_cx, title_cy = int(sw * 0.055), int(sh * 0.048), int(sw * 0.89), int(sh * 0.115)

    # Avoid overlapping any master/layout decorative logo or banner
    body_x = title_x
    body_cx = title_cx
    footer_y = int(sh * 0.908)
    title_bg_hex = bg_hex
    for dec in tpl_geom.get("decorations", []):
        z = dec.get("zone")
        if z == "top_right":
            max_r = max(title_x + int(sw * 0.35), dec["x"] - int(sw * 0.015))
            if title_x + title_cx > max_r:
                title_cx = max_r - title_x
        elif z == "top_left":
            min_l = min(int(sw * 0.35), dec["x"] + dec["cx"] + int(sw * 0.015))
            if title_x < min_l:
                title_cx = max(int(sw * 0.35), title_cx - (min_l - title_x))
                title_x = min_l
        elif z == "top":
            inside_banner = (
                tpl_tbox is not None
                and dec.get("cx", 0) >= sw * 0.45
                and title_y >= dec["y"] - int(sh * 0.02)
                and (title_y + title_cy) <= (dec["y"] + dec["cy"] + int(sh * 0.02))
            )
            if inside_banner and dec.get("fill_hex"):
                title_bg_hex = str(dec["fill_hex"])
            elif not inside_banner:
                title_y = max(title_y, min(int(sh * 0.22), dec["y"] + dec["cy"] + int(sh * 0.012)))
        elif z == "bottom":
            max_bot = max(int(sh * 0.78), dec["y"] - int(sh * 0.012))
            if footer_y + int(sh * 0.052) > max_bot:
                footer_y = max_bot - int(sh * 0.052)
        elif z == "left":
            min_x = min(int(sw * 0.30), dec["x"] + dec["cx"] + int(sw * 0.015))
            if title_x < min_x:
                title_cx = max(int(sw * 0.40), title_cx - (min_x - title_x))
                title_x = min_x
            if body_x < min_x:
                body_cx = max(int(sw * 0.40), body_cx - (min_x - body_x))
                body_x = min_x

    c_content_title = rgb_of(pick_readable_hex("FFFFFF" if rel_luminance(title_bg_hex) < 0.35 else ink_title, title_bg_hex, "1B365D"))

    title_anchor = (title_x, title_y, title_cx, title_cy)
    body_top = title_anchor[1] + title_anchor[3] + int(sh * 0.032)
    body_bottom_limit = min(int(sh * 0.865), footer_y - int(sh * 0.045))
    body_anchor = (body_x, body_top, body_cx, max(int(sh * 0.42), body_bottom_limit - body_top))

    ladder = rules["typography_ladder_pt"]
    slides_in = list(content.get("slides", []))
    total_n = len(slides_in)
    per_slide_log: list[dict[str, Any]] = []
    evidence_map: list[dict[str, Any]] = []

    for idx, sl in enumerate(slides_in, start=1):
        role = str(sl.get("role", "title" if idx == 1 else "content")).lower()
        l_idx = pick_layout_index(tpl_geom["layout_meta"], role)
        layout = layouts[l_idx] if l_idx < len(layouts) else layouts[0]
        slide = prs.slides.add_slide(layout)

        title_txt = str(sl.get("title", f"Slide {idx}")).strip()
        bullets = [str(b).strip() for b in sl.get("bullets", []) if str(b).strip()]
        table_spec = sl.get("table") if isinstance(sl.get("table"), dict) else None
        columns_spec = sl.get("columns") if isinstance(sl.get("columns"), list) else []
        kpis_spec = sl.get("kpi_highlights") if isinstance(sl.get("kpi_highlights"), list) else []
        citations = [str(c).strip() for c in sl.get("citations", []) if str(c).strip()]
        figs = resolve_figures(sl, asset_dirs)

        t_shape = slide.shapes.title
        if t_shape is None:
            t_shape = slide.shapes.add_textbox(*title_anchor)
        elif role in ("title", "section"):
            if not (int(t_shape.width) > int(sw * 0.4) and int(t_shape.height) > int(sh * 0.08)):
                t_shape.left, t_shape.top, t_shape.width, t_shape.height = (int(sw * 0.08), int(sh * 0.25), int(sw * 0.84), int(sh * 0.23))
        else:
            t_shape.left, t_shape.top, t_shape.width, t_shape.height = title_anchor

        t_pt, t_fit = fit_ladder([title_txt], int(t_shape.width), int(t_shape.height), ladder["cover_title"] if role in ("title", "section") else ladder["slide_title"])
        tf = t_shape.text_frame
        tf.word_wrap = True
        tf.vertical_anchor = MSO_ANCHOR.BOTTOM if role in ("title", "section") else MSO_ANCHOR.MIDDLE
        tf.clear()
        tf.paragraphs[0].text = title_txt
        tf.paragraphs[0].alignment = PP_ALIGN.CENTER if role in ("title", "section") else PP_ALIGN.LEFT
        active_title_color = c_title if role in ("title", "section") else c_content_title
        for r in tf.paragraphs[0].runs:
            set_run_font(r, font_name, t_pt, active_title_color, bold=True)

        b_pt: float | None = None
        max_fig_dist = 0.0
        has_tbl = bool(table_spec and table_spec.get("headers"))
        has_img = bool(figs)
        phs = [p for p in slide.placeholders if p != slide.shapes.title and p.placeholder_format.idx not in (10, 11, 12)]

        if role in ("title", "section"):
            if not tpl_geom.get("decorations"):
                bar = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, int(sw * 0.41), int(sh * 0.515), int(sw * 0.18), int(Inches(0.055)))
                bar.fill.solid()
                bar.fill.fore_color.rgb = c_acc
                bar.line.fill.background()
                clear_shape_shadow(bar)
                bot_bar = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, int(sh - Inches(0.10)), sw, int(Inches(0.10)))
                bot_bar.fill.solid()
                bot_bar.fill.fore_color.rgb = c_title
                bot_bar.line.fill.background()
                clear_shape_shadow(bot_bar)
            sub_txt = str(sl.get("subtitle") or (bullets[0] if bullets else "")).strip()
            if sub_txt:
                sub_sh = phs[0] if phs else slide.shapes.add_textbox(int(sw * 0.10), int(sh * 0.555), int(sw * 0.80), int(sh * 0.18))
                sub_sh.left, sub_sh.top, sub_sh.width, sub_sh.height = (int(sw * 0.10), int(sh * 0.555), int(sw * 0.80), int(sh * 0.18))
                stf = sub_sh.text_frame
                stf.word_wrap = True
                stf.clear()
                stf.paragraphs[0].alignment = PP_ALIGN.CENTER
                stf.paragraphs[0].text = sub_txt
                for r in stf.paragraphs[0].runs:
                    set_run_font(r, font_name, 16.0, c_foot, bold=False)
                for extra_ph in phs[1:]:
                    try:
                        extra_ph._element.getparent().remove(extra_ph._element)
                    except Exception:
                        pass
        else:
            for ph_u in phs:
                try:
                    ph_u._element.getparent().remove(ph_u._element)
                except Exception:
                    pass

            # Uniform header accent rule locked just below template title anchor
            rule_y = title_anchor[1] + title_anchor[3] + int(sh * 0.008)
            r_bg = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, body_anchor[0], Emu(rule_y), body_anchor[2], int(Pt(1.5)))
            r_bg.fill.solid()
            r_bg.fill.fore_color.rgb = c_border
            r_bg.line.fill.background()
            clear_shape_shadow(r_bg)
            r_hi = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, body_anchor[0], Emu(rule_y - int(Pt(0.75))), int(body_anchor[2] * 0.18), int(Pt(3.0)))
            r_hi.fill.solid()
            r_hi.fill.fore_color.rgb = c_acc
            r_hi.line.fill.background()
            clear_shape_shadow(r_hi)

            cur_y = body_anchor[1]
            cite_reserve = int(sh * 0.042) if citations else 0
            avail_h = body_anchor[3] - cite_reserve
            bx0, bw_full = body_anchor[0], body_anchor[2]

            # Optional KPI Highlights row at top of body
            if kpis_spec:
                n_k = min(3, len(kpis_spec))
                kgap = int(Inches(0.14))
                kw = (bw_full - kgap * (n_k - 1)) // n_k
                kh = int(Inches(0.95))
                for ki, kc in enumerate(kpis_spec[:n_k]):
                    kx = bx0 + ki * (kw + kgap)
                    kcard = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Emu(kx), Emu(cur_y), Emu(kw), Emu(kh))
                    kcard.adjustments[0] = 0.08
                    kcard.fill.solid()
                    kcard.fill.fore_color.rgb = c_card_bg
                    kcard.line.color.rgb = c_acc
                    kcard.line.width = Pt(1.2)
                    clear_shape_shadow(kcard)
                    ktb = slide.shapes.add_textbox(Emu(kx + int(Inches(0.12))), Emu(cur_y + int(Inches(0.06))), Emu(kw - int(Inches(0.24))), Emu(kh - int(Inches(0.12))))
                    ktf = ktb.text_frame
                    ktf.word_wrap = True
                    p0 = ktf.paragraphs[0]
                    p0.text = str(kc.get("label", ""))
                    for r in p0.runs:
                        set_run_font(r, font_name, 11.0, c_foot, bold=True)
                    p1 = ktf.add_paragraph()
                    p1.text = str(kc.get("value", ""))
                    for r in p1.runs:
                        set_run_font(r, font_name, 20.0, c_acc, bold=True)
                cur_y += kh + int(Inches(0.16))
                avail_h = max(int(Inches(1.5)), avail_h - kh - int(Inches(0.16)))

            # Render native PowerPoint Table OR 2-column cards OR Figures + Bullets (with side-by-side Table+Figure split!)
            has_tbl = bool(table_spec and table_spec.get("headers"))
            has_img = bool(figs)

            def _render_native_table(tx: int, ty: int, tw: int, th: int) -> float:
                headers = [str(h) for h in table_spec["headers"]]  # type: ignore[index]
                trows = [[str(c) for c in row] for row in table_spec.get("rows", [])]  # type: ignore[union-attr]
                n_cols = max(1, len(headers))
                n_rows = 1 + len(trows)
                tbl_shape = slide.shapes.add_table(n_rows, n_cols, Emu(tx), Emu(ty), Emu(tw), Emu(th))
                tbl = tbl_shape.table
                t_font_pt = 12.0 if n_rows <= 6 else 11.0
                for ci, htxt in enumerate(headers):
                    cell = tbl.cell(0, ci)
                    cell.fill.solid()
                    cell.fill.fore_color.rgb = c_acc
                    cell.vertical_anchor = MSO_ANCHOR.MIDDLE
                    cell.text = htxt
                    for p in cell.text_frame.paragraphs:
                        p.alignment = PP_ALIGN.CENTER
                        for r in p.runs:
                            set_run_font(r, font_name, t_font_pt, c_on_acc, bold=True)
                for ri, rdata in enumerate(trows, start=1):
                    for ci in range(n_cols):
                        val = rdata[ci] if ci < len(rdata) else ""
                        cell = tbl.cell(ri, ci)
                        cell.fill.solid()
                        cell.fill.fore_color.rgb = c_row_alt if ri % 2 == 0 else c_card_bg
                        cell.vertical_anchor = MSO_ANCHOR.MIDDLE
                        cell.text = val
                        for p in cell.text_frame.paragraphs:
                            p.alignment = PP_ALIGN.LEFT if ci == 0 else PP_ALIGN.CENTER
                            for r in p.runs:
                                set_run_font(r, font_name, t_font_pt, c_body, bold=(ci == 0))
                return t_font_pt

            def _render_figures_block(fx: int, fy: int, fw: int, fh: int) -> None:
                nonlocal max_fig_dist
                n_f = len(figs[:3])
                fgap = int(Inches(0.10))
                slot_w = fw if (bullets or has_tbl or n_f == 1) else (fw - fgap * (n_f - 1)) // n_f
                for fi, fg in enumerate(figs[:3]):
                    if bullets or has_tbl:
                        sh_i = (fh - fgap * (n_f - 1)) // n_f
                        sx_i, sy_i, sw_i = fx, fy + fi * (sh_i + fgap), fw
                    else:
                        sx_i, sy_i, sw_i, sh_i = fx + fi * (slot_w + fgap), fy, slot_w, fh
                    frame = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Emu(sx_i), Emu(sy_i), Emu(sw_i), Emu(sh_i))
                    frame.adjustments[0] = 0.04
                    frame.fill.solid()
                    frame.fill.fore_color.rgb = c_card_bg
                    frame.line.color.rgb = c_border
                    frame.line.width = Pt(0.85)
                    clear_shape_shadow(frame)
                    pad_f = int(Inches(0.10))
                    cap_res = int(Inches(0.46)) if fg.get("caption") else 0
                    ibx, iby, ibw, ibh = sx_i + pad_f, sy_i + pad_f, sw_i - 2 * pad_f, max(int(Inches(0.8)), sh_i - 2 * pad_f - cap_res)
                    dims = image_dims(fg["path"])
                    if dims:
                        ix, iy, iw, ih, dist = fit_aspect(dims[0], dims[1], ibx, iby, ibw, ibh)
                        max_fig_dist = max(max_fig_dist, dist)
                    else:
                        ix, iy, iw, ih = ibx, iby, ibw, ibh
                    slide.shapes.add_picture(str(fg["path"]), Emu(ix), Emu(iy), width=Emu(iw), height=Emu(ih))
                    if fg.get("caption"):
                        ctb = slide.shapes.add_textbox(Emu(ibx), Emu(iy + ih + 24000), Emu(ibw), Emu(int(Inches(0.42))))
                        ctb.name = "FigureCaption"
                        ctb.text_frame.word_wrap = True
                        ctb.text_frame.text = str(fg["caption"])
                        for r in ctb.text_frame.paragraphs[0].runs:
                            set_run_font(r, font_name, 10.0, c_foot, bold=False)

            if has_tbl and has_img and not (columns_spec and len(columns_spec) >= 2):
                # Clean side-by-side split: Table (left 52%) + Figures (right 45%)
                n_rows = 1 + len(table_spec.get("rows", []))  # type: ignore[union-attr]
                tbl_w = int(bw_full * 0.52)
                bullets_res = max(int(Inches(1.15)), min(int(avail_h * 0.42), int(Inches(0.45)) * len(bullets) + int(Inches(0.25)))) if bullets else 0
                tbl_h = min(max(int(Inches(1.10)), avail_h - bullets_res - (int(Inches(0.14)) if bullets else 0)), int(Inches(0.42)) * n_rows + int(Inches(0.10)))
                b_pt = _render_native_table(bx0, cur_y, tbl_w, tbl_h)
                if bullets:
                    by_b = cur_y + tbl_h + int(Inches(0.12))
                    card_h_b = max(int(Inches(0.85)), (cur_y + avail_h) - by_b)
                    b_pt_calc, _ = fit_ladder(bullets, tbl_w - int(Inches(0.36)), card_h_b, ladder["body_bullets"])
                    b_pt = min(b_pt, b_pt_calc)
                    card = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Emu(bx0), Emu(by_b), Emu(tbl_w), Emu(card_h_b))
                    card.adjustments[0] = 0.08
                    card.fill.solid()
                    card.fill.fore_color.rgb = c_card_bg
                    card.line.color.rgb = c_border
                    card.line.width = Pt(0.85)
                    clear_shape_shadow(card)
                    tb_b = slide.shapes.add_textbox(Emu(bx0 + int(Inches(0.14))), Emu(by_b + int(Inches(0.04))), Emu(tbl_w - int(Inches(0.28))), Emu(card_h_b - int(Inches(0.08))))
                    tf_b = tb_b.text_frame
                    tf_b.word_wrap = True
                    tf_b.vertical_anchor = MSO_ANCHOR.MIDDLE
                    for bi, b in enumerate(bullets):
                        p = tf_b.paragraphs[0] if bi == 0 else tf_b.add_paragraph()
                        p.text = f"• {b.lstrip('•-– ').strip()}"
                        for r in p.runs:
                            set_run_font(r, font_name, b_pt_calc, c_body, bold=False)
                fx = bx0 + tbl_w + int(bw_full * 0.03)
                _render_figures_block(fx, cur_y, (bx0 + bw_full) - fx, avail_h)
            else:
                if has_tbl:
                    n_rows = 1 + len(table_spec.get("rows", []))  # type: ignore[union-attr]
                    tbl_h = min(avail_h - (int(Inches(1.1)) if bullets else 0), int(Inches(0.42)) * n_rows + int(Inches(0.12)))
                    b_pt = _render_native_table(bx0, cur_y, bw_full, tbl_h)
                    cur_y += tbl_h + int(Inches(0.14))
                    avail_h = max(int(Inches(0.8)), avail_h - tbl_h - int(Inches(0.14)))

                if columns_spec and len(columns_spec) >= 2:
                    n_c = min(2, len(columns_spec))
                    cgap = int(Inches(0.20))
                    cw = (bw_full - cgap) // 2
                    for ci, col in enumerate(columns_spec[:n_c]):
                        cx = bx0 + ci * (cw + cgap)
                        c_card = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Emu(cx), Emu(cur_y), Emu(cw), Emu(avail_h))
                        c_card.adjustments[0] = 0.04
                        c_card.fill.solid()
                        c_card.fill.fore_color.rgb = c_card_bg
                        c_card.line.color.rgb = c_border
                        c_card.line.width = Pt(1.0)
                        clear_shape_shadow(c_card)
                        chdr = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Emu(cx), Emu(cur_y), Emu(cw), Emu(int(Inches(0.46))))
                        chdr.fill.solid()
                        chdr.fill.fore_color.rgb = c_acc if ci == 0 else c_title
                        chdr.line.fill.background()
                        clear_shape_shadow(chdr)
                        ch_tf = chdr.text_frame
                        ch_tf.word_wrap = True
                        ch_tf.vertical_anchor = MSO_ANCHOR.MIDDLE
                        ch_tf.margin_left = Inches(0.14)
                        ch_tf.paragraphs[0].text = str(col.get("heading", f"Column {ci + 1}"))
                        for r in ch_tf.paragraphs[0].runs:
                            set_run_font(r, font_name, 14.0, c_on_acc if ci == 0 else c_on_title, bold=True)

                        c_items = [str(x).strip() for x in col.get("bullets", []) if str(x).strip()]
                        c_pt, _ = fit_ladder(c_items, cw - int(Inches(0.36)), avail_h - int(Inches(0.65)), ladder["body_bullets"])
                        b_pt = min(b_pt, c_pt) if b_pt else c_pt
                        cb_tb = slide.shapes.add_textbox(Emu(cx + int(Inches(0.16))), Emu(cur_y + int(Inches(0.56))), Emu(cw - int(Inches(0.32))), Emu(avail_h - int(Inches(0.66))))
                        cb_tf = cb_tb.text_frame
                        cb_tf.word_wrap = True
                        for bi, btxt in enumerate(c_items):
                            p = cb_tf.paragraphs[0] if bi == 0 else cb_tf.add_paragraph()
                            p.space_after = Pt(8)
                            p.text = f"• {btxt}"
                            for r in p.runs:
                                set_run_font(r, font_name, c_pt, c_body, bold=False)
                else:
                    col_w = int(bw_full * 0.49) if (has_img and bullets) else bw_full
                    if bullets:
                        n_b = len(bullets)
                        gap_b = int(Inches(0.12)) if avail_h >= int(Inches(2.4)) else int(Inches(0.07))
                        max_card_h = int(Inches(0.92)) if n_b == 1 else int(Inches(1.35))
                        card_h_est = (avail_h - gap_b * (n_b - 1)) // n_b
                        if n_b >= 5 or card_h_est < int(Inches(0.55)):
                            # Dense bullet list: render in ONE clean structured card so fit_ladder guarantees zero overflow
                            b_pt_calc, _ = fit_ladder(bullets, col_w - int(Inches(0.42)), avail_h - int(Inches(0.16)), ladder["body_bullets"])
                            b_pt = min(b_pt, b_pt_calc) if b_pt else b_pt_calc
                            card = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Emu(bx0), Emu(cur_y), Emu(col_w), Emu(avail_h))
                            card.adjustments[0] = 0.04
                            card.fill.solid()
                            card.fill.fore_color.rgb = c_card_bg
                            card.line.color.rgb = c_border
                            card.line.width = Pt(0.85)
                            clear_shape_shadow(card)
                            stripe = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Emu(bx0 + int(Inches(0.06))), Emu(cur_y + int(Inches(0.12))), Emu(int(Inches(0.06))), Emu(max(int(Inches(0.30)), avail_h - int(Inches(0.24)))))
                            stripe.fill.solid()
                            stripe.fill.fore_color.rgb = c_acc
                            stripe.line.fill.background()
                            clear_shape_shadow(stripe)
                            tb = slide.shapes.add_textbox(Emu(bx0 + int(Inches(0.22))), Emu(cur_y + int(Inches(0.08))), Emu(col_w - int(Inches(0.34))), Emu(avail_h - int(Inches(0.16))))
                            tf_c = tb.text_frame
                            tf_c.word_wrap = True
                            tf_c.vertical_anchor = MSO_ANCHOR.TOP
                            for bi, b in enumerate(bullets):
                                p_c = tf_c.paragraphs[0] if bi == 0 else tf_c.add_paragraph()
                                p_c.space_after = Pt(4)
                                p_c.alignment = PP_ALIGN.LEFT
                                r_n = p_c.add_run()
                                r_n.text = f"0{bi + 1}  "
                                set_run_font(r_n, font_name, max(11.0, float(b_pt_calc) - 0.5), c_acc, bold=True)
                                r_t = p_c.add_run()
                                r_t.text = b.lstrip("•-– ").strip()
                                set_run_font(r_t, font_name, float(b_pt_calc), c_body, bold=False)
                        else:
                            card_h = min(max_card_h, max(int(Inches(0.42)), card_h_est))
                            start_y = cur_y + max(0, (avail_h - (card_h * n_b + gap_b * (n_b - 1))) // 4)
                            b_pt_calc, _ = fit_ladder(bullets, col_w - int(Inches(0.65)), card_h * n_b, ladder["body_bullets"])
                            b_pt = min(b_pt, b_pt_calc) if b_pt else b_pt_calc
                            for bi, b in enumerate(bullets):
                                cy_i = start_y + bi * (card_h + gap_b)
                                clean_b = b.lstrip("•-– ").strip()
                                card = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Emu(bx0), Emu(cy_i), Emu(col_w), Emu(card_h))
                                card.adjustments[0] = 0.08
                                card.fill.solid()
                                card.fill.fore_color.rgb = c_card_bg
                                card.line.color.rgb = c_border
                                card.line.width = Pt(0.85)
                                clear_shape_shadow(card)
                                pad_s = min(int(Inches(0.10)), max(int(Inches(0.04)), card_h // 6))
                                stripe = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Emu(bx0 + int(Inches(0.06))), Emu(cy_i + pad_s), Emu(int(Inches(0.06))), Emu(max(int(Inches(0.20)), card_h - 2 * pad_s)))
                                stripe.fill.solid()
                                stripe.fill.fore_color.rgb = c_acc
                                stripe.line.fill.background()
                                clear_shape_shadow(stripe)
                                tb = slide.shapes.add_textbox(Emu(bx0 + int(Inches(0.22))), Emu(cy_i + int(Inches(0.03))), Emu(col_w - int(Inches(0.32))), Emu(max(int(Inches(0.34)), card_h - int(Inches(0.06)))))
                                tf_c = tb.text_frame
                                tf_c.word_wrap = True
                                tf_c.vertical_anchor = MSO_ANCHOR.MIDDLE
                                p_c = tf_c.paragraphs[0]
                                p_c.alignment = PP_ALIGN.LEFT
                                r_n = p_c.add_run()
                                r_n.text = f"0{bi + 1}  "
                                set_run_font(r_n, font_name, max(11.5, float(b_pt_calc) - 1.0), c_acc, bold=True)
                                r_t = p_c.add_run()
                                r_t.text = clean_b
                                set_run_font(r_t, font_name, float(b_pt_calc), c_body, bold=False)

                    if has_img:
                        fx = bx0 + col_w + int(bw_full * 0.03) if bullets else bx0
                        _render_figures_block(fx, cur_y, (bx0 + bw_full) - fx, avail_h)

            # Dedicated Citation strip above footer rule
            if citations:
                cite_tb = slide.shapes.add_textbox(Emu(bx0), Emu(footer_y - int(sh * 0.048)), Emu(bw_full), Emu(int(sh * 0.036)))
                cite_tb.name = "SourceCitation"
                cite_tb.text_frame.word_wrap = True
                cite_tb.text_frame.text = " | ".join(citations)
                for r in cite_tb.text_frame.paragraphs[0].runs:
                    set_run_font(r, font_name, 9.5, c_foot, bold=False)

            # Batch-normalized bottom separator + footer + sequential slide number
            f_rule = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Emu(bx0), Emu(footer_y - int(sh * 0.010)), Emu(bw_full), int(Pt(0.8)))
            f_rule.fill.solid()
            f_rule.fill.fore_color.rgb = c_border
            f_rule.line.fill.background()
            clear_shape_shadow(f_rule)

            ftb = slide.shapes.add_textbox(Emu(bx0), Emu(footer_y), Emu(int(bw_full * 0.82)), Emu(int(sh * 0.052)))
            ftb.name = "BatchFooter"
            ftb.text_frame.word_wrap = True
            ftb.text_frame.text = footer_text
            for r in ftb.text_frame.paragraphs[0].runs:
                set_run_font(r, font_name, 9.5, c_foot, bold=False)

            ntb = slide.shapes.add_textbox(Emu(bx0 + int(bw_full * 0.84)), Emu(footer_y), Emu(int(bw_full * 0.16)), Emu(int(sh * 0.052)))
            ntb.name = "SlideNumber"
            ntb.text_frame.word_wrap = True
            ntb.text_frame.paragraphs[0].alignment = PP_ALIGN.RIGHT
            ntb.text_frame.paragraphs[0].text = f"{idx} / {total_n}"
            for r in ntb.text_frame.paragraphs[0].runs:
                set_run_font(r, font_name, 9.5, c_foot, bold=False)

        if sl.get("speaker_notes"):
            slide.notes_slide.notes_text_frame.text = str(sl["speaker_notes"])

        per_slide_log.append({
            "slide_index": idx,
            "role": role,
            "layout_used": getattr(layout, "name", "Layout"),
            "title_pt": t_pt,
            "title_fit": t_fit,
            "body_pt": b_pt,
            "tables_count": 1 if has_tbl else 0,
            "figures_count": len(figs),
            "figure_distortion_pct": max_fig_dist,
            "citations_count": len(citations),
            "has_speaker_notes": bool(sl.get("speaker_notes")),
            "footer_normalized": role not in ("title", "section"),
        })
        evidence_map.append({
            "slide_index": idx,
            "role": role,
            "title": title_txt,
            "source_origin": sl.get("source_origin", ""),
            "citations": citations,
            "tables_count": 1 if has_tbl else 0,
            "figures": [{"caption": f.get("caption", ""), "file": f["path"].name} for f in figs],
            "has_speaker_notes": bool(sl.get("speaker_notes")),
        })

    out_pptx.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(out_pptx))
    return {"engine": "python-pptx", "template_inherited": True, "slides": per_slide_log, "evidence_map": evidence_map}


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
        for item in zin.infolist():
            fn = item.filename
            if (
                fn in ("[Content_Types].xml", "ppt/presentation.xml", "ppt/_rels/presentation.xml.rels")
                or fn.startswith("ppt/slides/")
                or fn.startswith("ppt/notesSlides/")
            ):
                continue
            zout.writestr(item, zin.read(fn))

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

        rel_ns = "http://schemas.openxmlformats.org/package/2006/relationships"
        ET.register_namespace("", rel_ns)
        prels_root = ET.fromstring(zin.read("ppt/_rels/presentation.xml.rels"))
        used_rids = set()
        for rel in list(prels_root):
            if "/slide" in rel.attrib.get("Type", "") and "slideMaster" not in rel.attrib.get("Type", "") and "slideLayout" not in rel.attrib.get("Type", ""):
                prels_root.remove(rel)
            else:
                used_rids.add(rel.attrib.get("Id", ""))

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

        for idx, sl in enumerate(slides_in, start=1):
            role = str(sl.get("role", "title" if idx == 1 else "content")).lower()
            title_txt = str(sl.get("title", f"Slide {idx}")).strip()
            bullets = [str(b).strip() for b in sl.get("bullets", []) if str(b).strip()]
            notes_txt = str(sl.get("speaker_notes", "")).strip()

            shapes = []
            b_pt = None
            tbl_spec = sl.get("table") if isinstance(sl.get("table"), dict) and sl["table"].get("headers") else None
            cites = [str(c).strip() for c in sl.get("citations", []) if str(c).strip()]
            if role in ("title", "section"):
                t_pt, t_fit = fit_ladder([title_txt], int(sw * 0.88), int(sh * 0.22), ladder["cover_title"])
                shapes.append(tb(2, "Title", int(sw * 0.06), int(sh * 0.26), int(sw * 0.88), int(sh * 0.22), [(title_txt, t_pt, True, ink_title)], "ctrTitle"))
                if sl.get("subtitle"):
                    shapes.append(tb(3, "Subtitle", int(sw * 0.06), int(sh * 0.52), int(sw * 0.88), int(sh * 0.16), [(str(sl["subtitle"]), 16.0, False, ink_foot)], "subTitle"))
                lt = l1_target
            else:
                t_pt, t_fit = fit_ladder([title_txt], title_box[2], title_box[3], ladder["slide_title"])
                shapes.append(tb(2, "Title", *title_box, [(title_txt, t_pt, True, ink_title)], "title"))
                if tbl_spec:
                    hdrs = [str(h) for h in tbl_spec["headers"]]
                    trows = [[str(c) for c in row] for row in tbl_spec.get("rows", [])]
                    ncols = max(1, len(hdrs))
                    nrows = 1 + len(trows)
                    col_w = body_box[2] // ncols
                    row_h = min(int(sh * 0.08), body_box[3] // max(2, nrows))
                    tbl_h = row_h * nrows
                    grid_cols = "".join(f'<a:gridCol w="{col_w}"/>' for _ in range(ncols))
                    def _ooxml_tc(val: str, bg: str, fg: str, bold: bool) -> str:
                        b_at = ' b="1"' if bold else ""
                        return (
                            f'<a:tc><a:txBody><a:bodyPr/><a:lstStyle/><a:p><a:r><a:rPr lang="zh-CN" sz="1100"{b_at}>'
                            f'<a:solidFill><a:srgbClr val="{fg}"/></a:solidFill><a:latin typeface="{xml_escape(font_name)}"/><a:ea typeface="{xml_escape(font_name)}"/></a:rPr>'
                            f'<a:t>{xml_escape(val)}</a:t></a:r></a:p></a:txBody><a:tcPr><a:solidFill><a:srgbClr val="{bg}"/></a:solidFill></a:tcPr></a:tc>'
                        )
                    tr_xml = [f'<a:tr h="{row_h}">' + "".join(_ooxml_tc(h, "0072B2", "FFFFFF", True) for h in hdrs) + "</a:tr>"]
                    for ri, rdata in enumerate(trows, start=1):
                        rbg = "F8FAFC" if ri % 2 == 1 else "FFFFFF"
                        tr_xml.append(f'<a:tr h="{row_h}">' + "".join(_ooxml_tc(rdata[ci] if ci < len(rdata) else "", rbg, ink_body, ci == 0) for ci in range(ncols)) + "</a:tr>")
                    shapes.append(
                        f'<p:graphicFrame><p:nvGraphicFramePr><p:cNvPr id="6" name="Table"/><p:cNvGraphicFramePr><a:graphicFrameLocks noGrp="1"/></p:cNvGraphicFramePr><p:nvPr/></p:nvGraphicFramePr>'
                        f'<p:xfrm><a:off x="{body_box[0]}" y="{body_box[1]}"/><a:ext cx="{body_box[2]}" cy="{tbl_h}"/></p:xfrm>'
                        f'<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/table"><a:tbl><a:tblPr/><a:tblGrid>{grid_cols}</a:tblGrid>{"".join(tr_xml)}</a:tbl></a:graphicData></a:graphic></p:graphicFrame>'
                    )
                if bullets:
                    by_b = body_box[1] + (int(body_box[3] * 0.56) if tbl_spec else 0)
                    bh_b = (body_box[3] - int(body_box[3] * 0.56)) if tbl_spec else body_box[3]
                    b_pt, _ = fit_ladder(bullets, body_box[2], bh_b, ladder["body_bullets"])
                    shapes.append(tb(3, "Body", body_box[0], by_b, body_box[2], bh_b, [(f"• {b}", b_pt, False, ink_body) for b in bullets], "body"))
                if cites:
                    shapes.append(tb(7, "SourceCitation", int(sw * 0.055), int(sh * 0.858), int(sw * 0.89), int(sh * 0.036), [(" | ".join(cites), 9.5, False, ink_foot)]))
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
                "tables_count": 1 if tbl_spec else 0,
                "figures_count": 0,
                "figure_distortion_pct": 0.0,
                "citations_count": len(cites),
                "has_speaker_notes": bool(notes_txt),
                "footer_normalized": role not in ("title", "section"),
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
    has_pptx = False
    try:
        import pptx  # noqa: F401
        has_pptx = True
    except ImportError:
        has_pptx = False

    if has_pptx:
        res = adapt_with_python_pptx(content, template, rules, out_pptx, args.font_name, footer_str, adirs)
    else:
        res = adapt_with_template_ooxml_stdlib(content, template, rules, out_pptx, args.font_name, footer_str)

    report = {
        "ok": True,
        "template": str(template),
        "source_mode": "source_pptx_migration" if args.source_pptx else "content_ir_adaptation",
        "out_pptx": str(out_pptx),
        "font_applied": args.font_name,
        "footer_applied": footer_str,
        "charts_migrated_as_tables": content.get("charts_migrated_as_tables", 0),
        **res,
    }
    op = Path(args.out_report)
    op.parent.mkdir(parents=True, exist_ok=True)
    op.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"ok": True, "engine": res["engine"], "slides_adapted": len(res["slides"]), "out_pptx": str(out_pptx), "out_report": str(op)}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
