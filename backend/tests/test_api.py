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
    assert "password" not in r.text.lower()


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
