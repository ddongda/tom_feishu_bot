"""Unit tests for /nobug Jira statistics plugin."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def _sample_snapshot() -> dict:
    return {
        "base_url": "https://jira.example.internal",
        "user_display": "测试研发",
        "b31_8295": {
            "total": 2,
            "filter_url": "https://jira.example.internal/issues/?filter=10001",
            "by_status": {"OPEN": 1, "处理中": 1},
            "issues": [
                {"key": "P1-101", "summary": "桌面显示异常", "status": "OPEN", "priority": "Medium", "assignee": "测试研发"},
                {"key": "P1-102", "summary": "语音无回复", "status": "处理中", "priority": "High", "assignee": "测试研发"},
            ],
        },
        "b31_8797": {
            "total": 0,
            "filter_url": "https://jira.example.internal/issues/?filter=10002",
            "by_status": {},
            "issues": [],
        },
        "b31_group": {
            "total": 3,
            "filter_url": "https://jira.example.internal/issues/?filter=10003",
            "by_status": {"IN PROCESS": 1, "Pre-release": 1, "challenge": 1},
            "issues": [
                {"key": "P2-201", "summary": "状态栏图标缺失", "status": "IN PROCESS", "priority": "High", "assignee": "成员A"},
                {"key": "P2-202", "summary": "负一屏遮罩异常", "status": "Pre-release", "priority": "Medium", "assignee": "成员B"},
                {"key": "P2-203", "summary": "无线充电开关显示异常", "status": "challenge", "priority": "High", "assignee": "成员A"},
            ],
        },
        "me_verify": [],
    }


class TestNoBugStatsPlugin(unittest.TestCase):
    def test_plugin_loads_and_registers_nobug(self):
        from plugin_manager import PluginManager

        pm = PluginManager()
        p_dir = REPO_ROOT / "plugins" / "nobug_stats"
        pm.load_single_plugin(str(p_dir), str(p_dir / "manifest.json"), str(p_dir / "plugin.py"))
        self.assertIn("nobug_stats", pm.plugins)
        self.assertIn("/nobug", pm.command_map)

    def test_all_four_cards_render_cleanly(self):
        from plugins.nobug_stats.plugin import nobug_cards

        snap = _sample_snapshot()
        c_ov = nobug_cards.build_overview_card(snap)
        c_grp = nobug_cards.build_group_detail_card(snap, flt="ACTIVE", page=1)
        c_me = nobug_cards.build_me_detail_card(snap, flt="ALL", page=1)
        c_ver = nobug_cards.build_verify_card(snap, flt="ALL", page=1)

        self.assertIn("总览", c_ov["header"]["title"]["content"])
        self.assertIn("明细", c_grp["header"]["title"]["content"])
        self.assertIn("个人", c_me["header"]["title"]["content"])
        self.assertIn("验证", c_ver["header"]["title"]["content"])

        ov_md = "\n".join(e.get("content", "") for e in c_ov["elements"] if e.get("tag") == "markdown")
        self.assertIn("无**待验证/争议问题", ov_md)
        self.assertIn("成员A", ov_md)
        self.assertIn("P2-201", ov_md)

        ver_md = "\n".join(e.get("content", "") for e in c_ver["elements"] if e.get("tag") == "markdown")
        self.assertIn("P2-202", ver_md)
        self.assertIn("P2-203", ver_md)


if __name__ == "__main__":
    unittest.main()
