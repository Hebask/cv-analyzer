from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api.routes.analyze import router as analyze_router
from app.api.routes.cv import router as cv_router
from app.api.routes.health import router as health_router
from app.core.config import settings
from app.core.db import close_client
from app.core.security import CVWriteProtection


@asynccontextmanager
async def _lifespan(_app: FastAPI) -> AsyncIterator[None]:
    try:
        yield
    finally:
        close_client()


def create_app() -> FastAPI:
    api = FastAPI(title="CV Analyzer API", lifespan=_lifespan)

    @api.exception_handler(RequestValidationError)
    async def invalid_request(_request: Request, error: RequestValidationError) -> JSONResponse:
        details = [
            {"loc": item["loc"], "type": item["type"], "msg": "Invalid or missing field."}
            for item in error.errors()
        ]
        return JSONResponse({"detail": details}, status_code=422)

    api.include_router(health_router)
    api.include_router(cv_router)
    api.include_router(analyze_router)
    api.mount(
        "/ui", StaticFiles(directory=Path(__file__).with_name("static"), html=True), name="ui"
    )
    api.add_middleware(CVWriteProtection)
    api.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type", "X-API-Key"],
    )
    return api


app = create_app()
