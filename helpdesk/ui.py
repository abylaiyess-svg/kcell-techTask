"""Отрисовка интерфейса: сводка карточки, вкладки, история и таблица тестов (вызывается из app.py)."""

from datetime import datetime

import pandas as pd
import streamlit as st

from helpdesk.schemas import TicketCard

# Единые цвета приоритета для всего приложения: полоса сводки, текст уровня, история, справка.
PRIORITY_COLORS = {"Critical": "#C62828", "High": "#E07A00", "Medium": "#B8860B", "Low": "#2E7D32"}
MODE_LABELS = {"json_schema": "строгая JSON-схема", "json_object": "JSON-режим"}
HISTORY_LIMIT = 20

PRIORITY_DESCRIPTIONS = {
    "Critical": "массовая недоступность критичного сервиса, влияние на компанию",
    "High": "пользователь или отдел не может работать, обходного пути нет",
    "Medium": "не работает отдельный сервис, остальная работа возможна",
    "Low": "консультация, запрос информации",
}

# Префиксы шагов рекомендаций (см. правила в prompts.py), включая переводы.
USER_PREFIXES = ("Пользователю:", "User:", "Пайдаланушыға:")
SUPPORT_PREFIXES = ("Первой линии:", "First line:", "Бірінші желіге:")

EMPTY_STATE_TEXT = (
    "Здесь появится карточка заявки: категория, приоритет, рекомендации и уточняющие вопросы"
)

# Единственный блок собственного CSS. Привязка только к классам st-key-<key>, которые
# Streamlit по документации выдаёт контейнерам с key, и к своим классам hd-*.
_CSS = """
<style>
.st-key-page { max-width: 1200px; margin: 0 auto; }
/* Колонки 2 : 3 с переносом. Flex-элемент — обёртка вокруг контейнера с key, поэтому :has(). */
.st-key-workspace > :has(> .st-key-col_input) { flex: 2 1 0 !important; min-width: 340px; }
.st-key-workspace > :has(> .st-key-col_result) { flex: 3 1 0 !important; min-width: 440px; }
.hd-section {
  font-size: 0.78rem; font-weight: 600; letter-spacing: 0.06em;
  text-transform: uppercase; color: #6B7280; margin-bottom: 0.25rem;
}
.hd-counter { text-align: right; font-size: 0.8rem; color: #6B7280; margin-top: -0.5rem; }
.hd-level { font-size: 1.6rem; font-weight: 700; line-height: 1.2; margin-right: 0.5rem; }
.hd-label { font-size: 0.8rem; color: #6B7280; }
"""


def inject_css() -> None:
    rules = []
    for level, color in PRIORITY_COLORS.items():
        rules.append(f".st-key-summary_{level} {{ border-left: 5px solid {color} !important; }}")
        rules.append(f".hd-level-{level} {{ color: {color}; }}")
    st.html(_CSS + "\n".join(rules) + "\n</style>")


def section_label(text: str) -> None:
    st.markdown(f'<div class="hd-section">{text}</div>', unsafe_allow_html=True)


def char_counter(length: int, limit: int) -> None:
    st.markdown(f'<div class="hd-counter">{length} / {limit}</div>', unsafe_allow_html=True)


def priority_help_markdown() -> str:
    """Справка по уровням для боковой панели: цвет всегда вместе с названием уровня."""
    return "\n".join(
        f'- <span style="color:{PRIORITY_COLORS[level]};font-weight:600">{level}</span> — {text}'
        for level, text in PRIORITY_DESCRIPTIONS.items()
    )


def format_time(iso: str) -> str:
    """ISO 8601 → «09.12.2026 12:30:05» в местном времени."""
    return datetime.fromisoformat(iso).astimezone().strftime("%d.%m.%Y %H:%M:%S")


def _escape(text: str) -> str:
    """Экранирует символы, которые ломают markdown-плашки Streamlit."""
    return text.replace("[", "(").replace("]", ")")


# ---------- Разбор рекомендаций ----------


def _strip_prefix(step: str, prefixes: tuple[str, ...]) -> str | None:
    """Текст шага без префикса (с заглавной буквы) или None, если префикс не тот."""
    for prefix in prefixes:
        if step.casefold().startswith(prefix.casefold()):
            rest = step[len(prefix):].strip()
            return rest[:1].upper() + rest[1:]
    return None


def split_recommendations(steps: list[str]) -> tuple[list[str], list[str]]:
    """Делит шаги на «пользователю» и «первой линии», убирая префиксы.

    Шаг без распознанного префикса попадает к пользователю как есть.
    """
    user_steps, support_steps = [], []
    for raw in steps:
        step = raw.strip()
        support = _strip_prefix(step, SUPPORT_PREFIXES)
        if support is not None:
            support_steps.append(support)
            continue
        user = _strip_prefix(step, USER_PREFIXES)
        user_steps.append(user if user is not None else step)
    return user_steps, support_steps


# ---------- Правая колонка: пустое состояние и сводка ----------


def render_empty_state() -> None:
    with st.container(border=True):
        st.caption(EMPTY_STATE_TEXT)


def render_summary(card: TicketCard) -> None:
    level = card.priority.value
    with st.container(border=True, key=f"summary_{level}"):
        marks = []
        if card.needs_clarification:
            marks.append(":gray-badge[предварительный]")
        if card.clarifications:
            marks.append(":green-badge[с учётом уточнений]")
        st.markdown(
            f'<span class="hd-level hd-level-{level}">{level}</span> ' + " ".join(marks),
            unsafe_allow_html=True,
        )
        st.markdown(f"#### {card.summary}")
        for column, (label, value) in zip(
            st.columns(3),
            [
                ("Категория", card.category.value),
                ("Тип", card.type.value),
                ("Группа назначения", card.assignment_group),
            ],
        ):
            with column:
                st.markdown(f'<div class="hd-label">{label}</div>', unsafe_allow_html=True)
                st.markdown(_escape(value))


# ---------- Вкладка «Карточка» ----------


def _steps_block(title: str, steps: list[str]) -> None:
    st.markdown(f"##### {title}")
    st.markdown("\n".join(f"- {step}" for step in steps))


def render_recommendations(card: TicketCard) -> None:
    user_steps, support_steps = split_recommendations(card.recommendations)
    blocks = [("Что сделать вам", user_steps), ("Что сделает поддержка", support_steps)]
    blocks = [block for block in blocks if block[1]]
    # Если одна из колонок пуста, вторая занимает всю ширину.
    for column, (title, steps) in zip(st.columns(len(blocks), gap="medium"), blocks):
        with column:
            _steps_block(title, steps)


def render_clarification_form(card: TicketCard, key: str) -> tuple[str, bool]:
    """Блок уточнений. Возвращает введённый ответ и признак нажатия кнопки."""
    with st.container(border=True):
        st.markdown("##### Нужны уточнения")
        st.markdown("\n".join(f"{i}. {q}" for i, q in enumerate(card.clarifying_questions, 1)))
        answer = st.text_area(
            "Ответ на уточнения",
            key=f"clarify_{key}",
            height=80,
            placeholder="Ответьте на вопросы своими словами",
        )
        clicked = st.button("Уточнить и пересчитать", disabled=not answer.strip())
    return answer, clicked


def render_card_details(card: TicketCard) -> None:
    with st.expander("Почему такой приоритет", expanded=True):
        st.write(card.priority_reason)
        st.caption("Признаки в тексте")
        st.write(card.reasoning)
    with st.expander("Технические детали"):
        details = [
            ("Модель", card.model),
            ("Режим ответа", MODE_LABELS.get(card.response_mode, card.response_mode)),
            ("Время ответа модели", f"{card.latency_ms / 1000:.1f} с"),
            ("Попыток", str(card.attempts)),
            ("Уверенность", f"{card.confidence:.0%}"),
            ("Создана", format_time(card.created_at)),
            ("Статус", card.status),
        ]
        st.table(pd.DataFrame(details, columns=["Параметр", "Значение"]), hide_index=True, hide_header=True)
    with st.expander("Исходный текст обращения"):
        st.text(card.original_text)
        if card.clarifications:
            st.caption("Уточнения пользователя")
            st.text(card.clarifications)


def render_json_tab(card: TicketCard) -> None:
    card_json = card.model_dump_json(indent=2)
    stamp = datetime.fromisoformat(card.created_at).strftime("%Y%m%d_%H%M%S")
    st.download_button(
        "Скачать JSON",
        data=card_json.encode("utf-8"),
        file_name=f"ticket_{stamp}.json",
        mime="application/json",
    )
    st.code(card_json, language="json")


# ---------- История сессии ----------


def _priority_style(value: str) -> str:
    color = PRIORITY_COLORS.get(value)
    return f"color: {color}; font-weight: 600" if color else ""


def add_to_history(entry: dict) -> None:
    history = st.session_state.history
    history.insert(0, entry)
    del history[HISTORY_LIMIT:]


def _open_from_history() -> None:
    rows = st.session_state.history_table.selection.rows
    if not rows:
        return
    entry = st.session_state.history[rows[0]]
    st.session_state.current = entry
    st.session_state.error = None
    # Поле ввода показывает текст той карточки, что на экране.
    st.session_state.ticket_text = entry["card"].original_text


def _clear_history() -> None:
    st.session_state.history = []


def render_history_tab() -> None:
    history = st.session_state.history
    if not history:
        st.caption("В этой сессии ещё нет заявок")
        return
    rows = pd.DataFrame(
        [
            {
                "Время": format_time(entry["card"].created_at),
                "Суть": entry["card"].summary,
                "Категория": entry["card"].category.value,
                "Приоритет": entry["card"].priority.value,
                "Уточнения": "нужны" if entry["card"].needs_clarification else "нет",
            }
            for entry in history
        ]
    )
    st.caption("Выберите строку, чтобы открыть карточку. Хранятся последние 20 заявок этой сессии")
    st.dataframe(
        rows.style.map(_priority_style, subset=["Приоритет"]),
        key="history_table",
        on_select=_open_from_history,
        selection_mode="single-row",
        hide_index=True,
        column_config={"Суть": st.column_config.TextColumn(width="medium")},
    )
    st.button("Очистить историю", on_click=_clear_history)


# ---------- Прогон тестовых обращений ----------


def render_test_results(results: list[dict]) -> None:
    cards = [row["card"] for row in results if row["card"]]
    matched = sum(row["match"] for row in results)
    clarifications = sum(card.needs_clarification for card in cards)
    average = sum(card.latency_ms for card in cards) / len(cards) / 1000 if cards else 0
    for column, (label, value) in zip(
        st.columns(3),
        [
            ("Совпадение категорий", f"{matched} из {len(results)}"),
            ("Нужны уточнения", str(clarifications)),
            ("Среднее время ответа", f"{average:.1f} с"),
        ],
    ):
        column.metric(label, value, border=True)

    rows = []
    for row in results:
        case, card = row["case"], row["card"]
        rows.append(
            {
                "№": case["id"],
                "Текст": case["text"],
                "Ожидаемая категория": case["expected"],
                "Полученная категория": card.category.value if card else f"ошибка: {row['error']}",
                "Совпадение": "✅" if row["match"] else "❌",
                "Приоритет": card.priority.value if card else "—",
                "Уточнения": ("да" if card.needs_clarification else "нет") if card else "—",
                "Время, с": round(card.latency_ms / 1000, 1) if card else None,
            }
        )
    st.dataframe(
        pd.DataFrame(rows).style.map(_priority_style, subset=["Приоритет"]),
        hide_index=True,
        width="stretch",
        column_config={
            "№": st.column_config.NumberColumn(width="small"),
            "Текст": st.column_config.TextColumn(width="large"),
            "Ожидаемая категория": st.column_config.TextColumn(width="medium"),
            "Полученная категория": st.column_config.TextColumn(width="medium"),
            "Совпадение": st.column_config.TextColumn(width="small"),
            "Время, с": st.column_config.NumberColumn(width="small", format="%.1f"),
        },
    )
