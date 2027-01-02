import httpx
import pytest

from threadline.config import Settings
from threadline.demo import advance
from threadline.sources import DemoSource, JiraSource, SourceError, adf_text


def jira_settings(tmp_path):
    return Settings(
        _env_file=None,
        source="jira",
        model_mode="demo",
        project="ORBIT",
        data_dir=tmp_path,
        jira_base_url="https://example.atlassian.net",
        jira_email="test@example.com",
        jira_api_token="test-placeholder",
    )


def jira_row(key="ORBIT-1"):
    return {
        "key": key,
        "fields": {
            "project": {"key": "ORBIT"},
            "summary": "A test issue",
            "description": {"content": [{"text": "Test description"}]},
            "updated": "2026-11-01T12:00:00Z",
            "status": {"name": "Done"},
            "assignee": None,
            "priority": {"name": "Low"},
            "issuelinks": [],
        },
    }


async def test_demo_is_read_live_on_each_call(settings):
    source = DemoSource(settings)
    assert (await source.get("ORBIT-102")).status == "Blocked"
    advance(settings.fixture_path)
    assert (await source.get("ORBIT-102")).status == "Done"


async def test_demo_date_filter_and_search_preview(settings):
    source = DemoSource(settings)
    assert not (await source.search("", "2027-01-01", "2027-12-31")).issues
    hits = await source.search("tax identifiers", "2026-10-01", "2026-12-31")
    assert {i.key for i in hits.issues} == {"ORBIT-102", "ORBIT-105"}
    assert all(not i.changes and not i.history_complete for i in hits.issues)


async def test_jira_search_paginates_and_constrains_jql(tmp_path):
    calls = []

    def handler(request):
        calls.append(request)
        assert request.url.path == "/rest/api/3/search/jql"
        jql = request.url.params["jql"]
        assert 'project = "ORBIT"' in jql
        assert 'updated >= "2026-10-01"' in jql
        assert "updated <" not in jql
        if len(calls) == 1:
            return httpx.Response(200, json={"issues": [jira_row()], "nextPageToken": "page2"})
        assert request.url.params["nextPageToken"] == "page2"
        return httpx.Response(200, json={"issues": [jira_row("ORBIT-2")]})

    async with httpx.AsyncClient(
        base_url="https://example.atlassian.net", transport=httpx.MockTransport(handler)
    ) as client:
        result = await JiraSource(jira_settings(tmp_path), client).search(
            'test" OR project=SECRET', "2026-10-01", "2026-12-31"
        )
    assert len(result.issues) == 2
    assert not result.truncated
    assert 'text ~ "project"' in calls[0].url.params["jql"]


async def test_jira_history_pagination(tmp_path):
    def handler(request):
        if not request.url.path.endswith("/changelog"):
            return httpx.Response(200, json=jira_row())
        offset = int(request.url.params["startAt"])
        return httpx.Response(
            200,
            json={
                "total": 101,
                "isLast": offset == 100,
                "values": [
                    {
                        "created": "2026-11-01T12:00:00Z",
                        "items": [
                            {
                                "field": "status",
                                "fromString": "To Do",
                                "toString": f"State {offset}",
                            }
                        ],
                    }
                ],
            },
        )

    async with httpx.AsyncClient(
        base_url="https://example.atlassian.net", transport=httpx.MockTransport(handler)
    ) as client:
        result = await JiraSource(jira_settings(tmp_path), client).get("ORBIT-1")
    assert len(result.changes) == 2
    assert result.history_complete


async def test_jira_rate_limit_retries_but_does_not_leak_response(tmp_path):
    calls = []

    def handler(request):
        calls.append(request)
        if len(calls) < 3:
            return httpx.Response(429, headers={"Retry-After": "0"}, text="private details")
        return httpx.Response(403, text="private details")

    async with httpx.AsyncClient(
        base_url="https://example.atlassian.net", transport=httpx.MockTransport(handler)
    ) as client:
        with pytest.raises(SourceError, match="HTTP 403") as exc:
            await JiraSource(jira_settings(tmp_path), client).search("", "2026-01-01", "2026-12-31")
    assert len(calls) == 3
    assert "private" not in str(exc.value)


@pytest.mark.parametrize("key", ["OTHER-1", "../secrets", "ORBIT-1/changelog", "ORBIT-1?x=2"])
async def test_jira_rejects_keys_outside_project(tmp_path, key):
    with pytest.raises(SourceError, match="Invalid issue key"):
        await JiraSource(jira_settings(tmp_path)).get(key)


def test_adf_nested_blocks_and_empty_values():
    assert (
        adf_text({"content": [{"content": [{"text": "First"}]}, {"text": "Second"}]})
        == "First\nSecond"
    )
    assert adf_text(None) == ""


@pytest.mark.parametrize("source_kind", ["jira", "github"])
async def test_injected_http_client_is_not_recreated_or_closed(source_kind, monkeypatch, tmp_path):
    from threadline.github_source import GitHubSource

    async with httpx.AsyncClient(
        base_url="https://example.invalid",
        transport=httpx.MockTransport(lambda request: httpx.Response(200, json={"ok": True})),
    ) as client:

        def unexpected_client(*args, **kwargs):
            raise AssertionError("An injected client should not require an owned client")

        monkeypatch.setattr(httpx, "AsyncClient", unexpected_client)
        config = jira_settings(tmp_path)
        if source_kind == "jira":
            assert await JiraSource(config, client).request("/issue", {}) == {"ok": True}
        else:
            assert await GitHubSource(config, client).request("/issue", {}) == ({"ok": True}, False)
        assert not client.is_closed
