#!/usr/bin/env python3
"""Phase-0 environment, font, Office toolchain, starting-deck & template probe (Challenge 7)."""

from __future__ import annotations

import argparse
import importlib.util
import json
import platform
import re
import shutil
import subprocess
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

PREFERRED_CJK = ["Noto Sans CJK SC", "Source Han Sans SC", "WenQuanYi Micro Hei", "Microsoft YaHei", "PingFang SC", "SimHei"]
PREFERRED_LATIN = ["Liberation Sans", "DejaVu Sans", "Calibri", "Arial", "Helvetica"]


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
        p = subprocess.run(["fc-list", ":", "family"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=15)
        if p.returncode == 0:
            for ln in p.stdout.splitlines():
                for fam in ln.split(","):
                    f = fam.strip()
                    if f and f not in installed:
                        installed.append(f)
    low = {f.lower(): f for f in installed}
    cjk = [low[f.lower()] for f in PREFERRED_CJK if f.lower() in low]
    latin = [low[f.lower()] for f in PREFERRED_LATIN if f.lower() in low]
    return {
        "fc_list_available": bool(shutil.which("fc-list")),
        "recommended_cjk": cjk[0] if cjk else "Noto Sans CJK SC",
        "recommended_latin": latin[0] if latin else "DejaVu Sans",
    }


def classify_pptx(path: Path) -> dict[str, Any]:
    info: dict[str, Any] = {"path": str(path), "bytes": path.stat().st_size, "slides": 0, "layouts": 0, "masters": 0, "role_guess": "template"}
    try:
        with zipfile.ZipFile(path, "r") as zf:
            names = zf.namelist()
            s_cnt = len([n for n in names if re.match(r"^ppt/slides/slide\d+\.xml$", n)])
            info["slides"] = s_cnt
            info["masters"] = len([n for n in names if re.match(r"^ppt/slideMasters/slideMaster\d+\.xml$", n)])
            info["layouts"] = len([n for n in names if re.match(r"^ppt/slideLayouts/slideLayout\d+\.xml$", n)])
            low_name = path.name.lower()
            if "template" in low_name or "master" in low_name or s_cnt <= 1:
                info["role_guess"] = "template"
            else:
                info["role_guess"] = "starting_deck"
    except Exception as exc:
        info["error"] = str(exc)
    return info


def main() -> int:
    parser = argparse.ArgumentParser(description="Probe Harbor case, starting PPTX, templates, PDFs, and Office tools.")
    parser.add_argument("--case-json", default="/input/case.json")
    parser.add_argument("--input-dir")
    parser.add_argument("--out")
    args = parser.parse_args()

    case_path = Path(args.case_json)
    case_data = json.loads(case_path.read_text(encoding="utf-8-sig")) if case_path.exists() else {}
    in_dir = Path(args.input_dir) if args.input_dir else (case_path.parent if case_path.exists() else Path("/input"))

    pptx_files, pdfs, tables, images, texts = [], [], [], [], []
    if in_dir.exists() and in_dir.is_dir():
        for p in sorted(in_dir.rglob("*")):
            if not p.is_file():
                continue
            ext = p.suffix.lower()
            if ext in (".pptx", ".potx"):
                pptx_files.append(classify_pptx(p))
            elif ext == ".pdf":
                pdfs.append(str(p))
            elif ext in (".csv", ".tsv", ".xlsx", ".json"):
                tables.append(str(p))
            elif ext in (".png", ".jpg", ".jpeg", ".svg"):
                images.append(str(p))
            elif ext in (".md", ".txt", ".tex"):
                texts.append(str(p))

    has_starting = any(x["role_guess"] == "starting_deck" for x in pptx_files)
    report = {
        "ok": True,
        "platform": {"os": platform.system(), "python": platform.python_version()},
        "case": {
            "found": case_path.exists(),
            "case_id": case_data.get("case_id") or case_data.get("id") or "",
            "required_output_fields": extract_output_contract(case_data),
        },
        "recommended_mode": "patch" if has_starting else "generate",
        "discovered": {"pptx_files": pptx_files, "pdfs": pdfs, "tables": tables, "images": images, "texts": texts},
        "python_packages": {m: bool(importlib.util.find_spec(m)) for m in ["pptx", "pymupdf", "PIL", "lxml"]},
        "cli_tools": {c: bool(shutil.which(c)) for c in ["soffice", "libreoffice", "pdftotext", "pdftoppm", "fc-list"]},
        "fonts": probe_fonts(),
    }
    enc = json.dumps(report, ensure_ascii=False, indent=2)
    if args.out:
        op = Path(args.out)
        op.parent.mkdir(parents=True, exist_ok=True)
        op.write_text(enc + "\n", encoding="utf-8")
    print(enc)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
