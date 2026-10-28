import re
import time
import uuid

import structlog
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response

from app.core.logging import get_logger

REQUEST_ID_HEADER = "X-Request-ID"
_VALID_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_QUIET_PATHS = {"/health", "/ready"}

log = get_logger("api")


class RequestContextMiddleware(BaseHTTPMiddleware):
    """Assigns a request ID (or accepts a well-formed incoming one), binds it to every log line
    for the request, returns it in the response header, and writes one access-log line."""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        incoming = request.headers.get(REQUEST_ID_HEADER, "")
        request_id = incoming if _VALID_ID.match(incoming) else uuid.uuid4().hex
        request.state.request_id = request_id
        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(request_id=request_id)

        started = time.perf_counter()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            response.headers[REQUEST_ID_HEADER] = request_id
            return response
        finally:
            level = log.debug if request.url.path in _QUIET_PATHS and status < 500 else log.info
            level("http.request", method=request.method, path=request.url.path,
                  query=str(request.url.query) or None, status=status,
                  duration_ms=round((time.perf_counter() - started) * 1000, 1))
