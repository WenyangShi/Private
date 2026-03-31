---
name: bug-weekly-summary
description: Compute weekly bug stats from CSV/XLSX and generate Teams/email-ready factual summaries.
---

## Procedure
1) Identify the bug list file (csv/xlsx) in the workspace.
2) Run `python .github/skills/bug-weekly-summary/scripts/bug_stats.py --input <file> --from <date> --to <date> --release <name>`
3) Use the JSON output to draft:
   - Teams summary (<= 5 sentences)
   - Email summary (neutral, factual)
4) Verify: no subjective language; no invented numbers.