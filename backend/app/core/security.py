"""Webhook authentication, Stage 1: Bearer token.

Exactly one authentication mode is active: a shared secret sent as
``Authorization: Bearer <token>``. There is no HMAC and no fallback to any
other mode (decision D-06).

This module is framework-free: it decides, it does not build HTTP responses.
``app/api/webhook_auth.py`` applies it to the webhook router.

What this does NOT provide: request-body integrity (that relies on HTTPS),
replay protection, or deduplication. A captured request carrying a valid
token is accepted again.

Rule for the whole module: never log, return or raise the supplied header, the
supplied token or the configured secret. Callers get an AuthResult only.
"""

import hmac
from collections.abc import Sequence
from enum import Enum

from pydantic import SecretStr


class AuthResult(Enum):
    """Outcome of a check. The value is a fixed string that is safe to log."""

    OK = "ok"
    MISSING = "missing_credentials"
    MALFORMED = "malformed_credentials"
    NOT_CONFIGURED = "server_secret_not_configured"
    INVALID = "invalid_token"


def _parse_bearer(header_value: str) -> str | None:
    """Return the token from ``Bearer <token>``, or None if malformed.

    The scheme name is case-insensitive (RFC 9110). The token must be present
    and must not contain whitespace, so ``Bearer``, ``Bearer `` and
    ``Bearer a b`` are all malformed.
    """
    scheme, separator, token = header_value.partition(" ")
    if not separator or scheme.lower() != "bearer":
        return None
    if not token or any(ch.isspace() for ch in token):
        return None
    return token


def _configured_secret(secret: SecretStr | None) -> str | None:
    """Return the usable secret, or None if it is unset, empty or blank.

    A blank secret must count as "not configured". Otherwise comparing an
    empty configured value with an empty supplied token would succeed.
    """
    if secret is None:
        return None
    value = secret.get_secret_value()
    if not value.strip():
        return None
    return value


def _to_bytes(value: str) -> bytes:
    # compare_digest() raises TypeError for str containing non-ASCII
    # characters, and HTTP header text can contain them. Comparing UTF-8 bytes
    # avoids that crash. "surrogatepass" keeps the encoding lossless, so two
    # different strings can never encode to the same bytes.
    return value.encode("utf-8", "surrogatepass")


def authenticate_bearer(
    authorization_values: Sequence[str],
    expected_secret: SecretStr | None,
) -> AuthResult:
    """Check Authorization header value(s) against the configured secret.

    Steps, in order: read the header, validate its format, confirm the
    server-side secret exists, then compare in constant time. Every result
    other than OK must be answered with HTTP 401 and no processing.

    ``authorization_values`` is every Authorization header on the request.
    Exactly one is accepted; several are ambiguous, so they are rejected.
    """
    if not authorization_values:
        return AuthResult.MISSING
    if len(authorization_values) != 1:
        return AuthResult.MALFORMED

    supplied = _parse_bearer(authorization_values[0])
    if supplied is None:
        return AuthResult.MALFORMED

    expected = _configured_secret(expected_secret)
    if expected is None:
        return AuthResult.NOT_CONFIGURED

    # Constant-time comparison: an ordinary == stops at the first differing
    # character, so response timing could reveal how much of a guess was right.
    if hmac.compare_digest(_to_bytes(supplied), _to_bytes(expected)):
        return AuthResult.OK
    return AuthResult.INVALID
