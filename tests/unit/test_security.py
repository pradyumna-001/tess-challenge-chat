"""Unit tests for app.core.security (JWT + bcrypt).

No database required — these test the pure security utilities:
password hashing/verification and access-token create/decode/reject.
"""

from datetime import timedelta

import pytest

from app.core.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)


def test_hash_password_roundtrip():
    hashed = hash_password("secret-password")
    assert verify_password("secret-password", hashed)
    assert not verify_password("wrong-password", hashed)


def test_create_and_decode_token():
    token = create_access_token({"sub": "user-123"})
    payload = decode_access_token(token)
    assert payload is not None
    assert payload["sub"] == "user-123"
    assert "exp" in payload


def test_tampered_token_rejected():
    token = create_access_token({"sub": "user-123"})
    tampered = token[:-5] + "XXXXX"
    assert decode_access_token(tampered) is None


def test_expired_token_rejected():
    token = create_access_token(
        {"sub": "user-123"}, expires_delta=timedelta(seconds=-1)
    )
    assert decode_access_token(token) is None


@pytest.mark.parametrize("bad_token", ["not.a.valid.token", "", "garbage"])
def test_decode_malformed_token_returns_none(bad_token):
    assert decode_access_token(bad_token) is None
