from datetime import UTC, datetime

import pytest

from threadline.config import Settings
from threadline.demo import seed
from threadline.models import Ask
from threadline.store import Store
from threadline.tracing import make_tracer


@pytest.fixture
def settings(tmp_path):
    config = Settings(
        _env_file=None,
        environment="test",
        source="demo",
        model_mode="demo",
        project="ORBIT",
        data_dir=tmp_path,
        demo_file=tmp_path / "demo.json",
    )
    seed(config.fixture_path, datetime(2026, 11, 15, tzinfo=UTC))
    return config


@pytest.fixture
def store(settings):
    return Store(settings.data_dir / "state.sqlite3")


@pytest.fixture
def tracer():
    provider, tracer = make_tracer("")
    yield tracer
    provider.shutdown()


@pytest.fixture
def ask():
    return Ask(
        question="Summarize project changes and major risks this quarter",
        session_id="session-one",
        since="2026-10-01",
        until="2026-12-31",
    )
