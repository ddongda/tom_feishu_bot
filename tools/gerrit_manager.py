#!/usr/bin/env python3
"""Gerrit Management Client & CLI (stdlib only).

Supports reading repositories, searching changes, inspecting change details
and unified diffs (for AI-assisted Code Review), posting Code-Review scores /
comments, and submitting changes with strict safety guards.

Configuration lookup order:
  1. GERRIT_CONFIG_FILE env var (JSON)
  2. <repo_root>/plugins/gerrit_manager/config.json (gitignored)
  3. Environment variables: GERRIT_BASE_URL, GERRIT_USERNAME, GERRIT_TOKEN
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import re
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = REPO_ROOT / "plugins" / "gerrit_manager" / "config.json"
DEFAULT_BASE_URL = "https://gerrit.example.internal"
DEFAULT_TIMEOUT = 20

CHANGE_URL_RE = re.compile(r"/\+/(\d+)(?:/\d+)?(?:[/?#]|$)")


class GerritApiError(RuntimeError):
    """Raised when Gerrit REST API returns an error."""

    def __init__(self, message: str, status_code: Optional[int] = None):
        super().__init__(message)
        self.status_code = status_code


@dataclass
class GerritAccount:
    username: str
    token: str
    label: str = ""

    def masked_token(self) -> str:
        if not self.token:
            return "<empty>"
        if len(self.token) <= 8:
            return "****"
        return f"{self.token[:4]}****{self.token[-4:]}"


@dataclass
class GerritConfig:
    base_url: str
    default_account: str
    accounts: Dict[str, GerritAccount]
    timeout: int = DEFAULT_TIMEOUT
    verify_ssl: bool = True


def parse_change_id(raw: str) -> str:
    """Accept a numeric change ID, full Gerrit Change URL, or Change-Id string."""
    text = (raw or "").strip()
    if not text:
        raise GerritApiError("Change 单号或链接不能为空。")
    m = CHANGE_URL_RE.search(text)
    if m:
        return m.group(1)
    if text.startswith("#") and text[1:].isdigit():
        return text[1:]
    return text


def _load_dotenv_if_present() -> Dict[str, str]:
    env_path = REPO_ROOT / ".env"
    values: Dict[str, str] = {}
    if not env_path.is_file():
        return values
    try:
        for raw_line in env_path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            values[k.strip()] = v.strip().strip('"').strip("'")
    except Exception:
        pass
    return values


def load_config(config_path: Optional[Path] = None) -> GerritConfig:
    dotenv = _load_dotenv_if_present()

    def _get_env(key: str, default: str = "") -> str:
        return os.environ.get(key) or dotenv.get(key) or default

    cfg_file = config_path
    if cfg_file is None:
        env_cfg = _get_env("GERRIT_CONFIG_FILE")
        cfg_file = Path(env_cfg) if env_cfg else DEFAULT_CONFIG_PATH

    raw: Dict[str, Any] = {}
    if cfg_file.is_file():
        raw = json.loads(cfg_file.read_text(encoding="utf-8"))

    base_url = (_get_env("GERRIT_BASE_URL") or raw.get("base_url") or DEFAULT_BASE_URL).rstrip("/")
    timeout = int(raw.get("timeout", DEFAULT_TIMEOUT))
    verify_ssl = bool(raw.get("verify_ssl", True))

    accounts: Dict[str, GerritAccount] = {}
    for name, info in (raw.get("accounts") or {}).items():
        if not isinstance(info, dict):
            continue
        username = str(info.get("username") or name).strip()
        token = str(info.get("token") or "").strip()
        label = str(info.get("label") or username)
        if username and token:
            accounts[name] = GerritAccount(username=username, token=token, label=label)

    # Single-account flat fallback or env override
    env_user = _get_env("GERRIT_USERNAME") or str(raw.get("username") or "").strip()
    env_token = _get_env("GERRIT_TOKEN") or str(raw.get("token") or "").strip()
    if env_user and env_token and env_user not in accounts:
        accounts[env_user] = GerritAccount(username=env_user, token=env_token, label=env_user)

    default_acct = (
        _get_env("GERRIT_DEFAULT_ACCOUNT")
        or raw.get("default_account")
        or (next(iter(accounts), ""))
    )

    return GerritConfig(
        base_url=base_url,
        default_account=default_acct,
        accounts=accounts,
        timeout=timeout,
        verify_ssl=verify_ssl,
    )


class GerritClient:
    """HTTP Basic Auth client for Gerrit REST API (/a/...)."""

    def __init__(self, config: Optional[GerritConfig] = None):
        self.config = config or load_config()
        self._ssl_ctx = ssl.create_default_context() if self.config.verify_ssl else ssl._create_unverified_context()

    def resolve_account(self, account: Optional[str] = None) -> GerritAccount:
        if not self.config.accounts:
            raise GerritApiError(
                f"未配置任何 Gerrit 账号 Token，请检查 {DEFAULT_CONFIG_PATH} 或环境变量。"
            )
        chosen = (account or "").strip() or self.config.default_account
        if chosen not in self.config.accounts:
            avail = ", ".join(sorted(self.config.accounts.keys()))
            raise GerritApiError(f"未知 Gerrit 账号 '{chosen}'，可用账号：{avail}")
        return self.config.accounts[chosen]

    def _request(
        self,
        method: str,
        path: str,
        account: Optional[str] = None,
        params: Optional[List[Tuple[str, str]]] = None,
        body: Optional[Dict[str, Any]] = None,
    ) -> Any:
        acct = self.resolve_account(account)
        url = f"{self.config.base_url}{path}"
        if params:
            qs = urllib.parse.urlencode(params, quote_via=urllib.parse.quote)
            url = f"{url}?{qs}"

        auth_b64 = base64.b64encode(f"{acct.username}:{acct.token}".encode("utf-8")).decode("ascii")
        headers = {
            "Authorization": f"Basic {auth_b64}",
            "Accept": "application/json",
        }
        data_bytes: Optional[bytes] = None
        if body is not None:
            headers["Content-Type"] = "application/json; charset=utf-8"
            data_bytes = json.dumps(body, ensure_ascii=False).encode("utf-8")

        req = urllib.request.Request(url=url, data=data_bytes, headers=headers, method=method.upper())
        try:
            with urllib.request.urlopen(req, timeout=self.config.timeout, context=self._ssl_ctx) as resp:
                raw_text = resp.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as e:
            err_body = ""
            try:
                err_body = e.read().decode("utf-8", errors="replace").strip()
            except Exception:
                pass
            raise GerritApiError(
                f"HTTP {e.code} 请求失败 ({method} {path}): {err_body[:300]}",
                status_code=e.code,
            ) from None
        except urllib.error.URLError as e:
            raise GerritApiError(f"无法连接 Gerrit 服务 {self.config.base_url}: {e.reason}") from None
        except TimeoutError:
            raise GerritApiError(f"请求 Gerrit 超时 ({self.config.timeout}s): {method} {path}") from None

        if raw_text.startswith(")]}'"):
            raw_text = raw_text.split("\n", 1)[1] if "\n" in raw_text else ""
        if not raw_text.strip():
            return {}
        try:
            return json.loads(raw_text)
        except json.JSONDecodeError:
            return {"raw": raw_text}

    # ------------------------------------------------------------------
    # Read operations
    # ------------------------------------------------------------------
    def whoami(self, account: Optional[str] = None) -> Dict[str, Any]:
        res = self._request("GET", "/a/accounts/self", account=account)
        return res if isinstance(res, dict) else {}

    def list_projects(
        self, query: str = "", limit: int = 30, account: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        params: List[Tuple[str, str]] = [("n", str(min(max(limit, 1), 200)))]
        if query.strip():
            params.append(("r", f".*{re.escape(query.strip())}.*"))
        res = self._request("GET", "/a/projects/", account=account, params=params)
        if not isinstance(res, dict):
            return []
        items = []
        for name, meta in res.items():
            if not isinstance(meta, dict):
                meta = {}
            items.append({
                "name": name,
                "id": meta.get("id", name),
                "state": meta.get("state", "ACTIVE"),
                "description": meta.get("description", ""),
            })
        return items

    def list_changes(
        self,
        query: str = "status:open (reviewer:self OR owner:self)",
        limit: int = 15,
        account: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        params: List[Tuple[str, str]] = [
            ("q", query),
            ("n", str(min(max(limit, 1), 100))),
            ("o", "LABELS"),
            ("o", "DETAILED_ACCOUNTS"),
            ("o", "SUBMITTABLE"),
        ]
        res = self._request("GET", "/a/changes/", account=account, params=params)
        return res if isinstance(res, list) else []

    def get_change_detail(self, change_ref: str, account: Optional[str] = None) -> Dict[str, Any]:
        cid = parse_change_id(change_ref)
        params = [
            ("o", "CURRENT_REVISION"),
            ("o", "CURRENT_COMMIT"),
            ("o", "CURRENT_FILES"),
            ("o", "CURRENT_ACTIONS"),
            ("o", "CHANGE_ACTIONS"),
            ("o", "LABELS"),
            ("o", "DETAILED_LABELS"),
            ("o", "DETAILED_ACCOUNTS"),
            ("o", "SUBMITTABLE"),
            ("o", "SUBMIT_REQUIREMENTS"),
            ("o", "MESSAGES"),
        ]
        res = self._request("GET", f"/a/changes/{urllib.parse.quote(cid, safe='')}/detail", account=account, params=params)
        return res if isinstance(res, dict) else {}

    def get_change_files(self, change_ref: str, account: Optional[str] = None) -> Dict[str, Any]:
        cid = parse_change_id(change_ref)
        res = self._request("GET", f"/a/changes/{urllib.parse.quote(cid, safe='')}/revisions/current/files", account=account)
        return res if isinstance(res, dict) else {}

    def get_file_diff(self, change_ref: str, file_path: str, account: Optional[str] = None) -> Dict[str, Any]:
        cid = parse_change_id(change_ref)
        enc_cid = urllib.parse.quote(cid, safe="")
        enc_file = urllib.parse.quote(file_path, safe="")
        res = self._request("GET", f"/a/changes/{enc_cid}/revisions/current/files/{enc_file}/diff", account=account)
        return res if isinstance(res, dict) else {}

    def get_unified_diff(
        self,
        change_ref: str,
        file_filter: str = "",
        max_lines: int = 250,
        include_commit_msg: bool = False,
        account: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Render clean unified diff text across changed files for Code Review."""
        files = self.get_change_files(change_ref, account=account)
        selected_files = []
        for fpath in files.keys():
            if fpath == "/COMMIT_MSG" and not include_commit_msg:
                continue
            if file_filter and file_filter.lower() not in fpath.lower():
                continue
            selected_files.append(fpath)

        rendered_parts: List[str] = []
        total_lines = 0
        truncated = False
        for fpath in selected_files:
            diff_obj = self.get_file_diff(change_ref, fpath, account=account)
            lines = _render_gerrit_diff_obj(fpath, diff_obj)
            if total_lines + len(lines) > max_lines:
                remain = max(0, max_lines - total_lines)
                if remain > 0:
                    rendered_parts.append("\n".join(lines[:remain]))
                truncated = True
                break
            rendered_parts.append("\n".join(lines))
            total_lines += len(lines)

        return {
            "change": parse_change_id(change_ref),
            "files": selected_files,
            "truncated": truncated,
            "diff": "\n\n".join(rendered_parts),
        }

    # ------------------------------------------------------------------
    # Write operations (Code Review / Submit / Rebase)
    # ------------------------------------------------------------------
    def post_review(
        self,
        change_ref: str,
        message: str = "",
        score: Optional[int] = None,
        label: str = "Code-Review",
        comments: Optional[Dict[str, List[Dict[str, Any]]]] = None,
        account: Optional[str] = None,
    ) -> Dict[str, Any]:
        cid = parse_change_id(change_ref)
        body: Dict[str, Any] = {}
        if message:
            body["message"] = message
        if score is not None:
            if score < -2 or score > 2:
                raise GerritApiError(f"评分 {score} 超出范围（应为 -2 ~ +2）。")
            body["labels"] = {label: score}
        if comments:
            body["comments"] = comments
        if not body:
            raise GerritApiError("评审内容不能为空：请至少提供 --message、--score 或 --comments-json。")
        res = self._request(
            "POST",
            f"/a/changes/{urllib.parse.quote(cid, safe='')}/revisions/current/review",
            account=account,
            body=body,
        )
        return res if isinstance(res, dict) else {}

    def check_submit_readiness(self, detail: Dict[str, Any]) -> Tuple[bool, str]:
        """Inspect a change detail dict and report whether current account can submit."""
        status = detail.get("status", "")
        if status != "NEW":
            return False, f"当前状态为 {status}，无法合入。"
        cur_rev_id = detail.get("current_revision") or ""
        cur_rev = (detail.get("revisions") or {}).get(cur_rev_id, {})
        submit_act = (cur_rev.get("actions") or {}).get("submit")
        if not detail.get("submittable"):
            unsat = [
                sr.get("name")
                for sr in (detail.get("submit_requirements") or [])
                if sr.get("status") == "UNSATISFIED"
            ]
            reason = f"未满足合入条件（缺少：{', '.join(unsat)}）" if unsat else "当前未满足合入条件 (submittable=False)"
            return False, reason
        if not submit_act:
            return False, "当前账号无 Submit 操作入口（可能无权合入该分支）。"
        if not submit_act.get("enabled"):
            return False, str(submit_act.get("title") or "Submit 操作未启用（权限不足或存在冲突）。")
        return True, "满足全部合入条件且当前账号具备 Submit 权限。"

    def submit_change(self, change_ref: str, account: Optional[str] = None) -> Dict[str, Any]:
        cid = parse_change_id(change_ref)
        detail = self.get_change_detail(cid, account=account)
        ok, reason = self.check_submit_readiness(detail)
        if not ok:
            raise GerritApiError(f"无法合入 Change #{cid}：{reason}")
        res = self._request(
            "POST",
            f"/a/changes/{urllib.parse.quote(cid, safe='')}/submit",
            account=account,
            body={},
        )
        return res if isinstance(res, dict) else {}

    def rebase_change(self, change_ref: str, account: Optional[str] = None) -> Dict[str, Any]:
        cid = parse_change_id(change_ref)
        res = self._request(
            "POST",
            f"/a/changes/{urllib.parse.quote(cid, safe='')}/rebase",
            account=account,
            body={},
        )
        return res if isinstance(res, dict) else {}


# ----------------------------------------------------------------------
# Diff & output formatters
# ----------------------------------------------------------------------
def _render_gerrit_diff_obj(file_path: str, diff_obj: Dict[str, Any]) -> List[str]:
    change_type = diff_obj.get("change_type", "MODIFIED")
    out = [f"=== {file_path} ({change_type}) ==="]
    for block in diff_obj.get("content") or []:
        if "ab" in block:
            ctx = block["ab"]
            if len(ctx) > 6:
                for line in ctx[:2]:
                    out.append(f"  {line}")
                out.append(f"  ... ({len(ctx) - 4} unchanged lines) ...")
                for line in ctx[-2:]:
                    out.append(f"  {line}")
            else:
                for line in ctx:
                    out.append(f"  {line}")
        else:
            for line in block.get("a") or []:
                out.append(f"- {line}")
            for line in block.get("b") or []:
                out.append(f"+ {line}")
    return out


def format_change_summary(ch: Dict[str, Any]) -> str:
    num = ch.get("_number", "?")
    status = ch.get("status", "")
    proj = ch.get("project", "")
    branch = ch.get("branch", "")
    subj = ch.get("subject", "")
    owner = (ch.get("owner") or {}).get("name") or (ch.get("owner") or {}).get("username") or "-"
    ins = ch.get("insertions", 0)
    dels = ch.get("deletions", 0)
    submittable = "✅可合入" if ch.get("submittable") else "⏳待评审/验证"

    labels = ch.get("labels") or {}
    lbl_parts = []
    for lname in ("Code-Review", "Verified", "Sonar-Verified"):
        lobj = labels.get(lname)
        if not isinstance(lobj, dict):
            continue
        if lobj.get("rejected"):
            lbl_parts.append(f"{lname}:-2/驳回")
        elif lobj.get("approved"):
            lbl_parts.append(f"{lname}:✅")
        elif lobj.get("recommended"):
            lbl_parts.append(f"{lname}:+1")
        elif lobj.get("disliked"):
            lbl_parts.append(f"{lname}:-1")
        else:
            lbl_parts.append(f"{lname}:0")
    lbl_str = " | ".join(lbl_parts)
    return (
        f"#{num} [{status}] ({submittable}) {proj}@{branch}\n"
        f"    标题: {subj}\n"
        f"    作者: {owner} | 改动: +{ins}/-{dels} | {lbl_str}"
    )


def format_change_detail(ch: Dict[str, Any], base_url: str) -> str:
    num = ch.get("_number", "?")
    proj = ch.get("project", "")
    url = f"{base_url}/c/{proj}/+/{num}"
    lines = [
        format_change_summary(ch),
        f"    链接: {url}",
    ]
    perm = ch.get("permitted_labels") or {}
    if perm:
        lines.append(f"    我可打分: {json.dumps(perm, ensure_ascii=False)}")

    srs = ch.get("submit_requirements") or []
    if srs:
        sr_str = ", ".join(f"{sr.get('name')}={sr.get('status')}" for sr in srs if sr.get("status") != "NOT_APPLICABLE")
        if sr_str:
            lines.append(f"    合入条件: {sr_str}")

    cur_rev_id = ch.get("current_revision") or ""
    cur_rev = (ch.get("revisions") or {}).get(cur_rev_id, {})
    files = cur_rev.get("files") or {}
    file_names = [f for f in files.keys() if f != "/COMMIT_MSG"]
    lines.append(f"    改动文件 ({len(file_names)}):")
    for fn in file_names[:15]:
        meta = files.get(fn) or {}
        lines.append(f"      - {fn} (+{meta.get('lines_inserted', 0)}/-{meta.get('lines_deleted', 0)})")
    if len(file_names) > 15:
        lines.append(f"      ... 共 {len(file_names)} 个文件")
    return "\n".join(lines)


def _require_yes(flag: bool, desc: str) -> None:
    if not flag:
        raise GerritApiError(f"安全拦截：'{desc}' 属于写操作/不可逆操作，必须显式传入 --yes 确认后方可执行。")


def _print_output(data: Any, as_json: bool, formatter=None) -> None:
    if as_json or formatter is None:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    else:
        print(formatter(data))


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Gerrit 管理 CLI（查仓库/查单/Diff/Code Review/Submit）")
    p.add_argument("--account", "-a", default=None, help="指定 Gerrit 账号（默认使用配置文件默认账号）")
    p.add_argument("--json", action="store_true", dest="as_json", help="以 JSON 格式输出")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("accounts", help="查看已配置的 Gerrit 账号（脱敏）")
    sub.add_parser("whoami", help="校验当前 Token 身份")

    sp = sub.add_parser("projects", help="查询 Gerrit 仓库列表")
    sp.add_argument("--query", "-q", default="", help="仓库名关键字过滤")
    sp.add_argument("--limit", "-n", type=int, default=30)

    sp = sub.add_parser("changes", help="查询 Gerrit Change 列表")
    sp.add_argument("--query", "-q", default="", help="自定义 Gerrit 查询语句")
    sp.add_argument("--mine", action="store_true", help="查看我提交的 open 单")
    sp.add_argument("--incoming", action="store_true", help="查看待我评审的 open 单（默认）")
    sp.add_argument("--limit", "-n", type=int, default=15)

    sp = sub.add_parser("detail", help="查看 Change 详情、合入条件与改动文件")
    sp.add_argument("change", help="Change 单号或完整 URL")

    sp = sub.add_parser("diff", help="拉取 Change 的 Unified Diff（用于 Code Review）")
    sp.add_argument("change", help="Change 单号或完整 URL")
    sp.add_argument("--file", "-f", default="", help="按文件路径关键字过滤")
    sp.add_argument("--max-lines", type=int, default=250)
    sp.add_argument("--include-commit-msg", action="store_true")

    sp = sub.add_parser("review", help="提交 Code Review 评分与评论")
    sp.add_argument("change", help="Change 单号或完整 URL")
    sp.add_argument("--score", "-s", type=int, choices=[-2, -1, 0, 1, 2], default=None, help="Code-Review 分数")
    sp.add_argument("--label", default="Code-Review", help="标签名，默认 Code-Review")
    sp.add_argument("--message", "-m", default="", help="总评内容")
    sp.add_argument("--comments-json", default="", help="行级评论 JSON（Gerrit comments 格式）")
    sp.add_argument("--yes", action="store_true", help="确认提交评审")

    sp = sub.add_parser("submit", help="合入代码（Submit，不可撤回！）")
    sp.add_argument("change", help="Change 单号或完整 URL")
    sp.add_argument("--yes", action="store_true", help="确认执行不可撤回的合入操作")

    sp = sub.add_parser("rebase", help="在 Gerrit 上 Rebase Change")
    sp.add_argument("change", help="Change 单号或完整 URL")
    sp.add_argument("--yes", action="store_true", help="确认 Rebase")

    return p


def main(argv: Optional[List[str]] = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8")
            sys.stderr.reconfigure(encoding="utf-8")
        except Exception:
            pass

    args = build_parser().parse_args(argv)
    client = GerritClient()
    acct = args.account

    try:
        cmd = args.cmd
        if cmd == "accounts":
            info = {
                "base_url": client.config.base_url,
                "default_account": client.config.default_account,
                "accounts": {
                    k: {"username": v.username, "label": v.label, "token": v.masked_token()}
                    for k, v in client.config.accounts.items()
                },
            }
            _print_output(
                info,
                args.as_json,
                lambda d: f"Gerrit 服务: {d['base_url']} (默认账号: {d['default_account']})\n"
                + "\n".join(
                    f"  - {k} ({v['label']}): user={v['username']} token={v['token']}"
                    for k, v in d["accounts"].items()
                ),
            )
            return 0

        if cmd == "whoami":
            me = client.whoami(account=acct)
            _print_output(
                me,
                args.as_json,
                lambda d: f"✅ Gerrit 认证有效：{d.get('name')} ({d.get('username')}, id={d.get('_account_id')}, {d.get('email')})",
            )
            return 0

        if cmd == "projects":
            rows = client.list_projects(query=args.query, limit=args.limit, account=acct)
            _print_output(
                rows,
                args.as_json,
                lambda items: f"共匹配 {len(items)} 个 Gerrit 仓库：\n"
                + "\n".join(
                    f"  - {i['name']}" + (f" ({i['description']})" if i.get("description") else "")
                    for i in items
                ),
            )
            return 0

        if cmd == "changes":
            if args.query:
                q = args.query
            elif args.mine:
                q = "status:open owner:self"
            else:
                q = "status:open reviewer:self -owner:self"
            rows = client.list_changes(query=q, limit=args.limit, account=acct)
            _print_output(
                rows,
                args.as_json,
                lambda items: f"查询条件 `{q}` 共 {len(items)} 条：\n"
                + ("\n".join(format_change_summary(i) for i in items) if items else "  （暂无记录）"),
            )
            return 0

        if cmd == "detail":
            ch = client.get_change_detail(args.change, account=acct)
            _print_output(ch, args.as_json, lambda d: format_change_detail(d, client.config.base_url))
            return 0

        if cmd == "diff":
            data = client.get_unified_diff(
                args.change,
                file_filter=args.file,
                max_lines=args.max_lines,
                include_commit_msg=args.include_commit_msg,
                account=acct,
            )
            _print_output(
                data,
                args.as_json,
                lambda d: (
                    f"Change #{d['change']} 改动 Diff（文件数 {len(d['files'])}"
                    + ("，已截断" if d["truncated"] else "")
                    + "）：\n"
                    + (d["diff"] or "（无代码改动）")
                ),
            )
            return 0

        if cmd == "review":
            cid = parse_change_id(args.change)
            _require_yes(args.yes, f"向 Gerrit Change #{cid} 提交 Code Review (score={args.score})")
            comments = json.loads(args.comments_json) if args.comments_json else None
            res = client.post_review(
                cid,
                message=args.message,
                score=args.score,
                label=args.label,
                comments=comments,
                account=acct,
            )
            _print_output(
                res,
                args.as_json,
                lambda d: f"✅ 已向 Change #{cid} 提交评审（labels={d.get('labels', {})}）。",
            )
            return 0

        if cmd == "submit":
            cid = parse_change_id(args.change)
            _require_yes(args.yes, f"合入 Gerrit Change #{cid}（Submit，不可撤回）")
            res = client.submit_change(cid, account=acct)
            _print_output(
                res,
                args.as_json,
                lambda d: f"🎉 Change #{cid} 已成功合入！当前状态：{d.get('status', 'MERGED')}",
            )
            return 0

        if cmd == "rebase":
            cid = parse_change_id(args.change)
            _require_yes(args.yes, f"Rebase Gerrit Change #{cid}")
            res = client.rebase_change(cid, account=acct)
            _print_output(res, args.as_json, lambda _: f"✅ Change #{cid} Rebase 成功。")
            return 0

    except GerritApiError as e:
        if args.as_json:
            print(json.dumps({"error": str(e), "status_code": e.status_code}, ensure_ascii=False), file=sys.stderr)
        else:
            print(f"❌ {e}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
