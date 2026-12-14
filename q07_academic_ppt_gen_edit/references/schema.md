# Academic PPT Generation & Patch Schema (`references/schema.md`)

## Patch Mode (`/app/work/patch.json`)
```json
{
  "operations": [
    {"op": "replace_text", "old_text": "OldTerm", "new_text": "NewTerm"},
    {"op": "update_title", "slide": 2, "new_title": "Revised Key Takeaway"},
    {"op": "update_bullets", "slide": 2, "bullets": ["Updated claim 1", "Updated claim 2"]},
    {"op": "update_table", "slide": 3, "table_index": 0, "cell": {"row": 1, "col": 2, "value": "95.4%"}},
    {"op": "update_notes", "slide": 3, "notes": "Key Message: Highlight the 95.4% gain.\nEvidence: Table 1."},
    {"op": "swap_figure", "slide": 4, "image_path": "/input/new_fig.png"},
    {"op": "add_slide", "slide_spec": {"title": "Limitations", "bullets": ["Future work item"]}}
  ]
}
```
## Generate Mode (`/app/work/deck_spec.json`)
Same clean slide schema: `cover` + `slides[]` (`title`, `takeaway`, `metrics`, `bullets`, `table`, `figure`, `citation`, `notes`).
