import json
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from helpdesk.analyzer import analyze_ticket, prepare_text
from helpdesk.errors import InputValidationError, LLMResponseError
from helpdesk.llm import Completion
from helpdesk.schemas import LLMAnalysis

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
    model = "fake-model"
    response_mode = "json_schema"

    def __init__(self, *answers: str):
        self.answers = list(answers)
        self.calls: list[list[dict]] = []

    def usage(self) -> dict:
        return {}

    def complete(self, messages: list[dict]) -> Completion:
        usage = self.usage()
        self.calls.append(messages)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return Completion(answer, **usage)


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


def test_clarification_flag_without_questions_triggers_retry():
    inconsistent = dict(VALID_ANSWER, clarifying_questions=[])
    client = FakeClient(
        json.dumps(inconsistent, ensure_ascii=False), json.dumps(VALID_ANSWER, ensure_ascii=False)
    )
    card = analyze_ticket("Не работает подключение к VPN.", client=client)

    assert len(client.calls) == 2
    assert "clarifying_questions" in client.calls[1][-1]["content"]
    assert card.attempts == 2


def test_clarification_flag_without_questions_fails_validation():
    with pytest.raises(ValidationError):
        LLMAnalysis.model_validate(dict(VALID_ANSWER, clarifying_questions=[]))
    with pytest.raises(ValidationError):
        LLMAnalysis.model_validate(dict(VALID_ANSWER, needs_clarification=False, confidence=0.9))
    with pytest.raises(ValidationError):
        LLMAnalysis.model_validate(dict(VALID_ANSWER, summary="   "))


def test_confidence_checks_only_range():
    LLMAnalysis.model_validate(dict(VALID_ANSWER, confidence=0.8))
    LLMAnalysis.model_validate(
        dict(VALID_ANSWER, needs_clarification=False, clarifying_questions=[], confidence=0.5)
    )
    for bad in (-0.1, 1.1):
        with pytest.raises(ValidationError):
            LLMAnalysis.model_validate(dict(VALID_ANSWER, confidence=bad))


def test_clarifications_are_sent_and_saved():
    client = FakeClient(json.dumps(VALID_ANSWER, ensure_ascii=False))
    card = analyze_ticket(
        "Не работает подключение к VPN.",
        clarifications="Только у меня, ошибка 809.",
        client=client,
    )

    user_message = client.calls[0][-1]["content"]
    assert "Не работает подключение к VPN." in user_message
    assert "Уточнения пользователя" in user_message
    assert "Только у меня, ошибка 809." in user_message
    assert card.clarifications == "Только у меня, ошибка 809."
    assert card.original_text == "Не работает подключение к VPN."


def test_card_metadata_is_filled():
    client = FakeClient(json.dumps(VALID_ANSWER, ensure_ascii=False))
    card = analyze_ticket("Не работает подключение к VPN.", client=client)

    assert card.model == "fake-model"
    assert card.response_mode == "json_schema"
    assert card.latency_ms >= 0
    assert card.attempts == 1
    assert card.clarifications is None


def _bad_request(message: str):
    import openai

    error = openai.BadRequestError.__new__(openai.BadRequestError)
    Exception.__init__(error, message)
    error.message = message
    return error


def _real_client_with(side_effects):
    from helpdesk.config import Settings
    from helpdesk.llm import LLMClient

    client = LLMClient(Settings(api_key="test", model="test-model", base_url=None, timeout=5))
    calls = []

    def fake_create(**kwargs):
        calls.append(kwargs["response_format"]["type"])
        effect = side_effects.pop(0)
        if isinstance(effect, Exception):
            raise effect
        return effect

    client.client.chat.completions.create = fake_create
    return client, calls


def test_unrelated_400_does_not_switch_mode():
    from helpdesk.errors import LLMBadRequestError

    client, calls = _real_client_with([_bad_request("Invalid value for 'messages': too long")])
    with pytest.raises(LLMBadRequestError):
        client.complete([{"role": "user", "content": "x"}])
    assert client.response_mode == "json_schema"
    assert calls == ["json_schema"]


def test_format_400_switches_to_json_mode(caplog):
    from types import SimpleNamespace

    ok = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="{}"))])
    client, calls = _real_client_with(
        [_bad_request("response_format json_schema is not supported by this model"), ok]
    )
    with caplog.at_level("WARNING"):
        assert client.complete([{"role": "user", "content": "x"}]).response_mode == "json_object"
    assert client.response_mode == "json_object"
    assert calls == ["json_schema", "json_object"]
    assert any(record.levelname == "WARNING" for record in caplog.records)


def test_run_test_cases_continues_after_error():
    from helpdesk.analyzer import run_test_cases
    from helpdesk.errors import LLMConnectionError

    cases = [
        {"id": 1, "text": "Не работает подключение к VPN.", "expected": "Network / VPN"},
        {"id": 2, "text": "Не работает подключение к VPN.", "expected": "Network / VPN"},
        {"id": 3, "text": "Не работает подключение к VPN.", "expected": "Email / Outlook"},
    ]
    answer = json.dumps(VALID_ANSWER, ensure_ascii=False)
    client = FakeClient(answer, LLMConnectionError("нет сети"), answer)
    progress = []
    rows = run_test_cases(cases, client, on_progress=lambda done, total, case: progress.append(done))

    assert [row["error"] is None for row in rows] == [True, False, True]
    assert rows[1]["error"] == "нет сети"
    assert [row["match"] for row in rows] == [True, False, False]
    assert progress == [1, 2, 3]


def test_temperature_400_retries_without_temperature(caplog):
    from types import SimpleNamespace

    from helpdesk.config import Settings
    from helpdesk.llm import LLMClient

    client = LLMClient(Settings(api_key="test", model="test-model", base_url=None, timeout=5))
    seen = []
    usage = SimpleNamespace(prompt_tokens=100, completion_tokens=20)
    ok = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="{}"))], usage=usage)
    effects = [_bad_request("Unsupported value: 'temperature' does not support 0 with this model."), ok, ok]

    def create(**kwargs):
        seen.append("temperature" in kwargs)
        effect = effects.pop(0)
        if isinstance(effect, Exception):
            raise effect
        return effect

    client.client.chat.completions.create = create
    with caplog.at_level("WARNING"):
        assert client.complete([{"role": "user", "content": "x"}]).text == "{}"
        result = client.complete([{"role": "user", "content": "x"}])
    assert seen == [True, False, False]
    assert client.send_temperature is False and client.response_mode == "json_schema"
    assert (result.prompt_tokens, result.completion_tokens, result.response_mode) == (100, 20, "json_schema")
    assert not hasattr(client, "last_usage")
    assert any("temperature" in record.getMessage() for record in caplog.records)


def test_tokens_are_summed_over_attempts():
    class UsageClient(FakeClient):
        def usage(self):
            return {"prompt_tokens": 1000, "completion_tokens": 200} if not self.calls else {
                "prompt_tokens": 1500, "completion_tokens": 250}

    client = UsageClient("не JSON", json.dumps(VALID_ANSWER, ensure_ascii=False))
    card = analyze_ticket("Не работает подключение к VPN.", client=client)
    assert card.attempts == 2
    assert (card.prompt_tokens, card.completion_tokens) == (2500, 450)


def test_prices_give_cost_only_when_both_set():
    from helpdesk.config import Prices

    assert Prices().cost(1000, 100) is None
    assert Prices(0.4, None).cost(1000, 100) is None
    assert Prices(0.4, 1.6).cost(1_000_000, 500_000) == pytest.approx(1.2)


@pytest.mark.parametrize(
    "factors, priority",
    [
        ({"scale": "one_user"}, "Critical"),
        ({"work_blocked": "no"}, "Critical"),
        ({"work_blocked": "fully"}, "Low"),
    ],
)
def test_contradicting_factors_are_rejected(factors, priority):
    with pytest.raises(ValidationError):
        LLMAnalysis.model_validate({**VALID_ANSWER, **factors, "priority": priority})


def test_contradicting_factors_trigger_retry():
    bad = json.dumps({**VALID_ANSWER, "scale": "one_user", "priority": "Critical"}, ensure_ascii=False)
    good = json.dumps({**VALID_ANSWER, "scale": "one_user", "work_blocked": "partially"}, ensure_ascii=False)
    client = FakeClient(bad, good)
    card = analyze_ticket("Не работает подключение к VPN.", client=client)
    assert card.attempts == 2 and card.priority.value == "Medium" and card.scale.value == "one_user"
    assert "one_user" in client.calls[1][-1]["content"]


def test_factors_are_required_in_schema_and_shown_in_words():
    from helpdesk.schemas import analysis_json_schema
    from helpdesk.ui import factor_rows

    schema = analysis_json_schema()
    order = list(schema["properties"])
    assert {"scale", "work_blocked", "workaround", "service_critical"} <= set(schema["required"])
    assert order.index("service_critical") < order.index("priority")
    card = LLMAnalysis.model_validate({**VALID_ANSWER, "scale": "department", "work_blocked": "fully"})
    assert ("Масштаб", "отдел") in factor_rows(card) and ("Работа остановлена", "полностью") in factor_rows(card)


def test_cached_tokens_are_summed_into_card():
    class CachedClient(FakeClient):
        def usage(self):
            return {"prompt_tokens": 1000, "completion_tokens": 200, "cached_tokens": 0 if not self.calls else 768}

    client = CachedClient("не JSON", json.dumps(VALID_ANSWER, ensure_ascii=False))
    card = analyze_ticket("Не работает VPN.", client=client)
    assert card.attempts == 2 and card.prompt_tokens == 2000 and card.cached_tokens == 768


def test_parallel_requests_keep_their_own_usage_and_mode():
    import threading
    from concurrent.futures import ThreadPoolExecutor

    barrier = threading.Barrier(2)
    answer = json.dumps(VALID_ANSWER, ensure_ascii=False)
    usages = {
        "Не работает VPN у меня дома.": Completion(answer, 1111, 11, 100, "json_schema"),
        "Не открывается Outlook с утра.": Completion(answer, 2222, 22, 200, "json_object"),
    }

    class SharedClient:
        model = "fake-model"
        response_mode = "json_schema"

        def complete(self, messages):
            barrier.wait(timeout=5)
            text = next(t for t in usages if t in messages[-1]["content"])
            return usages[text]

    client = SharedClient()
    with ThreadPoolExecutor(max_workers=2) as pool:
        cards = dict(zip(usages, pool.map(lambda t: analyze_ticket(t, client=client), usages)))
    for text, usage in usages.items():
        card = cards[text]
        assert (card.prompt_tokens, card.completion_tokens, card.cached_tokens) == (
            usage.prompt_tokens, usage.completion_tokens, usage.cached_tokens)
        assert card.response_mode == usage.response_mode
