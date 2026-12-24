import json

import httpx
import pytest

from threadline.llm import LanguageModel, ModelError
from threadline.models import Plan


def fake_http(monkeypatch, handler):
    original = httpx.AsyncClient
    monkeypatch.setattr(
        "threadline.llm.httpx.AsyncClient",
        lambda **kwargs: original(transport=httpx.MockTransport(handler), **kwargs),
    )


async def test_model_retries_malformed_json_once(settings, monkeypatch):
    calls = []

    def handler(request):
        calls.append(json.loads(request.content))
        text = (
            "not json"
            if len(calls) == 1
            else json.dumps(
                {
                    "rewritten_question": "Check billing",
                    "subquestions": ["What blocks billing?"],
                    "search_terms": ["billing"],
                }
            )
        )
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": text}}],
                "usage": {"prompt_tokens": 15, "completion_tokens": 10},
            },
        )

    fake_http(monkeypatch, handler)
    model = LanguageModel(settings)
    plan = await model.generate(Plan, "Plan a briefing", {"question": "Check billing"})
    assert plan.search_terms == ["billing"]
    assert model.usage == {"calls": 2, "input_tokens": 30, "output_tokens": 20}
    assert "invalid" in calls[1]["messages"][-1]["content"].lower()


async def test_model_abstains_after_second_invalid_output(settings, monkeypatch):
    fake_http(
        monkeypatch,
        lambda request: httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]}),
    )
    with pytest.raises(ModelError, match="invalid structured output"):
        await LanguageModel(settings).generate(Plan, "Plan", {})


async def test_model_http_error_does_not_expose_upstream_body(settings, monkeypatch):
    fake_http(monkeypatch, lambda request: httpx.Response(401, text="private-api-secret"))
    with pytest.raises(ModelError, match="HTTP 401") as exc:
        await LanguageModel(settings).generate(Plan, "Plan", {})
    assert "private-api-secret" not in str(exc.value)
