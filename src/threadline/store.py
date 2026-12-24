import json
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from threadline.models import MemoryInput


class PostgresRow(dict):
    def __getitem__(self, key):
        return list(self.values())[key] if isinstance(key, int) else super().__getitem__(key)


def postgres_row(cursor):
    names = [column.name for column in cursor.description] if cursor.description else []
    return lambda values: PostgresRow(zip(names, values, strict=True))


class PostgresConnection:
    """Adapt this module's fixed SQL statements; values always remain bound parameters."""

    def __init__(self, connection):
        self.connection = connection

    def execute(self, sql, params=()):
        if sql == "BEGIN IMMEDIATE":
            sql = "LOCK TABLE request_budget IN SHARE ROW EXCLUSIVE MODE"
        return self.connection.execute(sql.replace("?", "%s"), params)

    def executescript(self, script):
        for sql in script.split(";"):
            if sql.strip() and not sql.strip().startswith("PRAGMA"):
                self.execute(
                    sql.replace("INTEGER PRIMARY KEY", "BIGSERIAL PRIMARY KEY").replace(
                        " REAL", " DOUBLE PRECISION"
                    )
                )


class Store:
    """Single-owner persistent state. Evidence lives in bounded run records, never in memory."""

    def __init__(self, path: Path, database_url: str = ""):
        self.database_url = database_url
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        with self.db() as db:
            db.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS memories (
                    id TEXT PRIMARY KEY, scope TEXT, key TEXT, text TEXT, kind TEXT,
                    lifetime TEXT, session_id TEXT, created REAL, expires REAL,
                    UNIQUE(scope, key, lifetime, session_id)
                );
                CREATE TABLE IF NOT EXISTS turns (
                    id INTEGER PRIMARY KEY, scope TEXT, session_id TEXT,
                    question TEXT, created REAL
                );
                CREATE TABLE IF NOT EXISTS runs (
                    id TEXT PRIMARY KEY, scope TEXT, session_id TEXT,
                    created REAL, payload TEXT
                );
                CREATE TABLE IF NOT EXISTS request_budget (scope TEXT, created REAL);
            """)
        if not database_url:
            self.path.chmod(0o600)
        self.prune()

    @contextmanager
    def db(self):
        if self.database_url:
            import psycopg

            with psycopg.connect(
                self.database_url, row_factory=postgres_row, connect_timeout=10
            ) as db:
                yield PostgresConnection(db)
        else:
            db = sqlite3.connect(self.path, timeout=10)
            db.row_factory = sqlite3.Row
            try:
                with db:
                    yield db
            finally:
                db.close()

    def prune(self):
        now = time.time()
        with self.db() as db:
            db.execute("DELETE FROM request_budget WHERE created <= ?", (now - 3600,))
            db.execute("DELETE FROM memories WHERE expires <= ?", (now,))
            db.execute("DELETE FROM turns WHERE created <= ?", (now - 7200,))
            db.execute("DELETE FROM runs WHERE created <= ?", (now - 7 * 86400,))
            db.execute(
                "DELETE FROM runs WHERE id NOT IN "
                "(SELECT id FROM runs ORDER BY created DESC LIMIT 100)"
            )
            db.execute(
                "DELETE FROM turns WHERE id NOT IN "
                "(SELECT id FROM turns ORDER BY created DESC LIMIT 400)"
            )

    def reserve_request(self, scope: str, limit: int) -> bool:
        """Persist cost control across restarts and serialize reservations in the database."""
        now = time.time()
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("DELETE FROM request_budget WHERE created <= ?", (now - 3600,))
            count = db.execute(
                "SELECT count(*) FROM request_budget WHERE scope=?", (scope,)
            ).fetchone()[0]
            if count >= limit:
                return False
            db.execute("INSERT INTO request_budget VALUES (?,?)", (scope, now))
        return True

    def remember(self, scope: str, item: MemoryInput) -> dict:
        self.prune()
        now = time.time()
        session = item.session_id if item.lifetime == "session" else ""
        expiry = now + (7200 if item.lifetime == "session" else 90 * 86400)
        with self.db() as db:
            count = db.execute("SELECT count(*) FROM memories WHERE scope=?", (scope,)).fetchone()[
                0
            ]
            existing = db.execute(
                "SELECT id FROM memories WHERE scope=? AND key=? AND lifetime=? AND session_id=?",
                (scope, item.key.lower(), item.lifetime, session),
            ).fetchone()
            if count >= 50 and not existing:
                raise ValueError("Memory is full (50 notes). Remove a note before adding another.")
            mid = existing[0] if existing else str(uuid4())
            db.execute(
                "INSERT INTO memories VALUES (?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(scope,key,lifetime,session_id) DO UPDATE SET "
                "text=excluded.text,kind=excluded.kind,created=excluded.created,"
                "expires=excluded.expires",
                (
                    mid,
                    scope,
                    item.key.lower(),
                    item.text.strip(),
                    item.kind,
                    item.lifetime,
                    session,
                    now,
                    expiry,
                ),
            )
        return {"id": mid, "expires": expiry}

    def memories(self, scope: str, session: str) -> list[dict]:
        self.prune()
        with self.db() as db:
            return [
                dict(r)
                for r in db.execute(
                    "SELECT * FROM memories WHERE scope=? AND (session_id='' OR session_id=?) "
                    "ORDER BY created DESC",
                    (scope, session),
                )
            ]

    def forget(self, scope: str, mid: str) -> bool:
        with self.db() as db:
            return (
                db.execute("DELETE FROM memories WHERE scope=? AND id=?", (scope, mid)).rowcount > 0
            )

    def context(self, scope: str, session: str) -> list[str]:
        self.prune()
        with self.db() as db:
            rows = db.execute(
                "SELECT question FROM turns WHERE scope=? AND session_id=? "
                "ORDER BY id DESC LIMIT 4",
                (scope, session),
            ).fetchall()
            return [r[0] for r in reversed(rows)]

    def save_run(self, scope: str, session: str, run: dict):
        with self.db() as db:
            db.execute(
                "INSERT INTO runs VALUES (?,?,?,?,?)",
                (run["id"], scope, session, time.time(), json.dumps(run)),
            )
            if run["status"] == "complete":
                db.execute(
                    "INSERT INTO turns(scope,session_id,question,created) VALUES (?,?,?,?)",
                    (scope, session, run["question"], time.time()),
                )
        self.prune()

    def runs(self, scope: str) -> list[dict]:
        self.prune()
        with self.db() as db:
            rows = db.execute(
                "SELECT payload FROM runs WHERE scope=? ORDER BY created DESC LIMIT 20", (scope,)
            ).fetchall()
        return [
            {k: r[k] for k in ("id", "question", "status", "started_at", "duration_ms")}
            for r in (json.loads(row[0]) for row in rows)
        ]

    def run(self, scope: str, rid: str) -> dict | None:
        self.prune()
        with self.db() as db:
            row = db.execute(
                "SELECT payload FROM runs WHERE scope=? AND id=?", (scope, rid)
            ).fetchone()
        return json.loads(row[0]) if row else None

    def clear_runs(self, scope: str):
        with self.db() as db:
            db.execute("DELETE FROM runs WHERE scope=?", (scope,))
            db.execute("DELETE FROM turns WHERE scope=?", (scope,))
