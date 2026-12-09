#!/usr/bin/env python3
"""Phase-0 environment, font, renderer, and Harbor case/task inspector.

Stdlib-first CLI tool for apparatus-tech-route-skill (Challenge 4).
Reads /input/case.json, task.md, environment/resources.yaml, discovers real
input files (PDF/MD/JSON/CSV/SVG/etc.), extracts output_contract keys, and
probes installed CJK/Latin fonts (fc-list) and SVG export backends.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any


PREFERRED_CJK_FONTS = [
    "Noto Sans CJK SC",
    "Noto Sans SC",
    "Source Han Sans SC",
    "Source Han Sans CN",
    "WenQuanYi Micro Hei",
    "WenQuanYi Zen Hei",
    "Microsoft YaHei",
    "PingFang SC",
    "SimHei",
    "Droid Sans Fallback",
    "AR PL UMing CN",
]

PREFERRED_LATIN_FONTS = [
    "DejaVu Sans",
    "Liberation Sans",
    "Arial",
    "Helvetica",
    "Noto Sans",
    "Segoe UI",
]

CLI_TOOLS = [
    "fc-list",
    "rsvg-convert",
    "inkscape",
    "cairosvg",
    "soffice",
    "pdftoppm",
    "pdftotext",
    "pdftops",
    "gs",
    "magick",
    "convert",
    "playwright",
    "chromium",
    "google-chrome",
]

PYTHON_MODULES = [
    "playwright",
    "cairosvg",
    "fitz",
    "pymupdf",
    "PIL",
    "lxml",
    "matplotlib",
    "pdfplumber",
    "pypdf",
    "pandas",
    "openpyxl",
    "yaml",
]

SOURCE_EXTENSIONS = {
    ".svg": "editable_svg",
    ".pdf": "pdf_document",
    ".md": "markdown_text",
    ".txt": "plain_text",
    ".json": "json_data",
    ".yaml": "yaml_data",
    ".yml": "yaml_data",
    ".csv": "tabular_csv",
    ".tsv": "tabular_tsv",
    ".xlsx": "spreadsheet_xlsx",
    ".docx": "word_document",
    ".pptx": "presentation_pptx",
    ".png": "raster_image",
    ".jpg": "raster_image",
    ".jpeg": "raster_image",
    ".tif": "raster_image",
    ".tiff": "raster_image",
}


def run_cmd_safe(cmd: list[str], timeout: int = 8) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
        return proc.returncode, proc.stdout, proc.stderr
    except Exception as exc:
        return -1, "", str(exc)


def probe_fonts() -> dict[str, Any]:
    """Discover installed CJK and Latin fonts via fc-list or OS fallback."""
    detected_families: set[str] = set()
    method = "none"

    if shutil.which("fc-list"):
        method = "fc-list"
        rc, out, _ = run_cmd_safe(["fc-list", ":", "family"])
        if rc == 0 and out:
            for line in out.splitlines():
                for fam in line.split(","):
                    cleaned = fam.strip()
                    if cleaned:
                        detected_families.add(cleaned)
    elif platform.system().lower() == "windows":
        method = "windows_fonts_dir"
        fonts_dir = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
        if fonts_dir.exists():
            win_map = {
                "msyh": "Microsoft YaHei",
                "simhei": "SimHei",
                "simsun": "SimSun",
                "deng": "DengXian",
                "arial": "Arial",
                "segoeui": "Segoe UI",
                "calibri": "Calibri",
                "notosanscjk": "Noto Sans CJK SC",
            }
            for entry in fonts_dir.iterdir():
                low = entry.stem.lower()
                for key, fam in win_map.items():
                    if key in low:
                        detected_families.add(fam)

    lower_lookup = {f.lower(): f for f in detected_families}
    cjk_available: list[str] = []
    for pref in PREFERRED_CJK_FONTS:
        if pref.lower() in lower_lookup:
            cjk_available.append(lower_lookup[pref.lower()])
        else:
            for fam in sorted(detected_families):
                if pref.lower() in fam.lower() and fam not in cjk_available:
                    cjk_available.append(fam)
                    break

    latin_available: list[str] = []
    for pref in PREFERRED_LATIN_FONTS:
        if pref.lower() in lower_lookup:
            latin_available.append(lower_lookup[pref.lower()])

    recommended_stack: list[str] = []
    for fam in cjk_available[:3] + latin_available[:2]:
        if fam not in recommended_stack:
            recommended_stack.append(fam)
    if not recommended_stack:
        recommended_stack = ["Noto Sans CJK SC", "DejaVu Sans"]
    recommended_stack.append("sans-serif")

    return {
        "probe_method": method,
        "total_families_detected": len(detected_families),
        "cjk_fonts_available": cjk_available,
        "latin_fonts_available": latin_available,
        "cjk_ready": len(cjk_available) > 0,
        "recommended_font_family": ", ".join(
            f"'{f}'" if " " in f else f for f in recommended_stack
        ),
    }


def probe_tools_and_modules() -> dict[str, Any]:
    cli_found: dict[str, str | None] = {t: shutil.which(t) for t in CLI_TOOLS}
    py_found: dict[str, bool] = {}
    for mod in PYTHON_MODULES:
        try:
            __import__(mod)
            py_found[mod] = True
        except Exception:
            py_found[mod] = False

    svg_to_png_backends: list[str] = []
    svg_to_pdf_backends: list[str] = []
    svg_to_eps_backends: list[str] = []

    if cli_found["rsvg-convert"]:
        svg_to_png_backends.append("rsvg-convert")
        svg_to_pdf_backends.append("rsvg-convert")
        svg_to_eps_backends.append("rsvg-convert")
    if cli_found["inkscape"]:
        svg_to_png_backends.append("inkscape")
        svg_to_pdf_backends.append("inkscape")
        svg_to_eps_backends.append("inkscape")
    if py_found["cairosvg"] or cli_found["cairosvg"]:
        svg_to_png_backends.append("cairosvg")
        svg_to_pdf_backends.append("cairosvg")
    if py_found["playwright"]:
        svg_to_png_backends.append("playwright")
        svg_to_pdf_backends.append("playwright")
    if py_found["fitz"] or py_found["pymupdf"]:
        svg_to_png_backends.append("pymupdf")
        svg_to_pdf_backends.append("pymupdf")
    if cli_found["magick"] or cli_found["convert"]:
        svg_to_png_backends.append("imagemagick")
    if cli_found["soffice"]:
        svg_to_pdf_backends.append("soffice")
    if cli_found["pdftops"] and svg_to_pdf_backends:
        svg_to_eps_backends.append("pdftops_via_pdf")

    return {
        "python_version": sys.version.split()[0],
        "platform": platform.platform(),
        "cli_tools": {k: v for k, v in cli_found.items() if v},
        "cli_missing": [k for k, v in cli_found.items() if not v],
        "python_modules": py_found,
        "recommended_backends": {
            "svg_to_png": svg_to_png_backends,
            "svg_to_pdf": svg_to_pdf_backends,
            "svg_to_eps": svg_to_eps_backends,
            "png_to_tiff": ["pillow"] if py_found["PIL"] else (["imagemagick"] if (cli_found["magick"] or cli_found["convert"]) else []),
        },
    }


def extract_output_contract(case_data: dict[str, Any]) -> dict[str, Any]:
    """Extract required top-level fields and file constraints from case.json."""
    contract = case_data.get("output_contract")
    required_keys: list[str] = []
    raw_contract: Any = contract

    if isinstance(contract, dict):
        if isinstance(contract.get("required_fields"), list):
            required_keys.extend(str(x) for x in contract["required_fields"])
        if isinstance(contract.get("fields"), dict):
            required_keys.extend(str(k) for k in contract["fields"].keys())
        elif isinstance(contract.get("fields"), list):
            required_keys.extend(str(x) for x in contract["fields"])
        if isinstance(contract.get("properties"), dict):
            required_keys.extend(str(k) for k in contract["properties"].keys())
        if isinstance(contract.get("required"), list):
            required_keys.extend(str(x) for x in contract["required"])
        # If flat key-value specification dict
        if not required_keys:
            for k in contract.keys():
                if k not in ("description", "notes", "version", "type", "schema"):
                    required_keys.append(str(k))
    elif isinstance(contract, list):
        required_keys.extend(str(x) for x in contract)

    dedup_keys = list(dict.fromkeys(required_keys))
    return {
        "present": contract is not None,
        "required_fields": dedup_keys,
        "raw": raw_contract,
    }


def inspect_task_md(task_path: Path | None) -> dict[str, Any]:
    if not task_path or not task_path.exists():
        return {"found": False, "path": str(task_path) if task_path else None}
    text = task_path.read_text(encoding="utf-8", errors="replace")
    headings = [line.strip() for line in text.splitlines() if line.strip().startswith("#")]
    low = text.lower()
    requested_formats = [
        ext for ext in ["svg", "pdf", "png", "eps", "tiff", "pptx", "json"]
        if re.search(rf"\b\.?{ext}\b", low)
    ]
    edit_hints = any(
        kw in low for kw in ["修改", "编辑", "修订", "更新", "modify", "edit", "patch", "revise", "existing svg"]
    )
    roadmap_hints = any(
        kw in low for kw in ["技术路线", "里程碑", "阶段", "roadmap", "milestone", "phase"]
    )
    apparatus_hints = any(
        kw in low for kw in ["装置", "管路", "反应", "阀门", "泵", "传感器", "apparatus", "reactor", "schematic", "flow"]
    )
    return {
        "found": True,
        "path": str(task_path),
        "char_count": len(text),
        "line_count": len(text.splitlines()),
        "headings": headings[:20],
        "requested_formats_mentioned": requested_formats,
        "mode_hints": {
            "mentions_source_edit": edit_hints,
            "mentions_tech_roadmap": roadmap_hints,
            "mentions_apparatus_or_flow": apparatus_hints,
        },
    }


def scan_input_files(input_dir: Path | None) -> list[dict[str, Any]]:
    if not input_dir or not input_dir.exists() or not input_dir.is_dir():
        return []
    discovered: list[dict[str, Any]] = []
    for path in sorted(input_dir.rglob("*")):
        if not path.is_file():
            continue
        ext = path.suffix.lower()
        kind = SOURCE_EXTENSIONS.get(ext, "other")
        try:
            size = path.stat().st_size
        except OSError:
            size = -1
        discovered.append({
            "path": str(path),
            "relative_path": str(path.relative_to(input_dir)),
            "name": path.name,
            "ext": ext,
            "kind": kind,
            "size_bytes": size,
        })
    return discovered


def read_resources_yaml(path: Path | None) -> dict[str, Any]:
    if not path or not path.exists():
        return {"found": False, "path": str(path) if path else None}
    raw = path.read_text(encoding="utf-8", errors="replace")
    parsed: Any = None
    try:
        import yaml  # type: ignore

        parsed = yaml.safe_load(raw)
    except Exception:
        # Lightweight line extraction fallback without PyYAML
        parsed = [line.strip() for line in raw.splitlines() if line.strip() and not line.strip().startswith("#")]
    return {"found": True, "path": str(path), "content": parsed}


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Phase-0 Harbor environment, font, renderer, and case/task inspector."
    )
    parser.add_argument(
        "--case-json",
        default="/input/case.json",
        help="Path to case.json (default: /input/case.json)",
    )
    parser.add_argument(
        "--task-md",
        default="",
        help="Path to task.md (auto-detects /input/task.md and ./task.md if omitted)",
    )
    parser.add_argument(
        "--input-dir",
        default="",
        help="Directory to scan for raw source files (defaults to parent of case.json)",
    )
    parser.add_argument(
        "--resources-yaml",
        default="",
        help="Optional path to environment/resources.yaml",
    )
    parser.add_argument(
        "--out",
        default="",
        help="Write JSON probe report to this file path (UTF-8)",
    )
    parser.add_argument(
        "--require-case",
        action="store_true",
        help="Exit non-zero if case.json is missing or invalid",
    )
    args = parser.parse_args()

    case_path = Path(args.case_json)
    case_info: dict[str, Any] = {"found": False, "path": str(case_path)}
    case_data: dict[str, Any] = {}

    if case_path.exists():
        try:
            case_data = json.loads(case_path.read_text(encoding="utf-8-sig"))
            if not isinstance(case_data, dict):
                raise ValueError("case.json root must be a JSON object")
            case_info = {
                "found": True,
                "path": str(case_path),
                "case_id": case_data.get("case_id") or case_data.get("id") or "",
                "workorder": case_data.get("workorder") or case_data.get("task_type") or "",
                "title": case_data.get("title") or "",
                "top_level_keys": list(case_data.keys()),
                "output_contract": extract_output_contract(case_data),
            }
        except Exception as exc:
            err = {"ok": False, "error": f"Failed to parse case.json: {exc}", "path": str(case_path)}
            print(json.dumps(err, ensure_ascii=False, indent=2), file=sys.stderr)
            return 2
    elif args.require_case:
        err = {"ok": False, "error": "case.json not found", "path": str(case_path)}
        print(json.dumps(err, ensure_ascii=False, indent=2), file=sys.stderr)
        return 2

    # Auto-detect task.md
    task_candidates: list[Path] = []
    if args.task_md:
        task_candidates.append(Path(args.task_md))
    else:
        task_candidates.extend([
            case_path.parent / "task.md",
            Path("/input/task.md"),
            Path.cwd() / "task.md",
        ])
    task_path = next((p for p in task_candidates if p.exists()), task_candidates[0] if task_candidates else None)

    input_dir = Path(args.input_dir) if args.input_dir else case_path.parent
    discovered_files = scan_input_files(input_dir)
    existing_svgs = [f["path"] for f in discovered_files if f["kind"] == "editable_svg"]

    res_candidates = (
        [Path(args.resources_yaml)]
        if args.resources_yaml
        else [Path("environment/resources.yaml"), Path("/app/environment/resources.yaml"), Path("/input/resources.yaml")]
    )
    res_path = next((p for p in res_candidates if p.exists()), None)

    fonts_info = probe_fonts()
    tools_info = probe_tools_and_modules()
    task_info = inspect_task_md(task_path)

    workflow_recommendation = "source_preserving_edit" if existing_svgs else "generate_from_ir"

    report: dict[str, Any] = {
        "ok": True,
        "case": case_info,
        "task_md": task_info,
        "resources_yaml": read_resources_yaml(res_path),
        "input_dir": str(input_dir),
        "discovered_files": discovered_files,
        "existing_editable_svgs": existing_svgs,
        "recommended_workflow": workflow_recommendation,
        "fonts": fonts_info,
        "environment": tools_info,
    }

    encoded = json.dumps(report, ensure_ascii=False, indent=2)
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(encoded + "\n", encoding="utf-8")

    print(encoded)
    return 0


if __name__ == "__main__":
    sys.exit(main())
