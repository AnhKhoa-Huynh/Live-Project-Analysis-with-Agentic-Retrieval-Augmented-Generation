"""Read-only source tools. Run as a stdio MCP server with python -m threadline.mcp_server."""

from mcp.server.fastmcp import FastMCP

from threadline.config import Settings
from threadline.github_source import GitHubSource
from threadline.models import Issue, SearchResult
from threadline.sources import DemoSource, JiraSource

server = FastMCP("threadline-sources")


def source():
    settings = Settings(_env_file=None)
    return {"demo": DemoSource, "jira": JiraSource, "github": GitHubSource}[settings.source](
        settings
    )


@server.tool()
async def search_issues(query: str, since: str, until: str) -> SearchResult:
    """Search updated-since candidates. The agent filters history through the until date."""
    return await source().search(query[:200], since, until)


@server.tool()
async def get_issue(key: str) -> Issue:
    """Read an issue, its current state, linked issue keys and bounded change history."""
    return await source().get(key)


if __name__ == "__main__":
    server.run(transport="stdio")
