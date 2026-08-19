"""GitHub Plugin — GitHub API integration for AIOS agents.

Provides GitHub API operations including:
- Repository listing and search
- Issue and PR management
- Code search within repositories
- File content reading (raw)
- Repository statistics

Uses httpx for API calls (no PyGithub dependency needed).

Usage:
    plugin = GitHubPlugin()
    await plugin.init(PluginContext(plugin_id="github",
        data_dir="/tmp",
        config={"token": "ghp_..."}))
    repos = await plugin.list_repos()
    issues = await plugin.list_issues("owner/repo")
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Any

from aios.plugins.base import AIOSPlugin, HealthStatus, PluginContext, PluginType

logger = logging.getLogger("aios.plugins.github")

try:
    import httpx

    _HTTPX_AVAILABLE = True
except ImportError:
    _HTTPX_AVAILABLE = False
    httpx: Any = None  # type: ignore[no-redef]

GITHUB_API_BASE = "https://api.github.com"


@dataclass
class GitHubRepo:
    """A GitHub repository."""

    name: str
    full_name: str
    description: str
    url: str
    stars: int
    forks: int
    language: str | None
    private: bool
    default_branch: str
    updated_at: str

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> GitHubRepo:
        return cls(
            name=data.get("name", ""),
            full_name=data.get("full_name", ""),
            description=data.get("description") or "",
            url=data.get("html_url", ""),
            stars=data.get("stargazers_count", 0),
            forks=data.get("forks_count", 0),
            language=data.get("language"),
            private=data.get("private", False),
            default_branch=data.get("default_branch", "main"),
            updated_at=data.get("updated_at", ""),
        )


@dataclass
class GitHubIssue:
    """A GitHub issue."""

    number: int
    title: str
    state: str
    body: str
    url: str
    author: str
    labels: list[str] = field(default_factory=list)
    created_at: str = ""
    updated_at: str = ""

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> GitHubIssue:
        user = data.get("user", {}) or {}
        return cls(
            number=data.get("number", 0),
            title=data.get("title", ""),
            state=data.get("state", "open"),
            body=data.get("body") or "",
            url=data.get("html_url", ""),
            author=user.get("login", "unknown"),
            labels=[
                label["name"] for label in (data.get("labels") or []) if isinstance(label, dict)
            ],
            created_at=data.get("created_at", ""),
            updated_at=data.get("updated_at", ""),
        )


@dataclass
class GitHubSearchResult:
    """A GitHub code search result."""

    file_name: str
    file_path: str
    repo: str
    url: str
    content_lines: list[str] = field(default_factory=list)

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> GitHubSearchResult:
        repo_data = data.get("repository", {}) or {}
        return cls(
            file_name=data.get("name", ""),
            file_path=data.get("path", ""),
            repo=repo_data.get("full_name", ""),
            url=data.get("html_url", ""),
        )


class GitHubPlugin(AIOSPlugin):
    """Plugin for interacting with the GitHub API.

    Provides repository management, issue tracking, code search,
    and content reading capabilities for AIOS agents.

    Configuration (via PluginContext.config):
        token: GitHub personal access token.
            Can also be set via GITHUB_TOKEN environment variable.
        api_base: GitHub API base URL (default: https://api.github.com).
        timeout: HTTP request timeout in seconds (default: 30).
        max_results: Default max results per page (default: 30).
    """

    @property
    def id(self) -> str:
        return "github"

    @property
    def name(self) -> str:
        return "GitHub Plugin"

    @property
    def version(self) -> str:
        return "1.0.0"

    @property
    def plugin_type(self) -> PluginType:
        return PluginType.TOOL

    @property
    def capabilities(self) -> list[str]:
        return [
            "github.repos.list",
            "github.repos.search",
            "github.issues.list",
            "github.issues.create",
            "github.issues.get",
            "github.pr.list",
            "github.code.search",
            "github.content.read",
            "github.repo.stats",
        ]

    def __init__(self) -> None:
        self._config: dict[str, Any] = {}
        self._token: str | None = None
        self._api_base: str = GITHUB_API_BASE
        self._client: httpx.AsyncClient | None = None
        self._initialized = False

    async def init(self, context: PluginContext) -> None:
        """Initialize the GitHub plugin.

        Loads token from config or GITHUB_TOKEN environment variable.
        Sets up the httpx AsyncClient with auth headers.

        Args:
            context: Plugin context with config.

        Raises:
            ImportError: If httpx is not installed.
        """
        if not _HTTPX_AVAILABLE:
            msg = "GitHubPlugin requires httpx. Install it with: pip install httpx"
            raise ImportError(msg)

        import os as _os

        self._config = context.config
        self._api_base = self._config.get("api_base", GITHUB_API_BASE)
        self._token = self._config.get("token") or _os.environ.get("GITHUB_TOKEN")

        headers: dict[str, str] = {
            "Accept": "application/vnd.github.v3+json",
            "User-Agent": "AIOS-GitHubPlugin/1.0",
        }
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"

        self._client = httpx.AsyncClient(
            base_url=self._api_base,
            headers=headers,
            timeout=self._config.get("timeout", 30),
        )

        self._initialized = True
        if self._token:
            token_display = self._token[:8] + "..."
            logger.info(
                "GitHubPlugin initialized (token=%s, api=%s)",
                token_display,
                self._api_base,
            )
        else:
            logger.warning("GitHubPlugin initialized WITHOUT token — rate limited to 60 req/hr")

    async def destroy(self) -> None:
        """Close the HTTP client and clean up."""
        self._initialized = False
        if self._client:
            await self._client.aclose()
            self._client = None
        logger.info("GitHubPlugin destroyed")

    async def health(self) -> HealthStatus:
        """Check if the GitHub API is accessible.

        Returns:
            HealthStatus with rate limit info.
        """
        if not self._initialized or not self._client:
            return HealthStatus(healthy=False, message="GitHubPlugin not initialized")

        try:
            response = await self._client.get("/rate_limit")
            if response.status_code == 200:
                data = response.json()
                rate = data.get("rate", {}) or {}
                remaining = rate.get("remaining", 0)
                limit = rate.get("limit", 60)
                reset = rate.get("reset", 0)
                reset_time = (
                    time.strftime("%H:%M:%S", time.localtime(reset)) if reset else "unknown"
                )

                return HealthStatus(
                    healthy=True,
                    message=(
                        f"GitHub API: {remaining}/{limit} requests remaining "
                        f"(resets at {reset_time})"
                    ),
                    metrics={
                        "rate_remaining": remaining,
                        "rate_limit": limit,
                        "authenticated": bool(self._token),
                    },
                )

            return HealthStatus(
                healthy=False,
                message=f"GitHub API returned {response.status_code}",
            )
        except Exception as e:
            return HealthStatus(
                healthy=False,
                message=f"GitHub API unreachable: {e}",
            )

    # ── Repository Operations ──────────────────────────────────────

    async def list_repos(
        self,
        username: str | None = None,
        sort: str = "updated",
        max_results: int | None = None,
    ) -> list[GitHubRepo]:
        """List repositories.

        Args:
            username: Owner username. If None, lists authenticated user's repos.
            sort: Sort field ("updated", "created", "pushed", "full_name").
            max_results: Maximum repos to return.

        Returns:
            List of GitHubRepo objects.
        """
        client = self._get_client()
        limit = max_results or self._config.get("max_results", 30)

        if username:
            # Use pagination to get more results
            repos: list[GitHubRepo] = []
            page = 1
            while len(repos) < limit:
                response = await client.get(
                    f"/users/{username}/repos",
                    params={"sort": sort, "per_page": min(100, limit), "page": page},
                )
                response.raise_for_status()
                data = response.json()
                if not data:
                    break
                repos.extend(GitHubRepo.from_api(r) for r in data)
                page += 1

            return repos[:limit]

        response = await client.get(
            "/user/repos",
            params={"sort": sort, "per_page": limit, "type": "all"},
        )
        response.raise_for_status()
        data = response.json()
        return [GitHubRepo.from_api(r) for r in data]

    async def search_repos(
        self,
        query: str,
        max_results: int | None = None,
    ) -> list[GitHubRepo]:
        """Search for repositories.

        Args:
            query: GitHub search query.
            max_results: Maximum results.

        Returns:
            List of matching GitHubRepo objects.
        """
        client = self._get_client()
        limit = max_results or self._config.get("max_results", 10)

        response = await client.get(
            "/search/repositories",
            params={"q": query, "per_page": limit, "sort": "stars"},
        )
        response.raise_for_status()
        data = response.json()
        items = data.get("items", [])
        return [GitHubRepo.from_api(r) for r in items]

    async def get_repo_stats(self, repo: str) -> dict[str, Any]:
        """Get repository statistics.

        Args:
            repo: Full repository name (e.g., "owner/repo").

        Returns:
            Dict with stars, forks, open issues, languages, topics, etc.
        """
        client = self._get_client()

        # Get basic repo info
        repo_resp = await client.get(f"/repos/{repo}")
        repo_resp.raise_for_status()
        repo_data = repo_resp.json()

        # Get languages
        lang_resp = await client.get(f"/repos/{repo}/languages")
        lang_resp.raise_for_status()
        languages = lang_resp.json()

        # Get contributors count
        contrib_resp = await client.get(
            f"/repos/{repo}/contributors",
            params={"per_page": 1, "anon": "true"},
        )
        contributor_count = 0
        if contrib_resp.status_code == 200:
            # Parse Link header for last page
            link_header = contrib_resp.headers.get("Link", "")
            if 'rel="last"' in link_header:
                import re

                match = re.search(r'page=(\d+)>[^>]*rel="last"', link_header)
                if match:
                    contributor_count = int(match.group(1))
            else:
                contributor_count = len(contrib_resp.json())

        return {
            "name": repo_data.get("full_name", repo),
            "description": repo_data.get("description", ""),
            "stars": repo_data.get("stargazers_count", 0),
            "forks": repo_data.get("forks_count", 0),
            "open_issues": repo_data.get("open_issues_count", 0),
            "language": repo_data.get("language"),
            "languages": languages,
            "topics": repo_data.get("topics", []),
            "license": (
                repo_data.get("license", {}).get("spdx_id") if repo_data.get("license") else None
            ),
            "default_branch": repo_data.get("default_branch", "main"),
            "created_at": repo_data.get("created_at", ""),
            "updated_at": repo_data.get("updated_at", ""),
            "size_kb": repo_data.get("size", 0),
            "contributors_approx": contributor_count,
            "has_wiki": repo_data.get("has_wiki", False),
            "has_pages": repo_data.get("has_pages", False),
        }

    # ── Issue Operations ───────────────────────────────────────────

    async def list_issues(
        self,
        repo: str,
        state: str = "open",
        labels: str | None = None,
        max_results: int | None = None,
    ) -> list[GitHubIssue]:
        """List issues in a repository.

        Args:
            repo: Full repository name (e.g., "owner/repo").
            state: Issue state ("open", "closed", "all").
            labels: Comma-separated label filter.
            max_results: Maximum issues to return.

        Returns:
            List of GitHubIssue objects.
        """
        client = self._get_client()
        limit = max_results or self._config.get("max_results", 30)

        params: dict[str, Any] = {
            "state": state,
            "per_page": limit,
            "sort": "updated",
        }
        if labels:
            params["labels"] = labels

        response = await client.get(f"/repos/{repo}/issues", params=params)
        response.raise_for_status()
        data = response.json()

        # Filter out pull requests (GitHub returns PRs in the issues endpoint)
        issues = [d for d in data if "pull_request" not in d]
        return [GitHubIssue.from_api(i) for i in issues]

    async def get_issue(self, repo: str, issue_number: int) -> GitHubIssue:
        """Get a specific issue.

        Args:
            repo: Full repository name.
            issue_number: Issue number.

        Returns:
            GitHubIssue with full details.
        """
        client = self._get_client()
        response = await client.get(f"/repos/{repo}/issues/{issue_number}")
        response.raise_for_status()
        return GitHubIssue.from_api(response.json())

    async def create_issue(
        self,
        repo: str,
        title: str,
        body: str = "",
        labels: list[str] | None = None,
    ) -> GitHubIssue:
        """Create a new issue.

        Args:
            repo: Full repository name.
            title: Issue title.
            body: Issue body/description.
            labels: List of label names.

        Returns:
            The created GitHubIssue.

        Raises:
            ValueError: If no auth token is configured (anonymous can't create issues).
            httpx.HTTPStatusError: If the API request fails.
        """
        if not self._token:
            raise ValueError(
                "Cannot create issues without authentication. "
                "Set a GitHub token in config or GITHUB_TOKEN env var."
            )

        client = self._get_client()
        payload: dict[str, Any] = {"title": title, "body": body}
        if labels:
            payload["labels"] = labels

        response = await client.post(f"/repos/{repo}/issues", json=payload)
        response.raise_for_status()
        return GitHubIssue.from_api(response.json())

    # ── Pull Request Operations ────────────────────────────────────

    async def list_pull_requests(
        self,
        repo: str,
        state: str = "open",
        max_results: int | None = None,
    ) -> list[dict[str, Any]]:
        """List pull requests in a repository.

        Args:
            repo: Full repository name.
            state: PR state ("open", "closed", "all").
            max_results: Maximum PRs to return.

        Returns:
            List of PR dicts with key info (number, title, author, state, url).
        """
        client = self._get_client()
        limit = max_results or self._config.get("max_results", 30)

        response = await client.get(
            f"/repos/{repo}/pulls",
            params={"state": state, "per_page": limit, "sort": "updated"},
        )
        response.raise_for_status()
        data = response.json()

        return [
            {
                "number": pr.get("number", 0),
                "title": pr.get("title", ""),
                "author": (pr.get("user", {}) or {}).get("login", "unknown"),
                "state": pr.get("state", ""),
                "url": pr.get("html_url", ""),
                "body": (pr.get("body") or "")[:500],
                "created_at": pr.get("created_at", ""),
                "draft": pr.get("draft", False),
            }
            for pr in data
        ]

    # ── Code Search ─────────────────────────────────────────────────

    async def search_code(
        self,
        query: str,
        repo: str | None = None,
        max_results: int | None = None,
    ) -> list[GitHubSearchResult]:
        """Search code across GitHub.

        Args:
            query: Code search query (e.g., "function parse_json").
            repo: Optional repo filter (e.g., "owner/repo").
            max_results: Maximum results.

        Returns:
            List of GitHubSearchResult objects.
        """
        client = self._get_client()
        limit = max_results or self._config.get("max_results", 10)

        full_query = f"repo:{repo} {query}" if repo else query
        response = await client.get(
            "/search/code",
            params={"q": full_query, "per_page": limit},
        )
        response.raise_for_status()
        data = response.json()
        items = data.get("items", [])
        return [GitHubSearchResult.from_api(r) for r in items]

    # ── Content Operations ──────────────────────────────────────────

    async def read_file_content(
        self,
        repo: str,
        path: str,
        branch: str = "main",
    ) -> str | None:
        """Read a file's content from a GitHub repository.

        Args:
            repo: Full repository name.
            path: File path within the repository.
            branch: Branch name (default: main).

        Returns:
            Decoded file content as string, or None if not found.
        """
        client = self._get_client()
        response = await client.get(
            f"/repos/{repo}/contents/{path}",
            params={"ref": branch},
        )

        if response.status_code == 404:
            return None

        response.raise_for_status()
        data = response.json()

        if isinstance(data, list):
            # It's a directory
            return None

        content: str | None = data.get("content", "")
        encoding: str | None = data.get("encoding", "")

        if encoding == "base64" and content:
            import base64

            try:
                return base64.b64decode(content).decode("utf-8", errors="replace")
            except Exception:
                return f"[Binary file: {path}]"

        return content

    # ── Internal ────────────────────────────────────────────────────

    def _get_client(self) -> httpx.AsyncClient:
        """Get the HTTP client, raising an error if not initialized."""
        if not self._initialized or not self._client:
            raise RuntimeError("GitHubPlugin not initialized. Call init() first.")
        return self._client
