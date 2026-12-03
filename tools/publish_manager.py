#!/usr/bin/env python3
"""Automated Release / Publish Management Client & CLI (stdlib only).

Wraps the internal Publish Management HTTP API (default: http://publish.example.internal)
with multi-account token management, pre-submission validation, UTF-8 encoding,
and safety guards for irreversible operations (such as SCM publish).

Configuration lookup order:
  1. PUBLISH_CONFIG_FILE env var (JSON)
  2. <repo_root>/plugins/publish_manager/config.json (gitignored)
  3. Environment variables:
     - PUBLISH_BASE_URL
     - PUBLISH_DEFAULT_REQUEST_ACCOUNT / PUBLISH_DEFAULT_MANAGE_ACCOUNT
     - PUBLISH_TOKEN_<ACCOUNT_UPPER> (e.g. PUBLISH_TOKEN_DEV_USER)
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = REPO_ROOT / "plugins" / "publish_manager" / "config.json"
DEFAULT_BASE_URL = "http://publish.example.internal"
DEFAULT_TIMEOUT = 20

VERSION_RE = re.compile(r"^([1-9]\d{0,2})\.(\d{1,3})\.(\d{1,3})$")

STATE_LABELS: Dict[str, str] = {
    "NEW": "🆕 待审批 (NEW)",
    "CONFIRMED": "✅ 已审批待发版 (CONFIRMED)",
    "PUBLISHING": "🚀 发版中 (PUBLISHING)",
    "DONE": "🏁 已发版 (DONE)",
    "CANCELLED": "❌ 已取消 (CANCELLED)",
}


class PublishApiError(RuntimeError):
    """Raised when the Publish API returns an HTTP or business error."""

    def __init__(
        self,
        message: str,
        status_code: Optional[int] = None,
        api_code: Optional[int] = None,
        payload: Any = None,
    ):
        super().__init__(message)
        self.status_code = status_code
        self.api_code = api_code
        self.payload = payload


@dataclass
class AccountConfig:
    name: str
    token: str
    scopes: List[str] = field(default_factory=list)
    label: str = ""

    def has_scope(self, scope: str) -> bool:
        if not self.scopes:
            return True
        return scope in self.scopes

    def masked_token(self) -> str:
        if not self.token:
            return "<empty>"
        if len(self.token) <= 10:
            return "****"
        return f"{self.token[:6]}****{self.token[-4:]}"


@dataclass
class PublishConfig:
    base_url: str
    default_request_account: str
    default_manage_account: str
    accounts: Dict[str, AccountConfig]
    timeout: int = DEFAULT_TIMEOUT


def _load_dotenv_if_present() -> Dict[str, str]:
    """Read key=value pairs from .env without mutating os.environ."""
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
            k = k.strip()
            v = v.strip().strip('"').strip("'")
            if k:
                values[k] = v
    except Exception:
        pass
    return values


def load_config(config_path: Optional[Path] = None) -> PublishConfig:
    """Load publish manager config from JSON file and/or env variables."""
    dotenv = _load_dotenv_if_present()

    def _get_env(key: str, default: str = "") -> str:
        return os.environ.get(key) or dotenv.get(key) or default

    cfg_file = config_path
    if cfg_file is None:
        env_cfg = _get_env("PUBLISH_CONFIG_FILE")
        cfg_file = Path(env_cfg) if env_cfg else DEFAULT_CONFIG_PATH

    raw: Dict[str, Any] = {}
    if cfg_file.is_file():
        raw = json.loads(cfg_file.read_text(encoding="utf-8"))

    base_url = (_get_env("PUBLISH_BASE_URL") or raw.get("base_url") or DEFAULT_BASE_URL).rstrip("/")
    timeout = int(raw.get("timeout", DEFAULT_TIMEOUT))

    accounts: Dict[str, AccountConfig] = {}
    for name, info in (raw.get("accounts") or {}).items():
        if not isinstance(info, dict):
            continue
        token = str(info.get("token") or "").strip()
        scopes = [str(s).strip().lower() for s in (info.get("scopes") or []) if str(s).strip()]
        label = str(info.get("label") or name)
        if token:
            accounts[name] = AccountConfig(name=name, token=token, scopes=scopes, label=label)

    # Also allow env overrides PUBLISH_TOKEN_<NAME>
    for source in (dotenv, os.environ):
        for k, v in source.items():
            if k.startswith("PUBLISH_TOKEN_") and v.strip():
                acct_name = k[len("PUBLISH_TOKEN_"):].lower()
                if acct_name in accounts:
                    accounts[acct_name].token = v.strip()
                else:
                    accounts[acct_name] = AccountConfig(name=acct_name, token=v.strip(), scopes=[], label=acct_name)

    default_req = (
        _get_env("PUBLISH_DEFAULT_REQUEST_ACCOUNT")
        or raw.get("default_request_account")
        or ("dev_user" if "dev_user" in accounts else (next(iter(accounts), "")))
    )
    default_mgr = (
        _get_env("PUBLISH_DEFAULT_MANAGE_ACCOUNT")
        or raw.get("default_manage_account")
        or ("scm_admin" if "scm_admin" in accounts else default_req)
    )

    return PublishConfig(
        base_url=base_url,
        default_request_account=default_req,
        default_manage_account=default_mgr,
        accounts=accounts,
        timeout=timeout,
    )


class PublishClient:
    """HTTP client for the Publish Management System API."""

    def __init__(self, config: Optional[PublishConfig] = None):
        self.config = config or load_config()

    def resolve_account(self, required_scope: str, account: Optional[str] = None) -> AccountConfig:
        if not self.config.accounts:
            raise PublishApiError(
                f"未配置任何发版账号 Token，请检查 {DEFAULT_CONFIG_PATH} 或环境变量。"
            )
        chosen = (account or "").strip()
        if not chosen:
            chosen = (
                self.config.default_manage_account
                if required_scope == "manage"
                else self.config.default_request_account
            )
        if chosen not in self.config.accounts:
            available = ", ".join(sorted(self.config.accounts.keys()))
            raise PublishApiError(f"未知账号 '{chosen}'，可用账号：{available}")

        acct = self.config.accounts[chosen]
        if not acct.has_scope(required_scope):
            raise PublishApiError(
                f"账号 '{acct.name}' 缺少 '{required_scope}' 权限（当前权限：{acct.scopes}）。"
                f"请改用具备 '{required_scope}' 权限的账号（如 --account {self.config.default_manage_account}）。",
                status_code=403,
            )
        return acct

    def _request(
        self,
        method: str,
        path: str,
        required_scope: str,
        account: Optional[str] = None,
        params: Optional[Dict[str, Any]] = None,
        body: Optional[Dict[str, Any]] = None,
        unwrap_data: bool = False,
    ) -> Any:
        acct = self.resolve_account(required_scope, account)
        url = f"{self.config.base_url}{path}"
        if params is not None:
            # Preserve empty values (required for publishVariant=)
            query_pairs = [(k, "" if v is None else str(v)) for k, v in params.items()]
            query_str = urllib.parse.urlencode(query_pairs, quote_via=urllib.parse.quote)
            url = f"{url}?{query_str}"

        headers = {
            "Authorization": f"Bearer {acct.token}",
            "Accept": "application/json",
        }
        data_bytes: Optional[bytes] = None
        if body is not None:
            headers["Content-Type"] = "application/json; charset=utf-8"
            data_bytes = json.dumps(body, ensure_ascii=False).encode("utf-8")

        req = urllib.request.Request(url=url, data=data_bytes, headers=headers, method=method.upper())
        try:
            with urllib.request.urlopen(req, timeout=self.config.timeout) as resp:
                raw_text = resp.read().decode("utf-8", errors="replace")
                status_code = resp.status
        except urllib.error.HTTPError as e:
            err_body = ""
            try:
                err_body = e.read().decode("utf-8", errors="replace")
            except Exception:
                pass
            msg = f"HTTP {e.code} 请求失败 ({method} {path})"
            if err_body:
                try:
                    err_json = json.loads(err_body)
                    detail = err_json.get("message") or err_json.get("error") or err_body
                    msg = f"{msg}: {detail}"
                except Exception:
                    msg = f"{msg}: {err_body[:300]}"
            raise PublishApiError(msg, status_code=e.code) from None
        except urllib.error.URLError as e:
            raise PublishApiError(f"无法连接发版服务 {self.config.base_url}: {e.reason}") from None
        except TimeoutError:
            raise PublishApiError(f"请求发版服务超时 ({self.config.timeout}s): {method} {path}") from None

        if not raw_text.strip():
            return {}

        try:
            parsed = json.loads(raw_text)
        except json.JSONDecodeError:
            raise PublishApiError(
                f"服务端返回非 JSON 响应 (HTTP {status_code}): {raw_text[:300]}",
                status_code=status_code,
            ) from None

        if isinstance(parsed, dict) and "code" in parsed:
            api_code = parsed.get("code")
            if api_code not in (0, None):
                msg = parsed.get("message") or f"业务失败 (code={api_code})"
                raise PublishApiError(msg, status_code=status_code, api_code=api_code, payload=parsed)
            if unwrap_data and "data" in parsed:
                return parsed["data"]
        return parsed

    # ------------------------------------------------------------------
    # request scope (/api/request/**)
    # ------------------------------------------------------------------
    def list_projects(self, account: Optional[str] = None) -> List[Dict[str, Any]]:
        res = self._request("GET", "/api/request/projects", "request", account=account, unwrap_data=True)
        return res if isinstance(res, list) else []

    def list_branches(self, project: str, account: Optional[str] = None) -> List[Dict[str, Any]]:
        res = self._request(
            "GET",
            "/api/request/branches",
            "request",
            account=account,
            params={"projectId": project},
            unwrap_data=True,
        )
        return res if isinstance(res, list) else []

    def list_publish_types(self, project: str, branch: str, account: Optional[str] = None) -> List[str]:
        res = self._request(
            "GET",
            "/api/request/publishType",
            "request",
            account=account,
            params={"project": project, "branch": branch},
            unwrap_data=True,
        )
        return res if isinstance(res, list) else []

    def list_publish_variants(
        self, project: str, branch: str, publish_type: str, account: Optional[str] = None
    ) -> List[str]:
        res = self._request(
            "GET",
            "/api/request/publishVariant",
            "request",
            account=account,
            params={"project": project, "branch": branch, "type": publish_type},
            unwrap_data=True,
        )
        return res if isinstance(res, list) else []

    def get_next_version(
        self,
        project: str,
        branch: str,
        publish_type: str,
        variant: str = "",
        account: Optional[str] = None,
    ) -> str:
        res = self._request(
            "GET",
            "/api/request/publishVersion",
            "request",
            account=account,
            params={
                "projectId": project,
                "branch": branch,
                "publishType": publish_type,
                "publishVariant": variant or "",
            },
            unwrap_data=True,
        )
        if isinstance(res, dict):
            return str(res.get("version") or "")
        return str(res)

    def get_publish_targets(self, variant: str, account: Optional[str] = None) -> Dict[str, Any]:
        res = self._request(
            "GET",
            "/api/request/publishTargets",
            "request",
            account=account,
            params={"variant": variant},
            unwrap_data=True,
        )
        return res if isinstance(res, dict) else {}

    def validate_release_params(
        self,
        project: str,
        branch: str,
        publish_type: str,
        variant: Optional[str] = None,
        target_branches: Optional[List[str]] = None,
        notes: str = "",
        account: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Run pre-flight checks against /api/request/* before submitting."""
        if not project or not branch or not publish_type:
            raise PublishApiError("project、branch、type 均为必填项。")
        if notes and len(notes) > 500:
            raise PublishApiError(f"备注长度不能超过 500 字（当前 {len(notes)} 字）。")

        projects = self.list_projects(account=account)
        project_names = {p.get("name") or p.get("id") for p in projects if isinstance(p, dict)}
        if project not in project_names:
            raise PublishApiError(
                f"当前账号无权提交项目 '{project}'（仅可提交名下负责项目，共 {len(project_names)} 个）。"
            )

        branches = self.list_branches(project, account=account)
        branch_names = {b.get("name") for b in branches if isinstance(b, dict)}
        if branch not in branch_names:
            raise PublishApiError(f"分支 '{branch}' 不存在于项目 '{project}'。")

        types = self.list_publish_types(project, branch, account=account)
        if publish_type not in types:
            raise PublishApiError(
                f"发版类型 '{publish_type}' 未在 {project}@{branch} 的 publish.json 中配置。可选：{types}"
            )

        variants = self.list_publish_variants(project, branch, publish_type, account=account)
        is_apk = bool(variants)
        clean_variant = (variant or "").strip()
        if is_apk:
            if not clean_variant:
                raise PublishApiError(f"发版类型 '{publish_type}' 为 APK 类型，必须指定车型 variant。可选：{variants}")
            if clean_variant not in variants:
                raise PublishApiError(f"车型 '{clean_variant}' 不在可选列表 {variants} 中。")
        else:
            if clean_variant:
                raise PublishApiError(f"发版类型 '{publish_type}' 为库类型，不能指定车型 variant。")

        target_info: Dict[str, Any] = {"bound": False, "repo": "", "branches": []}
        clean_targets = [b.strip() for b in (target_branches or []) if b.strip()]
        if is_apk and clean_variant:
            target_info = self.get_publish_targets(clean_variant, account=account)
            if target_info.get("bound"):
                valid_tb = {
                    b.get("name")
                    for b in (target_info.get("branches") or [])
                    if isinstance(b, dict) and b.get("name")
                }
                if not clean_targets:
                    raise PublishApiError(
                        f"车型 '{clean_variant}' 已绑定目标仓库 '{target_info.get('repo')}'，"
                        f"必须至少选择 1 个 targetBranches。可选：{sorted(valid_tb)}"
                    )
                invalid = [b for b in clean_targets if b not in valid_tb]
                if invalid:
                    raise PublishApiError(
                        f"目标分支 {invalid} 不存在于仓库 '{target_info.get('repo')}'。可选：{sorted(valid_tb)}"
                    )

        next_version = self.get_next_version(
            project=project,
            branch=branch,
            publish_type=publish_type,
            variant=clean_variant if is_apk else "",
            account=account,
        )
        return {
            "project": project,
            "branch": branch,
            "type": publish_type,
            "is_apk": is_apk,
            "variant": clean_variant if is_apk else None,
            "target_repo": target_info.get("repo") if target_info.get("bound") else None,
            "target_branches": clean_targets if target_info.get("bound") else None,
            "predicted_version": next_version,
            "notes": notes,
        }

    def submit_release(
        self,
        project: str,
        branch: str,
        publish_type: str,
        variant: Optional[str] = None,
        target_branches: Optional[List[str]] = None,
        notes: str = "",
        account: Optional[str] = None,
        validate: bool = True,
    ) -> Dict[str, Any]:
        if validate:
            self.validate_release_params(
                project=project,
                branch=branch,
                publish_type=publish_type,
                variant=variant,
                target_branches=target_branches,
                notes=notes,
                account=account,
            )

        payload: Dict[str, Any] = {
            "project": project,
            "branch": branch,
            "type": publish_type,
        }
        if variant and variant.strip():
            payload["variant"] = variant.strip()
        if notes:
            payload["notes"] = notes
        if target_branches:
            clean_tb = [b.strip() for b in target_branches if b.strip()]
            if clean_tb:
                payload["targetBranches"] = clean_tb

        return self._request("POST", "/api/request/release", "request", account=account, body=payload)

    # ------------------------------------------------------------------
    # history scope (/api/history/**)
    # ------------------------------------------------------------------
    def get_history(
        self,
        page: int = 1,
        page_size: int = 20,
        mode: str = "mine",
        account: Optional[str] = None,
    ) -> Dict[str, Any]:
        return self._request(
            "POST",
            "/api/history/request_data",
            "history",
            account=account,
            body={"page": page, "pageSize": min(max(page_size, 1), 200), "mode": mode},
            unwrap_data=True,
        )

    def cancel_my_request(self, request_id: int, account: Optional[str] = None) -> Dict[str, Any]:
        return self._request(
            "POST",
            "/api/history/request/cancel",
            "history",
            account=account,
            body={"id": request_id},
        )

    # ------------------------------------------------------------------
    # manage scope (/api/manage/**)
    # ------------------------------------------------------------------
    def list_manage_requests(
        self, page: int = 1, page_size: int = 20, account: Optional[str] = None
    ) -> Dict[str, Any]:
        return self._request(
            "POST",
            "/api/manage/request_data",
            "manage",
            account=account,
            body={"page": page, "pageSize": min(max(page_size, 1), 200)},
            unwrap_data=True,
        )

    def confirm_request(self, request_id: int, account: Optional[str] = None) -> Dict[str, Any]:
        return self._request(
            "POST",
            "/api/manage/request/confirm",
            "manage",
            account=account,
            body={"id": request_id},
            unwrap_data=True,
        )

    def reject_request(self, request_id: int, account: Optional[str] = None) -> Dict[str, Any]:
        return self._request(
            "POST",
            "/api/manage/request/cancel",
            "manage",
            account=account,
            body={"id": request_id},
            unwrap_data=True,
        )

    def publish_request(self, request_id: int, account: Optional[str] = None) -> Dict[str, Any]:
        return self._request(
            "POST",
            "/api/manage/request/publish",
            "manage",
            account=account,
            body={"id": request_id},
            unwrap_data=True,
        )

    def update_request_version(
        self, request_id: int, version: str, account: Optional[str] = None
    ) -> Dict[str, Any]:
        if not VERSION_RE.match(version.strip()):
            raise PublishApiError("版本号格式不合法：须为 x.y.z 三段数字，每段 0~999，主版本 >= 1。")
        return self._request(
            "POST",
            "/api/manage/request/version",
            "manage",
            account=account,
            body={"id": request_id, "version": version.strip()},
        )

    def list_manage_projects(self, account: Optional[str] = None) -> List[Dict[str, Any]]:
        res = self._request("GET", "/api/manage/project", "manage", account=account, unwrap_data=True)
        if isinstance(res, dict) and isinstance(res.get("items"), list):
            return res["items"]
        return res if isinstance(res, list) else []

    def list_all_users(self, account: Optional[str] = None) -> List[Dict[str, Any]]:
        res = self._request("GET", "/api/manage/all-user", "manage", account=account, unwrap_data=True)
        return res if isinstance(res, list) else []

    def update_project_owners(
        self, project: str, owner_ids: List[str], account: Optional[str] = None
    ) -> Dict[str, Any]:
        all_users = self.list_all_users(account=account)
        user_map = {str(u.get("id")): u for u in all_users if isinstance(u, dict) and u.get("id") is not None}
        owners_payload = []
        missing = []
        for oid in owner_ids:
            key = str(oid).strip()
            if not key:
                continue
            if key in user_map:
                owners_payload.append(user_map[key])
            else:
                missing.append(key)
        if missing:
            raise PublishApiError(f"以下用户 ID 未在系统用户列表中找到：{missing}")
        return self._request(
            "POST",
            "/api/manage/updateOwners",
            "manage",
            account=account,
            body={"project": project, "owners": owners_payload},
        )

    def list_variant_repos(self, account: Optional[str] = None) -> List[Dict[str, Any]]:
        res = self._request("GET", "/api/manage/variant-repo", "manage", account=account, unwrap_data=True)
        return res if isinstance(res, list) else []

    def bind_variant_repo(self, variant: str, repo: str, account: Optional[str] = None) -> Dict[str, Any]:
        return self._request(
            "POST",
            "/api/manage/variant-repo",
            "manage",
            account=account,
            body={"variant": variant, "repo": repo},
        )

    def unbind_variant_repo(self, variant: str, account: Optional[str] = None) -> Dict[str, Any]:
        return self._request(
            "POST",
            "/api/manage/variant-repo/delete",
            "manage",
            account=account,
            body={"variant": variant},
        )

    def list_variant_repo_branches(self, variant: str, account: Optional[str] = None) -> Dict[str, Any]:
        res = self._request(
            "GET",
            "/api/manage/variant-repo/branches",
            "manage",
            account=account,
            params={"variant": variant},
            unwrap_data=True,
        )
        return res if isinstance(res, dict) else {}

    def set_repo_branch_note(
        self, repo: str, branch: str, note: str = "", account: Optional[str] = None
    ) -> Dict[str, Any]:
        return self._request(
            "POST",
            "/api/manage/repo-branch-note",
            "manage",
            account=account,
            body={"repo": repo, "branch": branch, "note": note},
            unwrap_data=True,
        )

    def search_repos(self, query: str, account: Optional[str] = None) -> Dict[str, Any]:
        res = self._request(
            "GET",
            "/api/manage/repos",
            "manage",
            account=account,
            params={"q": query},
            unwrap_data=True,
        )
        return res if isinstance(res, dict) else {}


# ----------------------------------------------------------------------
# Formatting helpers
# ----------------------------------------------------------------------
def format_request_item(item: Dict[str, Any]) -> str:
    rid = item.get("id", "?")
    state = item.get("requestState", "UNKNOWN")
    state_txt = STATE_LABELS.get(state, state)
    proj = item.get("project", "")
    branch = item.get("branch", "")
    ptype = item.get("publishTypeName", "")
    car = item.get("carModel") or "-"
    ver = item.get("version", "")
    submitter = item.get("submitter", "")
    submit_time = item.get("submitTime", "")
    reviewer = item.get("reviewer") or "-"
    publisher = item.get("publisher") or "-"
    comment = item.get("comment") or ""
    targets = item.get("targets") or []

    lines = [
        f"#{rid} | {state_txt} | {proj}@{branch}",
        f"    类型: {ptype} | 车型: {car} | 版本: v{ver}",
        f"    提交: {submitter} ({submit_time}) | 审批: {reviewer} | 发版: {publisher}",
    ]
    if targets:
        if isinstance(targets, list):
            formatted_targets = []
            for t in targets:
                if isinstance(t, dict):
                    b = t.get("branch") or ""
                    r = t.get("repo") or ""
                    formatted_targets.append(f"{b}" + (f" ({r.split('/')[-1]})" if r else ""))
                else:
                    formatted_targets.append(str(t))
            lines.append(f"    目标分支: {', '.join(formatted_targets)}")
        else:
            lines.append(f"    目标分支: {targets}")
    if comment:
        lines.append(f"    备注: {comment}")
    return "\n".join(lines)


def _print_output(data: Any, as_json: bool, text_formatter=None) -> None:
    if as_json or text_formatter is None:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    else:
        print(text_formatter(data))


def _require_yes(flag: bool, action_desc: str) -> None:
    if not flag:
        raise PublishApiError(
            f"安全拦截：'{action_desc}' 属于敏感/不可逆操作，必须显式传入 --yes 确认后方可执行。"
        )


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="发版管理系统 CLI（支持多账号 request / history / manage）")
    p.add_argument("--account", "-a", default=None, help="操作账号名（默认：request/history 用 dev_user，manage 用 scm_admin）")
    p.add_argument("--json", action="store_true", dest="as_json", help="以 JSON 格式输出结果")
    sub = p.add_subparsers(dest="cmd", required=True)

    # accounts
    sub.add_parser("accounts", help="查看已配置的发版账号与权限（脱敏显示）")

    # request scope
    sub.add_parser("projects", help="查询当前账号可提交发版的项目列表")

    sp = sub.add_parser("branches", help="查询项目分支列表")
    sp.add_argument("--project", "-p", required=True, help="项目全名")

    sp = sub.add_parser("types", help="查询项目分支配置的发版类型")
    sp.add_argument("--project", "-p", required=True)
    sp.add_argument("--branch", "-b", required=True)

    sp = sub.add_parser("variants", help="查询 APK 发版类型可选车型")
    sp.add_argument("--project", "-p", required=True)
    sp.add_argument("--branch", "-b", required=True)
    sp.add_argument("--type", "-t", required=True, dest="publish_type")

    sp = sub.add_parser("version", help="查询下一个自动计算版本号")
    sp.add_argument("--project", "-p", required=True)
    sp.add_argument("--branch", "-b", required=True)
    sp.add_argument("--type", "-t", required=True, dest="publish_type")
    sp.add_argument("--variant", "-v", default="", help="车型（库类型留空）")

    sp = sub.add_parser("targets", help="查询车型绑定的目标仓库及可选分支")
    sp.add_argument("--variant", "-v", required=True)

    sp = sub.add_parser("release", help="提交发版申请（默认前置校验，支持 --dry-run）")
    sp.add_argument("--project", "-p", required=True)
    sp.add_argument("--branch", "-b", required=True)
    sp.add_argument("--type", "-t", required=True, dest="publish_type")
    sp.add_argument("--variant", "-v", default=None, help="APK 必填车型；库类型不传")
    sp.add_argument("--target-branches", default="", help="目标分支，逗号分隔，如 dev,master")
    sp.add_argument("--notes", default="", help="发版备注（<=500字）")
    sp.add_argument("--dry-run", action="store_true", help="仅校验参数并预览下一个版本号，不实际提交")
    sp.add_argument("--skip-validate", action="store_true", help="跳过前置查询校验直接提交")

    # history scope
    sp = sub.add_parser("history", help="查看发版历史")
    sp.add_argument("--mode", choices=["mine", "project"], default="mine", help="mine=我提交的，project=我负责项目的")
    sp.add_argument("--page", type=int, default=1)
    sp.add_argument("--page-size", type=int, default=20)
    sp.add_argument("--state", default="", help="按状态筛选（NEW/CONFIRMED/PUBLISHING/DONE/CANCELLED）")

    sp = sub.add_parser("cancel-mine", help="撤回自己提交的 NEW 状态申请")
    sp.add_argument("--id", type=int, required=True, dest="request_id")
    sp.add_argument("--yes", action="store_true", help="确认撤回")

    # manage scope (SCM)
    sp = sub.add_parser("manage-list", help="[SCM] 查看所有项目的发版申请")
    sp.add_argument("--page", type=int, default=1)
    sp.add_argument("--page-size", type=int, default=20)
    sp.add_argument("--state", default="", help="按状态筛选（NEW/CONFIRMED/PUBLISHING/DONE/CANCELLED）")

    sp = sub.add_parser("confirm", help="[SCM] 审批通过（NEW -> CONFIRMED）")
    sp.add_argument("--id", type=int, required=True, dest="request_id")

    sp = sub.add_parser("reject", help="[SCM] 驳回/取消申请（-> CANCELLED）")
    sp.add_argument("--id", type=int, required=True, dest="request_id")
    sp.add_argument("--yes", action="store_true", help="确认驳回")

    sp = sub.add_parser("publish", help="[SCM] 正式发版（推送真实 Gerrit Tag，不可撤回！）")
    sp.add_argument("--id", type=int, required=True, dest="request_id")
    sp.add_argument("--yes", action="store_true", help="确认执行不可撤回的正式发版")

    sp = sub.add_parser("set-version", help="[SCM] 修改 NEW/CONFIRMED 申请的版本号")
    sp.add_argument("--id", type=int, required=True, dest="request_id")
    sp.add_argument("--version", required=True, help="x.y.z（主版本>=1）")

    sp = sub.add_parser("manage-projects", help="[SCM] 查询所有项目及负责人")
    sp.add_argument("--query", "-q", default="", help="按项目名过滤")

    sp = sub.add_parser("users", help="[SCM] 查询可指定为负责人的系统用户")
    sp.add_argument("--query", "-q", default="", help="按关键字过滤")

    sp = sub.add_parser("update-owners", help="[SCM] 整体替换项目负责人")
    sp.add_argument("--project", "-p", required=True)
    sp.add_argument("--owner-ids", required=True, help="负责人 uid 列表，逗号分隔（整体替换）")
    sp.add_argument("--yes", action="store_true", help="确认整体替换负责人")

    sub.add_parser("variant-repos", help="[SCM] 查询已绑定目标仓库的车型")

    sp = sub.add_parser("bind-variant", help="[SCM] 绑定车型目标仓库")
    sp.add_argument("--variant", "-v", required=True)
    sp.add_argument("--repo", "-r", required=True)

    sp = sub.add_parser("unbind-variant", help="[SCM] 解除车型目标仓库绑定")
    sp.add_argument("--variant", "-v", required=True)
    sp.add_argument("--yes", action="store_true", help="确认解绑")

    sp = sub.add_parser("variant-branches", help="[SCM] 查看车型所绑仓库的分支及备注")
    sp.add_argument("--variant", "-v", required=True)

    sp = sub.add_parser("set-branch-note", help="[SCM] 设置/清空仓库分支备注")
    sp.add_argument("--repo", "-r", required=True)
    sp.add_argument("--branch", "-b", required=True)
    sp.add_argument("--note", default="")

    sp = sub.add_parser("search-repos", help="[SCM] 按关键字搜索 Gerrit 仓库")
    sp.add_argument("--query", "-q", required=True)

    return p


def main(argv: Optional[List[str]] = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8")
            sys.stderr.reconfigure(encoding="utf-8")
        except Exception:
            pass

    parser = build_parser()
    args = parser.parse_args(argv)
    client = PublishClient()
    acct = args.account

    try:
        cmd = args.cmd
        if cmd == "accounts":
            info = {
                "base_url": client.config.base_url,
                "default_request_account": client.config.default_request_account,
                "default_manage_account": client.config.default_manage_account,
                "accounts": {
                    k: {
                        "label": v.label,
                        "scopes": v.scopes,
                        "token": v.masked_token(),
                    }
                    for k, v in client.config.accounts.items()
                },
            }
            _print_output(
                info,
                args.as_json,
                lambda d: (
                    f"发版服务地址: {d['base_url']}\n"
                    f"默认申请账号: {d['default_request_account']} | 默认管理账号: {d['default_manage_account']}\n"
                    + "\n".join(
                        f"  - {k} ({v['label']}): scopes={v['scopes']} token={v['token']}"
                        for k, v in d["accounts"].items()
                    )
                ),
            )
            return 0

        if cmd == "projects":
            data = client.list_projects(account=acct)
            _print_output(
                data,
                args.as_json,
                lambda items: f"共 {len(items)} 个可发版项目：\n"
                + "\n".join(f"  - {i.get('name') or i.get('id')}" for i in items),
            )
            return 0

        if cmd == "branches":
            data = client.list_branches(args.project, account=acct)
            _print_output(
                data,
                args.as_json,
                lambda items: f"项目 {args.project} 共 {len(items)} 个分支：\n"
                + "\n".join(f"  - {i.get('name')}" for i in items),
            )
            return 0

        if cmd == "types":
            data = client.list_publish_types(args.project, args.branch, account=acct)
            _print_output(
                data,
                args.as_json,
                lambda items: f"{args.project}@{args.branch} 发版类型 ({len(items)})：\n"
                + ("\n".join(f"  - {t}" for t in items) if items else "  （无配置）"),
            )
            return 0

        if cmd == "variants":
            data = client.list_publish_variants(args.project, args.branch, args.publish_type, account=acct)
            _print_output(
                data,
                args.as_json,
                lambda items: f"可选车型 ({len(items)})：" + (", ".join(items) if items else "（无车型，属于库类型）"),
            )
            return 0

        if cmd == "version":
            ver = client.get_next_version(args.project, args.branch, args.publish_type, args.variant, account=acct)
            _print_output({"version": ver}, args.as_json, lambda d: f"下一版本号: {d['version']}")
            return 0

        if cmd == "targets":
            data = client.get_publish_targets(args.variant, account=acct)
            def _fmt_targets(d: Dict[str, Any]) -> str:
                if not d.get("bound"):
                    return f"车型 {args.variant} 未绑定目标仓库（提交申请时无需填 targetBranches）。"
                branches = d.get("branches") or []
                b_lines = "\n".join(
                    f"  - {b.get('name')}" + (f" ({b.get('note')})" if b.get("note") else "")
                    for b in branches
                )
                return f"车型 {args.variant} 绑定仓库: {d.get('repo')}\n可选目标分支 ({len(branches)}):\n{b_lines}"
            _print_output(data, args.as_json, _fmt_targets)
            return 0

        if cmd == "release":
            tb = [s.strip() for s in args.target_branches.split(",") if s.strip()] if args.target_branches else None
            if args.dry_run:
                preview = client.validate_release_params(
                    project=args.project,
                    branch=args.branch,
                    publish_type=args.publish_type,
                    variant=args.variant,
                    target_branches=tb,
                    notes=args.notes,
                    account=acct,
                )
                _print_output(
                    preview,
                    args.as_json,
                    lambda d: (
                        "✅ 前置校验通过（Dry-Run 预览，未提交）：\n"
                        f"  项目: {d['project']}@{d['branch']}\n"
                        f"  类型: {d['type']} ({'APK' if d['is_apk'] else '库'})\n"
                        f"  车型: {d['variant'] or '-'}\n"
                        f"  预计版本号: v{d['predicted_version']}\n"
                        f"  目标仓库/分支: {d['target_repo'] or '-'} / {d['target_branches'] or '-'}\n"
                        f"  备注: {d['notes'] or '-'}"
                    ),
                )
                return 0

            res = client.submit_release(
                project=args.project,
                branch=args.branch,
                publish_type=args.publish_type,
                variant=args.variant,
                target_branches=tb,
                notes=args.notes,
                account=acct,
                validate=not args.skip_validate,
            )
            _print_output(
                res,
                args.as_json,
                lambda d: f"✅ 发版申请已提交成功！分配版本号：v{d.get('version', '未知')}",
            )
            return 0

        if cmd == "history":
            data = client.get_history(page=args.page, page_size=args.page_size, mode=args.mode, account=acct)
            items = data.get("items") or []
            if args.state:
                st = args.state.upper()
                items = [i for i in items if str(i.get("requestState", "")).upper() == st]
                data = {**data, "items": items, "filtered_count": len(items)}
            _print_output(
                data,
                args.as_json,
                lambda d: f"发版历史（mode={args.mode}，总计 {d.get('total', len(items))} 条，当前展示 {len(items)} 条）：\n"
                + ("\n".join(format_request_item(i) for i in items) if items else "  （暂无记录）"),
            )
            return 0

        if cmd == "cancel-mine":
            _require_yes(args.yes, f"撤回发版申请 #{args.request_id}")
            res = client.cancel_my_request(args.request_id, account=acct)
            _print_output(res, args.as_json, lambda _: f"✅ 已撤回发版申请 #{args.request_id}")
            return 0

        if cmd == "manage-list":
            data = client.list_manage_requests(page=args.page, page_size=args.page_size, account=acct)
            items = data.get("items") or []
            if args.state:
                st = args.state.upper()
                items = [i for i in items if str(i.get("requestState", "")).upper() == st]
                data = {**data, "items": items, "filtered_count": len(items)}
            _print_output(
                data,
                args.as_json,
                lambda d: f"[SCM] 全量发版申请（总计 {d.get('total', len(items))} 条，当前展示 {len(items)} 条）：\n"
                + ("\n".join(format_request_item(i) for i in items) if items else "  （暂无记录）"),
            )
            return 0

        if cmd == "confirm":
            res = client.confirm_request(args.request_id, account=acct)
            _print_output(
                res,
                args.as_json,
                lambda d: f"✅ 申请 #{args.request_id} 已审批通过（审批人：{d.get('reviewer', '-')}），已通知提交人。",
            )
            return 0

        if cmd == "reject":
            _require_yes(args.yes, f"SCM 驳回/取消申请 #{args.request_id}")
            res = client.reject_request(args.request_id, account=acct)
            _print_output(
                res,
                args.as_json,
                lambda d: f"✅ 申请 #{args.request_id} 已驳回/取消（操作人：{d.get('reviewer', '-')}）。",
            )
            return 0

        if cmd == "publish":
            _require_yes(args.yes, f"SCM 正式发版 #{args.request_id}（推送真实 Gerrit Tag，不可撤回）")
            res = client.publish_request(args.request_id, account=acct)
            _print_output(
                res,
                args.as_json,
                lambda d: (
                    f"🚀 申请 #{args.request_id} 发版成功！\n"
                    f"  Tag: {d.get('tag', '-')}\n"
                    f"  发版人: {d.get('publisher', '-')}\n"
                    f"  发版时间: {d.get('publishTime', '-')}"
                ),
            )
            return 0

        if cmd == "set-version":
            res = client.update_request_version(args.request_id, args.version, account=acct)
            _print_output(
                res,
                args.as_json,
                lambda _: f"✅ 申请 #{args.request_id} 版本号已更新为 v{args.version}",
            )
            return 0

        if cmd == "manage-projects":
            items = client.list_manage_projects(account=acct)
            if args.query:
                q = args.query.lower()
                items = [i for i in items if q in str(i.get("name") or i.get("id") or "").lower()]
            _print_output(
                items,
                args.as_json,
                lambda rows: f"[SCM] 项目列表 ({len(rows)})：\n"
                + "\n".join(f"  - {r.get('name') or r.get('id')} | owners={r.get('owners')}" for r in rows),
            )
            return 0

        if cmd == "users":
            items = client.list_all_users(account=acct)
            if args.query:
                q = args.query.lower()
                items = [i for i in items if q in json.dumps(i, ensure_ascii=False).lower()]
            _print_output(
                items,
                args.as_json,
                lambda rows: f"[SCM] 系统用户 ({len(rows)})：\n"
                + "\n".join(f"  - id={r.get('id')} | {r}" for r in rows),
            )
            return 0

        if cmd == "update-owners":
            _require_yes(args.yes, f"整体替换项目 {args.project} 的负责人")
            oids = [s.strip() for s in args.owner_ids.split(",") if s.strip()]
            res = client.update_project_owners(args.project, oids, account=acct)
            _print_output(res, args.as_json, lambda _: f"✅ 项目 {args.project} 负责人已更新为 {oids}")
            return 0

        if cmd == "variant-repos":
            items = client.list_variant_repos(account=acct)
            _print_output(
                items,
                args.as_json,
                lambda rows: f"[SCM] 已绑定目标仓库的车型 ({len(rows)})：\n"
                + "\n".join(f"  - {r.get('variant')} -> {r.get('repo')}" for r in rows),
            )
            return 0

        if cmd == "bind-variant":
            res = client.bind_variant_repo(args.variant, args.repo, account=acct)
            _print_output(res, args.as_json, lambda _: f"✅ 已将车型 {args.variant} 绑定到目标仓库 {args.repo}")
            return 0

        if cmd == "unbind-variant":
            _require_yes(args.yes, f"解除车型 {args.variant} 的目标仓库绑定")
            res = client.unbind_variant_repo(args.variant, account=acct)
            _print_output(res, args.as_json, lambda _: f"✅ 已解除车型 {args.variant} 的目标仓库绑定")
            return 0

        if cmd == "variant-branches":
            data = client.list_variant_repo_branches(args.variant, account=acct)
            _print_output(data, args.as_json)
            return 0

        if cmd == "set-branch-note":
            res = client.set_repo_branch_note(args.repo, args.branch, args.note, account=acct)
            _print_output(
                res,
                args.as_json,
                lambda d: f"✅ 已更新 {args.repo}@{args.branch} 备注：{d.get('note', '')!r}",
            )
            return 0

        if cmd == "search-repos":
            data = client.search_repos(args.query, account=acct)
            items = data.get("items") or []
            _print_output(
                data,
                args.as_json,
                lambda d: f"匹配仓库 ({len(items)}, more={d.get('more', False)})：\n"
                + "\n".join(f"  - {i.get('id')} {i.get('description') or ''}".rstrip() for i in items),
            )
            return 0

    except PublishApiError as e:
        if args.as_json:
            print(
                json.dumps(
                    {
                        "error": str(e),
                        "status_code": e.status_code,
                        "api_code": e.api_code,
                    },
                    ensure_ascii=False,
                ),
                file=sys.stderr,
            )
        else:
            print(f"❌ {e}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
