# Architecture notes

The question this project is built around is: “What changed this quarter, and what needs attention?” Answering it needs two different kinds of evidence: dated changes and current issue state. Treating both as one search result is an easy way to report an old blocker as a current risk.

## Boundaries

`app.py` serves the interface and API. `agent.py` owns orchestration and budgets. The agent sees two MCP tools: `search_issues` and `get_issue`. The bundled stdio server translates those calls into GitHub or Jira Cloud reads. A fictional source is permitted only in the test environment. The model never receives a Jira token or arbitrary HTTP/network tools.

The source is read-only. Model output can choose search terms and issue keys; it cannot supply JQL, change the project, alter dates, write memory, or select an arbitrary tool. Issue keys are validated against the configured project. JQL terms are reduced to literal words. Tool descriptions are application code, not source content.

## Retrieval and time

1. Read up to four recent questions and eight saved notes.
2. Produce a structured plan. Always include one broad project search, then up to two model-selected searches.
3. Search for issues updated on or after the window's start. **Do not upper-bound `updated`**: an issue edited in January may still contain an important December change.
4. Rank the current candidates using FTS5 BM25, weighting titles more strongly. Fill unmatched positions by recency. Fetch up to eight issues in full.
5. Inspect gaps and linked issue keys. Run at most two extra searches and fetch up to four further issues, within the overall tool budget.
6. Restrict changelog entries to the requested dates. Provide current status separately. Write claims, then validate their citation keys and quotes.

Linked dependencies may predate the window. They are fetched directly when relevant. The current risks section describes **now**, not the risk register as it existed at the end of a historical window. The interface states this distinction.

Jira searches fetch up to three pages of 40 issues. Histories fetch up to three pages of 100 entries. For a history longer than 300 entries, the connector reads the first page and the latest two pages, and marks history incomplete. This keeps recent changes visible without pretending to reconstruct a whole project. Jira's search index can lag behind writes; Threadline does not promise transactional snapshots across tools.

GitHub searches read at most two pages of 30 results. Issue timelines read at most two pages of 50 events, in API order, and report incomplete history when more exists. On long threads, recent events may be outside that cap. Timeline event records distinguish closing from merging; neither a report nor a close proves a fix.

Evidence is bounded to 12,000 characters per issue for the model. The quote validator uses that same snapshot. Source descriptions are not chunked into overlapping fragments: issue state and its dated history form the retrieval unit. GitHub includes up to four comments from the timeline pages it reads. Jira comments and attachments are not ingested.

## Memory is not the document store

PostgreSQL (production) or SQLite (local) holds `memories`, `turns`, `runs` and an hourly `request_budget`. The retrieval index is a separate, temporary SQLite FTS5 index built for each ranking call.

| State | Retention | Used for |
| --- | --- | --- |
| Session note | 2 hours, current session only | Temporary user context |
| Long-term note | 90 days | Preferences and explicit project notes |
| Recent questions | 2 hours; last 4 recalled | Resolving follow-up references |
| Run snapshots | 7 days; latest 100 retained | Inspecting prior evidence and traces |

Memory is partitioned by source, repository or Jira origin, and project. Reusing a note's name and lifetime replaces it. A maximum of 50 notes prevents unbounded growth. Preference notes rank first; project notes use keyword overlap for recall. Memory is user context, never a source citation. There is no automatic promotion of emails, issues, model answers, or source instructions into long-term memory.

The trace stores recalled note IDs and names rather than duplicating their text. Forgetting a note removes it from future recall; it cannot retract a past answer already influenced by it. Clear run history to remove saved runs and recent questions. Database deletion is logical, not a promise of forensic erasure. Local backups and exported files are outside the app's control.

## Failure behaviour

| Failure | Result |
| --- | --- |
| Search fails | Other searches continue; coverage gap recorded |
| Issue read fails | Issue excluded from synthesis; gap recorded |
| No evidence | No factual answer; explicit abstention |
| Jira rate limit or 5xx | Up to two retries; bounded backoff |
| Invalid model JSON | Retry once, then record an error run |
| Citation key or quote invalid | Remove the entire claim |
| Budget exceeded | Stop and record the limit |
| Second concurrent briefing | HTTP 429 instead of starting another agent |

There is no retry loop that silently switches from a failed live model to demo output. Source error messages are sanitised before they reach run records. OpenTelemetry spans contain identifiers, timings, and status; documents and memory text stay out of the exporter.

## Choices worth revisiting

**BM25 instead of embeddings.** It gives a cheap, explainable baseline for exact issue vocabulary. The included ranking set is deliberately small. It does not justify claiming BM25 is better in general. A useful next experiment is a held-out set with paraphrases, aliases, and cross-issue questions, comparing hybrid search against this baseline.

**One bounded follow-up round.** It handles missing dependencies without an unconstrained loop. It can miss longer dependency chains. The trace makes this visible; more rounds should earn their extra latency in an evaluation.

**Explicit memory writes.** Asking the user to choose what persists is less automatic, but avoids accidental retention and source-driven memory poisoning. A future model could propose a note; promotion should still require user acceptance.

**Quote validation rather than a second “judge” model.** Deterministic validation catches invented sources and quotations cheaply. It does not prove that a quote entails the claim, that the source is correct, or that every relevant issue was found. Semantic grounding needs a separate evaluation.

**Single-owner deployment.** Production requires HTTPS configuration, owner authentication, a persistent PostgreSQL database and a live model. Session IDs organise context; they are not authentication. The database quota is shared across sessions. This design does not provide tenant isolation or multiple user accounts. See [deployment](deployment.md).

