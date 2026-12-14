#!/usr/bin/env python3
"""Phase 3 Verify & Package: Multi-Backend Render + Domain Audit + Harbor result.json (biological-mechanism-pathway-skill)."""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

CJK_HINTS = ("noto sans cjk", "source han", "wenquanyi", "yahei", "pingfang", "simhei", "simsun", "heiti", "cjk")


def local_name(el: ET.Element) -> str:
    return el.tag.split("}", 1)[-1] if "}" in el.tag else el.tag


def has_cjk(s: str) -> bool:
    return any(0x2E80 <= ord(c) <= 0x9FFF for c in (s or ""))


def parse_vb(vb: str) -> tuple[float, float, float, float] | None:
    toks = [t for t in re.split(r"[\s,]+", (vb or "").strip()) if t]
    if len(toks) != 4:
        return None
    try:
        return tuple(float(x) for x in toks)  # type: ignore[return-value]
    except ValueError:
        return None


def parse_bbox(raw: str) -> tuple[float, float, float, float] | None:
    parts = [p.strip() for p in (raw or "").split(",")]
    if len(parts) != 4:
        return None
    try:
        return tuple(float(p) for p in parts)  # type: ignore[return-value]
    except ValueError:
        return None


def boxes_overlap(a: tuple[float, float, float, float], b: tuple[float, float, float, float], margin: float = 2.0) -> bool:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    return not (ax + aw - margin <= bx or bx + bw - margin <= ax or ay + ah - margin <= by or by + bh - margin <= ay)


def audit_svg(svg_path: Path) -> dict[str, Any]:
    issues: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    try:
        root = ET.parse(svg_path).getroot()
    except Exception as exc:
        return {"passed": False, "issues": [{"code": "INVALID_XML", "message": str(exc)}], "warnings": [], "metrics": {}}

    vb = parse_vb(root.attrib.get("viewBox", ""))
    if vb is None:
        w_a = re.sub(r"[^0-9.]", "", root.attrib.get("width", ""))
        h_a = re.sub(r"[^0-9.]", "", root.attrib.get("height", ""))
        if w_a and h_a:
            vb = (0.0, 0.0, float(w_a), float(h_a))
        else:
            issues.append({"code": "MISSING_VIEWBOX", "message": "Root <svg> missing valid viewBox"})
            vb = (0.0, 0.0, 1200.0, 700.0)
    vx, vy, vw, vh = vb

    root_ff = root.attrib.get("font-family", "").lower()
    raw_lower = svg_path.read_text(encoding="utf-8", errors="replace").lower()
    text_elems = [el for el in root.iter() if local_name(el) == "text"]
    texts = ["".join(t.itertext()).strip() for t in text_elems if "".join(t.itertext()).strip()]
    if not texts:
        issues.append({"code": "NO_EDITABLE_TEXT", "message": "SVG has zero selectable <text> elements"})

    cjk_present = any(has_cjk(t) for t in texts)
    if cjk_present and not any(h in raw_lower for h in CJK_HINTS):
        warnings.append({"code": "CJK_FONT_FALLBACK_RISK", "message": "CJK text without explicit CJK font stack"})

    node_boxes: list[tuple[str, tuple[float, float, float, float], str]] = []
    cont_boxes: list[tuple[str, tuple[float, float, float, float]]] = []
    active_cats: set[str] = set()
    active_rels: set[str] = set()
    tbar_bad: list[str] = []

    for el in root.iter():
        eid = el.attrib.get("data-entity-id") or el.attrib.get("id", "")
        if el.attrib.get("data-kind") == "container":
            bb = parse_bbox(el.attrib.get("data-bbox", ""))
            if bb:
                cont_boxes.append((eid, bb))
        elif el.attrib.get("data-entity-id") and el.attrib.get("data-kind") != "container":
            bb = parse_bbox(el.attrib.get("data-bbox", "") or el.attrib.get("data-entity-bbox", ""))
            if bb:
                node_boxes.append((eid, bb, el.attrib.get("data-container-id", "")))
            if el.attrib.get("data-category"):
                active_cats.add(el.attrib["data-category"])
            if el.attrib.get("data-entity-type"):
                active_cats.add(el.attrib["data-entity-type"])
        elif el.attrib.get("data-edge-id"):
            rel = el.attrib.get("data-relation", "")
            if rel:
                active_rels.add(rel)
            if rel == "inhibition":
                has_line = any(local_name(c) == "line" for c in el)
                has_tbar = "tbar" in el.attrib.get("data-marker-end", "").lower()
                if not (has_line or has_tbar):
                    tbar_bad.append(eid)

    overlaps = []
    for i in range(len(node_boxes)):
        for j in range(i + 1, len(node_boxes)):
            if boxes_overlap(node_boxes[i][1], node_boxes[j][1]):
                overlaps.append([node_boxes[i][0], node_boxes[j][0]])
    if overlaps:
        issues.append({"code": "NODE_OVERLAP", "pairs": overlaps[:10]})

    clipped = [nid for nid, bb, _ in node_boxes if bb[0] < vx - 2 or bb[1] < vy - 2 or bb[0] + bb[2] > vx + vw + 2 or bb[1] + bb[3] > vy + vh + 2]
    if clipped:
        issues.append({"code": "CANVAS_CLIPPING", "elements": clipped[:10]})
    if tbar_bad:
        issues.append({"code": "INHIBITION_NOT_TBAR", "edges": tbar_bad})

    leg_cats = {el.attrib.get("data-legend-cat") or el.attrib.get("data-legend-entity") for el in root.iter() if el.attrib.get("data-legend-cat") or el.attrib.get("data-legend-entity")}
    leg_rels = {el.attrib.get("data-legend-rel") for el in root.iter() if el.attrib.get("data-legend-rel")}
    if active_cats and leg_cats and (active_cats - leg_cats):
        issues.append({"code": "LEGEND_DESYNC", "missing_categories": sorted(active_cats - leg_cats)})
    if active_rels and leg_rels and (active_rels - leg_rels):
        issues.append({"code": "LEGEND_DESYNC", "missing_relations": sorted(active_rels - leg_rels)})

    return {
        "passed": len(issues) == 0,
        "issues": issues,
        "warnings": warnings,
        "metrics": {
            "domain": "bio_pathway",
            "viewBox": list(vb),
            "editable_text_count": len(texts),
            "node_count": len(node_boxes),
            "container_count": len(cont_boxes),
            "cjk_present": cjk_present,
        },
    }


def verify_png_nonblank(png_path: Path) -> dict[str, Any]:
    if not png_path.is_file() or png_path.stat().st_size < 400:
        return {"checked": True, "non_blank": False}
    try:
        from PIL import Image, ImageStat  # type: ignore

        with Image.open(png_path) as im:
            rgb = im.convert("RGB")
            st = ImageStat.Stat(rgb)
            return {"checked": True, "non_blank": max(st.stddev) > 1.5, "width_px": rgb.size[0], "height_px": rgb.size[1]}
    except Exception:
        return {"checked": False, "non_blank": True, "bytes": png_path.stat().st_size}


def export_svg(svg_path: Path, out_pdf: Path | None, out_png: Path | None, dpi: int) -> dict[str, Any]:
    res: dict[str, Any] = {"backends_used": {}, "files": {}, "limitations": []}
    rsvg = shutil.which("rsvg-convert")
    ink = shutil.which("inkscape")

    if out_pdf:
        out_pdf.parent.mkdir(parents=True, exist_ok=True)
        done = False
        if rsvg and subprocess.run([rsvg, "-f", "pdf", "-o", str(out_pdf), str(svg_path)], capture_output=True).returncode == 0 and out_pdf.is_file():
            res["backends_used"]["pdf"] = "rsvg-convert"
            done = True
        if not done and ink and subprocess.run([ink, str(svg_path), "--export-type=pdf", f"--export-filename={out_pdf}"], capture_output=True).returncode == 0 and out_pdf.is_file():
            res["backends_used"]["pdf"] = "inkscape"
            done = True
        if not done:
            try:
                import cairosvg  # type: ignore

                cairosvg.svg2pdf(url=str(svg_path), write_to=str(out_pdf))
                res["backends_used"]["pdf"] = "cairosvg"
                done = True
            except Exception:
                pass
        if not done:
            try:
                import pymupdf  # type: ignore

                if hasattr(pymupdf, "TOOLS"):
                    pymupdf.TOOLS.mupdf_display_errors(False)
                doc = pymupdf.open(str(svg_path))
                out_pdf.write_bytes(doc.convert_to_pdf())
                doc.close()
                res["backends_used"]["pdf"] = "pymupdf"
                done = True
            except Exception as exc:
                res["limitations"].append(f"PDF export unavailable: {exc}")
        if done:
            res["files"]["pdf"] = str(out_pdf)

    if out_png:
        out_png.parent.mkdir(parents=True, exist_ok=True)
        done = False
        if rsvg and subprocess.run([rsvg, "-f", "png", "-d", str(dpi), "-p", str(dpi), "-o", str(out_png), str(svg_path)], capture_output=True).returncode == 0 and out_png.is_file():
            res["backends_used"]["png"] = "rsvg-convert"
            done = True
        if not done and ink and subprocess.run([ink, str(svg_path), "--export-type=png", f"--export-dpi={dpi}", f"--export-filename={out_png}"], capture_output=True).returncode == 0 and out_png.is_file():
            res["backends_used"]["png"] = "inkscape"
            done = True
        if not done:
            try:
                import cairosvg  # type: ignore

                cairosvg.svg2png(url=str(svg_path), write_to=str(out_png), dpi=dpi)
                res["backends_used"]["png"] = "cairosvg"
                done = True
            except Exception:
                pass
        if not done:
            try:
                import pymupdf  # type: ignore

                if hasattr(pymupdf, "TOOLS"):
                    pymupdf.TOOLS.mupdf_display_errors(False)
                doc = pymupdf.open(str(svg_path))
                zoom = max(1.0, float(dpi) / 72.0)
                doc[0].get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False).save(str(out_png))
                doc.close()
                res["backends_used"]["png"] = "pymupdf"
                done = True
            except Exception as exc:
                res["limitations"].append(f"PNG export unavailable: {exc}")
        if done:
            res["files"]["png"] = str(out_png)
            res["png_check"] = verify_png_nonblank(out_png)
    return res


def load_opt(p: str | None) -> dict[str, Any]:
    if not p or not Path(p).is_file():
        return {}
    return json.loads(Path(p).read_text(encoding="utf-8-sig"))


def extract_contract_keys(case_data: dict[str, Any]) -> list[str]:
    oc = case_data.get("output_contract")
    if isinstance(oc, dict):
        if isinstance(oc.get("required_fields"), list):
            return [str(k) for k in oc["required_fields"]]
        for k in ("fields", "properties"):
            if isinstance(oc.get(k), dict):
                return list(oc[k].keys())
        return [str(k) for k in oc.keys()]
    if isinstance(oc, list):
        return [str(k) for k in oc]
    return []


def collect_sources(trace: dict[str, Any]) -> list[dict[str, str]]:
    seen: set[str] = set()
    out: list[dict[str, str]] = []
    for sec in ("containers", "nodes", "edges", "panels", "entities", "metrics", "series", "steps"):
        for item in trace.get(sec, []):
            eid = str(item.get("id") or item.get("entity_id") or item.get("edge_id") or item.get("svg_id") or "")
            raw = item.get("source_refs") or item.get("source_ref") or []
            if isinstance(raw, (str, dict)):
                raw = [raw]
            for r in raw:
                if isinstance(r, dict):
                    f = str(r.get("file", "")).strip()
                    loc = str(r.get("locator", "")).strip()
                    sref = f"{f}:{loc}" if (f and loc) else (f or loc)
                else:
                    sref = str(r).strip()
                if not sref:
                    continue
                k = f"{eid}|{sec}|{sref}"
                if k not in seen:
                    seen.add(k)
                    out.append({"id": eid, "kind": sec.rstrip("s"), "source_ref": sref})
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify SVG, export PDF/PNG, and package Harbor result.json.")
    parser.add_argument("--case-json", default="/input/case.json")
    parser.add_argument("--case-id")
    parser.add_argument("--svg", required=True)
    parser.add_argument("--out-pdf", default="/app/output/figure.pdf")
    parser.add_argument("--out-png", default="/app/output/figure.png")
    parser.add_argument("--dpi", type=int, default=300)
    parser.add_argument("--trace", help="Optional traceability_map.json")
    parser.add_argument("--changes", help="Optional change_records.json")
    parser.add_argument("--uncertainty", action="append", default=[])
    parser.add_argument("--extra-json", help="Optional JSON file overriding custom output_contract keys")
    parser.add_argument("--out-result", default="/app/output/result.json")
    args = parser.parse_args()

    svg_p = Path(args.svg)
    out_pdf = Path(args.out_pdf) if args.out_pdf else None
    out_png = Path(args.out_png) if args.out_png else None
    out_res = Path(args.out_result)
    out_res.parent.mkdir(parents=True, exist_ok=True)

    aud = audit_svg(svg_p)
    exp = export_svg(svg_p, out_pdf, out_png, args.dpi)
    if exp.get("png_check") and not exp["png_check"].get("non_blank", True):
        aud["issues"].append({"code": "BLANK_PNG_RENDER", "message": "Rendered PNG appears blank"})
        aud["passed"] = False

    audit_path = out_res.parent / "audit_report.json"
    audit_payload = {"ok": aud["passed"], "svg": str(svg_p), "audit": aud, "export": exp}
    audit_path.write_text(json.dumps(audit_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    case_data = load_opt(args.case_json)
    trace = load_opt(args.trace)
    changes = load_opt(args.changes)
    extra = load_opt(args.extra_json)
    case_id = args.case_id or case_data.get("case_id") or case_data.get("id") or "unknown_case"

    svg_ok = svg_p.is_file() and svg_p.stat().st_size > 0
    pdf_ok = bool(out_pdf and out_pdf.is_file() and out_pdf.stat().st_size > 0)
    png_ok = bool(out_png and out_png.is_file() and out_png.stat().st_size > 0)
    limitations = list(exp.get("limitations", []))
    if not aud["passed"]:
        limitations.append(f"Audit flagged {len(aud['issues'])} issue(s)")

    status = "completed" if (svg_ok and (pdf_ok or png_ok) and aud["passed"]) else "partial"
    sources = collect_sources(trace)
    uncert = [{"kind": "note", "note": u} for u in args.uncertainty]
    for item in trace.get("uncertain_items", []):
        uncert.append(item)

    artifacts = {
        "editable_source": str(svg_p) if svg_ok else None,
        "pdf_preview": str(out_pdf) if pdf_ok else None,
        "png_preview": str(out_png) if png_ok else None,
        "audit_report": str(audit_path),
        "traceability_map": str(args.trace) if args.trace and Path(args.trace).is_file() else None,
        "change_records": str(args.changes) if args.changes and Path(args.changes).is_file() else None,
    }

    report_md = out_res.parent / "provenance_report.md"
    md_lines = [
        f"# Provenance & QA Report — `{case_id}` (`biological-mechanism-pathway-skill`)",
        "",
        f"- **Status**: `{status}` | **Audit Passed**: `{aud['passed']}`",
        f"- **Editable SVG**: `{artifacts['editable_source']}`",
        f"- **Exports**: PDF=`{artifacts['pdf_preview']}`, PNG=`{artifacts['png_preview']}`",
        f"- **Metrics**: `{json.dumps(aud['metrics'], ensure_ascii=False)}`",
    ]
    if sources:
        md_lines.extend(["", "## Grounded Source Traceability", "", "| Element | Kind | Source Reference |", "| :--- | :--- | :--- |"])
        for s in sources[:30]:
            md_lines.append(f"| `{s['id']}` | {s['kind']} | {s['source_ref']} |")
    if changes:
        md_lines.extend(["", "## Edit Change Records", f"- Geometry invariant: `{changes.get('geometry_invariant_verified')}` | Ops: `{len(changes.get('change_records', changes.get('records', [])))}`"])
    report_md.write_text("\n".join(md_lines) + "\n", encoding="utf-8")
    artifacts["provenance_report"] = str(report_md)

    result: dict[str, Any] = {
        "case_id": case_id,
        "skill": "biological-mechanism-pathway-skill",
        "workorder": "biological_mechanism_pathway",
        "status": status,
        "limitations": limitations,
        "artifacts": artifacts,
        "editable_files": [str(svg_p)] if svg_ok else [],
        "export_files": [p for p in (artifacts["pdf_preview"], artifacts["png_preview"]) if p],
        "sources": sources,
        "uncertainty": uncert,
        "change_records": changes.get("change_records", changes.get("records", [])) if changes else [],
        "export_checks": {"audit_passed": aud["passed"], "issues": aud["issues"], "warnings": aud["warnings"], "backends_used": exp["backends_used"]},
    }

    fallback = {
        "case_id": case_id, "status": status, "editable_source": artifacts["editable_source"],
        "editable_svg": artifacts["editable_source"], "svg_path": artifacts["editable_source"],
        "pdf_path": artifacts["pdf_preview"], "png_path": artifacts["png_preview"],
        "preview_pdf": artifacts["pdf_preview"], "preview_png": artifacts["png_preview"],
        "exports": result["export_files"], "artifacts": artifacts, "sources": sources,
        "uncertainty": uncert, "change_records": result["change_records"], "export_checks": result["export_checks"],
    }
    contract_keys = extract_contract_keys(case_data)
    for k in contract_keys:
        if k in extra:
            result[k] = extra[k]
        elif k not in result:
            result[k] = fallback.get(k, None)
    for k, v in extra.items():
        result[k] = v

    out_res.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "ok": True,
        "audit_passed": aud["passed"],
        "issues": aud["issues"],
        "warnings": aud["warnings"],
        "status": status,
        "out_result": str(out_res),
        "pdf": artifacts["pdf_preview"],
        "png": artifacts["png_preview"],
        "provenance_report": str(report_md),
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
