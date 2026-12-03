---
name: scratch-status
description: Inspect registered workspace scratch files by task, size and cleanup state (scratch_status, 登记状态).
---

Run `python3 "<manager>/scripts/artifacts.py" --workspace "<root>" status` (use `python` on Windows if `python3` is unavailable). Resolve `<manager>` from sibling `../agent-scratch`, then project/user skill directories (`.agents/skills/agent-scratch`, `.claude/skills/agent-scratch`, `.cursor/skills/agent-scratch`, or `~/.codex/skills/agent-scratch`); default `<root>` to the current workspace. Add `--task <name>` to filter by task and `--json` for structured output. Report task counts, known bytes and file states, including missing or unverifiable entries.
