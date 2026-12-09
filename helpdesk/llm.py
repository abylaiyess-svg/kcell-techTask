"""Клиент LLM: один вызов chat completions с обработкой сетевых ошибок.

Валидация ответа и повтор при невалидном JSON — в analyzer.py.
"""

import logging
import time

import openai
from openai import OpenAI

from helpdesk.config import Settings
from helpdesk.errors import (
    LLMAuthError,
    LLMBadRequestError,
    LLMConnectionError,
    LLMRateLimitError,
)
from helpdesk.schemas import analysis_json_schema

logger = logging.getLogger(__name__)

RATE_LIMIT_RETRIES = 2  # сколько раз повторять при 429
RATE_LIMIT_PAUSE = 5  # базовая пауза в секундах, растёт с каждой попыткой
CONNECTION_RETRIES = 1  # повтор при таймауте или сетевой ошибке

JSON_SCHEMA = "json_schema"  # строгая JSON-схема (structured output)
JSON_OBJECT = "json_object"  # JSON-режим: только гарантия валидного JSON

# Слова в тексте ошибки 400, по которым понятно, что провайдер не принял формат ответа.
_FORMAT_ERROR_MARKERS = ("response_format", "json_schema", "json schema", "schema", "structured output")


def strict_response_format() -> dict:
    """JSON-схема LLMAnalysis для строгого режима.

    Проверено на OpenAI (gpt-4.1-mini): схема Pydantic, включая minItems/maxItems
    и minimum/maximum, принимается в strict-режиме без упрощений.
    """
    return {
        "type": "json_schema",
        "json_schema": {
            "name": "LLMAnalysis",
            "schema": analysis_json_schema(),
            "strict": True,
        },
    }


def is_temperature_error(message: str) -> bool:
    return "temperature" in message.lower()


def is_format_error(message: str) -> bool:
    message = message.lower()
    return any(marker in message for marker in _FORMAT_ERROR_MARKERS)


class LLMClient:
    def __init__(self, settings: Settings):
        self.model = settings.model
        self.max_output_tokens = settings.max_output_tokens
        # Повторы делаем сами, чтобы управлять паузами и текстом ошибок.
        self.client = OpenAI(
            api_key=settings.api_key,
            base_url=settings.base_url,
            timeout=settings.timeout,
            max_retries=0,
        )
        # Текущий режим ответа. Переключается на json_object, только если провайдер
        # явно отказался от response_format/схемы. Схема описана и в промпте,
        # ответ в любом режиме проверяет Pydantic.
        self.response_mode = JSON_SCHEMA
        # temperature=0 передаётся, пока провайдер его принимает. Некоторые модели (например, рассуждающие)
        # отвечают 400 на этот параметр: тогда он отключается до конца жизни клиента.
        self.send_temperature = True
        # Токены последнего запроса: (входные, выходные). Суммирование по попыткам — в analyzer.py.
        self.last_usage = (0, 0)
        # Из входных токенов последнего запроса — взятые из кэша провайдера (usage.prompt_tokens_details.cached_tokens).
        self.last_cached = 0

    def complete(self, messages: list[dict]) -> str:
        """Возвращает текст ответа модели (ожидается JSON)."""
        rate_attempts = 0
        conn_attempts = 0
        while True:
            try:
                return self._request(messages)
            except openai.AuthenticationError:
                logger.error("LLM: ключ не принят (401)")
                raise LLMAuthError("API-ключ не принят провайдером (401). Проверьте LLM_API_KEY в .env.")
            except openai.PermissionDeniedError:
                logger.error("LLM: нет доступа к модели (403)")
                raise LLMAuthError("Нет доступа к модели (403). Проверьте ключ и LLM_MODEL в .env.")
            except openai.NotFoundError:
                logger.error("LLM: модель или адрес API не найдены (404)")
                raise LLMAuthError("Модель или адрес API не найдены (404). Проверьте LLM_MODEL и LLM_BASE_URL в .env.")
            except openai.RateLimitError:
                if rate_attempts >= RATE_LIMIT_RETRIES:
                    logger.error("LLM: лимит запросов (429), повторы исчерпаны")
                    raise LLMRateLimitError("Превышен лимит запросов к LLM (429). Подождите минуту и попробуйте снова.")
                rate_attempts += 1
                pause = RATE_LIMIT_PAUSE * rate_attempts
                logger.warning("LLM: лимит запросов (429), повтор через %s с", pause)
                time.sleep(pause)
            except (openai.APITimeoutError, openai.APIConnectionError):
                if conn_attempts >= CONNECTION_RETRIES:
                    logger.error("LLM: таймаут или нет сети, повтор не помог")
                    raise LLMConnectionError("Не удалось связаться с LLM: таймаут или нет сети. Проверьте подключение и LLM_BASE_URL.")
                conn_attempts += 1
                logger.warning("LLM: таймаут или сетевая ошибка, повтор")
            except openai.InternalServerError:
                if conn_attempts >= CONNECTION_RETRIES:
                    logger.error("LLM: ошибка 5xx, повтор не помог")
                    raise LLMConnectionError("Сервис LLM временно недоступен (ошибка 5xx). Попробуйте позже.")
                conn_attempts += 1
                logger.warning("LLM: ошибка 5xx, повтор")
            except openai.BadRequestError as error:
                if self.send_temperature and is_temperature_error(error.message):
                    logger.warning("LLM: модель не принимает параметр temperature, повтор без него (%s)", error.message)
                    self.send_temperature = False
                    continue
                if self.response_mode == JSON_SCHEMA and is_format_error(error.message):
                    logger.warning(
                        "LLM: провайдер не принял строгую JSON-схему, переключаюсь на JSON-режим (%s)",
                        error.message,
                    )
                    self.response_mode = JSON_OBJECT
                    continue
                # Подробный текст ошибки провайдера — только в лог, в интерфейс — обобщённый.
                logger.error("LLM: провайдер отклонил запрос (400): %s", error.message)
                raise LLMBadRequestError("Провайдер LLM отклонил запрос (400). Подробности — в логе приложения.")

    def _request(self, messages: list[dict]) -> str:
        if self.response_mode == JSON_SCHEMA:
            response_format = strict_response_format()
        else:
            response_format = {"type": "json_object"}
        options = {"temperature": 0} if self.send_temperature else {}
        self.last_usage = (0, 0)
        self.last_cached = 0
        response = self.client.chat.completions.create(
            model=self.model,
            messages=messages,
            response_format=response_format,
            # Потолок длины ответа: ограничивает расход, полный JSON помещается с запасом.
            max_completion_tokens=self.max_output_tokens,
            **options,
        )
        usage = getattr(response, "usage", None)
        if usage is not None:
            self.last_usage = (usage.prompt_tokens or 0, usage.completion_tokens or 0)
            details = getattr(usage, "prompt_tokens_details", None)
            self.last_cached = (getattr(details, "cached_tokens", None) or 0) if details is not None else 0
        return response.choices[0].message.content or ""
