---
name: gerrit-review
description: >-
  Gerrit 代码评审与合入管理技能：查询 Gerrit 仓库列表、待评审/我的 Change 列表、Change 详情与合入条件、
  拉取 Unified Diff 进行 AI 辅助 Code Review、提交 Code-Review 打分/评论、在线 Rebase 与合入代码（Submit）。
  当用户粘贴 Gerrit Change 链接或要求查看仓库、Code Review、打分、Rebase、合代码时激活。
---

# Gerrit 代码评审与合入规范

- **统一 CLI 入口**：`"{{PYTHON_BIN}}" "{{KIT_DIR}}/tools/gerrit_manager.py"`
- **凭证位置**：`{{KIT_DIR}}/config/gerrit_config.json`（严禁明文打印或手工拼装 Basic Auth）。

## 1. 只读查询命令

- 校验身份：`whoami`
- 查仓库：`projects [-q <关键字>] [-n 30]`
- 查待评审/我的提交：`changes [--incoming|--mine|-q "<Gerrit查询语法>"]`
- 查 Change 详情与合入条件：`detail <单号或完整URL>`
- 拉取代码 Diff：`diff <单号或完整URL> [--file <关键字>] [--max-lines 250]`

## 2. AI 辅助 Code Review 规范

- 用户贴 Gerrit 链接或要求做 Code Review 时，先执行 `detail` 与 `diff` 获取完整上下文与改动，给出结构化评审结论（问题、潜在风险、改进建议与推荐分数）。
- **除非用户明确指令立刻写入 Gerrit**，否则仅输出评审建议，不擅自调用 `review` 打分或留言。

## 3. 高危 / 写操作二次确认护栏

- **`submit <单号或URL> --yes`（合入代码）不可撤回！**
  必须先通过 `detail` 检查 `submittable` 状态与 Submit 权限，并向用户展示单号、仓库、分支、标题和当前打分，待用户明确确认后再加 `--yes` 执行。
- 若合入遇到合并顺序/路径冲突（409），**禁止静默自动 Rebase**，应先向用户说明冲突原因，确认后再执行 `rebase <单号或URL> --yes`。
- `review <单号或URL> --score <分值> --message "<评语>" --yes` 同样需确认后执行。
