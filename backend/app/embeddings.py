"""Embedding models. OpenAI in production; a deterministic hashing model for tests, CI and offline evals."""
from __future__ import annotations

import hashlib
import math
import re

from langchain_core.embeddings import Embeddings

from .config import Settings

_STOPWORDS = frozenset(
    "a an and are as at be by can do does for from has have how i in is it its my of on or our that the their "
    "there this to was we what when where which who why will with you your".split()
)


class HashingEmbeddings(Embeddings):
    """Bag-of-words feature hashing. No network, no model download, fully deterministic.

    It only captures word overlap (not meaning), so it is a stand-in for tests, not for production quality.
    """

    def __init__(self, dim: int = 1024):
        self.dim = dim

    def _embed(self, text: str) -> list[float]:
        vec = [0.0] * self.dim
        for token in re.findall(r"[a-z0-9]+", text.lower()):
            if token in _STOPWORDS:
                continue
            h = int(hashlib.md5(token.encode()).hexdigest(), 16)
            vec[h % self.dim] += 1.0 if (h >> 20) & 1 else -1.0
        norm = math.sqrt(sum(x * x for x in vec)) or 1.0
        return [x / norm for x in vec]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._embed(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._embed(text)


def get_embeddings(settings: Settings) -> Embeddings:
    if settings.embeddings == "hashing":
        return HashingEmbeddings()
    if settings.embeddings == "openai":
        from langchain_openai import OpenAIEmbeddings

        return OpenAIEmbeddings(model="text-embedding-3-small", api_key=settings.openai_api_key)
    raise ValueError(f"Unknown EMBEDDINGS value: {settings.embeddings!r} (use 'openai' or 'hashing')")
