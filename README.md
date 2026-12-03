# Agent Scratch · AI Agent 临时产物管理

一组遵循开放 Agent Skills 规范、零第三方依赖的技能与 Python 工具，用于管理 **AI 编程 Agent 在工作区生成的临时文件**（复现脚本、预览页面、修改前后对比图与差异图）。兼容 **Codex、Claude Code、Antigravity（IDE / `agy` CLI）、Cursor、OpenCode** 等主流客户端。

## 在各类 AI 编程 Agent 中使用

不同客户端的显式触发前缀略有差异（Codex 用 `$`，Claude Code / Cursor 用 `/`，Antigravity 等也支持自然语言直接命中）：

| 技能 | 调用示例（Codex / Claude Code） | 用途 |
| --- | --- | --- |
| `agent-scratch` | `$agent-scratch 整理这次结算页修复的验证产物` | 开工前沿用既有目录，执行中按任务归集，收尾时登记已用完的临时文件 |
| `agent-scan` | `$agent-scan 扫描当前项目` | 只读盘点可能遗留的脚本、页面、截图和缓存，标注 Git 跟踪与登记状态 |
| `agent-status` | `$agent-status` | 按任务或目录查看已登记文件的数量、已知体积及当前状态 |
| `agent-clean` | `$agent-clean 预览` 或 `$agent-clean` | 预览或执行清理（已禁止模型隐式自动触发，必须由你显式调用） |

## 哪些文件会被清理

Agent 仅在确认文件由本次任务生成、用途已结束且无外部依赖后才执行登记（`register`）。需要保留放进 PR 的对比图或长期回归测试应保留在项目测试套件或交付目录；若误登记，可用 `unregister` 随时撤销而不删文件。

`scan` 仅依据路径与命名规则盘点候选，不会推断 AI 作者身份，也不会自动登记或删除。执行 `clean` 前会再次校验文件身份、修改时间、SHA-256 摘要和 Git 跟踪状态：登记后被修改、替换、变成符号链接/目录联接或已被 Git 跟踪的文件都会保留。

## 使用 npx 自动安装（多端通用）

需要 Node.js（含 npx）、Git、Python 3，以及本仓库的读取权限。在目标项目根目录执行：

```sh
npx --yes skills add shendulcf/agent-scratch --full-depth -y
```

省略 `--agent` 时安装器会自动检测本机客户端；仅需指定客户端时可显式传入 `--agent`，例如：

```sh
npx --yes skills add shendulcf/agent-scratch --full-depth --agent antigravity-cli claude-code codex --skill '*' -y
```

本仓库的主技能位于根目录，三个子技能在 `skills/` 中，因此需要 `--full-depth` 才能全部发现。要安装到用户级全局目录，在命令末尾追加 `--global`。Windows PowerShell 若策略限制运行 `npx.ps1`，可将 `npx` 写为 `npx.cmd`。

只查看可用技能：

```sh
npx --yes skills add shendulcf/agent-scratch --full-depth --list
```

## 手动安装到 Codex（Windows PowerShell）

```powershell
$skills = Join-Path $HOME '.codex/skills'
$repo = Join-Path $skills 'agent-scratch'
git clone https://github.com/shendulcf/agent-scratch.git $repo
if ($LASTEXITCODE -ne 0) { throw '克隆失败，请检查仓库访问权限和安装路径。' }
foreach ($name in 'agent-scan', 'agent-status', 'agent-clean') {
    New-Item -ItemType Junction -Path (Join-Path $skills $name) -Target (Join-Path $repo "skills/$name")
}
```

已安装的副本可在仓库目录运行 `git pull --ff-only` 更新。

## 从命令行使用

在要管理的工作区根目录运行（Linux/macOS 可将 `python` 换为 `python3`）。所有子命令均支持 `--json` 输出结构化结果：

```powershell
# npx 项目安装路径通常为 ./.agents/skills/agent-scratch/scripts/artifacts.py
$tool = Join-Path $HOME '.codex/skills/agent-scratch/scripts/artifacts.py'
python $tool scan --summary --untracked-only
python $tool register --task checkout-mobile -- .scratch/checkout-mobile/preview.html
python $tool status --task checkout-mobile --json
python $tool unregister -- .scratch/checkout-mobile/preview.html  # 撤销登记但不删文件
python $tool unregister --missing                                # 清理已不存在的失效登记项
python $tool clean --dry-run --prune-empty-dirs                  # 预览清理及将回收的空目录
python $tool clean --task checkout-mobile --older-than 7d --prune-empty-dirs
```

在其他目录运行时，可在子命令前传入 `--workspace <路径>`。登记记录按工作区绝对路径隔离，存储在本地状态目录 `agent-scratch/registry.sqlite3` 中，并自动兼容旧版表结构。

## 可选：项目级扫描配置（`.agent-scratch.json`）

如需跳过大型数据/构建目录或补充自定义扫描规则，可在工作区根目录放置可选的 `.agent-scratch.json`（只影响 `scan`，不会扩大 `clean` 的删除边界）：

```json
{
  "skip_dirs": ["datasets", "checkpoints", "runs"],
  "scratch_dirs": [".scratch", "tmp_exp"],
  "extra_patterns": ["*.bak", "tmp_*.py"]
}
```

## 运行测试

本仓库测试仅依赖 Python 标准库 `unittest`，包含功能、安全不变量与跨 Agent 技能契约测试：

```sh
python3 -m unittest discover -s tests -v
```
