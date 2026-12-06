from io import BytesIO
from math import isfinite
from typing import Literal
from zlib import error as ZlibError

from pypdf import PdfReader
from pypdf.errors import PyPdfError

from app.core.config import settings
from app.services.ocr_service import collect_text, ocr_pdf_bytes

MIN_TEXT_CHARS_BEFORE_OCR = 200
TextSource = Literal["pypdf", "ocr"]


class InvalidPDF(RuntimeError):
    """The PDF is encrypted, malformed, or has no pages."""


class PDFPageLimitExceeded(RuntimeError):
    """The PDF contains too many pages."""


def extract_pdf_text_with_fallback(file_bytes: bytes) -> tuple[str, TextSource]:
    if not file_bytes.startswith(b"%PDF-"):
        raise InvalidPDF

    try:
        reader = PdfReader(BytesIO(file_bytes))
        if reader.is_encrypted:
            raise InvalidPDF
        page_count = len(reader.pages)
        if not page_count:
            raise InvalidPDF
        if page_count > settings.MAX_PDF_PAGES:
            raise PDFPageLimitExceeded
        text = collect_text(
            (page.extract_text() or "" for page in reader.pages), settings.MAX_EXTRACTED_CHARS
        )
        if len(text) >= MIN_TEXT_CHARS_BEFORE_OCR:
            return text, "pypdf"
        max_page_edge = max(
            max(float(page.mediabox.width), float(page.mediabox.height)) for page in reader.pages
        )
        if not isfinite(max_page_edge) or max_page_edge <= 0:
            raise InvalidPDF
    except (PyPdfError, ValueError, TypeError, KeyError, RecursionError, OverflowError, ZlibError):
        raise InvalidPDF from None

    ocr_text = ocr_pdf_bytes(file_bytes, page_count=page_count, max_page_edge=max_page_edge)
    if len(ocr_text) > len(text):
        return ocr_text, "ocr"
    return text, "pypdf"
