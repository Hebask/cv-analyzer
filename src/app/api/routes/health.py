import logging

from fastapi import APIRouter, Response
from pymongo.errors import PyMongoError

from app.core.db import get_db

router = APIRouter(tags=["health"])
logger = logging.getLogger(__name__)


@router.get("/live")
def live() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/health", responses={503: {"description": "MongoDB is unavailable"}})
def health(response: Response) -> dict[str, str]:
    try:
        get_db().command("ping")
    except PyMongoError:
        logger.warning("cv_database_unavailable")
        response.status_code = 503
        return {"status": "error", "mongo": "unavailable"}
    return {"status": "ok", "mongo": "connected"}
