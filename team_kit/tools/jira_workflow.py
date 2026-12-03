#!/usr/bin/env python3
"""Jira 自动化工作流 CLI（无硬编码密钥，仅使用 Python 标准库）。

参考 trae-cn/assistant 的 5 阶段 Bug 处理工作流设计：
  1. scan         扫描 Filter 工单，按 [AI-Workflow] 评论与状态做幂等判定
  2. fetch        拉取工单详情、Jira 附件以及正文中附带的飞书文件
  3. comment      幂等写入/更新 [AI-Workflow] 评论并可选同步更新「原因分析」字段
  4. transition   按动作名动态匹配 Jira 状态转换并执行
  5. record-state 记录本地持久化工单处理状态

凭据来源：优先 JIRA_WORKFLOW_CONFIG 环境变量，其次 team_kit/config/jira_config.json，其次 ~/.workbuddy/config/jira/jira_config.json
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent


def _resolve_config_path() -> Path:
    env_p = os.environ.get("JIRA_WORKFLOW_CONFIG", "").strip()
    if env_p:
        return Path(env_p)
    local_cfg = _REPO_ROOT / "config" / "jira_config.json"
    if local_cfg.exists():
        return local_cfg
    return Path.home() / ".workbuddy" / "config" / "jira" / "jira_config.json"


CONFIG_PATH = _resolve_config_path()
DEFAULT_STATE_FILE = Path(
    os.environ.get("BUGFIX_STATE_PATH", str(Path.home() / "BugFix" / "workflow_state.json"))
)
AI_HEADER_PREFIX = "h4. AI 自动分析评价"
LEGACY_AI_MARK_START = "[AI-Workflow]"
LEGACY_AI_MARK_END = "[AI-Workflow-End]"
CN_TZ = timezone(timedelta(hours=8))
FEISHU_FILE_RE = re.compile(r"https?://[A-Za-z0-9.-]*feishu\.cn/file/([A-Za-z0-9]+)")
JIRA_BLOCK_RE = re.compile(r"(\{code(?::[^}\n]+)?\}.*?\{code\}|\{noformat\}.*?\{noformat\})", re.DOTALL)
MD_FENCE_RE = re.compile(r"```([A-Za-z0-9_+-]*)[ \t]*\r?\n(.*?)```", re.DOTALL)
CODE_LANGS = {
    "java", "kotlin", "kt", "python", "py", "xml", "json", "bash", "sh",
    "javascript", "js", "ts", "typescript", "sql", "yaml", "yml", "c", "cpp", "groovy",
}


def is_ai_comment(body: str | None) -> bool:
    txt = body or ""
    return (AI_HEADER_PREFIX in txt) or (LEGACY_AI_MARK_START in txt)


def _convert_md_fence(m: re.Match) -> str:
    lang = (m.group(1) or "").strip().lower()
    content = m.group(2).strip("\r\n")
    if lang == "kt":
        lang = "kotlin"
    elif lang == "py":
        lang = "python"
    elif lang == "sh":
        lang = "bash"
    elif lang == "js":
        lang = "javascript"
    if lang in CODE_LANGS:
        return f"{{code:{lang}}}\n{content}\n{{code}}"
    return f"{{noformat}}\n{content}\n{{noformat}}"


def _normalize_inline_segment(seg: str) -> str:
    # 移除残留流程标记与 HTML 注释
    seg = re.sub(r"<!--[\s\S]*?-->", "", seg)
    seg = seg.replace(LEGACY_AI_MARK_START, "").replace(LEGACY_AI_MARK_END, "")
    # Markdown 二级及以上标题 (## ~ ######) -> h4. （保留单 # 作为 Jira 有序列表）
    seg = re.sub(r"(?m)^[ \t]*#{2,6}[ \t]+(.+?)[ \t]*$", r"h4. \1", seg)
    # 行首 "- " 无序列表 -> "* "
    seg = re.sub(r"(?m)^[ \t]*-[ \t]+", "* ", seg)
    # Markdown 双星号加粗 -> Jira 单星号加粗
    seg = re.sub(r"\*\*([^\*\n]+?)\*\*", r"*\1*", seg)
    # Markdown 行内反引号 -> Jira 等宽 {{...}}（若内容含 { 或 } 则直接剥去反引号避免冲突）
    def _repl_code(cm: re.Match) -> str:
        inner = cm.group(1)
        if "{" in inner or "}" in inner:
            return inner
        return f"{{{{{inner}}}}}"

    seg = re.sub(r"`([^`\n]+)`", _repl_code, seg)
    return seg


def normalize_jira_markup(text: str) -> str:
    """将评论正文规范化为 Jira Wiki Markup，移除 Markdown 残留与多余符号。"""
    cleaned = text.replace("\r\n", "\n").strip()
    # 先把 Markdown 围栏代码块转成 Jira {code:lang} / {noformat}
    cleaned = MD_FENCE_RE.sub(_convert_md_fence, cleaned)
    # 保护所有 {code}...{code} 与 {noformat}...{noformat} 块，仅对块外文本做行内规范化
    parts = JIRA_BLOCK_RE.split(cleaned)
    out: list[str] = []
    for idx, part in enumerate(parts):
        if idx % 2 == 1:
            out.append(part)
        else:
            out.append(_normalize_inline_segment(part))
    result = "".join(out)
    result = re.sub(r"\n{3,}", "\n\n", result).strip()
    return result


def sanitize_plain_field(text: str) -> str:
    """清洗纯文本字段（如原因分析、解决措施），移除 Markdown/Wiki 符号。"""
    s = text.replace("\r\n", "\n").strip()
    s = re.sub(r"<!--[\s\S]*?-->", "", s)
    s = s.replace(LEGACY_AI_MARK_START, "").replace(LEGACY_AI_MARK_END, "")
    s = re.sub(r"\{code(?::[^}\n]+)?\}|\{code\}|\{noformat\}", "", s)
    s = re.sub(r"```[A-Za-z0-9_+-]*\n?", "", s).replace("```", "")
    s = re.sub(r"\{\{([^}\n]+)\}\}", r"\1", s)
    s = re.sub(r"\*\*([^\*\n]+?)\*\*", r"\1", s)
    s = re.sub(r"`([^`\n]+)`", r"\1", s)
    s = re.sub(r"(?m)^h[1-6]\.\s*", "", s)
    s = re.sub(r"(?m)^#{1,6}\s*", "", s)
    s = re.sub(r"\n{3,}", "\n\n", s).strip()
    return s


def now_cn_str() -> str:
    return datetime.now(CN_TZ).strftime("%Y-%m-%d %H:%M:%S +08:00")


def parse_jira_ts(ts: str | None) -> datetime | None:
    if not ts:
        return None
    for fmt in ("%Y-%m-%dT%H:%M:%S.%f%z", "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%S.%fZ"):
        try:
            dt = datetime.strptime(ts, fmt)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return None


def safe_filename(name: str, fallback: str = "attachment") -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\r\n]+', "_", (name or "").strip())
    return (cleaned or fallback)[:140]


def load_jira_config() -> tuple[str, str]:
    if not CONFIG_PATH.exists():
        raise RuntimeError(f"Jira 配置文件不存在: {CONFIG_PATH}")
    with CONFIG_PATH.open("r", encoding="utf-8") as f:
        cfg = json.load(f)
    base_url = (cfg.get("base_url") or "").rstrip("/")
    token = cfg.get("password") or ""
    if not base_url or not token:
        raise RuntimeError(f"Jira 配置缺少 base_url 或 password: {CONFIG_PATH}")
    return base_url, token


class JiraClient:
    def __init__(self, base_url: str, token: str):
        self.base_url = base_url.rstrip("/")
        self._token = token

    def request_json(
        self, method: str, path_or_url: str, payload: dict | None = None
    ) -> dict | list | None:
        url = (
            path_or_url
            if path_or_url.startswith("http")
            else f"{self.base_url}{path_or_url}"
        )
        headers = {
            "Authorization": f"Bearer {self._token}",
            "Accept": "application/json",
        }
        data = None
        if payload is not None:
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json; charset=utf-8"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                raw = resp.read()
                if not raw:
                    return None
                return json.loads(raw.decode("utf-8"))
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"Jira HTTP {e.code} {method} {url}: {body[:500]}") from e
        except urllib.error.URLError as e:
            raise RuntimeError(f"Jira 网络错误 {method} {url}: {e.reason}") from e

    def download_to(self, url: str, dest: Path) -> int:
        req = urllib.request.Request(
            url,
            headers={"Authorization": f"Bearer {self._token}"},
            method="GET",
        )
        with urllib.request.urlopen(req, timeout=60) as resp:
            content = resp.read()
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(content)
        return len(content)


def load_state(state_file: Path) -> dict:
    if not state_file.exists():
        return {"issues": {}}
    try:
        with state_file.open("r", encoding="utf-8") as f:
            data = json.load(f)
            if isinstance(data, dict):
                data.setdefault("issues", {})
                return data
    except Exception:
        pass
    return {"issues": {}}


def save_state(state_file: Path, state: dict) -> None:
    state_file.parent.mkdir(parents=True, exist_ok=True)
    tmp = state_file.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)
    tmp.replace(state_file)


def evaluate_idempotency(issue: dict) -> dict:
    fields = issue.get("fields") or {}
    status = ((fields.get("status") or {}).get("name")) or ""
    updated_dt = parse_jira_ts(fields.get("updated"))
    comments = ((fields.get("comment") or {}).get("comments")) or []

    ai_comments = []
    human_comments = []
    for c in comments:
        body = c.get("body") or ""
        c_dt = parse_jira_ts(c.get("updated") or c.get("created"))
        entry = (c_dt, str(c.get("id") or ""), c)
        if is_ai_comment(body):
            ai_comments.append(entry)
        else:
            human_comments.append(entry)

    latest_ai_dt = max((x[0] for x in ai_comments if x[0] is not None), default=None)
    latest_ai_id = (
        max((x for x in ai_comments if x[0] is not None), key=lambda x: x[0])[1]
        if any(x[0] is not None for x in ai_comments)
        else (ai_comments[-1][1] if ai_comments else None)
    )
    latest_human_dt = max(
        (x[0] for x in human_comments if x[0] is not None), default=None
    )

    has_newer_human = (
        latest_human_dt is not None
        and latest_ai_dt is not None
        and latest_human_dt > latest_ai_dt
    )

    if status in {"Pre-release", "Verified", "Closed"}:
        if has_newer_human:
            return {
                "action_needed": True,
                "reason": "newer_human_comment_after_ai",
                "latest_ai_comment_id": latest_ai_id,
            }
        return {
            "action_needed": False,
            "skip_reason": "status_advanced",
            "latest_ai_comment_id": latest_ai_id,
        }

    if ai_comments and latest_ai_dt is not None:
        if has_newer_human:
            return {
                "action_needed": True,
                "reason": "newer_human_comment_after_ai",
                "latest_ai_comment_id": latest_ai_id,
            }
        if updated_dt is not None:
            delta_sec = (updated_dt - latest_ai_dt).total_seconds()
            if delta_sec <= 60:
                return {
                    "action_needed": False,
                    "skip_reason": "already_evaluated_no_update",
                    "latest_ai_comment_id": latest_ai_id,
                }
            return {
                "action_needed": True,
                "reason": f"issue_updated_after_ai_{int(delta_sec)}s",
                "latest_ai_comment_id": latest_ai_id,
            }
        return {
            "action_needed": False,
            "skip_reason": "already_evaluated_no_update",
            "latest_ai_comment_id": latest_ai_id,
        }

    return {
        "action_needed": True,
        "reason": "not_yet_evaluated",
        "latest_ai_comment_id": None,
    }


def cmd_scan(args: argparse.Namespace) -> int:
    base_url, token = load_jira_config()
    client = JiraClient(base_url, token)

    flt = client.request_json("GET", f"/rest/api/2/filter/{args.filter_id}")
    jql = (flt or {}).get("jql")
    if not jql:
        raise RuntimeError(f"Filter {args.filter_id} 未返回 JQL")

    res = client.request_json(
        "POST",
        "/rest/api/2/search",
        {
            "jql": jql,
            "maxResults": args.max_results,
            "fields": [
                "key",
                "summary",
                "status",
                "priority",
                "updated",
                "created",
                "assignee",
                "comment",
                "customfield_10402",
            ],
        },
    )
    state = load_state(Path(args.state_file))
    items = []
    for issue in (res or {}).get("issues") or []:
        key = issue.get("key")
        fields = issue.get("fields") or {}
        idem = evaluate_idempotency(issue)
        st_rec = (state.get("issues") or {}).get(key) or {}
        items.append(
            {
                "key": key,
                "summary": fields.get("summary") or "",
                "status": ((fields.get("status") or {}).get("name")) or "",
                "priority": ((fields.get("priority") or {}).get("name")) or "",
                "updated": fields.get("updated") or "",
                "assignee": ((fields.get("assignee") or {}).get("displayName")) or "",
                "root_cause": fields.get("customfield_10402") or "",
                "action_needed": idem["action_needed"],
                "skip_reason": idem.get("skip_reason"),
                "reason": idem.get("reason"),
                "latest_ai_comment_id": idem.get("latest_ai_comment_id"),
                "local_state": st_rec,
            }
        )

    out = {
        "filter_id": args.filter_id,
        "filter_name": (flt or {}).get("name") or "",
        "jql": jql,
        "total": (res or {}).get("total", len(items)),
        "actionable_count": sum(1 for x in items if x["action_needed"]),
        "scanned_at": now_cn_str(),
        "issues": items,
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def run_lark_cli(cmd_args: list[str], cwd: Path) -> tuple[int, str, str]:
    exe = "lark-cli.ps1"
    full_cmd = ["powershell", "-NoProfile", "-Command", " ".join(cmd_args)]
    proc = subprocess.run(
        full_cmd,
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=180,
    )
    return proc.returncode, proc.stdout, proc.stderr


def parse_lark_json(stdout: str) -> dict | None:
    lines = [ln for ln in stdout.splitlines() if not ln.startswith("[lark-cli]")]
    joined = "\n".join(lines).strip()
    if not joined:
        return None
    idx = joined.find("{")
    if idx > 0:
        joined = joined[idx:]
    try:
        return json.loads(joined)
    except Exception:
        return None


def cmd_fetch(args: argparse.Namespace) -> int:
    base_url, token = load_jira_config()
    client = JiraClient(base_url, token)

    issue = client.request_json("GET", f"/rest/api/2/issue/{args.key}")
    transitions_resp = client.request_json(
        "GET", f"/rest/api/2/issue/{args.key}/transitions?expand=transitions.fields"
    )

    out_dir = Path(args.out)
    att_dir = out_dir / "attachments"
    out_dir.mkdir(parents=True, exist_ok=True)
    att_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "issue.json").write_text(
        json.dumps(issue, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    fields = (issue or {}).get("fields") or {}
    downloaded = []
    warnings = []

    for a in fields.get("attachment") or []:
        fname = safe_filename(a.get("filename") or f"att_{a.get('id')}")
        dest = att_dir / fname
        size = int(a.get("size") or 0)
        if size > args.max_bytes:
            warnings.append(f"Jira 附件超过上限({size}B)，已跳过: {fname}")
            continue
        try:
            nbytes = client.download_to(a.get("content"), dest)
            downloaded.append({"source": "jira", "name": fname, "path": str(dest), "bytes": nbytes})
        except Exception as e:
            warnings.append(f"Jira 附件下载失败({fname}): {e}")

    # 从描述与评论提取飞书文件链接并用 lark-cli bot 下载
    corpus = [fields.get("description") or ""]
    for c in ((fields.get("comment") or {}).get("comments")) or []:
        corpus.append(c.get("body") or "")
    tokens_seen: dict[str, str] = {}
    for text in corpus:
        for m in FEISHU_FILE_RE.finditer(text):
            tok = m.group(1)
            if tok not in tokens_seen:
                tokens_seen[tok] = m.group(0)

    for tok, feishu_url in tokens_seen.items():
        rc, stdout, stderr = run_lark_cli(
            ["lark-cli", "drive", "+inspect", "--as", "bot", "--url", f"'{feishu_url}'"],
            att_dir,
        )
        info = parse_lark_json(stdout)
        title = None
        if info and info.get("ok") and isinstance(info.get("data"), dict):
            title = info["data"].get("title")
        target_name = safe_filename(title or f"feishu_{tok}")
        if (att_dir / target_name).exists() and (att_dir / target_name).stat().st_size > 0:
            downloaded.append(
                {
                    "source": "feishu_cached",
                    "token": tok,
                    "name": target_name,
                    "path": str(att_dir / target_name),
                    "bytes": (att_dir / target_name).stat().st_size,
                }
            )
            continue
        rc_dl, out_dl, err_dl = run_lark_cli(
            [
                "lark-cli",
                "drive",
                "+download",
                "--as",
                "bot",
                "--file-token",
                f"'{tok}'",
                "--output",
                f"'./{target_name}'",
            ],
            att_dir,
        )
        dl_info = parse_lark_json(out_dl)
        dest_path = att_dir / target_name
        if rc_dl == 0 and dl_info and dl_info.get("ok") and dest_path.exists():
            downloaded.append(
                {
                    "source": "feishu",
                    "token": tok,
                    "name": target_name,
                    "path": str(dest_path),
                    "bytes": dest_path.stat().st_size,
                }
            )
        else:
            warnings.append(
                f"飞书文件下载失败({tok}): rc={rc_dl} {(err_dl or out_dl)[:300]}"
            )

    summary = {
        "key": (issue or {}).get("key"),
        "summary": fields.get("summary") or "",
        "status": ((fields.get("status") or {}).get("name")) or "",
        "priority": ((fields.get("priority") or {}).get("name")) or "",
        "assignee": ((fields.get("assignee") or {}).get("displayName")) or "",
        "reporter": ((fields.get("reporter") or {}).get("displayName")) or "",
        "updated": fields.get("updated") or "",
        "description": fields.get("description") or "",
        "comments": [
            {
                "id": c.get("id"),
                "author": ((c.get("author") or {}).get("displayName")) or "",
                "created": c.get("created"),
                "updated": c.get("updated"),
                "body": c.get("body") or "",
            }
            for c in (((fields.get("comment") or {}).get("comments")) or [])
        ],
        "available_transitions": [
            {
                "id": t.get("id"),
                "name": t.get("name"),
                "to": ((t.get("to") or {}).get("name")) or "",
            }
            for t in ((transitions_resp or {}).get("transitions")) or []
        ],
        "downloaded_attachments": downloaded,
        "warnings": warnings,
        "issue_json_path": str(out_dir / "issue.json"),
        "attachments_dir": str(att_dir),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


def read_text_arg(text: str | None, file_path: str | None, label: str) -> str:
    if file_path:
        return Path(file_path).read_text(encoding="utf-8").strip()
    if text is not None:
        return text.strip()
    raise RuntimeError(f"必须提供 {label} 或对应文件路径")


def wrap_ai_comment(body: str) -> str:
    norm = normalize_jira_markup(body)
    first_line = norm.splitlines()[0].strip() if norm else ""
    if first_line.startswith(AI_HEADER_PREFIX):
        return norm
    return f"{AI_HEADER_PREFIX}（{now_cn_str()}）\n\n{norm}"


def cmd_comment(args: argparse.Namespace) -> int:
    raw_body = read_text_arg(args.text, args.file, "--text")
    wrapped_body = wrap_ai_comment(raw_body)

    root_cause: str | None = None
    if args.root_cause_file:
        root_cause = sanitize_plain_field(Path(args.root_cause_file).read_text(encoding="utf-8"))
    elif args.root_cause is not None:
        root_cause = sanitize_plain_field(args.root_cause)

    base_url, token = load_jira_config()
    client = JiraClient(base_url, token)

    comments_resp = client.request_json("GET", f"/rest/api/2/issue/{args.key}/comment")
    all_comments = (comments_resp or {}).get("comments") or []
    latest_ai_idx = None
    latest_ai = None
    for idx, c in enumerate(all_comments):
        if is_ai_comment(c.get("body")):
            latest_ai_idx = idx
            latest_ai = c

    has_newer_human = False
    if latest_ai_idx is not None:
        has_newer_human = any(
            not is_ai_comment(c.get("body")) for c in all_comments[latest_ai_idx + 1 :]
        )

    # 若已有新的人工评论（或显式 --append），严禁覆盖历史 AI 评论，改为在末尾追加新评论
    existing = None if (getattr(args, "append", False) or has_newer_human) else latest_ai
    if existing:
        action = "update_comment"
    elif latest_ai is not None:
        action = "append_comment"
    else:
        action = "create_comment"

    result: dict = {
        "key": args.key,
        "dry_run": args.dry_run,
        "action": action,
        "existing_comment_id": existing.get("id") if existing else None,
        "latest_ai_comment_id": latest_ai.get("id") if latest_ai else None,
        "has_newer_human_comment": has_newer_human,
        "root_cause_updated": False,
    }

    if args.dry_run:
        result["preview_body"] = wrapped_body
        result["preview_root_cause"] = root_cause
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0

    if existing:
        cid = existing["id"]
        updated = client.request_json(
            "PUT",
            f"/rest/api/2/issue/{args.key}/comment/{cid}",
            {"body": wrapped_body},
        )
        result["comment_id"] = (updated or {}).get("id") or cid
    else:
        created = client.request_json(
            "POST",
            f"/rest/api/2/issue/{args.key}/comment",
            {"body": wrapped_body},
        )
        result["comment_id"] = (created or {}).get("id")

    if root_cause:
        client.request_json(
            "PUT",
            f"/rest/api/2/issue/{args.key}",
            {"fields": {"customfield_10402": root_cause}},
        )
        result["root_cause_updated"] = True

    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


TARGET_ALIASES = {
    "accept": ("ACCEPT", "IN PROCESS"),
    "in-process": ("ACCEPT", "IN PROCESS"),
    "pre-release": ("Pre-release", "Pre-release"),
    "rejected": ("Rejected", "challenge"),
    "challenge": ("Rejected", "challenge"),
}


def cmd_transition(args: argparse.Namespace) -> int:
    target_key = args.to.strip().lower()
    if target_key not in TARGET_ALIASES:
        raise RuntimeError(f"不支持的目标转换: {args.to}")
    expected_tr_name, expected_status = TARGET_ALIASES[target_key]

    base_url, token = load_jira_config()
    client = JiraClient(base_url, token)

    issue = client.request_json(
        "GET", f"/rest/api/2/issue/{args.key}?fields=status"
    )
    current_status = ((((issue or {}).get("fields") or {}).get("status") or {}).get("name")) or ""

    if current_status.lower() == expected_status.lower():
        print(
            json.dumps(
                {
                    "key": args.key,
                    "current_status": current_status,
                    "target_status": expected_status,
                    "skipped": True,
                    "reason": "already_in_target_status",
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    tr_resp = client.request_json(
        "GET", f"/rest/api/2/issue/{args.key}/transitions?expand=transitions.fields"
    )
    transitions = (tr_resp or {}).get("transitions") or []
    matched = None
    for t in transitions:
        t_name = (t.get("name") or "").strip().lower()
        t_to = ((t.get("to") or {}).get("name") or "").strip().lower()
        if t_name == expected_tr_name.lower() or t_to == expected_status.lower():
            matched = t
            break

    if not matched:
        avail = [
            {"id": t.get("id"), "name": t.get("name"), "to": (t.get("to") or {}).get("name")}
            for t in transitions
        ]
        raise RuntimeError(
            f"工单 {args.key} 当前状态 '{current_status}' 不允许转换到 '{args.to}'，可用转换: {json.dumps(avail, ensure_ascii=False)}"
        )

    payload: dict = {"transition": {"id": str(matched["id"])}}
    extra_fields: dict = {}
    avail_fields = matched.get("fields") or {}
    if args.root_cause and "customfield_10402" in avail_fields:
        extra_fields["customfield_10402"] = sanitize_plain_field(args.root_cause)
    if args.solution and "customfield_11202" in avail_fields:
        extra_fields["customfield_11202"] = sanitize_plain_field(args.solution)
    if extra_fields:
        payload["fields"] = extra_fields

    out = {
        "key": args.key,
        "from_status": current_status,
        "transition_id": matched.get("id"),
        "transition_name": matched.get("name"),
        "to_status": (matched.get("to") or {}).get("name"),
        "dry_run": args.dry_run,
        "skipped": False,
    }
    if args.dry_run:
        out["payload"] = payload
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0

    client.request_json("POST", f"/rest/api/2/issue/{args.key}/transitions", payload)
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def _load_module_assignees() -> dict[str, tuple[str, str]]:
    """Load optional module->(username, display) mapping from jira_config.json."""
    mapping: dict[str, tuple[str, str]] = {}
    if not CONFIG_PATH.exists():
        return mapping
    try:
        raw = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        for k, v in (raw.get("module_assignees") or {}).items():
            if isinstance(v, dict) and v.get("user"):
                mapping[str(k)] = (str(v["user"]), str(v.get("display") or v["user"]))
                mapping[str(k).lower()] = (str(v["user"]), str(v.get("display") or v["user"]))
            elif isinstance(v, str) and v.strip():
                mapping[str(k)] = (v.strip(), v.strip())
                mapping[str(k).lower()] = (v.strip(), v.strip())
    except Exception:
        pass
    return mapping


def cmd_assign(args: argparse.Namespace) -> int:
    if args.module:
        key = args.module.strip()
        module_map = _load_module_assignees()
        resolved = module_map.get(key) or module_map.get(key.lower())
        if not resolved:
            avail = " / ".join(sorted({k for k in module_map.keys() if k == k or True})) or "（未在 jira_config.json 配置 module_assignees）"
            raise RuntimeError(f"未知模块 '{args.module}'，请在 jira_config.json 的 module_assignees 中配置，当前可用: {avail}")
        target_user, target_display = resolved
    elif args.user:
        target_user = args.user.strip()
        target_display = target_user
    else:
        raise RuntimeError("必须指定 --module 或 --user")

    base_url, token = load_jira_config()
    client = JiraClient(base_url, token)

    issue = client.request_json("GET", f"/rest/api/2/issue/{args.key}?fields=assignee")
    cur = ((issue or {}).get("fields") or {}).get("assignee") or {}
    cur_name = cur.get("name") or ""
    cur_display = cur.get("displayName") or ""

    if cur_name == target_user:
        print(
            json.dumps(
                {
                    "key": args.key,
                    "from_assignee": cur_name,
                    "from_display": cur_display,
                    "to_username": target_user,
                    "to_display_name": target_display,
                    "skipped": True,
                    "dry_run": args.dry_run,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    out = {
        "key": args.key,
        "from_assignee": cur_name,
        "from_display": cur_display,
        "to_username": target_user,
        "to_display_name": target_display,
        "skipped": False,
        "dry_run": args.dry_run,
    }
    if not args.dry_run:
        client.request_json(
            "PUT",
            f"/rest/api/2/issue/{args.key}/assignee",
            {"name": target_user},
        )
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def cmd_record_state(args: argparse.Namespace) -> int:
    state_file = Path(args.state_file)
    state = load_state(state_file)
    rec = {
        "key": args.key,
        "verdict": args.verdict,
        "confidence": args.confidence,
        "status": args.status,
        "report": args.report,
        "updated_at": now_cn_str(),
    }
    if args.fix_log:
        rec["fix_log"] = args.fix_log
    if args.commit:
        rec["commit"] = args.commit
    state.setdefault("issues", {})[args.key] = rec
    save_state(state_file, state)
    print(json.dumps({"ok": True, "state_file": str(state_file), "record": rec}, ensure_ascii=False, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="Jira 自动化工作流 CLI")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_scan = sub.add_parser("scan", help="扫描 Filter 下的 Jira 工单并判定是否需要处理")
    p_scan.add_argument("--filter-id", default=os.environ.get("JIRA_DEFAULT_FILTER_ID", "10002"))
    p_scan.add_argument("--max-results", type=int, default=50)
    p_scan.add_argument("--state-file", default=str(DEFAULT_STATE_FILE))
    p_scan.set_defaults(func=cmd_scan)

    p_fetch = sub.add_parser("fetch", help="拉取工单详情、Jira 附件和飞书日志附件")
    p_fetch.add_argument("key")
    p_fetch.add_argument("--out", required=True)
    p_fetch.add_argument("--max-bytes", type=int, default=200 * 1024 * 1024)
    p_fetch.set_defaults(func=cmd_fetch)

    p_cmt = sub.add_parser("comment", help="幂等写入或更新 [AI-Workflow] 评论及原因分析")
    p_cmt.add_argument("key")
    p_cmt.add_argument("--text", default=None)
    p_cmt.add_argument("--file", default=None)
    p_cmt.add_argument("--root-cause", default=None)
    p_cmt.add_argument("--root-cause-file", default=None)
    p_cmt.add_argument("--append", action="store_true", help="强制追加新评论，不覆盖历史 AI 评论")
    p_cmt.add_argument("--dry-run", action="store_true")
    p_cmt.set_defaults(func=cmd_comment)

    p_tr = sub.add_parser("transition", help="动态流转 Jira 状态")
    p_tr.add_argument("key")
    p_tr.add_argument("--to", required=True, choices=["accept", "in-process", "pre-release", "rejected", "challenge"])
    p_tr.add_argument("--root-cause", default=None)
    p_tr.add_argument("--solution", default=None)
    p_tr.add_argument("--dry-run", action="store_true")
    p_tr.set_defaults(func=cmd_transition)

    p_as = sub.add_parser("assign", help="按模块或用户名改派 Jira 经办人")
    p_as.add_argument("key")
    p_as.add_argument("--module", default=None, help="语音主链路 / 语音适配层 / VPA")
    p_as.add_argument("--user", default=None, help="目标 Jira 用户名")
    p_as.add_argument("--dry-run", action="store_true")
    p_as.set_defaults(func=cmd_assign)

    p_st = sub.add_parser("record-state", help="记录本地工单状态")
    p_st.add_argument("key")
    p_st.add_argument("--verdict", required=True)
    p_st.add_argument("--confidence", required=True)
    p_st.add_argument("--status", required=True)
    p_st.add_argument("--report", required=True)
    p_st.add_argument("--fix-log", default=None)
    p_st.add_argument("--commit", default=None)
    p_st.add_argument("--state-file", default=str(DEFAULT_STATE_FILE))
    p_st.set_defaults(func=cmd_record_state)

    return ap


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8")
    ap = build_parser()
    args = ap.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
