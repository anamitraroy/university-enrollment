"""HTTP client for the LMS activity feed (standard library, like the SIS client)."""

import json
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any

from app.integration.sis_client import retry_after_seconds


@dataclass(frozen=True)
class LmsResponse:
    status: int | None              # None: no HTTP response (timeout, connection error)
    body: dict[str, Any] | None
    error: str | None
    retry_after: float | None


def get_activity(base_url: str, token: str, cursor: str | None, limit: int, request_id: str | None,
                 timeout_s: float) -> LmsResponse:
    query = urllib.parse.urlencode({"limit": limit, **({"after": cursor} if cursor else {})})
    headers = {"Accept": "application/json", "Authorization": f"Bearer {token}"}
    if request_id:
        headers["X-Request-ID"] = request_id
    req = urllib.request.Request(f"{base_url.rstrip('/')}/api/v1/activity?{query}", headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            body = json.loads(resp.read() or b"{}")
            if not isinstance(body, dict):
                return LmsResponse(resp.status, None, "response body is not a JSON object", None)
            return LmsResponse(resp.status, body, None, None)
    except urllib.error.HTTPError as exc:
        try:
            err_body = json.loads(exc.read() or b"{}")
        except (json.JSONDecodeError, OSError):
            err_body = None
        message = err_body.get("error") if isinstance(err_body, dict) else None
        return LmsResponse(exc.code, None, message, retry_after_seconds(exc.headers.get("Retry-After")))
    except json.JSONDecodeError:
        return LmsResponse(200, None, "response body is not valid JSON", None)
    except TimeoutError:
        return LmsResponse(None, None, f"timed out after {timeout_s:g}s", None)
    except urllib.error.URLError as exc:
        if isinstance(exc.reason, TimeoutError):
            return LmsResponse(None, None, f"timed out after {timeout_s:g}s", None)
        return LmsResponse(None, None, f"connection error: {exc.reason}", None)
    except OSError as exc:
        return LmsResponse(None, None, f"connection error: {exc}", None)
