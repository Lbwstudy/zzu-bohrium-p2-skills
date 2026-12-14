#!/usr/bin/env python3
"""Audit generated/patched academic PPTX for terminology fidelity, master preservation, overflow, and render PDF/PNG previews (Challenge 7)."""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import shutil
import subprocess
import sys
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape as xml_escape

EMU_PER_PT = 12700


def load_optional_json(p: str | None) -> dict[str, Any]:
    if not p or not Path(p).exists():
        return {}
    return json.loads(Path(p).read_text(encoding="utf-8-sig"))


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


def inspect_pptx(pptx_path: Path) -> dict[str, Any]:
    slides = []
    full_text_parts = []
    with zipfile.ZipFile(pptx_path, "r") as zf:
        names = set(zf.namelist())
        slide_files = _ordered_slide_parts(zf)
        for idx, sf in enumerate(slide_files, start=1):
            root = ET.fromstring(zf.read(sf))
            paras_all = []
            overflows = []
            for sp in root.iter():
                if not sp.tag.endswith("}sp"):
                    continue
                paras: list[str] = []
                para_sz: list[tuple[str, float]] = []
                found_sz: list[float] = []
                for p in sp.iter():
                    if p.tag.endswith("}p"):
                        txt = "".join(t.text or "" for t in p.iter() if t.tag.endswith("}t")).strip()
                        if txt:
                            p_szs = []
                            for rp in p.iter():
                                if rp.tag.endswith("}rPr") and rp.attrib.get("sz"):
                                    try:
                                        v = int(rp.attrib["sz"]) / 100.0
                                        p_szs.append(v)
                                        found_sz.append(v)
                                    except ValueError:
                                        pass
                            paras.append(txt)
                            para_sz.append((txt, max(p_szs) if p_szs else 14.0))
                max_sz = max(found_sz) if found_sz else 14.0
                if paras:
                    paras_all.extend(paras)
                    ext = next((el for el in sp.iter() if el.tag.endswith("}ext")), None)
                    if ext is not None and ext.attrib.get("cx") and ext.attrib.get("cy"):
                        raw_cx, raw_cy = int(ext.attrib["cx"]), int(ext.attrib["cy"])
                        if raw_cx > 0 and raw_cy > 0:
                            w_pt = max(40.0, raw_cx / EMU_PER_PT - 10.0)
                            h_pt = max(24.0, raw_cy / EMU_PER_PT - 6.0)
                            need_h = sum(
                                max(1, math.ceil(sum((1.02 if ord(c) >= 0x2E80 else 0.56) for c in ln) * sz_p / w_pt)) * (sz_p * 1.32)
                                for ln, sz_p in para_sz
                            )
                            if need_h > h_pt * 1.18:
                                overflows.append({"text_head": paras[0][:40], "font_pt": max_sz})

            # Extract text from native tables (<a:tbl>) so glossary & empty-slide audits never miss table content
            table_texts: list[str] = []
            table_count = 0
            for tbl in root.iter():
                if tbl.tag.endswith("}tbl"):
                    table_count += 1
                    for tc in tbl.iter():
                        if tc.tag.endswith("}tc"):
                            for p in tc.iter():
                                if p.tag.endswith("}p"):
                                    tt = "".join(t.text or "" for t in p.iter() if t.tag.endswith("}t")).strip()
                                    if tt:
                                        table_texts.append(tt)

            pic_count = sum(1 for el in root.iter() if el.tag.endswith("}pic"))

            rf = f"ppt/slides/_rels/{Path(sf).name}.rels"
            rels_list = list(ET.fromstring(zf.read(rf))) if rf in names else []
            notes_f = next(
                (_resolve_rel_target(rel.attrib.get("Target", "")) for rel in rels_list if "notesSlide" in rel.attrib.get("Type", "")),
                f"ppt/notesSlides/notesSlide{idx}.xml",
            )
            notes_txt = ""
            if notes_f in names:
                nroot = ET.fromstring(zf.read(notes_f))
                notes_txt = " ".join("".join(t.text or "" for t in p.iter() if t.tag.endswith("}t")).strip() for p in nroot.iter() if p.tag.endswith("}p")).strip()
            full_text_parts.extend(paras_all)
            full_text_parts.extend(table_texts)
            full_text_parts.append(notes_txt)
            slides.append({
                "slide_index": idx,
                "title": paras_all[0] if paras_all else "",
                "paragraphs": paras_all,
                "table_texts": table_texts,
                "table_count": table_count,
                "pic_count": pic_count,
                "overflows": overflows,
                "notes_txt": notes_txt,
                "notes_len": len(notes_txt),
            })
    return {"slide_count": len(slides), "slides": slides, "full_text": "\n".join(full_text_parts)}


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


def render_previews(pptx_path: Path, out_pdf: Path | None, out_png_dir: Path | None, slides: list[dict[str, Any]]) -> dict[str, Any]:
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
            for sl in slides:
                svg = [
                    '<svg xmlns="http://www.w3.org/2000/svg" width="960" height="540" viewBox="0 0 960 540">',
                    '<rect width="960" height="540" fill="#FFFFFF" stroke="#CBD5E1" stroke-width="2"/>',
                    '<rect width="960" height="54" fill="#1B365D"/>',
                    f'<text x="26" y="34" font-family="DejaVu Sans, Arial, sans-serif" font-size="18" font-weight="700" fill="#FFFFFF">Slide {sl["slide_index"]}: {xml_escape(sl["title"][:70])}</text>',
                ]
                y = 94
                for para in sl["paragraphs"][1:9]:
                    svg.append(f'<text x="34" y="{y}" font-family="DejaVu Sans, Arial, sans-serif" font-size="13" fill="#1E293B">{xml_escape(para[:105])}</text>')
                    y += 32
                svg.append('</svg>')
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
    parser = argparse.ArgumentParser(description="Audit generated/edited PPTX for overflow, terminology lock, master preservation, and render previews.")
    parser.add_argument("--pptx", required=True)
    parser.add_argument("--diff-json", help="Optional slide_diff.json from deck_snapshot_diff.py")
    parser.add_argument("--glossary", action="append", default=[], help="Immutable scientific term/metric that must remain present (repeatable)")
    parser.add_argument("--max-slides", type=int, default=0, help="Optional maximum allowed slide count (0 = unlimited)")
    parser.add_argument("--out-pdf")
    parser.add_argument("--out-png-dir")
    parser.add_argument("--out-audit", required=True)
    args = parser.parse_args()

    pptx_path = Path(args.pptx)
    info = inspect_pptx(pptx_path)
    diff_data = load_optional_json(args.diff_json)

    issues: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []

    if diff_data and not diff_data.get("master_preserved", True):
        issues.append({"code": "MASTER_MUTATED_DURING_EDIT", "changed_parts": diff_data.get("changed_master_parts", [])})

    if args.max_slides and info["slide_count"] > args.max_slides:
        issues.append({"code": "SLIDE_LIMIT_EXCEEDED", "actual": info["slide_count"], "max_slides": args.max_slides})

    slides_with_notes = 0
    for sl in info["slides"]:
        if sl["overflows"]:
            issues.append({"code": "TEXT_OVERFLOW_RISK", "slide": sl["slide_index"], "details": sl["overflows"]})
        if not sl["paragraphs"] and sl["table_count"] == 0 and sl["pic_count"] == 0:
            warnings.append({"code": "EMPTY_SLIDE", "slide": sl["slide_index"]})
        if sl["notes_len"] > 0:
            slides_with_notes += 1
            body_toks = set(re.findall(r"[A-Za-z0-9_]+|[\u4e00-\u9fff]", " ".join(sl["paragraphs"][1:]).lower()))
            note_toks = set(re.findall(r"[A-Za-z0-9_]+|[\u4e00-\u9fff]", sl["notes_txt"].lower()))
            if body_toks and note_toks:
                jacc = len(body_toks & note_toks) / max(1, len(body_toks | note_toks))
                if jacc > 0.75:
                    warnings.append({"code": "REDUNDANT_SPEAKER_NOTES", "slide": sl["slide_index"], "jaccard": round(jacc, 2)})
        elif sl["slide_index"] > 1:
            warnings.append({"code": "MISSING_SPEAKER_NOTES", "slide": sl["slide_index"]})

    missing_terms = [t for t in args.glossary if t not in info["full_text"]]
    if missing_terms:
        issues.append({"code": "TERMINOLOGY_GLOSSARY_DRIFT", "missing_terms": missing_terms})

    render_res = render_previews(
        pptx_path,
        Path(args.out_pdf) if args.out_pdf else None,
        Path(args.out_png_dir) if args.out_png_dir else None,
        info["slides"],
    )

    report = {
        "ok": len(issues) == 0,
        "pptx": str(pptx_path),
        "slide_count": info["slide_count"],
        "slides_with_notes": slides_with_notes,
        "master_preserved": diff_data.get("master_preserved", True) if diff_data else True,
        "glossary_checked": len(args.glossary),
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
