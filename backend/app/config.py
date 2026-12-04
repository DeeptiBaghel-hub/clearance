"""All configuration comes from environment variables (see .env.example)."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent.parent


def _bool(name: str, default: bool) -> bool:
    return os.getenv(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    openai_api_key: str | None
    openai_model: str
    embeddings: str  # "openai" or "hashing" (offline, deterministic: used by tests and CI)
    jwt_secret: str
    data_dir: Path
    chroma_dir: Path
    db_path: Path
    max_rewrites: int  # how many times the agent may rewrite a query that found nothing relevant
    max_regenerations: int  # how many times it may redraft an answer that failed the grounding check
    retrieve_k: int
    rate_limit_per_hour: int
    cookie_secure: bool
    seed_demo_users: bool
    demo_password: str
    database_url: str | None = None
    vector_dimensions: int = 1024

    @classmethod
    def from_env(cls) -> "Settings":
        load_dotenv(BACKEND_DIR / ".env")  # real environment variables always win over the file
        key = os.getenv("OPENAI_API_KEY") or None
        embeddings = os.getenv("EMBEDDINGS", "openai" if key else "hashing")
        return cls(
            openai_api_key=key,
            openai_model=os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
            embeddings=embeddings,
            jwt_secret=os.getenv("JWT_SECRET", ""),
            data_dir=Path(os.getenv("DATA_DIR", BACKEND_DIR / "data")),
            chroma_dir=Path(os.getenv("CHROMA_DIR", BACKEND_DIR / ".chroma")),
            db_path=Path(os.getenv("DB_PATH", BACKEND_DIR / "clearance.db")),
            max_rewrites=int(os.getenv("MAX_REWRITES", "2")),
            max_regenerations=int(os.getenv("MAX_REGENERATIONS", "1")),
            retrieve_k=int(os.getenv("RETRIEVE_K", "5")),
            rate_limit_per_hour=int(os.getenv("RATE_LIMIT_PER_HOUR", "30")),
            cookie_secure=_bool("COOKIE_SECURE", False),
            seed_demo_users=_bool("SEED_DEMO_USERS", True),
            demo_password=os.getenv("DEMO_PASSWORD", "demo-pass-2027"),
            database_url=os.getenv("DATABASE_URL") or None,
            vector_dimensions=int(os.getenv(
                "VECTOR_DIMENSIONS", "1536" if embeddings == "openai" else "1024"
            )),
        )
