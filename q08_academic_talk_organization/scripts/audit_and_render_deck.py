#!/usr/bin/env python3
"""Audit organized academic talk PPTX for overflow, non-redundant notes, Main+Backup partition, and render PDF/PNG previews (Challenge 8)."""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import shutil
import subprocess
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape as xml_escape

EMU_PER_PT = 12700


def tokenize(text: str) -> set[str]:
    low = (text or "").lower()
    w = set(re.findall(r"[a-z0-9]{2,}", low))
    cjk = [c for c in low if 0x4E00 <= ord(c) <= 0x9FFF]
    return w | {cjk[i] + cjk[i + 1] for i in range(len(cjk) - 1)}


def jaccard(a: set[str], b: set[str]) -> float:
    return (len(a & b) / max(1, len(a | b))) if (a and b) else 0.0


def inspect_pptx(pptx_path: Path) -> list[dict[str, Any]]:
    slides = []
    with zipfile.ZipFile(pptx_path, "r") as zf:
        names = set(zf.namelist())
        sfiles = sorted(
            [n for n in names if re.match(r"^ppt/slides/slide\d+\.xml$", n)],
            key=lambda s: int(re.search(r"slide(\d+)\.xml$", s).group(1)),  # type: ignore[union-attr]
        )
        for idx, sf in enumerate(sfiles, start=1):
            root = ET.fromstring(zf.read(sf))
            paras_all, overflows = [], []
            for sp in root.iter():
                if not sp.tag.endswith("}sp"):
                    continue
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
                                        v = int(rp.attrib["sz"]) / 100.0
                                        p_szs.append(v)
                                        found_sz.append(v)
                                    except ValueError:
                                        pass
                            paras.append(t)
                            para_sz.append((t, max(p_szs) if p_szs else 14.0))
                max_sz = max(found_sz) if found_sz else 14.0
                if paras:
                    paras_all.extend(paras)
                    ext = next((e for e in sp.iter() if e.tag.endswith("}ext")), None)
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
                                overflows.append({"text_head": paras[0][:40], "font_pt": max_sz})
            nf = f"ppt/notesSlides/notesSlide{idx}.xml"
            ntxt = ""
            if nf in names:
                nr = ET.fromstring(zf.read(nf))
                ntxt = " ".join("".join(x.text or "" for x in p.iter() if x.tag.endswith("}t")).strip() for p in nr.iter() if p.tag.endswith("}p")).strip()
            slides.append({
                "slide_index": idx,
                "title": paras_all[0] if paras_all else "",
                "paragraphs": paras_all,
                "overflows": overflows,
                "notes_len": len(ntxt),
                "notes_body_jaccard": round(jaccard(tokenize(" ".join(paras_all[1:])), tokenize(ntxt)), 3),
            })
    return slides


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
        p = subprocess.run([soffice, "--headless", "--convert-to", "pdf", "--outdir", str(out_pdf.parent), str(pptx_path)], capture_output=True, text=True, timeout=120)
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
                    '<rect width="960" height="54" fill="#0F4C81"/>',
                    f'<text x="26" y="34" font-family="DejaVu Sans, Arial, sans-serif" font-size="17" font-weight="700" fill="#FFFFFF">Slide {sl["slide_index"]}: {xml_escape(sl["title"][:72])}</text>',
                ]
                y = 92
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
    parser = argparse.ArgumentParser(description="Audit talk PPTX structure, overflow, speaker notes, and render previews.")
    parser.add_argument("--pptx", required=True)
    parser.add_argument("--plan-audit", help="Optional plan_validation.json from plan_talk_budget.py")
    parser.add_argument("--out-pdf")
    parser.add_argument("--out-png-dir")
    parser.add_argument("--out-audit", required=True)
    args = parser.parse_args()

    pptx_path = Path(args.pptx)
    slides = inspect_pptx(pptx_path)
    plan_audit = json.loads(Path(args.plan_audit).read_text(encoding="utf-8-sig")) if (args.plan_audit and Path(args.plan_audit).exists()) else {}

    issues: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    if plan_audit and not plan_audit.get("ok", True):
        issues.append({"code": "TALK_PLAN_BUDGET_FAILED", "plan_issues": plan_audit.get("issues", [])})

    for sl in slides:
        if sl["overflows"]:
            issues.append({"code": "TEXT_OVERFLOW_RISK", "slide": sl["slide_index"], "details": sl["overflows"]})
        if sl["slide_index"] > 1 and sl["notes_body_jaccard"] >= 0.65:
            warnings.append({"code": "REDUNDANT_SPEAKER_NOTES", "slide": sl["slide_index"], "jaccard": sl["notes_body_jaccard"]})

    render_res = render_previews(pptx_path, Path(args.out_pdf) if args.out_pdf else None, Path(args.out_png_dir) if args.out_png_dir else None, slides)
    report = {
        "ok": len(issues) == 0,
        "pptx": str(pptx_path),
        "total_slides": len(slides),
        "plan_validation_ok": plan_audit.get("ok", True) if plan_audit else True,
        "slides_audit": [{"slide_index": s["slide_index"], "title": s["title"], "overflow_count": len(s["overflows"]), "notes_len": s["notes_len"], "notes_body_jaccard": s["notes_body_jaccard"]} for s in slides],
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
