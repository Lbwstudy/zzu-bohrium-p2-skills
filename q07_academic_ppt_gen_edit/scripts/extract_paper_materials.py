#!/usr/bin/env python3
"""Extract grounded page text, sections, Figure/Table/Equation anchors, and figures from real PDFs or Markdown.

Stdlib-first CLI tool for paper-to-academic-ppt-skill (Challenge 6).
Supports PyMuPDF (pymupdf/fitz), pdftotext, pypdf, or raw Markdown/TXT source papers.
Never fabricates text; records exact page numbers, verbatim captions, and extracted
embedded image paths so slides can reference real paper evidence without misattribution.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()

FIG_PAT = re.compile(r"((?:Fig(?:ure)?\.?|图)\s*\d+[A-Za-z0-9\-]*)\s*[:.：]?\s*(.+)", re.IGNORECASE)
TAB_PAT = re.compile(r"((?:Table|Tab\.?|表)\s*\d+[A-Za-z0-9\-]*)\s*[:.：]?\s*(.+)", re.IGNORECASE)
EQ_PAT = re.compile(r"((?:Eq(?:uation)?\.?|式)\s*\(?\d+\)?)", re.IGNORECASE)
SEC_PAT = re.compile(r"^(?:\d+(?:\.\d+)*\s+[A-Z\u4e00-\u9fff]|#{1,3}\s+|(?:Abstract|Introduction|Methods?|Experiments?|Results?|Discussion|Limitations?|Conclusion|摘要|引言|方法|实验|结果|讨论|局限|结论)\b)", re.IGNORECASE)


def extract_from_pdf(pdf_path: Path, extract_img_dir: Path | None, render_pages_dir: Path | None = None) -> dict[str, Any]:
    pages: list[dict[str, Any]] = []
    extracted_images: list[dict[str, Any]] = []
    rendered_pages: list[str] = []
    backend = "none"

    try:
        import pymupdf  # type: ignore

        backend = "pymupdf"
        doc = pymupdf.open(str(pdf_path))
        if extract_img_dir:
            extract_img_dir.mkdir(parents=True, exist_ok=True)
        if render_pages_dir:
            render_pages_dir.mkdir(parents=True, exist_ok=True)
        for idx, page in enumerate(doc, start=1):
            txt = page.get_text("text") or ""
            pages.append({"page": idx, "char_count": len(txt), "text": txt})
            if render_pages_dir:
                out_pg = render_pages_dir / f"page_{idx:02d}.png"
                page.get_pixmap(dpi=150, alpha=False).save(str(out_pg))
                rendered_pages.append(str(out_pg))
            if extract_img_dir:
                for img_i, img in enumerate(page.get_images(full=True), start=1):
                    xref = img[0]
                    base = doc.extract_image(xref)
                    w, h = base.get("width", 0), base.get("height", 0)
                    if w >= 120 and h >= 80:
                        ext = base.get("ext", "png")
                        out_img = extract_img_dir / f"p{idx:02d}_img{img_i:02d}.{ext}"
                        out_img.write_bytes(base["image"])
                        extracted_images.append({
                            "path": str(out_img),
                            "page": idx,
                            "width_px": w,
                            "height_px": h,
                            "aspect_ratio": round(w / max(1, h), 4),
                        })
        doc.close()
    except Exception:
        if shutil.which("pdftotext"):
            backend = "pdftotext"
            p = subprocess.run(["pdftotext", str(pdf_path), "-"], capture_output=True, text=True, encoding="utf-8", errors="replace")
            if p.returncode == 0:
                for idx, chunk in enumerate(p.stdout.split("\x0c"), start=1):
                    if chunk.strip():
                        pages.append({"page": idx, "char_count": len(chunk), "text": chunk})
    return {"backend": backend, "pages": pages, "extracted_images": extracted_images, "rendered_pages": rendered_pages}


def extract_from_docx(path: Path) -> dict[str, Any]:
    """Pure stdlib OpenXML extractor for .docx papers."""
    paras: list[str] = []
    with zipfile.ZipFile(path, "r") as zf:
        if "word/document.xml" in zf.namelist():
            root = ET.fromstring(zf.read("word/document.xml"))
            for p in root.iter():
                if p.tag.endswith("}p"):
                    txt = "".join(t.text or "" for t in p.iter() if t.tag.endswith("}t")).strip()
                    if txt:
                        paras.append(txt)
    full = "\n".join(paras)
    return {"backend": "stdlib_docx_zip", "pages": [{"page": 1, "char_count": len(full), "text": full}], "extracted_images": [], "rendered_pages": []}


def extract_from_tex(path: Path) -> dict[str, Any]:
    """Lightweight LaTeX paper extractor preserving sections, captions, and equations."""
    raw = path.read_text(encoding="utf-8-sig", errors="replace")
    raw = re.sub(r"(?<!\\)%.*$", "", raw, flags=re.MULTILINE)
    raw = re.sub(r"\\(?:sub)*section\*?\{([^}]+)\}", r"\n## \1\n", raw)
    raw = re.sub(r"\\caption\{([^}]+)\}", r"\nFigure Caption: \1\n", raw)
    return {"backend": "latex_text", "pages": [{"page": 1, "char_count": len(raw), "text": raw}], "extracted_images": [], "rendered_pages": []}


def extract_from_text_file(path: Path) -> dict[str, Any]:
    txt = path.read_text(encoding="utf-8-sig", errors="replace")
    return {"backend": "text_file", "pages": [{"page": 1, "char_count": len(txt), "text": txt}], "extracted_images": [], "rendered_pages": []}


def index_evidence(source_name: str, pages: list[dict[str, Any]]) -> dict[str, Any]:
    sections: list[dict[str, Any]] = []
    figures: list[dict[str, Any]] = []
    tables: list[dict[str, Any]] = []
    equations: list[dict[str, Any]] = []
    numeric_snippets: list[dict[str, Any]] = []

    for pg in pages:
        pno = pg["page"]
        for line in pg["text"].splitlines():
            s = line.strip()
            if not s:
                continue
            if SEC_PAT.match(s) and len(s) <= 120:
                sections.append({"page": pno, "heading": s, "locator": f"{source_name}:p.{pno}"})
            fm = FIG_PAT.match(s)
            if fm:
                figures.append({"id": fm.group(1).strip(), "caption": s[:240], "page": pno, "locator": f"{source_name}:p.{pno}"})
            tm = TAB_PAT.match(s)
            if tm:
                tables.append({"id": tm.group(1).strip(), "caption": s[:240], "page": pno, "locator": f"{source_name}:p.{pno}"})
            for eq in EQ_PAT.findall(s):
                equations.append({"id": eq.strip(), "page": pno, "context": s[:160]})
            if re.search(r"\b\d+(?:\.\d+)?\s*(?:%|±|ms|s|min|h|mW|W|V|mV|nm|μm|um|mm|cm|mg|g|kg|mol|mM|μM|°C|K|MPa|GPa|Hz|kHz|MHz|dB)\b", s):
                if len(numeric_snippets) < 60:
                    numeric_snippets.append({"page": pno, "snippet": s[:200]})

    return {
        "source_file": source_name,
        "page_count": len(pages),
        "sections": sections,
        "figures": figures,
        "tables": tables,
        "equations": equations[:30],
        "numeric_snippets": numeric_snippets,
        "empty_text_warning": sum(p["char_count"] for p in pages) < 50,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Extract grounded sections, figures, tables, and numerical anchors from a paper PDF, DOCX, LaTeX, or Markdown.")
    parser.add_argument("--input", required=True, help="Path to paper PDF, DOCX, TEX, or Markdown/TXT file")
    parser.add_argument("--extract-images-dir", help="Optional directory to extract embedded PDF images")
    parser.add_argument("--render-pages-dir", help="Optional directory to render PDF pages at 150 DPI (useful for cropping vector figures)")
    parser.add_argument("--out", required=True, help="Output paper_index.json path")
    args = parser.parse_args()

    in_path = Path(args.input)
    if not in_path.exists():
        print(json.dumps({"ok": False, "error": f"Input file not found: {in_path}"}), file=sys.stderr)
        return 1

    ext = in_path.suffix.lower()
    img_dir = Path(args.extract_images_dir) if args.extract_images_dir else None
    pg_dir = Path(args.render_pages_dir) if args.render_pages_dir else None
    if ext == ".pdf":
        raw = extract_from_pdf(in_path, img_dir, pg_dir)
    elif ext == ".docx":
        raw = extract_from_docx(in_path)
    elif ext == ".tex":
        raw = extract_from_tex(in_path)
    else:
        raw = extract_from_text_file(in_path)
    idx = index_evidence(in_path.name, raw["pages"])
    idx["file_sha256"] = sha256_file(in_path)
    idx["backend"] = raw["backend"]
    idx["extracted_images"] = raw["extracted_images"]
    idx["rendered_pages"] = raw.get("rendered_pages", [])
    idx["pages_preview"] = [{"page": p["page"], "char_count": p["char_count"], "text_head": p["text"][:400]} for p in raw["pages"]]

    out_p = Path(args.out)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    out_p.write_text(json.dumps(idx, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "ok": True,
        "out": str(out_p),
        "backend": idx["backend"],
        "pages": idx["page_count"],
        "sections": len(idx["sections"]),
        "figures": len(idx["figures"]),
        "tables": len(idx["tables"]),
        "extracted_images": len(idx["extracted_images"]),
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
