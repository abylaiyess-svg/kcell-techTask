"""Собственные исключения. Текст каждого показывается пользователю как есть."""


class HelpDeskError(Exception):
    """Базовая ошибка приложения."""


class ConfigError(HelpDeskError):
    """Не заполнен .env или неверные значения."""


class InputValidationError(HelpDeskError):
    """Текст обращения не прошёл проверку (пустой, слишком короткий)."""


class LLMAuthError(HelpDeskError):
    """Неверный API-ключ (401/403)."""


class LLMRateLimitError(HelpDeskError):
    """Превышен лимит запросов (429) после повторов."""


class LLMConnectionError(HelpDeskError):
    """Таймаут или сетевая ошибка после повтора."""


class LLMBadRequestError(HelpDeskError):
    """Провайдер отклонил запрос (400) по причине, не связанной с форматом ответа."""


class LLMResponseError(HelpDeskError):
    """Модель вернула ответ, не прошедший валидацию, даже после повтора."""
