"""API на FastAPI с замоканным LLM (сеть не используется)."""

import json

import pytest
from fastapi.testclient import TestClient

import api
from helpdesk.errors import ConfigError
from helpdesk.security import GlobalLimiter, Limits
from tests.test_analyzer import VALID_ANSWER, FakeClient


@pytest.fixture
def client(monkeypatch):
    fake = FakeClient(*[json.dumps(VALID_ANSWER, ensure_ascii=False)] * 5)
    api.app.dependency_overrides[api.get_client] = lambda: fake
    api.app.dependency_overrides[api.get_limiter] = lambda: GlobalLimiter(100)
    monkeypatch.setattr(api, "LIMITS", Limits(session_max=2, min_interval=0, global_per_hour=100))
    api._sessions.clear()
    yield TestClient(api.app), fake
    api.app.dependency_overrides = {}
    api._sessions.clear()


def test_analyze_returns_ticket_card_with_masking(client):
    http, fake = client
    response = http.post("/analyze", json={"text": "Не работает VPN, мой пароль: Qwerty-12345"})
    assert response.status_code == 200
    card = response.json()
    assert card["category"] == "Network / VPN" and card["assignment_group"] == "Сетевая поддержка"
    assert card["masked_data"] == ["пароль"]
    assert "Qwerty-12345" not in response.text
    assert "Qwerty-12345" not in json.dumps(fake.calls, ensure_ascii=False)  # в LLM ушёл замаскированный текст


def test_clarifications_are_passed_as_separate_block(client):
    http, fake = client
    response = http.post("/analyze", json={"text": "Не работает VPN.", "clarifications": "Только у меня."})
    assert response.status_code == 200 and response.json()["clarifications"] == "Только у меня."
    assert "УТОЧНЕНИЯ" in fake.calls[0][-1]["content"]


def test_short_text_is_422_and_llm_is_not_called(client):
    http, fake = client
    response = http.post("/analyze", json={"text": "abc"})
    assert response.status_code == 422 and not fake.calls


def test_session_limit_is_429(client):
    http, _ = client
    for _ in range(2):
        assert http.post("/analyze", json={"text": "Не работает VPN."}).status_code == 200
    response = http.post("/analyze", json={"text": "Не работает VPN."})
    assert response.status_code == 429 and "лимит" in response.json()["detail"]


def test_missing_config_is_503_without_details(client):
    http, _ = client

    def broken():
        raise ConfigError("Не заданы переменные окружения: LLM_API_KEY")

    api.app.dependency_overrides[api.get_client] = broken
    response = http.post("/analyze", json={"text": "Не работает VPN."})
    assert response.status_code == 503


def test_health(client):
    http, _ = client
    response = http.get("/health")
    assert response.status_code == 200 and response.json()["status"] == "ok"
    assert "api_key" not in response.text.lower()


def test_responses_declare_utf8(client):
    http, _ = client
    for response in (http.get("/health"), http.post("/analyze", json={"text": "abc"})):
        assert response.headers["content-type"] == "application/json; charset=utf-8"
