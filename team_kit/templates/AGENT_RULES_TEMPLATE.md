## 车机座舱研发自动化工具集（Tom Dev Kit）

以下独立 Python CLI 工具位于 `{{KIT_DIR}}/tools/`，使用 `{{PYTHON_BIN}}` 执行（凭证存于 `{{KIT_DIR}}/config/`，严禁明文打印 Token）：

1. **自动化发版管理**：`"{{PYTHON_BIN}}" "{{KIT_DIR}}/tools/publish_manager.py"`
   - 提交发版前必须先查 `projects` → `branches` → `types` → `variants` → `targets` 或执行 `release ... --dry-run` 校验。
   - **高危护栏**：`publish`（SCM 正式发版，推真实 Tag 不可撤回）、`reject`、`cancel-mine`、`update-owners`、`unbind-variant` 必须向用户展示详情并获得明确确认后再带 `--yes` 执行。
2. **Gerrit 代码评审与合入**：`"{{PYTHON_BIN}}" "{{KIT_DIR}}/tools/gerrit_manager.py"`
   - 常用只读：`whoami`、`projects [-q 关键字]`、`changes [--incoming|--mine|-q 查询]`、`detail <单号或URL>`、`diff <单号或URL>`。
   - 做 AI Code Review 时先拉取 `detail` 与 `diff` 输出评审建议，未经确认不擅自打分或留言。
   - **高危护栏**：`submit`（合入不可撤回）、`review`、`rebase` 必须先确认后再带 `--yes` 执行；遇到 409 冲突禁止静默自动 Rebase。
3. **Jira 看板与问题统计**：`"{{PYTHON_BIN}}" "{{KIT_DIR}}/tools/jira_stats.py"`
   - 只读查询：`presets`、`dashboard [--board 黑花卡|crash|易感知|音频|sab|升级|3天未更新]`、`issues --preset <car-std|car-pro|car-pro-group>`。
4. **BugFlow 缺陷分析（`/bugflow`）**：
   - `App-AiHmi` 全类型支持深度分析与高置信度本地修复；`App-Launcher` / `App-SystemUI` 仅重点针对 ANR / Crash，功能类问题只做初步分析不改代码；ANR/Crash 缺少对应时段 `logcat` 一律判 `信息不足`；严禁自动 `git push`。
