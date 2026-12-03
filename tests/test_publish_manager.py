"""Unit tests for Publish Manager CLI client and Feishu plugin."""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tools.publish_manager import (
    AccountConfig,
    PublishApiError,
    PublishClient,
    PublishConfig,
    main as cli_main,
)


def _make_test_client() -> PublishClient:
    cfg = PublishConfig(
        base_url="http://127.0.0.1:9999",
        default_request_account="dev_user",
        default_manage_account="scm_admin",
        accounts={
            "dev_user": AccountConfig("dev_user", "pat_dummy_req_1234", ["request", "history"], "研发成员"),
            "scm_admin": AccountConfig("scm_admin", "pat_dummy_mgr_5678", ["request", "history", "manage"], "SCM管理员"),
        },
    )
    return PublishClient(cfg)


class TestPublishManagerClient(unittest.TestCase):
    def test_account_scope_routing_and_guard(self):
        client = _make_test_client()
        self.assertEqual(client.resolve_account("request").name, "dev_user")
        self.assertEqual(client.resolve_account("history").name, "dev_user")
        self.assertEqual(client.resolve_account("manage").name, "scm_admin")
        self.assertEqual(client.resolve_account("request", "scm_admin").name, "scm_admin")

        with self.assertRaises(PublishApiError) as ctx:
            client.resolve_account("manage", "dev_user")
        self.assertEqual(ctx.exception.status_code, 403)
        self.assertIn("manage", str(ctx.exception))

    def test_masked_token_never_leaks(self):
        acct = AccountConfig("u", "pat_DummyTokenExampleValue1234567890ABCD", ["request"])
        masked = acct.masked_token()
        self.assertNotIn("DummyToken", masked)
        self.assertTrue(masked.startswith("pat_Du"))
        self.assertTrue(masked.endswith("ABCD"))

    def test_version_regex_validation(self):
        client = _make_test_client()
        with self.assertRaises(PublishApiError):
            client.update_request_version(1, "0.1.0")
        with self.assertRaises(PublishApiError):
            client.update_request_version(1, "1.2")

    def test_validate_release_params_apk_and_lib(self):
        client = _make_test_client()
        with patch.object(client, "list_projects", return_value=[{"id": "g/App", "name": "g/App"}]), \
             patch.object(client, "list_branches", return_value=[{"id": "refs/heads/master", "name": "master"}]), \
             patch.object(client, "list_publish_types", return_value=["MyApk", "MyLib"]), \
             patch.object(client, "list_publish_variants", side_effect=lambda p, b, t, account=None: ["B31"] if t == "MyApk" else []), \
             patch.object(client, "get_publish_targets", return_value={"bound": True, "repo": "g/prebuilt", "branches": [{"name": "dev"}]}), \
             patch.object(client, "get_next_version", return_value="1.0.5"):

            # APK missing variant -> error
            with self.assertRaises(PublishApiError):
                client.validate_release_params("g/App", "master", "MyApk")

            # APK missing targetBranches when repo bound -> error
            with self.assertRaises(PublishApiError):
                client.validate_release_params("g/App", "master", "MyApk", variant="B31")

            # APK valid
            ok_apk = client.validate_release_params(
                "g/App", "master", "MyApk", variant="B31", target_branches=["dev"], notes="test"
            )
            self.assertTrue(ok_apk["is_apk"])
            self.assertEqual(ok_apk["predicted_version"], "1.0.5")
            self.assertEqual(ok_apk["target_branches"], ["dev"])

            # Lib with variant -> error
            with self.assertRaises(PublishApiError):
                client.validate_release_params("g/App", "master", "MyLib", variant="B31")

            # Lib valid
            ok_lib = client.validate_release_params("g/App", "master", "MyLib")
            self.assertFalse(ok_lib["is_apk"])
            self.assertIsNone(ok_lib["variant"])

    def test_cli_publish_requires_yes(self):
        with patch("tools.publish_manager.PublishClient", return_value=_make_test_client()):
            rc = cli_main(["publish", "--id", "123"])
            self.assertEqual(rc, 1)
            rc2 = cli_main(["reject", "--id", "123"])
            self.assertEqual(rc2, 1)
            rc3 = cli_main(["cancel-mine", "--id", "123"])
            self.assertEqual(rc3, 1)

    def test_plugin_loads_and_registers_commands(self):
        from plugin_manager import PluginManager

        pm = PluginManager()
        p_dir = REPO_ROOT / "plugins" / "publish_manager"
        pm.load_single_plugin(str(p_dir), str(p_dir / "manifest.json"), str(p_dir / "plugin.py"))
        self.assertIn("publish_manager", pm.plugins)
        self.assertIn("/publish", pm.command_map)
        self.assertIn("/pub", pm.command_map)


if __name__ == "__main__":
    unittest.main()
