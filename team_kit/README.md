# 车机座舱研发自动化工具集（Tom Dev Kit）

> 一套**零第三方依赖（纯 Python 3 标准库）、零明文密钥、跨 AI Agent 通用**的研发效率工具包。
> 支持一键同步到 **Claude Code、Codex CLI、Trae CLI、WorkBuddy CLI、Antigravity (`agy`)**。

---

## 包含能力

| 模块 | 工具 | 能力说明 |
| --- | --- | --- |
| **自动化发版** | `tools/publish_manager.py` | 查项目/分支/类型/车型/目标仓库、发版申请（自动前置校验与 `--dry-run`）、发版历史/撤回、SCM 审批/改版本/正式发版（`--yes` 二次确认护栏） |
| **Gerrit 评审合入** | `tools/gerrit_manager.py` | 查仓库、待评审/我的 Change、详情与合入条件、Unified Diff 拉取（AI 辅助 Code Review）、打分评论、Rebase 与 Submit（`--yes` 护栏） |
| **Jira 看板统计** | `tools/jira_stats.py` | 秒查个人与组内问题数及专项看板数据 |
| **BugFlow 完整工作流** | `tools/jira_workflow.py` + `skills/bugflow/SKILL.md` | Jira 扫单 `scan`、取单与附件下载 `fetch`、Wiki Markup 评价 `comment`、状态流转 `transition`、模块改派 `assign`、状态持久化 `record-state` |
| **飞书大日志按需提取** | `tools/feishu_extract.py` + `skills/feishu-log-extract/SKILL.md` | 通过 HTTP Range 按需提取超大飞书云盘 ZIP 包中的 ANR / DropBox / 指定时段 logcat，免整包下载超时 |

---

## 3 分钟快速配置

### 第 1 步：拷贝本目录到本机任意固定位置
例如放到 `D:\org_tools\team_kit`（或 `~/org_tools/team_kit`）。

### 第 2 步：一键同步 Skills 与规则到你的 AI Agent

```bash
# 先预览将写入的路径（不修改任何文件）
python install.py --targets claude,codex,trae,workbuddy --init-config --dry-run

# 正式安装（可按自己使用的 Agent 只选其中几个，如 --targets claude,codex）
python install.py --targets claude,codex,trae,workbuddy --init-config
```

> 如果想同时写入某个业务代码仓库（生成/更新项目级 `CLAUDE.md` / `AGENTS.md` / `.trae/rules/`），追加 `--project-dir <项目路径>`：
> ```bash
> python install.py --targets claude,codex,trae --project-dir D:/workspace/App-AiHmi
> ```
> 脚本采用幂等标记区块（`<!-- TOM-DEV-KIT:START -->`），**不会覆盖你原有的规则内容**。

### 第 3 步：填入个人 Token（仅存于本机，已被 `.gitignore` 忽略）

编辑 `config/` 下刚生成的 3 个文件（按需填写，用哪个填哪个）：

1. **`config/publish_config.json`**（发版系统）：在 `http://publish.example.internal/token` 创建个人 PAT 填入 `token`，并把 `your_username` 改成你的域账号（如 `zhangsan`）。
2. **`config/gerrit_config.json`**（Gerrit）：在 `https://gerrit.example.internal/settings/#HTTPCredentials` 生成 HTTP Password 填入 `token`，`username` 填域账号。
3. **`config/jira_config.json`**（Jira）：在 `https://jira.example.internal` 个人设置创建 Personal Access Token 填入 `pat`（若已配置 `~/.workbuddy/config/jira/jira_config.json` 可不重复配）。

### 第 4 步：验证连通性

```bash
python tools/publish_manager.py projects
python tools/gerrit_manager.py whoami
python tools/jira_stats.py presets
```

---

## 在各 Agent 中的使用示例

配置完成后，直接在 **Claude Code / Codex CLI / Trae CLI / WorkBuddy CLI** 中用自然语言对话即可：

- **发版**：*“帮我查下我名下可发版项目”* / *“帮我申请 App-AiHmi 的 platform-dev 分支发 CAR_PRO 车型的版，先 dry-run 预览”*
- **Gerrit**：*“帮我 Review 一下 https://gerrit.example.internal/c/.../+/10086 的代码改动”* / *“给 10086 打 +2”* / *“确认合入 10086”*
- **Jira 统计**：*“统计下 CAR-PRO 黑花卡看板和我们组的问题数量”*
- **BugFlow**：*“/bugflow PROJPRO-12880”*

---

## 安全提醒

- `config/*.json` 已被 `.gitignore` 忽略，**严禁将包含个人 Token 的配置文件发给他人或提交到 Git**。
- 分发给同事时，只需打包整个 `team_kit/` 目录（确保不含本机 `config/*.json`，只保留 `config/*.example.json`）。
