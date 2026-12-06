from collections.abc import Iterable
from math import ceil
from pathlib import Path
from subprocess import DEVNULL, PIPE, CalledProcessError, TimeoutExpired, run
from tempfile import TemporaryDirectory
from time import monotonic

from app.core.config import settings

MAX_RASTER_EDGE = 2400


class OCRUnavailable(RuntimeError):
    """An OCR prerequisite could not be started."""


class OCRTimedOut(RuntimeError):
    """The document exhausted its OCR time budget."""


class OCRFailed(RuntimeError):
    """The OCR tools could not process the document."""


class ExtractedTextLimitExceeded(RuntimeError):
    """The document contains more text than the API accepts."""


def collect_text(pages: Iterable[str], max_chars: int) -> str:
    parts: list[str] = []
    length = 0
    for page in pages:
        page = page.strip()
        if not page:
            continue
        length += len(page) + bool(parts)
        if length > max_chars:
            raise ExtractedTextLimitExceeded("PDF exceeds the extracted text limit.")
        parts.append(page)
    return "\n".join(parts)


def _run_tool(
    command: list[str],
    deadline: float,
    *,
    input_data: bytes | None = None,
    capture_stdout: bool = False,
) -> bytes:
    remaining = deadline - monotonic()
    if remaining <= 0:
        raise OCRTimedOut
    try:
        result = run(
            command,
            input=input_data,
            stdout=PIPE if capture_stdout else DEVNULL,
            stderr=DEVNULL,
            timeout=remaining,
            check=True,
        )
    except TimeoutExpired:
        raise OCRTimedOut from None
    except OSError:
        raise OCRUnavailable from None
    except CalledProcessError:
        raise OCRFailed from None
    return result.stdout or b""


def ocr_pdf_bytes(file_bytes: bytes, *, page_count: int, max_page_edge: float) -> str:
    deadline = monotonic() + settings.OCR_TIMEOUT_SECONDS
    renderer = str(Path(settings.POPPLER_BIN) / "pdftoppm") if settings.POPPLER_BIN else "pdftoppm"
    recognizer = settings.TESSERACT_CMD or "tesseract"
    target_edge = max_page_edge / 72 * settings.OCR_DPI
    raster_edge = max(1, ceil(min(target_edge, MAX_RASTER_EDGE)))
    with TemporaryDirectory(prefix="cv-ocr-") as directory:
        output = Path(directory) / "page"
        _run_tool(
            [
                renderer,
                "-r",
                str(settings.OCR_DPI),
                "-scale-to",
                str(raster_edge),
                "-gray",
                "-f",
                "1",
                "-l",
                str(page_count),
                "-",
                str(output),
            ],
            deadline,
            input_data=file_bytes,
        )
        images = sorted(output.parent.glob("page-*.pgm"))
        if len(images) != page_count:
            raise OCRFailed
        pages = (
            _run_tool(
                [recognizer, str(image), "stdout", "-l", "eng"],
                deadline,
                capture_stdout=True,
            ).decode("utf-8", errors="replace")
            for image in images
        )
        return collect_text(pages, settings.MAX_EXTRACTED_CHARS)
