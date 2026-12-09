#!/usr/bin/env python3
"""Phase-0 environment, font, Office tools, and Harbor case/audience/time constraint probe (Challenge 8)."""

from __future__ import annotations

import argparse
import importlib.util
import json
import platform
import re
import shutil
import subprocess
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


def extract_talk_constraints(case_data: dict[str, Any], task_text: str) -> dict[str, Any]:
    hints: dict[str, Any] = {}
    for k in ("audience", "duration_minutes", "time_limit_min", "slide_limit", "max_slides", "report_goal", "language"):
        if k in case_data:
            hints[k] = case_data[k]
    m_min = re.search(r"(\d+)\s*(?:分钟|min(?:ute)?s?)", task_text, re.IGNORECASE)
    if m_min and "duration_minutes" not in hints:
        hints["duration_minutes_hint"] = int(m_min.group(1))
    m_sld = re.search(r"(\d+)\s*(?:页|slides?)", task_text, re.IGNORECASE)
    if m_sld and "max_slides" not in hints:
        hints["max_slides_hint"] = int(m_sld.group(1))
    return hints


def main() -> int:
    parser = argparse.ArgumentParser(description="Probe Harbor case, talk constraints (audience/time/slides), templates, and tools.")
    parser.add_argument("--case-json", default="/input/case.json")
    parser.add_argument("--task-md")
    parser.add_argument("--input-dir")
    parser.add_argument("--out")
    args = parser.parse_args()

    case_path = Path(args.case_json)
    case_data = json.loads(case_path.read_text(encoding="utf-8-sig")) if case_path.exists() else {}
    in_dir = Path(args.input_dir) if args.input_dir else (case_path.parent if case_path.exists() else Path("/input"))
    task_cands = [Path(args.task_md)] if args.task_md else [in_dir / "task.md", Path("/input/task.md"), Path.cwd() / "task.md"]
    task_path = next((p for p in task_cands if p and p.exists()), None)
    task_text = task_path.read_text(encoding="utf-8", errors="replace") if task_path else ""

    files = {"pdfs": [], "pptx": [], "texts": [], "tables": [], "images": []}
    if in_dir.exists() and in_dir.is_dir():
        for p in sorted(in_dir.rglob("*")):
            if not p.is_file():
                continue
            ext = p.suffix.lower()
            if ext == ".pdf":
                files["pdfs"].append(str(p))
            elif ext in (".pptx", ".potx"):
                files["pptx"].append(str(p))
            elif ext in (".md", ".txt", ".tex"):
                files["texts"].append(str(p))
            elif ext in (".csv", ".tsv", ".xlsx", ".json"):
                files["tables"].append(str(p))
            elif ext in (".png", ".jpg", ".jpeg", ".svg"):
                files["images"].append(str(p))

    report = {
        "ok": True,
        "platform": {"os": platform.system(), "python": platform.python_version()},
        "case": {
            "found": case_path.exists(),
            "case_id": case_data.get("case_id") or case_data.get("id") or "",
            "required_output_fields": extract_output_contract(case_data),
        },
        "talk_constraints": extract_talk_constraints(case_data, task_text),
        "discovered_inputs": files,
        "python_packages": {m: bool(importlib.util.find_spec(m)) for m in ["pptx", "pymupdf", "PIL"]},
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
