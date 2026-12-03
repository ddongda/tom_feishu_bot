"""Feishu interactive card builders for Gerrit Manager plugin."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple


def _short_proj(project: str) -> str:
    if not project:
        return ""
    parts = project.split("/")
    return parts[-1] if len(parts) > 1 else project


def _nav_tabs(active_tab: str) -> Dict[str, Any]:
    tabs = [
        ("incoming", "📥 待我评审"),
        ("mine", "👤 我的提交"),
        ("projects", "📦 仓库列表"),
        ("help", "📖 使用帮助"),
    ]
    actions = []
    for key, label in tabs:
        active = key == active_tab
        actions.append({
            "tag": "button",
            "text": {"tag": "plain_text", "content": f"{'▶ ' if active else ''}{label}"},
            "type": "primary" if active else "default",
            "value": {"action": "gerrit_tab", "tab": key},
        })
    return {"tag": "action", "layout": "flow", "actions": actions}


def _footer(note: str = "") -> Dict[str, Any]:
    ts = datetime.now().strftime("%H:%M:%S")
    txt = f"Gerrit 管理系统 · 更新于 {ts}"
    if note:
        txt = f"{note} · {txt}"
    return {"tag": "note", "elements": [{"tag": "plain_text", "content": txt}]}


def _wrap_card(title: str, template: str, elements: List[Dict[str, Any]]) -> Dict[str, Any]:
    return {
        "config": {"wide_screen_mode": True, "enable_forward": True},
        "header": {"title": {"tag": "plain_text", "content": title}, "template": template},
        "elements": elements,
    }


def _format_labels_inline(labels: Dict[str, Any]) -> str:
    parts = []
    for name in ("Code-Review", "Verified", "Sonar-Verified"):
        info = labels.get(name)
        if not isinstance(info, dict):
            continue
        if info.get("rejected"):
            parts.append(f"{name}: ❌驳回")
        elif info.get("approved"):
            parts.append(f"{name}: ✅通过")
        elif info.get("recommended"):
            parts.append(f"{name}: 👍+1")
        elif info.get("disliked"):
            parts.append(f"{name}: 👎-1")
        else:
            parts.append(f"{name}: ⏳待评")
    return " | ".join(parts)


def build_changes_list_card(
    changes: List[Dict[str, Any]],
    tab: str,
    title: str,
    account: str,
    base_url: str,
    notice: str = "",
) -> Dict[str, Any]:
    elements: List[Dict[str, Any]] = [_nav_tabs(tab)]
    elements.append({
        "tag": "action",
        "layout": "flow",
        "actions": [{
            "tag": "button",
            "text": {"tag": "plain_text", "content": "🔄 刷新列表"},
            "type": "default",
            "value": {"action": "gerrit_tab", "tab": tab},
        }],
    })
    if notice:
        elements.append({"tag": "markdown", "content": f"💡 {notice}"})
    elements.append({"tag": "hr"})

    shown = changes[:10]
    if not shown:
        elements.append({"tag": "markdown", "content": "🎉 当前列表暂无待处理 Change。"})
    else:
        for ch in shown:
            num = ch.get("_number")
            proj = str(ch.get("project") or "")
            branch = ch.get("branch") or ""
            subj = ch.get("subject") or ""
            owner = (ch.get("owner") or {}).get("name") or "-"
            ins = ch.get("insertions", 0)
            dels = ch.get("deletions", 0)
            sub_badge = "✅可合入" if ch.get("submittable") else "⏳待评审"
            lbl = _format_labels_inline(ch.get("labels") or {})
            url = f"{base_url}/c/{proj}/+/{num}"

            md = (
                f"**[#{num}]({url})** {sub_badge} · **{_short_proj(proj)}** `{branch}`\n"
                f"{subj}\n"
                f"作者：{owner} | 改动：`+{ins}/-{dels}` | {lbl}"
            )
            elements.append({"tag": "markdown", "content": md})
            elements.append({
                "tag": "action",
                "layout": "flow",
                "actions": [
                    {
                        "tag": "button",
                        "text": {"tag": "plain_text", "content": f"🔍 详情与评审 #{num}"},
                        "type": "primary",
                        "value": {"action": "gerrit_detail", "change": str(num)},
                    },
                    {
                        "tag": "button",
                        "text": {"tag": "plain_text", "content": f"📄 查看 Diff"},
                        "type": "default",
                        "value": {"action": "gerrit_diff", "change": str(num)},
                    },
                ],
            })
            elements.append({"tag": "hr"})

    elements.append(_footer(f"账号: {account} | 展示 {len(shown)}/{len(changes)} 条"))
    return _wrap_card(title, "blue", elements)


def build_projects_card(
    projects: List[Dict[str, Any]],
    query: str,
    account: str,
    notice: str = "",
) -> Dict[str, Any]:
    elements: List[Dict[str, Any]] = [_nav_tabs("projects")]
    if notice:
        elements.append({"tag": "markdown", "content": f"💡 {notice}"})
    elements.append({"tag": "hr"})

    if not projects:
        elements.append({"tag": "markdown", "content": f"未找到匹配 `{query}` 的仓库。"})
    else:
        header_txt = f"匹配 `{query}` 的仓库" if query else "Gerrit 仓库列表"
        lines = [f"**{header_txt}**（展示前 {min(len(projects), 25)} 个，可用 `/gerrit projects <关键字>` 筛选）："]
        for p in projects[:25]:
            desc = f" — {p['description']}" if p.get("description") else ""
            lines.append(f"- `{p['name']}`{desc}")
        elements.append({"tag": "markdown", "content": "\n".join(lines)})

    elements.append(_footer(f"账号: {account} | 共 {len(projects)} 个"))
    return _wrap_card("📦 Gerrit · 仓库列表", "turquoise", elements)


def build_change_detail_card(
    detail: Dict[str, Any],
    submit_status: Tuple[bool, str],
    account: str,
    base_url: str,
    diff_preview: str = "",
    notice: str = "",
) -> Dict[str, Any]:
    num = detail.get("_number")
    proj = str(detail.get("project") or "")
    branch = detail.get("branch") or ""
    status = detail.get("status") or ""
    subj = detail.get("subject") or ""
    owner = (detail.get("owner") or {}).get("name") or "-"
    ins = detail.get("insertions", 0)
    dels = detail.get("deletions", 0)
    url = f"{base_url}/c/{proj}/+/{num}"

    can_submit, submit_reason = submit_status
    elements: List[Dict[str, Any]] = [_nav_tabs("incoming")]
    if notice:
        elements.append({"tag": "markdown", "content": f"💡 {notice}"})
    elements.append({"tag": "hr"})

    lbl_str = _format_labels_inline(detail.get("labels") or {})
    perm = detail.get("permitted_labels") or {}
    cr_scores = perm.get("Code-Review") or []

    srs = [
        f"{sr.get('name')}: {'✅' if sr.get('status') == 'SATISFIED' else '❌'}"
        for sr in (detail.get("submit_requirements") or [])
        if sr.get("status") != "NOT_APPLICABLE"
    ]
    sr_line = " | ".join(srs) if srs else ("✅ 可合入" if detail.get("submittable") else "⏳ 未满足合入条件")

    cur_rev_id = detail.get("current_revision") or ""
    cur_rev = (detail.get("revisions") or {}).get(cur_rev_id, {})
    files = cur_rev.get("files") or {}
    file_names = [f for f in files.keys() if f != "/COMMIT_MSG"]
    file_lines = [
        f"- `{fn}` (`+{files[fn].get('lines_inserted', 0)}/-{files[fn].get('lines_deleted', 0)}`)"
        for fn in file_names[:10]
    ]
    if len(file_names) > 10:
        file_lines.append(f"- ... 共 {len(file_names)} 个文件")

    md = (
        f"**[Change #{num}]({url})** · 状态：`{status}`\n"
        f"**标题**：{subj}\n"
        f"**仓库**：`{proj}` · **分支**：`{branch}`\n"
        f"**作者**：{owner} · **改动**：`+{ins}/-{dels}`\n"
        f"**评审状态**：{lbl_str}\n"
        f"**合入条件**：{sr_line}\n"
        f"**Submit 校验**：{'✅ ' if can_submit else '⚠️ '}{submit_reason}\n"
        f"**改动文件 ({len(file_names)})**：\n" + ("\n".join(file_lines) if file_lines else "- （无文件）")
    )
    elements.append({"tag": "markdown", "content": md})

    if diff_preview:
        trimmed = diff_preview[:2400]
        if len(diff_preview) > 2400:
            trimmed += "\n... (Diff 较长已截断，可发消息让 AI 做完整 Code Review)"
        elements.append({"tag": "hr"})
        elements.append({"tag": "markdown", "content": f"**📄 核心 Diff 预览：**\n```diff\n{trimmed}\n```"})

    elements.append({"tag": "hr"})

    summary = f"#{num} {_short_proj(proj)}@{branch} — {subj}"
    action_buttons: List[Dict[str, Any]] = [
        {
            "tag": "button",
            "text": {"tag": "plain_text", "content": "📄 查看/刷新 Diff"},
            "type": "default",
            "value": {"action": "gerrit_diff", "change": str(num)},
        },
        {
            "tag": "button",
            "text": {"tag": "plain_text", "content": "🔄 刷新状态"},
            "type": "default",
            "value": {"action": "gerrit_detail", "change": str(num)},
        },
    ]

    if status == "NEW":
        if "+1" in cr_scores:
            action_buttons.append({
                "tag": "button",
                "text": {"tag": "plain_text", "content": "👍 CR +1"},
                "type": "default",
                "value": {"action": "gerrit_review_ask", "change": str(num), "score": 1, "summary": summary},
            })
        if "+2" in cr_scores:
            action_buttons.append({
                "tag": "button",
                "text": {"tag": "plain_text", "content": "✅ CR +2"},
                "type": "primary",
                "value": {"action": "gerrit_review_ask", "change": str(num), "score": 2, "summary": summary},
            })
        if "-1" in cr_scores:
            action_buttons.append({
                "tag": "button",
                "text": {"tag": "plain_text", "content": "👎 CR -1"},
                "type": "danger",
                "value": {"action": "gerrit_review_ask", "change": str(num), "score": -1, "summary": summary},
            })
        rebase_act = (cur_rev.get("actions") or {}).get("rebase") or {}
        can_rebase = bool(rebase_act.get("enabled") or rebase_act.get("enabled_options"))
        if can_rebase:
            action_buttons.append({
                "tag": "button",
                "text": {"tag": "plain_text", "content": "🔄 Rebase"},
                "type": "default",
                "value": {"action": "gerrit_rebase_ask", "change": str(num), "summary": summary},
            })
        if can_submit:
            action_buttons.append({
                "tag": "button",
                "text": {"tag": "plain_text", "content": "🔀 合入代码 Submit"},
                "type": "primary",
                "value": {"action": "gerrit_submit_ask", "change": str(num), "summary": summary},
            })

    elements.append({"tag": "action", "layout": "flow", "actions": action_buttons})
    elements.append(_footer(f"账号: {account} | 可打分: {', '.join(cr_scores) if cr_scores else '只读'}"))

    template = "green" if status == "MERGED" else ("indigo" if can_submit else "blue")
    return _wrap_card(f"🔍 Gerrit · Change #{num}", template, elements)


def build_danger_confirm_card(
    title: str,
    warning_md: str,
    confirm_label: str,
    confirm_value: Dict[str, Any],
    cancel_value: Dict[str, Any],
) -> Dict[str, Any]:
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
        _footer("操作二次确认"),
    ]
    return _wrap_card(title, "red", elements)


def build_help_card() -> Dict[str, Any]:
    md = (
        "### 🛠️ 斜杠命令速查\n"
        "- `/gerrit` 或 `/cr`：打开 Gerrit 控制台（待我评审 / 我的提交 / 仓库列表）\n"
        "- `/cr <单号或链接>`：直接查看 Change 详情、合入条件、Diff 与评审按钮\n"
        "- `/gerrit projects [关键字]`：查询 Gerrit 仓库列表\n"
        "- `/gerrit search <查询条件>`：按 Gerrit 语法搜索 Change（如 `project:App-Launcher status:open`）\n"
        "- `/gerrit diff <单号或链接>`：直接预览代码 Diff\n"
        "- `/gerrit rebase <单号或链接>`：弹出在线 Rebase 二次确认卡片\n"
        "- `/gerrit submit <单号或链接>`：弹出合入代码二次确认卡片（防误合入）\n\n"
        "### 🤖 AI 辅助 Code Review（自然语言）\n"
        "直接发 Change 链接或单号给机器人即可，例如：\n"
        "- *“帮我 Review 一下 https://gerrit.example.internal/c/.../+/10086 的代码，看有没有风险”*\n"
        "- *“给 10086 打 Code-Review +2 并留言 LGTM”*\n"
        "- *“确认合入 10086”*"
    )
    return _wrap_card(
        "🔍 Gerrit 管理插件 · 使用指南",
        "blue",
        [_nav_tabs("help"), {"tag": "hr"}, {"tag": "markdown", "content": md}, _footer()],
    )
