# Agent Scratch 使用教程

[English](tutorial.md) | [简体中文](tutorial.zh-CN.md) | [返回 README](../README.zh-CN.md)

本教程在临时 Git 仓库里完整跑一遍流程：建临时文件、按任务登记、撤销保留其中一张图、扫描工作区、预览清理，再删除剩余临时文件。

## 准备条件

- Python 3.8 或更高版本。
- `git` 在 `PATH` 中可用。
- 本地已克隆 `agent-scratch`。

先设置 `TOOL` 指向 `skills/agent-scratch/scripts/artifacts.py`（Windows PowerShell 用 `$TOOL = "..."`）：

```sh
TOOL="/path/to/agent-scratch/skills/agent-scratch/scripts/artifacts.py"
```

## 1. 建一个示例仓库

放 1 个受 Git 跟踪的源码文件 `app.py`，再在 `.scratch/opt-a/` 下放 3 个临时文件：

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

## 2. 按任务登记临时文件

把 3 个临时文件登记到任务 `opt-a`：

```sh
python3 "$TOOL" register --task opt-a -- \
	.scratch/opt-a/bench.py \
	.scratch/opt-a/preview.html \
	.scratch/opt-a/diff.png
```

输出：

```text
Registered 3 file(s)
```

试着登记 Git 跟踪的 `app.py`：

```sh
python3 "$TOOL" register -- app.py
```

命令返回非零状态码，并输出：

```text
tracked by Git
```

## 3. 查看登记状态

查看任务 `opt-a` 的已登记文件：

```sh
python3 "$TOOL" status --task opt-a
```

输出：

```text
.scratch/opt-a: files=3 known_bytes=41
  eligible	15	.scratch/opt-a/bench.py
  eligible	9	.scratch/opt-a/diff.png
  eligible	17	.scratch/opt-a/preview.html
3 registered files
```

## 4. 保留其中一张图

假设 `.scratch/opt-a/diff.png` 要放进 PR，把它移出清理清单，磁盘文件保留不动：

```sh
python3 "$TOOL" unregister -- .scratch/opt-a/diff.png
```

输出：

```text
UNREGISTERED .scratch/opt-a/diff.png
unregistered=1 not_found=0 missing_pruned=0
```

## 5. 扫描遗留候选文件

执行汇总扫描并跳过 Git 已跟踪文件：

```sh
python3 "$TOOL" scan --summary --untracked-only
```

输出：

```text
in a scratch or tool-cache directory: files=3 bytes=41
  15	.scratch/opt-a/bench.py	[registered]
  9	.scratch/opt-a/diff.png
  17	.scratch/opt-a/preview.html	[registered]
candidates=3 bytes=41 errors=0
```

仍在清理清单里的两项会带上 `[registered]` 标记。

## 6. 预览清理

查看 `clean` 对 `opt-a` 会执行哪些操作：

```sh
python3 "$TOOL" clean --task opt-a --dry-run --prune-empty-dirs
```

输出：

```text
ELIGIBLE .scratch/opt-a/bench.py
ELIGIBLE .scratch/opt-a/preview.html
removed=0 eligible=2 missing=0 kept=0
```

目录里还有 `diff.png`，所以 `.scratch/opt-a` 不会被列入待回收空目录。

## 7. 执行删除

去掉 `--dry-run` 正式清理：

```sh
python3 "$TOOL" clean --task opt-a --prune-empty-dirs
```

输出：

```text
REMOVED .scratch/opt-a/bench.py
REMOVED .scratch/opt-a/preview.html
removed=2 eligible=0 missing=0 kept=0
```

`bench.py` 和 `preview.html` 已删除，`app.py` 与 `diff.png` 完好保留。

## 在 AI 编程 Agent 里使用

通过 `npx skills add shendulcf/agent-scratch -y` 安装后，直接在对话里调用：

1. 用 `$agent-scratch 优化 app.py 并做基准对比` 开工（Claude Code 与 Cursor 用 `/agent-scratch`）。
2. 用 `$scratch-status` 查看已登记文件。
3. 需要保留某个已登记文件时，用 `$scratch-keep .scratch/opt-a/diff.png`。
4. 用 `$scratch-scan` 盘点历史遗留候选文件。
5. 先 `$scratch-clean 预览`，确认后 `$scratch-clean` 删除。

## 删除示例目录

```sh
rm -rf /tmp/demo-scratch
```
