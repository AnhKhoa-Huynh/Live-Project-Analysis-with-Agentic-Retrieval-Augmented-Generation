import asyncio
import re
from datetime import UTC, datetime
from urllib.parse import urlparse

from threadline.config import Settings
from threadline.llm import LanguageModel, ModelError
from threadline.mcp_client import connect
from threadline.models import Ask, Citation, Claim, Draft, FollowUp, Issue, Plan, SearchResult
from threadline.retrieval import rank
from threadline.store import Store
from threadline.tracing import RunTrace


def normalize(text: str) -> str:
    return " ".join(text.split()).casefold()


def validate_claims(draft: Draft, evidence: dict[str, str]) -> tuple[list[Claim], int]:
    accepted = []
    for claim in draft.claims:
        if all(
            c.key in evidence and normalize(c.quote) in normalize(evidence[c.key])
            for c in claim.citations
        ):
            accepted.append(claim)
    return accepted, len(draft.claims) - len(accepted)


def extractive_draft(issues: list[Issue], ask: Ask, source: str = "jira") -> Draft:
    """Extractive baseline, intentionally not presented as model reasoning."""
    claims = []
    broad = any(w in ask.question.lower() for w in ("summari", "quarter", "project", "brief"))
    wants_risk = broad or any(w in ask.question.lower() for w in ("risk", "block", "owner"))
    wants_change = broad or "chang" in ask.question.lower()
    for issue in issues:
        if wants_change:
            for change in sorted(issue.changes, key=lambda c: c.at, reverse=True):
                if ask.since <= change.at.date() <= ask.until:
                    quote = f"{change.at.date()}: {change.field}: {change.before} → {change.after}"
                    claims.append(
                        Claim(
                            kind="change",
                            text=f"{issue.key}: {issue.title} — {quote}.",
                            citations=[Citation(key=issue.key, quote=quote)],
                        )
                    )
                    break
        if wants_risk and issue.status.lower() not in {"done", "closed", "resolved"}:
            if issue.status.lower() == "blocked" or (
                source != "github" and issue.owner == "Unassigned"
            ):
                quote = issue.body[:700]
                claims.append(
                    Claim(
                        kind="risk",
                        text=f"{issue.key} — {quote}",
                        citations=[Citation(key=issue.key, quote=quote)],
                    )
                )
        if not broad and not wants_change and not wants_risk:
            words = set(re.findall(r"[a-z]{4,}", ask.question.lower()))
            if words & set(re.findall(r"[a-z]{4,}", (issue.title + " " + issue.body).lower())):
                quote = f"Status: {issue.status}\nPriority: {issue.priority}\nOwner: {issue.owner}"
                claims.append(
                    Claim(
                        kind="context",
                        text=f"{issue.key}: {issue.title}. {quote}",
                        citations=[Citation(key=issue.key, quote=quote)],
                    )
                )
    return Draft(
        claims=claims[:12],
        gaps=[]
        if claims
        else [
            "No supported answer was found. Extractive mode quotes issue facts; enable LLM mode "
            "for open-ended questions."
        ],
    )


class Agent:
    def __init__(self, settings: Settings, store: Store, tracer, connector=connect, model=None):
        self.settings, self.store, self.tracer = settings, store, tracer
        self.connector, self.model = connector, model

    async def run(self, ask: Ask) -> dict:
        run = RunTrace(self.tracer, ask.question, self.settings.model_mode, self.settings.source)
        model = self.model or (
            LanguageModel(self.settings) if self.settings.model_mode == "llm" else None
        )
        run.data["window"] = {"since": str(ask.since), "until": str(ask.until)}
        with self.tracer.start_as_current_span("briefing", record_exception=False) as root:
            run.data["otel_trace_id"] = f"{root.get_span_context().trace_id:032x}"
            root.set_attribute("threadline.run_id", run.data["id"])
            try:
                async with asyncio.timeout(210):
                    await self._run(ask, run, model)
                run.finish("complete")
            except TimeoutError:
                run.data["gaps"].append(
                    "The 210-second request budget was reached. Try a narrower window."
                )
                run.finish("error")
            except ModelError as exc:
                run.data["gaps"].append(str(exc))
                run.finish("error")
            except Exception:
                # Transport exceptions can include credentials and request bodies.
                run.data["gaps"].append(
                    "The source connection failed. Check the configured MCP/source access."
                )
                run.finish("error")
            if model:
                run.data["usage"] = model.usage
            root.set_attribute("threadline.status", run.data["status"])
        self.store.save_run(self.settings.scope, ask.session_id, run.data)
        return run.data

    async def _run(self, ask: Ask, run: RunTrace, model):
        with run.step("memory.recall") as out:
            notes = self.store.memories(self.settings.scope, ask.session_id)
            tokens = set(re.findall(r"\w+", ask.question.lower()))
            notes.sort(
                key=lambda n: (
                    n["kind"] == "preference",
                    len(tokens & set(re.findall(r"\w+", n["text"].lower()))),
                ),
                reverse=True,
            )
            notes = notes[:8]
            history = self.store.context(self.settings.scope, ask.session_id)
            # Traces retain memory IDs/keys, not copies of note text after deletion.
            used = [{k: n[k] for k in ("id", "key", "kind", "lifetime", "expires")} for n in notes]
            out.update(notes=used, recent_questions=len(history))
            run.data["memory_used"] = used
        context = {
            "question": ask.question,
            "previous_questions": history,
            "notes": [{"kind": n["kind"], "text": n["text"]} for n in notes],
            "project": self.settings.github_repo
            if self.settings.source == "github"
            else self.settings.project,
            "source": self.settings.source,
            "window": run.data["window"],
            "today": str(datetime.now(UTC).date()),
        }
        with run.step("plan", {"question": ask.question, "window": run.data["window"]}) as out:
            if model:
                plan = await model.generate(
                    Plan,
                    "Rewrite references using session context. Split into up to four factual "
                    "subquestions. Suggest at most three short source search terms; an empty "
                    "string means a project-wide search. Dates are fixed by the provided window.",
                    context,
                )
            else:
                plan = Plan(
                    rewritten_question=ask.question,
                    subquestions=[
                        "Which issues changed in the selected window?",
                        "Which current issues need attention?",
                        "What do linked dependencies say?",
                    ],
                    search_terms=[""],
                )
            out.update(plan.model_dump())
            run.data["plan"] = plan.model_dump()
        candidates: dict[str, Issue] = {}
        fetched: dict[str, Issue] = {}
        gaps = []
        calls = 0

        async with self.connector(self.settings) as tools:

            async def search(term):
                nonlocal calls
                if calls >= 16:
                    gaps.append("The 16-call tool budget was reached.")
                    return
                calls += 1
                args = {"query": term[:200], "since": str(ask.since), "until": str(ask.until)}
                try:
                    with run.step("mcp.search_issues", args) as out:
                        result = SearchResult.model_validate(
                            await tools.call("search_issues", args)
                        )
                        candidates.update({i.key: i for i in result.issues})
                        out.update(keys=[i.key for i in result.issues], truncated=result.truncated)
                        if result.truncated:
                            gaps.append(
                                "Search hit its page limit; this briefing is not exhaustive."
                            )
                except Exception:
                    gaps.append("One source search failed; coverage may be incomplete.")

            async def fetch(key):
                nonlocal calls
                if key in fetched:
                    return
                if not re.fullmatch(re.escape(self.settings.project) + r"-\d+", key):
                    gaps.append(
                        "A proposed issue was outside the configured project and was skipped."
                    )
                    return
                if calls >= 16:
                    gaps.append("The 16-call tool budget was reached.")
                    return
                calls += 1
                try:
                    with run.step("mcp.get_issue", {"key": key}) as out:
                        issue = Issue.model_validate(await tools.call("get_issue", {"key": key}))
                        if issue.key != key or urlparse(issue.url).scheme not in {"http", "https"}:
                            raise ValueError("Source returned an invalid identity or URL")
                        fetched[key] = issue
                        out.update(
                            key=key,
                            updated=issue.updated.isoformat(),
                            preview=issue.evidence_text()[:800],
                            links=issue.links,
                            history_complete=issue.history_complete,
                        )
                        if not issue.history_complete:
                            gaps.append(
                                f"{key}: change history was capped; some changes may be missing."
                            )
                except Exception:
                    gaps.append(f"{key}: details could not be read; excluded from the answer.")

            # A coverage query prevents narrow model terms from missing the entire project.
            terms = list(dict.fromkeys(["", *plan.search_terms]))[:3]
            for term in terms:
                await search(term)
            with run.step("retrieval.rank", {"candidate_count": len(candidates)}) as out:
                selected = rank(plan.rewritten_question, list(candidates.values()), limit=8)
                out.update(
                    method="SQLite FTS5 BM25 + recency fallback", keys=[i.key for i in selected]
                )
                if len(candidates) > len(selected):
                    gaps.append(
                        f"Read {len(selected)} of {len(candidates)} matching issues in detail; "
                        "this is a sample, not a full project audit."
                    )
            for issue in selected:
                await fetch(issue.key)
            with run.step("follow_up") as out:
                if model and fetched:
                    follow = await model.generate(
                        FollowUp,
                        "Inspect the evidence coverage. Request missing linked issues or at most "
                        "two further keyword searches. Return remaining gaps. "
                        "Do not give reasoning.",
                        {
                            **context,
                            "subquestions": plan.subquestions,
                            "evidence": [
                                dict(key=i.key, text=i.evidence_text()[:12000], links=i.links)
                                for i in fetched.values()
                            ],
                        },
                    )
                else:
                    linked = list(
                        dict.fromkeys(
                            k for i in fetched.values() for k in i.links if k not in fetched
                        )
                    )
                    follow = FollowUp(issue_keys=linked[:4])
                out.update(follow.model_dump())
            for term in follow.search_terms:
                await search(term)
            extra = rank(
                plan.rewritten_question,
                [i for k, i in candidates.items() if k not in fetched],
                limit=4,
            )
            for key in list(dict.fromkeys([*follow.issue_keys, *(i.key for i in extra)]))[:4]:
                await fetch(key)
            gaps.extend(follow.gaps)

        # Keep only in-window changes; current issue state is explicitly current, not historical.
        evidence_issues = [
            i.model_copy(
                update={"changes": [c for c in i.changes if ask.since <= c.at.date() <= ask.until]}
            )
            for i in fetched.values()
        ]
        evidence = {i.key: i.evidence_text()[:12000] for i in evidence_issues}
        run.data["evidence"] = [
            dict(
                key=i.key,
                title=i.title,
                url=i.url,
                updated=i.updated.isoformat(),
                text=evidence[i.key],
            )
            for i in evidence_issues
        ]
        with run.step("synthesize", {"evidence_keys": list(evidence)}) as out:
            if model and evidence:
                draft = await model.generate(
                    Draft,
                    "Answer with short claims grouped as change, risk, or context. "
                    "Every claim needs an exact supporting quote and issue key. "
                    "A closed GitHub issue does not prove a fix, and an unassigned open-source "
                    "issue is not automatically a risk. Distinguish reports from verified facts. "
                    "Changes must have dated history within "
                    "the window. Risks describe current state. Omit unsupported claims. Explain "
                    "missing evidence in gaps. No uncited introduction or conclusion.",
                    {**context, "evidence": evidence, "known_gaps": gaps},
                )
            else:
                draft = extractive_draft(evidence_issues, ask, self.settings.source)
            out.update(proposed_claims=len(draft.claims), mode=self.settings.model_mode)
        with run.step("citations.validate") as out:
            claims, rejected = validate_claims(draft, evidence)
            out.update(
                accepted=len(claims),
                rejected=rejected,
                check="Issue exists and quote is present in the retrieved snapshot",
            )
            if rejected:
                gaps.append(f"Removed {rejected} claim(s) with invalid citations.")
            run.data["claims"] = [c.model_dump() for c in claims]
        if not evidence:
            gaps.append("No readable evidence was found in this project and date window.")
        run.data["gaps"] = list(dict.fromkeys([*gaps, *draft.gaps]))
        run.data["tool_calls"] = calls
