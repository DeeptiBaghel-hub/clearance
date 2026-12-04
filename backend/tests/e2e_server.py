"""Runs the REAL app (FastAPI + LangGraph + Chroma + auth) with a scripted stand-in for the LLM.

Used for browser end-to-end tests and UI development without an API key:
    uvicorn e2e_server:app --app-dir tests --port 8000
Only the model's judgement is faked (word-overlap relevance, extractive answers); everything else is real.
"""
import re
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.chains import DocGrades  # noqa: E402
from app.config import BACKEND_DIR, Settings  # noqa: E402
from app.embeddings import _STOPWORDS, HashingEmbeddings  # noqa: E402
from app.main import create_app  # noqa: E402
from fakes import Calls, make_chains  # noqa: E402


def words(text: str) -> set[str]:
    return {w.rstrip("s") for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in _STOPWORDS and len(w) > 1}


def grade(_n, question, docs):
    q = words(question)
    return DocGrades(relevant=[i for i, d in enumerate(docs, 1) if len(q & words(d.page_content)) >= 2])


def generate(question, docs, _feedback):
    q = words(question)
    body = re.sub(r"^#.*$", "", docs[0].page_content, flags=re.M)  # drop the markdown heading line
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", body.replace("\n", " ")) if s.strip()]
    best = max(sentences, key=lambda s: (len(q & words(s)), bool(re.search(r"\d", s))))
    return f"{best} [1]"


tmp = Path(tempfile.mkdtemp())
settings = Settings(
    openai_api_key=None, openai_model="scripted", embeddings="hashing", jwt_secret="e" * 40,
    data_dir=BACKEND_DIR / "data", chroma_dir=tmp / "chroma", db_path=tmp / "e2e.db", max_rewrites=2,
    max_regenerations=1, retrieve_k=5, rate_limit_per_hour=200, cookie_secure=False, seed_demo_users=True,
    demo_password="demo-pass-2027",
)
app = create_app(settings, chains=make_chains(Calls(), grade=grade, generate=generate), embeddings=HashingEmbeddings())
