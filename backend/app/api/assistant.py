"""Plain-language questions and summaries (an LLM: Ollama by default). Off until LLM_PROVIDER is set."""

from collections.abc import Callable
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request

from app.api.auth import Db, User, request_context, require_user
from app.api.schemas import AskRequest, AskResponse, Interaction, Summary
from app.assistant import ask as assistant
from app.assistant import summaries
from app.assistant.llm import LlmError
from app.core.config import Settings, get_settings
from app.core.errors import AppError

router = APIRouter(prefix="/api/v1", dependencies=[Depends(require_user)])


def _configured() -> Settings:
    settings = get_settings()
    if not settings.ai_configured:
        raise AppError(503, "assistant_not_configured",
                       "Plain-language features are off: set LLM_PROVIDER (ollama, openai or azure) and its "
                       "settings in .env; with Ollama, start it with `make ai`.")
    return settings


def _llm_error(exc: LlmError) -> AppError:
    return AppError(502, "assistant_unavailable", f"The LLM could not answer: {exc}")


@router.post("/assistant/ask", response_model=AskResponse, tags=["assistant"],
             summary="Ask a question in plain English; answered from the app's own read-only data")
def ask(body: AskRequest, request: Request, user: User, conn: Db) -> dict:
    settings = _configured()
    try:
        return assistant.ask(conn, body.question.strip(), user.user_id, settings,
                             request_id=request_context(request, user).request_id)
    except assistant.RateLimited as exc:
        raise AppError(429, "assistant_rate_limited", str(exc)) from None
    except LlmError as exc:
        raise _llm_error(exc) from None


@router.get("/assistant/history", response_model=list[Interaction], tags=["assistant"],
            summary="Your recent questions and answers")
def history(user: User, conn: Db, limit: Annotated[int, Query(ge=1, le=50)] = 10) -> list[dict]:
    return assistant.history(conn, user.user_id, limit)


def _summary_route(target: Literal["forecast", "load"]) -> Callable[..., dict]:
    def generate(target_id: int, request: Request, user: User, conn: Db) -> dict:
        settings = _configured()
        rid = request_context(request, user).request_id
        try:
            if target == "forecast":
                summaries.summarize_forecast(conn, target_id, settings, user.user_id, request_id=rid)
            else:
                summaries.summarize_load(conn, target_id, settings, user.user_id, request_id=rid)
        except assistant.RateLimited as exc:
            raise AppError(429, "assistant_rate_limited", str(exc)) from None
        except LlmError as exc:
            raise _llm_error(exc) from None
        except ValueError as exc:
            raise AppError(409, "not_summarizable", str(exc)) from None
        return summaries.stored(conn, target, target_id)
    return generate


@router.get("/forecasts/{target_id}/summary", response_model=Summary, tags=["assistant"],
            summary="The stored plain-English summary of a forecast run (null until generated)")
def forecast_summary(target_id: int, conn: Db) -> dict:
    return summaries.stored(conn, "forecast", target_id)


@router.get("/ops/loads/{target_id}/summary", response_model=Summary, tags=["assistant"],
            summary="The stored plain-English summary of a data load (null until generated)")
def load_summary(target_id: int, conn: Db) -> dict:
    return summaries.stored(conn, "load", target_id)


router.add_api_route("/forecasts/{target_id}/summary", _summary_route("forecast"), methods=["POST"],
                     response_model=Summary, tags=["assistant"],
                     summary="Generate (or regenerate) the plain-English summary of a forecast run")
router.add_api_route("/ops/loads/{target_id}/summary", _summary_route("load"), methods=["POST"],
                     response_model=Summary, tags=["assistant"],
                     summary="Generate (or regenerate) the plain-English summary of a data load")
