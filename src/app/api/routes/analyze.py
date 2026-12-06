from datetime import UTC, datetime

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException
from pymongo.errors import PyMongoError

from app.core.config import settings
from app.core.db import get_db, retention_deadline
from app.core.security import require_api_key
from app.schemas.analyze import AnalyzeRequest, AnalyzeResponse
from app.services.openai_service import AnalysisProviderError, analyze_cv_text

router = APIRouter(prefix="/cv", tags=["cv"])

DEFAULT_REQUIREMENTS = {
    "role": "General",
    "must_have": [],
    "nice_to_have": [],
    "weights": {
        "relevance_to_role": 0.25,
        "skills_match": 0.25,
        "experience_strength": 0.25,
        "education_fit": 0.15,
        "clarity_and_structure": 0.10,
    },
}


@router.post("/analyze", dependencies=[Depends(require_api_key)])
def analyze_cv(req: AnalyzeRequest) -> AnalyzeResponse:
    if not ObjectId.is_valid(req.cv_id):
        raise HTTPException(status_code=400, detail="Invalid cv_id.")

    cv_id = ObjectId(req.cv_id)
    try:
        db = get_db()
        doc = db["cv_uploads"].find_one(
            {
                "_id": cv_id,
                "$or": [
                    {"expires_at": {"$exists": False}},
                    {"expires_at": {"$gt": datetime.now(UTC)}},
                ],
            },
        )
    except PyMongoError:
        raise HTTPException(status_code=503, detail="CV storage is unavailable.") from None
    if doc is None:
        raise HTTPException(status_code=404, detail="CV not found.")

    cv_text = doc.get("text")
    if not isinstance(cv_text, str) or len(cv_text) < 50:
        raise HTTPException(status_code=400, detail="Stored CV text is too small.")

    source_expiry = doc.get("expires_at")
    if isinstance(source_expiry, datetime):
        if source_expiry.tzinfo is None:
            source_expiry = source_expiry.replace(tzinfo=UTC)
        if source_expiry <= datetime.now(UTC):
            raise HTTPException(status_code=404, detail="CV not found.")
    elif "expires_at" in doc:
        raise HTTPException(status_code=404, detail="CV not found.")

    requirements = req.requirements or DEFAULT_REQUIREMENTS
    try:
        analysis = analyze_cv_text(
            cv_text=cv_text[: settings.MAX_EXTRACTED_CHARS],
            requirements=requirements,
        )
    except AnalysisProviderError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from None

    expires_at = retention_deadline()
    if isinstance(source_expiry, datetime):
        if source_expiry <= datetime.now(UTC):
            raise HTTPException(status_code=404, detail="CV not found.")
        expires_at = min(source_expiry, expires_at)

    overall_score = analysis.scoring.overall_score
    try:
        inserted = db["cv_analyses"].insert_one(
            {
                "cv_upload_id": cv_id,
                "user_id": doc.get("user_id"),
                "filename": doc.get("filename"),
                "requirements": requirements,
                "analysis_json": analysis.model_dump(),
                "overall_score": overall_score,
                "status": "completed",
                "expires_at": expires_at,
            }
        )
    except PyMongoError:
        raise HTTPException(status_code=503, detail="CV storage is unavailable.") from None

    return AnalyzeResponse(
        analysis_id=str(inserted.inserted_id),
        cv_id=req.cv_id,
        overall_score=overall_score,
        analysis=analysis,
    )
