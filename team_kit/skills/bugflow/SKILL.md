---
name: bugflow
description: >-
  App-AiHmi / App-Launcher / App-SystemUI Jira Bug 分析与修复工作流（5 阶段）：
  工单信息获取、日志提取与切片、源码+日志双轨根因分析、高置信度本地最小修复与验证、规范化分析报告与 Jira 评价输出。
  其中 App-Launcher 与 App-SystemUI 重点针对 ANR / Crash 问题，其他功能类问题仅做初步分析、不做修改。
  当用户输入 `/bugflow`、`/bugflow <KEY/URL>` 或粘贴 `https://jira.example.internal/browse/<KEY>` 链接时激活。
---

# Org 车机应用 BugFlow（团队通用版）

> **安全护栏**：严禁打印、落盘或回写任何 PAT/Token/密码；VIN/手机号等敏感信息必须脱敏；严禁自动执行 `git push`。

## 0. 代码仓库与处理边界

按本地工作区实际路径定位对应仓库（请替换为本机工作区路径，如 `<WORKSPACE_ROOT>/...`）：
- **App-AiHmi**：全类型问题支持深度分析，高置信度端上代码问题可本地修复。
- **App-Launcher**：**重点分析 ANR / Crash 问题**；高置信度 ANR/Crash 代码问题可本地修复；**其他功能类问题仅做初步分析，严禁修改代码**。
- **App-SystemUI**：**重点分析 ANR / Crash 问题**；高置信度 ANR/Crash 代码问题可本地修复；**其他功能类问题仅做初步分析，严禁修改代码**。
- **App-VoiceHub**：适配层对照仓库（**只读，严禁改写**）。

## 1. 外部归属规范

- 评论与「原因分析」**严禁体现具体人名**，只写模块名称（如 `语音主链路`、`语音适配层`、`VPA`、`系统中间件`、`HMI`、BSP/GPU 等）。

## 2. 日志与源码双轨分析

- **ANR / Crash 日志完整性门槛**：必须同时具备对应时段的 `anr` / `tombstone` 与 `logcat` 日志；若仅有单一 trace 或描述片段而缺少对应时段 `logcat`，一律判定为 `信息不足`，明确要求 QA 补充完整 `logcat` 后再定位，不得下高置信度结论。
- 围绕反馈时间点提取关键原始日志切片（保留文件名与原行号），结合对应仓库源码交叉验证。
- 输出结构化分析报告，必须包含：
  - **判定**：`代码问题` | `非代码问题` | `信息不足`
  - **置信度**：`高` | `中` | `低`
  - 归属模块、一句话根因、原始日志证据（含文件名与行号）、源码定位或待补充清单。

## 3. 高置信度本地修复准入条件

必须同时满足以下条件方可修改代码：
1. `判定 == 代码问题` 且 `置信度 == 高`，且目标仓库 `git status --porcelain` 工作区干净；
2. 仓库范围符合边界：`App-AiHmi` 全类型，或 `App-Launcher` / `App-SystemUI` 的 **ANR / Crash** 类问题（功能类问题一律跳过修改）；
3. 做最小必要修改并通过对应仓库 Gradle 编译与单元测试验证；验证失败立即 `git checkout -- .` 恢复；
4. 验证通过后仅允许生成规范本地 `git commit`（标题含 `[<KEY>]`），**严禁自动 `git push`**。

## 4. Jira 评价规范

- 写入 Jira 评论时使用 Jira Wiki Markup（`h4.`、`*加粗*`、`{{行内代码}}`、`{noformat}...{noformat}`），严禁使用 Markdown 反引号/双星号；
- 原因分析字段使用纯文本，不含具体人名与敏感凭证；
- 严禁自动流转 `Rejected` 或 `Verified`。
