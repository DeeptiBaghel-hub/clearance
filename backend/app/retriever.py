"""Permission-aware retrieval. This is the security boundary of the whole system."""
from __future__ import annotations

from langchain_core.documents import Document

from .security import Principal


class PermissionAwareRetriever:
    """Filters INSIDE the vector search (tenant + allowed departments), so a document the user may not read is
    never a candidate: it cannot be retrieved, graded, summarised, or leak into a prompt.

    Post-filtering the results afterwards would be weaker (it can return too few results, and the forbidden text
    has already been handled). A second, independent check below catches a bug in the first.
    """

    def __init__(self, store, k: int = 5):
        self.store = store
        self.k = k

    def store_count(self) -> int:
        count = getattr(self.store, "count", None)
        return int(count() if count else self.store._collection.count())

    @staticmethod
    def build_filter(principal: Principal) -> dict:
        return {
            "$and": [
                {"tenant": principal.tenant},
                {"department": {"$in": list(principal.departments)}},
            ]
        }

    def retrieve(self, query: str, principal: Principal) -> list[Document]:
        # Fail closed. Chroma raises on an empty $in list, and "no access" must mean "no results", not an error.
        if not principal.tenant or not principal.departments:
            return []
        docs = self.store.similarity_search(query, k=self.k, filter=self.build_filter(principal))
        for doc in docs:  # defence in depth: never trust the filter alone
            if doc.metadata.get("tenant") != principal.tenant or doc.metadata.get("department") not in principal.departments:
                raise PermissionError(
                    f"Retriever returned {doc.metadata.get('source')} to {principal.email}, who may not read it."
                )
        return docs
