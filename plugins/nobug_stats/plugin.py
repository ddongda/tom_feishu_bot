"""NoBug Jira Statistics Plugin (/nobug) for antigravity-feishu-bot."""
from __future__ import annotations

import asyncio
import concurrent.futures
import importlib.util
import sys
import time
from pathlib import Path
from typing import Any, Dict, List

from plugin_base import BasePlugin
from lark_client import patch_interactive_card_sdk
from logger import log

_PLUGIN_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _PLUGIN_DIR.parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from tools.jira_stats import (  # noqa: E402
    PRESET_FILTERS,
    ReadOnlyJiraClient,
    _fetch_preset_item,
    _format_issue_list,
    load_jira_config,
)


def _load_local_cards():
    path = _PLUGIN_DIR / "nobug_cards.py"
    spec = importlib.util.spec_from_file_location("nobug_stats_nobug_cards", str(path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


nobug_cards = _load_local_cards()

_CACHE_TTL_SECONDS = 60.0

# Known group member aliases (Chinese name / short name -> Jira username)
_MEMBER_ALIASES: Dict[str, str] = {
    "研发成员": "dev_user",
    "dev_user": "dev_user",
    "dev_user": "dev_user",
    "成员A": "member_a",
    "member_a": "member_a",
    "团队负责人": "scm_lead",
    "scm_lead": "scm_lead",
    "scm_lead": "scm_lead",
    "成员B": "member_b",
    "member_b": "member_b",
    "成员C": "member_c",
    "member_c": "member_c",
    "member_c": "member_c",
    "成员D": "member_d",
    "member_d": "member_d",
    "成员E": "member_e",
    "member_e": "member_e",
    "成员F": "member_f",
    "member_f": "member_f",
    "成员G": "member_g",
    "member_g": "member_g",
}


class NoBugStatsPlugin(BasePlugin):
    """Zero-token Feishu plugin for personal & Li Peng group Jira Bug stats and verification checks."""

    def initialize(self):
        self._cache: Dict[str, Any] = {"ts": 0.0, "data": None}
        self._person_cache: Dict[str, Dict[str, Any]] = {}
        log.info(f"[Plugin:{self.plugin_id}] NoBug Jira Stats plugin initialized.")

    def _fetch_snapshot_sync(self, force_refresh: bool = False) -> Dict[str, Any]:
        now = time.time()
        if not force_refresh and self._cache["data"] and (now - self._cache["ts"] < _CACHE_TTL_SECONDS):
            return self._cache["data"]

        base_url, token = load_jira_config()
        client = ReadOnlyJiraClient(base_url, token)

        def _fetch_me_verify() -> List[Dict[str, str]]:
            jql = (
                'project in (PROJPRO, PROJSTD) AND assignee = currentUser() '
                'AND status in ("Pre-release", "Verified", "challenge") '
                'ORDER BY updated DESC'
            )
            try:
                res = client.search_issues(jql, max_results=50)
                return _format_issue_list(res)
            except Exception as e:
                log.warning(f"[NoBugStats] me_verify query warning: {e}")
                return []

        def _fetch_myself() -> str:
            try:
                me = client.get_json("/rest/api/2/myself")
                if isinstance(me, dict):
                    return str(me.get("displayName") or me.get("name") or "-")
            except Exception:
                pass
            return "-"

        with concurrent.futures.ThreadPoolExecutor(max_workers=5) as ex:
            f_8295 = ex.submit(_fetch_preset_item, client, "car-std", PRESET_FILTERS["car-std"], include_details=True, max_results=100)
            f_8797 = ex.submit(_fetch_preset_item, client, "car-pro", PRESET_FILTERS["car-pro"], include_details=True, max_results=100)
            f_group = ex.submit(_fetch_preset_item, client, "car-pro-group", PRESET_FILTERS["car-pro-group"], include_details=True, max_results=200)
            f_verify = ex.submit(_fetch_me_verify)
            f_me = ex.submit(_fetch_myself)

            snapshot = {
                "base_url": base_url,
                "user_display": f_me.result(),
                "b31_8295": f_8295.result(),
                "b31_8797": f_8797.result(),
                "b31_group": f_group.result(),
                "me_verify": f_verify.result(),
            }

        self._cache = {"ts": now, "data": snapshot}
        return snapshot

    async def _get_snapshot(self, force_refresh: bool = False) -> Dict[str, Any]:
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(None, lambda: self._fetch_snapshot_sync(force_refresh))

    def _fetch_person_sync(self, raw_query: str, force_refresh: bool = False) -> Dict[str, Any]:
        q = raw_query.strip()
        cache_key = q.lower()
        now = time.time()
        cached = self._person_cache.get(cache_key)
        if not force_refresh and cached and (now - cached["ts"] < _CACHE_TTL_SECONDS):
            return cached["data"]

        base_url, token = load_jira_config()
        client = ReadOnlyJiraClient(base_url, token)

        # Resolve Jira username & displayName
        resolved_user = _MEMBER_ALIASES.get(q) or _MEMBER_ALIASES.get(q.lower()) or ""
        display_name = q
        try:
            import urllib.parse
            search_kw = resolved_user or q
            users = client.get_json(f"/rest/api/2/user/search?username={urllib.parse.quote(search_kw)}")
            if isinstance(users, list) and users:
                picked = None
                for u in users:
                    if str(u.get("name", "")).lower() == search_kw.lower():
                        picked = u
                        break
                picked = picked or users[0]
                resolved_user = str(picked.get("name") or search_kw)
                display_name = str(picked.get("displayName") or resolved_user)
        except Exception as e:
            log.warning(f"[NoBugStats] user search warning for '{q}': {e}")

        if not resolved_user:
            resolved_user = q

        # Query all active / verification / challenge issues for this user in PROJPRO & PROJSTD
        jql = (
            f'project in (PROJPRO, PROJSTD) AND assignee = "{resolved_user}" '
            f'AND (resolution = Unresolved OR status in ("Pre-release", "Verified", "challenge")) '
            f'ORDER BY updated DESC'
        )
        sres = client.search_issues(jql, max_results=200)
        issues = _format_issue_list(sres)
        by_status: Dict[str, int] = {}
        for it in issues:
            st = it.get("status") or "-"
            by_status[st] = by_status.get(st, 0) + 1
            if display_name == q and it.get("assignee"):
                display_name = it["assignee"]

        data = {
            "base_url": base_url,
            "query": q,
            "username": resolved_user,
            "display_name": display_name,
            "total": int(sres.get("total", len(issues))),
            "by_status": by_status,
            "issues": issues,
        }
        self._person_cache[cache_key] = {"ts": now, "data": data}
        return data

    async def _get_person_data(self, raw_query: str, force_refresh: bool = False) -> Dict[str, Any]:
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(None, lambda: self._fetch_person_sync(raw_query, force_refresh))

    def _render_tab(self, snapshot: Dict[str, Any], tab: str, flt: str = "", page: int = 1) -> dict:
        if tab == "group":
            return nobug_cards.build_group_detail_card(snapshot, flt=flt or "ACTIVE", page=page)
        if tab == "me":
            return nobug_cards.build_me_detail_card(snapshot, flt=flt or "ALL", page=page)
        if tab == "verify":
            return nobug_cards.build_verify_card(snapshot, flt=flt or "ALL", page=page)
        return nobug_cards.build_overview_card(snapshot)

    async def on_command(
        self, command: str, args: str, chat_id: str, message_id: str, session_data: dict
    ) -> bool:
        if command.lower() != "/nobug":
            return False

        raw_arg = (args or "").strip()
        sub = raw_arg.split()[0].lower() if raw_arg else "overview"
        tab_map = {
            "overview": "overview",
            "all": "overview",
            "group": "group",
            "team": "group",
            "lp": "group",
            "me": "me",
            "mine": "me",
            "verify": "verify",
            "check": "verify",
            "refresh": "overview",
            "reload": "overview",
        }

        try:
            if raw_arg and sub not in tab_map:
                # /nobug <人名或域账号>, e.g. /nobug member_a or /nobug 成员A
                person_data = await self._get_person_data(raw_arg, force_refresh=False)
                card = nobug_cards.build_person_detail_card(person_data, flt="ACTIVE", page=1)
                self.send_reply_card(message_id, card)
                return True

            tab = tab_map.get(sub, "overview")
            force = sub in ("refresh", "reload")
            snapshot = await self._get_snapshot(force_refresh=force)
            card = self._render_tab(snapshot, tab=tab, page=1)
            self.send_reply_card(message_id, card)
            return True
        except Exception as e:
            log.error(f"[NoBugStats] /nobug error: {e}", exc_info=True)
            self.send_reply_text(message_id, f"❌ `/nobug` 查询 Jira 失败：{e}")
            return True

    async def on_card_action(
        self, action: str, value: dict, chat_id: str, card_message_id: str
    ) -> bool:
        if not action.startswith("nobug_"):
            return False

        try:
            tab = str(value.get("tab") or "overview")
            flt = str(value.get("flt") or "")
            page = int(value.get("page") or 1)
            query = str(value.get("query") or "")
            force = action == "nobug_refresh"

            if tab == "person" and query:
                person_data = await self._get_person_data(query, force_refresh=force)
                card = nobug_cards.build_person_detail_card(person_data, flt=flt or "ACTIVE", page=page)
            else:
                snapshot = await self._get_snapshot(force_refresh=force)
                card = self._render_tab(snapshot, tab=tab, flt=flt, page=page)

            loop = asyncio.get_running_loop()
            await loop.run_in_executor(None, lambda: patch_interactive_card_sdk(card_message_id, card))
            return True
        except Exception as e:
            log.error(f"[NoBugStats] card action '{action}' error: {e}", exc_info=True)
            self.send_text(chat_id, f"❌ `/nobug` 卡片刷新失败：{e}")
            return True
