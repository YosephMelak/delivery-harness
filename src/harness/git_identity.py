"""Dedicated harness Git identity, product repository creation, and issue/commit tracking.

Supports:
1. Sandbox `SIMHOURS_GIT_REMOTE`.
2. GitHub App installed on a GitHub Organization (JWT -> installation token).
3. Dedicated bot GitHub PAT.

Never falls back to the developer's personal ~/.gitconfig or personal credentials,
and never embeds secret tokens inside returned repo_url strings.
"""

from __future__ import annotations

import base64
import json
import os
import subprocess
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
import jwt

from harness.config import GitIdentityConfig


class GitIdentityError(RuntimeError):
    """Raised when repository creation, issue creation, or commit fails."""


@dataclass(frozen=True)
class ProductIssue:
    """Represents an issue created by the harness for a product work item."""

    number: int
    title: str
    body: str
    run_id: str
    order_id: str
    created_at_utc: str
    remote_url: str | None = None


@dataclass(frozen=True)
class CommitRecord:
    """Represents a traceable commit created by the harness."""

    commit_sha: str
    message: str
    issue_number: int
    run_id: str
    author_name: str
    author_email: str
    timestamp_utc: str


class HarnessGitManager:
    """Manages product repositories, issues, and commits under the harness's own identity."""

    def __init__(self, identity: GitIdentityConfig) -> None:
        if not identity.author_name or not identity.author_email:
            raise GitIdentityError("Harness Git author name and email are required.")
        self.identity = identity
        self._cached_app_token: str | None = None
        self._cached_app_token_exp: float = 0.0

    def _isolated_git_env(self) -> dict[str, str]:
        """Build an environment that ignores global/system gitconfig and disables prompts."""
        env = os.environ.copy()
        null_cfg = "NUL" if os.name == "nt" else "/dev/null"
        env["GIT_CONFIG_GLOBAL"] = null_cfg
        env["GIT_CONFIG_SYSTEM"] = null_cfg
        env["GIT_CONFIG_NOSYSTEM"] = "1"
        env["GIT_TERMINAL_PROMPT"] = "0"
        env["GIT_AUTHOR_NAME"] = self.identity.author_name
        env["GIT_AUTHOR_EMAIL"] = self.identity.author_email
        env["GIT_COMMITTER_NAME"] = self.identity.author_name
        env["GIT_COMMITTER_EMAIL"] = self.identity.author_email
        return env

    def _run_git(self, repo_dir: Path, args: list[str]) -> str:
        proc = subprocess.run(
            ["git", *args],
            cwd=str(repo_dir),
            env=self._isolated_git_env(),
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            raise GitIdentityError(
                f"git {' '.join(args)} failed in {repo_dir}: {proc.stderr.strip() or proc.stdout.strip()}"
            )
        return proc.stdout.strip()

    def _build_github_app_jwt(self) -> str:
        assert self.identity.github_app_id and self.identity.github_private_key_path
        pem_path = Path(self.identity.github_private_key_path)
        if not pem_path.is_file():
            raise GitIdentityError(f"GitHub App private key not found: {pem_path}")
        private_key = pem_path.read_text(encoding="utf-8")
        now = int(time.time())
        payload = {
            "iat": now - 60,
            "exp": now + 540,  # 9 minutes (max 10 min on GitHub)
            "iss": str(self.identity.github_app_id),
        }
        token = jwt.encode(payload, private_key, algorithm="RS256")
        return token if isinstance(token, str) else token.decode("utf-8")

    @staticmethod
    def _github_request(
        method: str,
        url: str,
        *,
        headers: dict[str, str],
        json_body: dict[str, Any] | None = None,
    ) -> httpx.Response:
        last_exc: Exception | None = None
        for attempt in range(3):
            try:
                with httpx.Client(
                    timeout=20.0,
                    transport=httpx.HTTPTransport(local_address="0.0.0.0"),
                ) as client:
                    if method.upper() == "GET":
                        resp = client.get(url, headers=headers)
                    else:
                        resp = client.post(url, headers=headers, json=json_body)
                if resp.status_code in (502, 503, 504) and attempt < 2:
                    time.sleep(0.5 * (2**attempt))
                    continue
                return resp
            except (httpx.TransportError, httpx.TimeoutException) as exc:
                last_exc = exc
                if attempt < 2:
                    time.sleep(0.5 * (2**attempt))
                    continue
                raise
        assert last_exc is not None
        raise last_exc

    def _get_github_token(self) -> str | None:
        if self.identity.github_token:
            return self.identity.github_token
        if (
            self.identity.github_app_id
            and self.identity.github_installation_id
            and self.identity.github_private_key_path
        ):
            if self._cached_app_token and time.time() < self._cached_app_token_exp - 60:
                return self._cached_app_token
            app_jwt = self._build_github_app_jwt()
            headers = {
                "Authorization": f"Bearer {app_jwt}",
                "Accept": "application/vnd.github+json",
            }
            url = (
                f"https://api.github.com/app/installations/"
                f"{self.identity.github_installation_id}/access_tokens"
            )
            resp = self._github_request("POST", url, headers=headers)
            if resp.status_code not in (200, 201):
                raise GitIdentityError(
                    f"Failed to exchange GitHub App installation token: {resp.status_code} {resp.text}"
                )
            data = resp.json()
            self._cached_app_token = str(data["token"])
            # Installation tokens last 1 hour
            self._cached_app_token_exp = time.time() + 3600.0
            return self._cached_app_token
        return None

    def init_product_repo(self, repo_dir: Path, product_id: str) -> str:
        """Initialize a product git repository locally and bind remote if configured."""
        repo_dir.mkdir(parents=True, exist_ok=True)
        if not (repo_dir / ".git").exists():
            self._run_git(repo_dir, ["init", "-b", "main"])
        self._run_git(repo_dir, ["config", "--local", "user.name", self.identity.author_name])
        self._run_git(repo_dir, ["config", "--local", "user.email", self.identity.author_email])

        issues_file = repo_dir / ".harness_issues.json"
        if not issues_file.exists():
            issues_file.write_text("[]\n", encoding="utf-8")

        remote_url = self._resolve_or_create_remote(product_id)
        if remote_url:
            existing_remotes = self._run_git(repo_dir, ["remote"]).splitlines()
            if "origin" in existing_remotes:
                self._run_git(repo_dir, ["remote", "set-url", "origin", remote_url])
            else:
                self._run_git(repo_dir, ["remote", "add", "origin", remote_url])
            return remote_url
        return str(repo_dir.resolve())

    def _resolve_or_create_remote(self, product_id: str) -> str | None:
        """Use SIMHOURS_GIT_REMOTE if provided; otherwise create GitHub repo if configured."""
        if self.identity.simhours_git_remote:
            return self.identity.simhours_git_remote
        token = self._get_github_token()
        if token and self.identity.github_owner:
            return self._ensure_github_repo(product_id, token)
        return None

    def _ensure_github_repo(self, repo_name: str, token: str) -> str:
        assert self.identity.github_owner
        owner = self.identity.github_owner
        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
        }
        check = self._github_request(
            "GET",
            f"https://api.github.com/repos/{owner}/{repo_name}",
            headers=headers,
        )
        if check.status_code != 200:
            create_url = (
                f"https://api.github.com/orgs/{owner}/repos"
                if self.identity.github_is_org
                else "https://api.github.com/user/repos"
            )
            create = self._github_request(
                "POST",
                create_url,
                headers=headers,
                json_body={"name": repo_name, "private": False, "auto_init": False},
            )
            if create.status_code not in (200, 201):
                raise GitIdentityError(
                    f"Failed to create GitHub repo {owner}/{repo_name}: {create.status_code} {create.text}"
                )
        return f"https://github.com/{owner}/{repo_name}.git"

    def create_issue(
        self,
        repo_dir: Path,
        product_id: str,
        title: str,
        body: str,
        run_id: str,
        order_id: str,
    ) -> ProductIssue:
        """Create an issue under the harness identity (GitHub API when configured, plus repo record)."""
        issues_file = repo_dir / ".harness_issues.json"
        issues: list[dict[str, Any]] = json.loads(issues_file.read_text(encoding="utf-8"))
        issue_number = len(issues) + 1
        remote_issue_url: str | None = None

        token = None if self.identity.simhours_git_remote else self._get_github_token()
        if token and self.identity.github_owner:
            headers = {
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github+json",
            }
            resp = self._github_request(
                "POST",
                f"https://api.github.com/repos/{self.identity.github_owner}/{product_id}/issues",
                headers=headers,
                json_body={
                    "title": title,
                    "body": f"{body}\n\n- run_id: `{run_id}`\n- order_id: `{order_id}`",
                },
            )
            if resp.status_code in (200, 201):
                data = resp.json()
                issue_number = int(data["number"])
                remote_issue_url = data.get("html_url")

        issue = ProductIssue(
            number=issue_number,
            title=title,
            body=body,
            run_id=run_id,
            order_id=order_id,
            created_at_utc=datetime.now(timezone.utc).isoformat(),
            remote_url=remote_issue_url,
        )
        issues.append(
            {
                "number": issue.number,
                "title": issue.title,
                "body": issue.body,
                "run_id": issue.run_id,
                "order_id": issue.order_id,
                "created_at_utc": issue.created_at_utc,
                "remote_url": issue.remote_url,
            }
        )
        issues_file.write_text(json.dumps(issues, indent=2) + "\n", encoding="utf-8")
        return issue

    def commit_changes(
        self,
        repo_dir: Path,
        summary: str,
        issue_number: int,
        run_id: str,
        order_id: str,
        push: bool = False,
    ) -> CommitRecord:
        """Stage all changes and create a traceable commit naming issue and run."""
        self._run_git(repo_dir, ["add", "-A"])
        status = self._run_git(repo_dir, ["status", "--porcelain"])
        if not status:
            sha = self._run_git(repo_dir, ["rev-parse", "HEAD"])
            if push:
                self.push_branch(repo_dir)
            return CommitRecord(
                commit_sha=sha,
                message=f"(no-op) [issue #{issue_number}] [run {run_id}]",
                issue_number=issue_number,
                run_id=run_id,
                author_name=self.identity.author_name,
                author_email=self.identity.author_email,
                timestamp_utc=datetime.now(timezone.utc).isoformat(),
            )

        message = f"{summary} [issue #{issue_number}] [run {run_id}] [order {order_id}]"
        self._run_git(repo_dir, ["commit", "-m", message])
        sha = self._run_git(repo_dir, ["rev-parse", "HEAD"])
        author_name = self._run_git(repo_dir, ["log", "-1", "--format=%an"])
        author_email = self._run_git(repo_dir, ["log", "-1", "--format=%ae"])
        ts = self._run_git(repo_dir, ["log", "-1", "--format=%cI"])

        if push:
            self.push_branch(repo_dir)

        return CommitRecord(
            commit_sha=sha,
            message=message,
            issue_number=issue_number,
            run_id=run_id,
            author_name=author_name,
            author_email=author_email,
            timestamp_utc=ts,
        )

    def push_branch(self, repo_dir: Path, branch: str = "main") -> None:
        """Push current HEAD to origin using clean GitHub App/token header auth if configured."""
        remotes = self._run_git(repo_dir, ["remote"]).splitlines()
        if "origin" not in remotes:
            return
        token = None if self.identity.simhours_git_remote else self._get_github_token()
        last_exc: GitIdentityError | None = None
        for attempt in range(3):
            extra_opts: list[str] = []
            if attempt >= 1:
                extra_opts.extend(["-c", "http.version=HTTP/1.1"])
            if attempt >= 2:
                extra_opts.extend(["-c", "http.sslBackend=openssl"])
            try:
                if token:
                    basic = base64.b64encode(f"x-access-token:{token}".encode("utf-8")).decode("ascii")
                    self._run_git(
                        repo_dir,
                        [
                            "-c",
                            "credential.helper=",
                            "-c",
                            f"http.https://github.com/.extraheader=AUTHORIZATION: basic {basic}",
                            *extra_opts,
                            "push",
                            "-u",
                            "origin",
                            f"HEAD:{branch}",
                        ],
                    )
                else:
                    self._run_git(repo_dir, [*extra_opts, "push", "-u", "origin", f"HEAD:{branch}"])
                return
            except GitIdentityError as exc:
                last_exc = exc
                if attempt < 2:
                    time.sleep(1.0 * (attempt + 1))
        if last_exc is not None:
            raise last_exc
