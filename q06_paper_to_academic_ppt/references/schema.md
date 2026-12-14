# Paper-to-Academic-PPT Spec Schema (`references/schema.md`)

```json
{
  "footer": "Author et al. | Venue 2026",
  "cover": {
    "title": "Exact Paper Title",
    "subtitle": "One-line core contribution",
    "authors": "Author A, Author B",
    "affiliation": "University / Lab",
    "date": "2026"
  },
  "slides": [
    {
      "title": "Main Results: +4.8% Accuracy at 2.1x Lower Latency",
      "takeaway": "Our method outperforms all baselines across 3 benchmarks with half the compute.",
      "attribution": "this_work",
      "visual_type": "experimental_data",
      "source_refs": ["paper.pdf:Table 2, Fig 4"],
      "metrics": [{"value": "94.6%", "label": "Top-1 Acc"}, {"value": "2.1x", "label": "Speedup"}],
      "bullets": ["Point 1 with exact citation", "Point 2 with exact metric"],
      "table": {"headers": ["Method", "Acc (%)", "Latency"], "rows": [["Ours", "94.6", "11 ms"], ["Baseline", "89.8", "23 ms"]]},
      "figure": {"path": "/app/work/extracted_figures/paper_p04_img01.png", "caption": "Fig. 4: Pareto curve."},
      "citation": "Source: Paper Table 2 & Fig. 4",
      "notes": {"key_message": "...", "evidence": "...", "transition": "..."}
    }
  ]
}
```
