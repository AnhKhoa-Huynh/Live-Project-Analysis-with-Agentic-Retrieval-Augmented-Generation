import os
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from threadline.app import create_app
from threadline.config import Settings
from threadline.github_source import GitHubSource
from threadline.models import MemoryInput
from threadline.sources import SourceError
from threadline.store import Store


def github_issue(**changes):
    return dict(
        number=42,
        title="Fix request parsing",
        body="Related to #41",
        html_url="https://github.com/fastapi/fastapi/issues/42",
        state="closed",
        created_at="2026-10-01T00:00:00Z",
        updated_at="2026-12-01T00:00:00Z",
        labels=[],
        assignees=[],
        **changes,
    )


@pytest.mark.asyncio
async def test_github_timeline_is_evidence_not_inferred_fix():
    def handler(request):
        if request.url.path.endswith("timeline"):
            return httpx.Response(
                200,
                json=[
                    {"event": "closed", "created_at": "2026-12-01T00:00:00Z"},
                    {
                        "event": "commented",
                        "created_at": "2026-11-01T00:00:00Z",
                        "body": "Needs testing",
                    },
                ],
            )
        return httpx.Response(200, json=github_issue())

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="https://api.github.com"
    ) as client:
        source = GitHubSource(Settings(_env_file=None), client)
        issue = await source.get("GH-42")
    assert issue.changes[-1].after == "closed"
    assert "Needs testing" in issue.body
    assert issue.history_complete
    assert issue.links == ["GH-41"]


@pytest.mark.asyncio
async def test_github_search_pins_repository_and_discloses_truncation():
    queries = []

    def handler(request):
        queries.append(request.url.params["q"])
        return httpx.Response(200, json={"items": [github_issue()], "incomplete_results": True})

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="https://api.github.com"
    ) as client:
        source = GitHubSource(Settings(_env_file=None), client)
        result = await source.search("parsing", "2026-10-01", "2026-11-01")
    assert queries == ["repo:fastapi/fastapi updated:>=2026-10-01 parsing in:title,body"]
    assert result.truncated
    assert result.issues[0].updated.date() > date(2026, 11, 1)


@pytest.mark.asyncio
async def test_github_rate_limit_and_repository_boundary():
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda r: httpx.Response(403, headers={"X-RateLimit-Remaining": "0"})
        ),
        base_url="https://api.github.com",
    ) as client:
        source = GitHubSource(Settings(_env_file=None), client)
        with pytest.raises(SourceError, match="rate limit"):
            await source.get("GH-42")
    row = github_issue()
    row["html_url"] = "https://github.com/other/repo/issues/42"
    with pytest.raises(SourceError, match="outside"):
        source.issue(row)


def test_production_rejects_missing_database_and_fictional_source():
    with pytest.raises(ValidationError, match="persistent PostgreSQL"):
        Settings(_env_file=None, environment="production")
    with pytest.raises(ValidationError, match="Fictional"):
        Settings(_env_file=None, source="demo")


def test_auth_body_limits_and_health(settings):
    # Use SQLite to isolate HTTP policy from the production database connection.
    configured = settings.model_copy(
        update={
            "environment": "production",
            "auth_username": "owner",
            "auth_password": "a-very-long-test-password-only",
            "public_origin": "https://testserver",
        }
    )
    with TestClient(create_app(configured)) as client:
        assert client.get("/health").status_code == 200
        assert client.get("/api/runs").status_code == 401
        assert client.get("/static/app.js").status_code == 401
        client.auth = (configured.auth_username, configured.auth_password)
        assert client.get("/api/runs").status_code == 200
        assert client.get("/ready").status_code == 200
        assert client.post("/api/memories", content="x" * 65537).status_code == 413
        assert (
            client.post(
                "/api/memories", headers={"Origin": "https://evil.example"}, json={}
            ).status_code
            == 403
        )


def test_request_budget_survives_restart(store):
    assert store.reserve_request("project", 1)
    assert not Store(store.path).reserve_request("project", 1)
    assert store.reserve_request("another-project", 1)


@pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="Needs disposable PostgreSQL")
def test_postgres_restart_isolation_expiry_and_atomic_budget(tmp_path):
    url = os.environ["TEST_DATABASE_URL"]
    scope = "test-" + str(uuid4())
    first = Store(tmp_path / "unused.sqlite3", url)
    item = MemoryInput(key="style", text="Keep it short", session_id="session-one")
    first.remember(scope, item)
    reopened = Store(tmp_path / "unused.sqlite3", url)
    saved = reopened.memories(scope, "session-two")
    assert saved[0]["text"] == "Keep it short"
    assert reopened.memories(scope + "-other", "session-one") == []
    reopened.remember(scope, item.model_copy(update={"text": "Put risks first"}))
    assert len(reopened.memories(scope, "session-one")) == 1
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: reopened.reserve_request(scope, 1), range(4)))
    assert results.count(True) == 1
    with reopened.db() as db:
        db.execute("UPDATE memories SET expires=0 WHERE scope=?", (scope,))
    assert not reopened.memories(scope, "session-one")
