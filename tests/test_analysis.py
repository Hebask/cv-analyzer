import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock

import httpx
import pytest
from bson import ObjectId
from fastapi import FastAPI
from fastapi.testclient import TestClient
from openai import APITimeoutError, AuthenticationError
from pydantic import SecretStr
from pymongo.errors import ServerSelectionTimeoutError

from app.api.routes import analyze
from app.core.security import require_api_key
from app.services import openai_service


@pytest.fixture
def sample_analysis() -> dict:
    return {
        "candidate": {
            "full_name": "Example Profile",
            "email": "",
            "phone": "",
            "location": "",
            "links": {"linkedin": "", "github": "", "portfolio": ""},
        },
        "summary": {
            "headline": "Example engineer",
            "years_experience": 2,
            "current_title": "Example engineer",
            "core_domain": "Software",
        },
        "skills": {"hard_skills": ["Python"], "soft_skills": [], "tools": [], "languages": []},
        "experience": [],
        "education": [],
        "projects": [],
        "certifications": [],
        "scoring": {
            "overall_score": 60,
            "dimension_scores": {
                "relevance_to_role": 60,
                "skills_match": 60,
                "experience_strength": 60,
                "education_fit": 60,
                "clarity_and_structure": 60,
            },
            "missing_keywords": [],
            "strengths": ["Testing"],
            "gaps": [],
            "recommendations": ["Add project evidence."],
        },
        "meta": {
            "requirements_version": "provider metadata",
            "model": "provider metadata",
            "analysis_timestamp_utc": "provider metadata",
        },
    }


@pytest.fixture
def sdk(monkeypatch, sample_analysis):
    response = SimpleNamespace(
        choices=[
            SimpleNamespace(
                finish_reason="stop",
                message=SimpleNamespace(content=json.dumps(sample_analysis), refusal=None),
            )
        ]
    )
    client_factory = MagicMock()
    client = client_factory.return_value.__enter__.return_value
    client.chat.completions.create.return_value = response
    monkeypatch.setattr(openai_service, "OpenAI", client_factory)
    monkeypatch.setattr(openai_service.settings, "OPENAI_API_KEY", SecretStr("synthetic-sdk-input"))
    return client_factory, client.chat.completions.create, response


@pytest.fixture
def backend(monkeypatch):
    app = FastAPI()
    app.include_router(analyze.router)
    app.dependency_overrides[require_api_key] = lambda: None
    cv_id = ObjectId()
    uploads, analyses = MagicMock(), MagicMock()
    uploads.find_one.return_value = {"_id": cv_id, "text": "Synthetic CV with Python tests. " * 4}
    analyses.insert_one.return_value = SimpleNamespace(inserted_id=ObjectId())
    monkeypatch.setattr(
        analyze,
        "get_db",
        lambda: {"cv_uploads": uploads, "cv_analyses": analyses},
    )
    with TestClient(app) as client:
        yield client, str(cv_id), uploads, analyses


def test_analysis_contract_and_retention_for_legacy_upload(backend, sdk):
    client, cv_id, uploads, analyses = backend
    client_factory, completion, _ = sdk
    response = client.post(
        "/cv/analyze", json={"cv_id": cv_id, "requirements": {"role": "Backend", "weight": 0.5}}
    )

    assert response.status_code == 200
    result = response.json()
    assert set(result) == {"analysis_id", "cv_id", "overall_score", "analysis"}
    assert result["cv_id"] == cv_id
    assert result["overall_score"] == 60
    assert result["analysis"]["candidate"]["full_name"] == "Example Profile"
    assert result["analysis"]["meta"]["model"] == openai_service.settings.DEFAULT_MODEL

    query = uploads.find_one.call_args.args[0]
    assert query["_id"] == ObjectId(cv_id)
    assert query["$or"][0] == {"expires_at": {"$exists": False}}
    assert query["$or"][1]["expires_at"]["$gt"].tzinfo is UTC
    saved = analyses.insert_one.call_args.args[0]
    assert saved["analysis_json"] == result["analysis"]
    assert saved["expires_at"] > datetime.now(UTC)
    assert "text" not in saved

    client_factory.assert_called_once()
    call = completion.call_args.kwargs
    assert call["response_format"]["json_schema"]["strict"] is True
    assert json.loads(call["messages"][1]["content"])["requirements"] == {
        "role": "Backend",
        "weight": 0.5,
    }


def test_analysis_expiry_does_not_extend_upload_retention(backend, sdk):
    client, cv_id, uploads, analyses = backend
    source_expiry = datetime.now(UTC) + timedelta(minutes=3)
    uploads.find_one.return_value["expires_at"] = source_expiry.replace(tzinfo=None)

    assert client.post("/cv/analyze", json={"cv_id": cv_id}).status_code == 200
    assert analyses.insert_one.call_args.args[0]["expires_at"] == source_expiry


def test_invalid_object_id_and_unknown_upload_do_not_call_provider(backend, sdk):
    client, cv_id, uploads, analyses = backend
    uploads.find_one.return_value = None

    assert client.post("/cv/analyze", json={"cv_id": "invalid"}).status_code == 400
    uploads.find_one.assert_not_called()
    assert client.post("/cv/analyze", json={"cv_id": cv_id}).status_code == 404
    sdk[0].assert_not_called()
    analyses.insert_one.assert_not_called()


def test_expired_upload_is_unavailable_before_provider_call(backend, sdk):
    client, cv_id, uploads, analyses = backend
    uploads.find_one.return_value["expires_at"] = datetime.now(UTC) - timedelta(seconds=1)

    assert client.post("/cv/analyze", json={"cv_id": cv_id}).status_code == 404
    sdk[0].assert_not_called()
    analyses.insert_one.assert_not_called()


def test_upload_that_expires_during_inference_is_not_persisted(backend, sdk, monkeypatch):
    client, cv_id, uploads, analyses = backend
    _, _, response = sdk
    expiration = datetime.now(UTC) + timedelta(minutes=5)
    uploads.find_one.return_value["expires_at"] = expiration

    class AdvancingClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return current.astimezone(tz)

    current = expiration - timedelta(minutes=5)
    monkeypatch.setattr(analyze, "datetime", AdvancingClock)
    uploads.find_one.return_value["expires_at"] = AdvancingClock.fromtimestamp(
        expiration.timestamp(), UTC
    )

    def complete(**_kwargs):
        nonlocal current
        current = expiration + timedelta(seconds=1)
        return response

    sdk[1].side_effect = complete
    assert client.post("/cv/analyze", json={"cv_id": cv_id}).status_code == 404
    analyses.insert_one.assert_not_called()


def test_requirements_use_utf8_size_limit(backend, sdk):
    client, cv_id, uploads, analyses = backend
    response = client.post(
        "/cv/analyze", json={"cv_id": cv_id, "requirements": {"role": "é" * 6_001}}
    )

    assert response.status_code == 422
    uploads.find_one.assert_not_called()
    sdk[0].assert_not_called()
    analyses.insert_one.assert_not_called()


def test_missing_provider_configuration_is_lazy(backend, sdk, monkeypatch):
    client, cv_id, _, analyses = backend
    monkeypatch.setattr(openai_service.settings, "OPENAI_API_KEY", SecretStr(""))

    response = client.post("/cv/analyze", json={"cv_id": cv_id})

    assert response.status_code == 503
    assert response.json() == {"detail": "CV analysis provider is unavailable."}
    sdk[0].assert_not_called()
    analyses.insert_one.assert_not_called()


@pytest.mark.parametrize("error_status", [503, 504])
def test_provider_errors_are_sanitized(backend, sdk, error_status):
    client, cv_id, _, analyses = backend
    request = httpx.Request("POST", "https://provider.example/analysis")
    if error_status == 503:
        error = AuthenticationError(
            "upstream-only detail", response=httpx.Response(401, request=request), body=None
        )
    else:
        error = APITimeoutError(request)
    sdk[1].side_effect = error

    response = client.post("/cv/analyze", json={"cv_id": cv_id})

    assert response.status_code == error_status
    assert "upstream-only detail" not in response.text
    assert "provider.example" not in response.text
    analyses.insert_one.assert_not_called()


@pytest.mark.parametrize("bad_score", [-1, 101, "60", True])
def test_provider_response_requires_strict_bounded_scores(backend, sdk, sample_analysis, bad_score):
    client, cv_id, _, analyses = backend
    sample_analysis["scoring"]["overall_score"] = bad_score
    sdk[2].choices[0].message.content = json.dumps(sample_analysis)

    response = client.post("/cv/analyze", json={"cv_id": cv_id})

    assert response.status_code == 502
    assert response.json() == {"detail": "CV analysis provider returned an invalid response."}
    analyses.insert_one.assert_not_called()


def test_incomplete_provider_response_is_not_persisted(backend, sdk):
    client, cv_id, _, analyses = backend
    sdk[2].choices[0].finish_reason = "length"

    assert client.post("/cv/analyze", json={"cv_id": cv_id}).status_code == 502
    analyses.insert_one.assert_not_called()


def test_non_string_provider_content_is_not_persisted(backend, sdk):
    client, cv_id, _, analyses = backend
    sdk[2].choices[0].message.content = 60

    assert client.post("/cv/analyze", json={"cv_id": cv_id}).status_code == 502
    analyses.insert_one.assert_not_called()


@pytest.mark.parametrize("operation", ["find_one", "insert_one"])
def test_database_error_does_not_expose_diagnostics(backend, sdk, operation):
    client, cv_id, uploads, analyses = backend
    collection = uploads if operation == "find_one" else analyses
    getattr(collection, operation).side_effect = ServerSelectionTimeoutError("internal-db-host")

    response = client.post("/cv/analyze", json={"cv_id": cv_id})

    assert response.status_code == 503
    assert response.json() == {"detail": "CV storage is unavailable."}
