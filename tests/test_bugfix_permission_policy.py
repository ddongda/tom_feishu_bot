import asyncio
import unittest
from unittest.mock import AsyncMock, patch

import acp_client
from utils.bugfix_permissions import is_bugfix_permission_exempt, is_jira_stats_permission_exempt


class TestBugfixPermissionPolicy(unittest.TestCase):
    BASE_CWD = r"<BOT_ROOT>"

    def test_allowed_commands(self):
        cases = [
            {
                "toolCall": {
                    "kind": "execute",
                    "title": "Run jira_workflow",
                    "rawInput": {
                        "CommandLine": (
                            r"timeout 30; <BOT_ROOT>\venv\Scripts\python.exe "
                            r"~/.gemini/config/sidecars/jirabug/jira_workflow.py scan --filter-id 10002"
                        )
                    },
                }
            },
            {
                "toolCall": {
                    "kind": "execute",
                    "title": "Run triage_logs",
                    "rawInput": {
                        "CommandLine": (
                            r"python -I <WORKSPACE_ROOT>/App-AiHmi/.claude/skills/aihmi-jira-analyzer/scripts/triage_logs.py "
                            r"<BUGFIX_DIR>/PROJPRO-11733/attachments"
                        )
                    },
                }
            },
            {
                "toolCall": {
                    "kind": "execute",
                    "title": "Run BugFix analysis script",
                    "rawInput": {
                        "CommandLine": r"<BOT_ROOT>\venv\Scripts\python.exe <BUGFIX_DIR>\PROJPRO-12427\analyze_log.py"
                    },
                }
            },
            {
                "toolCall": {
                    "kind": "execute",
                    "title": "Download Feishu attachment",
                    "rawInput": {"CommandLine": "lark-cli drive +download --file-token abc123"},
                }
            },
            {
                "toolCall": {
                    "kind": "execute",
                    "title": "Git status and gradle",
                    "rawInput": {
                        "CommandLine": r"cd d:\org_N80_workspaces\App-AiHmi && git status --porcelain && ./gradlew :app:test"
                    },
                }
            },
        ]
        for payload in cases:
            ok, reason = is_bugfix_permission_exempt(payload, cwd=self.BASE_CWD)
            self.assertTrue(ok, f"Expected exempt for {payload}, got reason={reason!r}")

    def test_allowed_files(self):
        cases = [
            {
                "toolCall": {
                    "kind": "edit",
                    "title": "File ../../BugFix/PROJPRO-11733/issue.json",
                    "rawInput": {"TargetFile": "../../BugFix/PROJPRO-11733/issue.json"},
                }
            },
            {
                "toolCall": {
                    "kind": "edit",
                    "title": "Write report",
                    "rawInput": {"Path": r"<BUGFIX_DIR>\PROJPRO-11733\PROJPRO-11733_bug分析报告.md"},
                }
            },
            {
                "toolCall": {
                    "kind": "edit",
                    "title": "Edit App-AiHmi file",
                    "locations": [{"path": r"d:\org_N80_workspaces\App-AiHmi\app\src\main\Main.kt"}],
                }
            },
            {
                "toolCall": {
                    "kind": "read",
                    "title": "Read App-VoiceHub",
                    "rawInput": {"AbsolutePath": r"d:\org_N80_workspaces\App-VoiceHub\README.md"},
                }
            },
            {
                "toolCall": {
                    "kind": "read",
                    "title": "Read Jira config",
                    "rawInput": {"Path": r"~\.workbuddy\config\jira\jira_config.json"},
                }
            },
        ]
        for payload in cases:
            ok, reason = is_bugfix_permission_exempt(payload, cwd=self.BASE_CWD)
            self.assertTrue(ok, f"Expected exempt for {payload}, got reason={reason!r}")

    def test_blocked_actions(self):
        cases = [
            {
                "toolCall": {
                    "kind": "edit",
                    "title": "Write read-only App-VoiceHub",
                    "rawInput": {"Path": r"d:\org_N80_workspaces\App-VoiceHub\src\Main.kt"},
                }
            },
            {
                "toolCall": {
                    "kind": "edit",
                    "title": "Edit jira_config.json",
                    "rawInput": {"Path": r"~\.workbuddy\config\jira\jira_config.json"},
                }
            },
            {
                "toolCall": {
                    "kind": "execute",
                    "title": "Git push",
                    "rawInput": {"CommandLine": "git push origin main"},
                }
            },
            {
                "toolCall": {
                    "kind": "execute",
                    "title": "Chained destructive command",
                    "rawInput": {
                        "CommandLine": (
                            r"python ~/.gemini/config/sidecars/jirabug/jira_workflow.py scan && rm -rf /tmp/x"
                        )
                    },
                }
            },
            {
                "toolCall": {
                    "kind": "execute",
                    "title": "Unrelated python script",
                    "rawInput": {"CommandLine": r"python D:\other_repo\evil.py"},
                }
            },
            {
                "toolCall": {
                    "kind": "read",
                    "title": "Read bot .env",
                    "rawInput": {"Path": r"<BOT_ROOT>\.env"},
                }
            },
        ]
        for payload in cases:
            ok, _ = is_bugfix_permission_exempt(payload, cwd=self.BASE_CWD)
            self.assertFalse(ok, f"Expected NOT exempt for {payload}")

    def test_acp_decide_permission_integration(self):
        options = [
            {"kind": "allow_once", "optionId": "allow", "name": "Allow"},
            {"kind": "reject_once", "optionId": "reject", "name": "Reject"},
        ]
        bugfix_params = {
            "toolCall": {
                "kind": "execute",
                "title": "Run jira_workflow",
                "rawInput": {
                    "CommandLine": (
                        r"python ~/.gemini/config/sidecars/jirabug/jira_workflow.py scan --filter-id 10002"
                    )
                },
            }
        }
        non_bugfix_params = {
            "toolCall": {
                "kind": "execute",
                "title": "Git push",
                "rawInput": {"CommandLine": "git push origin main"},
            }
        }

        async def run_cases():
            # 1. Admin always auto-approves
            notifier_admin = AsyncMock(return_value=True)
            sess_admin = acp_client.AcpPersistentSession(
                chat_id="c_admin",
                model="gemini-3.8-flash-high",
                project_dir=self.BASE_CWD,
                permission_notifier=notifier_admin,
            )
            with patch("acp_client.is_admin", return_value=True), patch("acp_client.has_scope", return_value=True):
                res = await sess_admin._decide_permission(non_bugfix_params, options)
                self.assertEqual(res, "allow")
                notifier_admin.assert_not_awaited()

            # 2. SCOPE_SHELL user + BugFix -> auto-approves without notifier
            notifier_user = AsyncMock(return_value=True)
            sess_user = acp_client.AcpPersistentSession(
                chat_id="c_user",
                model="gemini-3.8-flash-high",
                project_dir=self.BASE_CWD,
                permission_notifier=notifier_user,
            )
            with patch("acp_client.is_admin", return_value=False), patch("acp_client.has_scope", return_value=True):
                res_bugfix = await sess_user._decide_permission(bugfix_params, options)
                self.assertEqual(res_bugfix, "allow")
                notifier_user.assert_not_awaited()

                # 3. SCOPE_SHELL user + non-BugFix -> falls back to interactive card notifier
                with patch("acp_client.asyncio.wait_for", new=AsyncMock(return_value="reject")):
                    res_other = await sess_user._decide_permission(non_bugfix_params, options)
                    self.assertEqual(res_other, "reject")
                    notifier_user.assert_awaited_once()

            # 4. User without SCOPE_SHELL + BugFix -> does not auto-approve
            notifier_basic = AsyncMock(return_value=False)
            sess_basic = acp_client.AcpPersistentSession(
                chat_id="c_basic",
                model="gemini-3.8-flash-high",
                project_dir=self.BASE_CWD,
                permission_notifier=notifier_basic,
            )
            with patch("acp_client.is_admin", return_value=False), patch("acp_client.has_scope", return_value=False):
                res_basic = await sess_basic._decide_permission(bugfix_params, options)
                self.assertEqual(res_basic, "reject")
                notifier_basic.assert_awaited_once()

        asyncio.run(run_cases())

    def test_jira_stats_exemption_and_acp_integration(self):
        stats_cmds = [
            {
                "toolCall": {
                    "kind": "execute",
                    "title": "Dashboard stats",
                    "rawInput": {
                        "CommandLine": r"timeout 30 <BOT_ROOT>\venv\Scripts\python.exe <BOT_ROOT>\tools\jira_stats.py dashboard"
                    },
                }
            },
            {
                "toolCall": {
                    "kind": "execute",
                    "title": "Dashboard assignee stats",
                    "rawInput": {
                        "CommandLine": r"python tools/jira_stats.py dashboard --assignee me --details"
                    },
                }
            },
            {
                "toolCall": {
                    "kind": "execute",
                    "title": "Filter issues stats",
                    "rawInput": {
                        "CommandLine": r"python tools/jira_stats.py issues --filter-id 10002"
                    },
                }
            },
            {
                "toolCall": {
                    "kind": "execute",
                    "title": r"<BOT_ROOT>\venv\Scripts\python.exe <BOT_ROOT>\tools\jira_stats.py issues --filter-id 10003 --max-results 200",
                    "rawInput": {
                        "CommandLine": r"<BOT_ROOT>\venv\Scripts\python.exe <BOT_ROOT>\tools\jira_stats.py issues --filter-id 10003 --max-results 200"
                    },
                }
            },
            {
                "toolCall": {
                    "kind": "execute",
                    "title": "Query Jira REST API",
                    "rawInput": {"CommandLine": r"curl -s https://jira.example.internal/rest/api/2/filter/10001"},
                }
            },
            {
                "toolCall": {
                    "kind": "execute",
                    "title": 'D:\\org_tools\\agy_feishu_bot\\venv\\Scripts\\python.exe -c "\nfrom tools.jira_stats import ReadOnlyJiraClient, load_jira_config\n..."',
                    "rawInput": {
                        "CommandLine": (
                            'D:\\org_tools\\agy_feishu_bot\\venv\\Scripts\\python.exe -c "\n'
                            "from tools.jira_stats import ReadOnlyJiraClient, load_jira_config\n"
                            "base_url, token = load_jira_config()\n"
                            "client = ReadOnlyJiraClient(base_url, token)\n"
                            "print(client.search_issues('project = PROJPRO', max_results=200))\n\""
                        )
                    },
                }
            },
            {
                "toolCall": {
                    "kind": "read",
                    "title": "Read jira_stats.py",
                    "rawInput": {"Path": r"<BOT_ROOT>\tools\jira_stats.py"},
                }
            },
        ]
        for payload in stats_cmds:
            ok, reason = is_jira_stats_permission_exempt(payload, cwd=self.BASE_CWD)
            self.assertTrue(ok, f"Expected jira_stats exempt for {payload}, got {reason!r}")

        blocked_stats = [
            {
                "toolCall": {
                    "kind": "execute",
                    "title": "Chained rm",
                    "rawInput": {"CommandLine": r"python tools/jira_stats.py dashboard && rm -rf /tmp/x"},
                }
            },
            {
                "toolCall": {
                    "kind": "edit",
                    "title": "Edit jira_stats.py",
                    "rawInput": {"Path": r"<BOT_ROOT>\tools\jira_stats.py"},
                }
            },
            {
                "toolCall": {
                    "kind": "execute",
                    "title": "Run ad-hoc script",
                    "rawInput": {"CommandLine": r"python query_my_bugs.py"},
                }
            },
        ]
        for payload in blocked_stats:
            ok, _ = is_jira_stats_permission_exempt(payload, cwd=self.BASE_CWD)
            self.assertFalse(ok, f"Expected jira_stats NOT exempt for {payload}")

        options = [
            {"kind": "allow_once", "optionId": "allow", "name": "Allow"},
            {"kind": "reject_once", "optionId": "reject", "name": "Reject"},
        ]

        async def run_acp():
            # Authorized basic/dev user (no SCOPE_SHELL) running jira_stats -> auto-approved
            notifier_basic = AsyncMock(return_value=True)
            sess_basic = acp_client.AcpPersistentSession(
                chat_id="c_basic_auth",
                model="gemini-3.8-flash-high",
                project_dir=self.BASE_CWD,
                permission_notifier=notifier_basic,
            )
            with (
                patch("acp_client.is_admin", return_value=False),
                patch("acp_client.is_authorized", return_value=True),
                patch("acp_client.has_scope", return_value=False),
            ):
                res = await sess_basic._decide_permission(stats_cmds[0], options)
                self.assertEqual(res, "allow")
                notifier_basic.assert_not_awaited()

            # Unauthorized guest -> NOT auto-approved
            notifier_guest = AsyncMock(return_value=False)
            sess_guest = acp_client.AcpPersistentSession(
                chat_id="c_guest",
                model="gemini-3.8-flash-high",
                project_dir=self.BASE_CWD,
                permission_notifier=notifier_guest,
            )
            with (
                patch("acp_client.is_admin", return_value=False),
                patch("acp_client.is_authorized", return_value=False),
                patch("acp_client.has_scope", return_value=False),
            ):
                res_g = await sess_guest._decide_permission(stats_cmds[0], options)
                self.assertEqual(res_g, "reject")

        asyncio.run(run_acp())


if __name__ == "__main__":
    unittest.main()
