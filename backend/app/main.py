"""FastAPI application entry point."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.v1 import api_router
from app.core.config import settings
from app.core.errors import AppError
from app.core.observability import init_sentry, setup_logging
from app.providers.errors import (
    ProviderError,
    ProviderNotConfigured,
    ProviderRateLimited,
    SymbolNotFound,
)
from app.providers.http import close_http_clients

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    """Close shared provider HTTP clients on shutdown."""
    yield
    await close_http_clients()


def create_app() -> FastAPI:
    """Build the FastAPI app."""
    if settings.ENV != "test":
        setup_logging("api")
        init_sentry("api")
    app = FastAPI(
        title="Global Investment & Security API",
        version="0.1.0",
        description="Watch and analyse stocks. Read-only: no trading or brokerage features.",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.CORS_ORIGINS,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
    )

    @app.middleware("http")
    async def _bot_user_prefs(request: Request, call_next):  # type: ignore[no-untyped-def]
        """Internal bot routes: tell the bot the user's language and timezone, also on errors."""
        response = await call_next(request)
        prefs = getattr(request.state, "bot_user_prefs", None)
        if prefs is not None:
            response.headers["X-User-Language"], response.headers["X-User-Timezone"] = prefs
        return response

    @app.exception_handler(AppError)
    async def _app_error_handler(_: Request, exc: AppError) -> JSONResponse:
        """Turn service-level errors (AppError, AuthError) into {"detail": ...} responses."""
        headers = dict(exc.headers)
        if exc.status_code == 401:
            headers.setdefault("WWW-Authenticate", "Bearer")
        body = {"detail": exc.detail} | ({"code": exc.code} if exc.code else {})
        return JSONResponse(body, status_code=exc.status_code, headers=headers)

    @app.exception_handler(RequestValidationError)
    async def _validation_error_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
        """Keep {"detail": "<string>"} for 422s too; field details go in "errors"."""
        errors = [
            {"loc": [str(part) for part in err.get("loc", ())], "msg": err.get("msg", "")}
            for err in exc.errors()
        ]
        detail = "; ".join(
            f"{'.'.join(e['loc'][1:]) or 'body'}: {e['msg']}" for e in errors
        ) or "Invalid request"
        return JSONResponse({"detail": detail, "errors": errors}, status_code=422)

    # Market data errors. Provider messages and bodies are logged, never sent to clients.
    @app.exception_handler(SymbolNotFound)
    async def _symbol_not_found(_: Request, exc: SymbolNotFound) -> JSONResponse:
        return JSONResponse({"detail": "Symbol not found", "code": "symbol_not_found"}, status_code=404)

    @app.exception_handler(ProviderNotConfigured)
    async def _not_configured(_: Request, exc: ProviderNotConfigured) -> JSONResponse:
        return JSONResponse({"detail": "Market data provider not configured"}, status_code=503)

    @app.exception_handler(ProviderRateLimited)
    async def _rate_limited(_: Request, exc: ProviderRateLimited) -> JSONResponse:
        return JSONResponse(
            {"detail": "Market data is busy right now. Try again shortly."},
            status_code=503,
            headers={"Retry-After": str(exc.retry_after)},
        )

    @app.exception_handler(ProviderError)
    async def _provider_error(_: Request, exc: ProviderError) -> JSONResponse:
        logger.warning("market data provider error: %s", exc)
        return JSONResponse({"detail": "Market data provider unavailable"}, status_code=503)

    @app.get("/health", tags=["health"])
    async def health() -> dict[str, str]:
        """Liveness check."""
        return {"status": "ok"}

    app.include_router(api_router, prefix="/api/v1")
    return app


app = create_app()
