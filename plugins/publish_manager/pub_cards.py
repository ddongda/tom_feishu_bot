"""Feishu interactive card builders for Publish Manager plugin."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

STATE_BADGE: Dict[str, str] = {
    "NEW": "🆕 待审批",
    "CONFIRMED": "✅ 待发版",
    "PUBLISHING": "🚀 发版中",
    "DONE": "🏁 已发版",
    "CANCELLED": "❌ 已取消",
}


def _short_project(project: str) -> str:
    if not project:
        return ""
    parts = project.split("/")
    return parts[-1] if len(parts) > 1 else project


def _short_time(ts: str) -> str:
    if not ts:
        return "-"
    return ts.replace("T", " ")[:19]


def _format_targets_inline(targets: Any) -> str:
    if not targets:
        return ""
    if isinstance(targets, list):
        names = []
        for t in targets:
            if isinstance(t, dict):
                names.append(str(t.get("branch") or ""))
            else:
                names.append(str(t))
        return ", ".join(n for n in names if n)
    return str(targets)


def _nav_tabs(active_tab: str) -> Dict[str, Any]:
    tabs = [
        ("mine", "📋 我的发版"),
        ("manage", "🛡️ SCM审批/发版"),
        ("wizard", "➕ 发起发版"),
        ("projects", "📦 我的项目"),
    ]
    actions = []
    for key, label in tabs:
        is_active = key == active_tab
        actions.append({
            "tag": "button",
            "text": {"tag": "plain_text", "content": f"{'▶ ' if is_active else ''}{label}"},
            "type": "primary" if is_active else "default",
            "value": {"action": "pub_tab", "tab": key},
        })
    return {"tag": "action", "layout": "flow", "actions": actions}


def _footer(note: str = "") -> Dict[str, Any]:
    ts = datetime.now().strftime("%H:%M:%S")
    txt = f"发版管理系统 · 更新于 {ts}"
    if note:
        txt = f"{note} · {txt}"
    return {
        "tag": "note",
        "elements": [{"tag": "plain_text", "content": txt}],
    }


def _wrap_card(title: str, template: str, elements: List[Dict[str, Any]]) -> Dict[str, Any]:
    return {
        "config": {"wide_screen_mode": True, "enable_forward": True},
        "header": {
            "title": {"tag": "plain_text", "content": title},
            "template": template,
        },
        "elements": elements,
    }


def build_mine_card(
    items: List[Dict[str, Any]],
    total: int,
    account: str,
    mode: str = "mine",
    state_filter: str = "",
    notice: str = "",
) -> Dict[str, Any]:
    elements: List[Dict[str, Any]] = [_nav_tabs("mine")]

    # Mode / state filter bar
    filter_actions = [
        {
            "tag": "button",
            "text": {"tag": "plain_text", "content": f"{'● ' if mode == 'mine' else ''}我提交的"},
            "type": "primary" if mode == "mine" else "default",
            "value": {"action": "pub_mine_filter", "mode": "mine", "state": state_filter},
        },
        {
            "tag": "button",
            "text": {"tag": "plain_text", "content": f"{'● ' if mode == 'project' else ''}负责项目全部"},
            "type": "primary" if mode == "project" else "default",
            "value": {"action": "pub_mine_filter", "mode": "project", "state": state_filter},
        },
        {
            "tag": "button",
            "text": {"tag": "plain_text", "content": "仅看进行中" if state_filter != "ACTIVE" else "● 仅看进行中"},
            "type": "primary" if state_filter == "ACTIVE" else "default",
            "value": {
                "action": "pub_mine_filter",
                "mode": mode,
                "state": "" if state_filter == "ACTIVE" else "ACTIVE",
            },
        },
        {
            "tag": "button",
            "text": {"tag": "plain_text", "content": "🔄 刷新"},
            "type": "default",
            "value": {"action": "pub_mine_filter", "mode": mode, "state": state_filter},
        },
    ]
    elements.append({"tag": "action", "layout": "flow", "actions": filter_actions})
    if notice:
        elements.append({"tag": "markdown", "content": f"💡 {notice}"})
    elements.append({"tag": "hr"})

    shown = items[:10]
    if not shown:
        elements.append({"tag": "markdown", "content": "暂无符合条件的发版记录。"})
    else:
        for it in shown:
            rid = it.get("id")
            st = str(it.get("requestState") or "")
            badge = STATE_BADGE.get(st, st)
            proj = _short_project(str(it.get("project") or ""))
            branch = it.get("branch") or ""
            ptype = it.get("publishTypeName") or ""
            car = it.get("carModel") or "库"
            ver = it.get("version") or "-"
            submit_time = _short_time(str(it.get("submitTime") or ""))
            reviewer = it.get("reviewer") or "-"
            publisher = it.get("publisher") or "-"
            targets = _format_targets_inline(it.get("targets"))
            comment = str(it.get("comment") or "").strip()

            md = (
                f"**#{rid}** {badge} · **{proj}** `{branch}`\n"
                f"类型：`{ptype}` | 车型：`{car}` | 版本：**v{ver}**\n"
                f"提交：{it.get('submitter', '-')} ({submit_time}) | 审批：{reviewer} | 发版：{publisher}"
            )
            if targets:
                md += f"\n目标分支：`{targets}`"
            if comment:
                md += f"\n备注：{comment}"
            elements.append({"tag": "markdown", "content": md})

            if st == "NEW" and it.get("canCancel", True):
                elements.append({
                    "tag": "action",
                    "layout": "flow",
                    "actions": [{
                        "tag": "button",
                        "text": {"tag": "plain_text", "content": f"↩️ 撤回 #{rid}"},
                        "type": "danger",
                        "value": {
                            "action": "pub_cancel_mine_ask",
                            "id": rid,
                            "summary": f"#{rid} {proj}@{branch} {ptype}/{car} v{ver}",
                        },
                    }],
                })
            elements.append({"tag": "hr"})

    elements.append(_footer(f"账号: {account} | 共 {total} 条（展示前 {len(shown)} 条）"))
    return _wrap_card("🚀 发版管理 · 我的发版记录", "blue", elements)


def build_manage_card(
    items: List[Dict[str, Any]],
    total: int,
    account: str,
    state_filter: str = "PENDING",
    notice: str = "",
    manage_accounts: Optional[List[str]] = None,
) -> Dict[str, Any]:
    elements: List[Dict[str, Any]] = [_nav_tabs("manage")]

    if manage_accounts and len(manage_accounts) > 1:
        acct_actions = [
            {
                "tag": "button",
                "text": {"tag": "plain_text", "content": f"{'👤 ' if a == account else ''}{a}"},
                "type": "primary" if a == account else "default",
                "value": {"action": "pub_manage_filter", "state": state_filter, "account": a},
            }
            for a in manage_accounts
        ]
        elements.append({"tag": "action", "layout": "flow", "actions": acct_actions})

    filter_defs = [
        ("PENDING", "⏳ 待处理(NEW/CONFIRMED)"),
        ("NEW", "🆕 待审批"),
        ("CONFIRMED", "✅ 待发版"),
        ("ALL", "📜 全部最近"),
    ]
    f_actions = []
    for key, label in filter_defs:
        active = state_filter == key
        f_actions.append({
            "tag": "button",
            "text": {"tag": "plain_text", "content": f"{'● ' if active else ''}{label}"},
            "type": "primary" if active else "default",
            "value": {"action": "pub_manage_filter", "state": key, "account": account},
        })
    elements.append({"tag": "action", "layout": "flow", "actions": f_actions})
    if notice:
        elements.append({"tag": "markdown", "content": f"💡 {notice}"})
    elements.append({"tag": "hr"})

    shown = items[:10]
    if not shown:
        elements.append({"tag": "markdown", "content": "🎉 当前筛选条件下暂无待处理发版申请。"})
    else:
        for it in shown:
            rid = it.get("id")
            st = str(it.get("requestState") or "")
            badge = STATE_BADGE.get(st, st)
            proj = _short_project(str(it.get("project") or ""))
            branch = it.get("branch") or ""
            ptype = it.get("publishTypeName") or ""
            car = it.get("carModel") or "库"
            ver = it.get("version") or "-"
            submit_time = _short_time(str(it.get("submitTime") or ""))
            targets = _format_targets_inline(it.get("targets"))
            comment = str(it.get("comment") or "").strip()

            summary = f"#{rid} {proj}@{branch} {ptype}/{car} v{ver}"
            md = (
                f"**#{rid}** {badge} · **{proj}** `{branch}`\n"
                f"类型：`{ptype}` | 车型：`{car}` | 版本：**v{ver}**\n"
                f"提交：{it.get('submitter', '-')} ({submit_time}) | 审批：{it.get('reviewer') or '-'} | 发版：{it.get('publisher') or '-'}"
            )
            if targets:
                md += f"\n目标分支：`{targets}`"
            if comment:
                md += f"\n备注：{comment}"
            elements.append({"tag": "markdown", "content": md})

            row_actions = []
            if st == "NEW":
                row_actions.append({
                    "tag": "button",
                    "text": {"tag": "plain_text", "content": f"✅ 审批通过 #{rid}"},
                    "type": "primary",
                    "value": {"action": "pub_confirm", "id": rid, "state": state_filter, "account": account},
                })
                row_actions.append({
                    "tag": "button",
                    "text": {"tag": "plain_text", "content": f"❌ 驳回 #{rid}"},
                    "type": "danger",
                    "value": {"action": "pub_reject_ask", "id": rid, "summary": summary, "state": state_filter, "account": account},
                })
            elif st == "CONFIRMED":
                row_actions.append({
                    "tag": "button",
                    "text": {"tag": "plain_text", "content": f"🚀 正式发版 #{rid}"},
                    "type": "primary",
                    "value": {"action": "pub_publish_ask", "id": rid, "summary": summary, "state": state_filter, "account": account},
                })
                row_actions.append({
                    "tag": "button",
                    "text": {"tag": "plain_text", "content": f"❌ 取消 #{rid}"},
                    "type": "danger",
                    "value": {"action": "pub_reject_ask", "id": rid, "summary": summary, "state": state_filter, "account": account},
                })
            if row_actions:
                elements.append({"tag": "action", "layout": "flow", "actions": row_actions})
            elements.append({"tag": "hr"})

    elements.append(_footer(f"SCM账号: {account} | 系统总计 {total} 条"))
    return _wrap_card("🛡️ 发版管理 · SCM 审批与发版中心", "indigo", elements)


def build_projects_card(projects: List[Dict[str, Any]], account: str, notice: str = "") -> Dict[str, Any]:
    elements: List[Dict[str, Any]] = [_nav_tabs("projects")]
    if notice:
        elements.append({"tag": "markdown", "content": f"💡 {notice}"})
    elements.append({"tag": "hr"})

    if not projects:
        elements.append({"tag": "markdown", "content": f"当前账号 `{account}` 名下暂无可发版项目。"})
    else:
        elements.append({
            "tag": "markdown",
            "content": f"当前账号 **`{account}`** 负责的可发版项目（共 **{len(projects)}** 个），点击项目即可发起发版申请：",
        })
        actions = []
        for p in projects:
            full_name = str(p.get("name") or p.get("id") or "")
            if not full_name:
                continue
            actions.append({
                "tag": "button",
                "text": {"tag": "plain_text", "content": f"📦 {_short_project(full_name)}"},
                "type": "primary",
                "value": {"action": "pub_wiz_project", "project": full_name},
            })
        if actions:
            elements.append({"tag": "action", "layout": "flow", "actions": actions})

    elements.append(_footer(f"申请账号: {account}"))
    return _wrap_card("📦 发版管理 · 我的可发版项目", "turquoise", elements)


def build_wizard_card(draft: Dict[str, Any], notice: str = "") -> Dict[str, Any]:
    """Build multi-step interactive release application wizard card."""
    step = draft.get("step", "project")
    elements: List[Dict[str, Any]] = [_nav_tabs("wizard")]
    if notice:
        elements.append({"tag": "markdown", "content": f"💡 {notice}"})
    elements.append({"tag": "hr"})

    # Current selection summary
    lines = []
    if draft.get("project"):
        lines.append(f"- **项目**：`{draft['project']}`")
    if draft.get("branch"):
        lines.append(f"- **分支**：`{draft['branch']}`")
    if draft.get("type"):
        kind = "APK" if draft.get("is_apk") else "库"
        lines.append(f"- **类型**：`{draft['type']}` ({kind})")
    if draft.get("variant"):
        lines.append(f"- **车型**：`{draft['variant']}`")
    if draft.get("target_repo"):
        sel_tb = draft.get("target_branches") or []
        lines.append(f"- **目标仓库**：`{draft['target_repo']}`")
        lines.append(f"- **目标分支**：`{', '.join(sel_tb) if sel_tb else '未选择'}`")
    if draft.get("predicted_version"):
        lines.append(f"- **预计版本号**：**v{draft['predicted_version']}**（由服务端自动分配）")
    if draft.get("notes"):
        lines.append(f"- **备注**：{draft['notes']}")

    if lines:
        elements.append({"tag": "markdown", "content": "**当前已选配置：**\n" + "\n".join(lines)})
        elements.append({"tag": "hr"})

    if step == "project":
        projects = draft.get("projects") or []
        elements.append({"tag": "markdown", "content": "**第 1 步：请选择要发版的项目**"})
        actions = [
            {
                "tag": "button",
                "text": {"tag": "plain_text", "content": f"📦 {_short_project(str(p.get('name') or p.get('id')))}"},
                "type": "primary",
                "value": {"action": "pub_wiz_project", "project": str(p.get("name") or p.get("id"))},
            }
            for p in projects[:20]
        ]
        if actions:
            elements.append({"tag": "action", "layout": "flow", "actions": actions})
        else:
            elements.append({"tag": "markdown", "content": "暂无可发版项目。"})

    elif step == "branch":
        branches = draft.get("branches") or []
        elements.append({"tag": "markdown", "content": f"**第 2 步：请选择分支**（共 {len(branches)} 个，展示前 20 个）"})
        actions = [
            {
                "tag": "button",
                "text": {"tag": "plain_text", "content": str(b.get("name") or b)},
                "type": "default",
                "value": {"action": "pub_wiz_branch", "branch": str(b.get("name") or b)},
            }
            for b in branches[:20]
        ]
        if actions:
            elements.append({"tag": "action", "layout": "flow", "actions": actions})

    elif step == "type":
        types = draft.get("types") or []
        elements.append({"tag": "markdown", "content": "**第 3 步：请选择发版类型（来自 publish.json）**"})
        actions = [
            {
                "tag": "button",
                "text": {"tag": "plain_text", "content": str(t)},
                "type": "primary",
                "value": {"action": "pub_wiz_type", "type": str(t)},
            }
            for t in types[:20]
        ]
        if actions:
            elements.append({"tag": "action", "layout": "flow", "actions": actions})
        else:
            elements.append({"tag": "markdown", "content": "⚠️ 该分支未配置 publish.json 发版类型，请更换分支。"})

    elif step == "variant":
        variants = draft.get("variants") or []
        elements.append({"tag": "markdown", "content": "**第 4 步：请选择 APK 车型**"})
        actions = [
            {
                "tag": "button",
                "text": {"tag": "plain_text", "content": str(v)},
                "type": "default",
                "value": {"action": "pub_wiz_variant", "variant": str(v)},
            }
            for v in variants[:24]
        ]
        if actions:
            elements.append({"tag": "action", "layout": "flow", "actions": actions})

    elif step == "targets":
        available = draft.get("available_targets") or []
        selected = set(draft.get("target_branches") or [])
        elements.append({
            "tag": "markdown",
            "content": "**第 5 步：请选择目标分支（可多选，点击切换选中状态，至少选 1 个）**",
        })
        # Show branch notes for clarity
        note_lines = [
            f"- `{b.get('name')}`：{b.get('note')}"
            for b in available
            if isinstance(b, dict) and b.get("note")
        ]
        if note_lines:
            elements.append({"tag": "markdown", "content": "**分支备注：**\n" + "\n".join(note_lines[:8])})

        t_actions = []
        for b in available[:20]:
            bname = str(b.get("name") if isinstance(b, dict) else b)
            is_sel = bname in selected
            t_actions.append({
                "tag": "button",
                "text": {"tag": "plain_text", "content": f"{'✅ ' if is_sel else '⬜ '}{bname}"},
                "type": "primary" if is_sel else "default",
                "value": {"action": "pub_wiz_toggle_target", "branch": bname},
            })
        if t_actions:
            elements.append({"tag": "action", "layout": "flow", "actions": t_actions})

        elements.append({
            "tag": "action",
            "layout": "flow",
            "actions": [
                {
                    "tag": "button",
                    "text": {"tag": "plain_text", "content": "下一步：预览并确认提交 ➡"},
                    "type": "primary",
                    "value": {"action": "pub_wiz_review"},
                },
                {
                    "tag": "button",
                    "text": {"tag": "plain_text", "content": "🔄 重新开始"},
                    "type": "default",
                    "value": {"action": "pub_wiz_reset"},
                },
            ],
        })

    elif step == "confirm":
        elements.append({
            "tag": "markdown",
            "content": "✅ **前置校验全部通过！** 确认无误后点击下方按钮提交发版申请（状态为 `NEW`，等待 SCM 审批）：",
        })
        elements.append({
            "tag": "action",
            "layout": "flow",
            "actions": [
                {
                    "tag": "button",
                    "text": {"tag": "plain_text", "content": "🚀 确认提交发版申请"},
                    "type": "primary",
                    "value": {"action": "pub_wiz_submit"},
                },
                {
                    "tag": "button",
                    "text": {"tag": "plain_text", "content": "🔄 重新选择"},
                    "type": "default",
                    "value": {"action": "pub_wiz_reset"},
                },
            ],
        })

    if step not in ("project", "targets", "confirm"):
        elements.append({
            "tag": "action",
            "layout": "flow",
            "actions": [{
                "tag": "button",
                "text": {"tag": "plain_text", "content": "🔄 重新开始"},
                "type": "default",
                "value": {"action": "pub_wiz_reset"},
            }],
        })

    elements.append(_footer(f"申请账号: {draft.get('account', 'dev_user')}"))
    return _wrap_card("➕ 发版管理 · 发起发版申请向导", "wathet", elements)


def build_danger_confirm_card(
    title: str,
    warning_md: str,
    confirm_label: str,
    confirm_value: Dict[str, Any],
    cancel_value: Dict[str, Any],
) -> Dict[str, Any]:
    """Two-step safety confirmation card for irreversible/destructive actions."""
    elements = [
        {"tag": "markdown", "content": warning_md},
        {"tag": "hr"},
        {
            "tag": "action",
            "layout": "flow",
            "actions": [
                {
                    "tag": "button",
                    "text": {"tag": "plain_text", "content": confirm_label},
                    "type": "danger",
                    "value": confirm_value,
                },
                {
                    "tag": "button",
                    "text": {"tag": "plain_text", "content": "取消并返回"},
                    "type": "default",
                    "value": cancel_value,
                },
            ],
        },
        _footer("高危操作二次确认"),
    ]
    return _wrap_card(title, "red", elements)


def build_help_card() -> Dict[str, Any]:
    md = (
        "### 🛠️ 斜杠命令速查\n"
        "- `/pub` 或 `/publish`：打开交互式发版管理控制台\n"
        "- `/pub new`：启动交互式发版申请向导（逐级点选项目→分支→类型→车型→目标分支）\n"
        "- `/pub mine`：查看我提交的发版历史\n"
        "- `/pub manage [new|confirmed|all]`：SCM 审批与发版面板\n"
        "- `/pub projects`：查看当前账号可发版项目\n"
        "- `/pub confirm <id>`：SCM 审批通过指定申请\n"
        "- `/pub release <id>`：弹出正式发版二次确认卡片（防误触推送 Tag）\n\n"
        "### 💬 自然语言同样支持\n"
        "直接对机器人说即可，例如：\n"
        "- *“查一下我名下能发哪些项目”*\n"
        "- *“帮我申请 App-AiHmi 的 platform-dev 分支发 CAR_PRO 车型的版，目标分支选 daily-build-dev，备注修复音频问题”*\n"
        "- *“看看现在有哪些待审批和待发版的单子”*\n"
        "- *“帮我把 #6990 审批通过 / 正式发版”*"
    )
    return _wrap_card(
        "🚀 自动化发版管理系统 · 使用指南",
        "blue",
        [_nav_tabs("mine"), {"tag": "hr"}, {"tag": "markdown", "content": md}, _footer()],
    )
