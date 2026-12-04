import sys
from dataclasses import replace
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.config import BACKEND_DIR, Settings  # noqa: E402
from app.embeddings import HashingEmbeddings  # noqa: E402
from app.ingest import ingest, load_documents, open_store  # noqa: E402
from app.retriever import PermissionAwareRetriever  # noqa: E402
from app.security import Principal  # noqa: E402
from app.seed import DEMO_USERS  # noqa: E402


@pytest.fixture(scope="session")
def base_settings(tmp_path_factory) -> Settings:
    tmp = tmp_path_factory.mktemp("clearance")
    return Settings(
        openai_api_key=None, openai_model="test", embeddings="hashing", jwt_secret="t" * 40,
        data_dir=BACKEND_DIR / "data", chroma_dir=tmp / "chroma", db_path=tmp / "base.db",
        max_rewrites=2, max_regenerations=1, retrieve_k=5, rate_limit_per_hour=30,
        cookie_secure=False, seed_demo_users=True, demo_password="test-password-123",
    )


@pytest.fixture(scope="session")
def store(base_settings):
    return ingest(base_settings, open_store(base_settings, HashingEmbeddings()))[0]


@pytest.fixture(scope="session")
def retriever(store, base_settings):
    return PermissionAwareRetriever(store, base_settings.retrieve_k)


@pytest.fixture(scope="session")
def all_chunks(base_settings):
    return load_documents(base_settings.data_dir)


@pytest.fixture(scope="session")
def people() -> dict[str, Principal]:
    return {email.split("@")[0]: Principal(email, name, tenant, role) for email, name, tenant, role in DEMO_USERS}


@pytest.fixture
def settings(base_settings, tmp_path) -> Settings:
    """Per-test settings: fresh database, shared (read-only) vector index."""
    return replace(base_settings, db_path=tmp_path / "test.db")
