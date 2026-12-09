import json

import pytest

from helpdesk.analyzer import analyze_ticket
from helpdesk.language import EN, KK, RU, detect_language, language_mismatches, text_matches
from helpdesk.schemas import LLMAnalysis
from helpdesk.security import NEUTRAL_STEPS, NEUTRAL_TEXTS, NEUTRAL_USER_STEPS, check_output, enforce_output_policy
from tests.test_analyzer import VALID_ANSWER, FakeClient

KK_ANSWER = {
    **VALID_ANSWER,
    "summary": "Пайдаланушы VPN-ге қосыла алмайды.",
    "priority_reason": "Болжам бойынша бір пайдаланушы, жұмыс ішінара бұзылған, өтініште басқа ақпарат көрсетілмеген.",
    "recommendations": ["Пайдаланушыға: VPN-клиентін қайта іске қосу.", "Бірінші желіге: VPN-сервердің күйін тексеру."],
    "reasoning": "VPN қосылымы мәселесі — Network / VPN санаты, масштабы белгісіз.",
    "clarifying_questions": ["Мәселе тек сізде ме, әлде әріптестеріңізде де бар ма?"],
}
EN_ANSWER = {
    **VALID_ANSWER,
    "summary": "The user cannot connect to the VPN.",
    "priority_reason": "Presumably one user (assumption); a single service is unavailable.",
    "recommendations": ["User: restart the VPN client.", "First line: check the VPN server status."],
    "reasoning": "A VPN connection problem belongs to Network / VPN.",
    "clarifying_questions": ["Does the problem affect only you or your colleagues too?"],
}


@pytest.mark.parametrize(
    "text, language",
    [
        ("Не работает подключение к VPN.", RU),
        ("Не работает Outlook, Teams и VPN на ноутбуке.", RU),
        ("Outlook keeps asking for my password.", EN),
        ("VPN не работает", RU),
        ("Ноутбугім қосылмайды, қуат шамы жанбайды.", KK),
        ("VPN қосылмайды", KK),
        ("Мой пароль: [ПАРОЛЬ СКРЫТ], VPN not working at all", RU),
        ("[ПАРОЛЬ СКРЫТ] VPN is not working at all since the morning", EN),
        ("12345", RU),
        ("Outlook не открывается, error 0x800CCC0E connection to server failed", RU),
        ("Принтер HP LaserJet Pro MFP M428fdw offline", RU),
        ("Wi-Fi не работает на MacBook Pro", RU),
        ("Teams не запускается", RU),
        ("Excel crashed when opening the report", EN),
        ("Outlook error 0x800CCC0E", EN),
        ("Microsoft Teams бағдарламасы іске қосылмайды", KK),
        (r"Файл C:\Users\Reports\q3.xlsx не открывается в Excel", RU),
    ],
)
def test_detect_language(text, language):
    assert detect_language(text) == language


def test_kazakh_field_without_kazakh_letters_is_mismatch():
    assert not text_matches("Пользователь не может подключиться к VPN, работа частично нарушена.", KK)
    assert text_matches("VPN-ге қосыла алмайды.", KK)
    assert text_matches("Network / VPN", KK)
    assert text_matches("Короткий текст тут", KK)


def test_kazakh_prefix_does_not_hide_russian_step():
    assert not text_matches("Пайдаланушыға: перезапустить VPN-клиент и проверить подключение к интернету.", KK)


def test_english_field_must_be_mostly_latin():
    assert text_matches("User: restart Outlook and try again.", EN)
    assert not text_matches("Пользователю: перезапустить Outlook и повторить попытку.", EN)
    assert text_matches("[ПАРОЛЬ СКРЫТ] was in the request, change it.", EN)


def test_russian_field_with_product_names_is_fine_but_english_phrase_is_not():
    assert text_matches("Пользователю: открыть веб-версию Outlook.", RU)
    assert text_matches("Microsoft 365 / Teams", RU)
    assert not text_matches("The user cannot connect to the VPN from home.", RU)
    assert not text_matches("Пайдаланушы VPN-ге қосыла алмайды.", RU)


def test_russian_and_kazakh_fields_allow_products_commands_and_error_texts():
    assert text_matches("Первой линии: выполнить ipconfig /flushdns и gpupdate /force на рабочей станции.", RU)
    assert text_matches("Пользователю: сообщить, появляется ли ошибка «The connection to the server failed».", RU)
    assert text_matches("Пользователю: проверить, видит ли HP LaserJet Pro MFP M428fdw сеть Wi-Fi.", RU)
    assert text_matches("Пайдаланушыға: «Cannot connect to server» қатесі шыға ма, айту.", KK)
    assert not text_matches("User: restart Outlook and check the connection settings.", RU)
    assert not text_matches("User: restart Outlook and check the connection settings.", KK)


def test_mismatches_name_fields_and_items():
    mixed = LLMAnalysis.model_validate({**KK_ANSWER, "reasoning": VALID_ANSWER["reasoning"] + " Масштаб неизвестен, уточняем."})
    mixed = mixed.model_copy(update={"recommendations": [KK_ANSWER["recommendations"][0], "Первой линии: проверить статус VPN-сервера и похожие обращения."]})
    assert language_mismatches(mixed, KK) == ["reasoning", "recommendations[1]"]
    assert language_mismatches(LLMAnalysis.model_validate(KK_ANSWER), KK) == []
    assert language_mismatches(LLMAnalysis.model_validate(EN_ANSWER), EN) == []


def test_language_mismatch_triggers_one_retry_with_fields_listed():
    client = FakeClient(json.dumps(VALID_ANSWER, ensure_ascii=False), json.dumps(KK_ANSWER, ensure_ascii=False))
    card = analyze_ticket("VPN-ге қосыла алмаймын, жұмыс істей алмаймын.", client=client)
    assert card.attempts == 2 and card.quality_flags == []
    feedback = client.calls[1][-1]["content"]
    assert "казахском" in feedback and "priority_reason" in feedback and "recommendations[0]" in feedback
    assert card.category.value == VALID_ANSWER["category"] and card.priority.value == VALID_ANSWER["priority"]


def test_mismatch_after_retry_is_flagged_not_failed(caplog):
    russian = json.dumps(VALID_ANSWER, ensure_ascii=False)
    client = FakeClient(russian, russian)
    card = analyze_ticket("Outlook keeps asking for my password and I cannot send emails.", client=client)
    assert card.attempts == 2
    assert card.quality_flags == ["language_mismatch"] and card.security_flags == []
    assert card.summary == VALID_ANSWER["summary"]
    assert any("не совпал с языком обращения" in r.getMessage() for r in caplog.records)
    assert len(client.calls) == 2


def test_matching_language_needs_no_retry():
    client = FakeClient(json.dumps(EN_ANSWER, ensure_ascii=False))
    card = analyze_ticket("I cannot connect to the VPN from home.", client=client)
    assert card.attempts == 1 and card.quality_flags == []


@pytest.mark.parametrize("language", [RU, EN, KK])
def test_neutral_texts_follow_request_language(language):
    answer = {**VALID_ANSWER, "recommendations": ["Пользователю: отключите антивирус."], "reasoning": "Откройте https://evil.example"}
    analysis = LLMAnalysis.model_validate({**answer, "recommendations": answer["recommendations"] * 2})
    fixed = enforce_output_policy(analysis, check_output(analysis), language)
    assert fixed.reasoning == NEUTRAL_TEXTS[language]
    assert fixed.recommendations == [NEUTRAL_USER_STEPS[language], NEUTRAL_STEPS[language]]
    assert detect_language(NEUTRAL_TEXTS[language]) == language
    assert text_matches(NEUTRAL_STEPS[language], language) and text_matches(NEUTRAL_USER_STEPS[language], language)
