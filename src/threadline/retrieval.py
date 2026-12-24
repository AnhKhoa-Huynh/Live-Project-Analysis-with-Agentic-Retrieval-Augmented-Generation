import re
import sqlite3

from threadline.models import Issue


def rank(question: str, issues: list[Issue], limit: int = 8) -> list[Issue]:
    """BM25 over this request's fresh candidates; never silently answer from an old cache."""
    if not issues:
        return []
    tokens = re.findall(r"[\w]+", question.lower())[:40]
    with sqlite3.connect(":memory:") as db:
        db.execute("CREATE VIRTUAL TABLE evidence USING fts5(key UNINDEXED, title, body)")
        db.executemany(
            "INSERT INTO evidence VALUES (?,?,?)",
            [(i.key, i.title, i.evidence_text()) for i in issues],
        )
        ordered = []
        if tokens:
            query = " OR ".join('"' + t + '"' for t in tokens)
            ordered = [
                row[0]
                for row in db.execute(
                    "SELECT key FROM evidence WHERE evidence MATCH ? ORDER BY bm25(evidence,0,3,1)",
                    (query,),
                )
            ]
    # Fill unmatched slots by recency, so a broad question still gets project coverage.
    by_key = {i.key: i for i in issues}
    ordered.extend(
        i.key for i in sorted(issues, key=lambda i: i.updated, reverse=True) if i.key not in ordered
    )
    return [by_key[key] for key in ordered[:limit]]
