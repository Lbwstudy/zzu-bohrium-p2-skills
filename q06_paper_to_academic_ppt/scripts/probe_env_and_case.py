#!/usr/bin/env python3
"""Phase-0 environment, font, PPTX/PDF toolchain, and Harbor case probe (Challenge 6)."""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import platform
import re
import shutil
import subprocess
import sys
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
    low_map = {f.lower(): f for f in installed}
    cjk = [low_map[f.lower()] for f in PREFERRED_CJK if f.lower() in low_map]
    latin = [low_map[f.lower()] for f in PREFERRED_LATIN if f.lower() in low_map]
    return {
        "fc_list_available": bool(shutil.which("fc-list")),
        "installed_count": len(installed),
        "recommended_cjk": cjk[0] if cjk else "Noto Sans CJK SC",
        "recommended_latin": latin[0] if latin else "DejaVu Sans",
        "matched_cjk": cjk,
        "matched_latin": latin,
    }


def quick_inspect_pptx(path: Path) -> dict[str, Any]:
    info: dict[str, Any] = {"path": str(path), "bytes": path.stat().st_size, "slides": 0, "layouts": [], "masters": 0}
    try:
        with zipfile.ZipFile(path, "r") as zf:
            names = zf.namelist()
            info["slides"] = len([n for n in names if re.match(r"^ppt/slides/slide\d+\.xml$", n)])
            info["masters"] = len([n for n in names if re.match(r"^ppt/slideMasters/slideMaster\d+\.xml$", n)])
            layouts = sorted([n for n in names if re.match(r"^ppt/slideLayouts/slideLayout\d+\.xml$", n)])
            for idx, ln in enumerate(layouts):
                root = ET.fromstring(zf.read(ln))
                c_sld = next((el for el in root.iter() if el.tag.endswith("}cSld")), None)
                lname = c_sld.attrib.get("name", f"Layout {idx}") if c_sld is not None else f"Layout {idx}"
                info["layouts"].append({"index": idx, "file": ln, "name": lname})
    except Exception as exc:
        info["error"] = str(exc)
    return info


def main() -> int:
    parser = argparse.ArgumentParser(description="Probe Harbor environment, fonts, Office tools, PDFs, and PPTX templates.")
    parser.add_argument("--case-json", default="/input/case.json", help="Path to /input/case.json")
    parser.add_argument("--task-md", help="Optional path to task.md")
    parser.add_argument("--input-dir", help="Input directory to scan (defaults to case.json parent)")
    parser.add_argument("--out", help="Output env_probe.json path")
    args = parser.parse_args()

    case_path = Path(args.case_json)
    case_data: dict[str, Any] = {}
    if case_path.exists():
        case_data = json.loads(case_path.read_text(encoding="utf-8-sig"))

    in_dir = Path(args.input_dir) if args.input_dir else (case_path.parent if case_path.exists() else Path("/input"))
    task_cands = [Path(args.task_md)] if args.task_md else [in_dir / "task.md", Path("/input/task.md"), Path.cwd() / "task.md"]
    task_path = next((p for p in task_cands if p and p.exists()), None)

    discovered = {"pdfs": [], "pptx_files": [], "images": [], "tables": [], "texts": []}
    if in_dir.exists() and in_dir.is_dir():
        for p in sorted(in_dir.rglob("*")):
            if not p.is_file():
                continue
            ext = p.suffix.lower()
            if ext == ".pdf":
                discovered["pdfs"].append({"path": str(p), "bytes": p.stat().st_size})
            elif ext in (".pptx", ".potx"):
                discovered["pptx_files"].append(quick_inspect_pptx(p))
            elif ext in (".png", ".jpg", ".jpeg", ".svg"):
                discovered["images"].append({"path": str(p), "bytes": p.stat().st_size})
            elif ext in (".csv", ".tsv", ".xlsx", ".json"):
                discovered["tables"].append({"path": str(p), "bytes": p.stat().st_size})
            elif ext in (".md", ".txt", ".tex"):
                discovered["texts"].append({"path": str(p), "bytes": p.stat().st_size})

    pkgs = {m: bool(importlib.util.find_spec(m)) for m in ["pptx", "pymupdf", "fitz", "pdfplumber", "pypdf", "PIL", "lxml", "matplotlib", "yaml"]}
    cli = {c: bool(shutil.which(c)) for c in ["soffice", "libreoffice", "pdftotext", "pdftoppm", "fc-list", "tesseract", "rsvg-convert"]}

    report = {
        "ok": True,
        "platform": {"os": platform.system(), "python": platform.python_version()},
        "case": {
            "found": case_path.exists(),
            "case_id": case_data.get("case_id") or case_data.get("id") or "",
            "required_output_fields": extract_output_contract(case_data),
            "top_keys": list(case_data.keys()),
        },
        "task_md": {"found": bool(task_path), "path": str(task_path) if task_path else None},
        "discovered_inputs": discovered,
        "python_packages": pkgs,
        "cli_tools": cli,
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
