from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.api.routes import health, webhooks
from app.core.config import SERVICE_NAME, get_settings
from app.core.logging import configure_logging


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)

    app = FastAPI(title="Anderson Growth Partners - Voice Receptionist", version="0.1.0")
    app.include_router(health.router)
    app.include_router(webhooks.router)

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(request: Request, exc: RequestValidationError):
        # Deliberately omit the submitted input: it may contain caller data.
        errors = [
            {"loc": [str(p) for p in e["loc"]], "msg": e["msg"]} for e in exc.errors()
        ]
        return JSONResponse(
            status_code=422,
            content={"error": "validation_error", "service": SERVICE_NAME, "detail": errors},
        )

    return app


app = create_app()
