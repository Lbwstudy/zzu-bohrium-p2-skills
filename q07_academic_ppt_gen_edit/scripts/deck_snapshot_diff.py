#!/usr/bin/env python3
"""Slide-level structural snapshot, exact before/after diff, and safe version rollback for PPTX iteration (Challenge 7).

Stdlib-only CLI tool operating directly on OOXML ZIP packages:
- snapshot: records SHA-256 of slideMaster/theme/slideLayouts + every slide's XML hash,
  title, body paragraphs, notes, and image links, plus archives an immutable .pptx copy.
- diff: compares two snapshots and proves master_preserved == true, lists exact per-slide
  before/after text & note diffs, and verifies untouched slides remained byte-identical.
- rollback: restores a previous immutable version snapshot cleanly and logs rollback history.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import sys
import zipfile
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def extract_texts_from_xml(xml_bytes: bytes) -> list[str]:
    root = ET.fromstring(xml_bytes)
    paras = []
    for p in root.iter():
        if p.tag.endswith("}p"):
            txt = "".join(t.text or "" for t in p.iter() if t.tag.endswith("}t")).strip()
            if txt:
                paras.append(txt)
    return paras


def _ordered_slide_parts(zf: zipfile.ZipFile) -> list[str]:
    names = set(zf.namelist())
    fallback = sorted(
        [n for n in names if re.match(r"^ppt/slides/slide\d+\.xml$", n)],
        key=lambda s: int(re.search(r"slide(\d+)\.xml$", s).group(1)),  # type: ignore[union-attr]
    )
    try:
        pres = ET.fromstring(zf.read("ppt/presentation.xml"))
        prels = ET.fromstring(zf.read("ppt/_rels/presentation.xml.rels"))
        rid_map = {
            rel.attrib.get("Id", ""): "ppt/" + rel.attrib.get("Target", "").lstrip("/").replace("../", "")
            for rel in prels
        }
        ordered = []
        for sld_id in pres.iter():
            if sld_id.tag.endswith("}sldId"):
                rid = next((v for k, v in sld_id.attrib.items() if k.endswith("}id")), "")
                tgt = rid_map.get(rid, "")
                if tgt in names:
                    ordered.append(tgt)
        return ordered if ordered else fallback
    except Exception:
        return fallback


def _resolve_rel_target(target: str) -> str:
    t = (target or "").strip().lstrip("/")
    if t.startswith("../"):
        return "ppt/" + t[3:]
    if not t.startswith("ppt/"):
        return "ppt/slides/" + t
    return t


def snapshot_pptx(pptx_path: Path, version_tag: str, store_dir: Path | None = None) -> dict[str, Any]:
    archived_copy = None
    if store_dir:
        store_dir.mkdir(parents=True, exist_ok=True)
        archived_copy = store_dir / f"{version_tag}.pptx"
        shutil.copy2(pptx_path, archived_copy)

    master_hashes: dict[str, str] = {}
    slides: list[dict[str, Any]] = []
    with zipfile.ZipFile(pptx_path, "r") as zf:
        names = set(zf.namelist())
        for n in sorted(names):
            if n.startswith("ppt/slideMasters/") or n.startswith("ppt/theme/") or n.startswith("ppt/slideLayouts/"):
                if n.endswith(".xml"):
                    master_hashes[n] = sha256_bytes(zf.read(n))

        slide_files = _ordered_slide_parts(zf)
        for idx, sf in enumerate(slide_files, start=1):
            raw = zf.read(sf)
            paras = extract_texts_from_xml(raw)
            rels_file = f"ppt/slides/_rels/{Path(sf).name}.rels"
            rels_list = list(ET.fromstring(zf.read(rels_file))) if rels_file in names else []
            notes_file = next(
                (_resolve_rel_target(rel.attrib.get("Target", "")) for rel in rels_list if "notesSlide" in rel.attrib.get("Type", "")),
                f"ppt/notesSlides/notesSlide{idx}.xml",
            )
            notes_raw = zf.read(notes_file) if notes_file in names else b""
            notes_paras = extract_texts_from_xml(notes_raw) if notes_raw else []
            images = [rel.attrib.get("Target", "") for rel in rels_list if "image" in rel.attrib.get("Type", "")]
            slides.append({
                "slide_index": idx,
                "xml_part": sf,
                "xml_sha256": sha256_bytes(raw),
                "notes_sha256": sha256_bytes(notes_raw) if notes_raw else "",
                "title": paras[0] if paras else "",
                "paragraphs": paras,
                "notes": "\n".join(notes_paras),
                "images": sorted(images),
            })

    return {
        "schema_version": "1.0",
        "version_tag": version_tag,
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "source_pptx": str(pptx_path),
        "archived_copy": str(archived_copy) if archived_copy else None,
        "file_sha256": sha256_bytes(pptx_path.read_bytes()),
        "master_and_theme_hashes": master_hashes,
        "slide_count": len(slides),
        "slides": slides,
    }


def diff_snapshots(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    m_before = before.get("master_and_theme_hashes", {})
    m_after = after.get("master_and_theme_hashes", {})
    changed_masters = [k for k in sorted(set(m_before) | set(m_after)) if m_before.get(k) != m_after.get(k)]
    master_preserved = len(changed_masters) == 0

    b_slides = {s["slide_index"]: s for s in before.get("slides", [])}
    a_slides = {s["slide_index"]: s for s in after.get("slides", [])}
    all_idx = sorted(set(b_slides) | set(a_slides))

    modified: list[dict[str, Any]] = []
    untouched: list[int] = []
    added: list[int] = []
    removed: list[int] = []

    for idx in all_idx:
        bs, as_ = b_slides.get(idx), a_slides.get(idx)
        if bs is None and as_ is not None:
            added.append(idx)
            modified.append({"slide_index": idx, "change_type": "added", "after_title": as_["title"]})
        elif as_ is None and bs is not None:
            removed.append(idx)
            modified.append({"slide_index": idx, "change_type": "removed", "before_title": bs["title"]})
        elif bs is not None and as_ is not None:
            xml_same = bs["xml_sha256"] == as_["xml_sha256"]
            notes_same = bs["notes_sha256"] == as_["notes_sha256"]
            if xml_same and notes_same:
                untouched.append(idx)
            else:
                modified.append({
                    "slide_index": idx,
                    "change_type": "modified",
                    "xml_changed": not xml_same,
                    "notes_changed": not notes_same,
                    "title_before": bs["title"],
                    "title_after": as_["title"],
                    "paragraphs_before": bs["paragraphs"],
                    "paragraphs_after": as_["paragraphs"],
                    "notes_before": bs["notes"],
                    "notes_after": as_["notes"],
                    "images_before": bs["images"],
                    "images_after": as_["images"],
                })

    return {
        "ok": True,
        "from_version": before.get("version_tag"),
        "to_version": after.get("version_tag"),
        "master_preserved": master_preserved,
        "changed_master_parts": changed_masters,
        "slide_count_before": before.get("slide_count", 0),
        "slide_count_after": after.get("slide_count", 0),
        "modified_slides": [m["slide_index"] for m in modified],
        "untouched_slides_byte_identical": untouched,
        "added_slides": added,
        "removed_slides": removed,
        "slide_diffs": modified,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Version snapshot, slide-level diff, and safe rollback for PPTX iteration.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_snap = sub.add_parser("snapshot", help="Capture structural snapshot and optional immutable archive copy")
    p_snap.add_argument("--pptx", required=True)
    p_snap.add_argument("--version", required=True, help="Version label e.g. v1")
    p_snap.add_argument("--store-dir", help="Optional directory to archive immutable .pptx copy")
    p_snap.add_argument("--out", required=True, help="Output snapshot JSON path")

    p_diff = sub.add_parser("diff", help="Compute slide-level diff and verify master/untouched preservation")
    p_diff.add_argument("--before", required=True, help="Prior snapshot JSON")
    p_diff.add_argument("--after", required=True, help="New snapshot JSON")
    p_diff.add_argument("--out", required=True, help="Output slide_diff.json path")

    p_rb = sub.add_parser("rollback", help="Safely restore a previous archived version .pptx")
    p_rb.add_argument("--snapshot", required=True, help="Target snapshot JSON whose archived_copy to restore")
    p_rb.add_argument("--target-pptx", required=True, help="Destination .pptx path to restore into")
    p_rb.add_argument("--reason", default="Rollback due to layout or content regression")
    p_rb.add_argument("--out-log", help="Optional rollback record JSON path")

    args = parser.parse_args()

    if args.cmd == "snapshot":
        snap = snapshot_pptx(Path(args.pptx), args.version, Path(args.store_dir) if args.store_dir else None)
        op = Path(args.out)
        op.parent.mkdir(parents=True, exist_ok=True)
        op.write_text(json.dumps(snap, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({"ok": True, "version": args.version, "slides": snap["slide_count"], "archived_copy": snap["archived_copy"], "out": str(op)}, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "diff":
        b = json.loads(Path(args.before).read_text(encoding="utf-8-sig"))
        a = json.loads(Path(args.after).read_text(encoding="utf-8-sig"))
        d = diff_snapshots(b, a)
        op = Path(args.out)
        op.parent.mkdir(parents=True, exist_ok=True)
        op.write_text(json.dumps(d, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(d, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "rollback":
        snap = json.loads(Path(args.snapshot).read_text(encoding="utf-8-sig"))
        src_copy = Path(snap.get("archived_copy") or snap.get("source_pptx") or "")
        if not src_copy.exists():
            print(json.dumps({"ok": False, "error": f"Archived copy not found: {src_copy}"}), file=sys.stderr)
            return 1
        tgt = Path(args.target_pptx)
        tgt.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src_copy, tgt)
        rec = {
            "ok": True,
            "op": "rollback",
            "restored_version": snap.get("version_tag"),
            "restored_from": str(src_copy),
            "target_pptx": str(tgt),
            "reason": args.reason,
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        }
        if args.out_log:
            Path(args.out_log).write_text(json.dumps(rec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(rec, ensure_ascii=False, indent=2))
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
