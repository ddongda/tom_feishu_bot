#!/usr/bin/env python3
"""Cross-Agent One-Click Installer for Tom Dev Kit.

Syncs skills (publish-manage, gerrit-review, jira-stats, bugflow) and rules
to Claude Code, Codex CLI, Trae CLI, WorkBuddy CLI, and Antigravity (agy)
with idempotent updates and zero hardcoded usernames or secrets.

Usage examples:
  python install.py --targets claude,codex,trae,workbuddy --init-config
  python install.py --all --project-dir D:/workspace/MyRepo
  python install.py --targets claude --dry-run
"""
from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path
from typing import Dict, List

KIT_DIR = Path(__file__).resolve().parent
SKILLS_SRC = KIT_DIR / "skills"
CONFIG_DIR = KIT_DIR / "config"
RULES_TEMPLATE = KIT_DIR / "templates" / "AGENT_RULES_TEMPLATE.md"

MARKER_START = "<!-- TOM-DEV-KIT:START -->"
MARKER_END = "<!-- TOM-DEV-KIT:END -->"

ALL_TARGETS = ("claude", "codex", "trae", "workbuddy", "agy")


def _posix_path(p: Path) -> str:
    return str(p.resolve()).replace("\\", "/")


def _render_template(text: str, kit_dir: Path, python_bin: str) -> str:
    return (
        text.replace("{{KIT_DIR}}", _posix_path(kit_dir))
        .replace("{{PYTHON_BIN}}", python_bin.replace("\\", "/"))
    )


def _upsert_marked_block(file_path: Path, block_body: str, dry_run: bool) -> str:
    """Idempotently insert or replace the marked block without clobbering existing content."""
    wrapped = f"{MARKER_START}\n{block_body.strip()}\n{MARKER_END}\n"
    existing = file_path.read_text(encoding="utf-8") if file_path.is_file() else ""

    if MARKER_START in existing and MARKER_END in existing:
        before = existing.split(MARKER_START, 1)[0]
        after = existing.split(MARKER_END, 1)[1].lstrip("\r\n")
        new_content = before + wrapped + ("\n" + after if after else "")
        action = "UPDATE"
    else:
        sep = "\n\n" if existing.strip() else ""
        new_content = existing.rstrip() + sep + wrapped
        action = "APPEND" if existing.strip() else "CREATE"

    if not dry_run:
        file_path.parent.mkdir(parents=True, exist_ok=True)
        file_path.write_text(new_content, encoding="utf-8")
    return action


def _write_file(file_path: Path, content: str, dry_run: bool) -> str:
    action = "UPDATE" if file_path.exists() else "CREATE"
    if not dry_run:
        file_path.parent.mkdir(parents=True, exist_ok=True)
        file_path.write_text(content, encoding="utf-8")
    return action


def init_local_configs(dry_run: bool) -> List[str]:
    logs: List[str] = []
    for example in sorted(CONFIG_DIR.glob("*.example.json")):
        target_name = example.name.replace(".example.json", ".json")
        target_path = CONFIG_DIR / target_name
        if target_path.exists():
            logs.append(f"  [KEEP]   {target_path} (已存在，未覆盖)")
        else:
            if not dry_run:
                shutil.copyfile(example, target_path)
            logs.append(f"  [INIT]   {target_path} (请填入个人 Token)")
    return logs


def install_for_target(
    target: str,
    home: Path,
    python_bin: str,
    project_dir: Path | None,
    dry_run: bool,
) -> List[str]:
    logs: List[str] = []
    skill_dirs = [d for d in sorted(SKILLS_SRC.iterdir()) if d.is_dir() and (d / "SKILL.md").is_file()]
    rendered_rules = _render_template(RULES_TEMPLATE.read_text(encoding="utf-8"), KIT_DIR, python_bin)

    target_skill_roots: Dict[str, Path] = {
        "claude": home / ".claude" / "skills",
        "codex": home / ".codex" / "skills",
        "trae": home / ".trae" / "skills",
        "workbuddy": home / ".workbuddy" / "skills",
        "agy": home / ".gemini" / "config" / "skills",
    }

    # 1. Sync skills
    skill_root = target_skill_roots[target]
    for sdir in skill_dirs:
        src_md = sdir / "SKILL.md"
        dst_md = skill_root / sdir.name / "SKILL.md"
        rendered = _render_template(src_md.read_text(encoding="utf-8"), KIT_DIR, python_bin)
        act = _write_file(dst_md, rendered, dry_run)
        logs.append(f"  [{act:6s}] {dst_md}")

    # 2. Sync global rules
    if target == "claude":
        dst = home / ".claude" / "CLAUDE.md"
        act = _upsert_marked_block(dst, rendered_rules, dry_run)
        logs.append(f"  [{act:6s}] {dst}")
    elif target == "codex":
        dst = home / ".codex" / "AGENTS.md"
        act = _upsert_marked_block(dst, rendered_rules, dry_run)
        logs.append(f"  [{act:6s}] {dst}")
    elif target == "trae":
        dst = home / ".trae" / "rules" / "tom-dev-kit.md"
        act = _write_file(dst, rendered_rules, dry_run)
        logs.append(f"  [{act:6s}] {dst}")
    elif target == "workbuddy":
        dst = home / ".workbuddy" / "rules" / "tom-dev-kit.md"
        act = _write_file(dst, rendered_rules, dry_run)
        logs.append(f"  [{act:6s}] {dst}")

    # 3. Optional project-level rules
    if project_dir is not None:
        if target == "claude":
            p_dst = project_dir / "CLAUDE.md"
            act = _upsert_marked_block(p_dst, rendered_rules, dry_run)
            logs.append(f"  [{act:6s}] {p_dst}")
        elif target == "codex":
            p_dst = project_dir / "AGENTS.md"
            act = _upsert_marked_block(p_dst, rendered_rules, dry_run)
            logs.append(f"  [{act:6s}] {p_dst}")
        elif target == "trae":
            p_dst = project_dir / ".trae" / "rules" / "tom-dev-kit.md"
            act = _write_file(p_dst, rendered_rules, dry_run)
            logs.append(f"  [{act:6s}] {p_dst}")
        elif target == "agy":
            p_dst = project_dir / ".agents" / "rules" / "tom-dev-kit.md"
            act = _write_file(p_dst, rendered_rules, dry_run)
            logs.append(f"  [{act:6s}] {p_dst}")

    return logs


def main(argv: List[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except Exception:
            pass

    parser = argparse.ArgumentParser(description="将 ORG 研发工具集与 Skills 一键同步到各 AI Coding Agent")
    parser.add_argument(
        "--targets",
        default="",
        help="逗号分隔的目标 Agent：claude,codex,trae,workbuddy,agy",
    )
    parser.add_argument("--all", action="store_true", help="同步到全部支持的 Agent")
    parser.add_argument("--project-dir", default="", help="可选：同时写入指定业务项目目录的规则文件")
    parser.add_argument("--python", default=sys.executable, help="指定 Python 解释器路径（默认当前 Python）")
    parser.add_argument("--home", default="", help="可选：覆盖用户主目录（用于测试或自定义目录）")
    parser.add_argument("--init-config", action="store_true", help="初始化本地 config/*.json 模板（不覆盖已有文件）")
    parser.add_argument("--dry-run", action="store_true", help="仅预览将写入的文件，不实际修改磁盘")
    args = parser.parse_args(argv)

    if args.all:
        targets = list(ALL_TARGETS)
    elif args.targets.strip():
        targets = [t.strip().lower() for t in args.targets.split(",") if t.strip()]
        invalid = [t for t in targets if t not in ALL_TARGETS]
        if invalid:
            print(f"❌ 不支持的目标 Agent: {invalid}，可选：{list(ALL_TARGETS)}", file=sys.stderr)
            return 1
    else:
        targets = ["claude", "codex", "trae", "workbuddy"]

    home = Path(args.home).resolve() if args.home else Path.home()
    project_dir = Path(args.project_dir).resolve() if args.project_dir else None

    mode_tag = " [DRY-RUN 预览模式]" if args.dry_run else ""
    print(f"🚀 Tom Dev Kit 同步开始{mode_tag}")
    print(f"   Kit 路径: {_posix_path(KIT_DIR)}")
    print(f"   Python : {args.python}")
    print(f"   目标   : {', '.join(targets)}")
    if project_dir:
        print(f"   项目目录: {_posix_path(project_dir)}")

    if args.init_config:
        print("\n📁 初始化本地配置模板：")
        for line in init_local_configs(args.dry_run):
            print(line)

    for tgt in targets:
        print(f"\n🔧 同步目标 [{tgt}]：")
        for line in install_for_target(tgt, home, args.python, project_dir, args.dry_run):
            print(line)

    print("\n✅ 同步完成！下一步请编辑 config/ 下的本地配置文件填入你自己的 Token（切勿提交到 Git）。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
