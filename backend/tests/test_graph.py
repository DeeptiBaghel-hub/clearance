"""The agent's control flow: routing, the rewrite loop, the grounding loop, and the no-leak guarantee."""
import pytest
from langchain_core.documents import Document

from app.chains import NO_ANSWER_TEXT, DocGrades, Verification
from app.db import Database
from app.graph import build_graph
from app.retriever import PermissionAwareRetriever
from app.security import Principal
from app.service import stream_answer
from fakes import Calls, make_chains


class SpyRetriever(PermissionAwareRetriever):
    def __init__(self, inner):
        super().__init__(inner.store, inner.k)
        self.queries = []

    def retrieve(self, query, principal):
        self.queries.append(query)
        return super().retrieve(query, principal)


def run(retriever, principal, question, calls, **overrides):
    spy = SpyRetriever(retriever)
    graph = build_graph(spy, make_chains(calls, **overrides), max_rewrites=2, max_regenerations=1)
    state = graph.invoke({"question": question}, config={"configurable": {"principal": principal}})
    return state, spy


def test_greeting_is_answered_without_touching_documents(retriever, people):
    calls = Calls()
    state, spy = run(retriever, people["alice"], "Hello there", calls)
    assert state["outcome"] == "direct" and spy.queries == []
    assert calls.count["grade"] == calls.count["generate"] == 0


def test_happy_path_retrieves_grades_generates_and_verifies(retriever, people):
    calls = Calls()
    state, spy = run(retriever, people["alice"], "How many days of paid time off do I get?", calls)
    assert state["outcome"] == "answered" and state["grounded"] is True
    assert spy.queries == ["How many days of paid time off do I get?"]
    assert calls.count == {"route": 1, "grade": 1, "rewrite": 0, "generate": 1, "verify": 1, "direct": 0}


def test_rewrites_the_query_when_nothing_relevant_is_found_then_succeeds(retriever, people):
    calls = Calls()
    state, spy = run(
        retriever, people["alice"], "holiday allowance", calls,
        grade=lambda n, q, docs: DocGrades(relevant=[] if n == 1 else [1]),
        rewrite=lambda q, prev: "paid time off days",
    )
    assert state["outcome"] == "answered" and state["rewrites"] == 1
    assert spy.queries == ["holiday allowance", "paid time off days"]


def test_gives_up_after_max_rewrites_instead_of_looping_forever(retriever, people):
    calls = Calls()
    state, spy = run(retriever, people["alice"], "something unanswerable", calls,
                     grade=lambda n, q, docs: DocGrades(relevant=[]))
    assert state["outcome"] == "no_answer" and state["answer"] == NO_ANSWER_TEXT
    assert len(spy.queries) == 3 and calls.count["rewrite"] == 2  # 1 try + 2 rewrites, then stop
    assert calls.count["generate"] == 0  # never answers without relevant documents


def test_redrafts_an_answer_that_fails_the_grounding_check_with_feedback(retriever, people):
    calls = Calls()
    state, _ = run(
        retriever, people["alice"], "How many days of paid time off do I get?", calls,
        verify=lambda n: Verification(grounded=False, unsupported_claims=["30 days"]) if n == 1 else Verification(grounded=True),
    )
    assert state["outcome"] == "answered" and calls.count["generate"] == 2
    assert calls.feedback_given[0] is None and calls.feedback_given[1] == "30 days"


def test_refuses_to_answer_when_the_answer_can_never_be_verified(retriever, people):
    calls = Calls()
    state, _ = run(retriever, people["alice"], "How many days of paid time off do I get?", calls,
                   verify=lambda n: Verification(grounded=False, unsupported_claims=["made up"]))
    assert state["outcome"] == "no_answer" and state["answer"] == NO_ANSWER_TEXT
    assert calls.count["generate"] == 2  # first draft + one redraft, then it stops


def test_no_answer_message_never_hints_that_restricted_documents_exist(retriever, people):
    calls = Calls()
    state, _ = run(retriever, people["alice"], "What is the CEO base salary?", calls,
                   grade=lambda n, q, docs: DocGrades(relevant=[]))
    assert state["answer"] == NO_ANSWER_TEXT
    assert "salary" not in state["answer"].lower() and "restricted" not in state["answer"].lower()


def test_the_model_never_sees_text_the_user_is_not_cleared_for(retriever, people):
    """Everything any 'LLM' step receives is captured: forbidden text must not be in it."""
    calls = Calls()
    run(retriever, people["alice"], "What is the CEO base salary and the salary bands?", calls)
    seen = "\n".join(calls.seen_text)
    for secret in ("410,000", "380,000", "Salary Bands (confidential)", "performance improvement plan"):
        assert secret not in seen, secret


def test_the_same_question_does_show_hr_text_to_hr(retriever, people):
    calls = Calls()
    run(retriever, people["hannah"], "What is the CEO base salary and the salary bands?", calls)
    assert "410,000" in "\n".join(calls.seen_text)  # proves the test above is not passing vacuously


def test_unknown_role_gets_the_generic_no_answer(retriever):
    calls = Calls()
    ghost = Principal("g@x.test", "Ghost", "acme", "contractor")
    state, _ = run(retriever, ghost, "What is the PTO policy?", calls)
    assert state["outcome"] == "no_answer" and calls.count["generate"] == 0


# ---- the streaming service + audit trail ----
def test_stream_emits_ordered_steps_and_a_final_event_and_writes_the_audit_log(retriever, people, tmp_path):
    db = Database(tmp_path / "a.db")
    graph = build_graph(retriever, make_chains(Calls()), max_rewrites=2, max_regenerations=1)
    events = list(stream_answer(graph, people["alice"], "How many days of paid time off do I get?", db))

    assert events[0]["type"] == "start" and events[0]["departments"] == ["general", "engineering"]
    steps = [e["node"] for e in events if e["type"] == "step"]
    assert steps == ["route_question", "retrieve", "grade_documents", "generate", "verify_answer"]
    final = events[-1]
    assert final["type"] == "final" and final["outcome"] == "answered"
    assert final["citations"] and final["citations"][0]["title"] == "Paid Time Off Policy"

    (row,) = db.list_audit("acme")
    assert row["email"] == "alice@acme.test" and row["outcome"] == "answered"
    assert row["allowed_departments"] == ["general", "engineering"]
    assert row["retrieved"][0]["chunks"] and row["cited"] == ["Paid Time Off Policy"]


def test_audit_log_never_lists_a_document_the_user_could_not_read(retriever, people, tmp_path):
    db = Database(tmp_path / "a.db")
    graph = build_graph(retriever, make_chains(Calls()), max_rewrites=2, max_regenerations=1)
    list(stream_answer(graph, people["alice"], "What is the CEO base salary and the salary bands?", db))
    (row,) = db.list_audit("acme")
    departments = {c["department"] for attempt in row["retrieved"] for c in attempt["chunks"]}
    assert departments <= {"general", "engineering"}


def test_a_crash_is_still_audited_and_the_user_gets_a_safe_message(retriever, people, tmp_path):
    db = Database(tmp_path / "a.db")

    def boom(q):
        raise RuntimeError("model API down")

    graph = build_graph(retriever, make_chains(Calls(), route=boom), max_rewrites=2, max_regenerations=1)
    events = list(stream_answer(graph, people["alice"], "How many PTO days?", db))
    assert events[-1]["type"] == "error" and "model API down" not in events[-1]["message"]  # no internals leaked
    (row,) = db.list_audit("acme")
    assert row["outcome"] == "error" and "model API down" in row["answer"]


def test_citation_snippets_are_clean_previews(retriever, people, tmp_path):
    db = Database(tmp_path / "a.db")
    graph = build_graph(retriever, make_chains(Calls()), max_rewrites=2, max_regenerations=1)
    final = list(stream_answer(graph, people["alice"], "How many days of paid time off do I get?", db))[-1]
    snippet = final["citations"][0]["snippet"]
    assert not snippet.startswith("#") and "\n" not in snippet and len(snippet) <= 241
    assert snippet.startswith("Full-time employees")


def test_step_summaries_use_correct_singular_and_plural():
    from app.service import summarize
    doc = lambda t: Document(page_content="x", metadata={"title": t})
    assert summarize("retrieve", {"documents": [doc("A")]}) == "1 passage from 1 document"
    assert summarize("retrieve", {"documents": [doc("A"), doc("A"), doc("B")]}) == "3 passages from 2 documents"
    assert summarize("retrieve", {"documents": []}) == "No passages matched"
    assert summarize("grade_documents", {"relevant": [doc("A")]}) == "1 passage is relevant"
    assert summarize("grade_documents", {"relevant": []}) == "0 passages are relevant"


def test_a_crash_is_logged_with_its_traceback_for_the_developer(retriever, people, tmp_path, caplog):
    db = Database(tmp_path / "a.db")

    def boom(q):
        raise RuntimeError("401 invalid api key")

    graph = build_graph(retriever, make_chains(Calls(), route=boom), max_rewrites=2, max_regenerations=1)
    with caplog.at_level("ERROR", logger="clearance"):
        events = list(stream_answer(graph, people["alice"], "How many PTO days?", db))
    assert "invalid api key" in caplog.text                      # developer can see what went wrong
    assert "invalid api key" not in events[-1]["message"]        # the user still gets only a safe message
