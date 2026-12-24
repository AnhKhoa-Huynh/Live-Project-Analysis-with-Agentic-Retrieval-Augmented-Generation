import json
import time

from threadline.agent import Agent
from threadline.models import MemoryInput
from threadline.sources import DemoSource


async def test_later_edit_does_not_hide_in_window_history(settings, store, tracer, ask):
    rows = json.loads(settings.fixture_path.read_text())
    rows[0]["updated"] = "2027-01-15T12:00:00Z"
    settings.fixture_path.write_text(json.dumps(rows))
    hits = await DemoSource(settings).search("", str(ask.since), str(ask.until))
    assert "ORBIT-101" in {i.key for i in hits.issues}
    run = await Agent(settings, store, tracer).run(ask)
    assert any(c["kind"] == "change" and "ORBIT-101" in c["text"] for c in run["claims"])


async def test_source_failure_is_recorded_without_private_exception(settings, store, tracer, ask):
    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def broken(config):
        raise RuntimeError("a-private-token")
        yield

    run = await Agent(settings, store, tracer, broken).run(ask)
    assert run["status"] == "error"
    assert "a-private-token" not in json.dumps(run)
    assert store.run(settings.scope, run["id"])["status"] == "error"


async def test_expired_turns_and_runs_are_removed(settings, store, tracer, ask):
    run = await Agent(settings, store, tracer).run(ask)
    with store.db() as db:
        db.execute("UPDATE runs SET created=?", (time.time() - 8 * 86400,))
        db.execute("UPDATE turns SET created=?", (time.time() - 8000,))
    assert store.run(settings.scope, run["id"]) is None
    assert store.context(settings.scope, ask.session_id) == []


async def test_clear_history_preserves_explicit_memory(settings, store, tracer, ask):
    store.remember(
        settings.scope, MemoryInput(key="style", text="Keep it short", session_id=ask.session_id)
    )
    await Agent(settings, store, tracer).run(ask)
    store.clear_runs(settings.scope)
    assert store.runs(settings.scope) == []
    assert store.context(settings.scope, ask.session_id) == []
    assert len(store.memories(settings.scope, ask.session_id)) == 1
