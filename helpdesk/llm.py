"""Клиент LLM: один вызов chat completions с обработкой сетевых ошибок.

Валидация ответа и повтор при невалидном JSON — в analyzer.py.
"""

import time

import openai
from openai import OpenAI

from helpdesk.config import Settings
from helpdesk.errors import LLMAuthError, LLMConnectionError, LLMRateLimitError
from helpdesk.schemas import LLMAnalysis

RATE_LIMIT_RETRIES = 2  # сколько раз повторять при 429
RATE_LIMIT_PAUSE = 5  # базовая пауза в секундах, растёт с каждой попыткой
CONNECTION_RETRIES = 1  # повтор при таймауте или сетевой ошибке


def _strict_schema() -> dict:
    """JSON-схема LLMAnalysis для structured output (strict-режим OpenAI)."""
    return {
        "type": "json_schema",
        "json_schema": {
            "name": "LLMAnalysis",
            "schema": LLMAnalysis.model_json_schema(),
            "strict": True,
        },
    }


class LLMClient:
    def __init__(self, settings: Settings):
        self.model = settings.model
        # Повторы делаем сами, чтобы управлять паузами и текстом ошибок.
        self.client = OpenAI(
            api_key=settings.api_key,
            base_url=settings.base_url,
            timeout=settings.timeout,
            max_retries=0,
        )
        # Если провайдер не поддерживает json_schema, переключаемся на json_object
        # (схема всё равно описана в системном промпте и проверяется Pydantic).
        self.use_json_schema = True

    def complete(self, messages: list[dict]) -> str:
        """Возвращает текст ответа модели (ожидается JSON)."""
        rate_attempts = 0
        conn_attempts = 0
        while True:
            try:
                return self._request(messages)
            except openai.AuthenticationError:
                raise LLMAuthError("API-ключ не принят провайдером (401). Проверьте LLM_API_KEY в .env.")
            except openai.PermissionDeniedError:
                raise LLMAuthError("Нет доступа к модели (403). Проверьте ключ и LLM_MODEL в .env.")
            except openai.NotFoundError:
                raise LLMAuthError("Модель или адрес API не найдены (404). Проверьте LLM_MODEL и LLM_BASE_URL в .env.")
            except openai.RateLimitError:
                if rate_attempts >= RATE_LIMIT_RETRIES:
                    raise LLMRateLimitError("Превышен лимит запросов к LLM (429). Подождите минуту и попробуйте снова.")
                rate_attempts += 1
                time.sleep(RATE_LIMIT_PAUSE * rate_attempts)
            except (openai.APITimeoutError, openai.APIConnectionError):
                if conn_attempts >= CONNECTION_RETRIES:
                    raise LLMConnectionError("Не удалось связаться с LLM: таймаут или нет сети. Проверьте подключение и LLM_BASE_URL.")
                conn_attempts += 1
            except openai.InternalServerError:
                if conn_attempts >= CONNECTION_RETRIES:
                    raise LLMConnectionError("Сервис LLM временно недоступен (ошибка 5xx). Попробуйте позже.")
                conn_attempts += 1
            except openai.BadRequestError:
                if not self.use_json_schema:
                    raise
                # Скорее всего, провайдер не умеет json_schema — пробуем JSON-режим.
                self.use_json_schema = False

    def _request(self, messages: list[dict]) -> str:
        response_format = _strict_schema() if self.use_json_schema else {"type": "json_object"}
        response = self.client.chat.completions.create(
            model=self.model,
            messages=messages,
            temperature=0,
            response_format=response_format,
        )
        return response.choices[0].message.content or ""
