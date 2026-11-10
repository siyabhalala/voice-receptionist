"""Applies Stage 1 Bearer authentication to the webhook router.

Why a custom route class and not a ``Depends(...)`` dependency: FastAPI reads
and JSON-parses the request body BEFORE it runs dependencies, so a dependency
would let a malformed body return 422 to an unauthenticated caller. The
architecture requires authenticating before the body is touched
(system_architecture.md section 6.5). ``BearerAuthRoute`` wraps the route
handler, so the check runs on the raw request first. A rejected request never
reaches body parsing, schema validation or event handling.

Any route added to a router that uses this class is protected automatically.
"""

import logging
from collections.abc import Callable, Coroutine
from typing import Any

from fastapi import Request, Response
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute

from app.core.config import SERVICE_NAME, get_settings
from app.core.security import AuthResult, authenticate_bearer

logger = logging.getLogger(__name__)


def _unauthorized() -> JSONResponse:
    # One generic response for every failure (missing, malformed, wrong token,
    # server not configured), so a caller learns nothing about which it was.
    return JSONResponse(
        status_code=401,
        content={"error": "unauthorized", "service": SERVICE_NAME},
        headers={"WWW-Authenticate": "Bearer"},
    )


def _log_rejection(result: AuthResult) -> None:
    # Only a fixed reason string is logged: never the Authorization header,
    # the supplied token or the configured secret.
    if result is AuthResult.NOT_CONFIGURED:
        logger.error(
            "Webhook authentication is not configured (VAPI_WEBHOOK_SECRET is "
            "unset or blank); rejecting the request"
        )
    else:
        logger.warning("Webhook authentication failed: %s", result.value)


class BearerAuthRoute(APIRoute):
    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        route_handler = super().get_route_handler()

        async def authenticated_handler(request: Request) -> Response:
            result = authenticate_bearer(
                request.headers.getlist("authorization"),
                get_settings().vapi_webhook_secret,
            )
            if result is not AuthResult.OK:
                _log_rejection(result)
                return _unauthorized()
            return await route_handler(request)

        return authenticated_handler
