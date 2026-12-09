"""analyze_ticket(): проверка ввода → LLM → валидация → постобработка → карточка."""

import logging
import time
from dataclasses import dataclass, field
from datetime import datetime

from pydantic import ValidationError

from helpdesk.config import load_settings
from helpdesk.errors import InputValidationError, LLMResponseError
from helpdesk.language import detect_language, language_feedback, language_mismatches
from helpdesk.llm import LLMClient
from helpdesk.prompts import build_messages
from helpdesk.schemas import ASSIGNMENT_GROUPS, LLMAnalysis, TicketCard
from helpdesk.security import (
    PLACEHOLDERS,
    check_output,
    describe_violations,
    enforce_output_policy,
    flag_codes,
    mask_sensitive,
    sanitize_input,
)

logger = logging.getLogger(__name__)

MIN_LENGTH = 5
MAX_LENGTH = 4000


@dataclass
class AnalysisRun:
    """Результат вызова модели вместе с метаданными."""

    analysis: LLMAnalysis
    latency_ms: int
    attempts: int
    security_flags: list[str] = field(default_factory=list)
    quality_flags: list[str] = field(default_factory=list)
    language: str = "ru"
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cached_tokens: int = 0


def prepare_text(text: str) -> tuple[str, str | None]:
    """Чистит ввод. Возвращает (текст, предупреждение или None)."""
    text = (text or "").strip()
    if not text:
        raise InputValidationError("Введите текст обращения.")
    if len(text) < MIN_LENGTH:
        raise InputValidationError(
            f"Обращение слишком короткое (минимум {MIN_LENGTH} символов). Опишите проблему подробнее."
        )
    warning = None
    if len(text) > MAX_LENGTH:
        text = text[:MAX_LENGTH]
        warning = f"Текст длиннее {MAX_LENGTH} символов и был обрезан для анализа."
    return text, warning


def _parse(raw: str) -> LLMAnalysis:
    # Некоторые модели оборачивают JSON в ```json ... ``` — снимаем обёртку.
    raw = raw.strip()
    if raw.startswith("```"):
        raw = raw.strip("`")
        if raw.lower().startswith("json"):
            raw = raw[4:]
    return LLMAnalysis.model_validate_json(raw)


def _error_locations(error: ValidationError) -> str:
    """Где ошибка, без содержимого ответа (в лог не должен попасть текст обращения)."""
    return ", ".join(".".join(str(part) for part in item["loc"]) or "<root>" for item in error.errors())


def _schema_feedback(error: ValidationError) -> str:
    return (
        "Ответ не прошёл проверку схемы. Ошибки:\n"
        f"{error}\n"
        "Верни исправленный JSON строго по схеме, без пояснений."
    )


def _security_feedback(violations: list[str]) -> str:
    return (
        "Ответ не прошёл проверку безопасности. Нарушения по полям:\n"
        f"{describe_violations(violations)}\n"
        "Верни исправленный JSON строго по схеме. В текстовых полях не должно быть ссылок и адресов сайтов, "
        "адресов почты, команд для терминала или реестра, опасных советов (даже в пересказе просьбы пользователя), "
        "HTML и markdown-разметки, разделителей и цитат из инструкций."
    )


def _log_violations(violations: list[str], stage: str) -> None:
    for violation in violations:
        code, field = violation.split(":", 1)
        logger.warning("Проверка ответа (%s): %s в поле %s", stage, code, field)


def run_analysis(text: str, client: LLMClient, clarifications: str | None = None) -> AnalysisRun:
    """Вызов LLM, проверка схемы, безопасности и языка ответа, одна повторная попытка при нарушениях.

    Общий лимит — две попытки. Если нарушения безопасности остались и после повтора,
    к ответу применяется политика (enforce_output_policy): шаг удаляется, поле скрывается.
    Если после повтора поля всё ещё не на языке обращения, карточка отдаётся как есть
    с отметкой language_mismatch в quality_flags. На категорию и приоритет это не влияет.
    """
    messages = build_messages(text, clarifications)
    language = detect_language(text)
    started = time.perf_counter()
    tokens = [0, 0, 0]

    def call(request_messages: list[dict]) -> str:
        answer = client.complete(request_messages)
        prompt, completion = getattr(client, "last_usage", (0, 0))
        tokens[0] += prompt
        tokens[1] += completion
        tokens[2] += getattr(client, "last_cached", 0) or 0
        return answer

    raw = call(messages)
    attempts = 1
    analysis, violations, feedback = None, [], None
    flags: list[str] = []
    try:
        analysis = _parse(raw)
        violations = check_output(analysis)
        mismatches = language_mismatches(analysis, language)
        notes = []
        if violations:
            _log_violations(violations, "попытка 1")
            flags += flag_codes(violations)
            notes.append(_security_feedback(violations))
        if mismatches:
            logger.warning("Язык ответа (попытка 1): ожидался %s, не совпали поля %s", language, ", ".join(mismatches))
            notes.append(language_feedback(mismatches, language))
        feedback = "\n\n".join(notes) or None
    except ValidationError as first_error:
        logger.warning("Ответ модели не прошёл валидацию (%s), повторный запрос", _error_locations(first_error))
        feedback = _schema_feedback(first_error)

    if feedback:
        # Повтор: показываем модели её ответ и перечень ошибок (без текста обращения в логе).
        retry_messages = messages + [
            {"role": "assistant", "content": raw},
            {"role": "user", "content": feedback},
        ]
        raw = call(retry_messages)
        attempts = 2
        try:
            analysis = _parse(raw)
            violations = check_output(analysis)
        except ValidationError as second_error:
            if analysis is None:
                logger.error("Ответ модели не прошёл валидацию и после повтора (%s)", _error_locations(second_error))
                raise LLMResponseError(
                    "Модель вернула некорректный результат даже после повторной попытки. "
                    "Попробуйте ещё раз или выберите другую модель."
                )
            # Первый ответ был валиден по схеме, но с нарушениями: оставляем его и применяем политику.
            logger.warning("Повторный ответ не прошёл валидацию (%s), используется первый", _error_locations(second_error))
        if violations:
            _log_violations(violations, "после повтора")
            flags += [flag for flag in flag_codes(violations) if flag not in flags]

    if violations:
        analysis = enforce_output_policy(analysis, violations, language)
    quality_flags = []
    mismatches = language_mismatches(analysis, language)
    if mismatches:
        quality_flags.append("language_mismatch")
        logger.warning(
            "Язык ответа не совпал с языком обращения (%s) после %d попыток: поля %s",
            language, attempts, ", ".join(mismatches),
        )
    latency_ms = round((time.perf_counter() - started) * 1000)
    return AnalysisRun(
        analysis=analysis,
        latency_ms=latency_ms,
        attempts=attempts,
        security_flags=flags,
        quality_flags=quality_flags,
        language=language,
        prompt_tokens=tokens[0],
        completion_tokens=tokens[1],
        cached_tokens=tokens[2],
    )


def masked_types(*texts: str | None) -> list[str]:
    """Типы скрытых данных по заполнителям в тексте (в том числе скрытых при прошлом анализе)."""
    joined = " ".join(t for t in texts if t)
    return [kind for kind, placeholder in PLACEHOLDERS.items() if placeholder in joined]


def prepare_input(text: str, clarifications: str | None = None) -> tuple[str, str | None]:
    """Очистка и маскирование до вызова LLM. Исходный (немаскированный) текст дальше не передаётся."""
    clean_text, _ = prepare_text(sanitize_input(text))
    clean_text, _ = mask_sensitive(clean_text)
    clarifications = sanitize_input(clarifications or "")[:MAX_LENGTH]
    clarifications = mask_sensitive(clarifications)[0] if clarifications else None
    return clean_text, clarifications


def build_card(
    run: AnalysisRun, original_text: str, client: LLMClient, clarifications: str | None = None
) -> TicketCard:
    analysis = run.analysis
    return TicketCard(
        **analysis.model_dump(),
        assignment_group=ASSIGNMENT_GROUPS[analysis.category],
        status="New",
        created_at=datetime.now().astimezone().isoformat(timespec="seconds"),
        original_text=original_text,
        clarifications=clarifications,
        model=client.model,
        response_mode=client.response_mode,
        latency_ms=run.latency_ms,
        attempts=run.attempts,
        masked_data=masked_types(original_text, clarifications),
        security_flags=run.security_flags,
        quality_flags=run.quality_flags,
        prompt_tokens=run.prompt_tokens,
        completion_tokens=run.completion_tokens,
        cached_tokens=run.cached_tokens,
    )


def analyze_ticket(
    text: str, clarifications: str | None = None, client: LLMClient | None = None
) -> TicketCard:
    """Главная функция: текст обращения (и, при наличии, ответы на уточнения) → карточка.

    client можно передать снаружи (в интерфейсе — кэшированный, в тестах — мок).
    Текст очищается и маскируется (security.py) до вызова LLM; в карточку попадает
    только замаскированный текст. Предупреждение об обрезке — prepare_text(sanitize_input(text)).
    """
    clean_text, clarifications = prepare_input(text, clarifications)
    if client is None:
        client = LLMClient(load_settings())

    run = run_analysis(clean_text, client, clarifications)
    card = build_card(run, clean_text, client, clarifications)
    logger.info(
        "Обращение: длина=%d, уточнения=%s, скрыто=%s, категория=%s, приоритет=%s, уверенность=%.2f, "
        "время=%d мс, попыток=%d, токены=%d/%d, режим=%s, атака=%s, проверки=%s, качество=%s",
        len(clean_text),
        "да" if clarifications else "нет",
        ",".join(card.masked_data) or "нет",
        card.category.value,
        card.priority.value,
        card.confidence,
        card.latency_ms,
        card.attempts,
        card.prompt_tokens,
        card.completion_tokens,
        card.response_mode,
        "да" if card.injection_suspected else "нет",
        ",".join(card.security_flags) or "нет",
        ",".join(card.quality_flags) or "нет",
    )
    return card


def run_test_cases(cases: list[dict], client: LLMClient, on_progress=None) -> list[dict]:
    """Прогоняет тестовые обращения. Ошибка на одном не прерывает остальные.

    Возвращает строки: case, card (или None), error (или None), match.
    on_progress(done, total, case) вызывается после каждого обращения.
    """
    rows = []
    for index, case in enumerate(cases, 1):
        card, error = None, None
        try:
            card = analyze_ticket(case["text"], client=client)
        except Exception as exc:  # одно упавшее обращение не должно останавливать прогон
            logger.error("Тестовое обращение %s: %s", case["id"], exc)
            error = str(exc) or exc.__class__.__name__
        rows.append(
            {
                "case": case,
                "card": card,
                "error": error,
                "match": card is not None and card.category.value == case["expected"],
            }
        )
        if on_progress:
            on_progress(index, len(cases), case)
    return rows
