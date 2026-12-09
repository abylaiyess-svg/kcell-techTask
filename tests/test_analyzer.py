"""Тесты analyze_ticket с замоканным LLM (сеть не используется)."""

import json
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from helpdesk.analyzer import analyze_ticket, prepare_text  # noqa: E402
from helpdesk.errors import InputValidationError, LLMResponseError  # noqa: E402
from helpdesk.schemas import LLMAnalysis  # noqa: E402

VALID_ANSWER = {
    "summary": "Не работает VPN.",
    "category": "Network / VPN",
    "type": "Incident",
    "priority": "Medium",
    "priority_reason": "Затронут один пользователь.",
    "recommendations": ["Перезапустить VPN-клиент.", "Проверить интернет."],
    "reasoning": "Упоминается VPN.",
    "confidence": 0.6,
    "needs_clarification": True,
    "clarifying_questions": ["Какой текст ошибки?"],
}


class FakeClient:
    """Возвращает заранее заданные ответы по очереди и считает вызовы."""

    def __init__(self, *answers: str):
        self.answers = list(answers)
        self.calls: list[list[dict]] = []

    def complete(self, messages: list[dict]) -> str:
        self.calls.append(messages)
        return self.answers.pop(0)


def test_valid_answer_becomes_ticket_card():
    client = FakeClient(json.dumps(VALID_ANSWER, ensure_ascii=False))
    card = analyze_ticket("Не работает подключение к VPN.", client=client)

    assert card.category.value == "Network / VPN"
    assert card.assignment_group == "Сетевая поддержка"
    assert card.status == "New"
    assert card.original_text == "Не работает подключение к VPN."
    assert card.created_at
    assert len(client.calls) == 1


def test_invalid_answer_triggers_retry_and_second_is_accepted():
    client = FakeClient("это не JSON", json.dumps(VALID_ANSWER, ensure_ascii=False))
    card = analyze_ticket("Не работает подключение к VPN.", client=client)

    assert card.priority.value == "Medium"
    assert len(client.calls) == 2
    # Во втором запросе модели передан текст ошибки валидации.
    assert "не прошёл проверку схемы" in client.calls[1][-1]["content"]


def test_two_invalid_answers_raise_own_error():
    client = FakeClient("{}", "{\"category\": \"Network / VPN\"}")
    with pytest.raises(LLMResponseError):
        analyze_ticket("Не работает подключение к VPN.", client=client)
    assert len(client.calls) == 2


@pytest.mark.parametrize("text", ["", "   ", "abc"])
def test_empty_or_short_input_rejected_without_llm(text):
    client = FakeClient()
    with pytest.raises(InputValidationError):
        analyze_ticket(text, client=client)
    assert client.calls == []


def test_category_outside_enum_fails_validation():
    bad = dict(VALID_ANSWER, category="Принтеры")
    with pytest.raises(ValidationError):
        LLMAnalysis.model_validate(bad)


def test_long_text_is_truncated_with_warning():
    text, warning = prepare_text("а" * 5000)
    assert len(text) == 4000
    assert warning


def test_markdown_wrapped_json_is_accepted():
    raw = "```json\n" + json.dumps(VALID_ANSWER, ensure_ascii=False) + "\n```"
    card = analyze_ticket("Не работает подключение к VPN.", client=FakeClient(raw))
    assert card.category.value == "Network / VPN"
