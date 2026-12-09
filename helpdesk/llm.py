import logging
import threading
import time
from dataclasses import dataclass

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

RATE_LIMIT_RETRIES = 2
RATE_LIMIT_PAUSE = 5
CONNECTION_RETRIES = 1

JSON_SCHEMA = "json_schema"
JSON_OBJECT = "json_object"

_FORMAT_ERROR_MARKERS = ("response_format", "json_schema", "json schema", "schema", "structured output")


@dataclass(frozen=True)
class Completion:
    text: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cached_tokens: int = 0
    response_mode: str = JSON_SCHEMA


def strict_response_format() -> dict:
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
        self.client = OpenAI(
            api_key=settings.api_key,
            base_url=settings.base_url,
            timeout=settings.timeout,
            max_retries=0,
        )
        self.response_mode = JSON_SCHEMA
        self.send_temperature = True
        self._lock = threading.Lock()

    def _provider_options(self) -> tuple[str, bool]:
        with self._lock:
            return self.response_mode, self.send_temperature

    def _disable_temperature(self) -> None:
        with self._lock:
            self.send_temperature = False

    def _fall_back_to_json_object(self) -> None:
        with self._lock:
            self.response_mode = JSON_OBJECT

    def complete(self, messages: list[dict]) -> Completion:
        rate_attempts = 0
        conn_attempts = 0
        while True:
            mode, temperature = self._provider_options()
            try:
                return self._request(messages, mode, temperature)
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
                if temperature and is_temperature_error(error.message):
                    logger.warning("LLM: модель не принимает параметр temperature, повтор без него (%s)", error.message)
                    self._disable_temperature()
                    continue
                if mode == JSON_SCHEMA and is_format_error(error.message):
                    logger.warning(
                        "LLM: провайдер не принял строгую JSON-схему, переключаюсь на JSON-режим (%s)",
                        error.message,
                    )
                    self._fall_back_to_json_object()
                    continue
                logger.error("LLM: провайдер отклонил запрос (400): %s", error.message)
                raise LLMBadRequestError("Провайдер LLM отклонил запрос (400). Подробности — в логе приложения.")

    def _request(self, messages: list[dict], mode: str, temperature: bool) -> Completion:
        if mode == JSON_SCHEMA:
            response_format = strict_response_format()
        else:
            response_format = {"type": "json_object"}
        options = {"temperature": 0} if temperature else {}
        response = self.client.chat.completions.create(
            model=self.model,
            messages=messages,
            response_format=response_format,
            max_completion_tokens=self.max_output_tokens,
            **options,
        )
        text = response.choices[0].message.content or ""
        usage = getattr(response, "usage", None)
        if usage is None:
            return Completion(text, response_mode=mode)
        details = getattr(usage, "prompt_tokens_details", None)
        return Completion(
            text,
            prompt_tokens=usage.prompt_tokens or 0,
            completion_tokens=usage.completion_tokens or 0,
            cached_tokens=(getattr(details, "cached_tokens", None) or 0) if details is not None else 0,
            response_mode=mode,
        )
