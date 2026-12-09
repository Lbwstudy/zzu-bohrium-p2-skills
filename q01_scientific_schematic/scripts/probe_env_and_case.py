#!/usr/bin/env python3
"""Phase-0 Environment & Case Inspector for scientific-schematic-skill.

Inspects /input/case.json, task.md, environment/resources.yaml, real input files,
installed CJK/Latin fonts (via fc-list with OS fallbacks), and available SVG/PDF/PNG
rendering & parsing backends. Writes structured findings to /app/work/env_probe.json.

Stdlib-first (Python 3.10+); automatically detects optional scientific/rendering tools.
"""

from __future__ import annotations

import argparse
import csv
import importlib.util
import json
import os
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
    "lualatex",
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
        text = path.read_text(encoding="utf-8", errors="replace")
        return text[:max_chars]
    except OSError:
        return ""


def parse_simple_yaml(path: Path) -> dict[str, Any]:
    """Parse resources.yaml with PyYAML if installed, else lightweight stdlib fallback."""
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
    # Lightweight line parser for simple key: value and list items
    result: dict[str, Any] = {}
    current_key: str | None = None
    for line in raw.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.startswith("- ") and current_key is not None:
            result.setdefault(current_key, [])
            if isinstance(result[current_key], list):
                result[current_key].append(stripped[2:].strip().strip("\"'"))
        elif ":" in stripped:
            k, v = stripped.split(":", 1)
            k = k.strip()
            v = v.strip().strip("\"'")
            current_key = k
            result[k] = v if v else []
    return result


def inspect_svg_file(path: Path) -> dict[str, Any]:
    info: dict[str, Any] = {
        "valid_xml": False,
        "viewBox": None,
        "width": None,
        "height": None,
        "layer_ids": [],
        "text_element_count": 0,
        "path_element_count": 0,
        "image_element_count": 0,
        "declared_fonts": [],
        "has_metadata": False,
        "sample_texts": [],
    }
    try:
        tree = ET.parse(path)
        root = tree.getroot()
    except Exception as exc:
        info["parse_error"] = str(exc)
        return info

    info["valid_xml"] = True
    info["viewBox"] = root.attrib.get("viewBox")
    info["width"] = root.attrib.get("width")
    info["height"] = root.attrib.get("height")

    fonts: set[str] = set()
    sample_texts: list[str] = []

    def local_tag(tag: str) -> str:
        return tag.split("}", 1)[-1] if "}" in tag else tag

    for elem in root.iter():
        ltag = local_tag(elem.tag)
        if ltag == "g":
            gid = elem.attrib.get("id")
            if gid and (gid.startswith("layer-") or elem in list(root)):
                info["layer_ids"].append(gid)
        elif ltag == "text":
            info["text_element_count"] += 1
            txt = "".join(elem.itertext()).strip()
            if txt and len(sample_texts) < 10:
                sample_texts.append(txt[:80])
        elif ltag == "path":
            info["path_element_count"] += 1
        elif ltag == "image":
            info["image_element_count"] += 1
        elif ltag == "metadata":
            info["has_metadata"] = True

        ff = elem.attrib.get("font-family")
        if ff:
            for item in ff.split(","):
                cleaned = item.strip().strip("\"'")
                if cleaned:
                    fonts.add(cleaned)
        style = elem.attrib.get("style", "")
        if "font-family" in style:
            m = re.search(r"font-family\s*:\s*([^;]+)", style)
            if m:
                for item in m.group(1).split(","):
                    cleaned = item.strip().strip("\"'")
                    if cleaned:
                        fonts.add(cleaned)

    info["declared_fonts"] = sorted(fonts)
    info["sample_texts"] = sample_texts
    return info


def inspect_tabular_file(path: Path) -> dict[str, Any]:
    delim = "\t" if path.suffix.lower() == ".tsv" else ","
    info: dict[str, Any] = {"columns": [], "row_count": 0, "sample_rows": []}
    try:
        with path.open("r", encoding="utf-8", errors="replace", newline="") as fh:
            reader = csv.DictReader(fh, delimiter=delim)
            info["columns"] = list(reader.fieldnames or [])
            for idx, row in enumerate(reader):
                info["row_count"] += 1
                if idx < 3:
                    info["sample_rows"].append(dict(row))
    except Exception as exc:
        info["parse_error"] = str(exc)
    return info


def inspect_json_file(path: Path) -> dict[str, Any]:
    info: dict[str, Any] = {"valid_json": False, "top_level_type": None, "top_level_keys": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        info["valid_json"] = True
        info["top_level_type"] = type(data).__name__
        if isinstance(data, dict):
            info["top_level_keys"] = list(data.keys())[:30]
        elif isinstance(data, list):
            info["item_count"] = len(data)
    except Exception as exc:
        info["parse_error"] = str(exc)
    return info


def inspect_pdf_file(path: Path) -> dict[str, Any]:
    info: dict[str, Any] = {"page_count": None, "extractable_chars": None, "method": None}
    if importlib.util.find_spec("fitz") is not None:
        try:
            import fitz  # type: ignore

            doc = fitz.open(str(path))
            info["page_count"] = len(doc)
            total_chars = sum(len(page.get_text("text")) for page in doc)
            info["extractable_chars"] = total_chars
            info["method"] = "fitz"
            doc.close()
            return info
        except Exception as exc:
            info["fitz_error"] = str(exc)
    if shutil.which("pdftotext"):
        try:
            proc = subprocess.run(
                ["pdftotext", str(path), "-"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=15,
            )
            if proc.returncode == 0:
                info["extractable_chars"] = len(proc.stdout.strip())
                info["method"] = "pdftotext"
        except Exception as exc:
            info["pdftotext_error"] = str(exc)
    return info


def discover_fonts() -> dict[str, Any]:
    """Discover installed font families via fc-list, with OS fallbacks."""
    families: set[str] = set()
    method = "none"

    if shutil.which("fc-list"):
        try:
            proc = subprocess.run(
                ["fc-list", ":", "family"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=15,
            )
            if proc.returncode == 0:
                method = "fc-list"
                for line in proc.stdout.splitlines():
                    for part in line.split(","):
                        name = part.strip()
                        if name:
                            families.add(name)
        except Exception:
            pass

    # Windows fallback when fc-list is unavailable
    if not families and platform.system().lower() == "windows":
        try:
            import winreg  # type: ignore

            method = "windows_registry"
            reg_path = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts"
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, reg_path) as key:
                count = winreg.QueryInfoKey(key)[1]
                for i in range(count):
                    val_name = winreg.EnumValue(key, i)[0]
                    cleaned = re.sub(r"\s*\([^)]*\)\s*$", "", val_name).strip()
                    for suffix in (" Regular", " Bold", " Italic", " Light", " Medium", " Semibold"):
                        if cleaned.endswith(suffix):
                            cleaned = cleaned[: -len(suffix)].strip()
                    if cleaned:
                        families.add(cleaned)
        except Exception:
            pass

    lower_map = {f.lower(): f for f in families}

    def match_preferred(candidates: list[str]) -> list[str]:
        matched: list[str] = []
        for cand in candidates:
            cl = cand.lower()
            if cl in lower_map:
                matched.append(lower_map[cl])
                continue
            for fl, orig in lower_map.items():
                if cl in fl and orig not in matched:
                    matched.append(orig)
                    break
        return matched

    latin_found = match_preferred(PREFERRED_LATIN_FONTS)
    cjk_found = match_preferred(PREFERRED_CJK_FONTS)

    # Build safe fallback stacks
    bilingual_stack: list[str] = []
    for f in latin_found[:2] + cjk_found[:2]:
        if f not in bilingual_stack:
            bilingual_stack.append(f)
    if not bilingual_stack:
        bilingual_stack = ["DejaVu Sans", "Liberation Sans", "Noto Sans CJK SC", "Arial"]
    bilingual_stack.append("sans-serif")

    return {
        "discovery_method": method,
        "total_families_detected": len(families),
        "latin_available": latin_found,
        "cjk_available": cjk_found,
        "has_cjk_font": bool(cjk_found),
        "recommended_latin_stack": ", ".join(
            f'"{f}"' if " " in f else f for f in (latin_found[:2] or ["DejaVu Sans", "Arial"]) + ["sans-serif"]
        ),
        "recommended_bilingual_stack": ", ".join(
            f'"{f}"' if " " in f else f for f in bilingual_stack
        ),
        "sample_families": sorted(families)[:40],
    }


def detect_backends() -> dict[str, Any]:
    cli_available = {tool: shutil.which(tool) for tool in CLI_TOOLS}
    py_available = {mod: (importlib.util.find_spec(mod) is not None) for mod in PYTHON_MODULES}

    # Determine best renderer per format
    png_order = [
        ("playwright", py_available["playwright"]),
        ("rsvg-convert", bool(cli_available["rsvg-convert"])),
        ("inkscape", bool(cli_available["inkscape"])),
        ("cairosvg", py_available["cairosvg"]),
        ("soffice+pdftoppm", bool((cli_available["soffice"] or cli_available["libreoffice"]) and cli_available["pdftoppm"])),
        ("fitz", py_available["fitz"]),
    ]
    pdf_order = [
        ("inkscape", bool(cli_available["inkscape"])),
        ("rsvg-convert", bool(cli_available["rsvg-convert"])),
        ("cairosvg", py_available["cairosvg"]),
        ("playwright", py_available["playwright"]),
        ("soffice", bool(cli_available["soffice"] or cli_available["libreoffice"])),
    ]
    eps_order = [
        ("inkscape", bool(cli_available["inkscape"])),
        ("rsvg-convert", bool(cli_available["rsvg-convert"])),
        ("pdftops", bool(cli_available["pdftops"])),
    ]
    tiff_order = [
        ("pillow_from_png", py_available["PIL"] and any(ok for _, ok in png_order)),
        ("magick", bool(cli_available["magick"] or cli_available["convert"])),
    ]

    return {
        "cli": {k: bool(v) for k, v in cli_available.items()},
        "cli_paths": {k: v for k, v in cli_available.items() if v},
        "python_modules": py_available,
        "recommended_exporters": {
            "png": [name for name, ok in png_order if ok],
            "pdf": [name for name, ok in pdf_order if ok],
            "eps": [name for name, ok in eps_order if ok],
            "tiff": [name for name, ok in tiff_order if ok],
        },
    }


def extract_output_contract(case_data: dict[str, Any]) -> dict[str, Any]:
    contract = case_data.get("output_contract")
    required_keys: list[str] = []
    required_artifacts: list[str] = []

    if isinstance(contract, dict):
        if isinstance(contract.get("required_fields"), list):
            required_keys.extend(str(k) for k in contract["required_fields"])
        if isinstance(contract.get("fields"), dict):
            required_keys.extend(str(k) for k in contract["fields"].keys())
        elif isinstance(contract.get("fields"), list):
            required_keys.extend(str(k) for k in contract["fields"])
        if isinstance(contract.get("properties"), dict):
            required_keys.extend(str(k) for k in contract["properties"].keys())
        if isinstance(contract.get("required"), list):
            for k in contract["required"]:
                if str(k) not in required_keys:
                    required_keys.append(str(k))
        if isinstance(contract.get("artifacts"), list):
            required_artifacts.extend(str(a) for a in contract["artifacts"])
        # Preserve top-level contract keys if schema is a flat field map
        meta_keys = {"required_fields", "fields", "properties", "required", "artifacts", "description", "type", "schema"}
        for k in contract.keys():
            if k not in meta_keys and str(k) not in required_keys:
                required_keys.append(str(k))
    elif isinstance(contract, list):
        required_keys = [str(k) for k in contract]

    # Deduplicate preserving order
    seen: set[str] = set()
    dedup_keys = []
    for k in required_keys:
        if k not in seen:
            seen.add(k)
            dedup_keys.append(k)

    return {
        "raw": contract,
        "required_keys": dedup_keys,
        "required_artifacts": required_artifacts,
    }


def classify_file(path: Path) -> str:
    ext = path.suffix.lower()
    if ext == ".svg":
        return "svg"
    if ext == ".pdf":
        return "pdf"
    if ext in {".csv", ".tsv", ".xlsx", ".xls"}:
        return "table"
    if ext == ".json":
        return "json"
    if ext in {".md", ".txt", ".tex", ".rst"}:
        return "text"
    if ext in {".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff", ".bmp"}:
        return "image"
    return "other"


def discover_input_files(input_dir: Path, case_json_path: Path | None, task_md_path: Path | None) -> list[dict[str, Any]]:
    discovered: list[dict[str, Any]] = []
    if not input_dir.exists():
        return discovered

    skip_paths = set()
    if case_json_path and case_json_path.exists():
        skip_paths.add(case_json_path.resolve())
    if task_md_path and task_md_path.exists():
        skip_paths.add(task_md_path.resolve())

    for p in sorted(input_dir.rglob("*")):
        if not p.is_file():
            continue
        resolved = p.resolve()
        if resolved in skip_paths:
            continue
        rel = str(p.relative_to(input_dir)).replace("\\", "/")
        kind = classify_file(p)
        entry: dict[str, Any] = {
            "relative_path": rel,
            "absolute_path": str(resolved),
            "kind": kind,
            "size_bytes": p.stat().st_size,
        }
        if kind == "svg":
            entry["svg_summary"] = inspect_svg_file(p)
        elif kind == "table" and p.suffix.lower() in {".csv", ".tsv"}:
            entry["table_summary"] = inspect_tabular_file(p)
        elif kind == "json":
            entry["json_summary"] = inspect_json_file(p)
        elif kind == "pdf":
            entry["pdf_summary"] = inspect_pdf_file(p)
        elif kind == "text":
            txt = safe_read_text(p, max_chars=20_000)
            entry["text_summary"] = {
                "char_count": len(txt),
                "line_count": len(txt.splitlines()),
                "headings": [ln.strip() for ln in txt.splitlines() if ln.strip().startswith("#")][:12],
            }
        discovered.append(entry)
    return discovered


def recommend_mode(files: list[dict[str, Any]], task_text: str, case_data: dict[str, Any]) -> dict[str, Any]:
    svgs = [f for f in files if f["kind"] == "svg"]
    tables = [f for f in files if f["kind"] == "table"]
    combined_prompt = (task_text + "\n" + json.dumps(case_data, ensure_ascii=False)).lower()

    edit_signals = any(
        kw in combined_prompt
        for kw in ["edit", "modify", "patch", "update", "fix", "revise", "preserve", "编辑", "修改", "更新", "修正", "保真"]
    )
    redesign_signals = any(
        kw in combined_prompt
        for kw in ["redraw from scratch", "complete redesign", "重新绘制", "推倒重画"]
    )

    if svgs and not redesign_signals:
        if tables and any(kw in combined_prompt for kw in ["table", "csv", "legend", "数据", "图例", "重绘"]):
            mode = "data_sync_edit"
            reason = "Existing SVG source and tabular data detected; preserve SVG DOM and synchronize data/legend."
        else:
            mode = "source_preserving_edit" if edit_signals or len(svgs) == 1 else "hybrid_svg_edit"
            reason = "Existing SVG source detected in input; default to source-preserving DOM editing via svg_source_edit.py."
    else:
        mode = "generate_from_ir"
        reason = "No existing editable SVG to patch (or full redesign requested); extract grounded IR and compile layered SVG."

    return {
        "recommended_mode": mode,
        "reason": reason,
        "existing_svg_paths": [f["absolute_path"] for f in svgs],
        "tabular_data_paths": [f["absolute_path"] for f in tables],
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Phase-0 environment & case inspector for scientific-schematic-skill."
    )
    parser.add_argument("--input-dir", default="/input", help="Input directory containing case files (default: /input)")
    parser.add_argument("--case-json", default=None, help="Explicit path to case.json (default: <input-dir>/case.json)")
    parser.add_argument("--task-md", default=None, help="Explicit path to task.md (auto-discovered if omitted)")
    parser.add_argument("--resources-yaml", default=None, help="Explicit path to environment/resources.yaml")
    parser.add_argument("--output", default="/app/work/env_probe.json", help="Output JSON report path")
    args = parser.parse_args()

    input_dir = Path(args.input_dir)
    case_json_path = Path(args.case_json) if args.case_json else (input_dir / "case.json")

    # Locate task.md
    task_candidates = [Path(args.task_md)] if args.task_md else [
        input_dir / "task.md",
        Path.cwd() / "task.md",
        Path("/app/task.md"),
    ]
    task_md_path = next((p for p in task_candidates if p and p.is_file()), None)

    # Locate resources.yaml
    res_candidates = [Path(args.resources_yaml)] if args.resources_yaml else [
        Path("environment/resources.yaml"),
        Path("/environment/resources.yaml"),
        input_dir / "resources.yaml",
    ]
    resources_path = next((p for p in res_candidates if p and p.is_file()), None)

    case_data: dict[str, Any] = {}
    case_errors: list[str] = []
    if case_json_path.is_file():
        try:
            loaded = json.loads(case_json_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                case_data = loaded
            else:
                case_errors.append("case.json top-level is not a JSON object.")
        except Exception as exc:
            case_errors.append(f"Failed to parse case.json: {exc}")
    else:
        case_errors.append(f"case.json not found at {case_json_path}")

    task_text = safe_read_text(task_md_path) if task_md_path else ""
    resources_data = parse_simple_yaml(resources_path) if resources_path else {}
    discovered_files = discover_input_files(input_dir, case_json_path, task_md_path)
    output_contract = extract_output_contract(case_data)
    fonts = discover_fonts()
    backends = detect_backends()
    mode_info = recommend_mode(discovered_files, task_text, case_data)

    report: dict[str, Any] = {
        "schema_version": "1.0.0",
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
            "workorder": case_data.get("workorder"),
            "title": case_data.get("title") or case_data.get("name"),
            "task_md_path": str(task_md_path) if task_md_path else None,
            "task_md_preview": task_text[:1500],
            "output_contract": output_contract,
            "warnings": case_errors,
        },
        "resources_yaml": {
            "path": str(resources_path) if resources_path else None,
            "parsed": resources_data,
        },
        "input_files": discovered_files,
        "workflow_mode": mode_info,
        "fonts": fonts,
        "backends": backends,
    }

    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    summary = {
        "status": "ok",
        "output": str(out_path),
        "case_id": report["case"]["case_id"],
        "input_file_count": len(discovered_files),
        "recommended_mode": mode_info["recommended_mode"],
        "output_contract_keys": output_contract["required_keys"],
        "recommended_bilingual_stack": fonts["recommended_bilingual_stack"],
        "recommended_exporters": backends["recommended_exporters"],
    }
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
