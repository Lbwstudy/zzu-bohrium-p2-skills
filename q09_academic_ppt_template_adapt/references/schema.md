# Template Adaptation Content IR Schema (`references/schema.md`)

- **Mode A (`--source-pptx`)**: No JSON needed — automatically reads source slides in true `sldIdLst` order, extracts all `<a:tbl>` tables, converts `<c:chart>` series into tables, exports embedded images, and reads `.rels` speaker notes.
- **Mode B (`--spec /app/work/content_ir.json`)**:
```json
{
  "footer": "Institutional Seminar | 2026",
  "cover": {"title": "Presentation Title", "subtitle": "Subtitle", "authors": "Speaker", "affiliation": "Institute", "date": "2026"},
  "slides": [
    {
      "title": "Slide Headline (auto-contrasted on dark header banners)",
      "takeaway": "Key takeaway strip",
      "metrics": [{"value": "97.1%", "label": "Accuracy"}],
      "bullets": ["Point 1", "Point 2", "Point 3", "Point 4", "Point 5"],
      "table": {"headers": ["Col A", "Col B"], "rows": [["Row 1", "Val 1"]]},
      "figure": {"path": "/app/work/extracted_figures/fig1.png", "caption": "Fig. 1"},
      "notes": {"key_message": "...", "evidence": "...", "transition": "..."}
    }
  ]
}
```
