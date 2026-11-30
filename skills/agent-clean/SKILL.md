---
name: agent-clean
description: 用户输入 agent_clean、请求一键清理工作区产物或预览清理清单时使用。运行 agent-artifact-manager 的登记清理器，报告删除、保留和缺失的文件数量。
---

# 工作区产物清理

`agent_clean` 是对话简写。以用户指定的工作区根目录运行清理；省略时使用当前工作区。用户要求预览、列出或查看结果时使用 `clean --preview`。单独输入 `agent_clean` 或显式调用本技能时执行 `clean`。

使用配套安装的父技能 `agent-artifact-manager/scripts/artifacts.py`。以下 PowerShell 示例假设当前目录是目标工作区，父技能安装在默认位置。

使用已加载的主技能目录定位 `scripts/artifacts.py`。npx 项目安装的路径为 `.agents/skills/agent-artifact-manager/scripts/artifacts.py`（相对于安装项目根目录）；下例采用手动安装路径。

```powershell
python "$HOME/.codex/skills/agent-artifact-manager/scripts/artifacts.py" clean
```

从其他目录调用时在子命令前传入 `--workspace <工作区根目录>`。保留脚本的登记、指纹和 Git 检查；只处理已有清单，清理期间不要补登文件。根据脚本输出报告实际删除数或预览可删除数，并说明跳过原因和错误。
