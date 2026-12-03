# Agent Scratch tutorial

[English](tutorial.md) | [简体中文](tutorial.zh-CN.md) | [README](../README.md)

This tutorial walks through one full task in a temporary Git repository. You will create scratch files, register them, keep one file for a PR, scan the workspace, preview cleanup, and delete the remaining temporary files.

## Prerequisites

- Python 3.8 or later.
- Git on `PATH`.
- A local copy of `agent-scratch`.

Point `TOOL` at `skills/agent-scratch/scripts/artifacts.py`:

```sh
TOOL="/path/to/agent-scratch/skills/agent-scratch/scripts/artifacts.py"
```

## 1. Create a sample repository

Make a Git repository with one tracked source file and three scratch files under `.scratch/opt-a/`:

```sh
mkdir -p /tmp/demo-scratch/.scratch/opt-a
cd /tmp/demo-scratch
git init -q
printf 'def calc(x):\n\treturn x * 2\n' > app.py
git add app.py
printf 'print("bench")\n' > .scratch/opt-a/bench.py
printf '<h1>preview</h1>\n' > .scratch/opt-a/preview.html
printf 'fake-png\n' > .scratch/opt-a/diff.png
```

## 2. Register the disposable files

Register all three scratch files under task `opt-a`:

```sh
python3 "$TOOL" register --task opt-a -- \
	.scratch/opt-a/bench.py \
	.scratch/opt-a/preview.html \
	.scratch/opt-a/diff.png
```

Output:

```text
Registered 3 file(s)
```

Try registering the Git-tracked file `app.py`:

```sh
python3 "$TOOL" register -- app.py
```

The command exits non-zero and prints:

```text
tracked by Git
```

## 3. Check registered status

List entries for task `opt-a`:

```sh
python3 "$TOOL" status --task opt-a
```

Output:

```text
.scratch/opt-a: files=3 known_bytes=41
  eligible	15	.scratch/opt-a/bench.py
  eligible	9	.scratch/opt-a/diff.png
  eligible	17	.scratch/opt-a/preview.html
3 registered files
```

## 4. Keep one file out of cleanup

Assume you want to attach `.scratch/opt-a/diff.png` to a pull request. Remove it from the registry without deleting it:

```sh
python3 "$TOOL" unregister -- .scratch/opt-a/diff.png
```

Output:

```text
UNREGISTERED .scratch/opt-a/diff.png
unregistered=1 not_found=0 missing_pruned=0
```

`.scratch/opt-a/diff.png` stays on disk.

## 5. Scan for leftover candidates

Run a summary scan that skips Git-tracked files:

```sh
python3 "$TOOL" scan --summary --untracked-only
```

Output:

```text
in a scratch or tool-cache directory: files=3 bytes=41
  15	.scratch/opt-a/bench.py	[registered]
  9	.scratch/opt-a/diff.png
  17	.scratch/opt-a/preview.html	[registered]
candidates=3 bytes=41 errors=0
```

The two files still in the registry show `[registered]`.

## 6. Preview cleanup

Check what `clean` would delete for task `opt-a`:

```sh
python3 "$TOOL" clean --task opt-a --dry-run --prune-empty-dirs
```

Output:

```text
ELIGIBLE .scratch/opt-a/bench.py
ELIGIBLE .scratch/opt-a/preview.html
removed=0 eligible=2 missing=0 kept=0
```

`.scratch/opt-a` is not listed for removal because `.scratch/opt-a/diff.png` is still inside it.

## 7. Delete the eligible files

Run `clean` without `--dry-run`:

```sh
python3 "$TOOL" clean --task opt-a --prune-empty-dirs
```

Output:

```text
REMOVED .scratch/opt-a/bench.py
REMOVED .scratch/opt-a/preview.html
removed=2 eligible=0 missing=0 kept=0
```

`bench.py` and `preview.html` are gone. `app.py` and `diff.png` remain untouched.

## Same flow inside an AI coding agent

After installing with `npx skills add shendulcf/agent-scratch -y`:

1. Start work with `$agent-scratch optimize app.py and benchmark it` (or `/agent-scratch` in Claude Code and Cursor).
2. Run `$scratch-status` to inspect registered files.
3. Run `$scratch-keep .scratch/opt-a/diff.png` if you want to keep a registered file.
4. Run `$scratch-scan` to audit older leftover files.
5. Run `$scratch-clean preview`, then `$scratch-clean` to delete verified files.

## Remove the demo directory

```sh
rm -rf /tmp/demo-scratch
```
