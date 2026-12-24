# Live connection check

On 24 December 2026, the GitHub connector was exercised through the actual stdio MCP client/server, not an HTTP fixture.

- Repository: `fastapi/fastapi`
- Search window: 17–24 December 2026
- Search response: 34 issues/pull requests, no page truncation reported
- Detail read: [FastAPI pull request #17005](https://github.com/fastapi/fastapi/pull/17005), “Add CodSpeed Walltime benchmarks on Ryzen runners”
- Issue and timeline endpoints returned HTTP 200; the returned timeline was not capped

This verifies live source retrieval and transport. It does not establish answer quality, model availability, PostgreSQL persistence or a successful public deployment. Those require separate checks with configured accounts.

A browser-initiated extractive briefing for the same window completed in 9.7 seconds: 13 MCP tool calls, 11 readable sources and 10 cited findings. One invalid `#0` reference was excluded and disclosed as a gap; the parser was then corrected to ignore zero-valued references. The run also disclosed sampling 8 of 34 initial matches. This was an extractive run, not a live model evaluation.
