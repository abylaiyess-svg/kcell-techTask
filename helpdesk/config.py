"""Чтение настроек из переменных окружения (.env)."""

import logging
import os
from dataclasses import dataclass

from dotenv import load_dotenv

from helpdesk.errors import ConfigError


@dataclass(frozen=True)
class Settings:
    api_key: str
    model: str
    base_url: str | None
    timeout: float


def load_settings() -> Settings:
    load_dotenv()

    api_key = os.getenv("LLM_API_KEY", "").strip()
    model = os.getenv("LLM_MODEL", "").strip()
    base_url = os.getenv("LLM_BASE_URL", "").strip() or None

    missing = [name for name, value in (("LLM_API_KEY", api_key), ("LLM_MODEL", model)) if not value]
    if missing:
        raise ConfigError(
            "Не заданы переменные окружения: "
            + ", ".join(missing)
            + ". Скопируйте .env.example в .env и заполните их."
        )

    raw_timeout = os.getenv("LLM_TIMEOUT", "").strip() or "30"
    try:
        timeout = float(raw_timeout)
    except ValueError:
        raise ConfigError(f"LLM_TIMEOUT должен быть числом секунд, сейчас: {raw_timeout!r}")

    return Settings(api_key=api_key, model=model, base_url=base_url, timeout=timeout)


def setup_logging() -> None:
    """Логи в консоль. Текст обращений и ключ в лог не пишутся."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)
