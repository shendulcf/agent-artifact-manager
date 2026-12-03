---
name: agent-scratch
description: Plan, group and retire temporary AI coding artifacts such as repro scripts, previews and comparison images (产物管理, 临时文件).
---

1. Follow existing test, delivery and scratch locations. Run existing checks when sufficient. Create a task directory such as `.scratch/<task>/` only when files are needed.
2. Group each repro, preview and before/after/diff set by task and scenario. Promote lasting regressions and fixtures into the existing test suite.
3. Deliver requested outputs with working dependencies. Link review evidence to the change. Keep unknown files in place.
4. Register only files created for this task, no longer needed or referenced. From the workspace root run `python3 "<this skill>/scripts/artifacts.py" register [--task <task>] -- <relative files...>` (use `python` on Windows if `python3` is unavailable). Never bulk-register scan results. Use `unregister -- <relative files...>` to revoke a registration without deleting the file. Leave directory removal to a separate check of every entry.

Use scratch-status for registered files, scratch-scan for historical candidates, scratch-keep to revoke registrations or prune missing entries, and scratch-clean for requested preview or removal.
