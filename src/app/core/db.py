from datetime import UTC, datetime, timedelta
from threading import RLock
from typing import Any

from pymongo import MongoClient
from pymongo.database import Database

from app.core.config import settings

Document = dict[str, Any]

_client: MongoClient[Document] | None = None
_indexed_database: str | None = None
_lock = RLock()


def get_client() -> MongoClient[Document]:
    global _client
    with _lock:
        if _client is None:
            _client = MongoClient(
                settings.MONGO_URI.get_secret_value(),
                tz_aware=True,
                connect=False,
                serverSelectionTimeoutMS=settings.MONGO_TIMEOUT_MS,
                timeoutMS=settings.MONGO_TIMEOUT_MS,
            )
        return _client


def get_db() -> Database[Document]:
    global _indexed_database
    with _lock:
        database = get_client()[settings.DB_NAME]
        if _indexed_database != settings.DB_NAME:
            for collection in ("cv_uploads", "cv_analyses"):
                database[collection].create_index("expires_at", expireAfterSeconds=0)
            _indexed_database = settings.DB_NAME
        return database


def close_client() -> None:
    global _client, _indexed_database
    with _lock:
        if _client is not None:
            _client.close()
        _client = None
        _indexed_database = None


def retention_deadline() -> datetime:
    return datetime.now(UTC) + timedelta(hours=settings.RETENTION_HOURS)
