"""GitHub issues and pull requests, read from the REST API through MCP."""

import asyncio
import re
from contextlib import nullcontext
from datetime import date

import httpx

from threadline.config import Settings
from threadline.models import Change, Issue, SearchResult
from threadline.sources import SourceError, search_words


class GitHubSource:
    def __init__(self, settings: Settings, client: httpx.AsyncClient | None = None):
        self.settings = settings
        self.client = client
        self.root = f"/repos/{settings.github_repo}"

    async def request(self, path: str, params: dict | None = None) -> tuple[object, bool]:
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "threadline-project-briefings",
        }
        if self.settings.github_token:
            headers["Authorization"] = f"Bearer {self.settings.github_token}"
        client_context = (
            nullcontext(self.client)
            if self.client is not None
            else httpx.AsyncClient(
                base_url="https://api.github.com",
                headers=headers,
                timeout=20,
                follow_redirects=False,
            )
        )
        async with client_context as client:
            for attempt in range(3):
                try:
                    response = await client.get(path, params=params)
                except httpx.RequestError:
                    raise SourceError("GitHub could not be reached") from None
                if response.status_code in (429, 500, 502, 503, 504) and attempt < 2:
                    await asyncio.sleep(2**attempt)
                    continue
                if (
                    response.status_code == 403
                    and response.headers.get("X-RateLimit-Remaining") == "0"
                ):
                    raise SourceError(
                        "GitHub rate limit reached; retry after the reset or configure a token"
                    )
                if response.status_code != 200:
                    raise SourceError(f"GitHub returned HTTP {response.status_code}")
                return response.json(), 'rel="next"' in response.headers.get("Link", "")
        raise SourceError("GitHub is temporarily unavailable")

    def issue(self, row: dict) -> Issue:
        number = row["number"]
        expected = f"https://github.com/{self.settings.github_repo}/"
        if not row["html_url"].lower().startswith(expected.lower()):
            raise SourceError("GitHub returned an issue outside the configured repository")
        body = row.get("body") or "No description provided."
        labels = [label["name"] for label in row.get("labels", [])]
        links = {int(n) for n in re.findall(r"(?<![\w/])#(\d+)\b", body)}
        links.update(
            int(n) for n in re.findall(re.escape(expected) + r"(?:issues|pull)/(\d+)\b", body, re.I)
        )
        links.discard(number)
        links.discard(0)
        kind = "Pull request" if "pull_request" in row else "Issue"
        return Issue(
            key=f"{self.settings.project}-{number}",
            title=row["title"],
            body=f"Type: {kind}\nLabels: {', '.join(labels) or 'None'}\n{body[:14000]}",
            url=row["html_url"],
            updated=row["updated_at"],
            status=row["state"],
            priority="Not specified",
            owner=", ".join(a["login"] for a in row.get("assignees", [])) or "Unassigned",
            links=[f"{self.settings.project}-{n}" for n in sorted(links)[:8]],
            changes=[
                Change(at=row["created_at"], field="created", before="Not created", after=kind)
            ],
            history_complete=False,
        )

    async def search(self, query: str, since: str, until: str) -> SearchResult:
        start = date.fromisoformat(since).isoformat()
        date.fromisoformat(until)
        terms = " ".join(search_words(query))
        # Repository and date constraints come from configuration, never model-supplied qualifiers.
        q = f"repo:{self.settings.github_repo} updated:>={start}"
        if terms:
            q += f" {terms} in:title,body"
        rows = []
        for page in range(1, 3):
            data, more = await self.request(
                "/search/issues",
                {"q": q, "sort": "updated", "order": "desc", "per_page": 30, "page": page},
            )
            rows.extend(self.issue(row) for row in data.get("items", []))
            if not more:
                return SearchResult(issues=rows, truncated=data.get("incomplete_results", False))
        return SearchResult(issues=rows, truncated=True)

    async def get(self, key: str) -> Issue:
        match = re.fullmatch(re.escape(self.settings.project) + r"-(\d+)", key)
        if not match:
            raise SourceError("Invalid issue key")
        number = match[1]
        row, _ = await self.request(f"{self.root}/issues/{number}")
        issue = self.issue(row)
        changes = list(issue.changes)
        comments = []
        links = set(issue.links)
        more = False
        for page in range(1, 3):
            timeline, more = await self.request(
                f"{self.root}/issues/{number}/timeline", {"per_page": 50, "page": page}
            )
            for event in timeline:
                at, kind = event.get("created_at"), event.get("event")
                if not at:
                    continue
                if kind in {"closed", "reopened", "merged"}:
                    # A close event is not proof a bug was fixed or a PR merged.
                    changes.append(Change(at=at, field="event", before="Recorded", after=kind))
                elif kind == "renamed":
                    rename = event.get("rename", {})
                    changes.append(
                        Change(
                            at=at,
                            field="title",
                            before=rename.get("from", ""),
                            after=rename.get("to", ""),
                        )
                    )
                elif kind in {"labeled", "unlabeled"}:
                    changes.append(
                        Change(
                            at=at,
                            field=kind,
                            before="Recorded",
                            after=event.get("label", {}).get("name", ""),
                        )
                    )
                elif kind == "commented":
                    comments.append(f"Comment {at}: {(event.get('body') or '')[:1800]}")
                elif kind == "cross-referenced":
                    linked = event.get("source", {}).get("issue", {})
                    if (
                        linked.get("html_url", "")
                        .lower()
                        .startswith(f"https://github.com/{self.settings.github_repo}/".lower())
                    ):
                        links.add(f"{self.settings.project}-{linked['number']}")
            if not more:
                break
        # Keep the latest comments among the bounded timeline pages and expose incomplete history.
        return issue.model_copy(
            update={
                "changes": changes,
                "links": sorted(links)[:8],
                "body": issue.body + "\n\n" + "\n".join(comments[-4:]),
                "history_complete": not more,
            }
        )
