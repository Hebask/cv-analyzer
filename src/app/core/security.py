from hmac import compare_digest
from math import ceil
from threading import Lock
from time import monotonic
from typing import Annotated

from fastapi import HTTPException, Security
from fastapi.security import APIKeyHeader
from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.config import settings

_API_KEY = APIKeyHeader(name="X-API-Key", auto_error=False)
_CV_WRITE_PATHS = frozenset({"/cv/upload", "/cv/analyze"})
_MAX_TRACKED_ADDRESSES = 4096
_MAX_ANALYSIS_BODY_BYTES = 32 * 1024


def _key_error(candidate: str | None) -> HTTPException | None:
    if settings.CV_ANALYZER_API_KEY is None:
        return HTTPException(status_code=503, detail="CV processing is not configured.")
    expected = settings.CV_ANALYZER_API_KEY.get_secret_value().encode("utf-8")
    if candidate is None or not compare_digest(candidate.encode("utf-8"), expected):
        return HTTPException(status_code=401, detail="Invalid or missing API key.")
    return None


def require_api_key(api_key: Annotated[str | None, Security(_API_KEY)]) -> None:
    error = _key_error(api_key)
    if error is not None:
        raise error


class CVWriteProtection:
    """Limit and authenticate CV work before consuming its request body."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        self._lock = Lock()
        self._hits: dict[str, int] = {}
        self._window_ends = 0.0

    def _retry_after(self, address: str) -> int | None:
        with self._lock:
            now = monotonic()
            if now >= self._window_ends:
                self._hits.clear()
                self._window_ends = now + settings.RATE_LIMIT_WINDOW_SECONDS

            hits = self._hits.get(address, 0)
            capacity_full = address not in self._hits and len(self._hits) >= _MAX_TRACKED_ADDRESSES
            if capacity_full or hits >= settings.RATE_LIMIT_REQUESTS:
                return max(1, ceil(self._window_ends - now))
            self._hits[address] = hits + 1
            return None

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["method"] == "POST":
            path = scope["path"].removeprefix(scope.get("root_path", "")).rstrip("/")
            if path in _CV_WRITE_PATHS:
                client = scope.get("client")
                retry_after = self._retry_after(client[0] if client else "unknown")
                if retry_after is not None:
                    response = JSONResponse(
                        {"detail": "CV request rate limit exceeded."},
                        status_code=429,
                        headers={"Retry-After": str(retry_after)},
                    )
                    await response(scope, receive, send)
                    return
                headers = Headers(scope=scope)
                error = _key_error(headers.get("x-api-key"))
                if error is not None:
                    response = JSONResponse({"detail": error.detail}, status_code=error.status_code)
                    await response(scope, receive, send)
                    return

                async def send_without_cache(message: Message) -> None:
                    if message["type"] == "http.response.start":
                        MutableHeaders(scope=message)["Cache-Control"] = "no-store"
                    await send(message)

                if path == "/cv/analyze":
                    await self._call_analysis(scope, receive, send_without_cache, headers)
                else:
                    await self.app(scope, receive, send_without_cache)
                return
        await self.app(scope, receive, send)

    async def _call_analysis(
        self, scope: Scope, receive: Receive, send: Send, headers: Headers
    ) -> None:
        raw_length = headers.get("content-length", "0")
        try:
            length = int(raw_length)
        except ValueError:
            length = -1
        if length < 0:
            await JSONResponse({"detail": "Invalid Content-Length."}, status_code=400)(
                scope, receive, send
            )
            return
        if length > _MAX_ANALYSIS_BODY_BYTES:
            await JSONResponse({"detail": "Analysis request is too large."}, status_code=413)(
                scope, receive, send
            )
            return

        bytes_read = 0

        async def bounded_receive() -> Message:
            nonlocal bytes_read
            message = await receive()
            if message["type"] == "http.request":
                bytes_read += len(message.get("body", b""))
                if bytes_read > _MAX_ANALYSIS_BODY_BYTES:
                    raise HTTPException(status_code=413, detail="Analysis request is too large.")
            return message

        await self.app(scope, bounded_receive, send)
