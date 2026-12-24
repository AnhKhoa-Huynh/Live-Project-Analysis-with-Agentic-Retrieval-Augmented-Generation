"""Fictional, editable source data. Dates move with the current quarter."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path


def seed(path: Path, now: datetime | None = None) -> None:
    if path.exists():
        return
    now = now or datetime.now(UTC)
    start = now.replace(
        month=((now.month - 1) // 3) * 3 + 1, day=1, hour=9, minute=0, second=0, microsecond=0
    )

    def stamp(offset):
        return min(start + timedelta(days=offset), now).isoformat()

    specs = [
        (
            "ORBIT-101",
            "Move reporting jobs to the new queue",
            "Done",
            "Medium",
            "Maya",
            "The reporting queue is live. The old worker has been retired. "
            "Load tests met the 15-minute reporting target.",
            [],
            [(4, "status", "In Progress", "Done")],
        ),
        (
            "ORBIT-102",
            "Billing migration waits on the vendor export",
            "Blocked",
            "Highest",
            "Leo",
            "The vendor export is missing tax identifiers. Billing migration cannot start until "
            "the export is corrected. The vendor has not committed to a delivery date.",
            ["ORBIT-105"],
            [(8, "status", "In Progress", "Blocked"), (8, "duedate", "15 October", "Unscheduled")],
        ),
        (
            "ORBIT-103",
            "Narrow the first release to UK accounts",
            "Done",
            "High",
            "Amira",
            "The first release now covers UK accounts only. EU rollout moved to the next quarter "
            "because address validation still needs regional test coverage.",
            [],
            [(12, "scope", "UK and EU accounts", "UK accounts only")],
        ),
        (
            "ORBIT-104",
            "Rehearse rollback before launch",
            "In Progress",
            "High",
            "Unassigned",
            "The rollback runbook has been written, but nobody owns the rehearsal. "
            "The release checklist requires a successful rehearsal before launch.",
            [],
            [(15, "status", "To Do", "In Progress")],
        ),
        (
            "ORBIT-105",
            "Agree a vendor data contract",
            "In Progress",
            "High",
            "Leo",
            "The contract must include tax identifiers and a daily export delivery time. "
            "Legal review is still open. This issue blocks ORBIT-102.",
            ["ORBIT-102", "ORBIT-107"],
            [(6, "status", "To Do", "In Progress")],
        ),
        (
            "ORBIT-106",
            "Close the dashboard accessibility review",
            "Done",
            "Low",
            "Maya",
            "Keyboard navigation and table labels passed the internal accessibility review.",
            [],
            [(18, "status", "In Review", "Done")],
        ),
    ]
    issues = []
    for key, title, status, priority, owner, body, links, changes in specs:
        issues.append(
            dict(
                key=key,
                title=title,
                status=status,
                priority=priority,
                owner=owner,
                body=body,
                links=links,
                url=f"https://example.com/jira/{key}",
                updated=stamp(max(c[0] for c in changes)),
                changes=[dict(at=stamp(d), field=f, before=b, after=a) for d, f, b, a in changes],
            )
        )
    # An older dependency cannot be discovered by the current-quarter search alone.
    # Reading ORBIT-105 reveals its key, which triggers a follow-up tool call.
    issues.append(
        dict(
            key="ORBIT-107",
            title="Approve the vendor retention terms",
            status="In Review",
            priority="High",
            owner="Sam",
            body="The vendor retention terms still need legal sign-off. "
            "Approval is required before the data contract in ORBIT-105 can be signed.",
            links=["ORBIT-105"],
            url="https://example.com/jira/ORBIT-107",
            updated=(start - timedelta(days=5)).isoformat(),
            changes=[
                dict(
                    at=(start - timedelta(days=5)).isoformat(),
                    field="status",
                    before="To Do",
                    after="In Review",
                )
            ],
        )
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(issues, indent=2) + "\n")


def advance(path: Path) -> None:
    """Resolve one blocker in the local source; the next MCP read sees the edit."""
    rows = json.loads(path.read_text())
    for row in rows:
        if row["key"] == "ORBIT-102" and row["status"] != "Done":
            at = datetime.now(UTC).isoformat()
            row["changes"].append(dict(at=at, field="status", before=row["status"], after="Done"))
            row.update(
                status="Done",
                updated=at,
                body=(
                    "The corrected vendor export arrived and the billing migration completed. "
                    "Tax identifiers passed validation. The vendor dependency is resolved."
                ),
            )
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(rows, indent=2) + "\n")
    temp.replace(path)
