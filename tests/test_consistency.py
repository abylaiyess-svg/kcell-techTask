import json

import pytest

from helpdesk.analyzer import analyze_ticket
from helpdesk.consistency import factor_text_conflicts
from helpdesk.schemas import LLMAnalysis
from tests.test_analyzer import VALID_ANSWER, FakeClient

LOCKED = {
    **VALID_ANSWER,
    "category": "Active Directory / учётные записи",
    "scale": "one_user",
    "work_blocked": "fully",
    "workaround": "none",
    "priority": "High",
    "needs_clarification": False,
    "clarifying_questions": [],
    "priority_reason": "Проблема личная, учётная запись заблокирована, работа остановлена полностью. "
    "Обходной путь в обращении не указан.",
}


def _analysis(**update):
    return LLMAnalysis.model_validate({**LOCKED, **update})


@pytest.mark.parametrize(
    "update",
    [
        {},
        {"workaround": "available"},
        {"priority_reason": "One user, work is fully blocked; no workaround is mentioned in the request."},
        {"priority_reason": "Жұмыс толық тоқтады, балама жол өтініште көрсетілмеген."},
    ],
)
def test_factor_set_but_reason_says_not_stated_is_conflict(update):
    assert factor_text_conflicts(_analysis(**update)) == ["workaround"]


@pytest.mark.parametrize(
    "update",
    [
        {"workaround": "unknown"},
        {"workaround": "none", "priority_reason": "Пользователь пишет, что другого способа войти нет. Масштаб не указан."},
        {"workaround": "available", "priority_reason": "Обходной путь — веб-версия Outlook, масштаб не указан."},
    ],
)
def test_consistent_factor_is_not_conflict(update):
    assert factor_text_conflicts(_analysis(**update)) == []


def test_conflict_triggers_one_retry_and_priority_is_left_to_model():
    fixed = {**LOCKED, "workaround": "unknown"}
    client = FakeClient(json.dumps(LOCKED, ensure_ascii=False), json.dumps(fixed, ensure_ascii=False))
    card = analyze_ticket("Не могу войти в Windows: учётная запись заблокирована.", client=client)
    assert card.attempts == 2 and card.workaround.value == "unknown" and card.priority.value == "High"
    assert "workaround" in client.calls[1][-1]["content"] and card.quality_flags == []


def test_conflict_left_after_retry_is_flagged(caplog):
    answer = json.dumps(LOCKED, ensure_ascii=False)
    card = analyze_ticket("Не могу войти в Windows: учётная запись заблокирована.", client=FakeClient(answer, answer))
    assert card.attempts == 2 and card.workaround.value == "none" and "factor_conflict" in card.quality_flags
