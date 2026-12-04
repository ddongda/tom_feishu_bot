# Antigravity 飞书机器人（汤姆总）指令使用手册

> 本文档整理了当前飞书机器人已启用的全部**研发效率指令**、**插件命令**、**系统管理命令**及**群聊触发规范**，便于日常快速查阅。

---

## 一、群聊与私聊触发规范

- **私聊**：直接发送斜杠命令或自然语言即可。
- **群聊**：
  - **普通对话 / 提问**：必须 **`@机器人`** 才会响应（普通群闲聊、`@` 他人、`@所有人` 均直接忽略，0 Token 消耗）。
  - **斜杠命令**：以 `/` 开头的指令（如 `/pub`、`/cr`、`/bugflow`）可不 `@` 直接触发（也支持 `@机器人 /命令`）。
  - **`/bugflow` 完成强提醒**：在群聊中触发 `/bugflow` 或贴 Jira 链接分析完成后，机器人会自动 **`@` 回发起人** 提醒查看分析总结与确认事项。

---

## 二、研发高频核心指令

### 1. Jira Bug 统计看板（`/nobug`，0 Token 秒回）
并发查询个人（CAR-STD / CAR-PRO）与团队负责人组（CAR-PRO）全部问题及待验证/Challenge 状态核查：

| 命令 | 说明 |
| --- | --- |
| `/nobug` | 打开交互式统计总览卡（个人汇总 + 验证问题核查 + 团队负责人组按人分布 + 最新待处理 Top 5） |
| `/nobug group` | 查看团队负责人组 CAR-PRO 问题明细（支持按待处理 / 待验证 / Challenge / 全部筛选及翻页） |
| `/nobug me` | 查看个人 CAR-STD 与 CAR-PRO 未解决问题明细 |
| `/nobug verify` | 专项核查个人与团队负责人组是否有待验证（`Pre-release` / `Verified`）或 `challenge` 问题 |
| `/nobug <人名或域账号>` | 按指定人员查询其全部未解决/待验证/Challenge 明细（如 `/nobug member_a` 或 `/nobug 成员A`） |

---

### 2. Jira Bug 自动化分析与修复（`/bugflow`）
支持 **App-AiHmi**（全类型问题）、**App-Launcher** 与 **App-SystemUI**（重点针对 ANR / Crash；其他功能类问题仅做初步分析、不改代码）。

| 用法 | 说明 |
| --- | --- |
| `/bugflow <KEY>` | 分析指定工单（如 `/bugflow PROJPRO-12880`），自动拉取工单与飞书日志、双轨定位根因、输出分析报告 |
| `/bugflow <Jira链接>` 或直接贴 `https://jira.example.internal/browse/<KEY>` | 同上，粘贴工单链接即可激活 |
| `/bugflow`（无参数） | 按默认筛选器批量扫描待处理工单并逐单分析 |

> **附：Jira 看板与问题统计（自然语言直问）**
> 可直接对机器人说：
> - *“统计下 CAR-STD / CAR-PRO 我名下的问题数量”*
> - *“查一下我们组 CAR-PRO 问题明细”*
> - *“看下黑花卡 / CRASH / 实车易感知 / 音频异常 / SAB / 升级 / 3天未更新看板数据”*

---

### 2. Gerrit 代码评审与合入管理（`/gerrit`、`/cr`）
支持查仓库、看 Change 详情与 Diff、AI 辅助 Code Review、打分及合入代码（写操作与合入均有二次确认护栏，遇合并冲突不会静默 Rebase）。

| 命令 | 说明 |
| --- | --- |
| `/gerrit` 或 `/cr` | 打开 Gerrit 交互控制台（可切换 `待我评审` / `我的提交` / `仓库列表` / `帮助`） |
| `/cr <单号或链接>` | 直接打开指定 Change 详情卡（如 `/cr 10086`），支持展开 Diff、点选 `+1` / `+2` / `-1` 打分、在线 Rebase 及合入 |
| `/gerrit detail <单号或链接>` | 查看 Change 详情、合入条件（`Verified`/`Code-Review`）及改动文件列表 |
| `/gerrit diff <单号或链接>` | 直接预览 Change 的代码 Unified Diff |
| `/gerrit projects [关键字]` | 查询 Gerrit 仓库列表（如 `/gerrit projects Launcher`） |
| `/gerrit search <Gerrit查询语法>` | 按条件搜索 Change（如 `/gerrit search project:App-Launcher status:open`） |
| `/gerrit rebase <单号或链接>` | 弹出在线 Rebase 二次确认卡片 |
| `/gerrit submit <单号或链接>` | 校验合入条件与权限，并弹出红色合入二次确认卡片（不可撤回） |

> **自然语言 AI 辅助 Code Review**：直接发 Change 链接并说 *“帮我 Review 一下这个提交有没有风险”*，机器人会先拉取 Diff 给出评审意见，不会未经确认擅自打分或合入。

---

### 3. 自动化发版管理（`/pub`、`/publish`）
对接发版管理系统（`http://publish.example.internal`），支持多账号自动路由（申请/历史默认 `dev_user`，SCM 审批/发版支持 `scm_admin` 与 `scm_lead` 一键切换）。

| 命令 | 说明 |
| --- | --- |
| `/pub` 或 `/publish` | 打开交互式发版管理控制台（支持切换 `我的发版` / `SCM审批/发版` / `发起发版` / `我的项目`） |
| `/pub new` | 启动多步交互式发版申请向导（逐级点选：项目 → 分支 → 类型 → 车型 → 目标分支 → 预览版本号并提交） |
| `/pub mine` | 查看我提交的 / 负责项目的发版历史（支持撤回 `NEW` 状态申请） |
| `/pub manage [new\|confirmed\|all]` | 打开 SCM 审批与发版面板（顶部可一键切换 `scm_admin` / `scm_lead`） |
| `/pub projects` | 查看当前账号名下可发版项目列表 |
| `/pub confirm <单号>` | SCM 审批通过指定发版申请（`NEW` → `CONFIRMED`） |
| `/pub release <单号>` | 弹出正式发版红色二次确认卡片（推送真实 Gerrit Tag，不可撤回） |
| `/pub help` | 查看发版插件使用指南 |

---

## 三、效率工具插件指令

| 插件 | 命令 | 说明 |
| --- | --- | --- |
| **定时任务调度** | `/cron`、`/schedule` | 管理秒级倒计时、Cron 周期定时任务与自动巡检（支持自然语言如“每天早上9点提醒我查看板”） |
| **长期记忆** | `/memory` | 查看与管理个人长期偏好、全局 AI 记忆库 |
| **随手记/备忘录** | `/note`、`/notes` | 查看备忘录列表卡片；`/note add <内容>` 快速记录一条备忘 |
| **系统热更新** | `/update` | 检查并拉取最新机器人代码（管理员可用） |
| **硬件/扩展联动** | `/led`、`/light`、`/stat`、`/passport` | 树莓派 LED/蜂鸣器状态灯与 Passport 硬件桥接控制（已安装扩展插件） |

---

## 四、会话控制与系统管理指令

### 会话与任务控制
| 命令 | 说明 |
| --- | --- |
| `/help` | 查看机器人内置帮助菜单 |
| `/ping` | 快速检测机器人是否在线 |
| `/stop` | 立即中止当前正在执行的 AI 任务 |
| `/steer <补充指令>` | 在当前回合结束后自动续接补充指令（不中断当前步骤） |
| `/clear` | 清空当前会话上下文，开启全新对话 |
| `/context` | 查看当前会话上下文占用与剩余容量 |
| `/model`、`/card`、`/menu` | 打开模型切换与快捷功能菜单卡片 |
| `/mode` | 查看或切换 Agent 执行模式（`auto` / `accept-edits` / `plan` / `default`） |

### 项目、目录与插件/技能管理
| 命令 | 说明 |
| --- | --- |
| `/project` | 打开工作区项目浏览与切换卡片 |
| `/adddir`、`/add-dir` | 为当前会话挂载额外可访问目录 |
| `/plugin`、`/plugins` | 打开插件管理面板（查看已安装插件与商店） |
| `/pluginreload` | **热加载所有本地插件**（新增或修改 `plugins/` 后无需重启机器人） |
| `/skills`、`/skill` | 查看当前已加载的 Agent Skills 列表 |
| `/mcp` | 查看和管理已接入的 MCP 服务 |
| `/agyplugin` | 管理 Antigravity 生态插件 |

### 权限与系统状态（管理员）
| 命令 | 说明 |
| --- | --- |
| `/auth` | 未授权会话/群聊发起使用权限申请 |
| `/user` | 管理员查看/审批/管理已授权用户与群聊 |
| `/perm`、`/perms` | 查看或管理操作权限配置 |
| `/status` | 查看机器人运行状态、进程与会话概况 |
| `/quota` | 查看模型配额状态 |
| `/brain` | 查看机器人运行态大脑/记忆概况 |
| `/s1`、`/sys1`、`/system1` | 查看或配置 System One 快速意图路由网关 |
| `/transport` | 查看或切换底层通信传输协议（`acp` / `stream-json`） |
