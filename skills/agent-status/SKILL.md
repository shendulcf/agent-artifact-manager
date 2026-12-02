---
name: agent-status
description: Inspect registered workspace artifacts by task, size and cleanup state (agent_status, 登记状态).
---

Run `python3 "<manager>/scripts/artifacts.py" --workspace "<root>" status` (use `python` on Windows if `python3` is unavailable). Resolve `<manager>` from the sibling `../agent-artifact-manager` directory first, then installed user/project skills; default `<root>` to the current workspace. Add `--json` for structured output. Report task counts, known bytes and file states, including missing or unverifiable entries.
