#!/usr/bin/env python3
"""Phase 1 Intake: Environment, Font, Case Contract & Real Source Extractor (biological-mechanism-pathway-skill).

Single-command discovery tool:
- Probes Python packages, SVG/PDF renderers, and installed CJK/Latin fonts via fc-list.
- Reads /input/case.json, task.md, and all input files under /input/.
- Extracts PDF full text (via pymupdf/pdftotext), CSV/TSV/XLSX tables (columns & rows),
  and existing SVG structure (viewBox, layers, element IDs, text labels, colors).
- Recommends generate vs edit mode and emits /app/work/intake.json.
"""

from __future__ import annotations

import argparse
import csv
import importlib.util
import json
import platform
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

PREFERRED_CJK = [
    "Noto Sans CJK SC", "Source Han Sans SC", "WenQuanYi Micro Hei",
    "Microsoft YaHei", "PingFang SC", "SimHei",
]
PREFERRED_LATIN = ["Arial", "Helvetica", "Liberation Sans", "DejaVu Sans"]


def extract_output_contract(case_data: dict[str, Any]) -> list[str]:
    oc = case_data.get("output_contract")
    if isinstance(oc, dict):
        if isinstance(oc.get("required_fields"), list):
            return [str(x) for x in oc["required_fields"]]
        for k in ("fields", "properties"):
            if isinstance(oc.get(k), dict):
                return list(oc[k].keys())
        return [str(k) for k in oc.keys()]
    if isinstance(oc, list):
        return [str(x) for x in oc]
    return []


def probe_fonts() -> dict[str, Any]:
    installed: list[str] = []
    if shutil.which("fc-list"):
        try:
            p = subprocess.run(
                ["fc-list", ":", "family"],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=15,
            )
            if p.returncode == 0:
                for ln in p.stdout.splitlines():
                    for fam in ln.split(","):
                        f = fam.strip()
                        if f and f not in installed:
                            installed.append(f)
        except Exception:
            pass
    low = {f.lower(): f for f in installed}
    cjk = [low[f.lower()] for f in PREFERRED_CJK if f.lower() in low]
    latin = [low[f.lower()] for f in PREFERRED_LATIN if f.lower() in low]
    stack = []
    for f in (latin[:2] + cjk[:2] + ["DejaVu Sans", "Noto Sans CJK SC", "sans-serif"]):
        if f not in stack:
            stack.append(f)
    return {
        "fc_list_available": bool(shutil.which("fc-list")),
        "cjk_fonts": cjk,
        "latin_fonts": latin,
        "recommended_cjk": cjk[0] if cjk else "Noto Sans CJK SC",
        "recommended_latin": latin[0] if latin else "DejaVu Sans",
        "recommended_font_family": ", ".join(stack),
    }


def inspect_pdf(path: Path, max_chars: int = 24000) -> dict[str, Any]:
    info: dict[str, Any] = {"path": str(path), "pages": 0, "text_excerpt": "", "empty_text_warning": False}
    try:
        import pymupdf  # type: ignore

        doc = pymupdf.open(str(path))
        info["pages"] = len(doc)
        pages_txt = []
        for i, pg in enumerate(doc, start=1):
            t = pg.get_text("text").strip()
            if t:
                pages_txt.append(f"--- Page {i} ---\n{t}")
        doc.close()
        full = "\n".join(pages_txt)
        info["text_chars"] = len(full)
        info["text_excerpt"] = full[:max_chars]
        info["empty_text_warning"] = len(full.strip()) < 40
        return info
    except Exception:
        pass
    if shutil.which("pdftotext"):
        try:
            p = subprocess.run(["pdftotext", str(path), "-"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
            if p.returncode == 0:
                info["text_chars"] = len(p.stdout)
                info["text_excerpt"] = p.stdout[:max_chars]
                info["empty_text_warning"] = len(p.stdout.strip()) < 40
                return info
        except Exception:
            pass
    info["empty_text_warning"] = True
    return info


def inspect_table(path: Path) -> dict[str, Any]:
    ext = path.suffix.lower()
    info: dict[str, Any] = {"path": str(path), "columns": [], "row_count": 0, "sample_rows": []}
    try:
        if ext in (".csv", ".tsv"):
            delim = "\t" if ext == ".tsv" else ","
            with path.open("r", encoding="utf-8-sig", newline="") as f:
                rows = list(csv.DictReader(f, delimiter=delim))
            info["columns"] = list(rows[0].keys()) if rows else []
            info["row_count"] = len(rows)
            info["sample_rows"] = rows[:12]
        elif ext in (".xlsx", ".xls"):
            try:
                import openpyxl  # type: ignore

                wb = openpyxl.load_workbook(str(path), data_only=True, read_only=True)
                info["sheets"] = wb.sheetnames
                ws = wb[wb.sheetnames[0]]
                all_rows = [list(r) for r in ws.iter_rows(values_only=True)]
                if all_rows:
                    hdrs = [str(c if c is not None else f"col_{i}") for i, c in enumerate(all_rows[0])]
                    info["columns"] = hdrs
                    info["row_count"] = max(0, len(all_rows) - 1)
                    info["sample_rows"] = [dict(zip(hdrs, r)) for r in all_rows[1:13]]
                wb.close()
            except Exception as exc:
                info["error"] = str(exc)
    except Exception as exc:
        info["error"] = str(exc)
    return info


def inspect_svg(path: Path) -> dict[str, Any]:
    info: dict[str, Any] = {"path": str(path), "viewBox": "", "layers": [], "ids": [], "texts": [], "colors": []}
    try:
        root = ET.parse(path).getroot()
        info["viewBox"] = root.attrib.get("viewBox", "")
        layers, ids, texts, colors = [], [], [], set()
        for el in root.iter():
            ln = el.tag.split("}", 1)[-1]
            eid = el.attrib.get("id", "")
            if eid:
                ids.append(eid)
                if ln == "g" and ("layer" in eid.lower() or len(layers) < 12):
                    layers.append(eid)
            if ln == "text":
                t = "".join(el.itertext()).strip()
                if t:
                    texts.append({"id": eid, "text": t})
            for attr in ("fill", "stroke"):
                v = el.attrib.get(attr, "").strip()
                if v.startswith("#") and len(v) in (4, 7):
                    colors.add(v.upper())
        info["layers"] = layers[:20]
        info["ids"] = ids[:80]
        info["texts"] = texts[:80]
        info["colors"] = sorted(colors)[:30]
    except Exception as exc:
        info["error"] = str(exc)
    return info


def main() -> int:
    parser = argparse.ArgumentParser(description="Phase 1 intake for biological-mechanism-pathway-skill.")
    parser.add_argument("--case-json", default="/input/case.json")
    parser.add_argument("--input-dir")
    parser.add_argument("--out", default="/app/work/intake.json")
    args = parser.parse_args()

    case_path = Path(args.case_json)
    case_data = json.loads(case_path.read_text(encoding="utf-8-sig")) if case_path.is_file() else {}
    in_dir = Path(args.input_dir) if args.input_dir else (case_path.parent if case_path.is_file() else Path("/input"))

    task_md = ""
    for cand in (in_dir / "task.md", Path("/input/task.md")):
        if cand.is_file():
            task_md = cand.read_text(encoding="utf-8", errors="replace")
            break

    pdfs, tables, svgs, texts, images = [], [], [], [], []
    if in_dir.is_dir():
        for p in sorted(in_dir.rglob("*")):
            if not p.is_file() or p.name in ("case.json", "task.md"):
                continue
            ext = p.suffix.lower()
            if ext == ".pdf":
                pdfs.append(inspect_pdf(p))
            elif ext in (".csv", ".tsv", ".xlsx", ".xls"):
                tables.append(inspect_table(p))
            elif ext == ".svg":
                svgs.append(inspect_svg(p))
            elif ext in (".md", ".txt", ".json", ".tex"):
                texts.append({"path": str(p), "bytes": p.stat().st_size, "excerpt": p.read_text(encoding="utf-8", errors="replace")[:8000]})
            elif ext in (".png", ".jpg", ".jpeg", ".tif", ".tiff"):
                images.append(str(p))

    has_cjk = any(0x2E80 <= ord(c) <= 0x9FFF for c in task_md + json.dumps(case_data, ensure_ascii=False))
    mode = "edit" if svgs else "generate"
    preset = "Academic_CJK" if has_cjk else "Cell"

    report = {
        "ok": True,
        "skill": "biological-mechanism-pathway-skill",
        "workorder": "biological_mechanism_pathway",
        "platform": {"os": platform.system(), "python": platform.python_version()},
        "case": {
            "found": case_path.is_file(),
            "case_id": case_data.get("case_id") or case_data.get("id") or "unknown_case",
            "required_output_fields": extract_output_contract(case_data),
            "task_md_excerpt": task_md[:4000],
        },
        "recommended_mode": mode,
        "recommended_preset": preset,
        "language_hint": "zh" if has_cjk else "en",
        "fonts": probe_fonts(),
        "python_packages": {m: bool(importlib.util.find_spec(m)) for m in ["matplotlib", "numpy", "pandas", "PIL", "pymupdf", "cairosvg", "openpyxl"]},
        "cli_tools": {c: bool(shutil.which(c)) for c in ["rsvg-convert", "inkscape", "pdftotext", "pdftoppm", "fc-list"]},
        "inputs": {"pdfs": pdfs, "tables": tables, "svgs": svgs, "texts": texts, "images": images},
    }

    out_p = Path(args.out)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    out_p.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "ok": True,
        "out": str(out_p),
        "case_id": report["case"]["case_id"],
        "recommended_mode": mode,
        "recommended_preset": preset,
        "font": report["fonts"]["recommended_font_family"],
        "counts": {"pdfs": len(pdfs), "tables": len(tables), "svgs": len(svgs), "texts": len(texts), "images": len(images)},
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
