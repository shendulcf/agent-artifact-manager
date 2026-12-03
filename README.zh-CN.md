# Agent Scratch

[English](README.md) | [简体中文](README.zh-CN.md)

管理 AI 编程 Agent 在工作区留下的临时文件（复现脚本、HTML 预览页、前后对比截图），只依赖 Python 3 标准库。支持 Codex、Claude Code、Antigravity（IDE 与 `agy` CLI）、Cursor 和 OpenCode。

想先跑一遍完整例子，直接看[使用教程](docs/tutorial.zh-CN.md)。

## 技能列表

不同客户端的触发前缀略有差异：Codex 用 `$`，Claude Code 和 Cursor 用 `/`，Antigravity 可以直接用自然语言调用。

| 技能 | 调用示例 | 作用 |
| --- | --- | --- |
| `agent-scratch` | `$agent-scratch 整理这次结算页修复的验证产物` | 先将新生成的测试、复现脚本、预览页和截图统一暂存到 `.scratch/<task>/`，验收后再晋升长期测试并登记可删文件 |
| `scratch-scan` | `$scratch-scan 扫描当前项目` | 只读扫描可能遗留的脚本、预览页、截图和缓存，标注 Git 与登记状态 |
| `scratch-status` | `$scratch-status` | 按任务或目录列出已登记文件、字节数和当前状态 |
| `scratch-keep` | `$scratch-keep .scratch/opt-a/diff.png` | 把文件移出清理清单而不删磁盘文件，或清理已不存在的失效记录 |
| `scratch-clean` | `$scratch-clean 预览` 或 `$scratch-clean` | 预览或删除符合条件的已登记文件（已禁止模型自动触发） |

## 哪些文件会被删除

任务执行期间，新生成的测试代码、复现脚本、预览页和对比图先统一放进 `.scratch/<task>/`，不提前污染正式目录。验收通过后，有长期价值的测试再迁入项目测试套件，准备放进 PR 的截图保持未登记，其余一次性产物才执行登记。如果误登记了文件，运行 `scratch-keep`（或 `unregister`）即可撤销。

`scan` 只按路径和文件名匹配，不推断文件是不是 AI 写的，也不登记或删除文件。`clean` 删除前会再次核对 `lstat` 身份（设备号、inode、体积、修改时间）、SHA-256 摘要、链接状态和 Git 跟踪状态。登记后改过的文件、符号链接、目录联接以及 Git 跟踪文件都会保留。

## 安装

需要 Node.js（含 `npx`）、Git 和 Python 3。在目标仓库根目录运行：

```sh
npx --yes skills add shendulcf/agent-scratch --full-depth -y
```

只装给指定客户端时加上 `--agent`：

```sh
npx --yes skills add shendulcf/agent-scratch --full-depth --agent antigravity-cli claude-code codex --skill '*' -y
```

主技能在仓库根目录，4 个子技能在 `skills/` 下，所以必须带 `--full-depth`。装到用户级目录在末尾加 `--global`。Windows PowerShell 若拦截 `npx.ps1`，把 `npx` 换成 `npx.cmd`。

只列出可用技能、不安装：

```sh
npx --yes skills add shendulcf/agent-scratch --full-depth --list
```

## Windows PowerShell 手动安装到 Codex

```powershell
$skills = Join-Path $HOME '.codex/skills'
$repo = Join-Path $skills 'agent-scratch'
git clone https://github.com/shendulcf/agent-scratch.git $repo
if ($LASTEXITCODE -ne 0) { throw '克隆失败，请检查仓库访问权限和安装路径。' }
foreach ($name in 'scratch-scan', 'scratch-status', 'scratch-keep', 'scratch-clean') {
	New-Item -ItemType Junction -Path (Join-Path $skills $name) -Target (Join-Path $repo "skills/$name")
}
```

手动检出的副本在仓库目录运行 `git pull --ff-only` 更新。

## 命令行用法

在工作区根目录执行（Linux 和 macOS 用 `python3`，Windows 用 `python`）。所有子命令都支持 `--json`。

```powershell
# npx 项目安装路径通常为 ./.agents/skills/agent-scratch/scripts/artifacts.py
$tool = Join-Path $HOME '.codex/skills/agent-scratch/scripts/artifacts.py'
python $tool scan --summary --untracked-only
python $tool register --task checkout-mobile -- .scratch/checkout-mobile/preview.html
python $tool status --task checkout-mobile --json
python $tool unregister -- .scratch/checkout-mobile/preview.html
python $tool unregister --missing
python $tool clean --dry-run --prune-empty-dirs
python $tool clean --task checkout-mobile --older-than 7d --prune-empty-dirs
```

管理其他目录时，在子命令前加 `--workspace <路径>`。登记记录按工作区绝对路径隔离，存在 `agent-scratch/registry.sqlite3`（Windows 位于 `%LOCALAPPDATA%\agent-scratch\`，Linux 和 macOS 位于 `~/.local/state/agent-scratch/`）。

## 项目级扫描配置（`.agent-scratch.json`）

在工作区根目录放一个可选的 `.agent-scratch.json`，可以跳过大型数据或构建目录，也可以追加自定义扫描规则。该文件只影响 `scan`，不改变 `clean` 的删除范围。

```json
{
	"skip_dirs": ["datasets", "checkpoints", "runs"],
	"scratch_dirs": [".scratch", "tmp_exp"],
	"extra_patterns": ["*.bak", "tmp_*.py"]
}
```

## 运行测试

运行 Python 标准库 `unittest` 测试集：

```sh
python3 -m unittest discover -s tests -v
```
