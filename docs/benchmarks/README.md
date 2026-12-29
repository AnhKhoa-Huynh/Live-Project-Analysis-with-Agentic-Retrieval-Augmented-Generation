# Public metadata ranking check

Run `python evals/public/evaluate.py` after installing the project. The frozen corpus is in `evals/public-snapshot.json`; labels are in `evals/public/questions.json`. No network or model key is required to reproduce the ranking.

Captured on 29 December 2026: the 30 newest issue/PR records returned by the recorded FastAPI API query, created 25–29 December. Only public titles, URLs, current status, update timestamps and referenced issue IDs are retained. Bodies and comments are excluded. Linked records may be outside the snapshot. Closed is not synonymous with fixed or merged.

The 14 answerable questions and two absent questions were authored after inspecting the titles, frozen before scoring, and not used to change the ranker. This is a separate evaluation set, not independent human annotation or a benchmark of general answer quality. Related paraphrases share sources and are not independent samples. Recency is particularly weak because many labelled topics predate the newest records.

Both rankers receive exactly the same 30 candidates. Recall divides by the number of labelled relevant records. MRR uses the first relevant result. Absent questions are excluded from those denominators. Both rankers return candidates for them: neither ranker implements answer abstention.

Observed Recall@3: recency 0/14 mean recall; BM25 0.892857. MRR@3: 0 and 0.809524. See raw JSON/CSV for every question, including misses. Timing is local ranking only, includes temporary FTS index creation and excludes network/inference. p50 is the median; p95 is nearest rank. One execution per question is insufficient for stable performance claims.

One-pass versus agentic follow-up, timeline-change questions, human claim support, model tokens and end-to-end latency remain unmeasured. The archived live extractive run remains separate. These results do not justify describing the system as generally accurate or prompt-injection resistant.
