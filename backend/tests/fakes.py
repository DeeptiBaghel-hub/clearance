"""Scripted stand-ins for the LLM, so the agent's control flow can be tested without an API key."""
from langchain_core.messages import AIMessage
from langchain_core.runnables import Runnable, RunnableLambda

from app.chains import Chains, DocGrades, RewrittenQuery, RouteDecision, Verification


class Calls:
    """Records everything the 'models' were shown, and how often each step ran."""

    def __init__(self):
        self.seen_text: list[str] = []
        self.count = {"route": 0, "grade": 0, "rewrite": 0, "generate": 0, "verify": 0, "direct": 0}
        self.feedback_given: list[str | None] = []


def make_chains(calls: Calls, *, route=None, grade=None, rewrite=None, generate=None, verify=None) -> Chains:
    def _route(q):
        calls.count["route"] += 1
        calls.seen_text.append(q)
        if route:
            return route(q)
        return RouteDecision(route="direct" if q.lower().startswith(("hi", "hello", "thanks")) else "retrieve")

    def _grade(q, docs):
        calls.count["grade"] += 1
        calls.seen_text.extend(d.page_content for d in docs)
        if grade:
            return grade(calls.count["grade"], q, docs)
        return DocGrades(relevant=list(range(1, len(docs) + 1)))

    def _rewrite(q, prev):
        calls.count["rewrite"] += 1
        return RewrittenQuery(query=rewrite(q, prev) if rewrite else f"{q} policy")

    def _generate(q, docs, feedback):
        calls.count["generate"] += 1
        calls.feedback_given.append(feedback)
        calls.seen_text.extend(d.page_content for d in docs)
        if generate:
            return generate(q, docs, feedback)
        return f"According to the documents: {docs[0].page_content[:60]} [1]"

    def _verify(q, answer, docs):
        calls.count["verify"] += 1
        if verify:
            return verify(calls.count["verify"])
        return Verification(grounded=True)

    def _direct(q):
        calls.count["direct"] += 1
        return "Hello! Ask me about your company's documents."

    return Chains(route=_route, grade=_grade, rewrite=_rewrite, generate=_generate, verify=_verify, direct=_direct)


class FakeLLM(Runnable):
    """Looks like a chat model to build_chains(): records the prompts it receives and returns canned results."""

    def __init__(self, canned):
        self.canned, self.prompts = canned, []

    def invoke(self, input, config=None, **kwargs):
        self.prompts.append(input.to_string())
        return AIMessage(content="Drafted answer [1].")

    def with_structured_output(self, schema):
        def run(prompt_value):
            self.prompts.append(prompt_value.to_string())
            return self.canned[schema]
        return RunnableLambda(run)
