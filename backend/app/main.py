"""HTTP API: sign in with a cookie, ask questions (streamed), read the audit log (admins)."""
from __future__ import annotations

import json
import os
import re
import secrets
import time
import uuid
from collections import defaultdict, deque

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from .chains import Chains, build_chains
from .config import Settings
from .db import open_database
from .graph import build_graph
from .ingest import ingest, load_documents, open_store
from .retriever import PermissionAwareRetriever
from .security import (AUDIT_ROLES, COOKIE_NAME, DEPARTMENTS, ROLE_DEPARTMENTS, TOKEN_TTL_SECONDS, Principal,
                       create_token, hash_password, read_token_claims, verify_password)
from .seed import seed_demo_users
from .service import stream_answer


class LoginBody(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=200)


class ChatBody(BaseModel):
    question: str = Field(min_length=3, max_length=500)


class DocumentBody(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    department: str = Field(min_length=1, max_length=32)
    content: str = Field(min_length=1, max_length=200_000)


class UserCreateBody(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    email: str = Field(min_length=3, max_length=254)
    role: str = Field(min_length=1, max_length=32)


class PasswordChangeBody(BaseModel):
    current_password: str = Field(min_length=1, max_length=200)
    new_password: str = Field(min_length=12, max_length=200)


def create_app(settings: Settings | None = None, *, chains: Chains | None = None, embeddings=None) -> FastAPI:
    settings = settings or Settings.from_env()
    if len(settings.jwt_secret) < 32:
        raise RuntimeError("JWT_SECRET must be set to a random string of at least 32 characters.")

    llm_mode = os.getenv("LLM_MODE", "openai").strip().lower()
    if llm_mode == "demo":
        from .demo import build_demo_chains
        from .embeddings import HashingEmbeddings

        chains = chains or build_demo_chains()
        embeddings = embeddings or HashingEmbeddings()

    db = open_database(settings)
    store, _ = ingest(
        settings,
        open_store(settings, embeddings),
        persisted_documents=db.list_all_documents(),
    )
    retriever = PermissionAwareRetriever(store, settings.retrieve_k)
    if chains is None:
        if not settings.openai_api_key:
            raise RuntimeError("OPENAI_API_KEY is not set.")
        from langchain_openai import ChatOpenAI

        chains = build_chains(ChatOpenAI(model=settings.openai_model, temperature=0, api_key=settings.openai_api_key))
    graph = build_graph(retriever, chains, max_rewrites=settings.max_rewrites,
                        max_regenerations=settings.max_regenerations)
    if settings.seed_demo_users and db.user_count() == 0:
        seed_demo_users(db, settings)

    app = FastAPI(title="Clearance", docs_url=None, redoc_url=None)
    app.state.db, app.state.graph, app.state.retriever, app.state.store = db, graph, retriever, store

    failures: dict[str, deque] = defaultdict(deque)  # failed sign-ins per email, last 15 minutes

    def current_user(request: Request) -> Principal:
        token = request.cookies.get(COOKIE_NAME)
        claims = read_token_claims(token, settings.jwt_secret) if token else None
        email = claims.get("sub") if claims else None
        row = db.get_user(email) if email else None
        if (
            not row
            or not claims
            or type(claims.get("ver", 0)) is not int
            or claims.get("ver", 0) != row["session_version"]
        ):
            raise HTTPException(status_code=401, detail="Please sign in.")
        return Principal(
            email=row["email"], name=row["name"], tenant=row["tenant"], role=row["role"],
            must_change_password=bool(row["must_change_password"]),
        )

    def active_user(request: Request) -> Principal:
        principal = current_user(request)
        if principal.must_change_password:
            raise HTTPException(status_code=403, detail="Change your temporary password before continuing.")
        return principal

    def public(p: Principal) -> dict:
        return {"email": p.email, "name": p.name, "tenant": p.tenant, "role": p.role,
                "departments": list(p.departments), "canAudit": p.role in AUDIT_ROLES,
                "mustChangePassword": p.must_change_password}

    @app.middleware("http")
    async def no_store(request: Request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"  # every response is private to one user
        return response

    @app.get("/api/health")
    def health():
        return {"ok": True}

    @app.get("/api/ready")
    def ready():
        try:
            db.user_count()
            retriever.store_count()
        except Exception as exc:
            raise HTTPException(status_code=503, detail="Service is not ready.") from exc
        return {"ok": True, "llmMode": llm_mode}

    def require_admin(principal: Principal) -> None:
        if principal.role not in AUDIT_ROLES:
            raise HTTPException(status_code=403, detail="Only company admins can manage this resource.")

    @app.get("/api/users")
    def list_users(principal: Principal = Depends(active_user)):
        require_admin(principal)
        users = []
        for row in db.list_users(principal.tenant):
            user = Principal(
                email=row["email"], name=row["name"], tenant=row["tenant"], role=row["role"],
                must_change_password=bool(row["must_change_password"]),
            )
            users.append(public(user))
        return {"users": users}

    @app.post("/api/users", status_code=201)
    def add_user(body: UserCreateBody, principal: Principal = Depends(active_user)):
        require_admin(principal)
        email = body.email.strip().lower()
        name = body.name.strip()
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
            raise HTTPException(status_code=422, detail="Enter a valid email address.")
        if not name or any(ord(char) < 32 for char in name):
            raise HTTPException(status_code=422, detail="Enter a valid name.")
        if body.role not in ROLE_DEPARTMENTS:
            raise HTTPException(status_code=422, detail="Select a valid company role.")

        temporary_password = secrets.token_urlsafe(18)
        if not db.create_user(
            email, name, principal.tenant, body.role, hash_password(temporary_password),
            must_change_password=True,
        ):
            raise HTTPException(status_code=409, detail="An account with that email already exists.")
        created = Principal(email, name, principal.tenant, body.role, must_change_password=True)
        return {"user": public(created), "temporaryPassword": temporary_password}

    @app.post("/api/auth/change-password")
    def change_password(
        body: PasswordChangeBody,
        response: Response,
        principal: Principal = Depends(current_user),
    ):
        row = db.get_user(principal.email)
        if not verify_password(body.current_password, row["password_hash"] if row else None):
            raise HTTPException(status_code=400, detail="Current password is incorrect.")
        db.set_password(principal.email, hash_password(body.new_password))
        updated = db.get_user(principal.email)
        response.set_cookie(
            COOKIE_NAME,
            create_token(principal.email, settings.jwt_secret, updated["session_version"]),
            httponly=True,
            samesite="lax",
            secure=settings.cookie_secure,
            max_age=TOKEN_TTL_SECONDS,
            path="/",
        )
        return {"ok": True}
        return {"ok": True}

    def uploaded_documents(principal: Principal) -> list[dict]:
        return [
            {"id": row["id"], "title": row["title"], "department": row["department"]}
            for row in db.list_documents(principal.tenant)
        ]

    @app.get("/api/documents")
    def list_documents(principal: Principal = Depends(active_user)):
        require_admin(principal)
        return {"documents": uploaded_documents(principal)}

    @app.post("/api/documents", status_code=201)
    def add_document(body: DocumentBody, principal: Principal = Depends(active_user)):
        require_admin(principal)
        title = body.title.strip()
        content = body.content.strip()
        if not title or any(char in title for char in "\r\n:"):
            raise HTTPException(status_code=422, detail="Enter a single-line title without colons.")
        if not content:
            raise HTTPException(status_code=422, detail="Document content cannot be empty.")
        if len(content.encode("utf-8")) > 200_000:
            raise HTTPException(status_code=413, detail="Documents must be 200 KB or smaller.")
        if body.department not in DEPARTMENTS or body.department not in principal.departments:
            raise HTTPException(status_code=422, detail="Select a valid department.")

        document_id = str(uuid.uuid4())
        directory = settings.db_path.parent / "uploads" / principal.tenant
        path = directory / f"{document_id}.md"
        source = f"{principal.tenant}/uploads/{document_id}.md"
        directory.mkdir(parents=True, exist_ok=True)
        path.write_text(
            f"---\ntitle: {title}\ndepartment: {body.department}\n---\n\n{content}\n",
            encoding="utf-8",
        )
        try:
            document_chunks = [
                chunk for chunk in load_documents(
                    settings.data_dir, settings.db_path.parent / "uploads"
                )
                if chunk.metadata["source"] == source
            ]
            if not document_chunks:
                raise ValueError("The uploaded document did not produce any indexable content.")
            ids = [f"{source}#{chunk.metadata['chunk']}" for chunk in document_chunks]
            app.state.store.add_documents(document_chunks, ids=ids)
            db.create_document(document_id, principal.tenant, title, body.department, content)
        except Exception:
            app.state.store.delete(where={"source": source})
            path.unlink(missing_ok=True)
            raise
        return {"id": document_id, "title": title, "department": body.department}

    @app.delete("/api/documents/{document_id}", status_code=204)
    def remove_document(document_id: uuid.UUID, principal: Principal = Depends(active_user)):
        require_admin(principal)
        document_id = str(document_id)
        path = settings.db_path.parent / "uploads" / principal.tenant / f"{document_id}.md"
        if not any(row["id"] == document_id for row in db.list_documents(principal.tenant)):
            raise HTTPException(status_code=404, detail="Document not found.")
        app.state.store.delete(where={"source": f"{principal.tenant}/uploads/{document_id}.md"})
        db.delete_document(document_id, principal.tenant)
        path.unlink(missing_ok=True)
        return Response(status_code=204)

    @app.post("/api/auth/login")
    def login(body: LoginBody, response: Response):
        email = body.email.strip().lower()
        window = failures[email]
        while window and window[0] < time.time() - 900:
            window.popleft()
        if len(window) >= 10:
            raise HTTPException(status_code=429, detail="Too many failed sign-ins. Try again in a few minutes.")
        row = db.get_user(email)
        if not verify_password(body.password, row["password_hash"] if row else None):
            window.append(time.time())
            raise HTTPException(status_code=401, detail="Incorrect email or password.")
        failures.pop(email, None)
        response.set_cookie(COOKIE_NAME, create_token(email, settings.jwt_secret, row["session_version"]),
                            httponly=True, samesite="lax",
                            secure=settings.cookie_secure, max_age=TOKEN_TTL_SECONDS, path="/")
        return {"user": public(Principal(
            row["email"], row["name"], row["tenant"], row["role"],
            must_change_password=bool(row["must_change_password"]),
        ))}

    @app.post("/api/auth/logout", status_code=204)
    def logout(response: Response):
        response.delete_cookie(COOKIE_NAME, path="/")

    @app.get("/api/auth/me")
    def me(principal: Principal = Depends(current_user)):
        return {"user": public(principal)}

    @app.post("/api/chat")
    def chat(body: ChatBody, principal: Principal = Depends(active_user)):
        if db.count_recent_questions(principal.email) >= settings.rate_limit_per_hour:
            return JSONResponse(status_code=429, content={"detail": "Hourly question limit reached. Try again later."})

        def events():
            for event in stream_answer(graph, principal, body.question.strip(), db):
                yield f"data: {json.dumps(event)}\n\n"

        return StreamingResponse(events(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})

    @app.get("/api/audit")
    def audit(limit: int = 50, principal: Principal = Depends(active_user)):
        if principal.role not in AUDIT_ROLES:
            raise HTTPException(status_code=403, detail="Only admins can read the audit log.")
        return {"entries": db.list_audit(principal.tenant, max(1, min(limit, 200)))}

    return app
