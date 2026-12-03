#!/usr/bin/env python3
"""Read-only Jira Dashboard 20000 & issue statistics CLI (stdlib only).

Default dashboard:
  https://jira.example.internal/secure/Dashboard.jspa?selectPageId=20000

Credentials:
  Read from JIRA_WORKFLOW_CONFIG env var or
  ~/.workbuddy/config/jira/jira_config.json
  (never printed or logged).
"""
from __future__ import annotations

import argparse
import concurrent.futures
import html
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

DEFAULT_DASHBOARD_ID = "20000"
DEFAULT_DASHBOARD_URL = "https://jira.example.internal/secure/Dashboard.jspa?selectPageId=20000"
DEFAULT_FILTER_ID = "10002"

PRESET_DASHBOARDS: Dict[str, Dict[str, Any]] = {
    "car-pro": {
        "page_id": "20000",
        "label": "CAR-PRO问题概览（默认）",
        "url": "https://jira.example.internal/secure/Dashboard.jspa?selectPageId=20000",
        "aliases": ("default", "overview", "概览", "vpc"),
    },
    "car-pro-heihuaka": {
        "page_id": "20001",
        "label": "CAR_PRO项目--黑花卡问题看板",
        "url": "https://jira.example.internal/secure/Dashboard.jspa?selectPageId=20001",
        "aliases": ("黑花卡", "heihuaka", "黑屏", "花屏", "卡顿"),
    },
    "car-pro-crash": {
        "page_id": "20002",
        "label": "CAR_PRO项目--CRASH问题看板",
        "url": "https://jira.example.internal/secure/Dashboard.jspa?selectPageId=20002",
        "aliases": ("crash", "崩溃", "闪退"),
    },
    "car-pro-yiganzhi": {
        "page_id": "20003",
        "label": "CAR_PRO项目--实车--易感知问题看板",
        "url": "https://jira.example.internal/secure/Dashboard.jspa?selectPageId=20003",
        "aliases": ("易感知", "实车", "实车易感知", "yiganzhi"),
    },
    "car-pro-audio": {
        "page_id": "20004",
        "label": "CAR_PRO项目--音频异常--问题看板",
        "url": "https://jira.example.internal/secure/Dashboard.jspa?selectPageId=20004",
        "aliases": ("音频", "音频异常", "audio"),
    },
    "car-pro-sab": {
        "page_id": "20005",
        "label": "CAR_PRO项目--高问题等级（S/A/B)--问题看板",
        "url": "https://jira.example.internal/secure/Dashboard.jspa?selectPageId=20005",
        "aliases": ("sab", "高问题等级", "高优先级", "s/a/b"),
    },
    "car-pro-upgrade": {
        "page_id": "20006",
        "label": "CAR_PRO项目--升级问题看板",
        "url": "https://jira.example.internal/secure/Dashboard.jspa?selectPageId=20006",
        "aliases": ("升级", "ota", "upgrade"),
    },
    "car-pro-stale3d": {
        "page_id": "20007",
        "label": "CAR_PRO项目--3天状态未更新问题看板（P1）",
        "url": "https://jira.example.internal/secure/Dashboard.jspa?selectPageId=20007",
        "aliases": ("3天未更新", "3天状态未更新", "stale3d", "p1", "三天未更新"),
    },
}


def resolve_preset_dashboard(name: Optional[str]) -> Optional[Tuple[str, Dict[str, Any]]]:
    if not name:
        return None
    key = name.strip().lower()
    for canonical, meta in PRESET_DASHBOARDS.items():
        if key == canonical or key == meta["page_id"] or key in tuple(a.lower() for a in meta.get("aliases", ())):
            return canonical, meta
    return None


PRESET_FILTERS: Dict[str, Dict[str, Any]] = {
    "car-std": {
        "filter_id": "10001",
        "label": "CAR-STD 个人名下问题",
        "url": "https://jira.example.internal/issues/?filter=10001",
        "aliases": ("8295", "car-std-alias", "8295-me", "car-std-me"),
    },
    "car-pro": {
        "filter_id": "10002",
        "label": "CAR-PRO 个人名下问题",
        "url": "https://jira.example.internal/issues/?filter=10002",
        "aliases": ("8797", "car-pro-alias", "8797-me", "car-pro-me"),
    },
    "car-pro-group": {
        "filter_id": "10003",
        "label": "我们组 CAR-PRO 问题",
        "url": "https://jira.example.internal/issues/?filter=10003",
        "aliases": ("8797-group", "group", "team", "我们组", "团队负责人组"),
    },
}


def resolve_preset_filter(name: Optional[str]) -> Optional[Tuple[str, Dict[str, Any]]]:
    if not name:
        return None
    key = name.strip().lower()
    for canonical, meta in PRESET_FILTERS.items():
        if key == canonical or key == meta["filter_id"] or key in tuple(a.lower() for a in meta.get("aliases", ())):
            return canonical, meta
    return None

REPO_ROOT = Path(__file__).resolve().parent.parent


def _resolve_jira_config_path() -> Path:
    env_p = os.environ.get("JIRA_WORKFLOW_CONFIG", "").strip()
    if env_p:
        return Path(env_p)
    local_cfg = REPO_ROOT / "config" / "jira_config.json"
    if local_cfg.exists():
        return local_cfg
    return Path.home() / ".workbuddy" / "config" / "jira" / "jira_config.json"


CONFIG_PATH = _resolve_jira_config_path()

_TAG_RE = re.compile(r"<[^>]+>")
_HREF_RE = re.compile(r"""href=['"]([^'"]+)['"]""", re.IGNORECASE)


def _strip_html(markup: Any) -> str:
    txt = _TAG_RE.sub("", str(markup or ""))
    return html.unescape(txt).strip()


def _extract_jql_from_markup(markup: Any) -> str:
    m = _HREF_RE.search(str(markup or ""))
    if not m:
        return ""
    url = html.unescape(m.group(1))
    parsed = urllib.parse.urlparse(url)
    qs = urllib.parse.parse_qs(parsed.query)
    jql_vals = qs.get("jql")
    if jql_vals:
        return jql_vals[0]
    return ""


def _parse_int_or_str(val: str) -> Any:
    cleaned = val.replace(",", "").strip()
    if cleaned.isdigit():
        return int(cleaned)
    return val


def load_jira_config() -> Tuple[str, str]:
    if not CONFIG_PATH.exists():
        raise RuntimeError(f"Jira 配置文件不存在: {CONFIG_PATH}")
    with CONFIG_PATH.open("r", encoding="utf-8") as f:
        cfg = json.load(f)
    base_url = (cfg.get("base_url") or "").rstrip("/")
    token = cfg.get("password") or ""
    if not base_url or not token:
        raise RuntimeError(f"Jira 配置缺少 base_url 或 password: {CONFIG_PATH}")
    return base_url, token


class ReadOnlyJiraClient:
    """Strictly read-only Jira REST client (GET and POST /rest/api/2/search only)."""

    def __init__(self, base_url: str, token: str):
        self.base_url = base_url.rstrip("/")
        self._token = token

    def get_json(self, path_or_url: str) -> Any:
        url = path_or_url if path_or_url.startswith("http") else f"{self.base_url}{path_or_url}"
        req = urllib.request.Request(
            url,
            headers={"Authorization": f"Bearer {self._token}", "Accept": "application/json"},
            method="GET",
        )
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                raw = resp.read()
                return json.loads(raw.decode("utf-8")) if raw else None
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"Jira HTTP {e.code} GET {url}: {body[:300]}") from e
        except urllib.error.URLError as e:
            raise RuntimeError(f"Jira 网络错误 GET {url}: {e.reason}") from e

    def search_issues(
        self,
        jql: str,
        *,
        max_results: int = 100,
        fields: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        payload = {
            "jql": jql,
            "maxResults": max_results,
            "fields": fields or ["key", "summary", "status", "priority", "assignee", "updated", "issuetype"],
        }
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            f"{self.base_url}/rest/api/2/search",
            data=data,
            headers={
                "Authorization": f"Bearer {self._token}",
                "Accept": "application/json",
                "Content-Type": "application/json; charset=utf-8",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=25) as resp:
                raw = resp.read()
                return json.loads(raw.decode("utf-8")) if raw else {}
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"Jira HTTP {e.code} POST /rest/api/2/search: {body[:300]}") from e
        except urllib.error.URLError as e:
            raise RuntimeError(f"Jira 网络错误 POST /rest/api/2/search: {e.reason}") from e


def _resolve_assignee_queries(client: ReadOnlyJiraClient, assignee_arg: Optional[str]) -> Tuple[Optional[Dict[str, str]], List[str]]:
    me_info: Optional[Dict[str, str]] = None
    try:
        me = client.get_json("/rest/api/2/myself") or {}
        me_info = {
            "name": str(me.get("name") or ""),
            "displayName": str(me.get("displayName") or ""),
        }
    except Exception:
        me_info = None

    if not assignee_arg:
        return me_info, []

    raw = assignee_arg.strip()
    if raw.lower() in ("me", "self", "currentuser", "currentuser()") or raw in ("当前用户", "我自己", "我"):
        tokens = [v for v in ((me_info or {}).get("name"), (me_info or {}).get("displayName")) if v]
        return me_info, tokens
    return me_info, [raw]


def _parse_2d_gadget(
    client: ReadOnlyJiraClient,
    gadget: Dict[str, Any],
) -> Dict[str, Any]:
    gid = str(gadget.get("id") or "")
    gtitle = str(gadget.get("title") or "")
    fields = ((gadget.get("userPrefs") or {}).get("fields")) or []
    prefs = {str(f.get("name")): str(f.get("value") or "") for f in fields if f.get("name")}
    filter_id = prefs.get("filterId") or prefs.get("projectOrFilterId") or ""
    if not filter_id:
        return {"gadget_id": gid, "title": gtitle, "skipped": True, "reason": "no_filter_id"}

    qs = urllib.parse.urlencode({
        "filterId": filter_id,
        "xstattype": prefs.get("xstattype") or "statuses",
        "ystattype": prefs.get("ystattype") or "assignees",
        "sortDirection": prefs.get("sortDirection") or "asc",
        "sortBy": prefs.get("sortBy") or "natural",
        "numberToShow": prefs.get("numberToShow") or "50",
    })
    raw_data = client.get_json(f"/rest/gadget/1.0/twodimensionalfilterstats/generate?{qs}") or {}
    f_meta = raw_data.get("filter") or {}

    first_cells = (raw_data.get("firstRow") or {}).get("cells") or []
    columns = [_strip_html(c.get("markup")) for c in first_cells]
    # Last column is usually '合计:'
    col_names = columns[:-1] if columns and ("合计" in columns[-1] or "total" in columns[-1].lower()) else columns

    parsed_rows: List[Dict[str, Any]] = []
    grand_total: Optional[Dict[str, Any]] = None

    for row in raw_data.get("rows") or []:
        cells = row.get("cells") or []
        if not cells:
            continue
        label = _strip_html(cells[0].get("markup"))
        is_total_row = (
            "totals" in (cells[0].get("classes") or [])
            or label.startswith("唯一问题合计")
            or label.startswith("合计")
        )
        value_cells = cells[1:]
        counts: Dict[str, Any] = {}
        for idx, cname in enumerate(col_names):
            if idx < len(value_cells):
                counts[cname] = _parse_int_or_str(_strip_html(value_cells[idx].get("markup")))
        total_val = _parse_int_or_str(_strip_html(value_cells[-1].get("markup"))) if value_cells else 0
        row_jql = _extract_jql_from_markup(value_cells[-1].get("markup")) if value_cells else ""

        entry: Dict[str, Any] = {
            "label": label,
            "counts": counts,
            "total": total_val,
        }
        if row_jql:
            entry["jql"] = row_jql

        if is_total_row:
            grand_total = entry
        else:
            parsed_rows.append(entry)

    return {
        "gadget_id": gid,
        "title": gtitle,
        "filter_id": filter_id.replace("filter-", ""),
        "filter_title": f_meta.get("filterTitle") or "",
        "filter_url": f_meta.get("filterUrl") or "",
        "x_axis": raw_data.get("xHeading") or prefs.get("xstattype") or "",
        "y_axis": raw_data.get("yHeading") or prefs.get("ystattype") or "",
        "columns": col_names,
        "rows": parsed_rows,
        "grand_total": grand_total,
        "total_rows": raw_data.get("totalRows"),
    }


def _row_matches_assignee(row: Dict[str, Any], queries: List[str]) -> bool:
    if not queries:
        return True
    label_l = str(row.get("label") or "").lower()
    jql_l = str(row.get("jql") or "").lower()
    # Match only the row-specific `assignee = <id>` clause, not the filter's `assignee in (...)` group list
    row_assignees = [m.strip("\"' ") for m in re.findall(r"\bassignee\s*=\s*(\"[^\"]+\"|[^\s)]+)", jql_l)]
    for q in queries:
        ql = q.strip().lower()
        if not ql:
            continue
        if ql in label_l or any(ql == ra or ql in ra for ra in row_assignees):
            return True
    return False


def _format_issue_list(search_res: Dict[str, Any]) -> List[Dict[str, str]]:
    out: List[Dict[str, str]] = []
    for item in (search_res or {}).get("issues") or []:
        f = item.get("fields") or {}
        out.append({
            "key": str(item.get("key") or ""),
            "summary": str(f.get("summary") or ""),
            "status": str(((f.get("status") or {}).get("name")) or ""),
            "priority": str(((f.get("priority") or {}).get("name")) or ""),
            "assignee": str(((f.get("assignee") or {}).get("displayName")) or ""),
            "issuetype": str(((f.get("issuetype") or {}).get("name")) or ""),
            "updated": str(f.get("updated") or ""),
        })
    return out


def cmd_dashboard(args: argparse.Namespace) -> int:
    base_url, token = load_jira_config()
    client = ReadOnlyJiraClient(base_url, token)

    raw_board = getattr(args, "board", None) or args.page_id
    resolved_dash = resolve_preset_dashboard(raw_board)
    page_id = resolved_dash[1]["page_id"] if resolved_dash else str(raw_board)

    me_info, assignee_queries = _resolve_assignee_queries(client, args.assignee)
    dash = client.get_json(f"/rest/dashboards/1.0/{page_id}") or {}
    gadgets = dash.get("gadgets") or []

    results: List[Dict[str, Any]] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        futs = [pool.submit(_parse_2d_gadget, client, g) for g in gadgets]
        for fut in futs:
            try:
                results.append(fut.result())
            except Exception as e:
                results.append({"error": str(e)})

    if args.filter:
        flt_q = args.filter.strip().lower()
        results = [
            g for g in results
            if flt_q == str(g.get("filter_id") or "").lower()
            or flt_q in str(g.get("filter_title") or "").lower()
            or flt_q in str(g.get("title") or "").lower()
        ]

    assignee_summary: List[Dict[str, Any]] = []
    if assignee_queries:
        for g in results:
            matched_rows = [r for r in (g.get("rows") or []) if _row_matches_assignee(r, assignee_queries)]
            if matched_rows:
                assignee_summary.append({
                    "gadget_id": g.get("gadget_id"),
                    "filter_id": g.get("filter_id"),
                    "filter_title": g.get("filter_title"),
                    "matches": matched_rows,
                })

    details_list: List[Dict[str, Any]] = []
    if args.details:
        seen_jql = set()
        if assignee_summary:
            for item in assignee_summary:
                for m in item.get("matches") or []:
                    jql = m.get("jql") or ""
                    if not jql and item.get("filter_id"):
                        jql = f"filter = {item['filter_id']}"
                    if jql and jql not in seen_jql:
                        seen_jql.add(jql)
                        sres = client.search_issues(jql, max_results=args.max_results)
                        details_list.append({
                            "filter_id": item.get("filter_id"),
                            "filter_title": item.get("filter_title"),
                            "label": m.get("label"),
                            "total": sres.get("total", 0),
                            "issues": _format_issue_list(sres),
                        })
        else:
            for g in results:
                fid = g.get("filter_id")
                if not fid:
                    continue
                jql = f"filter = {fid}"
                if jql not in seen_jql:
                    seen_jql.add(jql)
                    sres = client.search_issues(jql, max_results=args.max_results)
                    details_list.append({
                        "filter_id": fid,
                        "filter_title": g.get("filter_title"),
                        "total": sres.get("total", 0),
                        "issues": _format_issue_list(sres),
                    })

    out: Dict[str, Any] = {
        "dashboard_id": str(dash.get("id") or page_id),
        "dashboard_title": str(dash.get("title") or ""),
        "dashboard_url": f"{base_url}/secure/Dashboard.jspa?selectPageId={page_id}",
        "current_user": me_info,
        "gadgets": results,
    }
    if assignee_queries:
        out["assignee_query"] = assignee_queries
        out["assignee_summary"] = assignee_summary
    if args.details:
        out["details"] = details_list

    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def _summarize_issues_by_fields(issues: List[Dict[str, str]]) -> Tuple[Dict[str, int], Dict[str, int], Dict[str, int]]:
    by_status: Dict[str, int] = {}
    by_priority: Dict[str, int] = {}
    by_assignee: Dict[str, int] = {}
    for it in issues:
        st = it["status"] or "Unknown"
        pr = it["priority"] or "Unknown"
        asg = it["assignee"] or "Unassigned"
        by_status[st] = by_status.get(st, 0) + 1
        by_priority[pr] = by_priority.get(pr, 0) + 1
        by_assignee[asg] = by_assignee.get(asg, 0) + 1
    return by_status, by_priority, by_assignee


def _fetch_preset_item(
    client: ReadOnlyJiraClient,
    canonical: str,
    meta: Dict[str, Any],
    *,
    include_details: bool = False,
    max_results: int = 100,
) -> Dict[str, Any]:
    fid = meta["filter_id"]
    flt = client.get_json(f"/rest/api/2/filter/{fid}") or {}
    jql = str(flt.get("jql") or f"filter = {fid}")
    sres = client.search_issues(jql, max_results=max_results)
    issues = _format_issue_list(sres)
    by_status, by_priority, by_assignee = _summarize_issues_by_fields(issues)
    item: Dict[str, Any] = {
        "preset": canonical,
        "label": meta["label"],
        "filter_id": fid,
        "filter_name": str(flt.get("name") or ""),
        "filter_url": meta["url"],
        "jql": jql,
        "total": sres.get("total", len(issues)),
        "returned": len(issues),
        "by_status": by_status,
        "by_priority": by_priority,
        "by_assignee": by_assignee,
    }
    if include_details:
        item["issues"] = issues
    return item


def cmd_presets(args: argparse.Namespace) -> int:
    base_url, token = load_jira_config()
    client = ReadOnlyJiraClient(base_url, token)
    me_info, _ = _resolve_assignee_queries(client, None)

    targets = list(PRESET_FILTERS.items())
    if args.only:
        resolved = resolve_preset_filter(args.only)
        if not resolved:
            raise RuntimeError(f"未知 preset '{args.only}'，可选: {', '.join(PRESET_FILTERS.keys())}")
        targets = [resolved]

    items: List[Dict[str, Any]] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        futs = [
            pool.submit(
                _fetch_preset_item,
                client,
                canonical,
                meta,
                include_details=args.details,
                max_results=args.max_results,
            )
            for canonical, meta in targets
        ]
        for fut in futs:
            items.append(fut.result())

    out = {
        "current_user": me_info,
        "presets": items,
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def cmd_issues(args: argparse.Namespace) -> int:
    base_url, token = load_jira_config()
    client = ReadOnlyJiraClient(base_url, token)

    me_info, assignee_queries = _resolve_assignee_queries(client, args.assignee)
    filter_id = args.filter_id
    preset_meta = None
    if getattr(args, "preset", None):
        resolved = resolve_preset_filter(args.preset)
        if not resolved:
            raise RuntimeError(f"未知 preset '{args.preset}'，可选: {', '.join(PRESET_FILTERS.keys())}")
        _, preset_meta = resolved
        filter_id = preset_meta["filter_id"]

    if args.jql:
        jql = args.jql.strip()
    else:
        flt = client.get_json(f"/rest/api/2/filter/{filter_id}") or {}
        jql = str(flt.get("jql") or f"filter = {filter_id}")

    extra_clauses: List[str] = []
    if assignee_queries:
        target = assignee_queries[0]
        if target == (me_info or {}).get("name") and args.assignee and args.assignee.strip().lower() in ("me", "self", "currentuser", "currentuser()"):
            extra_clauses.append("assignee = currentUser()")
        else:
            extra_clauses.append(f'assignee = "{target}"')
    if args.unresolved_only and "resolution" not in jql.lower():
        extra_clauses.append("resolution = Unresolved")

    if extra_clauses:
        order_split = re.split(r"\bORDER\s+BY\b", jql, maxsplit=1, flags=re.IGNORECASE)
        base_jql = order_split[0].strip()
        order_tail = f" ORDER BY {order_split[1].strip()}" if len(order_split) > 1 else ""
        jql = f"({base_jql}) AND " + " AND ".join(extra_clauses) + order_tail

    sres = client.search_issues(jql, max_results=args.max_results)
    issues = _format_issue_list(sres)
    by_status, by_priority, by_assignee = _summarize_issues_by_fields(issues)

    out = {
        "filter_id": filter_id if not args.jql else None,
        "preset_label": preset_meta["label"] if preset_meta else None,
        "jql": jql,
        "current_user": me_info,
        "total": sres.get("total", len(issues)),
        "returned": len(issues),
        "by_status": by_status,
        "by_priority": by_priority,
        "by_assignee": by_assignee,
        "issues": issues,
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def cmd_dashboards(args: argparse.Namespace) -> int:
    items = [
        {
            "key": k,
            "page_id": m["page_id"],
            "label": m["label"],
            "url": m["url"],
            "aliases": list(m.get("aliases", ())),
        }
        for k, m in PRESET_DASHBOARDS.items()
    ]
    print(json.dumps({"dashboards": items}, ensure_ascii=False, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="只读 Jira Dashboard 20000 及 CAR_PRO 专项看板统计工具")
    sub = ap.add_subparsers(dest="cmd")

    p_dash = sub.add_parser("dashboard", help="读取 Jira Dashboard 统计卡片（默认 20000，支持专项看板 ID 或别名）")
    p_dash.add_argument("--page-id", default=DEFAULT_DASHBOARD_ID, help="看板 selectPageId 或别名（如 20001 / 黑花卡 / crash / 易感知 / 音频 / sab / 升级 / 3天未更新）")
    p_dash.add_argument("--board", default=None, help="同 --page-id，支持传入预设看板别名或 ID")
    p_dash.add_argument("--filter", default=None, help="按 Filter ID 或标题关键词筛选")
    p_dash.add_argument("--assignee", default=None, help="按经办人账号/姓名/me 筛选")
    p_dash.add_argument("--details", action="store_true", help="同时拉取匹配的工单明细")
    p_dash.add_argument("--max-results", type=int, default=50)
    p_dash.set_defaults(func=cmd_dashboard)

    p_dlist = sub.add_parser("dashboards", help="列出所有已登记的 Jira 看板（含 CAR_PRO 专项看板）")
    p_dlist.set_defaults(func=cmd_dashboards)

    p_pre = sub.add_parser("presets", help="一键汇总常用车型/视角筛选器（CAR-STD 个人 / CAR-PRO 个人 / 我们组 CAR-PRO）")
    p_pre.add_argument("--only", default=None, help="仅查询指定 preset（car-std / car-pro / car-pro-group）")
    p_pre.add_argument("--details", action="store_true", help="同时附带工单明细列表")
    p_pre.add_argument("--max-results", type=int, default=100)
    p_pre.set_defaults(func=cmd_presets)

    p_iss = sub.add_parser("issues", help="按 Filter / preset 或只读 JQL 统计工单明细")
    p_iss.add_argument("--filter-id", default=DEFAULT_FILTER_ID)
    p_iss.add_argument("--preset", default=None, help="常用筛选器别名（car-std / car-pro / car-pro-group）")
    p_iss.add_argument("--jql", default=None)
    p_iss.add_argument("--assignee", default=None)
    p_iss.add_argument("--unresolved-only", action="store_true")
    p_iss.add_argument("--max-results", type=int, default=100)
    p_iss.set_defaults(func=cmd_issues)

    return ap


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8")
    ap = build_parser()
    argv = sys.argv[1:]
    if not argv or argv[0].startswith("-"):
        argv = ["dashboard", *argv]
    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
