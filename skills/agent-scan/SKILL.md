---
name: agent-scan
description: Find possible leftover scripts, previews, screenshots and caches (agent_scan, 扫描产物).
---

Run `python "<manager>/scripts/artifacts.py" --workspace "<root>" scan --summary`. Use the installed agent-artifact-manager directory and the requested or current workspace. Omit `--summary` for a complete path list. Report sizes, reasons and read errors. Matches are review candidates; never infer AI authorship, register or delete from a scan.
