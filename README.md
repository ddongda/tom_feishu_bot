# 🚀 Tom Feishu Bot（汤姆总）

<div align="center">

![Python](https://img.shields.io/badge/Python-3.10+-brightgreen?style=flat-square)
![Feishu](https://img.shields.io/badge/Feishu-WebSocket%20Lark%20OAPI-orange?style=flat-square)
![Engine](https://img.shields.io/badge/Engine-Antigravity%20(agy)%20%7C%20Cross--Agent-purple?style=flat-square)
![Plugins](https://img.shields.io/badge/Plugins-Publish%20%7C%20Gerrit%20%7C%20BugFlow%20%7C%20Cron-blue?style=flat-square)
![Platform](https://img.shields.io/badge/Platform-Windows%20%7C%20Linux%20%7C%20Docker-blueviolet?style=flat-square)

**面向研发团队的全链路自动化飞书机器人 & 跨 Agent 效率套件**

</div>

`Tom Feishu Bot` 基于开源底座 [antigravity-feishu-bot](https://github.com/Level6me/antigravity-feishu-bot) 深度定制，通过飞书原生 WebSocket 长连接（无需公网 IP / Webhook）连接本地 AI Agent，深度集成 **自动化发版管理、Gerrit 代码评审与合入、Jira 看板统计与 `/bugflow` 5 阶段缺陷自动化、群聊 `@` 省 Token 门控**，并附带面向团队的 **跨 Agent 工具包（`team_kit/`）**，支持一键同步到 **Claude Code、Codex CLI、Trae CLI、WorkBuddy CLI**。

> 📐 **系统架构与交互时序详解**：请参阅 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
> ⌨️ **完整飞书指令手册**：请参阅 [docs/BOT_COMMANDS_GUIDE.md](docs/BOT_COMMANDS_GUIDE.md)

---

## ✨ 核心亮点

### 1. 🚀 自动化发版管理（`/pub`、`/publish`）
- **交互式发版向导（`/pub new`）**：在飞书卡片内逐级点选 `项目 → 分支 → 发版类型 → 车型 → 目标仓库分支 → 自动计算版本号`，全程前置校验，杜绝手拼参数错误。
- **多账号角色路由**：研发申请/历史查询与 SCM 审批/发版账号自动隔离，SCM 面板顶部支持多管理账号一键切换。
- **高危操作二次确认护栏**：`publish`（向 Gerrit 推送真实注解 Tag 触发下游 CI，不可撤回）、驳回、撤回、替换负责人等操作，无论卡片还是 CLI（`--yes`）均强制二次确认。
- **双入口支持**：既可通过 `/pub` 卡片按钮操作，也可直接在飞书用自然语言发起申请、查历史或审批。

### 2. 🔍 Gerrit 代码评审与合入管理（`/gerrit`、`/cr`）
- **一站式代码评审**：支持查询仓库列表、浏览待我评审 / 我的提交、查看 Change 详情与合入条件（`Verified` / `Code-Review`）、卡片内联预览 Unified Diff。
- **AI 辅助 Code Review**：在飞书直接贴 Gerrit Change 链接即可让 AI 拉取 Diff 给出结构化评审建议与风险点；未经明确确认**绝不擅自打分或写入评论**。
- **合入防冲突与在线 Rebase**：`Submit` 合入强制校验权限与合入条件并弹出红色二次确认卡片；若遇多个 Commit 顺序错误触发 `409` 合并冲突，**绝不静默自动 Rebase**，而是弹出冲突引导卡片提供「🔄 尝试在线 Rebase」入口（存在行级冲突时明确提示本地手动解冲突）。

### 3. 🐛 Jira 看板统计与 `/bugflow` 缺陷分析
- **多看板只读秒查**：通过纯标准库 CLI `tools/jira_stats.py` 快速汇总个人/组内待处理单与专项看板数据。
- **多仓库分层处理规范**：支持主业务仓库全类型分析与修复，以及系统组件仓库重点针对 **ANR / Crash** 深度定位（功能类问题仅初步分析、不改代码；ANR/Crash 缺对应时段 `logcat` 一律判信息不足；严禁自动 `git push`）。
- **群聊完成强 `@` 提醒**：在群聊中触发 `/bugflow` 或贴 Jira 链接处理完成后，机器人会自动回复原消息并 **`@` 回发起人**，避免漏看分析总结或确认事项（普通问答与私聊不触发，保持界面清爽）。

### 4. 🛡️ 群聊 `@` 省 Token 门控
- 默认开启 `GROUP_REQUIRE_MENTION=true`：启动时自动调用飞书 `/open-apis/bot/v3/info` 获取并缓存机器人自身 `open_id`。
- 群聊中未 `@` 本机器人的日常闲聊、`@` 其他群成员、`@所有人` 均在事件入口直接丢弃，**不进 AI 流水线、0 Token 消耗**。
- 支持斜杠命令直通（`GROUP_ALLOW_SLASH_WITHOUT_MENTION=true`），并自动清理消息中的 `@_user_1` 占位符。

### 5. 📦 跨 Agent 团队分发套件（`team_kit/`）
- 将发版管理、Gerrit 评审合入、Jira 统计、`/bugflow` 沉淀为**零第三方依赖的独立 Python CLI + 通用 Skills**。
- 内置一键同步脚本 `team_kit/install.py`，团队其他成员无论使用 **Claude Code、Codex CLI、Trae CLI、WorkBuddy CLI** 还是 **Antigravity (`agy`)**，一条命令即可幂等同步 Skills 与规则（不覆盖已有 `CLAUDE.md` / `AGENTS.md`）。详见 [team_kit/README.md](team_kit/README.md)。

### 6. 🧠 底座能力（继承自 Antigravity Feishu Bot）
- **System One 混合决策网关（L1/L2/L3）+ HMDM 本地路由**：高频意图秒回、高危操作交互审批、输出凭证自动脱敏。
- **动态热插拔插件总线（`/pluginreload`）**：内置 `/cron` 定时调度、`/memory` 长期记忆、`/note` 备忘录、`/update` 在线热更新等插件。
- **多模态与语音交互**：支持图片、文档、音视频解析、产物自动回传与 Edge-TTS 语音回复。

---

## ⌨️ 常用飞书指令速查

> 完整指令手册请查阅 [docs/BOT_COMMANDS_GUIDE.md](docs/BOT_COMMANDS_GUIDE.md)。

| 分类 | 指令 | 说明 |
| --- | --- | --- |
| **发版管理** | `/pub` · `/publish` | 打开交互式发版控制台（我的发版 / SCM审批 / 发起发版 / 我的项目） |
| | `/pub new` | 启动多步交互式发版申请向导 |
| | `/pub manage [new\|confirmed\|all]` | 打开 SCM 审批与正式发版面板（支持多管理账号切换） |
| | `/pub confirm <单号>` · `/pub release <单号>` | 审批通过 / 弹出正式发版二次确认卡片 |
| **Gerrit 评审** | `/gerrit` · `/cr` | 打开 Gerrit 控制台（待我评审 / 我的提交 / 仓库列表） |
| | `/cr <单号或URL>` | 直接打开 Change 详情卡（Diff 预览 / 打分 / Rebase / Submit） |
| | `/gerrit projects [关键字]` | 按关键字搜索 Gerrit 仓库 |
| | `/gerrit rebase <单号>` · `/gerrit submit <单号>` | 弹出在线 Rebase / 合入代码二次确认卡片 |
| **BugFlow** | `/bugflow <KEY或Jira链接>` | 启动 Jira 工单日志与源码双轨分析（群聊完成后自动 `@` 发起人） |
| **效率与控制** | `/cron` · `/memory` · `/note` | 定时任务调度 / 长期记忆 / 随手记备忘录 |
| | `/model` · `/mode` · `/project` · `/clear` · `/stop` | 切换模型 / 执行模式 / 工作区 / 清空上下文 / 紧急中止任务 |
| | `/pluginreload` · `/skills` · `/auth` · `/user` | 热加载插件 / 查看技能 / 权限申请与管理员审批 |

---

## 🚀 快速部署

### 1. 克隆项目并安装依赖

```bash
git clone git@github.com:ddongda/tom_feishu_bot.git
cd tom_feishu_bot
python -m venv venv

# Windows (PowerShell)
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt

# Linux / macOS
source venv/bin/activate
pip install -r requirements.txt
```

### 2. 配置环境变量与插件凭证

```bash
# 1. 复制主配置文件并填入飞书应用凭证 (FEISHU_APP_ID / FEISHU_APP_SECRET)
cp .env.example .env

# 2. 按需启用发版管理插件（填入个人发版 PAT）
cp plugins/publish_manager/config.example.json plugins/publish_manager/config.json

# 3. 按需启用 Gerrit 插件（填入个人 Gerrit HTTP Password）
cp plugins/gerrit_manager/config.example.json plugins/gerrit_manager/config.json
```

> 所有 `.env` 与 `plugins/*/config.json` 均已被 `.gitignore` 忽略，切勿提交个人 Token。

关键群聊配置项（`.env`）：
```ini
# 群聊必须 @ 机器人才响应（默认 true，普通闲聊 0 Token 消耗）
GROUP_REQUIRE_MENTION=true
# 群聊中不 @ 机器人时是否仍允许 / 开头斜杠命令（默认 true）
GROUP_ALLOW_SLASH_WITHOUT_MENTION=true
# 群聊中 /bugflow 处理完成后自动 @ 回发起人（默认 true）
GROUP_MENTION_SENDER_ON_DONE=true
```

### 3. 启动运行

```powershell
# Windows 前台启动
.\start_bot.ps1
```

```bash
# Linux / macOS 启动
python main.py
```

#### Windows 推荐：任务计划程序开机无黑窗自启动
在 PowerShell 中执行以下脚本，即可注册开机登录后延迟 15 秒静默后台启动（使用 `pythonw.exe` 无黑窗，异常退出自动重启）：

```powershell
$botDir = (Get-Location).Path
$pythonw = Join-Path $botDir "venv\Scripts\pythonw.exe"

$action = New-ScheduledTaskAction -Execute $pythonw -Argument "main.py" -WorkingDirectory $botDir
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$trigger.Delay = "PT15S"
$settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit ([TimeSpan]::Zero) `
    -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) `
    -MultipleInstances IgnoreNew

Register-ScheduledTask -TaskName "TomFeishuBot" -Action $action -Trigger $trigger -Settings $settings -Force
```

---

## 📦 跨 Agent 团队复用（无需部署飞书机器人）

如果团队成员只需要在本地 **Claude Code、Codex CLI、Trae CLI、WorkBuddy CLI** 中直接使用发版、Gerrit、Jira 统计和 `/bugflow` 能力，可直接进入 `team_kit/` 一键同步：

```bash
cd team_kit
python install.py --targets claude,codex,trae,workbuddy --init-config
```

随后在 `team_kit/config/` 下填入自己的个人 Token 即可，详细说明见 [team_kit/README.md](team_kit/README.md)。

---

## 📂 目录结构

```text
tom_feishu_bot/
├── main.py                      # 飞书 WebSocket 机器人主入口
├── config.py                    # 全局配置与群聊门控开关
├── acp_client.py / executor.py  # Antigravity ACP / stream-json 执行底座
├── commands.py                  # 系统内置斜杠命令分发
├── handlers/                    # 事件入口（群聊 @ 门控）、消息队列与执行流水线
├── cards/                       # 飞书 Schema 1.0/2.0 交互卡片构建器
├── tools/                       # 纯标准库独立 CLI（publish / gerrit / jira_stats）
├── plugins/
│   ├── nobug_stats/             # Jira Bug 0-Token 统计看板插件（/nobug）
│   ├── publish_manager/         # 自动化发版飞书插件（/pub, /publish）
│   ├── gerrit_manager/          # Gerrit 评审合入飞书插件（/gerrit, /cr）
│   ├── cron_scheduler/          # 定时任务调度插件（/cron, /schedule）
│   ├── ai_memory/               # 长期记忆插件（/memory）
│   ├── notes_manager/           # 随手记插件（/note, /notes）
│   └── system_updater/          # 在线热更新插件（/update）
├── team_kit/                    # 跨 Claude Code / Codex / Trae / WorkBuddy 团队套件（含完整 BugFlow 工具链）
├── docs/
│   ├── ARCHITECTURE.md          # 系统总体架构、交互时序与安全设计文档
│   └── BOT_COMMANDS_GUIDE.md    # 完整指令使用手册
└── tests/                       # 单元测试套件
```

---

## 🧪 运行测试

```bash
python -m unittest tests/test_publish_manager.py tests/test_gerrit_manager.py tests/test_group_mention_gate.py -v
```

---

## 📄 致谢

本项目飞书长连接、卡片流式渲染、System One 决策网关与插件总线底座基于开源项目 [antigravity-feishu-bot](https://github.com/Level6me/antigravity-feishu-bot) 构建，在此致谢。
