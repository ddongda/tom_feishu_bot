---
name: bugflow
description: >-
  车机应用（AiHmi / Launcher / SystemUI）Jira Bug 自动扫描、取单、飞书云盘大日志按需提取、
  双轨根因分析、高置信度本地修复与 Jira 自动评价/流转/改派全流程（5 阶段）。
  其中 Launcher 与 SystemUI 重点针对 ANR / Crash 问题，其他功能类问题仅做初步分析、不做修改。
  当用户输入 `/bugflow`、`/bugflow <KEY/URL>` 或粘贴 Jira 工单链接时激活。
---

# 车机应用 BugFlow（5 阶段自动处理规范）

> **安全护栏**：严禁打印、落盘或回写任何 PAT/Token/密码；VIN/手机号等敏感信息必须脱敏；严禁自动执行 `git push`。

## 0. 工具入口与仓库边界

- **Jira 工作流脚本**：`"{{PYTHON_BIN}}" "{{KIT_DIR}}/tools/jira_workflow.py"`
- **飞书大日志按需提取脚本**：`"{{PYTHON_BIN}}" "{{KIT_DIR}}/tools/feishu_extract.py"`
- **Jira 看板只读统计脚本**：`"{{PYTHON_BIN}}" "{{KIT_DIR}}/tools/jira_stats.py"`
- **代码仓库处理边界**（按本机工作区路径定位）：
  - **主业务仓库（AiHmi）**：全类型问题支持深度分析，高置信度端上代码问题可本地修复。
  - **Launcher / SystemUI 仓库**：**重点分析 ANR / Crash 问题**；高置信度 ANR/Crash 代码问题可本地修复；**其他功能类问题仅做初步分析，严禁修改代码**。
  - **适配层对照仓库（VoiceHub）**：只读对照，严禁改写。

## Phase 1：扫描、取单与日志拉取

1. **批量扫描待处理工单**（或直接处理用户指定的 `<KEY>`）：
   ```bash
   "{{PYTHON_BIN}}" "{{KIT_DIR}}/tools/jira_workflow.py" scan --filter-id <FILTER_ID>
   ```
2. **接单流转**（`OPEN` → `IN PROCESS`）：
   ```bash
   "{{PYTHON_BIN}}" "{{KIT_DIR}}/tools/jira_workflow.py" transition <KEY> --to accept
   ```
3. **拉取工单详情与附件**：
   ```bash
   "{{PYTHON_BIN}}" "{{KIT_DIR}}/tools/jira_workflow.py" fetch <KEY> --out <BUGFIX_DIR>/<KEY>
   ```
4. **飞书云盘超大日志包按需提取**：面对百 MB～GB 级 `.zip` 日志包，禁止整包下载，使用 `feishu_extract.py` 的 `manifest` → `extract --match-regex '(dropbox/|tombstone|anr/|logcat/logd/<时段>)'` 按需提取。

## Phase 2 + 3：源码 + 日志双轨分析与三类判定

- **ANR / Crash 日志完整性门槛**：必须同时具备对应时段的 `anr` / `tombstone` 与 `logcat` 日志；若仅有单一 trace 或描述片段而缺少对应时段 `logcat`，一律判定为 `信息不足`，明确要求 QA 补充完整 `logcat` 后再定位。
- 评论与「原因分析」**严禁体现具体人名**，只写模块名称（如 `语音主链路`、`语音适配层`、`VPA`、`系统中间件` 等）。
- 输出分析报告至 `<BUGFIX_DIR>/<KEY>/<KEY>_bug分析报告.md`，必须包含：**判定**（`代码问题` | `非代码问题` | `信息不足`）、**置信度**（`高` | `中` | `低`）、归属模块、一句话根因、原始日志证据（含文件名与行号）及源码定位。

## Phase 4：高置信度代码问题的本地修复与验证

必须同时满足以下条件方可修改代码：
1. `判定 == 代码问题` 且 `置信度 == 高`，且目标仓库 `git status --porcelain` 工作区干净；
2. 仓库范围符合边界：AiHmi 全类型，或 Launcher / SystemUI 的 **ANR / Crash** 类问题（功能类问题一律跳过修改）；
3. 做最小必要修改并通过对应仓库 Gradle 编译与单元测试验证；验证失败立即 `git checkout -- .` 恢复；
4. 验证通过后仅允许生成规范本地 `git commit`（标题含 `[<KEY>]`），**严禁自动 `git push`**。

## Phase 5：Jira 评价、状态流转、改派与持久化

- 写入评论与原因分析（评论严格使用 Jira Wiki Markup，严禁 Markdown 反引号/双星号）：
  ```bash
  "{{PYTHON_BIN}}" "{{KIT_DIR}}/tools/jira_workflow.py" comment <KEY> --file <BUGFIX_DIR>/<KEY>/comment.txt --root-cause-file <BUGFIX_DIR>/<KEY>/root_cause.txt
  ```
- 仅高置信度本地修复并验证通过时，流转至 `pre-release`；若为外部模块高置信度非代码问题，可通过 `assign <KEY> --module <模块名>` 改派（依赖 `jira_config.json` 中配置的 `module_assignees`）；**严禁自动流转 `Rejected` 或 `Verified`**。
- 持久化状态：`record-state <KEY> --verdict <判定> --confidence <置信度> --status <状态> --report <报告路径>`。
