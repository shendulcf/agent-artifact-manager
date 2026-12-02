# Agent Artifact Manager · AI Agent 产物管理

一组用于管理 **AI 编程 Agent 在工作区生成的文件** 的 Agent 技能。比如，Agent 排查界面遮挡时可能留下复现脚本、预览页面、修改前后的截图和差异图。这组技能帮助决定哪些文件用于交付或长期回归测试，哪些可以在验证结束后登记清理。

## 在 Codex 中使用

| 技能 | 调用示例 | 用途 |
| --- | --- | --- |
| `$agent-artifact-manager` | `$agent-artifact-manager 整理这次结算页修复的验证产物` | 开工前选定位置，执行中按任务归集，收尾时登记已用完的临时文件 |
| `$agent-scan` | `$agent-scan 扫描当前项目` | 只读盘点可能遗留的脚本、页面、截图和缓存，列出路径、大小及匹配原因 |
| `$agent-status` | `$agent-status` | 按目录查看已登记文件的数量、已知体积及当前状态 |
| `$agent-clean` | `$agent-clean 预览` 或 `$agent-clean` | 预览或执行清理，仅处理当前工作区中符合条件的登记项 |

## 哪些文件会被清理

Agent 在任务中确认文件由本次任务生成、用途已结束且没有依赖后，才将它登记。例如，已经用完的临时预览页可以登记；准备放进 PR 的对比图应保留，长期回归测试应进入项目测试套件。若需撤销已登记但决定保留的文件，可使用 `unregister` 子命令。

扫描依据是文件名和目录。人工创建的文件也可能命中，候选列表不能证明文件由 AI 生成。扫描不会自动登记。清理执行时会再次检查文件身份、修改时间、内容摘要和 Git 跟踪状态。登记后被编辑或替换的文件、符号链接/目录联接以及已被 Git 跟踪的文件都会保留。

## 使用 npx 自动安装

需要 Node.js（含 npx）、Git 和本私有仓库的读取权限。运行技能脚本还需要 Python 3。在目标项目根目录执行：

```sh
npx --yes skills add shendulcf/agent-artifact-manager --full-depth -y
```

省略 `--agent` 时由安装器检测本机客户端并选择项目级技能入口。`-y` 表示接受默认选择；若未检测到客户端，skills 1.5.18 可能为全部支持的目标安装。仅需一个目标时可显式传入 `--agent`。本仓库的主技能位于根目录，三个子技能在 `skills/` 中，因此需要 `--full-depth` 才能全部发现。要安装到用户级，可在命令末尾加 `--global`。已有手动安装的 Git 检出可继续用 `git pull --ff-only` 更新。

只查看可用技能：

```sh
npx --yes skills add shendulcf/agent-artifact-manager --full-depth --list
```

安装后开启新的 Codex 会话。Windows PowerShell 若限制运行 `npx.ps1`，可将上述命令中的 `npx` 写作 `npx.cmd`。

## 可选：指定目标 Agent

在目标项目根目录执行。使用 Antigravity CLI（`agy`）时：

```sh
npx --yes skills add shendulcf/agent-artifact-manager --full-depth --agent antigravity-cli --skill '*' -y
```

Claude Code 使用 `--agent claude-code`，Antigravity 桌面版使用 `--agent antigravity`。也可一次指定多个目标，例如 `--agent antigravity-cli claude-code`。用户级安装可追加 `--global`。仓库为私有，安装时需要 Git 读取权限。

已用 skills 1.5.18 在隔离的 Windows 项目验证三个目标的项目级安装。两个 Antigravity 目标使用 `.agents/skills/`，Claude Code 在 `.claude/skills/` 下建立对应入口。验证覆盖安装器和技能文件；客户端内的技能调用仍待分别验证。

## 手动安装到 Codex（Windows PowerShell）

需要 Git、Python 3，以及此私有仓库的读取权限。以下命令用于首次安装到默认用户技能目录：

```powershell
$skills = Join-Path $HOME '.codex/skills'
$repo = Join-Path $skills 'agent-artifact-manager'
git clone https://github.com/shendulcf/agent-artifact-manager.git $repo
if ($LASTEXITCODE -ne 0) { throw '克隆失败，请检查仓库访问权限和安装路径。' }
foreach ($name in 'agent-scan', 'agent-status', 'agent-clean') {
    New-Item -ItemType Junction -Path (Join-Path $skills $name) -Target (Join-Path $repo "skills/$name")
}
```

安装后打开新的 Codex 会话即可调用。已安装的副本可在仓库目录运行 `git pull --ff-only` 更新。

## 从命令行使用

在要管理的工作区根目录运行（Linux/macOS 可将 `python` 换为 `python3`）。以下示例中，只有已确认用完的文件才适合执行登记步骤。所有子命令均支持 `--json` 输出结构化结果，便于 Agent 解析。

```powershell
# 手动安装的示例；npx 项目安装请使用 ./.agents/skills/agent-artifact-manager/scripts/artifacts.py
$tool = Join-Path $HOME '.codex/skills/agent-artifact-manager/scripts/artifacts.py'
python $tool scan --summary  # 按原因统计，最多各列三个示例；去掉 --summary 查看全部路径
python $tool register -- .scratch/checkout-mobile/preview.html
python $tool status --json
python $tool unregister -- .scratch/checkout-mobile/preview.html  # 撤销登记但不删除磁盘文件
python $tool unregister --missing                                # 清理已不存在的失效登记项
python $tool clean --preview
python $tool clean
```

在其他目录运行时，可在子命令前传入 `--workspace <路径>`。登记记录按工作区绝对路径隔离，沿用既有本地数据库并自动兼容旧版表结构。

## 运行测试

本仓库测试仅依赖 Python 标准库 `unittest`：

```sh
python3 -m unittest discover -s tests -v
```
