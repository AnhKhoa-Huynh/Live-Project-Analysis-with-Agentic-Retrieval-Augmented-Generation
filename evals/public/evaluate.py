"""Frozen public metadata ranking evaluation; no model inference or prompt tuning."""

import csv
import hashlib
import json
import math
import platform
import statistics
import time
from datetime import UTC, datetime
from pathlib import Path

from threadline.models import Issue
from threadline.retrieval import rank

ROOT = Path(__file__).resolve().parents[2]


def main():
    snapshot = ROOT / "evals/public-snapshot.json"
    question_file = Path(__file__).with_name("questions.json")
    issues = [Issue.model_validate(x) for x in json.loads(snapshot.read_text())["issues"]]
    questions = json.loads(question_file.read_text())
    rows = []
    for method in ("recency", "bm25"):
        for index, case in enumerate(questions):
            start = time.perf_counter()
            found = (
                sorted(issues, key=lambda x: x.updated, reverse=True)[:3]
                if method == "recency"
                else rank(case["question"], issues, 3)
            )
            elapsed = (time.perf_counter() - start) * 1000
            keys = [x.key for x in found]
            labels = case["relevant"]
            rows.append(
                {
                    "method": method,
                    "case": index + 1,
                    "question": case["question"],
                    "expected": labels,
                    "retrieved": keys,
                    "recall": len(set(labels) & set(keys)) / len(labels) if labels else None,
                    "mrr": next((1 / (i + 1) for i, k in enumerate(keys) if k in labels), 0)
                    if labels
                    else None,
                    "ranking_ms": elapsed,
                }
            )
    summary = {}
    for method in ("recency", "bm25"):
        measured = [r for r in rows if r["method"] == method and r["recall"] is not None]
        times = sorted(r["ranking_ms"] for r in rows if r["method"] == method)
        summary[method] = {
            "recall_at_3": statistics.mean(r["recall"] for r in measured),
            "mrr_at_3": statistics.mean(r["mrr"] for r in measured),
            "answerable_n": len(measured),
            "ranking_p50_ms": statistics.median(times),
            "ranking_p95_ms": times[math.ceil(0.95 * len(times)) - 1],
        }
    result = {
        "measured_at": datetime.now(UTC).isoformat(),
        "platform": platform.platform(),
        "python": platform.python_version(),
        "snapshot_sha256": hashlib.sha256(snapshot.read_bytes()).hexdigest(),
        "questions_sha256": hashlib.sha256(question_file.read_bytes()).hexdigest(),
        "scope": (
                 'Ranking only, title/status metadata, no LLM. Authored after inspecting '
                 'public titles; frozen before scoring, no tuning. Not an independent '
                 'benchmark.'
        ),
        "candidates": len(issues),
        "questions": len(questions),
        "k": 3,
        "unanswerable_n": 2,
        "abstention_note": (
                           'Both rankers return candidates for absent questions; neither '
                           'implements answer abstention. Do not score candidate returns as '
                           'factual claims.'
        ),
        "summary": summary,
        "rows": rows,
    }
    out = ROOT / "docs/benchmarks/public-ranking.json"
    out.write_text(json.dumps(result, indent=2) + "\n")
    with out.with_suffix(".csv").open("w") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
