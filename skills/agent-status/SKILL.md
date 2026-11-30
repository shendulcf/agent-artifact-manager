---
name: agent-status
description: Inspect registered workspace artifacts by task, size and cleanup state (agent_status, 登记状态).
---

Run `python "<manager>/scripts/artifacts.py" --workspace "<root>" status`. Use the installed agent-artifact-manager directory and the requested or current workspace. Report task counts, known bytes and file states, including missing or unverifiable entries.
