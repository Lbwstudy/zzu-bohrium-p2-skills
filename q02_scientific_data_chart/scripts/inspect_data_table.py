#!/usr/bin/env python3
"""Read and profile real scientific data tables (CSV, TSV, JSON, JSONL, XLSX) with stdlib-first resilience."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import re
import sys
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter
from pathlib import Path
from typing import Any


MISSING_TOKENS = {"", "na", "n/a", "nan", "null", "none", "-", "--", "nd", "n.d.", "missing"}

# Exact two-tailed 95% Student-t critical values (alpha = 0.05, two-sided) for df = 1..30
_T_CRIT_95: dict[int, float] = {
    1: 12.7062047364,
    2: 4.3026527299,
    3: 3.1824463053,
    4: 2.7764451052,
    5: 2.5705818366,
    6: 2.4469118488,
    7: 2.3646242510,
    8: 2.3060041350,
    9: 2.2621571627,
    10: 2.2281388520,
    11: 2.2009851601,
    12: 2.1788128297,
    13: 2.1603686565,
    14: 2.1447866879,
    15: 2.1314495456,
    16: 2.1199052992,
    17: 2.1098155778,
    18: 2.1009220402,
    19: 2.0930240544,
    20: 2.0859634473,
    21: 2.0796138447,
    22: 2.0738730679,
    23: 2.0686576104,
    24: 2.0638985616,
    25: 2.0595385528,
    26: 2.0555294386,
    27: 2.0518305165,
    28: 2.0484071418,
    29: 2.0452296421,
    30: 2.0422724563,
}


def compute_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def t_critical_95(df: int) -> float:
    """Return two-tailed 95% Student-t critical value without requiring SciPy."""
    if df <= 0:
        return 0.0
    if df in _T_CRIT_95:
        return _T_CRIT_95[df]
    try:
        from scipy import stats  # type: ignore

        return float(stats.t.ppf(0.975, df))
    except Exception:
        # Cornish-Fisher approximation (accurate to <1e-5 for df > 30)
        z = 1.959963984540054
        return (
            z
            + (z**3 + z) / (4.0 * df)
            + (5.0 * z**5 + 16.0 * z**3 + 3.0 * z) / (96.0 * df * df)
        )


def parse_number(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        fval = float(val)
        return None if (math.isnan(fval) or math.isinf(fval)) else fval
    text = str(val).strip()
    if text.lower() in MISSING_TOKENS:
        return None
    # Strip trailing % only if unambiguously numeric percentage? Keep strict numeric parsing.
    cleaned = text.replace(",", "")
    try:
        fval = float(cleaned)
        return None if (math.isnan(fval) or math.isinf(fval)) else fval
    except ValueError:
        return None


def is_missing(val: Any) -> bool:
    if val is None:
        return True
    if isinstance(val, float) and (math.isnan(val) or math.isinf(val)):
        return True
    if isinstance(val, str) and val.strip().lower() in MISSING_TOKENS:
        return True
    return False


def percentile_linear(sorted_vals: list[float], p: float) -> float:
    """Linear interpolation percentile matching numpy.percentile(..., method='linear')."""
    n = len(sorted_vals)
    if n == 0:
        return float("nan")
    if n == 1:
        return sorted_vals[0]
    pos = (p / 100.0) * (n - 1)
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return sorted_vals[lo]
    frac = pos - lo
    return sorted_vals[lo] + frac * (sorted_vals[hi] - sorted_vals[lo])


def compute_numeric_stats(values: list[float]) -> dict[str, Any]:
    n = len(values)
    if n == 0:
        return {"n": 0}
    sorted_vals = sorted(values)
    mean_v = sum(values) / n
    if n > 1:
        var_v = sum((x - mean_v) ** 2 for x in values) / (n - 1)
        std_v = math.sqrt(var_v)
        sem_v = std_v / math.sqrt(n)
        ci95_v = t_critical_95(n - 1) * sem_v
    else:
        std_v = 0.0
        sem_v = 0.0
        ci95_v = 0.0
    q1 = percentile_linear(sorted_vals, 25.0)
    med = percentile_linear(sorted_vals, 50.0)
    q3 = percentile_linear(sorted_vals, 75.0)
    iqr = q3 - q1
    return {
        "n": n,
        "min": sorted_vals[0],
        "max": sorted_vals[-1],
        "sum": sum(values),
        "mean": mean_v,
        "std": std_v,
        "sem": sem_v,
        "ci95": ci95_v,
        "q1": q1,
        "median": med,
        "q3": q3,
        "iqr": iqr,
    }


def infer_unit_from_header(col_name: str) -> str | None:
    """Extract likely physical/domain unit from column headers like 'Conc (uM)', 'Time_h', 'Yield_pct'."""
    paren = re.search(r"[\(\[（]([^()\[\]（）]{1,24})[\)\]）]", col_name)
    if paren:
        return paren.group(1).strip()
    suffix_map = {
        "pct": "%",
        "percent": "%",
        "h": "h",
        "hr": "h",
        "hrs": "h",
        "min": "min",
        "sec": "s",
        "s": "s",
        "ms": "ms",
        "nm": "nm",
        "um": "μm",
        "mm": "mm",
        "cm": "cm",
        "mg": "mg",
        "ug": "μg",
        "kg": "kg",
        "ml": "mL",
        "ul": "μL",
        "mol": "mol",
        "mmol": "mmol",
        "umol": "μmol",
        "mM": "mM",
        "uM": "μM",
        "nM": "nM",
        "kda": "kDa",
        "ev": "eV",
        "degc": "°C",
        "celsius": "°C",
        "kelvin": "K",
        "hz": "Hz",
        "khz": "kHz",
        "mhz": "MHz",
        "ghz": "GHz",
        "pa": "Pa",
        "kpa": "kPa",
        "mpa": "MPa",
        "gpa": "GPa",
    }
    tokens = re.split(r"[_\-\s/]+", col_name.strip())
    if len(tokens) >= 2:
        last = tokens[-1]
        if last in suffix_map:
            return suffix_map[last]
        if last.lower() in suffix_map:
            return suffix_map[last.lower()]
    return None


def _col_letters_to_index(ref: str) -> int:
    letters = "".join(ch for ch in ref if ch.isalpha()).upper()
    idx = 0
    for ch in letters:
        idx = idx * 26 + (ord(ch) - ord("A") + 1)
    return max(0, idx - 1)


def _dedupe_columns(raw_headers: list[str]) -> list[str]:
    seen: dict[str, int] = {}
    out: list[str] = []
    for i, h in enumerate(raw_headers):
        base = str(h).strip() if str(h).strip() else f"col_{i}"
        count = seen.get(base, 0) + 1
        seen[base] = count
        out.append(base if count == 1 else f"{base}__{count}")
    return out


def _detect_header_and_rows(
    grid_rows: list[tuple[int, list[Any]]],
    header_row: int | None = None,
) -> tuple[list[str], list[dict[str, Any]], list[int], int | None, list[dict[str, Any]]]:
    """Detect real header row (skipping leading single-cell title banners) and build row dicts."""
    if not grid_rows:
        return [], [], [], None, []

    # Normalize to strings/values and trim globally empty trailing columns
    max_used_col = 0
    for _, vals in grid_rows:
        for i in range(len(vals) - 1, -1, -1):
            if str(vals[i]).strip() != "":
                if i > max_used_col:
                    max_used_col = i
                break
    width = max_used_col + 1
    norm_grid: list[tuple[int, list[Any]]] = [
        (r_num, [vals[i] if i < len(vals) else "" for i in range(width)])
        for r_num, vals in grid_rows
    ]

    header_idx = 0
    if header_row is not None:
        for idx, (r_num, _) in enumerate(norm_grid):
            if r_num == header_row:
                header_idx = idx
                break
    elif len(norm_grid) >= 2 and width >= 2:
        scan_limit = min(10, len(norm_grid))
        row_non_empty = [
            sum(1 for v in norm_grid[i][1] if str(v).strip() != "")
            for i in range(scan_limit)
        ]
        max_non_empty = max(row_non_empty) if row_non_empty else 0
        # Only skip leading rows if row 0 is clearly a sparse banner (< half of max width or == 1)
        if row_non_empty[0] < max_non_empty and (row_non_empty[0] <= 1 or row_non_empty[0] < 0.5 * max_non_empty):
            for idx in range(scan_limit):
                vals = [str(v).strip() for v in norm_grid[idx][1] if str(v).strip() != ""]
                if len(vals) < max(2, int(0.5 * max_non_empty)):
                    continue
                num_count = sum(1 for v in vals if parse_number(v) is not None)
                if num_count < len(vals):
                    header_idx = idx
                    break

    preamble_rows: list[dict[str, Any]] = []
    for r_num, vals in norm_grid[:header_idx]:
        joined = " | ".join(str(v).strip() for v in vals if str(v).strip() != "")
        if joined:
            preamble_rows.append({"row_1based": r_num, "text": joined})

    header_row_1based, header_raw = norm_grid[header_idx]
    columns = _dedupe_columns([str(v) for v in header_raw])
    rows: list[dict[str, Any]] = []
    row_nums: list[int] = []
    for r_num, vals in norm_grid[header_idx + 1 :]:
        if not any(str(v).strip() != "" for v in vals):
            continue
        rec = {
            col: (vals[i].strip() if isinstance(vals[i], str) else vals[i])
            for i, col in enumerate(columns)
        }
        rows.append(rec)
        row_nums.append(r_num)
    return columns, rows, row_nums, header_row_1based, preamble_rows


def _read_xlsx_stdlib(
    path: Path,
    sheet: str | None = None,
    header_row: int | None = None,
) -> tuple[list[str], list[dict[str, Any]], list[int], str, list[str], int | None, list[dict[str, Any]]]:
    """Pure stdlib OpenXML reader for .xlsx files when openpyxl is unavailable."""
    with zipfile.ZipFile(path, "r") as zf:
        names = set(zf.namelist())
        shared_strings: list[str] = []
        if "xl/sharedStrings.xml" in names:
            ss_root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in ss_root.iter():
                if si.tag.endswith("}si") or si.tag == "si":
                    text_parts = [
                        t.text or ""
                        for t in si.iter()
                        if t.tag.endswith("}t") or t.tag == "t"
                    ]
                    shared_strings.append("".join(text_parts))

        wb_root = ET.fromstring(zf.read("xl/workbook.xml"))
        rel_map: dict[str, str] = {}
        if "xl/_rels/workbook.xml.rels" in names:
            rels_root = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
            for rel in rels_root:
                rid = rel.attrib.get("Id")
                target = rel.attrib.get("Target", "")
                if rid:
                    if target.startswith("/"):
                        rel_map[rid] = target.lstrip("/")
                    elif target.startswith("xl/"):
                        rel_map[rid] = target
                    else:
                        rel_map[rid] = f"xl/{target}"

        sheets: list[tuple[str, str]] = []
        for elem in wb_root.iter():
            if elem.tag.endswith("}sheet") or elem.tag == "sheet":
                sname = elem.attrib.get("name", f"Sheet{len(sheets) + 1}")
                rid = None
                for k, v in elem.attrib.items():
                    if k.endswith("}id") or k == "r:id":
                        rid = v
                        break
                target = rel_map.get(rid or "", f"xl/worksheets/sheet{len(sheets) + 1}.xml")
                sheets.append((sname, target))

        if not sheets:
            raise ValueError(f"No worksheets found in {path}")

        available_sheets = [s[0] for s in sheets]
        chosen_name, chosen_target = sheets[0]
        if sheet is not None:
            matched = [s for s in sheets if s[0] == sheet]
            if not matched:
                raise ValueError(f"Sheet '{sheet}' not found in {path}. Available: {available_sheets}")
            chosen_name, chosen_target = matched[0]

        ws_root = ET.fromstring(zf.read(chosen_target))
        grid_rows: list[tuple[int, list[str]]] = []
        for row_elem in ws_root.iter():
            if not (row_elem.tag.endswith("}row") or row_elem.tag == "row"):
                continue
            r_num = int(row_elem.attrib.get("r", len(grid_rows) + 1))
            cells: dict[int, str] = {}
            max_col = -1
            for c_elem in row_elem:
                if not (c_elem.tag.endswith("}c") or c_elem.tag == "c"):
                    continue
                ref = c_elem.attrib.get("r", "")
                col_idx = _col_letters_to_index(ref) if ref else (max_col + 1)
                max_col = max(max_col, col_idx)
                cell_type = c_elem.attrib.get("t", "")
                val_str = ""
                if cell_type == "inlineStr":
                    val_str = "".join(
                        t.text or ""
                        for t in c_elem.iter()
                        if t.tag.endswith("}t") or t.tag == "t"
                    )
                else:
                    v_node = None
                    for child in c_elem:
                        if child.tag.endswith("}v") or child.tag == "v":
                            v_node = child
                            break
                    raw_v = (v_node.text or "") if v_node is not None else ""
                    if cell_type == "s" and raw_v.isdigit():
                        s_idx = int(raw_v)
                        val_str = shared_strings[s_idx] if 0 <= s_idx < len(shared_strings) else raw_v
                    elif cell_type == "b":
                        val_str = "TRUE" if raw_v == "1" else "FALSE"
                    else:
                        val_str = raw_v
                cells[col_idx] = val_str
            if max_col >= 0:
                row_vals = [cells.get(i, "") for i in range(max_col + 1)]
                if any(v.strip() != "" for v in row_vals):
                    grid_rows.append((r_num, row_vals))

        if not grid_rows:
            return [], [], [], chosen_name, available_sheets, None, []

        columns, rows, row_nums, hdr_row, preamble = _detect_header_and_rows(grid_rows, header_row=header_row)
        return columns, rows, row_nums, chosen_name, available_sheets, hdr_row, preamble


def _read_markdown_table(path: Path) -> tuple[list[str], list[dict[str, Any]], list[int], int | None, list[dict[str, Any]]]:
    """Parse first Markdown pipe table preserving 1-based line numbers."""
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    table_lines: list[tuple[int, list[str]]] = []
    sep_pat = re.compile(r"^\s*\|?(\s*:?-+:?\s*\|)+\s*:?-+:?\s*\|?\s*$")
    for idx, line in enumerate(lines, start=1):
        stripped = line.strip()
        if "|" in stripped and stripped.count("|") >= 2:
            if sep_pat.match(stripped):
                continue
            cells = [c.strip() for c in stripped.strip("|").split("|")]
            table_lines.append((idx, cells))
        elif table_lines:
            break
    if not table_lines:
        return [], [], [], None, []
    return _detect_header_and_rows(table_lines, header_row=table_lines[0][0])


def load_table_file(
    path: str | Path,
    sheet: str | None = None,
    header_row: int | None = None,
) -> dict[str, Any]:
    """Load CSV, TSV, JSON, JSONL, XLSX, XLS, or MD table into a normalized dict with exact 1-based row numbers."""
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"Data table not found: {p}")

    ext = p.suffix.lower()
    file_sha = compute_sha256(p)
    columns: list[str] = []
    rows: list[dict[str, Any]] = []
    row_numbers_1based: list[int] = []
    used_sheet: str | None = sheet
    available_sheets: list[str] = []
    header_row_1based: int | None = None
    preamble_rows: list[dict[str, Any]] = []
    fmt = ext.lstrip(".")

    if ext in {".csv", ".tsv", ".txt"}:
        text = p.read_text(encoding="utf-8-sig")
        if ext == ".tsv":
            delim = "\t"
        else:
            sample = "\n".join(text.splitlines()[:15])
            try:
                dialect = csv.Sniffer().sniff(sample, delimiters=",\t;|")
                delim = dialect.delimiter
            except csv.Error:
                delim = "\t" if ("\t" in sample and "," not in sample) else ","
        fmt = "tsv" if delim == "\t" else "csv"
        reader = csv.reader(text.splitlines(), delimiter=delim)
        grid_rows: list[tuple[int, list[Any]]] = []
        for line_no, raw_row in enumerate(reader, start=1):
            if any(cell.strip() for cell in raw_row):
                grid_rows.append((line_no, raw_row))
        columns, rows, row_numbers_1based, header_row_1based, preamble_rows = _detect_header_and_rows(
            grid_rows, header_row=header_row
        )

    elif ext in {".md", ".markdown"}:
        fmt = "markdown_table"
        columns, rows, row_numbers_1based, header_row_1based, preamble_rows = _read_markdown_table(p)

    elif ext == ".json":
        obj = json.loads(p.read_text(encoding="utf-8-sig"))
        records: list[dict[str, Any]] = []
        if isinstance(obj, list):
            records = [r for r in obj if isinstance(r, dict)]
        elif isinstance(obj, dict):
            for key in ("data", "records", "rows", "items"):
                if isinstance(obj.get(key), list) and obj[key] and isinstance(obj[key][0], dict):
                    records = obj[key]
                    break
            if not records and all(isinstance(v, list) for v in obj.values()) and obj:
                cols_list = list(obj.keys())
                max_len = max(len(v) for v in obj.values())
                for idx in range(max_len):
                    records.append({c: (obj[c][idx] if idx < len(obj[c]) else None) for c in cols_list})
        if records:
            col_set: list[str] = []
            for rec in records:
                for k in rec.keys():
                    if str(k) not in col_set:
                        col_set.append(str(k))
            columns = col_set
            for idx, rec in enumerate(records, start=1):
                rows.append({c: rec.get(c, "") for c in columns})
                row_numbers_1based.append(idx)

    elif ext in {".jsonl", ".ndjson"}:
        lines = p.read_text(encoding="utf-8-sig").splitlines()
        col_set = []
        parsed_records: list[tuple[int, dict[str, Any]]] = []
        for line_no, line in enumerate(lines, start=1):
            if not line.strip():
                continue
            rec = json.loads(line)
            if isinstance(rec, dict):
                parsed_records.append((line_no, rec))
                for k in rec.keys():
                    if str(k) not in col_set:
                        col_set.append(str(k))
        columns = col_set
        for line_no, rec in parsed_records:
            rows.append({c: rec.get(c, "") for c in columns})
            row_numbers_1based.append(line_no)

    elif ext == ".xlsx":
        try:
            import openpyxl  # type: ignore

            wb = openpyxl.load_workbook(p, data_only=True, read_only=True)
            available_sheets = list(wb.sheetnames)
            used_sheet = sheet if sheet is not None else available_sheets[0]
            if used_sheet not in available_sheets:
                wb.close()
                raise ValueError(f"Sheet '{used_sheet}' not found. Available: {available_sheets}")
            ws = wb[used_sheet]
            grid_rows_xl: list[tuple[int, list[Any]]] = []
            for r_idx, row_vals in enumerate(ws.iter_rows(values_only=True), start=1):
                vals = ["" if v is None else v for v in row_vals]
                if any(str(v).strip() != "" for v in vals):
                    grid_rows_xl.append((r_idx, vals))
            wb.close()
            columns, rows, row_numbers_1based, header_row_1based, preamble_rows = _detect_header_and_rows(
                grid_rows_xl, header_row=header_row
            )
        except ImportError:
            (
                columns,
                rows,
                row_numbers_1based,
                used_sheet,
                available_sheets,
                header_row_1based,
                preamble_rows,
            ) = _read_xlsx_stdlib(p, sheet, header_row=header_row)

    elif ext == ".xls":
        try:
            import pandas as pd  # type: ignore

            xl = pd.ExcelFile(p)
            available_sheets = list(xl.sheet_names)
            used_sheet = sheet if sheet is not None else available_sheets[0]
            df = xl.parse(used_sheet)
            columns = [str(c) for c in df.columns]
            for idx, row_s in df.iterrows():
                rows.append({c: ("" if is_missing(row_s[c]) else row_s[c]) for c in columns})
                row_numbers_1based.append(int(idx) + 2)
        except Exception as exc:
            raise RuntimeError(
                f"Reading legacy .xls requires pandas+xlrd ({exc}). Convert to .xlsx/.csv or run in Harbor scientific-python."
            ) from exc
    else:
        raise ValueError(f"Unsupported table format '{ext}' for file {p}")

    return {
        "file": str(p.resolve()),
        "file_name": p.name,
        "file_sha256": file_sha,
        "format": fmt,
        "sheet": used_sheet,
        "available_sheets": available_sheets,
        "header_row_1based": header_row_1based,
        "preamble_rows": preamble_rows,
        "columns": columns,
        "rows": rows,
        "row_numbers_1based": row_numbers_1based,
    }


def load_rows_by_num(
    path: str | Path,
    sheet: str | None = None,
    header_row: int | None = None,
) -> dict[int, dict[str, Any]]:
    """Canonical helper returning {row_number_1based: row_dict} shared across render & audit."""
    table = load_table_file(path, sheet=sheet, header_row=header_row)
    return {
        r_num: row
        for r_num, row in zip(table["row_numbers_1based"], table["rows"])
    }


def _detect_table_layout(columns: list[str], col_profiles: list[dict[str, Any]]) -> dict[str, Any]:
    """Classify table structure (wide_replicates, wide_matrix, pre_aggregated, volcano, survival, long_tidy)."""
    num_cols = [c["name"] for c in col_profiles if c["inferred_type"] in {"numeric", "integer", "numeric_with_dirty_tokens"}]
    cat_cols = [c["name"] for c in col_profiles if c["inferred_type"] == "categorical"]
    lower_cols = {c.lower(): c for c in columns}

    fc_col = next((orig for lc, orig in lower_cols.items() if any(k in lc for k in ("log2fc", "log2fold", "logfc", "fold_change", "foldchange"))), None)
    p_col = next((orig for lc, orig in lower_cols.items() if any(k in lc for k in ("padj", "fdr", "q_val", "qval", "p_val", "pval", "pvalue", "p_adj"))), None)
    time_col = next((orig for lc, orig in lower_cols.items() if any(k in lc for k in ("survival_time", "time_days", "time_months", "os_time", "pfs_time", "time"))), None)
    event_col = next((orig for lc, orig in lower_cols.items() if any(k in lc for k in ("event", "status", "censored", "death", "dead"))), None)
    mean_col = next((orig for lc, orig in lower_cols.items() if any(k in lc for k in ("mean", "avg", "median"))), None)
    err_col = next((orig for lc, orig in lower_cols.items() if any(k in lc for k in ("sd", "sem", "std", "err", "ci95", "ci_"))), None)

    layout = "long_tidy"
    notes: list[str] = []
    recommended_types: list[str] = ["grouped_bar", "line", "box"]

    if fc_col and p_col:
        layout = "volcano"
        recommended_types = ["volcano", "scatter"]
        notes.append(f"Detected differential expression columns: x={fc_col}, p={p_col}.")
    elif time_col and event_col and len(num_cols) >= 2:
        layout = "survival"
        recommended_types = ["survival", "line"]
        notes.append(f"Detected time-to-event columns: time={time_col}, event={event_col}.")
    elif mean_col and err_col:
        layout = "pre_aggregated"
        recommended_types = ["grouped_bar", "line"]
        notes.append(f"Detected pre-aggregated summary columns ({mean_col} +/- {err_col}); set y_err_col instead of re-aggregating.")
    elif len(cat_cols) == 0 and len(num_cols) >= 2:
        layout = "wide_replicates"
        recommended_types = ["bar", "box", "violin"]
        notes.append("All columns are numeric (Prism/Nature wide replicate format). Use panel.wide_columns to melt with exact cell provenance.")
    elif len(cat_cols) == 1 and len(num_cols) >= 3:
        first_profile = col_profiles[0] if col_profiles else {}
        if first_profile.get("inferred_type") == "categorical" and first_profile.get("unique_count", 0) >= 3:
            layout = "wide_matrix"
            recommended_types = ["heatmap", "grouped_bar", "line"]
            notes.append(f"Detected 1 ID column ({cat_cols[0]}) + {len(num_cols)} numeric columns; suitable for heatmap or wide_columns melt.")

    return {
        "layout_type": layout,
        "numeric_columns": num_cols,
        "categorical_columns": cat_cols,
        "recommended_chart_types": recommended_types,
        "notes": notes,
    }


def _profile_loaded_table(table: dict[str, Any]) -> dict[str, Any]:
    rows = table["rows"]
    row_nums = table["row_numbers_1based"]
    total_rows = len(rows)

    col_profiles: list[dict[str, Any]] = []
    global_warnings: list[str] = []

    for col in table["columns"]:
        raw_vals = [r.get(col, "") for r in rows]
        missing_idx: list[int] = []
        missing_src_rows: list[int] = []
        non_null_vals: list[Any] = []
        numeric_vals: list[float] = []
        non_numeric_tokens: list[str] = []

        for idx, val in enumerate(raw_vals):
            if is_missing(val):
                missing_idx.append(idx)
                missing_src_rows.append(row_nums[idx])
                continue
            non_null_vals.append(val)
            num = parse_number(val)
            if num is not None:
                numeric_vals.append(num)
            else:
                non_numeric_tokens.append(str(val).strip())

        n_non_null = len(non_null_vals)
        unit = infer_unit_from_header(col)
        anomalies: list[str] = []
        if missing_idx:
            anomalies.append(f"contains_{len(missing_idx)}_missing_values")

        if n_non_null == 0:
            inferred_type = "empty"
            anomalies.append("all_values_missing")
        elif len(numeric_vals) == n_non_null:
            all_int = all(abs(v - round(v)) < 1e-12 for v in numeric_vals)
            inferred_type = "integer" if all_int else "numeric"
        elif len(numeric_vals) >= 0.7 * n_non_null and len(numeric_vals) > 0:
            inferred_type = "numeric_with_dirty_tokens"
            anomalies.append(f"non_numeric_tokens:{sorted(set(non_numeric_tokens))[:5]}")
        else:
            inferred_type = "categorical"

        col_entry: dict[str, Any] = {
            "name": col,
            "inferred_type": inferred_type,
            "detected_unit": unit,
            "total_rows": total_rows,
            "non_null_count": n_non_null,
            "missing_count": len(missing_idx),
            "missing_row_indices": missing_idx[:20],
            "missing_source_rows_1based": missing_src_rows[:20],
            "anomalies": anomalies,
        }

        if inferred_type in {"numeric", "integer", "numeric_with_dirty_tokens"} and numeric_vals:
            stats = compute_numeric_stats(numeric_vals)
            pos_vals = [v for v in numeric_vals if v > 0]
            mag_span = None
            if pos_vals and min(pos_vals) > 0 and max(pos_vals) > min(pos_vals):
                mag_span = round(math.log10(max(pos_vals) / min(pos_vals)), 3)
                if mag_span >= 3.0:
                    anomalies.append(f"high_magnitude_span_{mag_span}_decades_consider_log_scale")
            if unit == "%" and (stats["min"] < 0 or stats["max"] > 100.5):
                anomalies.append("percentage_outside_0_100_range")
            col_entry["stats"] = {
                k: (round(v, 6) if isinstance(v, float) else v)
                for k, v in stats.items()
            }
            col_entry["order_of_magnitude_span"] = mag_span
            uniq_num = sorted(set(numeric_vals))
            if len(uniq_num) <= 15:
                col_entry["unique_values"] = uniq_num
        else:
            str_vals = [str(v).strip() for v in non_null_vals]
            counts = Counter(str_vals)
            uniq = list(counts.keys())
            max_len = max((len(u) for u in uniq), default=0)
            if max_len > 18:
                anomalies.append(f"overlong_category_label_max_{max_len}_chars")
            col_entry["unique_count"] = len(uniq)
            col_entry["unique_values"] = uniq[:50]
            col_entry["value_counts"] = dict(counts.most_common(50))
            col_entry["max_label_length"] = max_len

        if anomalies:
            global_warnings.append(f"Column '{col}': {', '.join(anomalies)}")
        col_profiles.append(col_entry)

    layout_info = _detect_table_layout(table["columns"], col_profiles)
    sample_rows = []
    for r_num, row in list(zip(row_nums, rows))[:5]:
        rec = {"_row_1based": r_num}
        rec.update({k: v for k, v in row.items()})
        sample_rows.append(rec)

    return {
        "schema_version": "2.0",
        "file": table["file"],
        "file_name": table["file_name"],
        "file_sha256": table["file_sha256"],
        "format": table["format"],
        "sheet": table["sheet"],
        "available_sheets": table["available_sheets"],
        "header_row_1based": table.get("header_row_1based"),
        "preamble_rows": table.get("preamble_rows", []),
        "row_count": total_rows,
        "column_count": len(table["columns"]),
        "layout_analysis": layout_info,
        "columns": col_profiles,
        "sample_rows": sample_rows,
        "warnings": global_warnings,
    }


def profile_table(
    path: str | Path,
    sheet: str | None = None,
    all_sheets: bool = True,
    header_row: int | None = None,
) -> dict[str, Any]:
    table = load_table_file(path, sheet=sheet, header_row=header_row)
    primary = _profile_loaded_table(table)
    avail = table.get("available_sheets") or []
    if all_sheets and sheet is None and len(avail) > 1:
        sheets_map: dict[str, Any] = {primary["sheet"]: dict(primary)}
        for sname in avail:
            if sname == primary["sheet"]:
                continue
            try:
                sub_tbl = load_table_file(path, sheet=sname, header_row=header_row)
                sheets_map[sname] = _profile_loaded_table(sub_tbl)
            except Exception as exc:
                sheets_map[sname] = {"error": str(exc), "sheet": sname}
        primary["all_sheets"] = sheets_map
    return primary


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Inspect and profile a real CSV/TSV/JSON/XLSX/MD scientific data table with SHA-256 fingerprint, multi-sheet profiling, layout detection, and exact statistics."
    )
    parser.add_argument("--input", required=True, help="Path to data file (.csv, .tsv, .json, .jsonl, .xlsx, .md)")
    parser.add_argument("--sheet", default=None, help="Specific worksheet name for .xlsx/.xls files (omit to profile all sheets)")
    parser.add_argument("--header-row", type=int, default=None, help="Explicit 1-based header row override")
    parser.add_argument("--single-sheet-only", action="store_true", help="Disable automatic multi-sheet profiling for workbooks")
    parser.add_argument("--out", default=None, help="Output JSON profile path (stdout if omitted)")
    args = parser.parse_args()

    try:
        profile = profile_table(
            args.input,
            sheet=args.sheet,
            all_sheets=not args.single_sheet_only,
            header_row=args.header_row,
        )
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1

    encoded = json.dumps(profile, ensure_ascii=False, indent=2)
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(encoded + "\n", encoding="utf-8")
        print(
            json.dumps(
                {
                    "ok": True,
                    "out": str(out_path.resolve()),
                    "rows": profile["row_count"],
                    "columns": profile["column_count"],
                    "sheets_profiled": len(profile.get("all_sheets", {profile.get("sheet") or "default": True})),
                    "layout_type": profile.get("layout_analysis", {}).get("layout_type"),
                    "sha256": profile["file_sha256"],
                },
                ensure_ascii=False,
            )
        )
    else:
        print(encoded)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
