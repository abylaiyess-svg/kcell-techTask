"""analyze_ticket(): проверка ввода → LLM → валидация → постобработка → карточка."""

import logging
import time
from dataclasses import dataclass
from datetime import datetime

from pydantic import ValidationError

from helpdesk.config import load_settings
from helpdesk.errors import InputValidationError, LLMResponseError
from helpdesk.llm import LLMClient
from helpdesk.prompts import build_messages
from helpdesk.schemas import ASSIGNMENT_GROUPS, LLMAnalysis, TicketCard
from helpdesk.security import PLACEHOLDERS, mask_sensitive, sanitize_input

logger = logging.getLogger(__name__)

MIN_LENGTH = 5
MAX_LENGTH = 4000


@dataclass
class AnalysisRun:
    """Результат вызова модели вместе с метаданными."""

    analysis: LLMAnalysis
    latency_ms: int
    attempts: int


def prepare_text(text: str) -> tuple[str, str | None]:
    """Чистит ввод. Возвращает (текст, предупреждение или None)."""
    text = (text or "").strip()
    if not text:
        raise InputValidationError("Введите текст обращения.")
    if len(text) < MIN_LENGTH:
        raise InputValidationError(
            f"Обращение слишком короткое (минимум {MIN_LENGTH} символов). Опишите проблему подробнее."
        )
    warning = None
    if len(text) > MAX_LENGTH:
        text = text[:MAX_LENGTH]
        warning = f"Текст длиннее {MAX_LENGTH} символов и был обрезан для анализа."
    return text, warning


def _parse(raw: str) -> LLMAnalysis:
    # Некоторые модели оборачивают JSON в ```json ... ``` — снимаем обёртку.
    raw = raw.strip()
    if raw.startswith("```"):
        raw = raw.strip("`")
        if raw.lower().startswith("json"):
            raw = raw[4:]
    return LLMAnalysis.model_validate_json(raw)


def _error_locations(error: ValidationError) -> str:
    """Где ошибка, без содержимого ответа (в лог не должен попасть текст обращения)."""
    return ", ".join(".".join(str(part) for part in item["loc"]) or "<root>" for item in error.errors())


def run_analysis(text: str, client: LLMClient, clarifications: str | None = None) -> AnalysisRun:
    """Вызов LLM с одной повторной попыткой при невалидном ответе."""
    messages = build_messages(text, clarifications)
    started = time.perf_counter()
    raw = client.complete(messages)
    try:
        analysis = _parse(raw)
        attempts = 1
    except ValidationError as first_error:
        logger.warning("Ответ модели не прошёл валидацию (%s), повторный запрос", _error_locations(first_error))
        # Повтор: показываем модели её ответ и текст ошибки валидации.
        retry_messages = messages + [
            {"role": "assistant", "content": raw},
            {
                "role": "user",
                "content": (
                    "Ответ не прошёл проверку схемы. Ошибки:\n"
                    f"{first_error}\n"
                    "Верни исправленный JSON строго по схеме, без пояснений."
                ),
            },
        ]
        raw = client.complete(retry_messages)
        try:
            analysis = _parse(raw)
            attempts = 2
        except ValidationError as second_error:
            logger.error("Ответ модели не прошёл валидацию и после повтора (%s)", _error_locations(second_error))
            raise LLMResponseError(
                "Модель вернула некорректный результат даже после повторной попытки. "
                "Попробуйте ещё раз или выберите другую модель."
            )
    latency_ms = round((time.perf_counter() - started) * 1000)
    return AnalysisRun(analysis=analysis, latency_ms=latency_ms, attempts=attempts)


def masked_types(*texts: str | None) -> list[str]:
    """Типы скрытых данных по заполнителям в тексте (в том числе скрытых при прошлом анализе)."""
    joined = " ".join(t for t in texts if t)
    return [kind for kind, placeholder in PLACEHOLDERS.items() if placeholder in joined]


def prepare_input(text: str, clarifications: str | None = None) -> tuple[str, str | None]:
    """Очистка и маскирование до вызова LLM. Исходный (немаскированный) текст дальше не передаётся."""
    clean_text, _ = prepare_text(sanitize_input(text))
    clean_text, _ = mask_sensitive(clean_text)
    clarifications = sanitize_input(clarifications or "")[:MAX_LENGTH]
    clarifications = mask_sensitive(clarifications)[0] if clarifications else None
    return clean_text, clarifications


def build_card(
    run: AnalysisRun, original_text: str, client: LLMClient, clarifications: str | None = None
) -> TicketCard:
    analysis = run.analysis
    return TicketCard(
        **analysis.model_dump(),
        assignment_group=ASSIGNMENT_GROUPS[analysis.category],
        status="New",
        created_at=datetime.now().astimezone().isoformat(timespec="seconds"),
        original_text=original_text,
        clarifications=clarifications,
        model=client.model,
        response_mode=client.response_mode,
        latency_ms=run.latency_ms,
        attempts=run.attempts,
        masked_data=masked_types(original_text, clarifications),
    )


def analyze_ticket(
    text: str, clarifications: str | None = None, client: LLMClient | None = None
) -> TicketCard:
    """Главная функция: текст обращения (и, при наличии, ответы на уточнения) → карточка.

    client можно передать снаружи (в интерфейсе — кэшированный, в тестах — мок).
    Текст очищается и маскируется (security.py) до вызова LLM; в карточку попадает
    только замаскированный текст. Предупреждение об обрезке — prepare_text(sanitize_input(text)).
    """
    clean_text, clarifications = prepare_input(text, clarifications)
    if client is None:
        client = LLMClient(load_settings())

    run = run_analysis(clean_text, client, clarifications)
    card = build_card(run, clean_text, client, clarifications)
    logger.info(
        "Обращение: длина=%d, уточнения=%s, скрыто=%s, категория=%s, приоритет=%s, уверенность=%.2f, "
        "время=%d мс, попыток=%d, режим=%s",
        len(clean_text),
        "да" if clarifications else "нет",
        ",".join(card.masked_data) or "нет",
        card.category.value,
        card.priority.value,
        card.confidence,
        card.latency_ms,
        card.attempts,
        card.response_mode,
    )
    return card


def run_test_cases(cases: list[dict], client: LLMClient, on_progress=None) -> list[dict]:
    """Прогоняет тестовые обращения. Ошибка на одном не прерывает остальные.

    Возвращает строки: case, card (или None), error (или None), match.
    on_progress(done, total, case) вызывается после каждого обращения.
    """
    rows = []
    for index, case in enumerate(cases, 1):
        card, error = None, None
        try:
            card = analyze_ticket(case["text"], client=client)
        except Exception as exc:  # одно упавшее обращение не должно останавливать прогон
            logger.error("Тестовое обращение %s: %s", case["id"], exc)
            error = str(exc) or exc.__class__.__name__
        rows.append(
            {
                "case": case,
                "card": card,
                "error": error,
                "match": card is not None and card.category.value == case["expected"],
            }
        )
        if on_progress:
            on_progress(index, len(cases), case)
    return rows
