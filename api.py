import logging
import threading
from functools import lru_cache
from typing import Annotated

from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from helpdesk.analyzer import MAX_LENGTH, analyze_ticket
from helpdesk.config import load_settings, setup_logging
from helpdesk.errors import (
    ConfigError,
    HelpDeskError,
    InputValidationError,
    LLMRateLimitError,
)
from helpdesk.llm import LLMClient
from helpdesk.schemas import TicketCard
from helpdesk.security import GlobalLimiter, LimitExceededError, acquire, load_limits

setup_logging()
logger = logging.getLogger("helpdesk.api")

LIMITS = load_limits()


class UTF8JSONResponse(JSONResponse):
    media_type = "application/json; charset=utf-8"


app = FastAPI(title="AI HelpDesk Assistant API", version="1.0", default_response_class=UTF8JSONResponse)


class AnalyzeRequest(BaseModel):
    text: str = Field(min_length=1, max_length=MAX_LENGTH * 2, description="Текст обращения")
    clarifications: str | None = Field(
        default=None, max_length=MAX_LENGTH * 2, description="Ответы пользователя на уточняющие вопросы"
    )


@lru_cache(maxsize=1)
def get_client() -> LLMClient:
    return LLMClient(load_settings())


@lru_cache(maxsize=1)
def get_limiter() -> GlobalLimiter:
    return GlobalLimiter(LIMITS.global_per_hour)


_sessions: dict[str, dict] = {}
_sessions_lock = threading.Lock()


def client_session(request: Request) -> dict:
    key = request.client.host if request.client else "unknown"
    with _sessions_lock:
        return _sessions.setdefault(key, {})


_STATUS = [
    (InputValidationError, 422),
    (LimitExceededError, 429),
    (ConfigError, 503),
    (LLMRateLimitError, 503),
    (HelpDeskError, 502),
]


def _status_for(error: HelpDeskError) -> int:
    return next(code for kind, code in _STATUS if isinstance(error, kind))


@app.get("/health")
def health() -> dict:
    try:
        settings = load_settings()
        return {"status": "ok", "llm_configured": True, "model": settings.model}
    except ConfigError:
        return {"status": "ok", "llm_configured": False, "model": None}


@app.exception_handler(HelpDeskError)
def helpdesk_error(request: Request, error: HelpDeskError) -> JSONResponse:
    logger.warning("API: %s", type(error).__name__)
    return UTF8JSONResponse(status_code=_status_for(error), content={"detail": str(error)})


@app.post("/analyze", response_model=TicketCard)
def analyze(
    payload: AnalyzeRequest,
    client: Annotated[LLMClient, Depends(get_client)],
    session: Annotated[dict, Depends(client_session)],
    limiter: Annotated[GlobalLimiter, Depends(get_limiter)],
) -> TicketCard:
    acquire(session, limiter, LIMITS)
    return analyze_ticket(payload.text, clarifications=payload.clarifications, client=client)
