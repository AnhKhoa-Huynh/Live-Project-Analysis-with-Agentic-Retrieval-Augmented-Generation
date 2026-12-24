# Threadline

A small workspace for answering questions about a live GitHub repository or Jira project. Ask what changed, follow the citations back to the source, and inspect the tool calls that produced the answer.

The default source is [FastAPI's public repository](https://github.com/fastapi/fastapi). Issues, pull requests and timeline events are fetched on each run through a read-only MCP server. The application does not serve fictional project data.

## What it does

- Breaks a question into subquestions, searches the source, ranks candidates, and follows missing links before writing an answer.
- Separates dated changes from current issue state. A closed issue is not automatically a fixed bug.
- Checks that every citation names a retrieved issue and quotes text actually present in its snapshot.
- Saves explicitly chosen preferences and project notes. Session notes expire after two hours; longer-lived notes expire after 90 days.
- Shows the rewritten question, tool arguments, results, recalled note references, token counts and final answer in a request trace. It does not expose model chain of thought.

A practical use is preparing a weekly dependency review: ask what changed in the repository your team relies on, read the relevant reports, and decide which ones need investigation. It helps gather evidence; it cannot certify release safety or cover every issue in a large project.

## Run locally

Python 3.11–3.13:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.lock
pip install --no-deps -e .
cp .env.example .env
threadline serve
```

Open http://127.0.0.1:8000. The default **extractive mode** reads real GitHub data without a model key. It can quote dated events and issue state, but does not perform model planning or open-ended synthesis. The interface labels this mode.

To enable the full agent, create a free Gemini API key in [Google AI Studio](https://aistudio.google.com/apikey), keep billing disabled, and set these values in your local `.env`:

```dotenv
THREADLINE_MODEL_MODE=llm
THREADLINE_MODEL=gemini-2.5-flash-lite
THREADLINE_MODEL_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/
MODEL_API_KEY=your-key
```

Restart the app. Never commit `.env`. For the free public-data setup, keep questions and saved notes free of confidential information: the model provider receives those along with source excerpts. Free-tier availability and quotas depend on the provider/account; exhaustion is reported as an error, with no paid fallback.

Change `THREADLINE_GITHUB_REPO` to another public `owner/repo`. An optional read-only `GITHUB_TOKEN` raises GitHub's API allowance. Jira configuration is in [.env.example](.env.example); use an appropriate model/data policy before connecting private work sources.

## Deploy

[Deployment instructions](docs/deployment.md) cover a **Render free web service**, **Neon free PostgreSQL**, and Gemini's free tier. [render.yaml](render.yaml) declares only the free web service. It does not provision a paid database or disk.

Production requires a live source, a model key, PostgreSQL, an exact HTTPS origin and a strong owner password. The UI, API and saved runs are password protected. This is a single-owner workspace, not a multi-user SaaS app. Share the repository publicly; keep the workspace password private.

Free hosting sleeps when idle, and provider quotas can interrupt requests. PostgreSQL preserves notes and run history across app restarts. SQLite is used only for local development. Cloud deployment and a live model run still require connected accounts and secrets; configuration files alone are not evidence of a working deployment.

## Design

```text
Question → saved context → model plan → MCP search → BM25 ranking
         → issue/timeline reads → bounded follow-up → cited answer
                                                    ↓
                                      quote checks + saved run trace
```

Python, FastAPI, the official MCP SDK, PostgreSQL/SQLite, OpenTelemetry, and plain HTML/CSS/JavaScript. The UI uses the colours of my portfolio and keeps the working surface small.

Each run has a 16-tool-call budget, one follow-up round and a 210-second timeout. Searches and histories have pagination caps. The answer reports incomplete coverage. Evidence is fetched fresh; saved memory is user context, never factual source evidence.

[Architecture](docs/architecture.md) explains the boundaries, retention and trade-offs.

## Checks

```bash
ruff check src tests evals
ruff format --check src tests evals
pytest -q
python evals/evaluate.py --check --output evaluation.json
```

Tests cover the MCP subprocess, changed source records, dependency follow-up, invalid citations, malformed model responses, access control, quota persistence, GitHub/Jira boundaries and memory expiry. CI includes PostgreSQL restart and concurrent quota tests. Locally, that test needs a disposable `TEST_DATABASE_URL` and otherwise reports a skip.

Small fictional fixtures remain **only in automated tests and regression evaluations**. They make edge cases reproducible; they are not displayed as real project activity. The retrieval evaluation measures ranking on authored examples, not live answer accuracy. See [evaluation notes](docs/evaluation.md) and [live connection verification](docs/live-verification.md).

## Limits

BM25 can miss paraphrases. Quote matching catches invented quotations, not misleading interpretations of valid quotes. Bounded retrieval can miss important issues, and GitHub search may lag updates. A maintainer's comment is a report, not independently verified truth. There are no automatic source writes, background monitoring, attachment ingestion or account-level permissions for multiple users.

Built by Anh Khoa Huynh. Inspired by [Adil Shamim's article on AI engineering portfolio projects](https://adilshamim8.medium.com/the-ai-engineering-portfolio-projects-that-actually-get-you-shortlisted-50a4206871db).
