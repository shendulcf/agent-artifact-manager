---
name: scratch-scan
description: Find possible leftover scripts, previews, screenshots and caches (scratch_scan, 扫描产物).
---

Run `python3 "<manager>/scripts/artifacts.py" --workspace "<root>" scan --summary` (use `python` on Windows if `python3` is unavailable). Resolve `<manager>` from sibling `../agent-scratch`, then project/user skill directories (`.agents/skills/agent-scratch`, `.claude/skills/agent-scratch`, `.cursor/skills/agent-scratch`, or `~/.codex/skills/agent-scratch`); default `<root>` to the current workspace. Omit `--summary` for a complete path list; add `--untracked-only` to hide Git-tracked matches and `--json` for structured output. Report sizes, reasons and read errors. Matches are review candidates; never infer AI authorship, register or delete from a scan.
