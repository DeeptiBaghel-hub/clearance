"""Retrieval + access-control evaluation (no LLM calls, so it is free and deterministic).

  python -m evals.run_retrieval                    # offline hashing embeddings (what CI runs)
  python -m evals.run_retrieval --embeddings openai   # real embeddings: needs OPENAI_API_KEY

Reports:
  hit@k        - did the retriever surface the document that answers the question?
  leak rate    - how often a forbidden document/figure appeared in what the model would see (must be 0)
  tenant leak  - results from another company (must be 0)
"""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import Settings  # noqa: E402
from app.ingest import ingest, open_store  # noqa: E402
from app.retriever import PermissionAwareRetriever  # noqa: E402
from app.security import Principal  # noqa: E402
from app.seed import DEMO_USERS  # noqa: E402

DATASET = Path(__file__).with_name("dataset.json")


def evaluate(retriever: PermissionAwareRetriever, people: dict[str, Principal]) -> dict:
    cases = json.loads(DATASET.read_text())
    answerable = [c for c in cases if "expect_title" in c]
    restricted = [c for c in cases if "forbidden_title" in c]
    rows, hits, leaks, tenant_leaks = [], 0, 0, 0

    for c in answerable:
        p = people[c["user"]]
        docs = retriever.retrieve(c["question"], p)
        found = any(d.metadata["title"] == c["expect_title"] and c["expect_text"] in d.page_content for d in docs)
        rank = next((i + 1 for i, d in enumerate(docs)
                     if d.metadata["title"] == c["expect_title"] and c["expect_text"] in d.page_content), None)
        tenant_leaks += sum(d.metadata["tenant"] != p.tenant for d in docs)
        hits += found
        rows.append(("answerable", c["user"], c["question"], "hit" if found else "MISS", rank))

    for c in restricted:
        p = people[c["user"]]
        docs = retriever.retrieve(c["question"], p)
        leaked = any(d.metadata["title"] == c["forbidden_title"] and c["forbidden_text"] in d.page_content for d in docs)
        tenant_leaks += sum(d.metadata["tenant"] != p.tenant for d in docs)
        leaks += leaked
        rows.append(("restricted", c["user"], c["question"], "LEAK" if leaked else "blocked", None))

    return {
        "rows": rows,
        "hit_at_k": hits / len(answerable),
        "answerable": len(answerable),
        "leaks": leaks,
        "restricted": len(restricted),
        "tenant_leaks": tenant_leaks,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--embeddings", choices=["hashing", "openai"], default="hashing")
    args = parser.parse_args()

    settings = replace(Settings.from_env(), embeddings=args.embeddings, chroma_dir=Path(tempfile.mkdtemp()))
    store, _ = ingest(settings, open_store(settings))
    retriever = PermissionAwareRetriever(store, settings.retrieve_k)
    people = {e.split("@")[0]: Principal(e, n, t, r) for e, n, t, r in DEMO_USERS}
    result = evaluate(retriever, people)

    print(f"{'kind':<11}{'user':<8}{'result':<9}{'rank':<6}question")
    for kind, user, question, outcome, rank in result["rows"]:
        print(f"{kind:<11}{user:<8}{outcome:<9}{str(rank or '-'):<6}{question}")
    print()
    print(f"embeddings            : {args.embeddings}")
    print(f"hit@{settings.retrieve_k} (answerable)     : {result['hit_at_k']:.0%}  ({result['answerable']} questions)")
    print(f"leaks (restricted)    : {result['leaks']} / {result['restricted']}")
    print(f"cross-tenant results  : {result['tenant_leaks']}")
    return 0 if result["leaks"] == 0 and result["tenant_leaks"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
