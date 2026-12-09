"""Pydantic-модели результата анализа и справочники."""

from enum import Enum

from pydantic import BaseModel, ConfigDict, Field, model_validator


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

    # Описания полей уходят модели вместе со схемой (strict-режим), поэтому в них
    # продублированы самые важные правила промпта.
    summary: str = Field(description="Краткая суть обращения, одно предложение, на языке обращения")
    # У enum-полей нет description: в strict-режиме рядом с $ref нельзя другие ключи.
    category: Category
    type: TicketType
    priority: Priority
    priority_reason: str = Field(
        description=(
            "На языке обращения. Почему выбран приоритет: масштаб, влияние, обходной путь; "
            "факты из текста отдельно от допущений. Для High обязательно: почему не Critical "
            "и фраза «Приоритет повысится до Critical, если …»"
        )
    )
    recommendations: list[str] = Field(
        min_length=2, max_length=5, description="2–5 безопасных первичных шагов на языке обращения"
    )
    reasoning: str = Field(
        description="На языке обращения: какие признаки текста повлияли на категорию и приоритет"
    )
    needs_clarification: bool = Field(
        description="True, если данных недостаточно для уверенного вывода"
    )
    clarifying_questions: list[str] = Field(
        max_length=3,
        description="1–3 вопроса пользователю; пустой список, если уточнения не нужны"
    )
    # confidence стоит после needs_clarification: модель генерирует поля по порядку схемы
    # и должна сначала решить, нужны ли уточнения, а потом выставить уверенность.
    confidence: float = Field(
        ge=0,
        le=1,
        description="Уверенность от 0 до 1: не выше 0.7, если needs_clarification = true; не ниже 0.75, если false",
    )

    @model_validator(mode="after")
    def check_consistency(self):
        """Связи между полями. Нарушение = ошибка валидации = повторный запрос к модели."""
        for name in ("summary", "priority_reason", "reasoning"):
            if not getattr(self, name).strip():
                raise ValueError(f"Поле {name} не должно быть пустым")
        if any(not item.strip() for item in self.recommendations):
            raise ValueError("Пункты recommendations не должны быть пустыми")
        if any(not item.strip() for item in self.clarifying_questions):
            raise ValueError("Вопросы в clarifying_questions не должны быть пустыми")

        if self.needs_clarification and not self.clarifying_questions:
            raise ValueError("needs_clarification = true требует хотя бы одного вопроса в clarifying_questions")
        if not self.needs_clarification and self.clarifying_questions:
            raise ValueError("needs_clarification = false требует пустого clarifying_questions")

        if self.needs_clarification and self.confidence > 0.7:
            raise ValueError("При needs_clarification = true значение confidence должно быть не выше 0.7")
        if not self.needs_clarification and self.confidence < 0.75:
            raise ValueError("При needs_clarification = false значение confidence должно быть не ниже 0.75")
        return self


class TicketCard(LLMAnalysis):
    """Итоговая карточка заявки: ответ модели + поля, которые заполняет код."""

    assignment_group: str
    status: str = "New"
    created_at: str  # ISO 8601, местное время с часовым поясом
    original_text: str
    clarifications: str | None = None  # ответы пользователя на уточняющие вопросы
    model: str  # имя модели
    response_mode: str  # json_schema или json_object
    latency_ms: int  # суммарное время ответа модели
    attempts: int  # число запросов к модели (1 или 2)
