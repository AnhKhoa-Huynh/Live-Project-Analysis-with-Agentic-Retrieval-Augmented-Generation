"""Small, deterministic retrieval comparison. This does not score LLM answer quality."""

import argparse
import json
import statistics
import tempfile
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

from threadline.demo import seed
from threadline.models import Issue
from threadline.retrieval import rank

ROOT = Path(__file__).resolve().parent


def corpus() -> list[Issue]:
    with tempfile.TemporaryDirectory() as temp:
        path = Path(temp) / "demo.json"
        seed(path, datetime(2026, 11, 15, tzinfo=UTC))
        issues = [Issue.model_validate(row) for row in json.loads(path.read_text())]
    # Fixed unrelated candidates make the recency baseline less forgiving.
    # These are distractors, not hidden production or customer data.
    distractors = [
        ("Rotate staging logs", "Staging log rotation now keeps seven days of files."),
        (
            "Refresh onboarding screenshots",
            "The developer setup guide has new terminal screenshots.",
        ),
        ("Replace office Wi-Fi router", "The meeting room access point has been replaced."),
        ("Archive the design workshop", "Workshop recordings are in the design team folder."),
        ("Fix calendar timezone labels", "Calendar invites display the attendee timezone."),
        (
            "Remove an unused test container",
            "The obsolete local container image is no longer built.",
        ),
        ("Update the team directory", "The directory reflects the new support rotation."),
        ("Resize development volumes", "Local development volumes have extra disk capacity."),
    ]
    for n, (title, body) in enumerate(distractors):
        issues.append(
            Issue(
                key=f"ORBIT-{200 + n}",
                title=title,
                body=body,
                status="Done",
                url=f"https://example.com/jira/ORBIT-{200 + n}",
                updated=datetime(2026, 10, 10, tzinfo=UTC) + timedelta(days=n),
            )
        )
    return issues


def evaluate() -> dict:
    issues = corpus()
    questions = json.loads((ROOT / "questions.json").read_text())
    methods = {
        "recency_only": lambda q: sorted(issues, key=lambda i: i.updated, reverse=True)[:3],
        "bm25_with_recency_fallback": lambda q: rank(q, issues, limit=3),
    }
    result = {
        "dataset": "24 authored questions / 15 fictional issues",
        "k": 3,
        "scope": "Candidate ranking only; not end-to-end LLM accuracy",
        "methods": {},
    }
    for name, retrieve in methods.items():
        scores, reciprocals, latencies, failures = [], [], [], []
        for case in questions:
            start = time.perf_counter()
            found = [i.key for i in retrieve(case["question"])]
            latencies.append((time.perf_counter() - start) * 1000)
            relevant = set(case["relevant"])
            scores.append(len(relevant & set(found)) / len(relevant))
            reciprocals.append(
                next((1 / (i + 1) for i, key in enumerate(found) if key in relevant), 0)
            )
            if not relevant & set(found):
                failures.append(
                    {"question": case["question"], "retrieved": found, "expected": case["relevant"]}
                )
        result["methods"][name] = {
            "recall_at_3": round(statistics.mean(scores), 4),
            "mrr_at_3": round(statistics.mean(reciprocals), 4),
            "latency_p50_ms": round(statistics.median(latencies), 3),
            "latency_p95_ms": round(sorted(latencies)[int(len(latencies) * 0.95)], 3),
            "misses": failures,
        }
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    result = evaluate()
    rendered = json.dumps(result, indent=2) + "\n"
    print(rendered)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered)
    if args.check and result["methods"]["bm25_with_recency_fallback"]["recall_at_3"] < 0.85:
        raise SystemExit("Retrieval recall@3 fell below the 0.85 regression floor")
