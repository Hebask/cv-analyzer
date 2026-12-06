from datetime import UTC, datetime
from io import BytesIO
from shutil import which
from types import SimpleNamespace
from typing import Any

import pytest
from bson import ObjectId
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw, ImageFont
from pymongo.errors import ConnectionFailure
from pypdf import PdfWriter
from pypdf.generic import ContentStream, DecodedStreamObject, DictionaryObject, NameObject

from app.api.routes import cv
from app.core.config import settings
from app.core.security import require_api_key

_SAMPLE_LINES = (
    "Synthetic applicant profile",
    "Built a local search service with Python and SQLite.",
    "Developed integration tests using generated documents.",
    "Documented deployment, configuration, and failure handling.",
    "Implemented a lightweight work queue and measured retries.",
    "Reviewed accessibility with a small, fictional demo project.",
)


class UploadCollection:
    def __init__(self) -> None:
        self.documents: list[dict[str, Any]] = []
        self.upload_id = ObjectId()
        self.unavailable = False

    def insert_one(self, document: dict[str, Any]) -> SimpleNamespace:
        if self.unavailable:
            raise ConnectionFailure("test-only internal storage detail")
        self.documents.append(document)
        return SimpleNamespace(inserted_id=self.upload_id)


@pytest.fixture
def upload_client(monkeypatch: pytest.MonkeyPatch) -> tuple[TestClient, UploadCollection]:
    uploads = UploadCollection()
    monkeypatch.setattr(cv, "get_db", lambda: {"cv_uploads": uploads})
    app = FastAPI()
    app.include_router(cv.router)
    app.dependency_overrides[require_api_key] = lambda: None
    return TestClient(app), uploads


def make_text_pdf(*, pages: int = 1) -> bytes:
    writer = PdfWriter()
    for _ in range(pages):
        page = writer.add_blank_page(width=612, height=792)
        page[NameObject("/Resources")] = DictionaryObject(
            {
                NameObject("/Font"): DictionaryObject(
                    {
                        NameObject("/F1"): DictionaryObject(
                            {
                                NameObject("/Type"): NameObject("/Font"),
                                NameObject("/Subtype"): NameObject("/Type1"),
                                NameObject("/BaseFont"): NameObject("/Helvetica"),
                            }
                        )
                    }
                )
            }
        )
        stream = DecodedStreamObject()
        text_commands = "\nT*\n".join(f"({line}) Tj" for line in _SAMPLE_LINES)
        stream.set_data(f"BT /F1 13 Tf 48 750 Td 18 TL\n{text_commands}\nET".encode("ascii"))
        page.replace_contents(ContentStream(stream, writer))
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


def make_raster_pdf() -> bytes:
    image = Image.new("RGB", (1700, 760), "white")
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=43)
    for index, line in enumerate(_SAMPLE_LINES):
        draw.text((72, 72 + index * 92), line, fill="black", font=font)
    output = BytesIO()
    image.save(output, format="PDF", resolution=150.0)
    return output.getvalue()


def test_upload_native_pdf_preserves_response_and_records_expiry(upload_client) -> None:
    client, uploads = upload_client
    response = client.post(
        "/cv/upload",
        data={"user_id": "synthetic"},
        files={"file": ("synthetic.pdf", make_text_pdf(), "application/pdf")},
    )

    assert response.status_code == 200
    assert len(uploads.documents) == 1
    stored = uploads.documents[0]
    assert response.json() == {
        "id": str(uploads.upload_id),
        "text_source": "pypdf",
        "extracted_chars": len(stored["text"]),
        "extracted_preview": stored["text"][:600],
    }
    assert stored["user_id"] == "synthetic"
    assert "Synthetic applicant profile" in stored["text"]
    assert stored["expires_at"] > datetime.now(UTC)
    assert all(not isinstance(value, bytes) for value in stored.values())


@pytest.mark.ocr
def test_upload_raster_pdf_with_real_poppler_and_tesseract(upload_client) -> None:
    assert which("pdftoppm"), "Install Poppler before running OCR tests"
    assert which("tesseract"), "Install Tesseract before running OCR tests"
    client, uploads = upload_client
    response = client.post(
        "/cv/upload",
        data={"user_id": "synthetic"},
        files={"file": ("synthetic-scan.pdf", make_raster_pdf(), "application/pdf")},
    )

    assert response.status_code == 200, response.text
    assert response.json()["text_source"] == "ocr"
    assert "synthetic applicant profile" in response.json()["extracted_preview"].casefold()
    assert uploads.documents[0]["text_source"] == "ocr"


@pytest.mark.ocr
def test_upload_reports_unavailable_tesseract(upload_client, monkeypatch, tmp_path) -> None:
    assert which("pdftoppm"), "Install Poppler before running OCR tests"
    client, uploads = upload_client
    unavailable_path = str(tmp_path / "nonexistent-tesseract")
    monkeypatch.setattr(settings, "TESSERACT_CMD", unavailable_path)
    response = client.post(
        "/cv/upload",
        data={"user_id": "synthetic"},
        files={"file": ("synthetic-scan.pdf", make_raster_pdf(), "application/pdf")},
    )

    assert response.status_code == 503
    assert unavailable_path not in response.text
    assert not uploads.documents


@pytest.mark.parametrize("pdf", [b"not a PDF", b"%PDF-1.4\n%%EOF"])
def test_upload_rejects_invalid_pdf(upload_client, pdf: bytes) -> None:
    client, uploads = upload_client
    response = client.post(
        "/cv/upload",
        data={"user_id": "synthetic"},
        files={"file": ("invalid.pdf", pdf, "application/pdf")},
    )

    assert response.status_code == 400
    assert not uploads.documents


@pytest.mark.parametrize(
    ("setting", "limit", "pages"),
    [("MAX_UPLOAD_BYTES", 64, 1), ("MAX_PDF_PAGES", 1, 2), ("MAX_EXTRACTED_CHARS", 80, 1)],
)
def test_upload_limit_prevents_storage(upload_client, monkeypatch, setting, limit, pages) -> None:
    client, uploads = upload_client
    monkeypatch.setattr(settings, setting, limit)
    response = client.post(
        "/cv/upload",
        data={"user_id": "synthetic"},
        files={"file": ("synthetic.pdf", make_text_pdf(pages=pages), "application/pdf")},
    )

    assert response.status_code == 413, response.text
    assert not uploads.documents


@pytest.mark.parametrize("with_length", [True, False])
def test_upload_bounds_multipart_before_parsing(upload_client, monkeypatch, with_length) -> None:
    client, uploads = upload_client
    monkeypatch.setattr(settings, "MAX_UPLOAD_BYTES", 64)
    body = (
        b'--bound\r\nContent-Disposition: form-data; name="user_id"\r\n\r\nsynthetic\r\n'
        b'--bound\r\nContent-Disposition: form-data; name="file"; filename="synthetic.pdf"\r\n'
        b"Content-Type: application/pdf\r\n\r\n" + b"a" * 70000 + b"\r\n--bound--\r\n"
    )
    request = client.build_request(
        "POST",
        "/cv/upload",
        content=body if with_length else iter((body[:8000], body[8000:])),
        headers={"Content-Type": "multipart/form-data; boundary=bound"},
    )
    assert ("Content-Length" in request.headers) is with_length
    response = client.send(request)

    assert response.status_code == 413, response.text
    assert not uploads.documents


@pytest.mark.parametrize("length", ["invalid", "-1"])
def test_upload_rejects_invalid_content_length(upload_client, length: str) -> None:
    client, uploads = upload_client
    response = client.post("/cv/upload", headers={"Content-Length": length})

    assert response.status_code == 400
    assert response.json() == {"detail": "Invalid Content-Length."}
    assert not uploads.documents


def test_upload_masks_storage_error(upload_client) -> None:
    client, uploads = upload_client
    uploads.unavailable = True
    response = client.post(
        "/cv/upload",
        data={"user_id": "synthetic"},
        files={"file": ("synthetic.pdf", make_text_pdf(), "application/pdf")},
    )

    assert response.status_code == 503
    assert "test-only internal storage detail" not in response.text
