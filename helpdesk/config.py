"""Чтение настроек из переменных окружения (.env)."""

import logging
import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

from helpdesk.errors import ConfigError
from helpdesk.security import SecretsLogFilter, load_limits


@dataclass(frozen=True)
class Settings:
    api_key: str
    model: str
    base_url: str | None
    timeout: float
    max_output_tokens: int = 3000


def _read(name: str) -> str:
    """Значение из переменных окружения (.env), иначе из секретов Streamlit (облачное развёртывание)."""
    value = os.getenv(name, "").strip()
    if value:
        return value
    if not any(path.exists() for path in (Path(".streamlit/secrets.toml"), Path.home() / ".streamlit/secrets.toml")):
        return ""
    try:
        import streamlit as st

        return str(st.secrets.get(name, "")).strip()
    except Exception:  # секреты недоступны вне Streamlit или файл повреждён
        return ""


@dataclass
class Prices:
    """Цена за миллион токенов в долларах. None — цена не задана, стоимость не показывается."""

    input_per_million: float | None = None
    output_per_million: float | None = None
    cached_input_per_million: float | None = None  # не задана — кэшированные токены по цене обычных входных

    @property
    def known(self) -> bool:
        return self.input_per_million is not None and self.output_per_million is not None

    def cost(self, prompt_tokens: int, completion_tokens: int, cached_tokens: int = 0) -> float | None:
        """Стоимость в долларах. cached_tokens — часть prompt_tokens, взятая из кэша провайдера."""
        if not self.known:
            return None
        cached_price = self.input_per_million if self.cached_input_per_million is None else self.cached_input_per_million
        cached = min(cached_tokens, prompt_tokens)
        return (
            (prompt_tokens - cached) * self.input_per_million
            + cached * cached_price
            + completion_tokens * self.output_per_million
        ) / 1_000_000


def _price(name: str) -> float | None:
    raw = _read(name)
    if not raw:
        return None
    try:
        return float(raw.replace(",", "."))
    except ValueError:
        raise ConfigError(f"{name} должен быть числом (цена за миллион токенов в долларах), сейчас: {raw!r}")


def load_prices() -> Prices:
    """Цены из окружения: LLM_PRICE_INPUT_PER_1M, LLM_PRICE_OUTPUT_PER_1M и необязательная
    LLM_PRICE_CACHED_INPUT_PER_1M. В коде приложения цены не хранятся."""
    load_dotenv()
    return Prices(
        _price("LLM_PRICE_INPUT_PER_1M"), _price("LLM_PRICE_OUTPUT_PER_1M"), _price("LLM_PRICE_CACHED_INPUT_PER_1M")
    )


def load_settings() -> Settings:
    load_dotenv()

    api_key = _read("LLM_API_KEY")
    model = _read("LLM_MODEL")
    base_url = _read("LLM_BASE_URL") or None

    missing = [name for name, value in (("LLM_API_KEY", api_key), ("LLM_MODEL", model)) if not value]
    if missing:
        raise ConfigError(
            "Не заданы переменные окружения: "
            + ", ".join(missing)
            + ". Скопируйте .env.example в .env и заполните их."
        )

    raw_timeout = _read("LLM_TIMEOUT") or "30"
    try:
        timeout = float(raw_timeout)
    except ValueError:
        raise ConfigError(f"LLM_TIMEOUT должен быть числом секунд, сейчас: {raw_timeout!r}")

    return Settings(
        api_key=api_key,
        model=model,
        base_url=base_url,
        timeout=timeout,
        max_output_tokens=load_limits().max_output_tokens,
    )


def setup_logging() -> None:
    """Логи в консоль. Текст обращений и ключ в лог не пишутся; ключи в тексте ошибок маскируются фильтром."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)
    api_key = _read("LLM_API_KEY")
    for handler in logging.getLogger().handlers:
        if not any(isinstance(f, SecretsLogFilter) for f in handler.filters):
            handler.addFilter(SecretsLogFilter([api_key]))
