---
name: agent-clean
description: Preview or clean registered workspace artifacts (agent_clean, 清理产物).
---

Run `python3 "<manager>/scripts/artifacts.py" --workspace "<root>" clean` (use `python` on Windows if `python3` is unavailable). Resolve `<manager>` from the sibling `../agent-artifact-manager` directory first, then installed user/project skills; default `<root>` to the current workspace. Add `--preview` for a preview or list request, and `--json` for structured output. An explicit clean invocation executes cleanup. Use existing registrations only. Report counts, skips and errors.
