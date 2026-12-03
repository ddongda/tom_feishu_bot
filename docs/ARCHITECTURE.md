# Tom Feishu Bot 系统架构设计文档

本文档阐述 **Tom Feishu Bot（汤姆总）** 的整体分层架构、消息与卡片交互时序、研发工具解耦设计、`/bugflow` 5 阶段流水线、跨 Agent 分发机制及安全护栏体系。

---

## 1. 系统总体分层架构

系统采用**「飞书接入层 → 安全与决策路由层 → 插件/AI 执行层 → 独立纯标准库工具层」**四层解耦架构：

```mermaid
flowchart TD
    subgraph Client["飞书交互端"]
        DM["私聊会话 (p2p)"]
        Group["群聊会话 (group)"]
        CardBtn["交互卡片按钮回调"]
    end

    subgraph Ingress["接入与安全门控层 (handlers/events.py)"]
        WS["Lark OAPI WebSocket 长连接"]
        Dedup["消息去重 (内存 + SQLite)"]
        MentionGate["群聊 @ 门控\n自动识别 bot_open_id\n未 @ 非斜杠直接忽略 (0 Token)"]
        AuthGate["权限与限流门控\n(Admin / User / Guest / Banned)"]
    end

    subgraph Dispatch["指令分发与智能决策层"]
        Slash["系统内置命令\n(commands.py)"]
        PluginBus["动态热插拔插件总线\n(plugin_manager.py)"]
        S1["System One 混合决策网关\n(L1/L2/L3 + HMDM 本地引擎)"]
    end

    subgraph Runtime["执行与插件运行时"]
        Plugins["业务插件层\n/pub 发版 | /cr Gerrit | /cron | /memory | /note"]
        ACP["AI 执行底座\nACP 持久会话池 / stream-json 降级\n(acp_client.py / executor.py)"]
        Notify["完成回调\n/bugflow 群聊自动 @ 回发起人"]
    end

    subgraph Tools["独立纯标准库 CLI 工具层 (tools/ & team_kit/tools/)"]
        T1["publish_manager.py\n发版申请与 SCM 审批"]
        T2["gerrit_manager.py\n仓库/Diff/CR/Rebase/Submit"]
        T3["jira_stats.py\n多看板只读统计"]
        T4["jira_workflow.py\nBugFlow 取单/评价/流转/改派"]
        T5["feishu_extract.py\n大日志 ZIP HTTP Range 提取"]
    end

    subgraph External["企业内部研发平台"]
        PubAPI["发版管理系统 HTTP API"]
        Gerrit["Gerrit REST API"]
        Jira["Jira REST API"]
        Drive["飞书云盘 Drive API"]
    end

    DM --> WS
    Group --> WS
    CardBtn --> WS
    WS --> Dedup --> MentionGate --> AuthGate

    AuthGate --> Slash
    AuthGate --> PluginBus
    AuthGate --> S1

    PluginBus --> Plugins
    S1 --> ACP --> Notify

    Plugins --> T1
    Plugins --> T2
    ACP --> T1
    ACP --> T2
    ACP --> T3
    ACP --> T4
    ACP --> T5

    T1 --> PubAPI
    T2 --> Gerrit
    T3 --> Jira
    T4 --> Jira
    T5 --> Drive
```

---

## 2. 核心交互时序

### 2.1 群聊消息接入、`@` 门控与 `/bugflow` 完成 `@` 回发起人

```mermaid
sequenceDiagram
    participant U as 群成员
    participant FS as 飞书 WebSocket
    participant EV as handlers/events.py
    participant PL as handlers/pipeline.py
    participant AG as AI Agent + BugFlow CLI

    U->>FS: 发送群消息
    FS->>EV: P2ImMessageReceiveV1 (含 chat_type, mentions)

    alt 普通闲聊 / @他人 / @all（非 / 开头）
        EV-->>EV: GROUP_GATE 直接忽略 (0 Token 消耗)
    else @本机器人 或 /斜杠命令
        EV->>EV: 剥离 @_user_1 占位符，透传 chat_type & sender_open_id
        EV->>PL: 入队对应 chat_id 异步工作协程
        PL->>AG: 执行 /bugflow（取单→按需提日志→源码定位→报告）
        AG-->>PL: 流式更新交互卡片并输出最终分析总结
        alt 属于 /bugflow 或 Jira 链接任务（且为群聊）
            PL->>FS: send_reply_sdk("<at user_id=发起人></at> ✅ 已处理完成...")
            FS-->>U: 弹出飞书强 @ 红点提醒
        end
    end
```

### 2.2 飞书插件高危操作二次确认与 Gerrit 409 冲突引导

```mermaid
sequenceDiagram
    participant U as 研发 / SCM
    participant Card as 飞书交互卡片
    participant Plug as Plugin (publish / gerrit)
    participant CLI as Client (publish_manager / gerrit_manager)
    participant API as 内部系统 API

    U->>Card: 点击「🚀 正式发版」或「🔀 合入代码 Submit」
    Card->>Plug: on_card_action(pub_publish_ask / gerrit_submit_ask)
    Plug-->>Card: PATCH 为红色高危二次确认卡片（展示单号/版本/不可撤回警示）

    U->>Card: 点击「🔥 确认执行」
    Card->>Plug: on_card_action(pub_publish_do / gerrit_submit_do)
    Plug->>CLI: 异步线程池调用 (run_in_executor)
    CLI->>API: POST publish / submit

    alt 成功
        API-->>CLI: 200 OK (Tag / MERGED)
        Plug-->>Card: 刷新面板并提示成功结果
    else Gerrit 返回 409 Merge Conflict
        API-->>CLI: 409 Conflict
        Plug-->>Card: 绝不静默 Rebase！弹出冲突引导卡 + 「🔄 尝试在线 Rebase」按钮
    end
```

---

## 3. 关键架构设计原则

### 3.1 「工具层与机器人层彻底解耦」
- **核心思路**：所有与内部系统交互的业务逻辑（`publish_manager.py`、`gerrit_manager.py`、`jira_stats.py`、`jira_workflow.py`、`feishu_extract.py`）全部以 **Python 3 纯标准库独立 CLI** 实现，零第三方依赖、零 `agy` 耦合。
- **三重复用价值**：
  1. **飞书插件直调**：`plugins/publish_manager` 与 `plugins/gerrit_manager` 直接 import 客户端类渲染交互卡片；
  2. **飞书自然语言直调**：AI Agent 按 `.agents/rules/` 规范通过命令行调用同一套工具；
  3. **团队跨 Agent 复用**：打包为 `team_kit/`，通过 `install.py` 一键同步到 **Claude Code、Codex CLI、Trae CLI、WorkBuddy CLI**，团队成员无需部署飞书机器人即可在本地享受到同等自动化能力。

### 3.2 BugFlow 5 阶段自动化流水线

```mermaid
flowchart LR
    P1["Phase 1: 扫描取单\njira_workflow.py\nscan / accept / fetch"]
    P2["Phase 2: 大日志提取\nfeishu_extract.py\nHTTP Range 按需提取"]
    P3["Phase 3: 双轨定位\n日志切片 + 源码核对\nANR/Crash 缺 logcat 判信息不足"]
    P4["Phase 4: 高置信度修复\nAiHmi 全类型\nLauncher/SystemUI 仅 ANR/Crash\n本地编译单测 + commit (禁 push)"]
    P5["Phase 5: Jira 回写\nWiki Markup 评论\n外部模块改派 + 状态持久化"]

    P1 --> P2 --> P3 --> P4 --> P5
```

### 3.3 多层安全护栏体系
1. **凭证物理隔离**：所有 `.env`、`plugins/*/config.json`、`team_kit/config/*.json` 均受 `.gitignore` 保护，代码与日志只允许输出脱敏掩码（如 `pat_Ab****JaPQ`）。
2. **多账号权限路由**：发版系统默认将研发申请（`request`/`history`）与 SCM 管理（`manage`）账号隔离，CLI 客户端层与服务端双重校验 scope。
3. **不可逆操作双保险**：
   - CLI 层：发版推送 Tag（`publish`）、驳回（`reject`）、Gerrit 打分（`review`）、合入（`submit`）、`rebase` 强制校验 `--yes`；
   - 卡片层：全部采用两步红色警示确认卡片，杜绝误点；
   - BugFlow 层：严禁自动 `git push`、严禁自动流转 `Rejected`/`Verified`、Launcher/SystemUI 功能类问题严禁改代码。
4. **群聊成本控制**：默认拦截未 `@` 本机器人的群聊普通消息，避免无关群聊消耗大模型 Token。

---

## 4. 跨 Agent 套件架构（`team_kit/`）

```text
team_kit/
├── install.py                  # 跨平台幂等安装器（自动替换本机绝对路径，不覆盖已有规则）
├── tools/                      # 5 个纯标准库独立 CLI 工具
│   ├── publish_manager.py
│   ├── gerrit_manager.py
│   ├── jira_stats.py
│   ├── jira_workflow.py
│   └── feishu_extract.py
├── skills/                     # 5 个通用 Agent Skill (SKILL.md)
│   ├── publish-manage/
│   ├── gerrit-review/
│   ├── jira-stats/
│   ├── bugflow/
│   └── feishu-log-extract/
├── config/                     # 仅含 *.example.json 脱敏模板（本地 config/*.json 已 gitignore）
└── templates/                  # CLAUDE.md / AGENTS.md / .trae/rules 通用规则模板
```

`install.py` 通过 `<!-- TOM-DEV-KIT:START --> ... <!-- TOM-DEV-KIT:END -->` 标记块实现幂等写入，支持随时重复执行升级规则而不破坏用户个人配置。
