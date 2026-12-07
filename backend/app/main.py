"""FastAPI application entry point."""

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.v1 import api_router
from app.core.config import settings
from app.services.auth_service import AuthError


def create_app() -> FastAPI:
    """Build the FastAPI app."""
    app = FastAPI(
        title="Global Investment & Security API",
        version="0.1.0",
        description="Watch and analyse stocks. Read-only: no trading or brokerage features.",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.CORS_ORIGINS,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
    )

    @app.exception_handler(AuthError)
    async def _auth_error_handler(_: Request, exc: AuthError) -> JSONResponse:
        """Turn service-level auth errors into {"detail": ...} responses."""
        headers = dict(exc.headers)
        if exc.status_code == 401:
            headers.setdefault("WWW-Authenticate", "Bearer")
        return JSONResponse({"detail": exc.detail}, status_code=exc.status_code, headers=headers)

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

    @app.get("/health", tags=["health"])
    async def health() -> dict[str, str]:
        """Liveness check."""
        return {"status": "ok"}

    app.include_router(api_router, prefix="/api/v1")
    return app


app = create_app()
