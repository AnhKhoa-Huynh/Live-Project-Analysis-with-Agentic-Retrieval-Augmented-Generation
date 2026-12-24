# What is measured

Run the reproducible checks with:

```bash
pytest -q
python evals/evaluate.py --check --output docs/retrieval-results.json
```

## Retrieval comparison

`evals/questions.json` contains 24 authored questions, each with an expected source issue. The corpus has seven fictional project issues plus eight unrelated distractors. The labels come from the fixture contents. These are development/regression examples, not independently reviewed or held-out data.

Both rankers receive the same complete candidate pool. The baseline returns the three newest issues. The alternative uses FTS5 BM25 over titles and issue text, then fills unmatched slots by recency. This isolates **ranking**, not Jira search recall, agent planning, or answer quality.

Recall@3 measures whether the labelled source appears in the top three. MRR@3 gives more credit when it appears first. With one relevant label per question, recall@3 is also hit rate. The output records misses and local p50/p95 ranking latency. Timing varies by hardware and is not end-to-end request latency.

The initial result was 33.3% recall@3 for recency and 100% for BM25. The easy vocabulary overlap explains much of that result. The CI floor of 0.85 catches accidental regressions; it is not a product quality target or an accuracy guarantee.

## Behavioural tests

Tests exercise freshness after a source mutation, dependency retrieval outside the initial time window, memory persistence/replacement/expiry/isolation, citation rejection, failed-source abstention, malformed model responses, Jira pagination and retry behaviour, historical-window handling, and the actual stdio MCP transport.

The source-instruction tests verify structural boundaries: source text cannot add a tool or write memory. They use the deterministic path. They **do not** establish an LLM prompt-injection resistance rate. The scripted model test verifies the orchestration contract and rejected output, not model intelligence.

Live model calls and private Jira have not been benchmarked. Provider unit tests substitute HTTP responses. GitHub has a separate [live transport check](live-verification.md). Fictional data is restricted to automated tests and this regression evaluation; it is not an application mode for users.

## An honest next evaluation

Before using this for real project decisions, collect a separate set of questions from a Jira project you can share. Record relevant issues, dated changes, missing evidence, and acceptable abstentions before tuning prompts. Include paraphrases, renamed projects, stale issues, conflicting descriptions, long histories, and dependencies outside the project.

Compare one-pass retrieval with the follow-up agent. Measure retrieval recall, source/quote validity, human-rated claim support, unsupported-claim rate, abstention correctness, request p50/p95 latency, token usage, and model cost using the provider's prices at test time. Keep raw outputs and failed cases. Do not report token counts as dollars without a dated price table.

