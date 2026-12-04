import json
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from app.embeddings import HashingEmbeddings
from app.main import create_app
from fakes import Calls, make_chains

PW = "test-password-123"


@pytest.fixture
def make_client(settings):
    def factory(**overrides):
        app = create_app(replace(settings, **overrides), chains=make_chains(Calls()), embeddings=HashingEmbeddings())
        return TestClient(app)
    return factory


@pytest.fixture
def client(make_client):
    return make_client()


def login(client, email, password=PW):
    return client.post("/api/auth/login", json={"email": email, "password": password})


def ask(client, question="How many days of paid time off do I get?"):
    r = client.post("/api/chat", json={"question": question})
    events = [json.loads(line[6:]) for line in r.text.splitlines() if line.startswith("data: ")]
    return r, events


def test_refuses_to_start_without_a_strong_jwt_secret(settings):
    with pytest.raises(RuntimeError, match="JWT_SECRET"):
        create_app(replace(settings, jwt_secret="short"), chains=make_chains(Calls()), embeddings=HashingEmbeddings())


def test_login_sets_an_httponly_cookie_and_never_returns_the_hash(client):
    r = login(client, "alice@acme.test")
    assert r.status_code == 200 and r.json()["user"]["role"] == "employee"
    assert r.json()["user"]["departments"] == ["general", "engineering"] and r.json()["user"]["canAudit"] is False
    assert "httponly" in r.headers["set-cookie"].lower() and "samesite=lax" in r.headers["set-cookie"].lower()
    assert "password_hash" not in r.text.lower()


def test_wrong_password_and_unknown_email_look_identical(client):
    a = login(client, "alice@acme.test", "wrong-password")
    b = login(client, "nobody@acme.test", "wrong-password")
    assert a.status_code == b.status_code == 401 and a.json() == b.json()


def test_email_is_case_insensitive(client):
    assert login(client, "ALICE@Acme.Test").status_code == 200


def test_repeated_failures_lock_the_account_for_a_while(client):
    for _ in range(10):
        login(client, "alice@acme.test", "nope-nope")
    assert login(client, "alice@acme.test").status_code == 429          # even the right password
    assert login(client, "hannah@acme.test").status_code == 200         # other accounts unaffected


def test_endpoints_require_sign_in(client):
    assert client.get("/api/auth/me").status_code == 401
    assert client.post("/api/chat", json={"question": "How many PTO days?"}).status_code == 401
    assert client.get("/api/audit").status_code == 401


def test_a_tampered_cookie_is_rejected(client):
    login(client, "alice@acme.test")
    good = client.cookies.get("cl_token")
    client.cookies.clear()                       # replace the cookie, don't add a second one next to it
    client.cookies.set("cl_token", good[:-4] + "AAAA")
    assert client.get("/api/auth/me").status_code == 401


def test_logout_clears_the_session(client):
    login(client, "alice@acme.test")
    assert client.get("/api/auth/me").status_code == 200
    client.post("/api/auth/logout")
    assert client.get("/api/auth/me").status_code == 401


def test_chat_streams_steps_then_a_final_answer_with_citations(client):
    login(client, "alice@acme.test")
    r, events = ask(client)
    assert r.headers["content-type"].startswith("text/event-stream") and r.headers["cache-control"] == "no-store"
    assert [e["type"] for e in events][0] == "start" and events[-1]["type"] == "final"
    assert events[-1]["outcome"] == "answered" and events[-1]["citations"][0]["department"] == "general"


def test_question_length_is_validated(client):
    login(client, "alice@acme.test")
    assert client.post("/api/chat", json={"question": "hi"}).status_code == 422
    assert client.post("/api/chat", json={"question": "x" * 501}).status_code == 422


def test_hourly_question_limit(make_client):
    client = make_client(rate_limit_per_hour=2)
    login(client, "alice@acme.test")
    assert ask(client)[0].status_code == 200 and ask(client)[0].status_code == 200
    assert client.post("/api/chat", json={"question": "One more question"}).status_code == 429


def test_only_admins_can_read_the_audit_log(client):
    login(client, "alice@acme.test")
    assert client.get("/api/audit").status_code == 403
    client.post("/api/auth/logout")
    login(client, "hannah@acme.test")        # HR is not an audit role either
    assert client.get("/api/audit").status_code == 403


def test_company_admin_can_upload_and_revoke_tenant_scoped_documents(make_client, tmp_path):
    client = make_client(data_dir=tmp_path / "documents", chroma_dir=tmp_path / "chroma")
    login(client, "ada@acme.test")
    payload = {
        "title": "Restricted Project Notes",
        "department": "hr",
        "content": "Project Quartz has a confidential onboarding process.",
    }

    created = client.post("/api/documents", json=payload)
    assert created.status_code == 201
    document = created.json()
    assert client.get("/api/documents").json()["documents"] == [document]
    _, admin_events = ask(client, "Tell me about Project Quartz confidential onboarding")
    assert admin_events[-1]["citations"][0]["title"] == payload["title"]
    saved_file = tmp_path / "uploads" / "acme" / f"{document['id']}.md"
    assert saved_file.is_file()

    client.post("/api/auth/logout")
    login(client, "grace@globex.test")
    assert client.get("/api/documents").json()["documents"] == []
    assert client.delete(f"/api/documents/{document['id']}").status_code == 404

    client.post("/api/auth/logout")
    login(client, "alice@acme.test")
    assert client.get("/api/documents").status_code == 403
    assert client.delete(f"/api/documents/{document['id']}").status_code == 403
    _, events = ask(client, "Tell me about Project Quartz confidential onboarding")
    assert all("Restricted Project Notes" not in json.dumps(event) for event in events)

    client.post("/api/auth/logout")
    login(client, "ada@acme.test")
    assert client.delete(f"/api/documents/{document['id']}").status_code == 204
    assert not saved_file.exists()
    assert client.get("/api/documents").json()["documents"] == []
    assert client.delete(f"/api/documents/{document['id']}").status_code == 404
    _, events_after_removal = ask(client, "Tell me about Project Quartz confidential onboarding")
    assert events_after_removal[-1]["outcome"] == "no_answer"


def test_document_upload_rejects_invalid_departments_and_oversized_content(make_client, tmp_path):
    client = make_client(data_dir=tmp_path / "documents", chroma_dir=tmp_path / "chroma")
    login(client, "ada@acme.test")
    payload = {"title": "Policy", "department": "unknown", "content": "text"}
    assert client.post("/api/documents", json=payload).status_code == 422
    payload["department"] = "general"
    payload["content"] = "x" * 200_001
    assert client.post("/api/documents", json=payload).status_code in {413, 422}
    assert client.get("/api/documents").json()["documents"] == []


def test_company_admin_can_create_tenant_users_with_temporary_passwords(make_client):
    client = make_client()
    login(client, "ada@acme.test")
    response = client.post("/api/users", json={
        "name": "New Employee",
        "email": "new.employee@acme.test",
        "role": "employee",
    })
    assert response.status_code == 201
    result = response.json()
    assert result["user"] == {
        "email": "new.employee@acme.test",
        "name": "New Employee",
        "tenant": "acme",
        "role": "employee",
        "departments": ["general", "engineering"],
        "canAudit": False,
        "mustChangePassword": True,
    }
    temporary_password = result["temporaryPassword"]
    assert len(temporary_password) >= 16
    assert "temporaryPassword" not in client.get("/api/users").text
    assert client.post("/api/users", json={
        "name": "Duplicate",
        "email": "NEW.EMPLOYEE@acme.test",
        "role": "employee",
    }).status_code == 409

    client.post("/api/auth/logout")
    login_response = login(client, "new.employee@acme.test", temporary_password)
    assert login_response.status_code == 200
    assert login_response.json()["user"]["mustChangePassword"] is True
    old_token = client.cookies.get("cl_token")
    assert client.post("/api/chat", json={"question": "Can I read my policies?"}).status_code == 403
    assert client.post("/api/auth/change-password", json={
        "current_password": temporary_password,
        "new_password": "my-new-secure-password",
    }).status_code == 200
    new_token = client.cookies.get("cl_token")
    client.cookies.clear()
    client.cookies.set("cl_token", old_token)
    assert client.get("/api/auth/me").status_code == 401
    client.cookies.clear()
    client.cookies.set("cl_token", new_token)
    assert client.get("/api/auth/me").json()["user"]["mustChangePassword"] is False
    client.post("/api/auth/logout")
    assert login(client, "new.employee@acme.test", temporary_password).status_code == 401
    assert login(client, "new.employee@acme.test", "my-new-secure-password").status_code == 200


def test_users_are_tenant_scoped_and_only_admins_can_create_them(make_client):
    client = make_client()
    login(client, "ada@acme.test")
    created = client.post("/api/users", json={
        "name": "Acme HR",
        "email": "new.hr@acme.test",
        "role": "hr",
    })
    assert created.status_code == 201
    client.post("/api/auth/logout")

    login(client, "grace@globex.test")
    users = client.get("/api/users").json()["users"]
    assert all(user["tenant"] == "globex" for user in users)
    assert "new.hr@acme.test" not in {user["email"] for user in users}
    assert client.post("/api/users", json={
        "name": "Nope",
        "email": "nope@globex.test",
        "role": "admin",
    }).status_code == 201
    client.post("/api/auth/logout")

    login(client, "gary@globex.test")
    assert client.get("/api/users").status_code == 403
    assert client.post("/api/users", json={
        "name": "Nope",
        "email": "other@globex.test",
        "role": "admin",
    }).status_code == 403


def test_audit_log_is_scoped_to_the_admins_own_company(make_client):
    client = make_client()
    login(client, "alice@acme.test"); ask(client, "Acme question about PTO days"); client.post("/api/auth/logout")
    login(client, "gary@globex.test"); ask(client, "Globex question about PTO days"); client.post("/api/auth/logout")

    login(client, "ada@acme.test")
    acme = client.get("/api/audit").json()["entries"]
    assert [e["question"] for e in acme] == ["Acme question about PTO days"]
    client.post("/api/auth/logout")

    login(client, "grace@globex.test")
    globex = client.get("/api/audit").json()["entries"]
    assert [e["question"] for e in globex] == ["Globex question about PTO days"]


def test_every_response_is_marked_no_store(client):
    assert client.get("/api/health").headers["cache-control"] == "no-store"
