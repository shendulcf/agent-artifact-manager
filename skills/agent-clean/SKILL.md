---
name: agent-clean
description: Preview or clean registered workspace artifacts (agent_clean, 清理产物).
---

Run `python "<manager>/scripts/artifacts.py" --workspace "<root>" clean`. Resolve <manager> from the installed agent-artifact-manager skill and default <root> to the current workspace. Add `--preview` for a preview or list request. An explicit clean invocation executes cleanup. Use existing registrations only. Report counts, skips and errors.
