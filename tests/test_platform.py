from datetime import UTC, datetime, timedelta
from secrets import token_hex
from unittest.mock import MagicMock, Mock

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr, ValidationError
from pymongo.errors import OperationFailure, ServerSelectionTimeoutError

from app import main
from app.api.routes import health
from app.core import db
from app.core.config import Settings, settings


def _configure_key(monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    key = token_hex(24)
    monkeypatch.setattr(settings, "CV_ANALYZER_API_KEY", SecretStr(key))
    return {"X-API-Key": key}


def test_settings_require_an_explicit_strong_key_and_loopback_origins() -> None:
    with pytest.raises(ValidationError, match="operator key") as error:
        Settings(_env_file=None, CV_ANALYZER_API_KEY=SecretStr("weak"))
    assert "weak" not in str(error.value)
    with pytest.raises(ValidationError, match="loopback"):
        Settings(_env_file=None, CORS_ORIGINS="http://example.invalid")

    config = Settings(
        _env_file=None,
        CORS_ORIGINS=" http://127.0.0.1:5500 , https://[::1]:8443 ",
    )
    assert config.cors_origins == ["http://127.0.0.1:5500", "https://[::1]:8443"]


def test_mongo_sets_ttl_indexes_once_and_closes_at_shutdown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database = MagicMock()
    uploads, analyses = Mock(), Mock()
    database.__getitem__.side_effect = {"cv_uploads": uploads, "cv_analyses": analyses}.__getitem__
    client = MagicMock()
    client.__getitem__.return_value = database
    constructor = Mock(return_value=client)
    monkeypatch.setattr(db, "MongoClient", constructor)
    monkeypatch.setattr(db, "_client", None)
    monkeypatch.setattr(db, "_indexed_database", None)

    with TestClient(main.create_app()):
        assert db.get_db() is database
        assert db.get_db() is database
        uploads.create_index.assert_called_once_with("expires_at", expireAfterSeconds=0)
        analyses.create_index.assert_called_once_with("expires_at", expireAfterSeconds=0)
        constructor.assert_called_once()
    client.close.assert_called_once()
    assert db._client is None


def test_failed_ttl_indexes_are_retried_before_database_is_available(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database = MagicMock()
    client = MagicMock()
    client.__getitem__.return_value = database
    index = database.__getitem__.return_value.create_index
    index.side_effect = [OperationFailure("first attempt"), None, None]
    monkeypatch.setattr(db, "_client", client)
    monkeypatch.setattr(db, "_indexed_database", None)

    with pytest.raises(OperationFailure):
        db.get_db()
    assert db._indexed_database is None
    assert db.get_db() is database
    assert index.call_count == 3


def test_retention_deadline_uses_utc_and_the_configured_hours(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "RETENTION_HOURS", 2)
    before = datetime.now(UTC) + timedelta(hours=2)
    deadline = db.retention_deadline()
    assert before <= deadline <= datetime.now(UTC) + timedelta(hours=2)
    assert deadline.tzinfo is UTC


def test_health_preserves_success_and_hides_database_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database = Mock()
    database.command.side_effect = [None, ServerSelectionTimeoutError("host details")]
    getter = Mock(return_value=database)
    monkeypatch.setattr(health, "get_db", getter)
    client = TestClient(main.create_app())

    assert client.get("/live").json() == {"status": "ok"}
    getter.assert_not_called()
    assert client.get("/health").json() == {"status": "ok", "mongo": "connected"}
    unavailable = client.get("/health")
    assert unavailable.status_code == 503
    assert unavailable.json() == {"status": "error", "mongo": "unavailable"}
    assert "host details" not in unavailable.text


def test_static_ui_and_loopback_cors() -> None:
    with TestClient(main.create_app()) as client:
        assert client.get("/ui/").status_code == 200
        assert client.get("/ui/styles.css").status_code == 200
        headers = {
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "X-API-Key, Content-Type",
        }
        allowed = client.options(
            "/cv/upload", headers={**headers, "Origin": "http://localhost:5500"}
        )
        denied = client.options(
            "/cv/upload", headers={**headers, "Origin": "https://example.invalid"}
        )

    assert allowed.status_code == 200
    assert allowed.headers["access-control-allow-origin"] == "http://localhost:5500"
    assert "access-control-allow-credentials" not in allowed.headers
    assert denied.status_code == 400
    assert "access-control-allow-origin" not in denied.headers


def test_protected_requests_fail_closed_before_body_validation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "CV_ANALYZER_API_KEY", None)
    client = TestClient(main.create_app())
    assert client.post("/cv/upload", content="not a multipart form").status_code == 503

    configured = _configure_key(monkeypatch)
    for path in ("/cv/upload", "/cv/analyze", "/cv/upload/"):
        missing = client.post(path, content="not a CV")
        assert missing.status_code == 401
        assert configured["X-API-Key"] not in missing.text


def test_analysis_validation_does_not_echo_input(monkeypatch: pytest.MonkeyPatch) -> None:
    headers = _configure_key(monkeypatch)
    response = TestClient(main.create_app()).post(
        "/cv/analyze", json={"cv_id": {"private": "synthetic body marker"}}, headers=headers
    )
    assert response.status_code == 422
    assert response.headers["cache-control"] == "no-store"
    assert "synthetic body marker" not in response.text


def test_analysis_body_limit_applies_to_declared_and_streamed_sizes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    headers = {**_configure_key(monkeypatch), "Content-Type": "application/json"}
    client = TestClient(main.create_app())

    oversized = b"x" * (32 * 1024 + 1)
    declared = client.post("/cv/analyze", content=oversized, headers=headers)
    streamed = client.post("/cv/analyze", content=iter([oversized]), headers=headers)
    assert declared.status_code == streamed.status_code == 413


def test_rate_limit_handles_excess_requests_and_leaves_liveness_available(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "RATE_LIMIT_REQUESTS", 1)
    monkeypatch.setattr(settings, "RATE_LIMIT_WINDOW_SECONDS", 30)
    _configure_key(monkeypatch)
    client = TestClient(main.create_app())

    assert client.post("/cv/upload").status_code == 401
    limited = client.post("/cv/analyze")
    assert limited.status_code == 429
    assert 0 < int(limited.headers["retry-after"]) <= 30
    assert client.get("/live").status_code == 200
