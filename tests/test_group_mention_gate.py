"""Unit tests for group chat @mention gate in handlers/events.py."""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from handlers.events import _should_process_group_message


def _make_mention(key: str, open_id: str, user_id: str = ""):
    return SimpleNamespace(key=key, id=SimpleNamespace(open_id=open_id, user_id=user_id))


class TestGroupMentionGate(unittest.TestCase):
    BOT_ID = "ou_bot_123456"

    def test_non_mention_chatter_is_ignored(self):
        raw = json.dumps({"text": "大家中午吃什么"}, ensure_ascii=False)
        ok, _ = _should_process_group_message("text", raw, [], bot_open_id=self.BOT_ID)
        self.assertFalse(ok)

    def test_mention_other_human_is_ignored(self):
        raw = json.dumps({"text": "@_user_1 帮我看下这个单子"}, ensure_ascii=False)
        mentions = [_make_mention("@_user_1", "ou_other_human", user_id="u_001")]
        ok, _ = _should_process_group_message("text", raw, mentions, bot_open_id=self.BOT_ID)
        self.assertFalse(ok)

    def test_mention_all_is_ignored(self):
        raw = json.dumps({"text": "@_all 下午三点开会"}, ensure_ascii=False)
        mentions = [_make_mention("@_all", "all")]
        ok, _ = _should_process_group_message("text", raw, mentions, bot_open_id=self.BOT_ID)
        self.assertFalse(ok)

    def test_mention_bot_allowed_and_strips_placeholder(self):
        raw = json.dumps({"text": "@_user_1 /pub manage"}, ensure_ascii=False)
        mentions = [_make_mention("@_user_1", self.BOT_ID)]
        ok, cleaned = _should_process_group_message("text", raw, mentions, bot_open_id=self.BOT_ID)
        self.assertTrue(ok)
        self.assertEqual(json.loads(cleaned)["text"], "/pub manage")

    def test_slash_command_without_mention_allowed_by_default(self):
        raw = json.dumps({"text": "/gerrit"}, ensure_ascii=False)
        ok, cleaned = _should_process_group_message("text", raw, [], bot_open_id=self.BOT_ID)
        self.assertTrue(ok)
        self.assertEqual(json.loads(cleaned)["text"], "/gerrit")

    def test_slash_command_blocked_when_disabled(self):
        raw = json.dumps({"text": "/gerrit"}, ensure_ascii=False)
        ok, _ = _should_process_group_message(
            "text", raw, [], bot_open_id=self.BOT_ID, allow_slash_without_mention=False
        )
        self.assertFalse(ok)

    def test_fallback_without_bot_open_id_distinguishes_bot_and_human(self):
        raw = json.dumps({"text": "@_user_1 查一下"}, ensure_ascii=False)
        human_only = [_make_mention("@_user_1", "ou_human", user_id="u_999")]
        ok_human, _ = _should_process_group_message("text", raw, human_only, bot_open_id="")
        self.assertFalse(ok_human)

        bot_like = [_make_mention("@_user_1", "ou_some_bot", user_id="")]
        ok_bot, cleaned = _should_process_group_message("text", raw, bot_like, bot_open_id="")
        self.assertTrue(ok_bot)
        self.assertEqual(json.loads(cleaned)["text"], "查一下")

    def test_gate_disabled_allows_all(self):
        raw = json.dumps({"text": "普通闲聊"}, ensure_ascii=False)
        ok, _ = _should_process_group_message("text", raw, [], bot_open_id=self.BOT_ID, require_mention=False)
        self.assertTrue(ok)

    def test_group_notify_sender_on_done_and_p2p_skipped(self):
        import asyncio
        from unittest.mock import patch
        from handlers.pipeline import _notify_group_sender_on_done

        sent = []

        def _fake_reply(mid, txt):
            sent.append((mid, txt))

        with patch("lark_client.send_reply_sdk", side_effect=_fake_reply):
            # Normal group chat question -> should NOT send extra @mention
            asyncio.run(_notify_group_sender_on_done(
                "oc_group_1", "om_msg_0",
                {"sender_open_id": "ou_requester_0", "chat_type": "group", "raw_text": "你能做什么"},
                is_error=False, is_paused=False,
            ))
            # Group /bugflow done -> @mention sender
            asyncio.run(_notify_group_sender_on_done(
                "oc_group_1", "om_msg_1",
                {"sender_open_id": "ou_requester_1", "chat_type": "group", "raw_text": "/bugflow PROJPRO-12345"},
                is_error=False, is_paused=False,
            ))
            # Group Jira URL paused -> @mention sender for confirmation
            asyncio.run(_notify_group_sender_on_done(
                "oc_group_1", "om_msg_2",
                {"sender_open_id": "ou_requester_2", "chat_type": "group", "raw_text": "帮我分析 https://jira.example.internal/browse/PROJPRO-999"},
                is_error=False, is_paused=True,
            ))
            # P2P /bugflow -> should NOT send extra @mention
            asyncio.run(_notify_group_sender_on_done(
                "oc_p2p_1", "om_msg_3",
                {"sender_open_id": "ou_requester_3", "chat_type": "p2p", "raw_text": "/bugflow PROJPRO-12345"},
                is_error=False, is_paused=False,
            ))

        self.assertEqual(len(sent), 2)
        self.assertEqual(sent[0][0], "om_msg_1")
        self.assertIn('<at user_id="ou_requester_1"></at>', sent[0][1])
        self.assertIn("已处理完成", sent[0][1])
        self.assertEqual(sent[1][0], "om_msg_2")
        self.assertIn('<at user_id="ou_requester_2"></at>', sent[1][1])
        self.assertIn("确认", sent[1][1])


if __name__ == "__main__":
    unittest.main()
