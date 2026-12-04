"""Feishu interactive card builders for /nobug Jira statistics plugin."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List

VERIFY_STATUSES = {"Pre-release", "Verified", "Resolved", "In Verification", "Verify"}
CHALLENGE_STATUSES = {"challenge", "Challenge", "Reopened"}
ACTIVE_STATUSES = {"OPEN", "IN PROCESS", "处理中", "Open", "In Progress"}

PAGE_SIZE = 10


def _nav_tabs(active_tab: str) -> Dict[str, Any]:
    tabs = [
        ("overview", "📊 总览"),
        ("group", "👥 团队负责人组明细"),
        ("me", "👤 个人明细"),
        ("verify", "🔎 验证问题核查"),
    ]
    actions = []
    for key, label in tabs:
        active = key == active_tab
        actions.append({
            "tag": "button",
            "text": {"tag": "plain_text", "content": f"{'▶ ' if active else ''}{label}"},
            "type": "primary" if active else "default",
            "value": {"action": "nobug_tab", "tab": key, "page": 1},
        })
    actions.append({
        "tag": "button",
        "text": {"tag": "plain_text", "content": "🔄 刷新"},
        "type": "default",
        "value": {"action": "nobug_refresh", "tab": active_tab},
    })
    return {"tag": "action", "layout": "flow", "actions": actions}


def _footer(note: str = "") -> Dict[str, Any]:
    ts = datetime.now().strftime("%H:%M:%S")
    txt = f"/nobug Jira 只读统计 · 更新于 {ts}"
    if note:
        txt = f"{note} · {txt}"
    return {"tag": "note", "elements": [{"tag": "plain_text", "content": txt}]}


def _wrap_card(title: str, template: str, elements: List[Dict[str, Any]]) -> Dict[str, Any]:
    return {
        "config": {"wide_screen_mode": True, "enable_forward": True},
        "header": {"title": {"tag": "plain_text", "content": title}, "template": template},
        "elements": elements,
    }


def _fmt_status_map(by_status: Dict[str, int]) -> str:
    if not by_status:
        return "无"
    return " / ".join(f"{k}: **{v}**" for k, v in by_status.items())


def _issue_md_line(idx: int, item: Dict[str, Any], base_url: str, show_assignee: bool = True) -> str:
    key = item.get("key", "")
    url = f"{base_url.rstrip('/')}/browse/{key}"
    status = item.get("status", "-")
    prio = item.get("priority", "-")
    assignee = item.get("assignee") or "未分配"
    summary = str(item.get("summary") or "").strip()
    if len(summary) > 58:
        summary = summary[:57] + "…"
    who = f" · `{assignee}`" if show_assignee else ""
    return f"{idx}. **[{key}]({url})** `{status}` [{prio}]{who}\n    {summary}"


def _pagination_bar(tab: str, flt: str, page: int, total_items: int, query: str = "") -> List[Dict[str, Any]]:
    total_pages = max(1, (total_items + PAGE_SIZE - 1) // PAGE_SIZE)
    if total_pages <= 1:
        return []
    btns = []
    if page > 1:
        val = {"action": "nobug_page", "tab": tab, "flt": flt, "page": page - 1}
        if query:
            val["query"] = query
        btns.append({
            "tag": "button",
            "text": {"tag": "plain_text", "content": f"⬅ 上一页 ({page - 1}/{total_pages})"},
            "type": "default",
            "value": val,
        })
    if page < total_pages:
        val = {"action": "nobug_page", "tab": tab, "flt": flt, "page": page + 1}
        if query:
            val["query"] = query
        btns.append({
            "tag": "button",
            "text": {"tag": "plain_text", "content": f"下一页 ({page + 1}/{total_pages}) ➡"},
            "type": "default",
            "value": val,
        })
    return [{"tag": "action", "layout": "flow", "actions": btns}] if btns else []


def build_overview_card(snapshot: Dict[str, Any]) -> Dict[str, Any]:
    base_url = snapshot["base_url"]
    p_8295 = snapshot["b31_8295"]
    p_8797 = snapshot["b31_8797"]
    p_group = snapshot["b31_group"]
    me_verify = snapshot["me_verify"]

    group_issues = p_group.get("issues") or []
    grp_verify = [i for i in group_issues if i.get("status") in VERIFY_STATUSES]
    grp_challenge = [i for i in group_issues if i.get("status") in CHALLENGE_STATUSES]
    grp_active = [i for i in group_issues if i.get("status") in ACTIVE_STATUSES]

    # Per-member breakdown for Li Peng's group
    member_stats: Dict[str, Dict[str, int]] = {}
    for it in group_issues:
        asg = it.get("assignee") or "未分配"
        st = it.get("status") or ""
        row = member_stats.setdefault(asg, {"total": 0, "active": 0, "verify": 0, "challenge": 0})
        row["total"] += 1
        if st in ACTIVE_STATUSES:
            row["active"] += 1
        elif st in VERIFY_STATUSES:
            row["verify"] += 1
        elif st in CHALLENGE_STATUSES:
            row["challenge"] += 1

    # 1. Personal summary
    me_total = int(p_8295.get("total", 0)) + int(p_8797.get("total", 0))
    personal_md = (
        f"### 👤 个人名下未解决问题（共 **{me_total}** 个）\n"
        f"- **[CAR-STD 个人]({p_8295.get('filter_url', '')})**：**{p_8295.get('total', 0)}** 个（{_fmt_status_map(p_8295.get('by_status') or {})}）\n"
        f"- **[CAR-PRO 个人]({p_8797.get('filter_url', '')})**：**{p_8797.get('total', 0)}** 个（{_fmt_status_map(p_8797.get('by_status') or {})}）"
    )

    # 2. Verification check summary
    me_v_cnt = len(me_verify)
    me_v_badge = "✅ **无**待验证/争议问题" if me_v_cnt == 0 else f"⚠️ **有 {me_v_cnt} 个**待验证/争议问题"
    grp_v_badge = (
        "✅ 组内无待验证问题"
        if (len(grp_verify) == 0 and len(grp_challenge) == 0)
        else f"⚠️ 组内待验证(Pre-release/Verified) **{len(grp_verify)}** 个，Challenge **{len(grp_challenge)}** 个"
    )
    verify_md = (
        f"### 🔎 验证问题核查\n"
        f"- **个人**：{me_v_badge}\n"
        f"- **团队负责人组**：{grp_v_badge}"
    )

    # 3. Li Peng group summary & member breakdown
    member_lines = []
    for name, s in sorted(member_stats.items(), key=lambda kv: (-kv[1]["active"], -kv[1]["total"])):
        member_lines.append(
            f"- **{name}**：总 `{s['total']}` ｜ 处理中/待办 **{s['active']}** ｜ 待验证 `{s['verify']}` ｜ Challenge `{s['challenge']}`"
        )
    group_md = (
        f"### 👥 [团队负责人组 CAR-PRO 问题]({p_group.get('filter_url', '')})（总计 **{p_group.get('total', 0)}** 个）\n"
        f"- 待处理(OPEN/IN PROCESS)：**{len(grp_active)}** ｜ 待验证：**{len(grp_verify)}** ｜ Challenge：**{len(grp_challenge)}**\n"
        + ("\n".join(member_lines) if member_lines else "- 暂无记录")
    )

    # 4. Top active preview in group
    preview_lines = [_issue_md_line(i + 1, it, base_url, show_assignee=True) for i, it in enumerate(grp_active[:5])]
    preview_md = (
        "### 🔥 团队负责人组最新待处理 Top 5（点上方「👥 团队负责人组明细」看全量）\n"
        + ("\n".join(preview_lines) if preview_lines else "🎉 当前暂无待处理单！")
    )

    elements: List[Dict[str, Any]] = [
        _nav_tabs("overview"),
        {"tag": "hr"},
        {"tag": "markdown", "content": personal_md},
        {"tag": "hr"},
        {"tag": "markdown", "content": verify_md},
        {"tag": "hr"},
        {"tag": "markdown", "content": group_md},
        {"tag": "hr"},
        {"tag": "markdown", "content": preview_md},
        _footer(f"当前账号: {snapshot.get('user_display', '-')}"),
    ]
    template = "green" if (me_total == 0 and len(grp_active) == 0) else "blue"
    return _wrap_card("📊 NoBug · 个人 & 团队负责人组 Jira Bug 统计总览", template, elements)


def build_group_detail_card(snapshot: Dict[str, Any], flt: str = "ACTIVE", page: int = 1) -> Dict[str, Any]:
    base_url = snapshot["base_url"]
    p_group = snapshot["b31_group"]
    all_issues = p_group.get("issues") or []

    if flt == "ACTIVE":
        filtered = [i for i in all_issues if i.get("status") in ACTIVE_STATUSES]
    elif flt == "VERIFY":
        filtered = [i for i in all_issues if i.get("status") in VERIFY_STATUSES]
    elif flt == "CHALLENGE":
        filtered = [i for i in all_issues if i.get("status") in CHALLENGE_STATUSES]
    else:
        filtered = list(all_issues)

    page = max(1, page)
    start = (page - 1) * PAGE_SIZE
    chunk = filtered[start:start + PAGE_SIZE]

    flt_defs = [
        ("ACTIVE", f"⏳ 待处理 ({sum(1 for i in all_issues if i.get('status') in ACTIVE_STATUSES)})"),
        ("VERIFY", f"✅ 待验证 ({sum(1 for i in all_issues if i.get('status') in VERIFY_STATUSES)})"),
        ("CHALLENGE", f"⚠️ Challenge ({sum(1 for i in all_issues if i.get('status') in CHALLENGE_STATUSES)})"),
        ("ALL", f"📜 全部 ({len(all_issues)})"),
    ]
    flt_btns = [
        {
            "tag": "button",
            "text": {"tag": "plain_text", "content": f"{'● ' if flt == k else ''}{lbl}"},
            "type": "primary" if flt == k else "default",
            "value": {"action": "nobug_page", "tab": "group", "flt": k, "page": 1},
        }
        for k, lbl in flt_defs
    ]

    lines = [_issue_md_line(start + idx + 1, it, base_url, show_assignee=True) for idx, it in enumerate(chunk)]
    body_md = "\n".join(lines) if lines else "🎉 当前筛选条件下暂无问题。"

    elements: List[Dict[str, Any]] = [
        _nav_tabs("group"),
        {"tag": "action", "layout": "flow", "actions": flt_btns},
        {"tag": "hr"},
        {"tag": "markdown", "content": body_md},
        *_pagination_bar("group", flt, page, len(filtered)),
        _footer(f"团队负责人组 CAR-PRO · 筛选结果 {len(filtered)} 条"),
    ]
    return _wrap_card("👥 NoBug · 团队负责人组 CAR-PRO 问题明细", "indigo", elements)


def build_me_detail_card(snapshot: Dict[str, Any], flt: str = "ALL", page: int = 1) -> Dict[str, Any]:
    base_url = snapshot["base_url"]
    i_8295 = snapshot["b31_8295"].get("issues") or []
    i_8797 = snapshot["b31_8797"].get("issues") or []

    if flt == "8295":
        filtered = list(i_8295)
    elif flt == "8797":
        filtered = list(i_8797)
    else:
        filtered = list(i_8797) + list(i_8295)

    page = max(1, page)
    start = (page - 1) * PAGE_SIZE
    chunk = filtered[start:start + PAGE_SIZE]

    flt_defs = [
        ("ALL", f"📋 全部 ({len(i_8295) + len(i_8797)})"),
        ("8797", f"🚗 CAR-PRO ({len(i_8797)})"),
        ("8295", f"🚙 CAR-STD ({len(i_8295)})"),
    ]
    flt_btns = [
        {
            "tag": "button",
            "text": {"tag": "plain_text", "content": f"{'● ' if flt == k else ''}{lbl}"},
            "type": "primary" if flt == k else "default",
            "value": {"action": "nobug_page", "tab": "me", "flt": k, "page": 1},
        }
        for k, lbl in flt_defs
    ]

    lines = [_issue_md_line(start + idx + 1, it, base_url, show_assignee=False) for idx, it in enumerate(chunk)]
    body_md = "\n".join(lines) if lines else "🎉 个人名下当前暂无未解决问题！"

    elements: List[Dict[str, Any]] = [
        _nav_tabs("me"),
        {"tag": "action", "layout": "flow", "actions": flt_btns},
        {"tag": "hr"},
        {"tag": "markdown", "content": body_md},
        *_pagination_bar("me", flt, page, len(filtered)),
        _footer(f"个人名下 · 当前筛选 {len(filtered)} 条"),
    ]
    return _wrap_card("👤 NoBug · 个人名下未解决问题明细", "turquoise", elements)


def build_verify_card(snapshot: Dict[str, Any], flt: str = "ALL", page: int = 1) -> Dict[str, Any]:
    base_url = snapshot["base_url"]
    me_verify = snapshot["me_verify"]
    group_issues = snapshot["b31_group"].get("issues") or []
    grp_verify = [i for i in group_issues if i.get("status") in (VERIFY_STATUSES | CHALLENGE_STATUSES)]

    if flt == "ME":
        filtered = list(me_verify)
    elif flt == "CHALLENGE":
        filtered = [i for i in grp_verify if i.get("status") in CHALLENGE_STATUSES]
    elif flt == "PRERELEASE":
        filtered = [i for i in grp_verify if i.get("status") in VERIFY_STATUSES]
    else:
        # Merge deduplicated by key (me first)
        seen = set()
        filtered = []
        for it in list(me_verify) + list(grp_verify):
            k = it.get("key")
            if k not in seen:
                seen.add(k)
                filtered.append(it)

    page = max(1, page)
    start = (page - 1) * PAGE_SIZE
    chunk = filtered[start:start + PAGE_SIZE]

    flt_defs = [
        ("ALL", f"🔎 全部验证相关 ({len(filtered) if flt == 'ALL' else len({i.get('key') for i in list(me_verify) + list(grp_verify)})})"),
        ("ME", f"👤 仅看个人 ({len(me_verify)})"),
        ("PRERELEASE", f"✅ 组内待验证 ({sum(1 for i in grp_verify if i.get('status') in VERIFY_STATUSES)})"),
        ("CHALLENGE", f"⚠️ 组内Challenge ({sum(1 for i in grp_verify if i.get('status') in CHALLENGE_STATUSES)})"),
    ]
    flt_btns = [
        {
            "tag": "button",
            "text": {"tag": "plain_text", "content": f"{'● ' if flt == k else ''}{lbl}"},
            "type": "primary" if flt == k else "default",
            "value": {"action": "nobug_page", "tab": "verify", "flt": k, "page": 1},
        }
        for k, lbl in flt_defs
    ]

    lines = [_issue_md_line(start + idx + 1, it, base_url, show_assignee=True) for idx, it in enumerate(chunk)]
    body_md = "\n".join(lines) if lines else "✅ 当前没有待验证或 Challenge 问题！"

    elements: List[Dict[str, Any]] = [
        _nav_tabs("verify"),
        {"tag": "action", "layout": "flow", "actions": flt_btns},
        {"tag": "hr"},
        {"tag": "markdown", "content": body_md},
        *_pagination_bar("verify", flt, page, len(filtered)),
        _footer(f"个人待验证: {len(me_verify)} 条 | 团队负责人组待验证/Challenge: {len(grp_verify)} 条"),
    ]
    template = "orange" if (len(me_verify) > 0 or any(i.get("status") in CHALLENGE_STATUSES for i in grp_verify)) else "green"
    return _wrap_card("🔎 NoBug · 待验证与 Challenge 问题核查", template, elements)


def build_person_detail_card(
    person_data: Dict[str, Any], flt: str = "ACTIVE", page: int = 1
) -> Dict[str, Any]:
    """Build per-person Jira Bug summary + details + verification check card (/nobug <name>)."""
    base_url = person_data["base_url"]
    query = person_data["query"]
    username = person_data["username"]
    display = person_data["display_name"]
    all_issues = person_data.get("issues") or []
    by_status = person_data.get("by_status") or {}

    active_list = [i for i in all_issues if i.get("status") in ACTIVE_STATUSES]
    verify_list = [i for i in all_issues if i.get("status") in VERIFY_STATUSES]
    challenge_list = [i for i in all_issues if i.get("status") in CHALLENGE_STATUSES]

    if flt == "ACTIVE":
        filtered = active_list
    elif flt == "VERIFY":
        filtered = verify_list
    elif flt == "CHALLENGE":
        filtered = challenge_list
    else:
        filtered = all_issues

    page = max(1, page)
    start = (page - 1) * PAGE_SIZE
    chunk = filtered[start:start + PAGE_SIZE]

    verify_badge = (
        "✅ **无**待验证 / Challenge 问题"
        if (len(verify_list) == 0 and len(challenge_list) == 0)
        else f"⚠️ 待验证 **{len(verify_list)}** 个 ｜ Challenge **{len(challenge_list)}** 个"
    )
    summary_md = (
        f"### 👤 {display} (`{username}`)\n"
        f"- **总计**：**{len(all_issues)}** 个（{_fmt_status_map(by_status)}）\n"
        f"- **待处理(OPEN/IN PROCESS)**：**{len(active_list)}** 个\n"
        f"- **验证问题核查**：{verify_badge}"
    )

    flt_defs = [
        ("ACTIVE", f"⏳ 待处理 ({len(active_list)})"),
        ("VERIFY", f"✅ 待验证 ({len(verify_list)})"),
        ("CHALLENGE", f"⚠️ Challenge ({len(challenge_list)})"),
        ("ALL", f"📜 全部 ({len(all_issues)})"),
    ]
    flt_btns = [
        {
            "tag": "button",
            "text": {"tag": "plain_text", "content": f"{'● ' if flt == k else ''}{lbl}"},
            "type": "primary" if flt == k else "default",
            "value": {"action": "nobug_page", "tab": "person", "query": query, "flt": k, "page": 1},
        }
        for k, lbl in flt_defs
    ]

    lines = [_issue_md_line(start + idx + 1, it, base_url, show_assignee=False) for idx, it in enumerate(chunk)]
    body_md = "\n".join(lines) if lines else "🎉 当前筛选条件下暂无问题。"

    elements: List[Dict[str, Any]] = [
        _nav_tabs("person"),
        {"tag": "hr"},
        {"tag": "markdown", "content": summary_md},
        {"tag": "action", "layout": "flow", "actions": flt_btns},
        {"tag": "hr"},
        {"tag": "markdown", "content": body_md},
        *_pagination_bar("person", flt, page, len(filtered), query=query),
        _footer(f"按人查询: {display} ({username}) · 筛选 {len(filtered)}/{len(all_issues)} 条"),
    ]
    template = "green" if len(active_list) == 0 and len(challenge_list) == 0 else "blue"
    return _wrap_card(f"👤 NoBug · {display} Jira Bug 明细", template, elements)

