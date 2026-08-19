"""Tests for the GitHubPlugin (aios/plugins/github.py).

Uses httpx.MockTransport so no real GitHub API calls are made.
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest

import aios.plugins.github as github_module
from aios.plugins.base import PluginContext
from aios.plugins.github import (
    GITHUB_API_BASE,
    GitHubIssue,
    GitHubPlugin,
    GitHubRepo,
    GitHubSearchResult,
)


def _ctx(config: dict | None = None) -> PluginContext:
    return PluginContext(plugin_id="github", data_dir="/tmp", config=config or {})


def _plugin(handler, token: str | None = "test-token") -> GitHubPlugin:
    """Build an initialized plugin whose client uses a MockTransport."""
    plugin = GitHubPlugin()
    plugin._initialized = True
    plugin._token = token
    plugin._api_base = GITHUB_API_BASE
    plugin._client = httpx.AsyncClient(
        base_url=GITHUB_API_BASE,
        headers={"Accept": "application/vnd.github.v3+json"},
        transport=httpx.MockTransport(handler),
    )
    return plugin


def _repo_dict(**overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "name": "aios",
        "full_name": "aios/aios",
        "description": "AI OS",
        "html_url": "https://github.com/aios/aios",
        "stargazers_count": 42,
        "forks_count": 7,
        "language": "Python",
        "private": False,
        "default_branch": "main",
        "updated_at": "2025-01-01T00:00:00Z",
    }
    data.update(overrides)
    return data


def _issue_dict(**overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "number": 1,
        "title": "Bug",
        "state": "open",
        "body": "details",
        "html_url": "https://github.com/aios/aios/issues/1",
        "user": {"login": "alice"},
        "labels": [{"name": "bug"}, {"name": "priority"}],
        "created_at": "2025-01-01T00:00:00Z",
        "updated_at": "2025-01-02T00:00:00Z",
    }
    data.update(overrides)
    return data


class TestDataClasses:
    """from_api constructors."""

    def test_repo_from_api(self) -> None:
        repo = GitHubRepo.from_api(_repo_dict())
        assert repo.name == "aios"
        assert repo.stars == 42
        assert repo.forks == 7
        assert repo.language == "Python"
        assert repo.private is False
        assert repo.default_branch == "main"

    def test_repo_from_api_defaults(self) -> None:
        repo = GitHubRepo.from_api({})
        assert repo.name == ""
        assert repo.stars == 0
        assert repo.language is None
        assert repo.default_branch == "main"

    def test_issue_from_api(self) -> None:
        issue = GitHubIssue.from_api(_issue_dict())
        assert issue.number == 1
        assert issue.author == "alice"
        assert issue.labels == ["bug", "priority"]
        assert issue.state == "open"

    def test_issue_from_api_no_user(self) -> None:
        issue = GitHubIssue.from_api(_issue_dict(user=None))
        assert issue.author == "unknown"
        assert issue.labels == ["bug", "priority"]  # labels still parsed

    def test_search_result_from_api(self) -> None:
        result = GitHubSearchResult.from_api(
            {
                "name": "main.py",
                "path": "src/main.py",
                "repository": {"full_name": "aios/aios"},
                "html_url": "https://github.com/aios/aios/blob/main/src/main.py",
            }
        )
        assert result.file_name == "main.py"
        assert result.file_path == "src/main.py"
        assert result.repo == "aios/aios"
        assert result.content_lines == []


class TestInitDestroy:
    """init and destroy."""

    async def test_init_with_config_token(self, monkeypatch) -> None:
        captured: dict[str, Any] = {}

        class FakeClient:
            def __init__(self, **kwargs: Any) -> None:
                captured.update(kwargs)

            async def aclose(self) -> None:
                captured["closed"] = True

        monkeypatch.setattr(httpx, "AsyncClient", FakeClient)
        plugin = GitHubPlugin()
        await plugin.init(_ctx({"token": "ghp_secret", "api_base": "https://api.example.com"}))
        assert plugin._token == "ghp_secret"
        assert plugin._api_base == "https://api.example.com"
        assert captured["base_url"] == "https://api.example.com"
        assert captured["headers"]["Authorization"] == "Bearer ghp_secret"
        await plugin.destroy()
        assert captured["closed"] is True
        assert plugin._client is None

    async def test_init_token_from_env(self, monkeypatch) -> None:
        monkeypatch.setenv("GITHUB_TOKEN", "env-token")

        class FakeClient:
            def __init__(self, **kwargs: Any) -> None:
                pass

            async def aclose(self) -> None:
                pass

        monkeypatch.setattr(httpx, "AsyncClient", FakeClient)
        plugin = GitHubPlugin()
        await plugin.init(_ctx())
        assert plugin._token == "env-token"

    async def test_init_without_token(self, monkeypatch) -> None:
        monkeypatch.delenv("GITHUB_TOKEN", raising=False)

        class FakeClient:
            def __init__(self, **kwargs: Any) -> None:
                pass

            async def aclose(self) -> None:
                pass

        monkeypatch.setattr(httpx, "AsyncClient", FakeClient)
        plugin = GitHubPlugin()
        await plugin.init(_ctx())
        assert plugin._token is None

    async def test_init_missing_httpx(self, monkeypatch) -> None:
        monkeypatch.setattr(github_module, "_HTTPX_AVAILABLE", False)
        plugin = GitHubPlugin()
        with pytest.raises(ImportError, match="httpx"):
            await plugin.init(_ctx())

    async def test_destroy_closes_client(self) -> None:
        plugin = _plugin(lambda request: httpx.Response(200, json={}))
        await plugin.destroy()
        assert plugin._initialized is False
        assert plugin._client is None


class TestHealth:
    """health checks."""

    async def test_health_not_initialized(self) -> None:
        plugin = GitHubPlugin()
        result = await plugin.health()
        assert result.healthy is False

    async def test_health_ok(self) -> None:
        async def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                json={"rate": {"remaining": 42, "limit": 60, "reset": 1700000000}},
            )

        plugin = _plugin(handler)
        result = await plugin.health()
        assert result.healthy is True
        assert result.metrics["rate_remaining"] == 42
        assert result.metrics["authenticated"] is True
        assert "42/60" in result.message

    async def test_health_error_status(self) -> None:
        async def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(403, json={"message": "rate limited"})

        plugin = _plugin(handler)
        result = await plugin.health()
        assert result.healthy is False
        assert "403" in result.message

    async def test_health_exception(self) -> None:
        async def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("connection refused")

        plugin = _plugin(handler)
        result = await plugin.health()
        assert result.healthy is False
        assert "unreachable" in result.message


class TestRepos:
    """Repository operations."""

    async def test_list_repos_authenticated(self) -> None:
        async def handler(request: httpx.Request) -> httpx.Response:
            assert request.url.path == "/user/repos"
            assert request.url.params["sort"] == "created"
            return httpx.Response(200, json=[_repo_dict(), _repo_dict(name="other")])

        plugin = _plugin(handler)
        repos = await plugin.list_repos(sort="created")
        assert len(repos) == 2
        assert repos[0].full_name == "aios/aios"

    async def test_list_repos_by_username_pagination(self) -> None:
        calls: list[str] = []

        async def handler(request: httpx.Request) -> httpx.Response:
            calls.append(request.url.path)
            page = int(request.url.params.get("page", 1))
            if page == 1:
                return httpx.Response(200, json=[_repo_dict()])
            return httpx.Response(200, json=[])

        plugin = _plugin(handler)
        repos = await plugin.list_repos(username="alice", max_results=5)
        assert len(repos) == 1
        assert calls == ["/users/alice/repos", "/users/alice/repos"]

    async def test_list_repos_api_error(self) -> None:
        async def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(404, json={"message": "not found"})

        plugin = _plugin(handler)
        with pytest.raises(httpx.HTTPStatusError):
            await plugin.list_repos(username="ghost")

    async def test_search_repos(self) -> None:
        async def handler(request: httpx.Request) -> httpx.Response:
            assert request.url.path == "/search/repositories"
            assert request.url.params["q"] == "language:python"
            return httpx.Response(200, json={"items": [_repo_dict()]})

        plugin = _plugin(handler)
        repos = await plugin.search_repos("language:python")
        assert len(repos) == 1

    async def test_get_repo_stats(self) -> None:
        async def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path.endswith("/languages"):
                return httpx.Response(200, json={"Python": 100})
            if request.url.path.endswith("/contributors"):
                return httpx.Response(
                    200,
                    headers={
                        "Link": (
                            'https://api.github.com/repos/aios/aios'
                            '/contributors?page=4>; rel="last"'
                        )
                    },
                    json=[{"login": "a"}],
                )
            return httpx.Response(200, json=_repo_dict(topics=["ai"], license={"spdx_id": "MIT"}))

        plugin = _plugin(handler)
        stats = await plugin.get_repo_stats("aios/aios")
        assert stats["name"] == "aios/aios"
        assert stats["languages"] == {"Python": 100}
        assert stats["contributors_approx"] == 4
        assert stats["license"] == "MIT"
        assert stats["topics"] == ["ai"]

    async def test_get_repo_stats_no_link_header(self) -> None:
        async def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path.endswith("/languages"):
                return httpx.Response(200, json={})
            if request.url.path.endswith("/contributors"):
                return httpx.Response(200, json=[{"login": "a"}, {"login": "b"}])
            return httpx.Response(200, json=_repo_dict())

        plugin = _plugin(handler)
        stats = await plugin.get_repo_stats("aios/aios")
        assert stats["contributors_approx"] == 2

    async def test_get_repo_stats_contributors_404(self) -> None:
        async def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path.endswith("/languages"):
                return httpx.Response(200, json={})
            if request.url.path.endswith("/contributors"):
                return httpx.Response(404, json={})
            return httpx.Response(200, json=_repo_dict())

        plugin = _plugin(handler)
        stats = await plugin.get_repo_stats("aios/aios")
        assert stats["contributors_approx"] == 0


class TestIssues:
    """Issue operations."""

    async def test_list_issues_filters_prs(self) -> None:
        async def handler(request: httpx.Request) -> httpx.Response:
            assert request.url.path == "/repos/aios/aios/issues"
            assert request.url.params["labels"] == "bug,urgent"
            return httpx.Response(
                200,
                json=[_issue_dict(), _issue_dict(number=2, pull_request={}, title="PR #2")],
            )

        plugin = _plugin(handler)
        issues = await plugin.list_issues("aios/aios", labels="bug,urgent")
        assert len(issues) == 1
        assert issues[0].number == 1

    async def test_get_issue(self) -> None:
        async def handler(request: httpx.Request) -> httpx.Response:
            assert request.url.path == "/repos/aios/aios/issues/7"
            return httpx.Response(200, json=_issue_dict(number=7))

        plugin = _plugin(handler)
        issue = await plugin.get_issue("aios/aios", 7)
        assert issue.number == 7
        assert issue.title == "Bug"

    async def test_create_issue(self) -> None:
        async def handler(request: httpx.Request) -> httpx.Response:
            assert request.method == "POST"
            payload = request.read().decode()
            assert '"title":"New issue"' in payload
            assert '"labels":["bug"]' in payload
            return httpx.Response(201, json=_issue_dict(number=99, title="New issue"))

        plugin = _plugin(handler)
        issue = await plugin.create_issue("aios/aios", "New issue", labels=["bug"])
        assert issue.number == 99

    async def test_create_issue_requires_token(self) -> None:
        plugin = _plugin(lambda request: httpx.Response(201, json={}), token=None)
        with pytest.raises(ValueError, match="authentication"):
            await plugin.create_issue("aios/aios", "No auth")

    async def test_list_pull_requests(self) -> None:
        async def handler(request: httpx.Request) -> httpx.Response:
            assert request.url.path == "/repos/aios/aios/pulls"
            assert request.url.params["state"] == "closed"
            return httpx.Response(
                200,
                json=[
                    {
                        "number": 10,
                        "title": "Fix bug",
                        "user": {"login": "bob"},
                        "state": "closed",
                        "html_url": "https://github.com/aios/aios/pull/10",
                        "body": "fixes stuff",
                        "created_at": "2025-01-01T00:00:00Z",
                        "draft": False,
                    }
                ],
            )

        plugin = _plugin(handler)
        prs = await plugin.list_pull_requests("aios/aios", state="closed")
        assert len(prs) == 1
        assert prs[0]["number"] == 10
        assert prs[0]["author"] == "bob"


class TestSearchAndContent:
    """Code search and file content."""

    async def test_search_code(self) -> None:
        async def handler(request: httpx.Request) -> httpx.Response:
            assert request.url.path == "/search/code"
            assert request.url.params["q"] == "repo:aios/aios def parse"
            return httpx.Response(
                200,
                json={
                    "items": [
                        {
                            "name": "parse.py",
                            "path": "parse.py",
                            "repository": {"full_name": "aios/aios"},
                            "html_url": "https://github.com/aios/aios/blob/main/parse.py",
                        }
                    ]
                },
            )

        plugin = _plugin(handler)
        results = await plugin.search_code("def parse", repo="aios/aios")
        assert len(results) == 1
        assert results[0].repo == "aios/aios"

    async def test_search_code_no_repo(self) -> None:
        async def handler(request: httpx.Request) -> httpx.Response:
            assert request.url.params["q"] == "def parse"
            return httpx.Response(200, json={"items": []})

        plugin = _plugin(handler)
        assert await plugin.search_code("def parse") == []

    async def test_read_file_base64(self) -> None:
        import base64

        encoded = base64.b64encode(b"print('hello')").decode()

        async def handler(request: httpx.Request) -> httpx.Response:
            assert request.url.params["ref"] == "main"
            return httpx.Response(200, json={"content": encoded, "encoding": "base64"})

        plugin = _plugin(handler)
        content = await plugin.read_file_content("aios/aios", "main.py")
        assert content == "print('hello')"

    async def test_read_file_plain(self) -> None:
        async def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={"content": "raw text", "encoding": ""})

        plugin = _plugin(handler)
        assert await plugin.read_file_content("aios/aios", "README.md") == "raw text"

    async def test_read_file_not_found(self) -> None:
        async def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(404, json={"message": "Not Found"})

        plugin = _plugin(handler)
        assert await plugin.read_file_content("aios/aios", "missing.py") is None

    async def test_read_directory_returns_none(self) -> None:
        async def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json=[{"name": "a.py"}, {"name": "b.py"}])

        plugin = _plugin(handler)
        assert await plugin.read_file_content("aios/aios", "src") is None

    async def test_read_binary_file_fallback(self) -> None:
        async def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={"content": "A", "encoding": "base64"})

        plugin = _plugin(handler)
        content = await plugin.read_file_content("aios/aios", "data.bin")
        assert "[Binary file: data.bin]" in content

    async def test_get_client_not_initialized(self) -> None:
        plugin = GitHubPlugin()
        with pytest.raises(RuntimeError, match="not initialized"):
            plugin._get_client()
