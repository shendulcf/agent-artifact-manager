---
name: agent-artifact-manager
description: Plan, group and retire temporary AI coding artifacts (repro scripts, previews, comparison images).
---

1. Follow existing test, delivery and scratch locations. Run existing checks when sufficient. Create a task directory such as `.scratch/<task>/` only when files are needed.
2. Group each repro, preview and before/after/diff set by task and scenario. Promote lasting regressions and fixtures into the existing test suite.
3. Deliver requested outputs with working dependencies. Link review evidence to the change. Keep unknown files in place.
4. Register only files created for this task, no longer needed or referenced. From the workspace root run `python "<this skill>/scripts/artifacts.py" register -- <relative files...>`. Never bulk-register scan results. Leave directory removal to a separate check of every entry.

Use agent-status for registered files, agent-scan for historical candidates, agent-clean for requested preview or removal.
