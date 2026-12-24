from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field, model_validator


class Change(BaseModel):
    at: datetime
    field: str
    before: str
    after: str


class Issue(BaseModel):
    key: str
    title: str
    body: str
    url: str
    updated: datetime
    status: str
    priority: str = "Medium"
    owner: str = "Unassigned"
    links: list[str] = Field(default_factory=list)
    changes: list[Change] = Field(default_factory=list)
    history_complete: bool = True

    def evidence_text(self) -> str:
        history = "\n".join(
            f"{c.at.date()}: {c.field}: {c.before} → {c.after}"
            for c in sorted(self.changes, key=lambda item: item.at, reverse=True)
        )
        return (
            f"{self.key}: {self.title}\nStatus: {self.status}\nPriority: {self.priority}\n"
            f"Owner: {self.owner}\nUpdated: {self.updated.isoformat()}\n{history}\n{self.body}"
        )


class SearchResult(BaseModel):
    issues: list[Issue]
    truncated: bool = False


class Ask(BaseModel):
    question: str = Field(min_length=3, max_length=2000)
    session_id: str = Field(pattern=r"^[a-zA-Z0-9-]{8,80}$")
    since: date
    until: date

    @model_validator(mode="after")
    def dates_in_order(self):
        if self.since > self.until:
            raise ValueError("Start date must be on or before end date")
        return self


class Plan(BaseModel):
    rewritten_question: str = Field(max_length=2000)
    subquestions: list[str] = Field(min_length=1, max_length=4)
    search_terms: list[str] = Field(min_length=1, max_length=3)


class FollowUp(BaseModel):
    search_terms: list[str] = Field(default_factory=list, max_length=2)
    issue_keys: list[str] = Field(default_factory=list, max_length=4)
    gaps: list[str] = Field(default_factory=list, max_length=5)


class Citation(BaseModel):
    key: str
    quote: str = Field(min_length=4, max_length=800)


class Claim(BaseModel):
    kind: Literal["change", "risk", "context"]
    text: str = Field(min_length=1, max_length=1500)
    citations: list[Citation] = Field(min_length=1, max_length=4)


class Draft(BaseModel):
    claims: list[Claim] = Field(max_length=12)
    gaps: list[str] = Field(default_factory=list, max_length=10)


class MemoryInput(BaseModel):
    key: str = Field(min_length=1, max_length=60, pattern=r"^[a-zA-Z0-9 _-]+$")
    text: str = Field(min_length=3, max_length=500)
    kind: Literal["preference", "project_note"] = "preference"
    lifetime: Literal["session", "long_term"] = "long_term"
    session_id: str = Field(pattern=r"^[a-zA-Z0-9-]{8,80}$")
