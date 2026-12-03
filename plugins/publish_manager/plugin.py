"""Publish Manager Plugin for antigravity-feishu-bot."""
from __future__ import annotations

import asyncio
import importlib.util
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from plugin_base import BasePlugin
from lark_client import patch_interactive_card_sdk
from logger import log

_PLUGIN_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _PLUGIN_DIR.parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from tools.publish_manager import PublishApiError, PublishClient  # noqa: E402


def _load_local_cards_module():
    cards_path = _PLUGIN_DIR / "pub_cards.py"
    spec = importlib.util.spec_from_file_location("publish_manager_pub_cards", str(cards_path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


pub_cards = _load_local_cards_module()


class PublishManagerPlugin(BasePlugin):
    """Feishu interactive plugin for requesting and managing releases."""

    def initialize(self):
        self._wizard_drafts: Dict[str, Dict[str, Any]] = {}
        log.info(f"[Plugin:{self.plugin_id}] Publish Manager plugin initialized.")

    def _client(self) -> PublishClient:
        return PublishClient()

    async def _run_sync(self, fn, *args, **kwargs):
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(None, lambda: fn(*args, **kwargs))

    async def _patch_card(self, card_message_id: str, card: dict):
        if not card_message_id:
            return
        await self._run_sync(patch_interactive_card_sdk, card_message_id, card)

    # ------------------------------------------------------------------
    # Card data builders
    # ------------------------------------------------------------------
    async def _build_mine_view(
        self, mode: str = "mine", state_filter: str = "", notice: str = ""
    ) -> dict:
        client = self._client()
        acct = client.config.default_request_account
        data = await self._run_sync(client.get_history, 1, 30, mode, acct)
        items = data.get("items") or []
        if state_filter == "ACTIVE":
            items = [i for i in items if i.get("requestState") in ("NEW", "CONFIRMED", "PUBLISHING")]
        return pub_cards.build_mine_card(
            items=items,
            total=int(data.get("total") or len(items)),
            account=acct,
            mode=mode,
            state_filter=state_filter,
            notice=notice,
        )

    async def _build_manage_view(
        self, state_filter: str = "PENDING", notice: str = "", account: Optional[str] = None
    ) -> dict:
        client = self._client()
        manage_accounts = [
            name for name, cfg in client.config.accounts.items() if cfg.has_scope("manage")
        ]
        acct = account if (account and account in manage_accounts) else client.config.default_manage_account
        data = await self._run_sync(client.list_manage_requests, 1, 50, acct)
        items = data.get("items") or []
        if state_filter == "PENDING":
            items = [i for i in items if i.get("requestState") in ("NEW", "CONFIRMED", "PUBLISHING")]
        elif state_filter in ("NEW", "CONFIRMED", "PUBLISHING", "DONE", "CANCELLED"):
            items = [i for i in items if i.get("requestState") == state_filter]
        return pub_cards.build_manage_card(
            items=items,
            total=int(data.get("total") or len(items)),
            account=acct,
            state_filter=state_filter,
            notice=notice,
            manage_accounts=manage_accounts,
        )

    async def _build_projects_view(self, notice: str = "") -> dict:
        client = self._client()
        acct = client.config.default_request_account
        projects = await self._run_sync(client.list_projects, acct)
        return pub_cards.build_projects_card(projects=projects, account=acct, notice=notice)

    async def _start_wizard_view(self, chat_id: str, notice: str = "") -> dict:
        client = self._client()
        acct = client.config.default_request_account
        projects = await self._run_sync(client.list_projects, acct)
        draft = {
            "step": "project",
            "account": acct,
            "projects": projects,
            "notes": "",
        }
        self._wizard_drafts[chat_id] = draft
        return pub_cards.build_wizard_card(draft, notice=notice)

    # ------------------------------------------------------------------
    # Slash commands: /publish, /pub
    # ------------------------------------------------------------------
    async def on_command(
        self, command: str, args: str, chat_id: str, message_id: str, session_data: dict
    ) -> bool:
        if command.lower() not in ("/publish", "/pub"):
            return False

        parts = (args or "").strip().split()
        sub = parts[0].lower() if parts else "mine"

        try:
            if sub in ("help", "h", "?"):
                self.send_reply_card(message_id, pub_cards.build_help_card())
                return True

            if sub in ("mine", "list", "history", "panel"):
                card = await self._build_mine_view(mode="mine")
                self.send_reply_card(message_id, card)
                return True

            if sub in ("manage", "scm", "admin"):
                flt = parts[1].upper() if len(parts) > 1 else "PENDING"
                if flt not in ("PENDING", "NEW", "CONFIRMED", "ALL"):
                    flt = "PENDING"
                card = await self._build_manage_view(state_filter=flt)
                self.send_reply_card(message_id, card)
                return True

            if sub in ("projects", "proj"):
                card = await self._build_projects_view()
                self.send_reply_card(message_id, card)
                return True

            if sub in ("new", "apply", "create", "wizard"):
                card = await self._start_wizard_view(chat_id)
                self.send_reply_card(message_id, card)
                return True

            if sub == "confirm" and len(parts) >= 2 and parts[1].isdigit():
                rid = int(parts[1])
                client = self._client()
                res = await self._run_sync(client.confirm_request, rid)
                reviewer = res.get("reviewer") if isinstance(res, dict) else "-"
                card = await self._build_manage_view(
                    state_filter="PENDING",
                    notice=f"✅ 申请 #{rid} 已审批通过（审批人：{reviewer}）",
                )
                self.send_reply_card(message_id, card)
                return True

            if sub in ("release", "publish") and len(parts) >= 2 and parts[1].isdigit():
                rid = int(parts[1])
                # Always ask for explicit card confirmation before pushing real Gerrit tag!
                card = pub_cards.build_danger_confirm_card(
                    title=f"⚠️ 高危确认：正式发版 #{rid}",
                    warning_md=(
                        f"即将以 SCM 身份对发版申请 **#{rid}** 执行正式发版（`publish`）。\n\n"
                        "**⚠️ 风险提示**：该操作会向 Gerrit 推送真实注解 Tag 并触发下游 CI 构建发布，**无法撤回**！\n"
                        "请核对单号无误后点击下方按钮确认。"
                    ),
                    confirm_label=f"🔥 确认正式发版 #{rid}",
                    confirm_value={"action": "pub_publish_do", "id": rid, "state": "PENDING"},
                    cancel_value={"action": "pub_manage_filter", "state": "PENDING"},
                )
                self.send_reply_card(message_id, card)
                return True

            # Unknown subcommand -> show help card
            self.send_reply_card(message_id, pub_cards.build_help_card())
            return True

        except PublishApiError as e:
            self.send_reply_text(message_id, f"❌ 发版管理操作失败：{e}")
            return True
        except Exception as e:
            log.error(f"[PublishManager] command error: {e}", exc_info=True)
            self.send_reply_text(message_id, f"❌ 发版管理插件异常：{e}")
            return True

    # ------------------------------------------------------------------
    # Interactive card actions
    # ------------------------------------------------------------------
    async def on_card_action(
        self, action: str, value: dict, chat_id: str, card_message_id: str
    ) -> bool:
        if not action.startswith("pub_"):
            return False

        try:
            # Top navigation tabs
            if action == "pub_tab":
                tab = value.get("tab", "mine")
                if tab == "mine":
                    card = await self._build_mine_view()
                elif tab == "manage":
                    card = await self._build_manage_view(state_filter="PENDING")
                elif tab == "projects":
                    card = await self._build_projects_view()
                elif tab == "wizard":
                    card = await self._start_wizard_view(chat_id)
                else:
                    card = pub_cards.build_help_card()
                await self._patch_card(card_message_id, card)
                return True

            if action == "pub_mine_filter":
                mode = value.get("mode", "mine")
                state = value.get("state", "")
                card = await self._build_mine_view(mode=mode, state_filter=state)
                await self._patch_card(card_message_id, card)
                return True

            if action == "pub_manage_filter":
                state = value.get("state", "PENDING")
                acct = value.get("account")
                card = await self._build_manage_view(state_filter=state, account=acct)
                await self._patch_card(card_message_id, card)
                return True

            # Withdraw own NEW request (2-step)
            if action == "pub_cancel_mine_ask":
                rid = int(value["id"])
                summary = value.get("summary") or f"#{rid}"
                card = pub_cards.build_danger_confirm_card(
                    title=f"↩️ 确认撤回申请 #{rid}",
                    warning_md=f"确定要撤回自己提交的发版申请吗？\n\n> {summary}\n\n撤回后可重新提交相同版本。",
                    confirm_label=f"确认撤回 #{rid}",
                    confirm_value={"action": "pub_cancel_mine_do", "id": rid},
                    cancel_value={"action": "pub_mine_filter", "mode": "mine", "state": ""},
                )
                await self._patch_card(card_message_id, card)
                return True

            if action == "pub_cancel_mine_do":
                rid = int(value["id"])
                client = self._client()
                await self._run_sync(client.cancel_my_request, rid)
                card = await self._build_mine_view(notice=f"✅ 已成功撤回申请 #{rid}")
                await self._patch_card(card_message_id, card)
                return True

            # SCM confirm (NEW -> CONFIRMED)
            if action == "pub_confirm":
                rid = int(value["id"])
                state = value.get("state", "PENDING")
                acct = value.get("account")
                client = self._client()
                res = await self._run_sync(client.confirm_request, rid, acct)
                reviewer = res.get("reviewer") if isinstance(res, dict) else "-"
                card = await self._build_manage_view(
                    state_filter=state,
                    account=acct,
                    notice=f"✅ 申请 #{rid} 已审批通过（审批人：{reviewer}），已飞书通知提交人。",
                )
                await self._patch_card(card_message_id, card)
                return True

            # SCM reject/cancel (2-step)
            if action == "pub_reject_ask":
                rid = int(value["id"])
                summary = value.get("summary") or f"#{rid}"
                state = value.get("state", "PENDING")
                acct = value.get("account")
                card = pub_cards.build_danger_confirm_card(
                    title=f"❌ 确认驳回/取消 #{rid}",
                    warning_md=f"确定要以 SCM 身份（`{acct or '默认SCM'}`）驳回/取消该发版申请吗？\n\n> {summary}\n\n操作后状态变为 `CANCELLED` 并通过飞书通知提交人。",
                    confirm_label=f"确认驳回 #{rid}",
                    confirm_value={"action": "pub_reject_do", "id": rid, "state": state, "account": acct},
                    cancel_value={"action": "pub_manage_filter", "state": state, "account": acct},
                )
                await self._patch_card(card_message_id, card)
                return True

            if action == "pub_reject_do":
                rid = int(value["id"])
                state = value.get("state", "PENDING")
                acct = value.get("account")
                client = self._client()
                await self._run_sync(client.reject_request, rid, acct)
                card = await self._build_manage_view(
                    state_filter=state,
                    account=acct,
                    notice=f"✅ 申请 #{rid} 已驳回/取消。",
                )
                await self._patch_card(card_message_id, card)
                return True

            # SCM publish (2-step irreversible!)
            if action == "pub_publish_ask":
                rid = int(value["id"])
                summary = value.get("summary") or f"#{rid}"
                state = value.get("state", "PENDING")
                acct = value.get("account")
                card = pub_cards.build_danger_confirm_card(
                    title=f"🔥 高危二次确认：正式发版 #{rid}",
                    warning_md=(
                        f"即将以 SCM 身份（`{acct or '默认SCM'}`）对以下申请执行 **正式发版 (`publish`)**：\n\n"
                        f"> {summary}\n\n"
                        "**⚠️ 警告**：该操作会向 Gerrit 推送真实注解 Tag 并触发下游 CI 构建发布，**不可撤回**！"
                    ),
                    confirm_label=f"🔥 确认推送 Tag 并正式发版 #{rid}",
                    confirm_value={"action": "pub_publish_do", "id": rid, "state": state, "account": acct},
                    cancel_value={"action": "pub_manage_filter", "state": state, "account": acct},
                )
                await self._patch_card(card_message_id, card)
                return True

            if action == "pub_publish_do":
                rid = int(value["id"])
                state = value.get("state", "PENDING")
                acct = value.get("account")
                client = self._client()
                res = await self._run_sync(client.publish_request, rid, acct)
                tag = res.get("tag", "-") if isinstance(res, dict) else "-"
                publisher = res.get("publisher", "-") if isinstance(res, dict) else "-"
                card = await self._build_manage_view(
                    state_filter=state,
                    account=acct,
                    notice=f"🚀 申请 #{rid} 正式发版成功！Tag: `{tag}`（发版人：{publisher}）",
                )
                await self._patch_card(card_message_id, card)
                return True

            # ----------------------------------------------------------
            # Interactive release application wizard
            # ----------------------------------------------------------
            if action == "pub_wiz_reset":
                card = await self._start_wizard_view(chat_id, notice="已重置发版申请向导。")
                await self._patch_card(card_message_id, card)
                return True

            if action == "pub_wiz_project":
                project = str(value.get("project") or "")
                client = self._client()
                acct = client.config.default_request_account
                branches = await self._run_sync(client.list_branches, project, acct)
                draft = {
                    "step": "branch",
                    "account": acct,
                    "project": project,
                    "branches": branches,
                    "notes": "",
                }
                self._wizard_drafts[chat_id] = draft
                await self._patch_card(card_message_id, pub_cards.build_wizard_card(draft))
                return True

            if action == "pub_wiz_branch":
                draft = self._wizard_drafts.get(chat_id)
                if not draft or not draft.get("project"):
                    card = await self._start_wizard_view(chat_id, notice="向导会话已过期，请重新选择项目。")
                    await self._patch_card(card_message_id, card)
                    return True
                branch = str(value.get("branch") or "")
                client = self._client()
                types = await self._run_sync(
                    client.list_publish_types, draft["project"], branch, draft["account"]
                )
                draft.update({"branch": branch, "types": types, "step": "type"})
                await self._patch_card(card_message_id, pub_cards.build_wizard_card(draft))
                return True

            if action == "pub_wiz_type":
                draft = self._wizard_drafts.get(chat_id)
                if not draft or not draft.get("branch"):
                    card = await self._start_wizard_view(chat_id, notice="向导会话已过期，请重新选择。")
                    await self._patch_card(card_message_id, card)
                    return True
                ptype = str(value.get("type") or "")
                client = self._client()
                variants = await self._run_sync(
                    client.list_publish_variants,
                    draft["project"],
                    draft["branch"],
                    ptype,
                    draft["account"],
                )
                draft["type"] = ptype
                if variants:
                    draft.update({"is_apk": True, "variants": variants, "step": "variant"})
                else:
                    ver = await self._run_sync(
                        client.get_next_version,
                        draft["project"],
                        draft["branch"],
                        ptype,
                        "",
                        draft["account"],
                    )
                    draft.update({
                        "is_apk": False,
                        "variant": None,
                        "target_repo": None,
                        "target_branches": [],
                        "predicted_version": ver,
                        "step": "confirm",
                    })
                await self._patch_card(card_message_id, pub_cards.build_wizard_card(draft))
                return True

            if action == "pub_wiz_variant":
                draft = self._wizard_drafts.get(chat_id)
                if not draft or not draft.get("type"):
                    card = await self._start_wizard_view(chat_id, notice="向导会话已过期，请重新选择。")
                    await self._patch_card(card_message_id, card)
                    return True
                variant = str(value.get("variant") or "")
                client = self._client()
                targets = await self._run_sync(client.get_publish_targets, variant, draft["account"])
                ver = await self._run_sync(
                    client.get_next_version,
                    draft["project"],
                    draft["branch"],
                    draft["type"],
                    variant,
                    draft["account"],
                )
                draft["variant"] = variant
                draft["predicted_version"] = ver
                if targets.get("bound"):
                    draft.update({
                        "target_repo": targets.get("repo"),
                        "available_targets": targets.get("branches") or [],
                        "target_branches": [],
                        "step": "targets",
                    })
                else:
                    draft.update({
                        "target_repo": None,
                        "available_targets": [],
                        "target_branches": [],
                        "step": "confirm",
                    })
                await self._patch_card(card_message_id, pub_cards.build_wizard_card(draft))
                return True

            if action == "pub_wiz_toggle_target":
                draft = self._wizard_drafts.get(chat_id)
                if not draft:
                    card = await self._start_wizard_view(chat_id, notice="向导会话已过期，请重新选择。")
                    await self._patch_card(card_message_id, card)
                    return True
                bname = str(value.get("branch") or "")
                cur: List[str] = list(draft.get("target_branches") or [])
                if bname in cur:
                    cur.remove(bname)
                elif bname:
                    cur.append(bname)
                draft["target_branches"] = cur
                await self._patch_card(card_message_id, pub_cards.build_wizard_card(draft))
                return True

            if action == "pub_wiz_review":
                draft = self._wizard_drafts.get(chat_id)
                if not draft:
                    card = await self._start_wizard_view(chat_id, notice="向导会话已过期，请重新选择。")
                    await self._patch_card(card_message_id, card)
                    return True
                if draft.get("target_repo") and not draft.get("target_branches"):
                    await self._patch_card(
                        card_message_id,
                        pub_cards.build_wizard_card(draft, notice="⚠️ 该车型绑定了目标仓库，请至少选择 1 个目标分支！"),
                    )
                    return True
                draft["step"] = "confirm"
                await self._patch_card(card_message_id, pub_cards.build_wizard_card(draft))
                return True

            if action == "pub_wiz_submit":
                draft = self._wizard_drafts.get(chat_id)
                if not draft or not draft.get("project"):
                    card = await self._start_wizard_view(chat_id, notice="向导会话已过期，请重新选择。")
                    await self._patch_card(card_message_id, card)
                    return True
                client = self._client()
                res = await self._run_sync(
                    client.submit_release,
                    draft["project"],
                    draft["branch"],
                    draft["type"],
                    draft.get("variant"),
                    draft.get("target_branches") or None,
                    draft.get("notes") or "",
                    draft["account"],
                    True,
                )
                ver = res.get("version", draft.get("predicted_version", "-"))
                self._wizard_drafts.pop(chat_id, None)
                card = await self._build_mine_view(
                    mode="mine",
                    notice=f"🎉 发版申请已提交成功！{draft['project']}@{draft['branch']} 分配版本号：**v{ver}**（状态 NEW，待 SCM 审批）",
                )
                await self._patch_card(card_message_id, card)
                return True

            return False

        except PublishApiError as e:
            err_card = await self._build_mine_view(notice=f"❌ 操作失败：{e}")
            await self._patch_card(card_message_id, err_card)
            return True
        except Exception as e:
            log.error(f"[PublishManager] card action '{action}' error: {e}", exc_info=True)
            self.send_text(chat_id, f"❌ 发版管理操作异常：{e}")
            return True
