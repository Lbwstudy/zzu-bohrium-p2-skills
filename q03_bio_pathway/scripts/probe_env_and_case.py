#!/usr/bin/env python3
"""Phase-0 Environment & Case Inspector for biological-mechanism-pathway-skill (Q3).

Inspects /input/case.json, task.md, environment/resources.yaml, real source files
(PDF, CSV/TSV/XLSX, JSON, Markdown/TXT, existing SVG drafts), installed CJK/Latin
fonts (via fc-list with OS fallbacks), and available SVG/PDF/PNG rendering backends.
Writes structured findings to /app/work/env_probe.json.

Stdlib-first (Python 3.10+); automatically detects optional scientific/rendering tools.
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
import sys
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
SKILL_ROOT = SCRIPT_DIR.parent

PREFERRED_LATIN_FONTS = [
    "Helvetica",
    "Arial",
    "Liberation Sans",
    "DejaVu Sans",
    "Carlito",
    "Noto Sans",
    "Segoe UI",
]

PREFERRED_CJK_FONTS = [
    "Noto Sans CJK SC",
    "Source Han Sans SC",
    "Noto Sans SC",
    "WenQuanYi Micro Hei",
    "WenQuanYi Zen Hei",
    "Droid Sans Fallback",
    "Microsoft YaHei",
    "PingFang SC",
    "SimHei",
    "SimSun",
]

CLI_TOOLS = [
    "fc-list",
    "inkscape",
    "rsvg-convert",
    "soffice",
    "libreoffice",
    "pdftoppm",
    "pdftops",
    "pdftotext",
    "gs",
    "magick",
    "convert",
    "chromium",
    "chromium-browser",
    "google-chrome",
    "xelatex",
    "node",
]

PYTHON_MODULES = [
    "playwright",
    "cairosvg",
    "fitz",
    "PIL",
    "matplotlib",
    "lxml",
    "pandas",
    "openpyxl",
    "pdfplumber",
    "pypdf",
    "pytesseract",
    "yaml",
]


def safe_read_text(path: Path, max_chars: int = 200_000) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")[:max_chars]
    except OSError:
        return ""


def parse_simple_yaml(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    raw = safe_read_text(path)
    if importlib.util.find_spec("yaml") is not None:
        try:
            import yaml  # type: ignore

            loaded = yaml.safe_load(raw)
            return loaded if isinstance(loaded, dict) else {"items": loaded}
        except Exception:
            pass
    out: dict[str, Any] = {}
    for line in raw.splitlines():
        s = line.strip()
        if not s or s.startswith("#") or ":" not in s:
            continue
        k, v = s.split(":", 1)
        out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def discover_fonts() -> dict[str, Any]:
    families: set[str] = set()
    method = "fallback"
    fc_list = shutil.which("fc-list")
    if fc_list:
        try:
            proc = subprocess.run(
                [fc_list, ":", "family"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=10,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                method = "fc-list"
                for line in proc.stdout.splitlines():
                    for part in line.split(","):
                        name = part.strip()
                        if name:
                            families.add(name)
        except Exception:
            pass

    if not families:
        sys_name = platform.system().lower()
        if sys_name == "windows":
            method = "windows-defaults"
            families.update(["Arial", "Segoe UI", "Microsoft YaHei", "SimHei", "SimSun", "Calibri"])
        elif sys_name == "darwin":
            method = "macos-defaults"
            families.update(["Helvetica", "Arial", "PingFang SC", "Hiragino Sans GB"])
        else:
            method = "linux-fallback"
            families.update(["DejaVu Sans", "Liberation Sans", "Noto Sans CJK SC"])

    lower_map = {f.lower(): f for f in families}
    latin_found = [lower_map[f.lower()] for f in PREFERRED_LATIN_FONTS if f.lower() in lower_map]
    cjk_found = [lower_map[f.lower()] for f in PREFERRED_CJK_FONTS if f.lower() in lower_map]

    stack: list[str] = []
    if latin_found:
        stack.extend(latin_found[:2])
    else:
        stack.append("DejaVu Sans")
    if cjk_found:
        stack.extend(cjk_found[:2])
    stack.append("sans-serif")

    dedup_stack: list[str] = []
    for item in stack:
        if item not in dedup_stack:
            dedup_stack.append(item)

    return {
        "method": method,
        "installed_count": len(families),
        "latin_available": latin_found,
        "cjk_available": cjk_found,
        "has_cjk_font": bool(cjk_found),
        "recommended_latin": latin_found[0] if latin_found else "DejaVu Sans",
        "recommended_cjk": cjk_found[0] if cjk_found else None,
        "recommended_bilingual_stack": ", ".join(dedup_stack),
    }


def discover_backends() -> dict[str, Any]:
    cli = {t: shutil.which(t) for t in CLI_TOOLS}
    py_mods = {m: (importlib.util.find_spec(m) is not None) for m in PYTHON_MODULES}

    exporters: list[str] = []
    if cli.get("rsvg-convert"):
        exporters.append("rsvg-convert")
    if cli.get("inkscape"):
        exporters.append("inkscape")
    if py_mods.get("cairosvg"):
        exporters.append("cairosvg")
    if py_mods.get("playwright"):
        exporters.append("playwright")
    if py_mods.get("fitz"):
        exporters.append("pymupdf")

    return {
        "cli": {k: v for k, v in cli.items() if v},
        "python_modules": [k for k, v in py_mods.items() if v],
        "recommended_exporters": exporters,
    }


def extract_output_contract(case_data: dict[str, Any]) -> dict[str, Any]:
    oc = case_data.get("output_contract")
    required_keys: list[str] = []
    if isinstance(oc, dict):
        if isinstance(oc.get("required_fields"), list):
            required_keys = [str(k) for k in oc["required_fields"]]
        elif isinstance(oc.get("fields"), dict):
            required_keys = list(oc["fields"].keys())
        elif isinstance(oc.get("properties"), dict):
            required_keys = list(oc["properties"].keys())
        else:
            required_keys = [str(k) for k in oc.keys()]
    elif isinstance(oc, list):
        required_keys = [str(k) for k in oc]
    return {"raw": oc, "required_keys": required_keys}


def inspect_svg_brief(path: Path) -> dict[str, Any]:
    info: dict[str, Any] = {"valid_xml": False}
    try:
        tree = ET.parse(path)
        root = tree.getroot()
        info["valid_xml"] = True
        info["viewBox"] = root.attrib.get("viewBox")
        info["width"] = root.attrib.get("width")
        info["height"] = root.attrib.get("height")
        ids = [el.attrib["id"] for el in root.iter() if "id" in el.attrib]
        texts = ["".join(el.itertext()).strip() for el in root.iter() if el.tag.endswith("text")]
        info["id_count"] = len(ids)
        info["sample_ids"] = ids[:25]
        info["text_count"] = len([t for t in texts if t])
        info["sample_texts"] = [t for t in texts if t][:20]
    except Exception as exc:
        info["error"] = str(exc)
    return info


def inspect_table_brief(path: Path) -> dict[str, Any]:
    delim = "\t" if path.suffix.lower() == ".tsv" else ","
    try:
        with path.open("r", encoding="utf-8-sig", errors="replace", newline="") as f:
            reader = csv.reader(f, delimiter=delim)
            rows = []
            for idx, row in enumerate(reader):
                rows.append(row)
                if idx >= 5:
                    break
        return {
            "columns": rows[0] if rows else [],
            "sample_rows": rows[1:5],
            "preview_row_count": max(0, len(rows) - 1),
        }
    except Exception as exc:
        return {"error": str(exc)}


def scan_input_files(input_dir: Path) -> list[dict[str, Any]]:
    discovered: list[dict[str, Any]] = []
    if not input_dir.exists():
        return discovered
    for p in sorted(input_dir.rglob("*")):
        if not p.is_file():
            continue
        ext = p.suffix.lower()
        item: dict[str, Any] = {
            "path": str(p),
            "relpath": str(p.relative_to(input_dir)).replace("\\", "/"),
            "ext": ext,
            "size_bytes": p.stat().st_size,
        }
        if ext == ".svg":
            item["svg_info"] = inspect_svg_brief(p)
        elif ext in {".csv", ".tsv"}:
            item["table_info"] = inspect_table_brief(p)
        elif ext in {".md", ".txt", ".json"}:
            item["preview"] = safe_read_text(p, max_chars=800)
        discovered.append(item)
    return discovered


def detect_workflow_mode(task_text: str, case_data: dict[str, Any], discovered: list[dict[str, Any]]) -> dict[str, Any]:
    svg_files = [d["path"] for d in discovered if d["ext"] == ".svg"]
    table_files = [d["path"] for d in discovered if d["ext"] in {".csv", ".tsv", ".xlsx", ".xls"}]
    pdf_files = [d["path"] for d in discovered if d["ext"] == ".pdf"]
    blob = (task_text + "\n" + json.dumps(case_data, ensure_ascii=False)).lower()
    edit_hints = bool(re.search(r"\b(edit|modify|patch|revise|update existing|修改|编辑已有|修订|原图修改)\b", blob))

    if svg_files and edit_hints:
        mode = "source_preserving_edit"
    elif svg_files:
        mode = "source_preserving_edit_or_augment"
    else:
        mode = "generate_from_ir"

    return {
        "recommended_mode": mode,
        "has_existing_svg": bool(svg_files),
        "existing_svgs": svg_files,
        "data_tables": table_files,
        "pdf_sources": pdf_files,
        "edit_keyword_detected": edit_hints,
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Inspect Harbor case, biological pathway sources, fonts, and SVG export backends."
    )
    parser.add_argument("--case-json", default="/input/case.json", help="Path to /input/case.json")
    parser.add_argument("--input-dir", default=None, help="Input directory (defaults to case-json parent)")
    parser.add_argument("--task-md", default=None, help="Optional explicit task.md path")
    parser.add_argument("--resources-yaml", default="environment/resources.yaml", help="Optional resources.yaml path")
    parser.add_argument("--out", "--output", dest="output", default="/app/work/env_probe.json", help="Output JSON path")
    args = parser.parse_args()

    case_json_path = Path(args.case_json)
    input_dir = Path(args.input_dir) if args.input_dir else (case_json_path.parent if case_json_path.exists() else Path("/input"))

    case_data: dict[str, Any] = {}
    warnings: list[str] = []
    if case_json_path.is_file():
        try:
            case_data = json.loads(case_json_path.read_text(encoding="utf-8-sig"))
        except Exception as exc:
            warnings.append(f"Failed to parse case.json: {exc}")
    else:
        warnings.append(f"case.json not found at {case_json_path}")

    task_candidates = [
        Path(args.task_md) if args.task_md else None,
        input_dir / "task.md",
        Path("task.md"),
        Path("/input/task.md"),
    ]
    task_md_path = next((p for p in task_candidates if p and p.is_file()), None)
    task_text = safe_read_text(task_md_path) if task_md_path else ""

    resources_path = Path(args.resources_yaml)
    resources_data = parse_simple_yaml(resources_path) if resources_path.is_file() else {}

    discovered = scan_input_files(input_dir)
    fonts = discover_fonts()
    backends = discover_backends()
    output_contract = extract_output_contract(case_data)
    mode_info = detect_workflow_mode(task_text, case_data, discovered)

    report = {
        "skill": "biological-mechanism-pathway-skill",
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "skill_root": str(SKILL_ROOT),
        "runtime": {
            "python_version": sys.version.split()[0],
            "platform": platform.platform(),
            "cwd": str(Path.cwd()),
        },
        "case": {
            "case_json_path": str(case_json_path) if case_json_path.is_file() else None,
            "case_id": case_data.get("case_id") or case_data.get("id"),
            "workorder": case_data.get("workorder") or "biological_mechanism_pathway",
            "title": case_data.get("title") or case_data.get("name"),
            "task_md_path": str(task_md_path) if task_md_path else None,
            "task_md_preview": task_text[:1500],
            "output_contract": output_contract,
            "warnings": warnings,
        },
        "resources_yaml": {
            "path": str(resources_path) if resources_path.is_file() else None,
            "parsed": resources_data,
        },
        "input_files": discovered,
        "workflow_mode": mode_info,
        "fonts": fonts,
        "backends": backends,
    }

    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    summary = {
        "status": "ok",
        "output": str(out_path),
        "case_id": report["case"]["case_id"],
        "input_file_count": len(discovered),
        "recommended_mode": mode_info["recommended_mode"],
        "output_contract_keys": output_contract["required_keys"],
        "recommended_font_family": fonts["recommended_bilingual_stack"],
        "recommended_exporters": backends["recommended_exporters"],
    }
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
