---
name: publish-manage
description: >-
  研发团队自动化发版管理技能：通过独立 Python CLI 完成可发版项目/分支/类型/车型/目标仓库查询、
  发版申请（含前置校验与 dry-run）、发版历史查询/撤回，以及 SCM 审批通过、驳回、正式发版与负责人/仓库管理。
  当用户提到“发版”、“申请发版”、“查发版记录”、“SCM审批”、“正式发版”时激活。
---

# 自动化发版管理规范

- **统一 CLI 入口**：`"{{PYTHON_BIN}}" "{{KIT_DIR}}/tools/publish_manager.py"`
- **凭证位置**：`{{KIT_DIR}}/config/publish_config.json`（严禁明文打印或通过 `curl` 拼装 Token）。

## 1. 标准发版申请流程（严禁凭记忆手拼参数）

提交 `release` 前，必须依次校验合法取值或先执行 `--dry-run`：
1. 查项目：`projects`
2. 查分支：`branches -p <project>`
3. 查类型：`types -p <project> -b <branch>`
4. 查车型（APK）：`variants -p <project> -b <branch> -t <type>`
5. 查目标仓库分支（若车型已绑定）：`targets -v <variant>`
6. 预览校验：`release -p <project> -b <branch> -t <type> [-v <variant>] [--target-branches b1,b2] [--notes "..."] --dry-run`
7. 确认无误后去掉 `--dry-run` 正式提交。

## 2. 历史查询与 SCM 管理

- 查自己/负责项目的发版记录：`history [--mode mine|project] [--state NEW|CONFIRMED|DONE]`
- SCM 查全量申请：`manage-list [--state NEW|CONFIRMED]`（多账号可加 `--account <name>`）
- SCM 审批通过：`confirm --id <id>`
- SCM 修改版本：`set-version --id <id> --version <x.y.z>`

## 3. 高危 / 不可逆操作二次确认护栏

- **`publish --id <id> --yes`（SCM 正式发版）会向 Gerrit 推送真实注解 Tag 并触发下游 CI，无法撤回！**
  除非用户在当前消息中明确确认了具体单号和“正式发版/推Tag”，否则必须先展示单号、项目、分支、类型、车型、版本号并提示不可撤回，等待用户确认后再带 `--yes` 执行。
- `reject`、`cancel-mine`、`update-owners`、`unbind-variant` 同样须用户确认后再带 `--yes` 执行。
