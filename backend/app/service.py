"""Runs the agent for one question: streams progress events and writes the audit record."""
from __future__ import annotations

import logging
import re
import time
from typing import Any, Iterator

from .db import Database
from .security import Principal

logger = logging.getLogger("clearance")

LABELS = {
    "route_question": "Understand the question",
    "retrieve": "Search your documents",
    "grade_documents": "Check relevance",
    "rewrite_query": "Rewrite the search",
    "generate": "Write the answer",
    "verify_answer": "Fact-check the answer",
    "no_answer": "Nothing found",
    "direct_answer": "Reply",
}


def _titles(docs) -> list[str]:
    return list(dict.fromkeys(d.metadata["title"] for d in docs))


def _n(count: int, noun: str) -> str:
    return f"{count} {noun}" if count == 1 else f"{count} {noun}s"


def summarize(node: str, update: dict[str, Any]) -> str:
    """One human-readable line per step, shown live in the UI."""
    if node == "route_question":
        return "Needs your documents" if update["route"] == "retrieve" else "Can reply without documents"
    if node == "retrieve":
        docs = update["documents"]
        return f"{_n(len(docs), 'passage')} from {_n(len(_titles(docs)), 'document')}" if docs else "No passages matched"
    if node == "grade_documents":
        k = len(update["relevant"])
        return f"{k} passage is relevant" if k == 1 else f"{k} passages are relevant"
    if node == "rewrite_query":
        return f"New search: {update['query']}"
    if node == "generate":
        return "Drafted an answer with citations"
    if node == "verify_answer":
        return "Every claim is supported" if update["grounded"] else f"Unsupported: {update['feedback'] or 'see draft'}"
    if node == "no_answer":
        return "Stopped without guessing"
    return ""


def _snippet(text: str, limit: int = 240) -> str:
    """A readable preview: no markdown headings, whitespace collapsed, cut at a word boundary."""
    text = " ".join(re.sub(r"^#+ .*$", "", text, flags=re.M).split())
    if len(text) <= limit:
        return text
    return text[:limit].rsplit(" ", 1)[0] + "…"


def _citations(answer: str, relevant) -> list[dict[str, Any]]:
    numbers = sorted({int(n) for n in re.findall(r"\[(\d+)\]", answer) if 1 <= int(n) <= len(relevant)})
    used = numbers or list(range(1, len(relevant) + 1))
    return [
        {
            "n": n,
            "title": relevant[n - 1].metadata["title"],
            "department": relevant[n - 1].metadata["department"],
            "source": relevant[n - 1].metadata["source"],
            "snippet": _snippet(relevant[n - 1].page_content),
        }
        for n in used
    ]


def stream_answer(graph, principal: Principal, question: str, db: Database) -> Iterator[dict[str, Any]]:
    started = time.perf_counter()
    state: dict[str, Any] = {}
    retrieved_log: list[dict[str, Any]] = []
    outcome, answer, cited = "error", "", []
    try:
        yield {"type": "start", "departments": list(principal.departments)}
        last = time.perf_counter()
        for chunk in graph.stream(
            {"question": question}, config={"configurable": {"principal": principal}}, stream_mode="updates"
        ):
            for node, update in chunk.items():
                state.update(update)
                now = time.perf_counter()
                if node == "retrieve":
                    retrieved_log.append({
                        "query": state.get("query", question),
                        "chunks": [{"title": d.metadata["title"], "department": d.metadata["department"],
                                    "source": d.metadata["source"]} for d in update["documents"]],
                    })
                yield {"type": "step", "node": node, "label": LABELS[node], "detail": summarize(node, state | update),
                       "ms": int((now - last) * 1000)}
                last = now
        outcome, answer = state.get("outcome", "error"), state.get("answer", "")
        citations = _citations(answer, state.get("relevant", [])) if outcome == "answered" else []
        cited = [c["title"] for c in citations]
        yield {"type": "final", "outcome": outcome, "answer": answer, "citations": citations,
               "rewrites": state.get("rewrites", 0)}
    except Exception as exc:  # the audit record must be written even when something breaks
        logger.exception("Answering a question failed")  # full traceback in the server terminal
        yield {"type": "error", "message": "Something went wrong while answering. Please try again."}
        answer = f"{type(exc).__name__}: {exc}"
    finally:
        db.log_audit(
            tenant=principal.tenant, email=principal.email, role=principal.role, question=question,
            allowed_departments=list(principal.departments), retrieved=retrieved_log, cited=cited,
            outcome=outcome, rewrites=state.get("rewrites", 0), answer=answer,
            latency_ms=int((time.perf_counter() - started) * 1000),
        )
