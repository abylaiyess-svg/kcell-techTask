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
