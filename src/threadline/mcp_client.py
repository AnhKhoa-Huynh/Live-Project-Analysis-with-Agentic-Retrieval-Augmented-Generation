import asyncio
import json
import os
import sys
from contextlib import asynccontextmanager
from datetime import timedelta

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from threadline.config import Settings
from threadline.sources import SourceError


class SourceTools:
    def __init__(self, session: ClientSession):
        self.session = session

    async def call(self, name: str, arguments: dict) -> dict:
        if name not in {"search_issues", "get_issue"}:
            raise SourceError("Tool is not on the read-only allowlist")
        async with asyncio.timeout(75):
            result = await self.session.call_tool(name, arguments)
        if result.isError:
            raise SourceError(f"{name} failed; check source access and configuration")
        if result.structuredContent:
            return result.structuredContent
        for block in result.content:
            if block.type == "text":
                return json.loads(block.text)
        raise SourceError("MCP tool returned no structured evidence")


@asynccontextmanager
async def connect(settings: Settings):
    # Jira needs its own credentials, not the model key or unrelated process secrets.
    env = {k: os.environ[k] for k in ("PATH", "SYSTEMROOT", "PYTHONPATH") if k in os.environ}
    env.update(
        {
            "THREADLINE_SOURCE": settings.source,
            "THREADLINE_MODEL_MODE": "extractive",
            "THREADLINE_ENV": "test" if settings.environment == "test" else "local",
            "THREADLINE_PROJECT": settings.project,
            "THREADLINE_GITHUB_REPO": settings.github_repo,
            "GITHUB_TOKEN": settings.github_token,
            "THREADLINE_DEMO_FILE": str(settings.fixture_path.resolve()),
            "JIRA_BASE_URL": settings.jira_base_url,
            "JIRA_EMAIL": settings.jira_email,
            "JIRA_API_TOKEN": settings.jira_api_token,
        }
    )
    params = StdioServerParameters(
        command=sys.executable, args=["-m", "threadline.mcp_server"], env=env
    )
    async with stdio_client(params) as (read, write):
        async with ClientSession(
            read, write, read_timeout_seconds=timedelta(seconds=75)
        ) as session:
            await session.initialize()
            available = {t.name for t in (await session.list_tools()).tools}
            if not {"search_issues", "get_issue"} <= available:
                raise SourceError("MCP source is missing the required read tools")
            yield SourceTools(session)
