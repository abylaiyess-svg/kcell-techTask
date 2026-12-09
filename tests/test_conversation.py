from types import SimpleNamespace

from helpdesk.conversation import NEW_TICKET, REPLY, merged_clarifications, reply_target, target_label
from helpdesk.schemas import LLMAnalysis
from tests.test_analyzer import VALID_ANSWER


def _card(**update):
    analysis = LLMAnalysis.model_validate({**VALID_ANSWER, **update})
    return SimpleNamespace(summary=analysis.summary, original_text="Не работает VPN.",
                           priority=analysis.priority, category=analysis.category)


OPEN = {"id": "t1", "card": None}


def test_reply_is_default_when_ticket_waits_for_answers():
    assert reply_target(OPEN, REPLY) is OPEN
    assert reply_target(OPEN, None) is OPEN


def test_user_can_start_new_ticket_while_another_waits():
    assert reply_target(OPEN, NEW_TICKET) is None


def test_without_open_ticket_message_is_always_new():
    assert reply_target(None, REPLY) is None
    assert reply_target(None, NEW_TICKET) is None


def test_choice_does_not_depend_on_message_text():
    import inspect

    assert "text" not in inspect.signature(reply_target).parameters


def test_clarifications_accumulate():
    assert merged_clarifications(None, "Только у меня") == "Только у меня"
    assert merged_clarifications("Только у меня", "С утра") == "Только у меня\nС утра"


def test_target_label_names_the_ticket():
    card = _card(summary="Пользователь не может подключиться к VPN из дома, работа частично нарушена " * 2)
    label = target_label(card)
    assert label.startswith("Ответ будет добавлен к заявке «Пользователь не может подключиться")
    assert "…»" in label
    assert label.endswith(f"({card.priority.value}, {card.category.value})")
