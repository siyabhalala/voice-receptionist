"""Unit tests for app.core.security. All credentials are SYNTHETIC."""

import hmac

import pytest
from pydantic import SecretStr

from app.core import security
from app.core.security import AuthResult, authenticate_bearer

SECRET = SecretStr("synthetic-unit-test-secret")


def check(header, secret=SECRET):
    values = [] if header is None else [header]
    return authenticate_bearer(values, secret)


def test_correct_token_is_ok():
    assert check("Bearer synthetic-unit-test-secret") is AuthResult.OK


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        (None, AuthResult.MISSING),
        ("", AuthResult.MALFORMED),
        ("Bearer", AuthResult.MALFORMED),
        ("Bearer ", AuthResult.MALFORMED),
        ("Basic abc", AuthResult.MALFORMED),
        ("Bearer a b", AuthResult.MALFORMED),
        ("Bearer wrong", AuthResult.INVALID),
    ],
)
def test_classification(header, expected):
    assert check(header) is expected


def test_several_authorization_headers_are_malformed():
    both = ["Bearer synthetic-unit-test-secret"] * 2
    assert authenticate_bearer(both, SECRET) is AuthResult.MALFORMED


@pytest.mark.parametrize("secret", [None, SecretStr(""), SecretStr("  \t ")])
@pytest.mark.parametrize("header", [None, "", "Bearer ", "Bearer x", "Bearer  "])
def test_unconfigured_secret_is_never_ok(secret, header):
    assert check(header, secret) is not AuthResult.OK


def test_well_formed_token_with_unconfigured_secret_is_not_configured():
    assert check("Bearer x", None) is AuthResult.NOT_CONFIGURED
    assert check("Bearer x", SecretStr("")) is AuthResult.NOT_CONFIGURED


def test_comparison_uses_hmac_compare_digest_on_bytes(monkeypatch):
    calls = []
    real = hmac.compare_digest

    def recording(a, b):
        calls.append((a, b))
        return real(a, b)

    monkeypatch.setattr(security.hmac, "compare_digest", recording)
    assert check("Bearer synthetic-unit-test-secret") is AuthResult.OK
    assert calls == [(b"synthetic-unit-test-secret", b"synthetic-unit-test-secret")]


@pytest.mark.parametrize(
    "header", [None, "", "Bearer", "Bearer ", "Basic abc"], ids=repr
)
def test_no_comparison_is_attempted_for_bad_headers(monkeypatch, header):
    calls = []
    monkeypatch.setattr(security.hmac, "compare_digest", lambda a, b: calls.append(1))
    check(header)
    assert calls == []


def test_no_comparison_is_attempted_when_secret_is_unconfigured(monkeypatch):
    calls = []
    monkeypatch.setattr(security.hmac, "compare_digest", lambda a, b: calls.append(1))
    check("Bearer x", None)
    check("Bearer x", SecretStr(""))
    assert calls == []


def test_non_ascii_values_do_not_raise():
    # str compare_digest() would raise TypeError here.
    assert check("Bearer caf\u00e9") is AuthResult.INVALID
    unicode_secret = SecretStr("s\u00e9cret-\u00fcn\u00efcode")
    assert check("Bearer s\u00e9cret-\u00fcn\u00efcode", unicode_secret) is AuthResult.OK
    assert check("Bearer s\u00e9cret-un\u00efcode", unicode_secret) is AuthResult.INVALID


def test_unusual_input_is_rejected_without_raising():
    assert check("Bearer \ud800") is AuthResult.INVALID  # lone surrogate
    assert check("Bearer " + "x" * 100_000) is AuthResult.INVALID


def test_results_are_safe_to_log():
    # The enum values are fixed strings; none can hold a credential.
    assert {r.value for r in AuthResult} == {
        "ok",
        "missing_credentials",
        "malformed_credentials",
        "server_secret_not_configured",
        "invalid_token",
    }
