"""Unit tests for Gerrit Manager CLI client and Feishu plugin."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tools.gerrit_manager import (
    GerritAccount,
    GerritApiError,
    GerritClient,
    GerritConfig,
    main as cli_main,
    parse_change_id,
)


def _make_test_client() -> GerritClient:
    cfg = GerritConfig(
        base_url="https://gerrit.example.local",
        default_account="dev_user",
        accounts={
            "dev_user": GerritAccount("dev_user", "secret_token_abcd1234", "研发成员"),
        },
    )
    return GerritClient(cfg)


class TestGerritManager(unittest.TestCase):
    def test_parse_change_id(self):
        self.assertEqual(
            parse_change_id("https://gerrit.example.internal/c/org/android/App-Launcher/+/10086"),
            "10086",
        )
        self.assertEqual(
            parse_change_id("https://gerrit.example.internal/c/foo/+/10086/2?tab=files"),
            "10086",
        )
        self.assertEqual(parse_change_id("#10086"), "10086")
        self.assertEqual(parse_change_id("10086"), "10086")

    def test_masked_token(self):
        acct = GerritAccount("dev_user", "DummyGerritHttpPassExample1234567890WXYZ")
        masked = acct.masked_token()
        self.assertNotIn("GerritHttp", masked)
        self.assertTrue(masked.startswith("Dumm"))
        self.assertTrue(masked.endswith("WXYZ"))

    def test_check_submit_readiness(self):
        client = _make_test_client()

        # Not submittable (missing Code-Review)
        ok, reason = client.check_submit_readiness({
            "status": "NEW",
            "submittable": False,
            "submit_requirements": [{"name": "Code-Review", "status": "UNSATISFIED"}],
            "current_revision": "rev1",
            "revisions": {"rev1": {"actions": {}}},
        })
        self.assertFalse(ok)
        self.assertIn("Code-Review", reason)

        # Submittable but insufficient permission
        ok2, reason2 = client.check_submit_readiness({
            "status": "NEW",
            "submittable": True,
            "current_revision": "rev1",
            "revisions": {"rev1": {"actions": {"submit": {"enabled": False, "title": "Insufficient permission"}}}},
        })
        self.assertFalse(ok2)
        self.assertIn("Insufficient permission", reason2)

        # Ready and permitted
        ok3, _ = client.check_submit_readiness({
            "status": "NEW",
            "submittable": True,
            "current_revision": "rev1",
            "revisions": {"rev1": {"actions": {"submit": {"enabled": True}}}},
        })
        self.assertTrue(ok3)

    def test_cli_write_ops_require_yes(self):
        with patch("tools.gerrit_manager.GerritClient", return_value=_make_test_client()):
            self.assertEqual(cli_main(["review", "10086", "--score", "2"]), 1)
            self.assertEqual(cli_main(["submit", "10086"]), 1)
            self.assertEqual(cli_main(["rebase", "10086"]), 1)

    def test_plugin_loads_and_registers_commands(self):
        from plugin_manager import PluginManager

        pm = PluginManager()
        p_dir = REPO_ROOT / "plugins" / "gerrit_manager"
        pm.load_single_plugin(str(p_dir), str(p_dir / "manifest.json"), str(p_dir / "plugin.py"))
        self.assertIn("gerrit_manager", pm.plugins)
        self.assertIn("/gerrit", pm.command_map)
        self.assertIn("/cr", pm.command_map)

    def test_rebase_button_and_submit_conflict_prompt(self):
        import asyncio
        from plugins.gerrit_manager.plugin import GerritManagerPlugin, gerrit_cards

        card = gerrit_cards.build_change_detail_card(
            detail={
                "_number": 10086,
                "project": "g/App-Launcher",
                "branch": "dev",
                "status": "NEW",
                "subject": "test",
                "owner": {"name": "alice"},
                "permitted_labels": {"Code-Review": ["+1", "+2"]},
                "current_revision": "rev1",
                "revisions": {
                    "rev1": {
                        "files": {},
                        "actions": {"rebase": {"method": "POST", "enabled_options": ["rebase"]}},
                    }
                },
            },
            submit_status=(False, "missing CR+2"),
            account="dev_user",
            base_url="https://gerrit.example.local",
        )
        all_actions = [
            btn["value"]["action"]
            for el in card["elements"]
            if el.get("tag") == "action"
            for btn in el.get("actions", [])
        ]
        self.assertIn("gerrit_rebase_ask", all_actions)

        plugin = GerritManagerPlugin("plugins/gerrit_manager", {"id": "gerrit_manager", "commands": ["/gerrit", "/cr"]})
        plugin.initialize()
        patched_cards = []

        async def _fake_patch(_mid, c):
            patched_cards.append(c)

        fake_client = _make_test_client()
        with patch.object(plugin, "_client", return_value=fake_client), \
             patch.object(plugin, "_patch_card", side_effect=_fake_patch), \
             patch.object(fake_client, "submit_change", side_effect=GerritApiError("HTTP 409 path conflict", status_code=409)):
            handled = asyncio.run(plugin.on_card_action("gerrit_submit_do", {"change": "10086"}, "chat1", "msg1"))
            self.assertTrue(handled)
            self.assertEqual(len(patched_cards), 1)
            self.assertIn("合入冲突", patched_cards[0]["header"]["title"]["content"])
            confirm_actions = [
                btn["value"]["action"]
                for el in patched_cards[0]["elements"]
                if el.get("tag") == "action"
                for btn in el.get("actions", [])
            ]
            self.assertIn("gerrit_rebase_do", confirm_actions)


if __name__ == "__main__":
    unittest.main()
