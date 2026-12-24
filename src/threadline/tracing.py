import time
from contextlib import contextmanager
from datetime import UTC, datetime
from uuid import uuid4

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor


def make_tracer(endpoint: str):
    provider = TracerProvider(resource=Resource.create({"service.name": "threadline"}))
    if endpoint:
        provider.add_span_processor(
            BatchSpanProcessor(
                OTLPSpanExporter(endpoint=endpoint.rstrip("/") + "/v1/traces", timeout=5)
            )
        )
    return provider, provider.get_tracer("threadline.agent")


class RunTrace:
    def __init__(self, tracer, question: str, mode: str, source: str):
        self.tracer = tracer
        self.started = time.perf_counter()
        self.data = dict(
            id=str(uuid4()),
            question=question,
            mode=mode,
            source=source,
            started_at=datetime.now(UTC).isoformat(),
            status="running",
            events=[],
            claims=[],
            gaps=[],
            evidence=[],
            memory_used=[],
            usage={},
        )

    @contextmanager
    def step(self, name: str, inputs: dict | None = None):
        start = time.perf_counter()
        event = dict(name=name, input=inputs or {}, output={}, status="ok")
        with self.tracer.start_as_current_span(name, record_exception=False) as span:
            try:
                yield event["output"]
            except Exception:
                event["status"] = "error"
                # Do not export exception messages: SDK errors may contain upstream data.
                span.set_status(trace.Status(trace.StatusCode.ERROR))
                raise
            finally:
                event["duration_ms"] = round((time.perf_counter() - start) * 1000, 1)
                span.set_attribute("threadline.run_id", self.data["id"])
                span.set_attribute("threadline.step_status", event["status"])
                self.data["events"].append(event)

    def finish(self, status: str):
        self.data["status"] = status
        self.data["duration_ms"] = round((time.perf_counter() - self.started) * 1000)
        return self.data
