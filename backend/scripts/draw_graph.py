"""Writes the agent's diagram (Mermaid) straight from the compiled LangGraph, so docs cannot drift from code."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.chains import build_chains  # noqa: E402
from app.graph import build_graph  # noqa: E402
from tests.fakes import Calls, make_chains  # noqa: E402

graph = build_graph(retriever=None, chains=make_chains(Calls()))
out = Path(__file__).resolve().parent.parent.parent / "docs" / "agent-graph.mmd"
out.write_text(graph.get_graph().draw_mermaid())
print(f"wrote {out}")
