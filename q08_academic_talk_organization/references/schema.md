# Academic Talk Spec Schema (`references/schema.md`)

```json
{
  "audience": "defense",
  "duration_minutes": 15,
  "footer": "PhD Proposal Defense | 15 min",
  "cover": {"title": "Talk Title", "subtitle": "Core thesis", "authors": "Speaker", "date": "2026"},
  "slides": [
    {
      "title": "Core Finding with Clear Conclusion",
      "takeaway": "One-line takeaway for the committee.",
      "evidence_strength": "High",
      "allocated_minutes": 2.0,
      "metrics": [{"value": "94.2%", "label": "F1"}],
      "bullets": ["Grounded point 1", "Grounded point 2"],
      "table": {"headers": ["Setting", "Score"], "rows": [["Ours", "94.2%"]]},
      "notes": {"key_message": "...", "evidence": "...", "transition": "..."}
    }
  ],
  "backup_slides": [
    {
      "title": "Backup: Hyperparameter Sensitivity & Threats to Validity",
      "evidence_strength": "Moderate",
      "bullets": ["Anticipated Q&A point 1", "Anticipated Q&A point 2"],
      "notes": {"key_message": "Use if asked about sensitivity.", "evidence": "Appendix Table A2."}
    }
  ]
}
```
