"""analyze_ticket(): проверка ввода → LLM → валидация → постобработка → карточка."""

from datetime import datetime, timezone

from pydantic import ValidationError

from helpdesk.config import load_settings
from helpdesk.errors import InputValidationError, LLMResponseError
from helpdesk.llm import LLMClient
from helpdesk.prompts import build_messages
from helpdesk.schemas import ASSIGNMENT_GROUPS, LLMAnalysis, TicketCard

MIN_LENGTH = 5
MAX_LENGTH = 4000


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


def run_analysis(text: str, client: LLMClient) -> LLMAnalysis:
    """Вызов LLM с одной повторной попыткой при невалидном ответе."""
    messages = build_messages(text)
    raw = client.complete(messages)
    try:
        return _parse(raw)
    except ValidationError as first_error:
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
            return _parse(raw)
        except ValidationError:
            raise LLMResponseError(
                "Модель вернула некорректный результат даже после повторной попытки. "
                "Попробуйте ещё раз или выберите другую модель."
            )


def build_card(analysis: LLMAnalysis, original_text: str) -> TicketCard:
    return TicketCard(
        **analysis.model_dump(),
        assignment_group=ASSIGNMENT_GROUPS[analysis.category],
        status="New",
        created_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        original_text=original_text,
    )


def analyze_ticket(text: str, client: LLMClient | None = None) -> TicketCard:
    """Главная функция: текст обращения → карточка заявки.

    client можно передать снаружи (в тестах — мок). Предупреждение об обрезке
    текста доступно через prepare_text().
    """
    clean_text, _ = prepare_text(text)
    if client is None:
        client = LLMClient(load_settings())
    analysis = run_analysis(clean_text, client)
    return build_card(analysis, clean_text)
