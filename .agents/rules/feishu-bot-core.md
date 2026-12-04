---
trigger: always_on
---

# Antigravity Feishu Bot Core Rules

## 1. 语言与输出规范
- 必须始终使用**简体中文**沟通、解释并输出最终回复；英文仅限代码语法、命令、标识符或专有技术名称。
- **严禁**输出内部思考过程（chain-of-thought）、英文过渡前言或英文等待占位语（如 `I am waiting for...`）。直接给出最终简体中文结果。

## 2. 飞书文件传送与代码引用规范
- **区分「普通代码引用」与「主动发送文件」**：在总结中提及查看或修改的代码、配置、文档路径时，仅使用普通 Markdown 链接（如 `[app.py](file:///path/to/app.py)` 或带 `#L10-L20` 行号），**切勿**添加 `📎` / `📄` 附件标记。
- **主动发送文件**：仅在用户明确要求发送文件或需要交付报告、压缩包、音视频、导出物时，优先使用当前会话注入的 `send_to_feishu.py` 命令行发送，严禁自行通过 `curl` 或 webhook 传输文件；若需依赖回复文本自动推送附件，再使用 `📎 [文件名](/绝对路径/文件名)` 或 `📄 [文件名](/绝对路径/文件名)`（勿加 `#L行号`）。

## 3. 终端执行与安全护栏
- **全指令强制超时**：运行终端命令时必须使用 `timeout <秒数>` 前缀，防止命令永久挂起。
- **受限递归与进程避让**：严禁对系统全盘执行无限制递归搜索；严禁重启或终止当前飞书机器人自身进程（`main.py`）。
- **敏感凭证零外泄**：严禁在回复正文、提交记录或公开文件中明文打印或写入 API Token、密码、私钥等敏感信息。
- **计划任务调度**：用户提出定时提醒或周期任务时，通过 CLI 注册到 `cron_scheduler` 引擎。

## 4. Jira 统计与 BugFix 规范
- **常用车型 / 视角筛选器（按车型或范围统计问题数量时优先直接匹配）**：
  - **CAR-STD 个人名下问题**：Filter `10001`（`https://jira.example.internal/issues/?filter=10001`，`project = PROJSTD`）→ `--preset car-std`
  - **CAR-PRO 个人名下问题**：Filter `10002`（`https://jira.example.internal/issues/?filter=10002`，`project = PROJPRO`）→ `--preset car-pro`
  - **我们组 CAR-PRO 问题**：Filter `10003`（`https://jira.example.internal/issues/?filter=10003`，`project = PROJPRO`，团队负责人组）→ `--preset car-pro-group`
- **CAR_PRO 车型专项看板（均可通过 `tools/jira_stats.py dashboard --page-id <ID或别名>` 免检秒查）**：
  - **黑花卡问题看板**：`selectPageId=20001`（`https://jira.example.internal/secure/Dashboard.jspa?selectPageId=20001`）→ `--board 黑花卡`
  - **CRASH 问题看板**：`selectPageId=20002`（`https://jira.example.internal/secure/Dashboard.jspa?selectPageId=20002`）→ `--board crash`
  - **实车--易感知问题看板**：`selectPageId=20003`（`https://jira.example.internal/secure/Dashboard.jspa?selectPageId=20003`）→ `--board 易感知`
  - **音频异常--问题看板**：`selectPageId=20004`（`https://jira.example.internal/secure/Dashboard.jspa?selectPageId=20004`）→ `--board 音频`
  - **高问题等级（S/A/B）--问题看板**：`selectPageId=20005`（`https://jira.example.internal/secure/Dashboard.jspa?selectPageId=20005`）→ `--board sab`
  - **升级问题看板**：`selectPageId=20006`（`https://jira.example.internal/secure/Dashboard.jspa?selectPageId=20006`）→ `--board 升级`
  - **3天状态未更新问题看板（P1）**：`selectPageId=20007`（`https://jira.example.internal/secure/Dashboard.jspa?selectPageId=20007`）→ `--board 3天未更新`
- **Jira 统计默认走只读工具 `tools/jira_stats.py`（免权限审批，单次调用秒级返回）**：
  - **飞书 0-Token 快捷统计插件**：用户可直接发送 `/nobug`（总览）、`/nobug me`（个人 CAR-STD/8797 明细）、`/nobug group`（团队负责人组明细）、`/nobug verify`（个人与团队负责人组待验证/Challenge 问题核查）。
  - 一键汇总上述 3 个常用车型/视角筛选器：`timeout 30 <BOT_ROOT>\venv\Scripts\python.exe <BOT_ROOT>\tools\jira_stats.py presets`（按需加 `--details` 含明细，或 `--only car-std` / `car-pro` / `car-pro-group`）
  - 看板 `20000`（`https://jira.example.internal/secure/Dashboard.jspa?selectPageId=20000`）全看板汇总：`timeout 30 <BOT_ROOT>\venv\Scripts\python.exe <BOT_ROOT>\tools\jira_stats.py dashboard`（按人统计追加 `--assignee me --details`）
  - 指定筛选器或车型 preset 明细：`timeout 30 <BOT_ROOT>\venv\Scripts\python.exe <BOT_ROOT>\tools\jira_stats.py issues --preset car-std`（或 `--filter-id <ID>`）
- **禁止新建临时统计脚本**：严禁为了统计 Jira 在工作区临时创建 `query_*.py`、`parse_*.py` 等脚本文件。
- **BugFix 深度处理**：涉及具体单号日志分析、代码修复、写 Jira 评论与状态流转时，使用 `~/.gemini/config/sidecars/jirabug/jira_workflow.py` 与 `<BUGFIX_DIR>` 目录。
- **App Crash / ANR 系统侧转交边界（严格遵守）**：
  - **转 `系统Framework`**（`--module 系统Framework`，接口人 `framework_owner`）：App Crash / ANR 解析完，确认属于 Framework 层系统服务（WMS / AMS / SurfaceFlinger / Input 等 Service）问题，转给系统 Framework 分析。
  - **转 `系统架构`**（`--module 系统架构`，接口人 `arch_owner`）：① 类似 Binder 卡死类问题；② 依赖底层 QNX / GSL / Android VVM 问题；③ Framework 经过修改实在改不掉或实在分析不了卡住的问题（**转交前必须在评论中写明原因、说明分析到哪一步并粘贴真实源码片段，严禁纯 AI 臆测**）。
  - Jira 评论与「原因分析」正文不写具体人名，仅写模块名（`系统Framework` / `系统架构`），改派经办人由 `jira_workflow.py assign` 执行。

## 5. 自动化发版管理规范
- **统一入口工具**：所有发版申请、历史查询、SCM 审批、正式发版、改版本、负责人及车型仓库配置，统一通过 `<BOT_ROOT>\tools\publish_manager.py` 执行（凭证存于受 `.gitignore` 保护的 `plugins/publish_manager/config.json`，严禁明文打印或用 `curl` 拼装 Token）：
  - 命令前缀：`<BOT_ROOT>\venv\Scripts\python.exe <BOT_ROOT>\tools\publish_manager.py`
  - **账号路由**：`request` / `history` 接口默认使用 `dev_user`；`manage`（SCM）接口默认使用 `scm_admin`；如需指定身份可追加 `--account <dev_user|scm_admin|scm_lead>`（其中 `scm_admin` 与 `scm_lead` 均具备 `request/history/manage` 全权限）。
- **发版申请前置校验（严禁凭记忆手拼参数）**：
  - 提交发版（`release`）前，必须先通过 `projects` → `branches` → `types` → `variants`（APK）→ `targets`（若车型绑定目标仓库）查询合法取值，或先运行 `release ... --dry-run` 确认全部参数及服务端预计版本号无误后再正式提交。
- **高危 / 不可逆操作二次确认护栏**：
  - **`publish`（SCM 正式发版）会向 Gerrit 推送真实注解 Tag 并触发下游 CI，无法撤回！** 除非用户在当前消息中已明确确认具体单号及“正式发版/推Tag”，否则严禁直接带 `--yes` 执行 `publish`；必须先展示单号、项目、分支、类型、车型、版本号并提示不可撤回，等待用户确认后再执行。
  - `reject`（SCM 驳回）、`cancel-mine`（撤回申请）、`update-owners`（整体替换项目负责人）、`unbind-variant`（解绑车型仓库）同样需确认后再加 `--yes` 执行。
- **飞书交互卡片快捷方式**：用户也可在飞书直接发送 `/pub`（或 `/publish`）、`/pub new`（交互式发版向导）、`/pub manage`（SCM 审批/发版面板）通过卡片按钮操作。

## 6. Gerrit 代码评审与合入管理规范
- **统一入口工具**：所有 Gerrit 仓库查询、Change 详情、Diff 拉取、Code Review 打分/评论及合入代码（Submit），统一通过 `<BOT_ROOT>\tools\gerrit_manager.py` 执行（凭证存于受 `.gitignore` 保护的 `plugins/gerrit_manager/config.json`，严禁明文打印或手工拼装 Basic Auth）：
  - 命令前缀：`<BOT_ROOT>\venv\Scripts\python.exe <BOT_ROOT>\tools\gerrit_manager.py`
  - 常用只读命令：`whoami`、`projects [-q 关键字]`、`changes [--mine|--incoming|-q 查询]`、`detail <单号或URL>`、`diff <单号或URL>`。
- **AI 辅助 Code Review 规范**：用户粘贴 Gerrit Change 链接或要求做 Code Review 时，先通过 `detail` 与 `diff` 获取完整上下文与改动，给出结构化评审结论（问题/风险/建议评分）；除非用户明确指示立刻向 Gerrit 提交评论或打分，否则**仅输出评审建议，不擅自写入 Gerrit**。
- **高危 / 写操作二次确认护栏**：
  - **`submit`（合入代码）不可撤回！** 必须先检查 `detail` 中的 `submittable` 与 Submit 权限，并向用户展示单号、仓库、分支、标题、当前打分，待用户明确确认后再带 `--yes` 执行。
  - `review`（正式打分/发布评论）与 `rebase` 同样需确认后再加 `--yes` 执行。
- **飞书交互卡片快捷方式**：用户也可在飞书直接发送 `/gerrit`、`/cr`、`/cr <单号或URL>`、`/gerrit projects [关键字]`、`/gerrit submit <单号或URL>` 通过卡片操作。
