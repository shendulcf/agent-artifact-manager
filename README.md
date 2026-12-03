# Agent Scratch

[English](README.md) | [简体中文](README.zh-CN.md)

Track and remove temporary files that AI coding agents leave in a workspace, such as repro scripts, HTML previews, and before/after screenshots. Uses Python 3 standard library only. Works with Codex, Claude Code, Antigravity (IDE and `agy` CLI), Cursor, and OpenCode.

Read the [tutorial](docs/tutorial.md) for a step-by-step walkthrough.

## Skills

Invocation syntax depends on the client: `$` in Codex, `/` in Claude Code and Cursor, or plain prompts in Antigravity.

| Skill | Example | What it does |
| --- | --- | --- |
| `agent-scratch` | `$agent-scratch organize verification files for the checkout fix` | Stages new tests, repros, previews, and screenshots under `.scratch/<task>/` first; promotes verified tests and registers disposable files after review |
| `scratch-scan` | `$scratch-scan scan this project` | Lists likely leftover scripts, previews, screenshots, and caches with Git and registry status (read-only) |
| `scratch-status` | `$scratch-status` | Shows registered files grouped by task or directory, with byte sizes and current state |
| `scratch-keep` | `$scratch-keep .scratch/opt-a/diff.png` | Removes files from the cleanup registry without deleting them, or prunes missing entries |
| `scratch-clean` | `$scratch-clean preview` or `$scratch-clean` | Previews or deletes eligible registered files (must be invoked explicitly) |

## What gets deleted

During a task, newly generated tests, repro scripts, previews, and screenshots land in `.scratch/<task>/` first so the main repository stays clean. After review, lasting tests move into the project test suite, PR evidence stays unregistered, and only disposable files created by the task are registered. If a file was registered by mistake, run `scratch-keep` (or `unregister`) to take it off the list.

`scan` matches paths and filenames only. It never guesses authorship, registers files, or deletes files. Before deleting anything, `clean` checks `lstat` identity (device, inode, size, mtime), SHA-256 hash, link status, and Git tracking status. Modified files, symlinks, junctions, and Git-tracked files are kept.

## Install

Requires Node.js (`npx`), Git, and Python 3. Run in the repository root:

```sh
npx --yes skills add shendulcf/agent-scratch --full-depth -y
```

To target specific clients, pass `--agent`:

```sh
npx --yes skills add shendulcf/agent-scratch --full-depth --agent antigravity-cli claude-code codex --skill '*' -y
```

`--full-depth` is required because `agent-scratch` sits at the repository root while the four sub-skills sit under `skills/`. Add `--global` for a user-level install. On Windows PowerShell, use `npx.cmd` if execution policy blocks `npx.ps1`.

List available skills without installing:

```sh
npx --yes skills add shendulcf/agent-scratch --full-depth --list
```

## Manual install for Codex on Windows PowerShell

```powershell
$skills = Join-Path $HOME '.codex/skills'
$repo = Join-Path $skills 'agent-scratch'
git clone https://github.com/shendulcf/agent-scratch.git $repo
if ($LASTEXITCODE -ne 0) { throw 'Clone failed. Check repository access and install path.' }
foreach ($name in 'scratch-scan', 'scratch-status', 'scratch-keep', 'scratch-clean') {
	New-Item -ItemType Junction -Path (Join-Path $skills $name) -Target (Join-Path $repo "skills/$name")
}
```

Update a manual clone with `git pull --ff-only`.

## CLI usage

Run from the workspace root. Use `python3` on Linux and macOS, or `python` on Windows. Every subcommand accepts `--json`.

```sh
# For project installs, $TOOL is ./.agents/skills/agent-scratch/scripts/artifacts.py
python3 "$TOOL" scan --summary --untracked-only
python3 "$TOOL" register --task checkout-mobile -- .scratch/checkout-mobile/preview.html
python3 "$TOOL" status --task checkout-mobile --json
python3 "$TOOL" unregister -- .scratch/checkout-mobile/preview.html
python3 "$TOOL" unregister --missing
python3 "$TOOL" clean --dry-run --prune-empty-dirs
python3 "$TOOL" clean --task checkout-mobile --older-than 7d --prune-empty-dirs
```

Pass `--workspace <path>` before the subcommand to target another directory. Registrations are stored per workspace path in `agent-scratch/registry.sqlite3` (`%LOCALAPPDATA%\agent-scratch\` on Windows, `~/.local/state/agent-scratch/` on Linux and macOS).

## Project scan config (`.agent-scratch.json`)

Add an optional `.agent-scratch.json` in the workspace root to skip large directories or add custom scan patterns. This file affects `scan` only and never widens what `clean` can delete.

```json
{
	"skip_dirs": ["datasets", "checkpoints", "runs"],
	"scratch_dirs": [".scratch", "tmp_exp"],
	"extra_patterns": ["*.bak", "tmp_*.py"]
}
```

## Tests

Run the standard library `unittest` suite:

```sh
python3 -m unittest discover -s tests -v
```
