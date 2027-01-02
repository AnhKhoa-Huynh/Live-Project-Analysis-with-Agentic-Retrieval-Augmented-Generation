import asyncio
import json
import re
from contextlib import nullcontext
from datetime import date

import httpx

from threadline.config import Settings
from threadline.models import Change, Issue, SearchResult


class SourceError(Exception):
    """A safe error that can be shown without upstream credentials or response bodies."""


def adf_text(value) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return "\n".join(filter(None, (adf_text(item) for item in value)))
    if isinstance(value, dict):
        return value.get("text", "") or adf_text(value.get("content", []))
    return ""


def search_words(text: str) -> list[str]:
    # Only literal words reach JQL; neither the user nor the model can submit JQL.
    return re.findall(r"[a-zA-Z0-9_-]+", text)[:8]


class DemoSource:
    def __init__(self, settings: Settings):
        self.settings = settings

    def read(self) -> list[Issue]:
        return [
            Issue.model_validate(row) for row in json.loads(self.settings.fixture_path.read_text())
        ]

    async def search(self, query: str, since: str, until: str) -> SearchResult:
        start = date.fromisoformat(since)
        date.fromisoformat(until)  # Validate the bound; the agent applies it to change history.
        words = [w.lower() for w in search_words(query)]
        rows = [
            i
            for i in self.read()
            if i.key.startswith(self.settings.project + "-")
            and start <= i.updated.date()
            and (not words or any(w in i.evidence_text().lower() for w in words))
        ]
        rows.sort(key=lambda i: i.updated, reverse=True)
        # Search is an index hit. Full history is read with get_issue, as in Jira.
        hits = [i.model_copy(update={"changes": [], "history_complete": False}) for i in rows[:40]]
        return SearchResult(issues=hits, truncated=len(rows) > 40)

    async def get(self, key: str) -> Issue:
        for issue in self.read():
            if issue.key == key and key.startswith(self.settings.project + "-"):
                return issue
        raise SourceError("Issue is unavailable in this project")


class JiraSource:
    fields = "summary,description,status,priority,assignee,updated,issuelinks,project"

    def __init__(self, settings: Settings, client: httpx.AsyncClient | None = None):
        self.settings = settings
        self.client = client

    async def request(self, path: str, params: dict) -> dict:
        client_context = (
            nullcontext(self.client)
            if self.client is not None
            else httpx.AsyncClient(
                base_url=self.settings.jira_base_url.rstrip("/"),
                auth=(self.settings.jira_email, self.settings.jira_api_token),
                timeout=20,
                follow_redirects=False,
            )
        )
        async with client_context as client:
            for attempt in range(3):
                try:
                    response = await client.get(path, params=params)
                except httpx.RequestError as exc:
                    raise SourceError("Jira could not be reached") from exc
                if response.status_code == 429 or response.status_code >= 500:
                    if attempt < 2:
                        try:
                            delay = min(float(response.headers.get("Retry-After", 2**attempt)), 5)
                        except ValueError:
                            delay = 2**attempt
                        await asyncio.sleep(max(delay, 0))
                        continue
                if response.status_code != 200:
                    raise SourceError(f"Jira returned HTTP {response.status_code}")
                return response.json()
        raise SourceError("Jira is temporarily unavailable")

    def issue(self, row: dict) -> Issue:
        f = row["fields"]
        if f.get("project", {}).get("key") != self.settings.project:
            raise SourceError("Issue is outside the configured project")
        links = []
        for link in f.get("issuelinks", []):
            for direction in ("inwardIssue", "outwardIssue"):
                key = link.get(direction, {}).get("key", "")
                if key.startswith(self.settings.project + "-"):
                    links.append(key)
        return Issue(
            key=row["key"],
            title=f["summary"],
            body=adf_text(f.get("description"))[:16000],
            url=f"{self.settings.jira_base_url.rstrip('/')}/browse/{row['key']}",
            updated=f["updated"],
            status=f["status"]["name"],
            priority=(f.get("priority") or {}).get("name", "Unspecified"),
            owner=(f.get("assignee") or {}).get("displayName", "Unassigned"),
            links=links,
            history_complete=False,
        )

    async def search(self, query: str, since: str, until: str) -> SearchResult:
        start = date.fromisoformat(since).isoformat()
        date.fromisoformat(until)
        # No upper bound on last-updated: a later edit must not hide an in-window change.
        # The agent filters dated history after fetching the full issue.
        jql = f'project = "{self.settings.project}" AND updated >= "{start}"'
        words = search_words(query)
        if words:
            jql += " AND (" + " OR ".join(f'text ~ "{w}"' for w in words) + ")"
        params = {"jql": jql + " ORDER BY updated DESC", "maxResults": 40, "fields": self.fields}
        rows = []
        for _ in range(3):
            data = await self.request("/rest/api/3/search/jql", params)
            rows.extend(self.issue(row) for row in data.get("issues", []))
            token = data.get("nextPageToken")
            if not token:
                return SearchResult(issues=rows)
            params["nextPageToken"] = token
        return SearchResult(issues=rows, truncated=True)

    async def get(self, key: str) -> Issue:
        if not re.fullmatch(re.escape(self.settings.project) + r"-\d+", key):
            raise SourceError("Invalid issue key for this project")
        row = await self.request(f"/rest/api/3/issue/{key}", {"fields": self.fields})
        issue = self.issue(row)
        changes = []
        offset, total, complete = 0, 0, True
        for page in range(3):
            data = await self.request(
                f"/rest/api/3/issue/{key}/changelog", {"startAt": offset, "maxResults": 100}
            )
            total = data.get("total", 0)
            for history in data.get("values", []):
                changes.extend(
                    Change(
                        at=history["created"],
                        field=item["field"],
                        before=(item.get("fromString") or "(empty)")[:1000],
                        after=(item.get("toString") or "(empty)")[:1000],
                    )
                    for item in history.get("items", [])
                )
            if data.get("isLast") or offset + 100 >= total:
                return issue.model_copy(update={"changes": changes, "history_complete": complete})
            if page == 0 and total > 300:
                # Spend the remaining two pages on recent history rather than the oldest 300.
                offset, complete = total - 200, False
            else:
                offset += 100
        return issue.model_copy(update={"changes": changes, "history_complete": False})
