"""Тест разбора рекомендаций на шаги пользователя и первой линии."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from helpdesk.ui import split_recommendations  # noqa: E402


def test_split_recommendations_russian():
    user, support = split_recommendations(
        [
            "Пользователю: не повторять попытки входа.",
            "Первой линии: проверить причину блокировки.",
            "Первой линии: разблокировать после подтверждения личности.",
        ]
    )
    assert user == ["Не повторять попытки входа."]
    assert support == ["Проверить причину блокировки.", "Разблокировать после подтверждения личности."]


def test_split_recommendations_translated_prefixes():
    user, support = split_recommendations(
        [
            "User: restart Outlook.",
            "First line: check the account status.",
            "Пайдаланушыға: қуат сымын тексеру.",
            "Бірінші желіге: құрылғыны тексеру.",
        ]
    )
    assert user == ["Restart Outlook.", "Қуат сымын тексеру."]
    assert support == ["Check the account status.", "Құрылғыны тексеру."]


def test_step_without_prefix_goes_to_user_as_is():
    user, support = split_recommendations(["Попросить пользователя приложить скриншот."])
    assert user == ["Попросить пользователя приложить скриншот."]
    assert support == []


def test_only_support_steps():
    user, support = split_recommendations(["Первой линии: проверить сервер."])
    assert user == []
    assert support == ["Проверить сервер."]
