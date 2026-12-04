import base64
import json
import time

import jwt

from app.security import (ROLE_DEPARTMENTS, Principal, create_token, hash_password, read_token, verify_password)

SECRET = "s" * 40


def test_password_round_trip_and_salting():
    a, b = hash_password("correct horse"), hash_password("correct horse")
    assert a != b                                  # random salt: equal passwords do not share a hash
    assert verify_password("correct horse", a) and not verify_password("wrong", a)
    assert "correct horse" not in a


def test_verify_password_handles_missing_or_corrupt_hashes():
    assert verify_password("x", None) is False
    assert verify_password("x", "not-a-valid-hash") is False


def test_token_round_trip():
    assert read_token(create_token("a@b.test", SECRET), SECRET) == "a@b.test"


def test_token_signed_with_another_secret_is_rejected():
    assert read_token(create_token("a@b.test", "other-secret-" + "x" * 30), SECRET) is None


def test_expired_token_is_rejected():
    old = jwt.encode({"sub": "a@b.test", "iat": int(time.time()) - 100, "exp": int(time.time()) - 10}, SECRET, "HS256")
    assert read_token(old, SECRET) is None


def test_alg_none_forgery_is_rejected():
    b64 = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=").decode()
    forged = f"{b64({'alg': 'none', 'typ': 'JWT'})}.{b64({'sub': 'ada@acme.test', 'exp': int(time.time()) + 999})}."
    assert read_token(forged, SECRET) is None


def test_unknown_role_has_no_departments():
    assert Principal("a@b.test", "A", "acme", "contractor").departments == ()


def test_role_map_is_least_privilege():
    assert "hr" not in ROLE_DEPARTMENTS["employee"] and "finance" not in ROLE_DEPARTMENTS["employee"]
    assert "finance" not in ROLE_DEPARTMENTS["hr"] and "hr" not in ROLE_DEPARTMENTS["finance"]
