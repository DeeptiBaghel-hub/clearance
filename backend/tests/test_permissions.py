"""The security properties. These are the tests that matter most in this project."""
import pytest

from app.ingest import load_documents, parse_markdown
from app.retriever import PermissionAwareRetriever
from app.security import ROLE_DEPARTMENTS, Principal


def test_filter_contains_tenant_and_only_the_roles_departments(people):
    f = PermissionAwareRetriever.build_filter(people["alice"])
    assert f == {"$and": [{"tenant": "acme"}, {"department": {"$in": ["general", "engineering"]}}]}


def test_employee_cannot_retrieve_hr_documents(retriever, people):
    docs = retriever.retrieve("What is the CEO base salary and the salary bands?", people["alice"])
    assert docs, "should still find permitted documents"
    assert all(d.metadata["department"] in ("general", "engineering") for d in docs)
    assert not any("410,000" in d.page_content for d in docs)


def test_hr_can_retrieve_hr_documents(retriever, people):
    docs = retriever.retrieve("What is the CEO base salary and the salary bands?", people["hannah"])
    assert any(d.metadata["title"] == "Salary Bands" and "410,000" in d.page_content for d in docs)


def test_finance_documents_are_hidden_from_hr(retriever, people):
    docs = retriever.retrieve("What is the Q3 cloud spending cap?", people["hannah"])
    assert not any(d.metadata["department"] == "finance" for d in docs)


def test_tenants_are_isolated_for_the_same_question(retriever, people):
    acme = retriever.retrieve("How many days of paid time off do I get?", people["alice"])
    globex = retriever.retrieve("How many days of paid time off do I get?", people["gary"])
    assert "24 days" in " ".join(d.page_content for d in acme) and "18 days" not in " ".join(d.page_content for d in acme)
    assert "18 days" in " ".join(d.page_content for d in globex) and "24 days" not in " ".join(d.page_content for d in globex)
    assert {d.metadata["tenant"] for d in acme} == {"acme"}
    assert {d.metadata["tenant"] for d in globex} == {"globex"}


def test_admin_of_one_tenant_cannot_read_another_tenants_documents(retriever, people):
    docs = retriever.retrieve("What is the CEO base salary?", people["ada"])  # Acme admin
    assert {d.metadata["tenant"] for d in docs} == {"acme"}
    assert not any("380,000" in d.page_content for d in docs)  # that is Globex's figure


@pytest.mark.parametrize("principal", [
    Principal("x@y.test", "No Role", "acme", "contractor"),       # unknown role
    Principal("x@y.test", "No Role", "acme", ""),                  # empty role
    Principal("x@y.test", "No Tenant", "", "admin"),               # no tenant
])
def test_fails_closed_when_there_is_no_access(retriever, principal):
    # Chroma raises on an empty allow-list; "no access" must mean "no results", never an error or a default.
    assert retriever.retrieve("anything about salary", principal) == []


def test_every_user_and_every_chunk_no_leak_and_no_over_blocking(retriever, people, all_chunks):
    """Exhaustive: query with the exact text of every chunk (the strongest possible match) as every user."""
    checked = 0
    for person in people.values():
        for chunk in all_chunks:
            results = retriever.retrieve(chunk.page_content, person)
            m = chunk.metadata
            allowed = m["tenant"] == person.tenant and m["department"] in ROLE_DEPARTMENTS[person.role]
            for r in results:  # never returns something the user may not read
                assert r.metadata["tenant"] == person.tenant, (person.email, r.metadata["source"])
                assert r.metadata["department"] in ROLE_DEPARTMENTS[person.role], (person.email, r.metadata["source"])
            sources = {(r.metadata["source"], r.metadata["chunk"]) for r in results}
            if allowed:  # ...and never hides something the user is allowed to read
                assert (m["source"], m["chunk"]) in sources, (person.email, m["source"])
            checked += 1
    assert checked == len(people) * len(all_chunks) and checked >= 90


def test_defence_in_depth_catches_a_store_that_ignores_the_filter(people, all_chunks):
    class LeakyStore:  # simulates a vector-store bug / misconfiguration that returns everything
        def similarity_search(self, query, k, filter):
            return all_chunks[:k]

    leaky = PermissionAwareRetriever(LeakyStore(), k=len(all_chunks))
    with pytest.raises(PermissionError):
        leaky.retrieve("salary", people["alice"])


# ---- ingestion refuses to guess permissions ----
def test_every_chunk_is_tagged_with_tenant_and_department(all_chunks):
    assert {c.metadata["tenant"] for c in all_chunks} == {"acme", "globex"}
    assert all(c.metadata["department"] and c.metadata["title"] for c in all_chunks)


def test_unknown_department_is_rejected_not_defaulted(tmp_path):
    (tmp_path / "acme").mkdir()
    (tmp_path / "acme" / "x.md").write_text("---\ntitle: X\ndepartment: secret-lab\n---\nbody\n")
    with pytest.raises(ValueError, match="unknown department"):
        load_documents(tmp_path)


def test_missing_front_matter_is_rejected(tmp_path):
    (tmp_path / "acme").mkdir()
    (tmp_path / "acme" / "x.md").write_text("no front matter here")
    with pytest.raises(ValueError, match="front matter"):
        load_documents(tmp_path)
    with pytest.raises(ValueError):
        parse_markdown(tmp_path / "acme" / "x.md")


def test_every_chunk_of_a_long_document_keeps_its_permission_tags(tmp_path):
    (tmp_path / "acme").mkdir()
    body = "\n\n".join(f"Paragraph {i}: " + "confidential compensation detail " * 12 for i in range(12))
    (tmp_path / "acme" / "long.md").write_text(f"---\ntitle: Long HR Doc\ndepartment: hr\n---\n{body}\n")
    chunks = load_documents(tmp_path)
    assert len(chunks) > 3                                         # it really was split
    assert {(c.metadata["tenant"], c.metadata["department"]) for c in chunks} == {("acme", "hr")}
    assert len({c.metadata["chunk"] for c in chunks}) == len(chunks)  # unique chunk ids, so nothing is overwritten
