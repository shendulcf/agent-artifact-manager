---
name: agent-scratch
description: Stage, triage and retire AI coding artifacts such as new tests, repro scripts, previews and comparison images (产物管理, 临时文件).
---

1. Stage all newly created tests, repro scripts, HTML previews, before/after/diff images, and intermediate outputs inside `.scratch/<task>/` first (for example `.scratch/<task>/tests/` or `.scratch/<task>/previews/`), even when a test may have long-term value. Keep existing source and test directories clean during exploration. Run existing project checks directly when no new files are needed.
2. After verification and review, triage `.scratch/<task>/`: promote lasting tests and fixtures into the project test suite, keep requested deliverables and PR evidence with working links, and retire the rest. Keep pre-existing unknown files in place.
3. Register only files created for this task that are no longer needed or referenced. From the workspace root run `python3 "<this skill>/scripts/artifacts.py" register [--task <task>] -- <relative files...>` (use `python` on Windows if `python3` is unavailable). Never bulk-register scan results.
4. Use `scratch-status` for registered files, `scratch-scan` for historical candidates, `scratch-keep` to revoke registrations or prune missing entries, and `scratch-clean` for requested preview or removal.
