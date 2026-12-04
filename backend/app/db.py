"""SQLite storage for users and the audit log (standard library only)."""
from __future__ import annotations

import json
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    email TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    tenant TEXT NOT NULL,
    role TEXT NOT NULL,
    password_hash TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    tenant TEXT NOT NULL,
    email TEXT NOT NULL,
    role TEXT NOT NULL,
    question TEXT NOT NULL,
    allowed_departments TEXT NOT NULL,
    retrieved TEXT NOT NULL,      -- JSON: what the retriever returned, per attempt
    cited TEXT NOT NULL,          -- JSON: titles actually used in the answer
    outcome TEXT NOT NULL,        -- answered | no_answer | direct | error
    rewrites INTEGER NOT NULL DEFAULT 0,
    answer TEXT NOT NULL DEFAULT '',
    latency_ms INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_audit_tenant_ts ON audit_log (tenant, ts DESC);
CREATE INDEX IF NOT EXISTS idx_audit_email_ts ON audit_log (email, ts DESC);
"""


class Database:
    def __init__(self, path: Path | str):
        self.path = str(path)
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        with self._conn() as conn:
            conn.executescript(SCHEMA)

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    # ---- users ----
    def upsert_user(self, email: str, name: str, tenant: str, role: str, password_hash: str) -> None:
        with self._conn() as c:
            c.execute(
                "INSERT INTO users (email, name, tenant, role, password_hash) VALUES (?,?,?,?,?) "
                "ON CONFLICT(email) DO UPDATE SET name=excluded.name, tenant=excluded.tenant, "
                "role=excluded.role, password_hash=excluded.password_hash",
                (email.lower(), name, tenant, role, password_hash),
            )

    def get_user(self, email: str) -> dict[str, Any] | None:
        with self._conn() as c:
            row = c.execute("SELECT * FROM users WHERE email = ?", (email.lower(),)).fetchone()
        return dict(row) if row else None

    def user_count(self) -> int:
        with self._conn() as c:
            return c.execute("SELECT COUNT(*) FROM users").fetchone()[0]

    # ---- audit ----
    def log_audit(
        self, *, tenant: str, email: str, role: str, question: str, allowed_departments: list[str],
        retrieved: list[Any], cited: list[str], outcome: str, rewrites: int, answer: str, latency_ms: int,
    ) -> None:
        with self._conn() as c:
            c.execute(
                "INSERT INTO audit_log (ts, tenant, email, role, question, allowed_departments, retrieved, cited,"
                " outcome, rewrites, answer, latency_ms) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (time.time(), tenant, email, role, question, json.dumps(allowed_departments), json.dumps(retrieved),
                 json.dumps(cited), outcome, rewrites, answer, latency_ms),
            )

    def list_audit(self, tenant: str, limit: int = 50) -> list[dict[str, Any]]:
        """Audit rows for ONE tenant only: an admin of one company must never see another company's log."""
        with self._conn() as c:
            rows = c.execute(
                "SELECT * FROM audit_log WHERE tenant = ? ORDER BY ts DESC LIMIT ?", (tenant, limit)
            ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            for key in ("allowed_departments", "retrieved", "cited"):
                d[key] = json.loads(d[key])
            out.append(d)
        return out

    def count_recent_questions(self, email: str, window_seconds: int = 3600) -> int:
        with self._conn() as c:
            return c.execute(
                "SELECT COUNT(*) FROM audit_log WHERE email = ? AND ts >= ?", (email, time.time() - window_seconds)
            ).fetchone()[0]
