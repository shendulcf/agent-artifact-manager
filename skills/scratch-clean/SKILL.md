---
name: scratch-clean
description: Preview or clean registered workspace scratch files (scratch_clean, 清理产物).
disable-model-invocation: true
---

Run `python3 "<manager>/scripts/artifacts.py" --workspace "<root>" clean` (use `python` on Windows if `python3` is unavailable). Resolve `<manager>` from sibling `../agent-scratch`, then project/user skill directories (`.agents/skills/agent-scratch`, `.claude/skills/agent-scratch`, `.cursor/skills/agent-scratch`, or `~/.codex/skills/agent-scratch`); default `<root>` to the current workspace. Add `--preview` (or `--dry-run`) for a preview, `--task <name>` or `--older-than <duration>` to scope cleanup, `--prune-empty-dirs` to remove empty subdirectories under `.scratch/`, and `--json` for structured output. An explicit clean invocation executes cleanup. Use existing registrations only. Report counts, skips and errors.
