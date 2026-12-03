---
name: jira-stats
description: >-
  车机座舱 Jira 看板与问题单只读统计技能：一键统计 CAR-STD / CAR-PRO 个人与组内问题数，
  支持秒查黑花卡、CRASH、实车易感知、音频异常、高问题等级(S/A/B)、升级、3天未更新等专项看板。
  当用户询问 Jira 问题统计、看板数据、待处理单数或筛选器明细时激活。
---

# Jira 只读统计规范

- **统一 CLI 入口**：`"{{PYTHON_BIN}}" "{{KIT_DIR}}/tools/jira_stats.py"`
- **凭证位置**：优先读取 `JIRA_WORKFLOW_CONFIG` 环境变量，其次 `{{KIT_DIR}}/config/jira_config.json`，其次 `~/.workbuddy/config/jira/jira_config.json`（严禁明文打印 PAT）。
- **严禁新建临时统计脚本**：所有统计直接通过上述 CLI 完成。

## 常用查询命令

- 一键汇总常用车型/视角筛选器（`car-std`、`car-pro`、`car-pro-group`）：
  `presets`（按需追加 `--details` 或 `--only car-pro`）
- 查询默认总览看板（`20000`）或专项看板：
  `dashboard` 或 `dashboard --board <黑花卡|crash|易感知|音频|sab|升级|3天未更新>`（按人筛选追加 `--assignee me --details`）
- 查询指定筛选器或 preset 明细：
  `issues --preset <car-std|car-pro|car-pro-group>` 或 `issues --filter-id <ID>`
