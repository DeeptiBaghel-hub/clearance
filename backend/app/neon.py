"""Neon/PostgreSQL persistence for users, audit records, documents, and vectors."""
from __future__ import annotations

import json
import math
import time
from typing import Any

import psycopg
from psycopg.rows import dict_row
from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings


class NeonDatabase:
    def __init__(self, database_url: str):
        self.database_url = database_url
        with self._connect() as conn:
            statements = (
                """CREATE TABLE IF NOT EXISTS users (
                    email TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    tenant TEXT NOT NULL,
                    role TEXT NOT NULL,
                    password_hash TEXT NOT NULL,
                    must_change_password BOOLEAN NOT NULL DEFAULT FALSE,
                    session_version INTEGER NOT NULL DEFAULT 0
                )""",
                "ALTER TABLE users ADD COLUMN IF NOT EXISTS "
                "must_change_password BOOLEAN NOT NULL DEFAULT FALSE",
                "ALTER TABLE users ADD COLUMN IF NOT EXISTS "
                "session_version INTEGER NOT NULL DEFAULT 0",
                """CREATE TABLE IF NOT EXISTS audit_log (
                    id BIGSERIAL PRIMARY KEY,
                    ts DOUBLE PRECISION NOT NULL,
                    tenant TEXT NOT NULL,
                    email TEXT NOT NULL,
                    role TEXT NOT NULL,
                    question TEXT NOT NULL,
                    allowed_departments JSONB NOT NULL,
                    retrieved JSONB NOT NULL,
                    cited JSONB NOT NULL,
                    outcome TEXT NOT NULL,
                    rewrites INTEGER NOT NULL DEFAULT 0,
                    answer TEXT NOT NULL DEFAULT '',
                    latency_ms INTEGER NOT NULL DEFAULT 0
                )""",
                "CREATE INDEX IF NOT EXISTS idx_audit_tenant_ts ON audit_log (tenant, ts DESC)",
                "CREATE INDEX IF NOT EXISTS idx_audit_email_ts ON audit_log (email, ts DESC)",
                """CREATE TABLE IF NOT EXISTS documents (
                    id TEXT PRIMARY KEY,
                    tenant TEXT NOT NULL,
                    title TEXT NOT NULL,
                    department TEXT NOT NULL,
                    content TEXT NOT NULL
                )""",
                "CREATE INDEX IF NOT EXISTS idx_documents_tenant ON documents (tenant)",
            )
            for statement in statements:
                conn.execute(statement)

    def _connect(self):
        return psycopg.connect(self.database_url, row_factory=dict_row)

    def upsert_user(self, email: str, name: str, tenant: str, role: str, password_hash: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO users (email, name, tenant, role, password_hash) VALUES (%s,%s,%s,%s,%s) "
                "ON CONFLICT(email) DO UPDATE SET name=EXCLUDED.name, tenant=EXCLUDED.tenant, "
                "role=EXCLUDED.role, password_hash=EXCLUDED.password_hash",
                (email.lower(), name, tenant, role, password_hash),
            )

    def get_user(self, email: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM users WHERE email = %s", (email.lower(),)).fetchone()
        return dict(row) if row else None

    def create_user(
        self, email: str, name: str, tenant: str, role: str, password_hash: str,
        *, must_change_password: bool = False,
    ) -> bool:
        with self._connect() as conn:
            cursor = conn.execute(
                "INSERT INTO users "
                "(email, name, tenant, role, password_hash, must_change_password) "
                "VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT(email) DO NOTHING",
                (email.lower(), name, tenant, role, password_hash, must_change_password),
            )
        return cursor.rowcount == 1

    def list_users(self, tenant: str) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT email, name, tenant, role, must_change_password FROM users "
                "WHERE tenant = %s ORDER BY name",
                (tenant,),
            ).fetchall()
        return [dict(row) for row in rows]

    def set_password(self, email: str, password_hash: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE users SET password_hash = %s, must_change_password = FALSE, "
                "session_version = session_version + 1 WHERE email = %s",
                (password_hash, email.lower()),
            )

    def user_count(self) -> int:
        with self._connect() as conn:
            return conn.execute("SELECT COUNT(*) AS count FROM users").fetchone()["count"]

    def log_audit(
        self, *, tenant: str, email: str, role: str, question: str, allowed_departments: list[str],
        retrieved: list[Any], cited: list[str], outcome: str, rewrites: int, answer: str, latency_ms: int,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO audit_log "
                "(ts, tenant, email, role, question, allowed_departments, retrieved, cited, "
                "outcome, rewrites, answer, latency_ms) "
                "VALUES (%s,%s,%s,%s,%s,%s::jsonb,%s::jsonb,%s::jsonb,%s,%s,%s,%s)",
                (time.time(), tenant, email, role, question, json.dumps(allowed_departments),
                 json.dumps(retrieved), json.dumps(cited), outcome, rewrites, answer, latency_ms),
            )

    def list_audit(self, tenant: str, limit: int = 50) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM audit_log WHERE tenant = %s ORDER BY ts DESC LIMIT %s",
                (tenant, limit),
            ).fetchall()
        return [dict(row) for row in rows]

    def count_recent_questions(self, email: str, window_seconds: int = 3600) -> int:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS count FROM audit_log WHERE email = %s AND ts >= "
                "EXTRACT(EPOCH FROM NOW()) - %s",
                (email, window_seconds),
            ).fetchone()
        return row["count"]

    def create_document(
        self, document_id: str, tenant: str, title: str, department: str, content: str
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO documents (id, tenant, title, department, content) VALUES (%s,%s,%s,%s,%s)",
                (document_id, tenant, title, department, content),
            )

    def list_documents(self, tenant: str) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, tenant, title, department, content FROM documents "
                "WHERE tenant = %s ORDER BY title",
                (tenant,),
            ).fetchall()
        return [dict(row) for row in rows]

    def list_all_documents(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, tenant, title, department, content FROM documents ORDER BY tenant, title"
            ).fetchall()
        return [dict(row) for row in rows]

    def delete_document(self, document_id: str, tenant: str) -> bool:
        with self._connect() as conn:
            cursor = conn.execute(
                "DELETE FROM documents WHERE id = %s AND tenant = %s", (document_id, tenant)
            )
        return cursor.rowcount == 1


class NeonVectorStore:
    """Small pgvector store that applies tenant and department ACLs in its SQL query."""

    def __init__(
        self, database_url: str, collection_name: str, embedding_function: Embeddings, dimensions: int
    ):
        if not 1 <= dimensions <= 2000:
            raise ValueError("VECTOR_DIMENSIONS must be between 1 and 2000 for pgvector HNSW.")
        self.database_url = database_url
        self.collection_name = collection_name
        self.embeddings = embedding_function
        self.dimensions = dimensions
        self.table = f"document_chunks_{dimensions}"
        self.vector_index = f"{self.table}_embedding_hnsw_idx"
        self.acl_index = f"{self.table}_acl_idx"
        with psycopg.connect(database_url) as conn:
            conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
            conn.execute(f"""
                CREATE TABLE IF NOT EXISTS {self.table} (
                    collection TEXT NOT NULL,
                    id TEXT NOT NULL,
                    content TEXT NOT NULL,
                    metadata JSONB NOT NULL,
                    embedding vector({dimensions}) NOT NULL,
                    PRIMARY KEY (collection, id)
                )
            """)
            conn.execute(
                f"CREATE INDEX IF NOT EXISTS {self.vector_index} "
                f"ON {self.table} USING hnsw (embedding vector_cosine_ops)"
            )
            conn.execute(
                f"CREATE INDEX IF NOT EXISTS {self.acl_index} "
                f"ON {self.table} (collection, (metadata->>'tenant'), (metadata->>'department'))"
            )

    def _connect(self):
        return psycopg.connect(self.database_url, row_factory=dict_row)

    @staticmethod
    def _vector_literal(vector: list[float], dimensions: int) -> str:
        if len(vector) != dimensions or any(not math.isfinite(value) for value in vector):
            raise ValueError(f"Embedding must contain exactly {dimensions} finite values.")
        return "[" + ",".join(repr(float(value)) for value in vector) + "]"

    @staticmethod
    def _acl_filter(where: dict | None) -> tuple[str, list[Any]]:
        """Translate only the retriever's tenant + department filter; reject unknown shapes."""
        try:
            terms = where["$and"]
            values = {}
            for term in terms:
                if set(term) == {"tenant"} and isinstance(term["tenant"], str):
                    values["tenant"] = term["tenant"]
                elif set(term) == {"department"} and set(term["department"]) == {"$in"}:
                    departments = term["department"]["$in"]
                    if not isinstance(departments, list) or not all(isinstance(d, str) for d in departments):
                        raise ValueError
                    values["departments"] = departments
                else:
                    raise ValueError
            if set(values) != {"tenant", "departments"} or not values["tenant"] or not values["departments"]:
                return "FALSE", []
            return "metadata->>'tenant' = %s AND metadata->>'department' = ANY(%s)", [
                values["tenant"], values["departments"]
            ]
        except (KeyError, TypeError, ValueError):
            return "FALSE", []

    def similarity_search(self, query: str, k: int = 5, filter: dict | None = None) -> list[Document]:
        acl_sql, acl_params = self._acl_filter(filter)
        if acl_sql == "FALSE" or k <= 0:
            return []
        vector = self._vector_literal(self.embeddings.embed_query(query), self.dimensions)
        sql = (
            f"SELECT content, metadata FROM {self.table} "
            f"WHERE collection = %s AND {acl_sql} "
            "ORDER BY embedding <=> %s::vector LIMIT %s"
        )
        with self._connect() as conn:
            rows = conn.execute(
                sql, [self.collection_name, *acl_params, vector, k]
            ).fetchall()
        return [Document(page_content=row["content"], metadata=row["metadata"]) for row in rows]

    def add_documents(self, documents: list[Document], ids: list[str]) -> None:
        if len(documents) != len(ids):
            raise ValueError("Each document must have exactly one ID.")
        vectors = self.embeddings.embed_documents([doc.page_content for doc in documents])
        rows = []
        for doc, doc_id, vector in zip(documents, ids, vectors, strict=True):
            rows.append((
                self.collection_name, doc_id, doc.page_content, json.dumps(doc.metadata),
                self._vector_literal(vector, self.dimensions),
            ))
        if not rows:
            return
        with self._connect() as conn:
            conn.executemany(
                f"INSERT INTO {self.table} (collection, id, content, metadata, embedding) "
                "VALUES (%s,%s,%s,%s::jsonb,%s::vector) "
                "ON CONFLICT (collection, id) DO UPDATE SET content=EXCLUDED.content, "
                "metadata=EXCLUDED.metadata, embedding=EXCLUDED.embedding",
                rows,
            )

    def get(self, ids: list[str] | None = None, limit: int | None = None) -> dict[str, list[str]]:
        if ids is not None:
            if not ids:
                return {"ids": []}
            sql = f"SELECT id FROM {self.table} WHERE collection = %s AND id = ANY(%s)"
            params: list[Any] = [self.collection_name, ids]
        else:
            sql = f"SELECT id FROM {self.table} WHERE collection = %s"
            params = [self.collection_name]
        if limit is not None:
            sql += " LIMIT %s"
            params.append(limit)
        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        return {"ids": [row["id"] for row in rows]}

    def count(self) -> int:
        with self._connect() as conn:
            row = conn.execute(
                f"SELECT COUNT(*) AS count FROM {self.table} WHERE collection = %s",
                (self.collection_name,),
            ).fetchone()
        return row["count"]

    def delete(self, where: dict | None = None) -> None:
        if where is None:
            with self._connect() as conn:
                conn.execute(
                    f"DELETE FROM {self.table} WHERE collection = %s", (self.collection_name,)
                )
            return
        source = where.get("source") if isinstance(where, dict) else None
        if not isinstance(source, str):
            raise ValueError("Vector deletion requires an exact source value.")
        with self._connect() as conn:
            conn.execute(
                f"DELETE FROM {self.table} WHERE collection = %s AND metadata->>'source' = %s",
                (self.collection_name, source),
            )

    def delete_collection(self) -> None:
        self.delete()
