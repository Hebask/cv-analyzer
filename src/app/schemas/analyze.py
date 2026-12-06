import json
from typing import Any

from pydantic import BaseModel, field_validator

from app.schemas.cv_analysis_schema import CVAnalysis

MAX_REQUIREMENTS_BYTES = 12_000


class AnalyzeRequest(BaseModel):
    cv_id: str
    requirements: dict[str, Any] | None = None

    @field_validator("requirements")
    @classmethod
    def validate_requirements(cls, value: dict[str, Any] | None) -> dict[str, Any] | None:
        if value is None:
            return value

        try:
            size = len(json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8"))
        except (ValueError, UnicodeError, RecursionError):
            raise ValueError("Requirements must contain valid JSON.") from None
        if size > MAX_REQUIREMENTS_BYTES:
            raise ValueError(f"Requirements must fit in {MAX_REQUIREMENTS_BYTES:,} UTF-8 bytes.")
        return value


class AnalyzeResponse(BaseModel):
    analysis_id: str
    cv_id: str
    overall_score: int
    analysis: CVAnalysis
