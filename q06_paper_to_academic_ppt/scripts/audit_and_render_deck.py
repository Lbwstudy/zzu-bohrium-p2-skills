#!/usr/bin/env python3
"""Audit PPTX structure, overflow, speaker-note non-redundancy, and evidence integrity, then render PDF/PNG previews.

Stdlib-first CLI tool for paper-to-academic-ppt-skill (Challenge 6).
Audits directly from OOXML ZIP/XML (works with or without python-pptx):
1. SlideMaster & SlideLayout inheritance check
2. Bullet density & quantitative CJK+Latin text-box overflow check
3. Speaker-notes presence & non-redundancy (token Jaccard similarity < 0.65)
4. Cross-check slide figure/table citations against paper_index.json (catches phantom Fig/Table refs!)
5. Real PDF + PNG slide rendering via LibreOffice (soffice) + pdftoppm/pymupdf;
   honestly reports software limitations if soffice is unavailable.
"""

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
REF_PAT = re.compile(r"\b((?:Fig(?:ure)?\.?|Table|Tab\.?)\s*\d+)", re.IGNORECASE)


def load_optional_json(path_str: str | None) -> dict[str, Any]:
    if not path_str or not Path(path_str).exists():
        return {}
    return json.loads(Path(path_str).read_text(encoding="utf-8-sig"))


def tokenize_for_overlap(text: str) -> set[str]:
    low = (text or "").lower()
    words = set(re.findall(r"[a-z0-9]{2,}", low))
    cjk_chars = [c for c in low if 0x4E00 <= ord(c) <= 0x9FFF]
    bigrams = {cjk_chars[i] + cjk_chars[i + 1] for i in range(len(cjk_chars) - 1)}
    return words | bigrams


def jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / max(1, len(a | b))


def inspect_pptx_ooxml(pptx_path: Path) -> dict[str, Any]:
    slides_data: list[dict[str, Any]] = []
    with zipfile.ZipFile(pptx_path, "r") as zf:
        names = set(zf.namelist())
        masters = sorted(n for n in names if re.match(r"^ppt/slideMasters/slideMaster\d+\.xml$", n))
        layouts = sorted(n for n in names if re.match(r"^ppt/slideLayouts/slideLayout\d+\.xml$", n))
        slide_files = sorted(
            [n for n in names if re.match(r"^ppt/slides/slide\d+\.xml$", n)],
            key=lambda s: int(re.search(r"slide(\d+)\.xml$", s).group(1)),  # type: ignore[union-attr]
        )

        for idx, sf in enumerate(slide_files, start=1):
            root = ET.fromstring(zf.read(sf))
            texts: list[str] = []
            overflow_risks: list[dict[str, Any]] = []
            shape_count = 0
            for sp in root.iter():
                if not sp.tag.endswith("}sp"):
                    continue
                shape_count += 1
                paras: list[str] = []
                para_sz: list[tuple[str, float]] = []
                found_sz: list[float] = []
                for p in sp.iter():
                    if p.tag.endswith("}p"):
                        ptxt = "".join(t.text or "" for t in p.iter() if t.tag.endswith("}t")).strip()
                        if ptxt:
                            p_szs = []
                            for rp in p.iter():
                                if rp.tag.endswith("}rPr") and rp.attrib.get("sz"):
                                    try:
                                        v = int(rp.attrib["sz"]) / 100.0
                                        p_szs.append(v)
                                        found_sz.append(v)
                                    except ValueError:
                                        pass
                            paras.append(ptxt)
                            para_sz.append((ptxt, max(p_szs) if p_szs else 14.0))
                max_sz_pt = max(found_sz) if found_sz else 14.0
                if paras:
                    texts.extend(paras)
                    # Estimate box overflow from <a:ext cx="..." cy="..."/> using per-paragraph font sizes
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
                                overflow_risks.append({
                                    "text_head": paras[0][:40],
                                    "font_pt": max_sz_pt,
                                    "est_height_pt": round(need_h, 1),
                                    "box_height_pt": round(h_pt, 1),
                                })

            # Extract paired speaker notes
            notes_file = f"ppt/notesSlides/notesSlide{idx}.xml"
            notes_text = ""
            if notes_file in names:
                nroot = ET.fromstring(zf.read(notes_file))
                notes_text = "\n".join(
                    "".join(t.text or "" for t in p.iter() if t.tag.endswith("}t")).strip()
                    for p in nroot.iter()
                    if p.tag.endswith("}p")
                ).strip()

            title_text = texts[0] if texts else ""
            body_text = "\n".join(texts[1:])
            overlap = round(jaccard(tokenize_for_overlap(body_text), tokenize_for_overlap(notes_text)), 3)

            slides_data.append({
                "slide_index": idx,
                "title": title_text,
                "paragraphs": texts,
                "shape_count": shape_count,
                "overflow_risks": overflow_risks,
                "notes_length": len(notes_text),
                "notes_body_jaccard": overlap,
                "cited_refs": sorted(set(m.group(1) for m in REF_PAT.finditer("\n".join(texts)))),
            })

    return {
        "master_count": len(masters),
        "layout_count": len(layouts),
        "slide_count": len(slides_data),
        "slides": slides_data,
    }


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


def render_deck_previews(pptx_path: Path, out_pdf: Path | None, out_png_dir: Path | None, slide_summaries: list[dict[str, Any]]) -> dict[str, Any]:
    res: dict[str, Any] = {"soffice_available": False, "preview_mode": "none", "pdf": None, "pngs": [], "limitations": []}
    soffice = find_soffice()

    if soffice and out_pdf:
        res["soffice_available"] = True
        out_pdf.parent.mkdir(parents=True, exist_ok=True)
        cmd = [soffice, "--headless", "--convert-to", "pdf", "--outdir", str(out_pdf.parent), str(pptx_path)]
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        conv_pdf = out_pdf.parent / f"{pptx_path.stem}.pdf"
        if p.returncode == 0 and conv_pdf.exists():
            if conv_pdf.resolve() != out_pdf.resolve():
                shutil.move(str(conv_pdf), str(out_pdf))
            res["preview_mode"] = "libreoffice_soffice"
            res["pdf"] = {"path": str(out_pdf), "bytes": out_pdf.stat().st_size}
            if out_png_dir:
                out_png_dir.mkdir(parents=True, exist_ok=True)
                try:
                    import pymupdf  # type: ignore

                    doc = pymupdf.open(str(out_pdf))
                    res["pdf"]["page_count"] = len(doc)
                    for i, pg in enumerate(doc, start=1):
                        png_p = out_png_dir / f"slide_{i:02d}.png"
                        pg.get_pixmap(dpi=150, alpha=False).save(str(png_p))
                        res["pngs"].append(str(png_p))
                    doc.close()
                except Exception:
                    if shutil.which("pdftoppm"):
                        subprocess.run(["pdftoppm", "-png", "-r", "150", str(out_pdf), str(out_png_dir / "slide")], capture_output=True)
                        res["pngs"] = [str(x) for x in sorted(out_png_dir.glob("slide*.png"))]
            return res
        res["limitations"].append(f"LibreOffice conversion failed: {p.stderr.strip()[:200]}")

    # Honest local fallback wireframe review sheet when soffice is not installed
    res["limitations"].append("LibreOffice (soffice) not installed in current environment; generated honest OOXML wireframe review preview via PyMuPDF.")
    try:
        import pymupdf  # type: ignore

        if out_pdf:
            out_pdf.parent.mkdir(parents=True, exist_ok=True)
            doc_out = pymupdf.open()
            if out_png_dir:
                out_png_dir.mkdir(parents=True, exist_ok=True)
            for sl in slide_summaries:
                lines_svg = [
                    '<svg xmlns="http://www.w3.org/2000/svg" width="960" height="540" viewBox="0 0 960 540">',
                    '<rect width="960" height="540" fill="#FFFFFF" stroke="#CBD5E1" stroke-width="2"/>',
                    '<rect x="0" y="0" width="960" height="56" fill="#1E3A5F"/>',
                    f'<text x="28" y="36" font-family="DejaVu Sans, Arial, sans-serif" font-size="18" font-weight="700" fill="#FFFFFF">Slide {sl["slide_index"]}: {xml_escape(sl["title"][:72])}</text>',
                ]
                y = 96
                for para in sl["paragraphs"][1:9]:
                    lines_svg.append(f'<text x="36" y="{y}" font-family="DejaVu Sans, Arial, sans-serif" font-size="13" fill="#1E293B">{xml_escape(para[:105])}</text>')
                    y += 32
                lines_svg.append(
                    f'<text x="28" y="520" font-family="DejaVu Sans, Arial, sans-serif" font-size="10" fill="#64748B">[Wireframe Preview - soffice unavailable] Notes chars: {sl["notes_length"]} | Notes/Body Overlap: {sl["notes_body_jaccard"]}</text>'
                )
                lines_svg.append("</svg>")
                svg_doc = pymupdf.open(stream="\n".join(lines_svg).encode("utf-8"), filetype="svg")
                pdf_b = svg_doc.convert_to_pdf()
                tmp_pdf = pymupdf.open("pdf", pdf_b)
                doc_out.insert_pdf(tmp_pdf)
                if out_png_dir:
                    png_p = out_png_dir / f"slide_{sl['slide_index']:02d}.png"
                    svg_doc[0].get_pixmap(dpi=120, alpha=False).save(str(png_p))
                    res["pngs"].append(str(png_p))
                tmp_pdf.close()
                svg_doc.close()
            doc_out.save(str(out_pdf))
            res["preview_mode"] = "ooxml_wireframe_preview_soffice_unavailable"
            res["pdf"] = {"path": str(out_pdf), "bytes": out_pdf.stat().st_size, "page_count": len(doc_out)}
            doc_out.close()
    except Exception as exc:
        res["limitations"].append(f"Wireframe fallback failed: {exc}")
    return res


def main() -> int:
    parser = argparse.ArgumentParser(description="Audit academic PPTX quality, evidence mapping, and render PDF/PNG previews.")
    parser.add_argument("--pptx", required=True, help="Input .pptx path")
    parser.add_argument("--evidence-map", help="Optional evidence_map.json path")
    parser.add_argument("--paper-index", help="Optional paper_index.json path to verify figure/table refs")
    parser.add_argument("--max-slides", type=int, default=0, help="Optional max slide limit (0 = no cap)")
    parser.add_argument("--out-pdf", help="Output rendered PDF path")
    parser.add_argument("--out-png-dir", help="Output directory for per-slide PNGs")
    parser.add_argument("--out-audit", required=True, help="Output deck_audit.json path")
    args = parser.parse_args()

    pptx_path = Path(args.pptx)
    if not pptx_path.exists():
        print(json.dumps({"ok": False, "error": f"PPTX not found: {pptx_path}"}), file=sys.stderr)
        return 1

    ooxml = inspect_pptx_ooxml(pptx_path)
    ev_map = load_optional_json(args.evidence_map)
    paper_idx = load_optional_json(args.paper_index)

    issues: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []

    if ooxml["master_count"] < 1 or ooxml["layout_count"] < 1:
        issues.append({"code": "MISSING_MASTER_OR_LAYOUT", "masters": ooxml["master_count"], "layouts": ooxml["layout_count"]})
    if args.max_slides > 0 and ooxml["slide_count"] > args.max_slides:
        issues.append({"code": "SLIDE_LIMIT_EXCEEDED", "actual": ooxml["slide_count"], "max_slides": args.max_slides})

    # Known figures/tables from paper_index.json
    known_ids = set()
    for item in paper_idx.get("figures", []) + paper_idx.get("tables", []):
        norm = re.sub(r"[^a-z0-9]+", "", str(item.get("id", "")).lower())
        if norm:
            known_ids.add(norm)

    for sl in ooxml["slides"]:
        if sl["overflow_risks"]:
            issues.append({"code": "TEXT_OVERFLOW_RISK", "slide": sl["slide_index"], "details": sl["overflow_risks"]})
        if sl["slide_index"] > 1:
            if sl["notes_length"] < 15:
                warnings.append({"code": "MISSING_OR_SHORT_NOTES", "slide": sl["slide_index"]})
            elif sl["notes_body_jaccard"] >= 0.65:
                warnings.append({"code": "REDUNDANT_SPEAKER_NOTES", "slide": sl["slide_index"], "jaccard": sl["notes_body_jaccard"]})
        if known_ids:
            for ref in sl["cited_refs"]:
                norm = re.sub(r"[^a-z0-9]+", "", ref.lower()).replace("figure", "fig").replace("table", "tab")
                matched = any(norm in k.replace("figure", "fig").replace("table", "tab") or k.replace("figure", "fig").replace("table", "tab") in norm for k in known_ids)
                if not matched:
                    warnings.append({"code": "UNVERIFIED_FIG_TABLE_REF", "slide": sl["slide_index"], "ref": ref})

    # Verify evidence_map coverage
    if ev_map:
        for es in ev_map.get("slides", []):
            if es.get("role") != "title" and not es.get("evidence_refs"):
                warnings.append({"code": "SLIDE_MISSING_EVIDENCE_REF", "slide": es.get("slide_index")})

    render_res = render_deck_previews(
        pptx_path,
        Path(args.out_pdf) if args.out_pdf else None,
        Path(args.out_png_dir) if args.out_png_dir else None,
        ooxml["slides"],
    )
    if render_res.get("pdf") and render_res["pdf"].get("page_count") and render_res["pdf"]["page_count"] != ooxml["slide_count"]:
        issues.append({"code": "PDF_PAGE_COUNT_MISMATCH", "pptx_slides": ooxml["slide_count"], "pdf_pages": render_res["pdf"]["page_count"]})

    report = {
        "ok": len(issues) == 0,
        "pptx": str(pptx_path),
        "ooxml_summary": {
            "masters": ooxml["master_count"],
            "layouts": ooxml["layout_count"],
            "slides": ooxml["slide_count"],
        },
        "slides_audit": [
            {
                "slide_index": s["slide_index"],
                "title": s["title"],
                "overflow_count": len(s["overflow_risks"]),
                "notes_length": s["notes_length"],
                "notes_body_jaccard": s["notes_body_jaccard"],
                "cited_refs": s["cited_refs"],
            }
            for s in ooxml["slides"]
        ],
        "render": render_res,
        "issues": issues,
        "warnings": warnings,
    }
    out_a = Path(args.out_audit)
    out_a.parent.mkdir(parents=True, exist_ok=True)
    out_a.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
