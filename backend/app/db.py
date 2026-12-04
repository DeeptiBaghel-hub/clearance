"""Local SQLite storage; ``open_database`` selects Neon when DATABASE_URL is configured."""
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
    password_hash TEXT NOT NULL,
    must_change_password INTEGER NOT NULL DEFAULT 0,
    session_version INTEGER NOT NULL DEFAULT 0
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
CREATE TABLE IF NOT EXISTS documents (
    id TEXT PRIMARY KEY,
    tenant TEXT NOT NULL,
    title TEXT NOT NULL,
    department TEXT NOT NULL,
    content TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_documents_tenant ON documents (tenant);
"""


class Database:
    def __init__(self, path: Path | str):
        self.path = str(path)
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        with self._conn() as conn:
            conn.executescript(SCHEMA)
            columns = {row["name"] for row in conn.execute("PRAGMA table_info(users)")}
            if "must_change_password" not in columns:
                conn.execute(
                    "ALTER TABLE users ADD COLUMN must_change_password INTEGER NOT NULL DEFAULT 0"
                )
            if "session_version" not in columns:
                conn.execute("ALTER TABLE users ADD COLUMN session_version INTEGER NOT NULL DEFAULT 0")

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

    def create_user(
        self, email: str, name: str, tenant: str, role: str, password_hash: str,
        *, must_change_password: bool = False,
    ) -> bool:
        with self._conn() as c:
            cursor = c.execute(
                "INSERT OR IGNORE INTO users "
                "(email, name, tenant, role, password_hash, must_change_password) VALUES (?,?,?,?,?,?)",
                (email.lower(), name, tenant, role, password_hash, int(must_change_password)),
            )
        return cursor.rowcount == 1

    def list_users(self, tenant: str) -> list[dict[str, Any]]:
        with self._conn() as c:
            rows = c.execute(
                "SELECT email, name, tenant, role, must_change_password FROM users "
                "WHERE tenant = ? ORDER BY name COLLATE NOCASE",
                (tenant,),
            ).fetchall()
        return [dict(row) for row in rows]

    def create_document(
        self, document_id: str, tenant: str, title: str, department: str, content: str
    ) -> None:
        with self._conn() as c:
            c.execute(
                "INSERT INTO documents (id, tenant, title, department, content) VALUES (?,?,?,?,?)",
                (document_id, tenant, title, department, content),
            )

    def list_documents(self, tenant: str) -> list[dict[str, Any]]:
        with self._conn() as c:
            rows = c.execute(
                "SELECT id, tenant, title, department, content FROM documents "
                "WHERE tenant = ? ORDER BY title COLLATE NOCASE",
                (tenant,),
            ).fetchall()
        return [dict(row) for row in rows]

    def list_all_documents(self) -> list[dict[str, Any]]:
        with self._conn() as c:
            rows = c.execute(
                "SELECT id, tenant, title, department, content FROM documents ORDER BY tenant, title"
            ).fetchall()
        return [dict(row) for row in rows]

    def delete_document(self, document_id: str, tenant: str) -> bool:
        with self._conn() as c:
            cursor = c.execute(
                "DELETE FROM documents WHERE id = ? AND tenant = ?", (document_id, tenant)
            )
        return cursor.rowcount == 1

    def set_password(self, email: str, password_hash: str) -> None:
        with self._conn() as c:
            c.execute(
                "UPDATE users SET password_hash = ?, must_change_password = 0, "
                "session_version = session_version + 1 WHERE email = ?",
                (password_hash, email.lower()),
            )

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


def open_database(settings):
    if settings.database_url:
        from .neon import NeonDatabase

        return NeonDatabase(settings.database_url)
    return Database(settings.db_path)
