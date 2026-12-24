import asyncio
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlparse

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from threadline.access import BodyLimitMiddleware, authenticate
from threadline.agent import Agent
from threadline.config import Settings
from threadline.demo import seed
from threadline.models import Ask, MemoryInput
from threadline.store import Store
from threadline.tracing import make_tracer


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    store = Store(settings.data_dir / "state.sqlite3", settings.database_url)
    if settings.source == "demo":
        seed(settings.fixture_path)
    provider, tracer = make_tracer(settings.otel_endpoint)
    agent = Agent(settings, store, tracer)
    lock = asyncio.Lock()

    @asynccontextmanager
    async def lifespan(app):
        yield
        provider.shutdown()

    app = FastAPI(title="Threadline", version="0.1.0", lifespan=lifespan)
    app.state.store, app.state.agent = store, agent
    app.add_middleware(BodyLimitMiddleware)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.allowed_hosts)

    @app.middleware("http")
    async def local_only(request: Request, call_next):
        denied = await authenticate(request, settings)
        if denied is not None:
            denied.headers["Cache-Control"] = "no-store"
            return denied
        origin = request.headers.get("origin")
        expected_origin = settings.public_origin.rstrip("/")
        invalid_origin = (
            origin != expected_origin
            if expected_origin
            else urlparse(origin or "").netloc != request.headers.get("host")
        )
        if origin and invalid_origin:
            return JSONResponse({"detail": "Cross-origin requests are disabled"}, status_code=403)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
            "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
        )
        response.headers["Cache-Control"] = "no-store"
        if settings.environment == "production":
            response.headers["Strict-Transport-Security"] = "max-age=31536000"
        return response

    @app.get("/api/config")
    def config():
        today = datetime.now(UTC).date()
        quarter = today.replace(month=((today.month - 1) // 3) * 3 + 1, day=1)
        return dict(
            source=settings.source,
            model_mode=settings.model_mode,
            project=settings.github_repo if settings.source == "github" else settings.project,
            since=str(quarter),
            until=str(today),
            model=settings.model if settings.model_mode == "llm" else "Extractive (no model)",
            live_data=settings.source != "demo",
            memory_limit=50,
        )

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.get("/ready")
    def ready():
        with store.db() as db:
            db.execute("SELECT 1 FROM memories LIMIT 1")
        return {"status": "ready", "source": settings.source, "mode": settings.model_mode}

    @app.post("/api/ask")
    async def ask(body: Ask):
        if lock.locked():
            raise HTTPException(429, "A briefing is already running. Wait for it to finish.")
        async with lock:
            if not store.reserve_request(settings.scope, settings.requests_per_hour):
                raise HTTPException(
                    429,
                    "Hourly briefing limit reached. Try again later.",
                    headers={"Retry-After": "3600"},
                )
            return await agent.run(body)

    @app.get("/api/memories")
    def memories(session_id: str):
        return store.memories(settings.scope, session_id)

    @app.post("/api/memories", status_code=201)
    def remember(body: MemoryInput):
        try:
            return store.remember(settings.scope, body)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from None

    @app.delete("/api/memories/{mid}", status_code=204)
    def forget(mid: str):
        if not store.forget(settings.scope, mid):
            raise HTTPException(404, "Memory not found")

    @app.get("/api/runs")
    def runs():
        return store.runs(settings.scope)

    @app.get("/api/runs/{rid}")
    def run(rid: str):
        result = store.run(settings.scope, rid)
        if not result:
            raise HTTPException(404, "Run not found or expired")
        return result

    @app.delete("/api/runs", status_code=204)
    def clear_runs():
        store.clear_runs(settings.scope)

    static = Path(__file__).parent / "static"
    app.mount("/static", StaticFiles(directory=static), name="static")

    @app.get("/")
    def index():
        return FileResponse(static / "index.html")

    return app
