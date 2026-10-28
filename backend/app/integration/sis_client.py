"""HTTP client for the SIS capacity-plan API (standard library: one POST does not need more)."""

import json
import socket
import urllib.error
import urllib.request
from dataclasses import dataclass


@dataclass(frozen=True)
class SisResponse:
    status: int | None             # None: no HTTP response (timeout, connection error)
    body: dict | None
    error: str | None
    retry_after: float | None
    replayed: bool = False         # the SIS returned the stored result of an earlier identical request


def _retry_after(value: str | None) -> float | None:
    try:
        return float(value) if value else None
    except ValueError:
        return None  # HTTP-date form is not used by this API


def post_capacity_plan(base_url: str, token: str, payload: dict, idempotency_key: str,
                       request_id: str | None, timeout_s: float) -> SisResponse:
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "Authorization": f"Bearer {token}",
        "Idempotency-Key": idempotency_key,
    }
    if request_id:
        headers["X-Request-ID"] = request_id
    req = urllib.request.Request(f"{base_url.rstrip('/')}/api/v1/capacity-plans",
                                 data=json.dumps(payload).encode(), headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            return SisResponse(resp.status, json.loads(resp.read() or b"{}"), None, None,
                               replayed=resp.headers.get("Idempotent-Replayed") == "true")
    except urllib.error.HTTPError as exc:
        try:
            body = json.loads(exc.read() or b"{}")
        except (json.JSONDecodeError, OSError):
            body = None
        message = body.get("error") if isinstance(body, dict) else None
        return SisResponse(exc.code, body, message, _retry_after(exc.headers.get("Retry-After")))
    except (TimeoutError, socket.timeout):
        return SisResponse(None, None, f"timed out after {timeout_s:g}s", None)
    except urllib.error.URLError as exc:
        reason = exc.reason
        if isinstance(reason, (TimeoutError, socket.timeout)):
            return SisResponse(None, None, f"timed out after {timeout_s:g}s", None)
        return SisResponse(None, None, f"connection error: {reason}", None)
    except (ConnectionError, OSError) as exc:
        return SisResponse(None, None, f"connection error: {exc}", None)
