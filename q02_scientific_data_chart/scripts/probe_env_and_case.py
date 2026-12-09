#!/usr/bin/env python3
"""Phase-0 environment, font, toolstack, and Harbor case inspector for Challenge 2 (source_value_chart)."""

from __future__ import annotations

import argparse
import hashlib
import importlib
import json
import os
import platform
import shutil
import subprocess
import sys
import warnings
from pathlib import Path
from typing import Any


TABLE_EXTS = {".csv", ".tsv", ".xlsx", ".xls", ".json", ".jsonl", ".ndjson"}
VECTOR_EXTS = {".svg", ".eps", ".ps"}
DOC_EXTS = {".pdf", ".pptx", ".docx", ".md", ".txt"}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".webp"}

PYTHON_PACKAGES = [
    ("matplotlib", "matplotlib"),
    ("seaborn", "seaborn"),
    ("pandas", "pandas"),
    ("numpy", "numpy"),
    ("scipy", "scipy"),
    ("openpyxl", "openpyxl"),
    ("PIL", "PIL"),
    ("pptx", "pptx"),
    ("lxml", "lxml"),
    ("cairosvg", "cairosvg"),
    ("pymupdf", "pymupdf"),
    ("playwright", "playwright"),
]

CLI_TOOLS = [
    "fc-list",
    "inkscape",
    "rsvg-convert",
    "pdftoppm",
    "pdftotext",
    "pdfinfo",
    "gs",
    "soffice",
    "chromium",
    "google-chrome",
]


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def probe_python_packages() -> dict[str, dict[str, Any]]:
    results: dict[str, dict[str, Any]] = {}
    for label, mod_name in PYTHON_PACKAGES:
        available = False
        version = None
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            try:
                mod = importlib.import_module(mod_name)
                available = True
                version = str(getattr(mod, "__version__", getattr(mod, "version", "installed")))
            except Exception:
                if mod_name == "pymupdf":
                    try:
                        mod = importlib.import_module("fitz")
                        available = True
                        version = str(getattr(mod, "__version__", "installed"))
                    except Exception:
                        pass
        results[label] = {"available": available, "version": version}
    return results


def probe_cli_tools() -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for tool in CLI_TOOLS:
        found = shutil.which(tool)
        out[tool] = {"available": bool(found), "path": found}
    return out


def discover_fonts() -> dict[str, Any]:
    latin_candidates = [
        "Arial",
        "Helvetica",
        "Liberation Sans",
        "DejaVu Sans",
        "Times New Roman",
        "Liberation Serif",
        "DejaVu Serif",
    ]
    cjk_candidates = [
        "Noto Sans CJK SC",
        "Noto Serif CJK SC",
        "Source Han Sans SC",
        "WenQuanYi Micro Hei",
        "WenQuanYi Zen Hei",
        "Droid Sans Fallback",
        "Microsoft YaHei",
        "SimHei",
        "SimSun",
        "PingFang SC",
    ]
    info: dict[str, Any] = {
        "method": "none",
        "cjk_fonts_found": [],
        "latin_fonts_found": [],
        "recommended_latin": "DejaVu Sans",
        "recommended_cjk": None,
    }

    fc_list = shutil.which("fc-list")
    if fc_list:
        info["method"] = "fc-list"
        try:
            proc_zh = subprocess.run(
                [fc_list, ":lang=zh", "family"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=10,
                check=False,
            )
            zh_families = sorted(
                {
                    part.strip()
                    for line in proc_zh.stdout.splitlines()
                    for part in line.split(",")
                    if part.strip()
                }
            )
            info["cjk_fonts_found"] = zh_families[:40]

            proc_all = subprocess.run(
                [fc_list, ":", "family"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=10,
                check=False,
            )
            all_families = {
                part.strip()
                for line in proc_all.stdout.splitlines()
                for part in line.split(",")
                if part.strip()
            }
            info["latin_fonts_found"] = [f for f in latin_candidates if f in all_families]
            for cand in latin_candidates:
                if cand in all_families:
                    info["recommended_latin"] = cand
                    break
            for cand in cjk_candidates:
                if cand in all_families or cand in zh_families:
                    info["recommended_cjk"] = cand
                    break
            if not info["recommended_cjk"] and zh_families:
                info["recommended_cjk"] = zh_families[0]
            return info
        except Exception as exc:
            info["fc_list_error"] = str(exc)

    win_fonts = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    if win_fonts.exists():
        info["method"] = "windows_fonts_dir"
        existing = {p.name.lower() for p in win_fonts.iterdir() if p.is_file()}
        win_latin_map = [
            ("arial.ttf", "Arial"),
            ("times.ttf", "Times New Roman"),
            ("segoeui.ttf", "Segoe UI"),
            ("calibri.ttf", "Calibri"),
        ]
        win_cjk_map = [
            ("msyh.ttc", "Microsoft YaHei"),
            ("simhei.ttf", "SimHei"),
            ("simsun.ttc", "SimSun"),
            ("deng.ttf", "DengXian"),
        ]
        for fname, family in win_latin_map:
            if fname in existing:
                info["latin_fonts_found"].append(family)
        for fname, family in win_cjk_map:
            if fname in existing:
                info["cjk_fonts_found"].append(family)
        if info["latin_fonts_found"]:
            info["recommended_latin"] = info["latin_fonts_found"][0]
        if info["cjk_fonts_found"]:
            info["recommended_cjk"] = info["cjk_fonts_found"][0]

    return info


def extract_output_contract(case_data: dict[str, Any]) -> dict[str, Any]:
    contract = case_data.get("output_contract")
    required_fields: list[str] = []
    if isinstance(contract, dict):
        if isinstance(contract.get("required_fields"), list):
            required_fields.extend(str(x) for x in contract["required_fields"])
        if isinstance(contract.get("required"), list):
            required_fields.extend(str(x) for x in contract["required"])
        fields_obj = contract.get("fields")
        if isinstance(fields_obj, dict):
            required_fields.extend(str(k) for k in fields_obj.keys())
        elif isinstance(fields_obj, list):
            for item in fields_obj:
                if isinstance(item, str):
                    required_fields.append(item)
                elif isinstance(item, dict) and "name" in item:
                    required_fields.append(str(item["name"]))
        schema_obj = contract.get("schema")
        if isinstance(schema_obj, dict):
            if isinstance(schema_obj.get("required"), list):
                required_fields.extend(str(x) for x in schema_obj["required"])
            if isinstance(schema_obj.get("properties"), dict):
                required_fields.extend(str(k) for k in schema_obj["properties"].keys())
        if not required_fields:
            for k in contract.keys():
                if k not in {"description", "notes", "format", "version"}:
                    required_fields.append(str(k))
    elif isinstance(contract, list):
        required_fields.extend(str(x) for x in contract)

    deduped = list(dict.fromkeys(required_fields))
    return {
        "present": contract is not None,
        "raw": contract,
        "extracted_fields": deduped,
    }


def scan_input_files(input_dir: Path, case_path: Path | None) -> dict[str, list[dict[str, Any]]]:
    buckets: dict[str, list[dict[str, Any]]] = {
        "tables": [],
        "vectors": [],
        "documents": [],
        "images": [],
        "other": [],
    }
    if not input_dir.exists() or not input_dir.is_dir():
        return buckets

    case_resolved = case_path.resolve() if case_path and case_path.exists() else None
    for path in sorted(input_dir.rglob("*")):
        if not path.is_file():
            continue
        if case_resolved and path.resolve() == case_resolved:
            continue
        ext = path.suffix.lower()
        entry = {
            "name": path.name,
            "relative_path": str(path.relative_to(input_dir)).replace("\\", "/"),
            "path": str(path.resolve()),
            "ext": ext,
            "size_bytes": path.stat().st_size,
            "sha256": sha256_file(path),
        }
        if ext in TABLE_EXTS:
            buckets["tables"].append(entry)
        elif ext in VECTOR_EXTS:
            buckets["vectors"].append(entry)
        elif ext in DOC_EXTS:
            buckets["documents"].append(entry)
        elif ext in IMAGE_EXTS:
            buckets["images"].append(entry)
        else:
            buckets["other"].append(entry)
    return buckets


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Inspect Harbor runtime environment, fonts, plotting packages, case.json, task.md, and input data files."
    )
    parser.add_argument("--case", default="/input/case.json", help="Path to case.json (default: /input/case.json)")
    parser.add_argument("--task", default=None, help="Optional path to task.md")
    parser.add_argument("--input-dir", default=None, help="Directory to scan for input data tables and SVG/PDF assets")
    parser.add_argument("--resources", default=None, help="Optional path to environment/resources.yaml")
    parser.add_argument("--out", default=None, help="Output JSON path (prints to stdout if omitted)")
    args = parser.parse_args()

    case_path = Path(args.case)
    case_info: dict[str, Any] = {
        "path": str(case_path),
        "exists": case_path.exists(),
        "case_id": None,
        "workorder": None,
        "output_contract": {"present": False, "raw": None, "extracted_fields": []},
        "keys": [],
    }
    if case_path.exists():
        try:
            raw_case = json.loads(case_path.read_text(encoding="utf-8"))
            if isinstance(raw_case, dict):
                case_info["case_id"] = raw_case.get("case_id") or raw_case.get("id")
                case_info["workorder"] = raw_case.get("workorder") or raw_case.get("task_type")
                case_info["keys"] = list(raw_case.keys())
                case_info["output_contract"] = extract_output_contract(raw_case)
                case_info["raw_preview"] = {
                    k: v
                    for k, v in raw_case.items()
                    if k in {"case_id", "id", "workorder", "title", "prompt", "instruction", "task", "inputs", "files", "style", "target_journal"}
                }
        except Exception as exc:
            case_info["parse_error"] = str(exc)

    task_candidates = [Path(args.task)] if args.task else [Path("/input/task.md"), Path("task.md")]
    task_info: dict[str, Any] = {"found": False, "path": None, "char_count": 0, "preview": ""}
    for cand in task_candidates:
        if cand.exists() and cand.is_file():
            content = cand.read_text(encoding="utf-8", errors="replace")
            task_info = {
                "found": True,
                "path": str(cand.resolve()),
                "char_count": len(content),
                "preview": content[:1200],
            }
            break

    res_candidates = (
        [Path(args.resources)]
        if args.resources
        else [Path("environment/resources.yaml"), Path("/input/environment/resources.yaml")]
    )
    resources_info: dict[str, Any] = {"found": False, "path": None, "preview": ""}
    for cand in res_candidates:
        if cand.exists() and cand.is_file():
            content = cand.read_text(encoding="utf-8", errors="replace")
            resources_info = {
                "found": True,
                "path": str(cand.resolve()),
                "preview": content[:1000],
            }
            break

    if args.input_dir:
        scan_dir = Path(args.input_dir)
    elif case_path.exists():
        scan_dir = case_path.parent
    else:
        scan_dir = Path("/input")

    packages = probe_python_packages()
    cli_tools = probe_cli_tools()
    fonts = discover_fonts()
    discovered_files = scan_input_files(scan_dir, case_path if case_path.exists() else None)

    has_mpl = packages["matplotlib"]["available"]
    has_svg_raster = bool(
        has_mpl
        or packages["cairosvg"]["available"]
        or cli_tools["rsvg-convert"]["available"]
        or cli_tools["inkscape"]["available"]
    )
    report: dict[str, Any] = {
        "schema_version": "1.0",
        "platform": {
            "os": platform.system(),
            "release": platform.release(),
            "python_version": platform.python_version(),
            "python_executable": sys.executable,
            "cwd": str(Path.cwd()),
        },
        "case": case_info,
        "task_md": task_info,
        "resources_yaml": resources_info,
        "input_dir": str(scan_dir),
        "discovered_files": discovered_files,
        "python_packages": packages,
        "cli_tools": cli_tools,
        "fonts": fonts,
        "recommendations": {
            "chart_backend": "matplotlib" if has_mpl else "pure_svg",
            "can_export_pdf_png": has_svg_raster,
            "can_export_pptx": bool(packages["pptx"]["available"]),
            "xlsx_reader": "openpyxl" if packages["openpyxl"]["available"] else "stdlib_openxml_zip",
            "cjk_ready": bool(fonts.get("recommended_cjk")),
        },
    }

    encoded = json.dumps(report, ensure_ascii=False, indent=2)
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(encoded + "\n", encoding="utf-8")
        print(json.dumps({"ok": True, "out": str(out_path.resolve()), "backend": report["recommendations"]["chart_backend"]}, ensure_ascii=False))
    else:
        print(encoded)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
