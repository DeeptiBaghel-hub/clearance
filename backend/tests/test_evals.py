"""The eval harness as a regression gate: CI fails if retrieval quality drops or access control leaks."""
from evals.run_retrieval import evaluate


def test_retrieval_quality_and_zero_leaks(retriever, people):
    result = evaluate(retriever, people)
    assert result["leaks"] == 0, [r for r in result["rows"] if r[3] == "LEAK"]
    assert result["tenant_leaks"] == 0
    assert result["hit_at_k"] >= 0.85, [r for r in result["rows"] if r[3] == "MISS"]
