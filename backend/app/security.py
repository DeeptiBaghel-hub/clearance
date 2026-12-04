"""Passwords, tokens, and the role -> department access map (the single source of truth for permissions)."""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import time
from dataclasses import dataclass

import jwt

# Which document departments each role may read. Retrieval is filtered by this BEFORE the LLM sees anything.
ROLE_DEPARTMENTS: dict[str, tuple[str, ...]] = {
    "employee": ("general", "engineering"),
    "hr": ("general", "hr"),
    "finance": ("general", "finance"),
    "admin": ("general", "engineering", "hr", "finance"),
}
DEPARTMENTS = frozenset(d for depts in ROLE_DEPARTMENTS.values() for d in depts)
AUDIT_ROLES = frozenset({"admin"})  # who may read the audit log
COOKIE_NAME = "cl_token"
TOKEN_TTL_SECONDS = 8 * 60 * 60


@dataclass(frozen=True)
class Principal:
    """Who is asking. Built from the database row, never from anything the client sends."""

    email: str
    name: str
    tenant: str
    role: str
    must_change_password: bool = False

    @property
    def departments(self) -> tuple[str, ...]:
        return ROLE_DEPARTMENTS.get(self.role, ())  # unknown role -> no access (fail closed)


# ---- passwords: scrypt from the standard library (memory-hard, no extra dependency) ----
_N, _R, _P = 2**14, 8, 1


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=_N, r=_R, p=_P, dklen=32)
    return f"scrypt${_N}${_R}${_P}${base64.b64encode(salt).decode()}${base64.b64encode(digest).decode()}"


def verify_password(password: str, stored: str | None) -> bool:
    # Always do the expensive hash, even for unknown users, so timing does not reveal which emails exist.
    if not stored:
        hashlib.scrypt(password.encode(), salt=b"0" * 16, n=_N, r=_R, p=_P, dklen=32)
        return False
    try:
        _, n, r, p, salt, digest = stored.split("$")
        candidate = hashlib.scrypt(
            password.encode(), salt=base64.b64decode(salt), n=int(n), r=int(r), p=int(p), dklen=32
        )
        return hmac.compare_digest(candidate, base64.b64decode(digest))
    except (ValueError, TypeError):
        return False


# ---- tokens ----
def create_token(email: str, secret: str, session_version: int = 0) -> str:
    now = int(time.time())
    return jwt.encode(
        {"sub": email, "iat": now, "exp": now + TOKEN_TTL_SECONDS, "ver": session_version},
        secret,
        algorithm="HS256",
    )


def read_token_claims(token: str, secret: str) -> dict | None:
    try:
        return jwt.decode(token, secret, algorithms=["HS256"])
    except jwt.PyJWTError:
        return None


def read_token(token: str, secret: str) -> str | None:
    claims = read_token_claims(token, secret)
    return claims.get("sub") if claims else None
