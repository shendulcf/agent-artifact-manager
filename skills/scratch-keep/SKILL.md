---
name: scratch-keep
description: Remove files from the cleanup registry without deleting them, or prune missing entries (scratch_keep, 保留产物, 撤销登记).
---

Run `python3 "<manager>/scripts/artifacts.py" --workspace "<root>" unregister -- <relative files...>` (use `python` on Windows if `python3` is unavailable). Resolve `<manager>` from sibling `../agent-scratch`, then project/user skill directories (`.agents/skills/agent-scratch`, `.claude/skills/agent-scratch`, `.cursor/skills/agent-scratch`, or `~/.codex/skills/agent-scratch`); default `<root>` to the current workspace. Pass `--missing` to prune entries whose files no longer exist on disk, and `--json` for structured output. Never delete files from disk.
