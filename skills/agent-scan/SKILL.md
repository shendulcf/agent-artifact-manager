---
name: agent-scan
description: 用户输入 agent_scan 或要求盘点指定目录中可能遗留的验证脚本、页面、截图和缓存时，执行只读扫描并报告匹配原因。
---

# 扫描历史产物

以用户指定目录作为扫描根目录，默认使用当前工作区。输出候选路径、大小和匹配原因。名称和目录只提供线索，正式测试、已跟踪的截图和交付页面也可能命中。结果过多时按类别汇总并列出代表路径，说明跳过或读取失败的范围。扫描结果仅供复核，不据此登记或删除。

使用配套的 `agent-artifact-manager/scripts/artifacts.py`。默认 Windows 安装位置示例如下：

使用已加载的主技能目录定位 `scripts/artifacts.py`。npx 项目安装的路径为 `.agents/skills/agent-artifact-manager/scripts/artifacts.py`（相对于安装项目根目录）；下例采用手动安装路径。

```powershell
python "$HOME/.codex/skills/agent-artifact-manager/scripts/artifacts.py" --workspace . scan
```
