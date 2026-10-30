"""Chat completions with tool calling, over REST (standard library, like the SIS and LMS clients).

One request format, the OpenAI chat-completions one, which several providers speak:
  ollama  POST {LLM_BASE_URL}/v1/chat/completions         a local open-weights model (the default)
  openai  POST {LLM_BASE_URL}/v1/chat/completions         OpenAI, vLLM, LM Studio, Gemini's compatible API ...
          header Authorization: Bearer {LLM_API_KEY}
  azure   POST {endpoint}/openai/deployments/{deployment}/chat/completions?api-version=...
          header api-key: {key}

Only what the assistant needs: messages, function tools, the reply and token usage. A low temperature is sent
to Ollama and OpenAI-compatible servers (answers should stick to the tool results); nothing is sent to Azure,
whose newer deployments reject sampling parameters. One retry on 429/5xx, honoring Retry-After up to 10 s.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from app.core.config import Settings
from app.integration.sis_client import retry_after_seconds

PROVIDER_NAMES = {"ollama": "Ollama", "openai": "the LLM API", "azure": "Azure OpenAI"}


@dataclass(frozen=True)
class Completion:
    message: dict[str, Any]          # {"role": "assistant", "content": ..., "tool_calls": [...]}
    finish_reason: str | None
    prompt_tokens: int | None
    completion_tokens: int | None
    model: str


class LlmError(Exception):
    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


Chat = Callable[[list[dict[str, Any]], list[dict[str, Any]] | None], Completion]


def _openai_url(base: str) -> str:
    base = base.rstrip("/")
    return f"{base}/chat/completions" if base.endswith("/v1") else f"{base}/v1/chat/completions"


def _endpoint(settings: Settings) -> tuple[str, dict[str, str], dict[str, Any]]:
    """(url, headers, extra body fields) for the configured provider."""
    headers = {"Content-Type": "application/json"}
    if settings.llm_provider == "azure":
        deployment = urllib.parse.quote(settings.azure_openai_deployment, safe="")
        url = (f"{settings.azure_openai_endpoint.rstrip('/')}/openai/deployments/{deployment}/chat/completions"
               f"?api-version={urllib.parse.quote(settings.azure_openai_api_version)}")
        return url, {**headers, "api-key": settings.azure_openai_api_key}, {}
    if settings.llm_api_key:
        headers["Authorization"] = f"Bearer {settings.llm_api_key}"
    extra: dict[str, Any] = {"model": settings.llm_model}
    if settings.llm_temperature is not None:
        extra["temperature"] = settings.llm_temperature
    return _openai_url(settings.llm_base_url), headers, extra


def make_chat(settings: Settings, deadline: float | None = None) -> Chat:
    """A chat function for the configured provider. With `deadline` (a time.monotonic() value), no call waits
    past it, so a whole question stays within ASSISTANT_TIME_BUDGET_S."""
    if not settings.ai_configured:
        raise LlmError("the LLM is not configured (LLM_PROVIDER, LLM_BASE_URL and LLM_MODEL, "
                       "or AZURE_OPENAI_* with LLM_PROVIDER=azure)")
    url, headers, extra = _endpoint(settings)
    name = PROVIDER_NAMES.get(settings.llm_provider, "the LLM")
    # One call never outlasts the whole question's budget (nginx waits a little longer than that).
    limit = min(settings.azure_openai_timeout_s if settings.llm_provider == "azure" else settings.llm_timeout_s,
                settings.assistant_time_budget_s)
    hint = " Start it with `make ai`." if settings.llm_provider == "ollama" else ""

    def chat(messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None = None) -> Completion:
        body: dict[str, Any] = {**extra, "messages": messages}
        if tools:
            body["tools"], body["tool_choice"] = tools, "auto"
        data = json.dumps(body).encode()
        for attempt in (1, 2):
            timeout = limit if deadline is None else min(limit, deadline - time.monotonic())
            if timeout < 1:
                raise LlmError(f"{name} ran out of time for this question; try a narrower one")
            req = urllib.request.Request(url, data=data, headers=headers, method="POST")
            try:
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    return _parse(json.loads(resp.read()), settings.llm_model_name)
            except urllib.error.HTTPError as exc:
                detail = _error_message(exc)
                if attempt == 1 and (exc.code == 429 or exc.code >= 500):
                    time.sleep(min(retry_after_seconds(exc.headers.get("Retry-After")) or 2.0, 10.0))
                    continue
                if exc.code == 404 and settings.llm_provider == "ollama":
                    detail += f". Download the model with `make ai` (LLM_MODEL={settings.llm_model})."
                raise LlmError(f"{name} returned HTTP {exc.code}: {detail}", exc.code) from None
            except TimeoutError:
                raise LlmError(f"{name} didn't answer within {timeout:.0f} s. A local model on a CPU is slow: try a "
                               "narrower question, a smaller model (LLM_MODEL) or a GPU") from None
            except (urllib.error.URLError, OSError) as exc:
                if isinstance(getattr(exc, "reason", None), TimeoutError):
                    raise LlmError(f"{name} didn't answer within {timeout:.0f} s") from None
                if attempt == 1:
                    continue
                raise LlmError(f"{name} unreachable at {url.split('?')[0]}: {exc}.{hint}") from None
            except (json.JSONDecodeError, KeyError, IndexError, TypeError) as exc:
                raise LlmError(f"unexpected response from {name}: {exc}") from None
        raise LlmError(f"{name} did not answer")

    return chat


# ---------------------------------------------------------------- is it ready? (for the pages)

_health: dict[str, tuple[float, str | None]] = {}
HEALTH_TTL_S = 30.0


def unavailable_reason(settings: Settings) -> str | None:
    """Why the configured model can't answer right now, or None. For Ollama: the server answers and the model
    is downloaded. Other providers aren't probed (a call would cost tokens); their errors surface on use.
    Cached for 30 s, so a page load doesn't wait on it."""
    if not settings.ai_configured:
        return "not configured"
    if settings.llm_provider != "ollama":
        return None
    key = f"{settings.llm_base_url}|{settings.llm_model}"
    cached = _health.get(key)
    if cached and time.monotonic() - cached[0] < HEALTH_TTL_S:
        return cached[1]
    reason: str | None
    try:
        with urllib.request.urlopen(f"{settings.llm_base_url.rstrip('/')}/api/tags", timeout=2) as resp:
            names = {m.get("name") for m in json.loads(resp.read()).get("models", [])}
        wanted = settings.llm_model if ":" in settings.llm_model else f"{settings.llm_model}:latest"
        reason = None if wanted in names else f"the model {settings.llm_model} is not downloaded yet: run `make ai`"
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError, AttributeError):
        reason = "Ollama is not running: start it with `make ai`"
    _health[key] = (time.monotonic(), reason)
    return reason


def _error_message(exc: urllib.error.HTTPError) -> str:
    try:
        body = json.loads(exc.read() or b"{}")
        error = body.get("error")
        return str(error.get("message") if isinstance(error, dict) else error or body)[:300]
    except (json.JSONDecodeError, OSError, AttributeError):
        return exc.reason if isinstance(exc.reason, str) else "error"


def _parse(body: dict[str, Any], model: str) -> Completion:
    choice = body["choices"][0]
    usage = body.get("usage") or {}
    message = dict(choice["message"])
    for call in message.get("tool_calls") or []:   # some servers send arguments as an object, not a string
        fn = call.get("function") or {}
        if isinstance(fn.get("arguments"), dict):
            fn["arguments"] = json.dumps(fn["arguments"])
    return Completion(message=message, finish_reason=choice.get("finish_reason"),
                      prompt_tokens=usage.get("prompt_tokens"), completion_tokens=usage.get("completion_tokens"),
                      model=str(body.get("model") or model))
