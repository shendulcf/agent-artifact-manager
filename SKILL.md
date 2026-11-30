---
name: agent-artifact-manager
description: 在 AI 编程 Agent 的任务涉及一次性验证脚本、预览页、对比截图或其他中间文件时，规划存放位置，并在收尾时判断哪些产物应交付、保留或清理。
---

# AI Agent 产物管理

## 开工前

查看项目已有的测试结构、交付位置和临时目录约定。正式回归测试沿用测试套件的布局，报告或页面遵循用户指定的交付位置。能用已有测试完成验证，就直接运行；等到确有文件要落盘时，再创建目录。

给本次任务的临时产物选一个专属目录，例如 `.scratch/checkout-mobile/`。优先使用项目已有的临时位置。避免在项目根目录为所有任务分别建立 `screenshots/`、`previews/`、`debug/`。

## 执行中

按验证问题把相关文件放在一起。例如，把一次性复现脚本、试布局的 `preview.html` 和同一场景的 `before.png`、`after.png`、`diff.png` 放在任务目录中。若要比较多种场景，可再按场景分组。文件的用途决定去向：作为交付件的页面放到交付位置。

判断长期价值时问：“下个月谁还会用它，用来做什么？”若失败场景值得持续防范，就把它整理为项目现有测试命令可运行的回归测试，必要的测试数据随测试维护。

## 收尾时

核对实际交付件及其依赖，确保移动或清理后仍可打开、运行。评审需要视觉证据时，保留一组能说明对应改动的截图，并在已有的交付说明、变更记录或回复中链接它们。

清理前逐项确认文件由本次任务生成、用途已结束且不再被引用。来源不清的文件保留原位。只有目录内的全部内容都满足清理条件时，才整目录清理。

## 登记与清理

把本次生成、用途已结束、依赖已核对且可随时删除的文件逐个登记。交付件、待评审的截图及其依赖保留在清单之外。不要按文件名或扩展名批量补登历史文件。

在目标工作区根目录运行登记命令。以下 PowerShell 示例使用默认安装路径：

使用已加载的主技能目录定位 `scripts/artifacts.py`。npx 项目安装的路径为 `.agents/skills/agent-artifact-manager/scripts/artifacts.py`（相对于安装项目根目录）；下例采用手动安装路径。

```powershell
python "$HOME/.codex/skills/agent-artifact-manager/scripts/artifacts.py" register -- .scratch/checkout-mobile/preview.html
```

需要从其他目录登记时，在子命令前传入 `--workspace <根目录>`。用户要求清理或预览时，使用配套子技能 [agent-clean](skills/agent-clean/SKILL.md)。

查看已登记产物的状态与体积时使用 [agent-status](skills/agent-status/SKILL.md)。盘点指定目录中可能遗留的脚本、截图、页面和缓存时使用 [agent-scan](skills/agent-scan/SKILL.md)。
