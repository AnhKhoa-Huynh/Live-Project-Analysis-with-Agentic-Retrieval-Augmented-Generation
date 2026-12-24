import time

import pytest

from threadline.models import MemoryInput
from threadline.store import Store


def note(**kwargs):
    return MemoryInput(
        **{"key": "style", "text": "Put blockers first", "session_id": "session-one", **kwargs}
    )


def test_durable_memory_survives_restart_and_new_session(store):
    store.remember("demo:ORBIT", note())
    reopened = Store(store.path)
    assert reopened.memories("demo:ORBIT", "session-two")[0]["text"] == "Put blockers first"


def test_session_and_project_isolation(store):
    store.remember("demo:ORBIT", note(lifetime="session"))
    assert len(store.memories("demo:ORBIT", "session-one")) == 1
    assert store.memories("demo:ORBIT", "session-two") == []
    assert store.memories("jira:ORBIT", "session-one") == []


def test_replacing_note_does_not_accumulate_conflicting_preferences(store):
    first = store.remember("scope", note())
    second = store.remember("scope", note(text="Keep the answer below five bullets"))
    assert first["id"] == second["id"]
    assert len(store.memories("scope", "session-one")) == 1
    assert "five bullets" in store.memories("scope", "session-one")[0]["text"]


def test_expired_memory_is_deleted(store):
    saved = store.remember("scope", note())
    with store.db() as db:
        db.execute("UPDATE memories SET expires=? WHERE id=?", (time.time() - 1, saved["id"]))
    assert store.memories("scope", "session-one") == []


def test_forget_and_scope_check(store):
    saved = store.remember("scope", note())
    assert not store.forget("other", saved["id"])
    assert store.forget("scope", saved["id"])
    assert store.memories("scope", "session-one") == []


def test_memory_cap_allows_replacement_but_no_growth(store):
    for i in range(50):
        store.remember("scope", note(key=f"note {i}"))
    with pytest.raises(ValueError, match="Memory is full"):
        store.remember("scope", note(key="one too many"))
    store.remember("scope", note(key="note 0", text="Replacement still works"))
    assert len(store.memories("scope", "session-one")) == 50
