---
name: agent-status
description: 查看当前工作区已登记的临时产物、各任务的文件数、已知体积及清理状态。用户输入 agent_status 或要求查看登记清单时使用。
---

# 查看登记状态

从目标工作区运行父技能的清单查询。按任务目录报告数量和已知字节数，并列出可清理、已修改、已跟踪、缺失或无法核验的条目。对于自定义目录结构，按文件所在目录分组。

使用配套的 `agent-artifact-manager/scripts/artifacts.py`。默认 Windows 安装位置示例如下：

使用已加载的主技能目录定位 `scripts/artifacts.py`。npx 项目安装的路径为 `.agents/skills/agent-artifact-manager/scripts/artifacts.py`（相对于安装项目根目录）；下例采用手动安装路径。

```powershell
python "$HOME/.codex/skills/agent-artifact-manager/scripts/artifacts.py" --workspace . status
```
