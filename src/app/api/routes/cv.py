from collections.abc import Callable, Coroutine
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from fastapi.routing import APIRoute
from pydantic import BaseModel
from pymongo.errors import PyMongoError
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException
from starlette.formparsers import MultiPartException
from starlette.responses import Response
from starlette.types import Message

from app.core.config import settings
from app.core.db import get_db, retention_deadline
from app.core.security import require_api_key
from app.services.ocr_service import (
    ExtractedTextLimitExceeded,
    OCRFailed,
    OCRTimedOut,
    OCRUnavailable,
)
from app.services.pdf_service import (
    InvalidPDF,
    PDFPageLimitExceeded,
    TextSource,
    extract_pdf_text_with_fallback,
)

MULTIPART_OVERHEAD_BYTES = 64 * 1024
UPLOAD_LIMIT_ERROR = "PDF exceeds the upload size limit."


class BoundedUploadRoute(APIRoute):
    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        handler = super().get_route_handler()

        async def handle(request: Request) -> Response:
            limit = settings.MAX_UPLOAD_BYTES + MULTIPART_OVERHEAD_BYTES
            length = request.headers.get("content-length")
            if length is not None:
                try:
                    declared_length = int(length)
                except ValueError:
                    raise HTTPException(400, "Invalid Content-Length.") from None
                if declared_length < 0:
                    raise HTTPException(400, "Invalid Content-Length.")
                if declared_length > limit:
                    raise HTTPException(413, UPLOAD_LIMIT_ERROR)

            received = 0

            async def receive() -> Message:
                nonlocal received
                message = await request.receive()
                if message["type"] == "http.request":
                    received += len(message.get("body", b""))
                    if received > limit:
                        # A multipart parsing error also closes any temporary uploads.
                        raise MultiPartException(UPLOAD_LIMIT_ERROR)
                return message

            try:
                return await handler(Request(request.scope, receive))
            except (HTTPException, MultiPartException):
                if received > limit:
                    raise HTTPException(413, UPLOAD_LIMIT_ERROR) from None
                raise

        return handle


router = APIRouter(prefix="/cv", tags=["cv"], route_class=BoundedUploadRoute)


class UploadResponse(BaseModel):
    id: str
    text_source: TextSource
    extracted_chars: int
    extracted_preview: str


@router.post("/upload", response_model=UploadResponse, dependencies=[Depends(require_api_key)])
async def upload_cv(
    user_id: Annotated[str, Form(min_length=1, max_length=128)],
    file: Annotated[UploadFile, File()],
) -> UploadResponse:
    filename = (file.filename or "").replace("\\", "/").rsplit("/", 1)[-1]
    try:
        if (
            not filename.lower().endswith(".pdf")
            or len(filename) > 255
            or not filename.isprintable()
        ):
            raise HTTPException(400, "Only PDF files are supported.")
        if file.size is not None and file.size > settings.MAX_UPLOAD_BYTES:
            raise HTTPException(413, UPLOAD_LIMIT_ERROR)
        file_bytes = await file.read(settings.MAX_UPLOAD_BYTES + 1)
    finally:
        await file.close()

    if not file_bytes:
        raise HTTPException(400, "Empty file.")
    if len(file_bytes) > settings.MAX_UPLOAD_BYTES:
        raise HTTPException(413, UPLOAD_LIMIT_ERROR)

    try:
        text, source = await run_in_threadpool(extract_pdf_text_with_fallback, file_bytes)
    except InvalidPDF:
        raise HTTPException(400, "PDF is invalid, unreadable, or encrypted.") from None
    except PDFPageLimitExceeded:
        raise HTTPException(413, "PDF exceeds the page limit.") from None
    except ExtractedTextLimitExceeded:
        raise HTTPException(413, "PDF exceeds the extracted text limit.") from None
    except OCRUnavailable:
        raise HTTPException(503, "OCR tools are unavailable.") from None
    except OCRTimedOut:
        raise HTTPException(504, "PDF OCR exceeded the processing time limit.") from None
    except OCRFailed:
        raise HTTPException(400, "PDF extraction failed.") from None

    if len(text) < 50:
        raise HTTPException(400, "Extracted text is too small. PDF may be corrupted or unreadable.")

    doc = {
        "user_id": user_id,
        "filename": filename,
        "uploaded_at": datetime.now(UTC).isoformat(),
        "expires_at": retention_deadline(),
        "text": text,
        "text_length": len(text),
        "text_source": source,
        "status": "uploaded",
    }
    try:
        inserted = await run_in_threadpool(lambda: get_db()["cv_uploads"].insert_one(doc))
    except PyMongoError:
        raise HTTPException(503, "CV storage is unavailable.") from None

    return UploadResponse(
        id=str(inserted.inserted_id),
        text_source=source,
        extracted_chars=len(text),
        extracted_preview=text[:600],
    )
