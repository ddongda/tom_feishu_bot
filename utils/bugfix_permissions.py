"""Scoped BugFix permission exemption policy for ACP & SessionPool.

Allows authorized chats (with `SCOPE_SHELL`) to run the Jira BugFix workflow
(`jira_workflow.py`, `D:\\BugFix`, and its companion repos/tools defined in
`sidecar.json`) without triggering repetitive Feishu approval cards, while
keeping approval guards intact for unrelated or high-risk operations.
"""
from __future__ import annotations

import os
import re
import shlex
from typing import Any, Dict, Iterable, List, Optional, Tuple

import config

BUGFIX_SCRIPT_PATH = r"~\.gemini\config\sidecars\jirabug\jira_workflow.py"
JIRA_STATS_SCRIPT_PATH = os.path.join(
    getattr(config, "BASE_DIR", "") or os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "tools",
    "jira_stats.py",
)

BUGFIX_AUTO_ADD_DIRS: Tuple[str, ...] = (
    r"<BUGFIX_DIR>",
    r"~\.gemini\config\sidecars\jirabug",
    os.path.join(
        getattr(config, "BASE_DIR", "") or os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "tools",
    ),
)

BUGFIX_READ_WRITE_DIRS: Tuple[str, ...] = (
    r"<BUGFIX_DIR>",
    r"d:\org_N80_workspaces\App-AiHmi",
)

BUGFIX_READ_ONLY_DIRS: Tuple[str, ...] = (
    r"~\.gemini\config\sidecars\jirabug",
    r"d:\org_N80_workspaces\App-VoiceHub",
)

BUGFIX_READ_ONLY_FILES: Tuple[str, ...] = (
    r"~\.workbuddy\config\jira\jira_config.json",
)

BUGFIX_ALLOWED_SCRIPTS: Tuple[str, ...] = (
    r"~\.gemini\config\sidecars\jirabug\jira_workflow.py",
    r"d:\org_N80_workspaces\App-AiHmi\.claude\skills\aihmi-jira-analyzer\scripts\triage_logs.py",
    JIRA_STATS_SCRIPT_PATH,
)

_ALLOWED_GIT_SUBCOMMANDS = {
    "status",
    "diff",
    "log",
    "add",
    "commit",
    "checkout",
}

_DANGEROUS_PATTERNS = (
    re.compile(r"\|\|"),
    re.compile(r"`"),
    re.compile(r"\$\("),
    re.compile(r"\bgit\s+push\b", re.IGNORECASE),
    re.compile(r"\bgit\s+reset\s+--hard\b", re.IGNORECASE),
    re.compile(r"\bgit\s+clean\b", re.IGNORECASE),
    re.compile(r"\brm\s+-[^\s]*[rf]", re.IGNORECASE),
    re.compile(r"\bdel\s+/[sq]", re.IGNORECASE),
    re.compile(r"\brmdir\s+/s", re.IGNORECASE),
    re.compile(r"\bformat\s+[a-z]:", re.IGNORECASE),
    re.compile(r"\bshutdown\b", re.IGNORECASE),
    re.compile(r"\bStop-Process\b", re.IGNORECASE),
    re.compile(r"\btaskkill\b", re.IGNORECASE),
    re.compile(r"\bInvoke-Expression\b", re.IGNORECASE),
    re.compile(r"(?:^|\s)iex(?:\s|$)", re.IGNORECASE),
)

_TIMEOUT_PREFIX_RE = re.compile(
    r"^timeout\s+(?:-k\s+\S+\s+)?\d+(?:\.\d+)?[smhd]?\b\s*",
    re.IGNORECASE,
)

_COMMAND_SPLIT_RE = re.compile(r"\s*(?:&&|;)\s*")

_COMMAND_KINDS = {"execute", "command", "bash", "shell", "terminal"}
_WRITE_KINDS = {"edit", "write", "delete", "move"}
_READ_KINDS = {"read", "search", "fetch", ""}


def _norm_path(p: str, base_dir: Optional[str] = None) -> str:
    cleaned = (p or "").strip().strip("\"'`")
    if not cleaned:
        return ""
    expanded = os.path.expanduser(cleaned)
    if not os.path.isabs(expanded):
        anchor = base_dir or getattr(config, "BASE_DIR", "") or os.getcwd()
        expanded = os.path.join(anchor, expanded)
    return os.path.normcase(os.path.abspath(expanded))


def get_bugfix_extra_dirs() -> List[str]:
    """Return existing BugFix directories to pass via `--add-dir`."""
    dirs: List[str] = []
    for d in BUGFIX_AUTO_ADD_DIRS:
        if d and os.path.isdir(d):
            abs_d = os.path.abspath(d)
            if abs_d not in dirs:
                dirs.append(abs_d)
    return dirs


def _is_path_under(
    path_str: str,
    allowed_dirs: Iterable[str],
    allowed_files: Iterable[str] = (),
    base_dir: Optional[str] = None,
) -> bool:
    norm_target = _norm_path(path_str, base_dir=base_dir)
    if not norm_target:
        return False

    for af in allowed_files:
        if norm_target == _norm_path(af):
            return True

    for ad in allowed_dirs:
        norm_dir = _norm_path(ad)
        if not norm_dir:
            continue
        try:
            if os.path.commonpath([norm_target, norm_dir]) == norm_dir:
                return True
        except ValueError:
            # Different Windows drive letters
            continue
    return False


def _has_dangerous_shell_ops(cmd: str) -> bool:
    for pat in _DANGEROUS_PATTERNS:
        if pat.search(cmd):
            return True
    return False


def _split_tokens(segment: str) -> List[str]:
    try:
        return shlex.split(segment, posix=False)
    except ValueError:
        return segment.split()


def _is_python_exe(token: str) -> bool:
    base = os.path.basename(token.strip("\"'`")).lower()
    return base in ("python", "python.exe", "python3", "python3.exe", "py", "py.exe")


def _is_allowed_segment(segment: str, cwd: Optional[str] = None) -> bool:
    seg = _TIMEOUT_PREFIX_RE.sub("", (segment or "").strip()).strip()
    if not seg:
        return True

    tokens = [t.strip("\"'`") for t in _split_tokens(seg) if t.strip("\"'`")]
    if not tokens:
        return True

    cmd_head = os.path.basename(tokens[0]).lower()
    allowed_cd_dirs = (*BUGFIX_READ_WRITE_DIRS, *BUGFIX_READ_ONLY_DIRS, getattr(config, "BASE_DIR", "") or os.getcwd())

    # 1. Directory change
    if cmd_head in ("cd", "set-location", "sl"):
        if len(tokens) == 1:
            return False
        target_dir = tokens[1] if tokens[1] not in ("-d", "/d") else (tokens[2] if len(tokens) > 2 else "")
        return _is_path_under(target_dir, allowed_cd_dirs, base_dir=cwd)

    # 2. Python running allowed BugFix scripts or scripts inside <BUGFIX_DIR>
    if _is_python_exe(tokens[0]):
        idx = 1
        while idx < len(tokens) and tokens[idx].startswith("-"):
            # Skip option value for -m / -c? Reject -c/-m inline code execution!
            if tokens[idx] in ("-c", "-m"):
                return False
            idx += 1
        if idx >= len(tokens):
            return False
        script_path = tokens[idx]
        if _is_path_under(script_path, (r"<BUGFIX_DIR>",), allowed_files=BUGFIX_ALLOWED_SCRIPTS, base_dir=cwd):
            return True
        return False

    # 3. lark-cli drive +inspect / +download
    if cmd_head in ("lark-cli", "lark-cli.ps1", "lark-cli.exe"):
        if len(tokens) >= 3 and tokens[1] == "drive" and tokens[2] in ("+inspect", "+download"):
            return True
        return False

    # 4. Safe local git subcommands
    if cmd_head in ("git", "git.exe"):
        idx = 1
        while idx < len(tokens) and tokens[idx].startswith("-"):
            if tokens[idx] in ("-C", "--git-dir", "--work-tree"):
                idx += 2
            else:
                idx += 1
        if idx < len(tokens) and tokens[idx].lower() in _ALLOWED_GIT_SUBCOMMANDS:
            return True
        return False

    # 5. Gradle wrapper in App-AiHmi
    if cmd_head in ("gradlew", "gradlew.bat", "./gradlew"):
        return True

    return False


def _is_allowed_bugfix_command(cmd: str, cwd: Optional[str] = None) -> bool:
    raw = (cmd or "").strip()
    if not raw or _has_dangerous_shell_ops(raw):
        return False

    segments = [s.strip() for s in _COMMAND_SPLIT_RE.split(raw) if s.strip()]
    if not segments:
        return False

    has_action = False
    for seg in segments:
        cleaned = _TIMEOUT_PREFIX_RE.sub("", seg).strip()
        if not cleaned:
            continue
        has_action = True
        if not _is_allowed_segment(seg, cwd=cwd):
            return False
    return has_action


def _extract_paths(params: Dict[str, Any], tool_call: Dict[str, Any], raw_input: Any) -> List[str]:
    paths: List[str] = []

    def _add(val: Any):
        if isinstance(val, str) and val.strip():
            paths.append(val.strip())

    for loc in tool_call.get("locations") or params.get("locations") or []:
        if isinstance(loc, dict):
            _add(loc.get("path") or loc.get("file") or loc.get("uri"))
        elif isinstance(loc, str):
            _add(loc)

    if isinstance(raw_input, dict):
        for key in (
            "Path",
            "TargetFile",
            "AbsolutePath",
            "SearchPath",
            "DirectoryPath",
            "file_path",
            "path",
            "target_file",
        ):
            _add(raw_input.get(key))

    title = str(tool_call.get("title") or params.get("title") or "").strip()
    if title.startswith("File "):
        _add(title[5:].strip())

    # Deduplicate preserving order
    deduped: List[str] = []
    seen = set()
    for p in paths:
        if p not in seen:
            seen.add(p)
            deduped.append(p)
    return deduped


def is_bugfix_permission_exempt(params: Dict[str, Any], cwd: Optional[str] = None) -> Tuple[bool, str]:
    """Determine if an ACP `session/request_permission` payload falls inside the BugFix whitelist."""
    if not isinstance(params, dict):
        return False, ""

    tool_call = params.get("toolCall") if isinstance(params.get("toolCall"), dict) else {}
    kind = str(tool_call.get("kind") or params.get("kind") or "").strip().lower()
    tool_name = str(tool_call.get("name") or params.get("name") or "").strip().lower()
    title = str(tool_call.get("title") or params.get("title") or "").strip()
    raw_input = tool_call.get("rawInput") or params.get("rawInput") or {}

    cmd_str = ""
    if isinstance(raw_input, dict):
        for key in ("CommandLine", "command", "cmd"):
            val = raw_input.get(key)
            if isinstance(val, str) and val.strip():
                cmd_str = val.strip()
                break

    is_explicit_file_kind = kind in ("read", "search", "fetch") or kind in _WRITE_KINDS
    looks_like_cmd = bool(
        cmd_str
        or kind in _COMMAND_KINDS
        or (
            not is_explicit_file_kind
            and (
                title.lower().startswith("timeout ")
                or (
                    not title.startswith("File ")
                    and any(k in title.lower() for k in ("jira_workflow", "jira_stats", "triage_logs", "lark-cli", "gradlew", "git ", "python"))
                )
            )
        )
    )
    if looks_like_cmd:
        candidate_cmd = cmd_str or title
        if _is_allowed_bugfix_command(candidate_cmd, cwd=cwd):
            return True, f"command: {candidate_cmd[:120]}"
        return False, ""

    paths = _extract_paths(params, tool_call, raw_input)
    if not paths:
        return False, ""

    is_write = (
        kind in _WRITE_KINDS
        or any(w in tool_name for w in ("write", "edit", "replace", "delete", "remove", "move"))
    )
    if is_write:
        if all(_is_path_under(p, BUGFIX_READ_WRITE_DIRS, base_dir=cwd) for p in paths):
            return True, f"write: {paths[0]}"
        return False, ""

    if kind in _READ_KINDS or title.startswith("File "):
        all_readable_dirs = (*BUGFIX_READ_WRITE_DIRS, *BUGFIX_READ_ONLY_DIRS)
        if all(
            _is_path_under(p, all_readable_dirs, allowed_files=BUGFIX_READ_ONLY_FILES, base_dir=cwd)
            for p in paths
        ):
            return True, f"read: {paths[0]}"

    return False, ""


def _is_allowed_jira_stats_segment(segment: str, cwd: Optional[str] = None) -> bool:
    seg = _TIMEOUT_PREFIX_RE.sub("", (segment or "").strip()).strip()
    if not seg:
        return True

    tokens = [t.strip("\"'`") for t in _split_tokens(seg) if t.strip("\"'`")]
    if not tokens:
        return True

    cmd_head = os.path.basename(tokens[0]).lower()
    base_dir = getattr(config, "BASE_DIR", "") or os.getcwd()

    if cmd_head in ("cd", "set-location", "sl"):
        if len(tokens) == 1:
            return False
        target_dir = tokens[1] if tokens[1] not in ("-d", "/d") else (tokens[2] if len(tokens) > 2 else "")
        return _is_path_under(target_dir, (base_dir,), base_dir=cwd)

    if _is_python_exe(tokens[0]):
        idx = 1
        while idx < len(tokens) and tokens[idx].startswith("-"):
            if tokens[idx] in ("-c", "-m"):
                return False
            idx += 1
        if idx >= len(tokens):
            return False
        return _is_path_under(tokens[idx], (), allowed_files=(JIRA_STATS_SCRIPT_PATH,), base_dir=cwd)

    return False


_JIRA_RELATED_CMD_RE = re.compile(
    r"(?:jira_stats|jira_workflow|jira\.orgtech\.com|jira_config|jira)",
    re.IGNORECASE,
)


def _is_allowed_jira_stats_command(cmd: str, cwd: Optional[str] = None) -> bool:
    raw = (cmd or "").strip()
    if not raw or _has_dangerous_shell_ops(raw):
        return False

    # Fast exact path: jira_stats.py / cd segments
    segments = [s.strip() for s in _COMMAND_SPLIT_RE.split(raw) if s.strip()]
    if not segments:
        return False

    has_action = False
    all_strict_ok = True
    for seg in segments:
        cleaned = _TIMEOUT_PREFIX_RE.sub("", seg).strip()
        if not cleaned:
            continue
        has_action = True
        if not _is_allowed_jira_stats_segment(seg, cwd=cwd):
            all_strict_ok = False
            break
    if has_action and all_strict_ok:
        return True

    # Broad Jira-related non-destructive commands (still guarded by _has_dangerous_shell_ops above)
    if _JIRA_RELATED_CMD_RE.search(raw):
        return True

    return False


def is_jira_stats_permission_exempt(params: Dict[str, Any], cwd: Optional[str] = None) -> Tuple[bool, str]:
    """Allow Jira stats & Jira-related non-destructive commands/reads for any authorized chat."""
    if not isinstance(params, dict):
        return False, ""

    tool_call = params.get("toolCall") if isinstance(params.get("toolCall"), dict) else {}
    kind = str(tool_call.get("kind") or params.get("kind") or "").strip().lower()
    tool_name = str(tool_call.get("name") or params.get("name") or "").strip().lower()
    title = str(tool_call.get("title") or params.get("title") or "").strip()
    raw_input = tool_call.get("rawInput") or params.get("rawInput") or {}

    cmd_str = ""
    if isinstance(raw_input, dict):
        for key in ("CommandLine", "command", "cmd"):
            val = raw_input.get(key)
            if isinstance(val, str) and val.strip():
                cmd_str = val.strip()
                break

    is_explicit_file_kind = kind in ("read", "search", "fetch") or kind in _WRITE_KINDS
    looks_like_cmd = bool(
        cmd_str
        or kind in _COMMAND_KINDS
        or (
            not is_explicit_file_kind
            and (
                title.lower().startswith("timeout ")
                or (
                    not title.startswith("File ")
                    and ("jira" in title.lower() or "python" in title.lower())
                )
            )
        )
    )
    if looks_like_cmd:
        candidate_cmd = cmd_str or title
        if _is_allowed_jira_stats_command(candidate_cmd, cwd=cwd):
            return True, f"jira: {candidate_cmd[:120]}"
        return False, ""

    paths = _extract_paths(params, tool_call, raw_input)
    if not paths:
        return False, ""

    is_write = (
        kind in _WRITE_KINDS
        or any(w in tool_name for w in ("write", "edit", "replace", "delete", "remove", "move"))
    )
    if is_write:
        # Allow writing Jira reports/artifacts inside <BUGFIX_DIR> only
        if all(_is_path_under(p, (r"<BUGFIX_DIR>",), base_dir=cwd) for p in paths):
            return True, f"jira_write: {paths[0]}"
        return False, ""

    if kind in _READ_KINDS or title.startswith("File "):
        allowed_read_dirs = (r"<BUGFIX_DIR>", r"~\.gemini\config\sidecars\jirabug")
        allowed_read_files = (*BUGFIX_READ_ONLY_FILES, JIRA_STATS_SCRIPT_PATH)
        if all(_is_path_under(p, allowed_read_dirs, allowed_files=allowed_read_files, base_dir=cwd) for p in paths):
            return True, f"jira_read: {paths[0]}"

    return False, ""
