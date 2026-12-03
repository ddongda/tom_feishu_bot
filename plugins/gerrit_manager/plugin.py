"""Gerrit Manager Plugin for antigravity-feishu-bot."""
from __future__ import annotations

import asyncio
import importlib.util
import sys
from pathlib import Path
from typing import Optional

from plugin_base import BasePlugin
from lark_client import patch_interactive_card_sdk
from logger import log

_PLUGIN_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _PLUGIN_DIR.parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from tools.gerrit_manager import GerritApiError, GerritClient, parse_change_id  # noqa: E402


def _load_local_cards_module():
    cards_path = _PLUGIN_DIR / "gerrit_cards.py"
    spec = importlib.util.spec_from_file_location("gerrit_manager_gerrit_cards", str(cards_path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


gerrit_cards = _load_local_cards_module()


class GerritManagerPlugin(BasePlugin):
    """Feishu interactive plugin for Gerrit repos, Change inspection, Code Review, and Submit."""

    def initialize(self):
        log.info(f"[Plugin:{self.plugin_id}] Gerrit Manager plugin initialized.")

    def _client(self) -> GerritClient:
        return GerritClient()

    async def _run_sync(self, fn, *args, **kwargs):
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(None, lambda: fn(*args, **kwargs))

    async def _patch_card(self, card_message_id: str, card: dict):
        if not card_message_id:
            return
        await self._run_sync(patch_interactive_card_sdk, card_message_id, card)

    # ------------------------------------------------------------------
    # View builders
    # ------------------------------------------------------------------
    async def _build_changes_view(
        self, tab: str = "incoming", custom_query: str = "", notice: str = ""
    ) -> dict:
        client = self._client()
        acct = client.config.default_account
        if custom_query:
            q = custom_query
            title = f"🔍 Gerrit · 搜索结果"
        elif tab == "mine":
            q = "status:open owner:self"
            title = "👤 Gerrit · 我的提交 (Open)"
        else:
            q = "status:open reviewer:self -owner:self"
            title = "📥 Gerrit · 待我评审 (Open)"

        changes = await self._run_sync(client.list_changes, q, 15, acct)
        return gerrit_cards.build_changes_list_card(
            changes=changes,
            tab=tab,
            title=title,
            account=acct,
            base_url=client.config.base_url,
            notice=notice,
        )

    async def _build_projects_view(self, query: str = "", notice: str = "") -> dict:
        client = self._client()
        acct = client.config.default_account
        projects = await self._run_sync(client.list_projects, query, 30, acct)
        return gerrit_cards.build_projects_card(
            projects=projects, query=query, account=acct, notice=notice
        )

    async def _build_detail_view(
        self, change_ref: str, with_diff: bool = False, notice: str = ""
    ) -> dict:
        client = self._client()
        acct = client.config.default_account
        detail = await self._run_sync(client.get_change_detail, change_ref, acct)
        submit_status = client.check_submit_readiness(detail)
        diff_preview = ""
        if with_diff:
            diff_obj = await self._run_sync(client.get_unified_diff, change_ref, "", 120, False, acct)
            diff_preview = diff_obj.get("diff") or "（无代码改动）"
        return gerrit_cards.build_change_detail_card(
            detail=detail,
            submit_status=submit_status,
            account=acct,
            base_url=client.config.base_url,
            diff_preview=diff_preview,
            notice=notice,
        )

    # ------------------------------------------------------------------
    # Slash commands: /gerrit, /cr
    # ------------------------------------------------------------------
    async def on_command(
        self, command: str, args: str, chat_id: str, message_id: str, session_data: dict
    ) -> bool:
        if command.lower() not in ("/gerrit", "/cr"):
            return False

        raw_args = (args or "").strip()
        parts = raw_args.split()
        sub = parts[0].lower() if parts else "incoming"

        try:
            # Direct shortcut: /cr 10086 or /cr https://gerrit.../+/10086
            if parts and (parts[0].isdigit() or "gerrit" in parts[0].lower() or "/+/" in parts[0]):
                card = await self._build_detail_view(parts[0], with_diff=False)
                self.send_reply_card(message_id, card)
                return True

            if sub in ("help", "h", "?"):
                self.send_reply_card(message_id, gerrit_cards.build_help_card())
                return True

            if sub in ("incoming", "list", "panel", "review"):
                card = await self._build_changes_view(tab="incoming")
                self.send_reply_card(message_id, card)
                return True

            if sub in ("mine", "my"):
                card = await self._build_changes_view(tab="mine")
                self.send_reply_card(message_id, card)
                return True

            if sub in ("projects", "repos", "repo"):
                q = " ".join(parts[1:]).strip()
                card = await self._build_projects_view(query=q)
                self.send_reply_card(message_id, card)
                return True

            if sub in ("search", "q") and len(parts) >= 2:
                q = raw_args.split(None, 1)[1].strip()
                card = await self._build_changes_view(tab="incoming", custom_query=q, notice=f"查询条件：`{q}`")
                self.send_reply_card(message_id, card)
                return True

            if sub == "detail" and len(parts) >= 2:
                card = await self._build_detail_view(parts[1], with_diff=False)
                self.send_reply_card(message_id, card)
                return True

            if sub == "diff" and len(parts) >= 2:
                card = await self._build_detail_view(parts[1], with_diff=True)
                self.send_reply_card(message_id, card)
                return True

            if sub == "rebase" and len(parts) >= 2:
                cid = parse_change_id(parts[1])
                client = self._client()
                detail = await self._run_sync(client.get_change_detail, cid)
                summary = f"#{cid} {detail.get('project')}@{detail.get('branch')} — {detail.get('subject')}"
                card = gerrit_cards.build_danger_confirm_card(
                    title=f"🔄 确认在线 Rebase #{cid}",
                    warning_md=(
                        f"即将对以下 Change 执行 **在线 Rebase** 到目标分支最新提交：\n\n> {summary}\n\n"
                        "**提示**：Rebase 会生成新的 Patchset，可能导致现有 `Verified` / `Code-Review` 投票重置并重新触发 CI。"
                    ),
                    confirm_label=f"🔄 确认 Rebase #{cid}",
                    confirm_value={"action": "gerrit_rebase_do", "change": cid},
                    cancel_value={"action": "gerrit_detail", "change": cid},
                )
                self.send_reply_card(message_id, card)
                return True

            if sub == "submit" and len(parts) >= 2:
                cid = parse_change_id(parts[1])
                client = self._client()
                detail = await self._run_sync(client.get_change_detail, cid)
                can_submit, reason = client.check_submit_readiness(detail)
                if not can_submit:
                    card = await self._build_detail_view(cid, notice=f"⚠️ 当前无法合入：{reason}")
                    self.send_reply_card(message_id, card)
                    return True
                summary = f"#{cid} {detail.get('project')}@{detail.get('branch')} — {detail.get('subject')}"
                card = gerrit_cards.build_danger_confirm_card(
                    title=f"🔥 高危二次确认：合入代码 #{cid}",
                    warning_md=(
                        f"即将对以下 Change 执行 **Submit 合入代码**：\n\n> {summary}\n\n"
                        "**⚠️ 警告**：合入后将直接并入目标分支，**不可撤回**！请确认无误后点击下方按钮。"
                    ),
                    confirm_label=f"🔥 确认合入 #{cid}",
                    confirm_value={"action": "gerrit_submit_do", "change": cid},
                    cancel_value={"action": "gerrit_detail", "change": cid},
                )
                self.send_reply_card(message_id, card)
                return True

            self.send_reply_card(message_id, gerrit_cards.build_help_card())
            return True

        except GerritApiError as e:
            self.send_reply_text(message_id, f"❌ Gerrit 操作失败：{e}")
            return True
        except Exception as e:
            log.error(f"[GerritManager] command error: {e}", exc_info=True)
            self.send_reply_text(message_id, f"❌ Gerrit 插件异常：{e}")
            return True

    # ------------------------------------------------------------------
    # Interactive card actions
    # ------------------------------------------------------------------
    async def on_card_action(
        self, action: str, value: dict, chat_id: str, card_message_id: str
    ) -> bool:
        if not action.startswith("gerrit_"):
            return False

        try:
            if action == "gerrit_tab":
                tab = value.get("tab", "incoming")
                if tab in ("incoming", "mine"):
                    card = await self._build_changes_view(tab=tab)
                elif tab == "projects":
                    card = await self._build_projects_view()
                else:
                    card = gerrit_cards.build_help_card()
                await self._patch_card(card_message_id, card)
                return True

            if action == "gerrit_detail":
                cid = str(value.get("change") or "")
                card = await self._build_detail_view(cid, with_diff=False)
                await self._patch_card(card_message_id, card)
                return True

            if action == "gerrit_diff":
                cid = str(value.get("change") or "")
                card = await self._build_detail_view(cid, with_diff=True)
                await self._patch_card(card_message_id, card)
                return True

            if action == "gerrit_review_ask":
                cid = str(value.get("change") or "")
                score = int(value.get("score", 0))
                summary = value.get("summary") or f"#{cid}"
                sign = f"+{score}" if score > 0 else str(score)
                card = gerrit_cards.build_danger_confirm_card(
                    title=f"📝 确认提交 Code-Review {sign}",
                    warning_md=f"确定对以下 Change 提交 **`Code-Review {sign}`** 评分吗？\n\n> {summary}",
                    confirm_label=f"确认打分 Code-Review {sign}",
                    confirm_value={"action": "gerrit_review_do", "change": cid, "score": score},
                    cancel_value={"action": "gerrit_detail", "change": cid},
                )
                await self._patch_card(card_message_id, card)
                return True

            if action == "gerrit_review_do":
                cid = str(value.get("change") or "")
                score = int(value.get("score", 0))
                sign = f"+{score}" if score > 0 else str(score)
                client = self._client()
                await self._run_sync(
                    client.post_review,
                    cid,
                    f"Code-Review {sign} via Feishu Bot",
                    score,
                )
                card = await self._build_detail_view(
                    cid, with_diff=False, notice=f"✅ 已成功提交 `Code-Review {sign}`！"
                )
                await self._patch_card(card_message_id, card)
                return True

            if action == "gerrit_rebase_ask":
                cid = str(value.get("change") or "")
                summary = value.get("summary") or f"#{cid}"
                card = gerrit_cards.build_danger_confirm_card(
                    title=f"🔄 确认在线 Rebase #{cid}",
                    warning_md=(
                        f"即将对以下 Change 执行 **在线 Rebase** 到目标分支最新提交：\n\n> {summary}\n\n"
                        "**提示**：Rebase 会生成新的 Patchset，可能导致现有 `Verified` / `Code-Review` 投票重置并重新触发 CI。"
                    ),
                    confirm_label=f"🔄 确认 Rebase #{cid}",
                    confirm_value={"action": "gerrit_rebase_do", "change": cid},
                    cancel_value={"action": "gerrit_detail", "change": cid},
                )
                await self._patch_card(card_message_id, card)
                return True

            if action == "gerrit_rebase_do":
                cid = str(value.get("change") or "")
                client = self._client()
                try:
                    await self._run_sync(client.rebase_change, cid)
                    notice = f"✅ Change #{cid} 在线 Rebase 成功！已生成新 Patchset，请确认 CI 与评审状态后再合入。"
                except GerritApiError as e:
                    err_low = str(e).lower()
                    if "already up to date" in err_low:
                        notice = f"ℹ️ Change #{cid} 已经基于目标分支最新提交，无需 Rebase。"
                    elif e.status_code == 409 or "conflict" in err_low:
                        notice = (
                            f"⚠️ Change #{cid} 在线 Rebase 失败（存在代码行级冲突，无法自动合并）：{e}\n"
                            "👉 请在本地执行 `git pull --rebase` 手动解决冲突后重新 `git push`。"
                        )
                    else:
                        notice = f"❌ Rebase 失败：{e}"
                card = await self._build_detail_view(cid, with_diff=False, notice=notice)
                await self._patch_card(card_message_id, card)
                return True

            if action == "gerrit_submit_ask":
                cid = str(value.get("change") or "")
                summary = value.get("summary") or f"#{cid}"
                card = gerrit_cards.build_danger_confirm_card(
                    title=f"🔥 高危二次确认：合入代码 #{cid}",
                    warning_md=(
                        f"即将对以下 Change 执行 **Submit 合入代码**：\n\n> {summary}\n\n"
                        "**⚠️ 警告**：合入后将直接并入目标分支，**不可撤回**！请确认无误后点击下方按钮。"
                    ),
                    confirm_label=f"🔥 确认合入代码 #{cid}",
                    confirm_value={"action": "gerrit_submit_do", "change": cid},
                    cancel_value={"action": "gerrit_detail", "change": cid},
                )
                await self._patch_card(card_message_id, card)
                return True

            if action == "gerrit_submit_do":
                cid = str(value.get("change") or "")
                client = self._client()
                try:
                    await self._run_sync(client.submit_change, cid)
                    card = await self._build_detail_view(
                        cid, with_diff=False, notice=f"🎉 Change #{cid} 已成功合入 (MERGED)！"
                    )
                    await self._patch_card(card_message_id, card)
                    return True
                except GerritApiError as e:
                    err_low = str(e).lower()
                    if e.status_code == 409 or any(k in err_low for k in ("conflict", "rebase", "merge", "path conflict")):
                        card = gerrit_cards.build_danger_confirm_card(
                            title=f"⚠️ 合入冲突 / 需先 Rebase (#{cid})",
                            warning_md=(
                                f"Change **#{cid}** 合入时发生合并/顺序冲突，系统**未自动执行 Rebase**：\n\n"
                                f"> {e}\n\n"
                                "你可以点击下方按钮尝试 **在线 Rebase**（注意：会生成新 Patchset 并可能触发重新编译；"
                                "若存在代码行级冲突，仍需在本地手动解冲突后重推）。"
                            ),
                            confirm_label=f"🔄 尝试在线 Rebase #{cid}",
                            confirm_value={"action": "gerrit_rebase_do", "change": cid},
                            cancel_value={"action": "gerrit_detail", "change": cid},
                        )
                        await self._patch_card(card_message_id, card)
                        return True
                    raise

            return False

        except GerritApiError as e:
            cid = str(value.get("change") or "")
            if cid:
                try:
                    err_card = await self._build_detail_view(cid, notice=f"❌ 操作失败：{e}")
                    await self._patch_card(card_message_id, err_card)
                    return True
                except Exception:
                    pass
            self.send_text(chat_id, f"❌ Gerrit 操作失败：{e}")
            return True
        except Exception as e:
            log.error(f"[GerritManager] card action '{action}' error: {e}", exc_info=True)
            self.send_text(chat_id, f"❌ Gerrit 操作异常：{e}")
            return True
