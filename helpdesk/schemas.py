"""Pydantic-модели результата анализа и справочники."""

from enum import Enum

from pydantic import BaseModel, ConfigDict, Field


class Category(str, Enum):
    ACTIVE_DIRECTORY = "Active Directory / учётные записи"
    EMAIL = "Email / Outlook"
    NETWORK = "Network / VPN"
    M365 = "Microsoft 365 / Teams"
    IT_SERVICES = "IT Services / корпоративные системы"
    WORKSTATION = "Workstation / рабочее место"
    OTHER = "Other / другое"


class Priority(str, Enum):
    CRITICAL = "Critical"
    HIGH = "High"
    MEDIUM = "Medium"
    LOW = "Low"


class TicketType(str, Enum):
    INCIDENT = "Incident"
    SERVICE_REQUEST = "Service Request"


# Группа назначения определяется кодом по категории, а не моделью.
ASSIGNMENT_GROUPS: dict[Category, str] = {
    Category.ACTIVE_DIRECTORY: "Поддержка учётных записей",
    Category.EMAIL: "Поддержка почтовых сервисов",
    Category.NETWORK: "Сетевая поддержка",
    Category.M365: "Поддержка Microsoft 365",
    Category.IT_SERVICES: "Поддержка корпоративных систем",
    Category.WORKSTATION: "Поддержка рабочих мест",
    Category.OTHER: "Первая линия HelpDesk",
}


class LLMAnalysis(BaseModel):
    """То, что должна вернуть модель."""

    # extra="forbid" даёт additionalProperties: false в JSON-схеме (нужно для strict-режима).
    model_config = ConfigDict(extra="forbid", use_enum_values=False)

    summary: str = Field(description="Краткая суть обращения, одно предложение")
    # У enum-полей нет description: в strict-режиме рядом с $ref нельзя другие ключи.
    category: Category
    type: TicketType
    priority: Priority
    priority_reason: str = Field(
        description="Почему выбран приоритет: масштаб, влияние, наличие обходного пути"
    )
    recommendations: list[str] = Field(
        min_length=2, max_length=5, description="2–5 безопасных первичных шагов"
    )
    reasoning: str = Field(
        description="Какие признаки текста повлияли на категорию и приоритет"
    )
    confidence: float = Field(ge=0, le=1, description="Уверенность от 0 до 1")
    needs_clarification: bool = Field(
        description="True, если данных недостаточно для уверенного вывода"
    )
    clarifying_questions: list[str] = Field(
        description="1–3 вопроса пользователю; пустой список, если уточнения не нужны"
    )


class TicketCard(LLMAnalysis):
    """Итоговая карточка заявки: ответ модели + поля, которые заполняет код."""

    assignment_group: str
    status: str = "New"
    created_at: str
    original_text: str
