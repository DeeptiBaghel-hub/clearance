"""The agent, as an explicit LangGraph state machine (a corrective / self-checking RAG loop).

    START -> route_question --direct--> direct_answer -> END
                  |
               retrieve  <--------------------------+
                  |                                  |
            grade_documents --none relevant, retries left--> rewrite_query
                  |  \\--none relevant, out of retries--> no_answer -> END
               relevant
                  |
               generate <--------------+
                  |                     | (not grounded, retries left)
             verify_answer -------------+
                  |  \\--not grounded, out of retries--> no_answer -> END
               grounded -> END
"""
from __future__ import annotations

from typing import Literal, TypedDict

from langchain_core.documents import Document
from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph

from .chains import NO_ANSWER_TEXT, Chains
from .retriever import PermissionAwareRetriever


class GraphState(TypedDict, total=False):
    question: str
    query: str  # the current search query (starts as the question, may be rewritten)
    route: str
    documents: list[Document]  # what the latest retrieval returned
    relevant: list[Document]  # the subset that survived grading
    answer: str
    rewrites: int
    generations: int
    grounded: bool
    feedback: str
    outcome: str  # answered | no_answer | direct


def build_graph(retriever: PermissionAwareRetriever, chains: Chains, *, max_rewrites: int = 2, max_regenerations: int = 1):
    # The caller's identity travels in config["configurable"]["principal"], NOT in the state, so it is never
    # part of anything shown to a model.
    def route_question(state: GraphState) -> GraphState:
        decision = chains.route(state["question"])
        return {"route": decision.route, "query": state["question"], "rewrites": 0, "generations": 0}

    def direct_answer(state: GraphState) -> GraphState:
        return {"answer": chains.direct(state["question"]), "outcome": "direct"}

    def retrieve(state: GraphState, config: RunnableConfig) -> GraphState:
        principal = config["configurable"]["principal"]
        return {"documents": retriever.retrieve(state["query"], principal)}

    def grade_documents(state: GraphState) -> GraphState:
        docs = state.get("documents", [])
        if not docs:
            return {"relevant": []}
        grades = chains.grade(state["question"], docs)
        picked = sorted({n - 1 for n in grades.relevant if 1 <= n <= len(docs)})
        return {"relevant": [docs[i] for i in picked]}

    def rewrite_query(state: GraphState) -> GraphState:
        new_query = chains.rewrite(state["question"], state["query"]).query
        return {"query": new_query, "rewrites": state["rewrites"] + 1}

    def generate(state: GraphState) -> GraphState:
        answer = chains.generate(state["question"], state["relevant"], state.get("feedback"))
        return {"answer": answer, "generations": state["generations"] + 1}

    def verify_answer(state: GraphState) -> GraphState:
        verdict = chains.verify(state["question"], state["answer"], state["relevant"])
        update: GraphState = {"grounded": verdict.grounded, "feedback": "; ".join(verdict.unsupported_claims)}
        if verdict.grounded:
            update["outcome"] = "answered"
        return update

    def no_answer(state: GraphState) -> GraphState:
        # Deliberately generic: never hint that restricted documents exist.
        return {"answer": NO_ANSWER_TEXT, "outcome": "no_answer"}

    def after_route(state: GraphState) -> Literal["retrieve", "direct_answer"]:
        return "direct_answer" if state["route"] == "direct" else "retrieve"

    def after_grading(state: GraphState) -> Literal["generate", "rewrite_query", "no_answer"]:
        if state["relevant"]:
            return "generate"
        return "rewrite_query" if state["rewrites"] < max_rewrites else "no_answer"

    def after_verify(state: GraphState) -> Literal["__end__", "generate", "no_answer"]:
        if state["grounded"]:
            return END
        return "generate" if state["generations"] <= max_regenerations else "no_answer"

    g = StateGraph(GraphState)
    for name, fn in [
        ("route_question", route_question), ("direct_answer", direct_answer), ("retrieve", retrieve),
        ("grade_documents", grade_documents), ("rewrite_query", rewrite_query), ("generate", generate),
        ("verify_answer", verify_answer), ("no_answer", no_answer),
    ]:
        g.add_node(name, fn)

    g.add_edge(START, "route_question")
    g.add_conditional_edges("route_question", after_route, {"direct_answer": "direct_answer", "retrieve": "retrieve"})
    g.add_edge("retrieve", "grade_documents")
    g.add_conditional_edges(
        "grade_documents", after_grading,
        {"generate": "generate", "rewrite_query": "rewrite_query", "no_answer": "no_answer"},
    )
    g.add_edge("rewrite_query", "retrieve")
    g.add_edge("generate", "verify_answer")
    g.add_conditional_edges(
        "verify_answer", after_verify, {END: END, "generate": "generate", "no_answer": "no_answer"}
    )
    g.add_edge("direct_answer", END)
    g.add_edge("no_answer", END)
    return g.compile()
