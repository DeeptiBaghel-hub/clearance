"""HTTP API: sign in with a cookie, ask questions (streamed), read the audit log (admins)."""
from __future__ import annotations

import json
import os
import time
from collections import defaultdict, deque

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from .chains import Chains, build_chains
from .config import Settings
from .db import Database
from .graph import build_graph
from .ingest import ingest, open_store
from .retriever import PermissionAwareRetriever
from .security import (AUDIT_ROLES, COOKIE_NAME, TOKEN_TTL_SECONDS, Principal, create_token, read_token,
                       verify_password)
from .seed import seed_demo_users
from .service import stream_answer


class LoginBody(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=200)


class ChatBody(BaseModel):
    question: str = Field(min_length=3, max_length=500)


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

    db = Database(settings.db_path)
    store, _ = ingest(settings, open_store(settings, embeddings))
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
    app.state.db, app.state.graph, app.state.retriever = db, graph, retriever

    failures: dict[str, deque] = defaultdict(deque)  # failed sign-ins per email, last 15 minutes

    def current_user(request: Request) -> Principal:
        token = request.cookies.get(COOKIE_NAME)
        email = read_token(token, settings.jwt_secret) if token else None
        row = db.get_user(email) if email else None
        if not row:
            raise HTTPException(status_code=401, detail="Please sign in.")
        return Principal(email=row["email"], name=row["name"], tenant=row["tenant"], role=row["role"])

    def public(p: Principal) -> dict:
        return {"email": p.email, "name": p.name, "tenant": p.tenant, "role": p.role,
                "departments": list(p.departments), "canAudit": p.role in AUDIT_ROLES}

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
        response.set_cookie(COOKIE_NAME, create_token(email, settings.jwt_secret), httponly=True, samesite="lax",
                            secure=settings.cookie_secure, max_age=TOKEN_TTL_SECONDS, path="/")
        return {"user": public(Principal(row["email"], row["name"], row["tenant"], row["role"]))}

    @app.post("/api/auth/logout", status_code=204)
    def logout(response: Response):
        response.delete_cookie(COOKIE_NAME, path="/")

    @app.get("/api/auth/me")
    def me(principal: Principal = Depends(current_user)):
        return {"user": public(principal)}

    @app.post("/api/chat")
    def chat(body: ChatBody, principal: Principal = Depends(current_user)):
        if db.count_recent_questions(principal.email) >= settings.rate_limit_per_hour:
            return JSONResponse(status_code=429, content={"detail": "Hourly question limit reached. Try again later."})

        def events():
            for event in stream_answer(graph, principal, body.question.strip(), db):
                yield f"data: {json.dumps(event)}\n\n"

        return StreamingResponse(events(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})

    @app.get("/api/audit")
    def audit(limit: int = 50, principal: Principal = Depends(current_user)):
        if principal.role not in AUDIT_ROLES:
            raise HTTPException(status_code=403, detail="Only admins can read the audit log.")
        return {"entries": db.list_audit(principal.tenant, max(1, min(limit, 200)))}

    return app
