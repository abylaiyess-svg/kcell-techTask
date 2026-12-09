"""Отрисовка карточки, истории и таблицы тестов в Streamlit (вызывается из app.py)."""

from datetime import datetime

import streamlit as st

from helpdesk.schemas import TicketCard

PRIORITY_COLORS = {"Critical": "red", "High": "orange", "Medium": "yellow", "Low": "green"}
MODE_LABELS = {"json_schema": "строгая JSON-схема", "json_object": "JSON-режим"}
HISTORY_LIMIT = 20

PRIORITY_HELP = """
- :red-badge[Critical] — массовая недоступность критичного сервиса, влияние на компанию
- :orange-badge[High] — пользователь или отдел не может работать, обходного пути нет
- :yellow-badge[Medium] — ограничена функция одного пользователя, есть обходной путь
- :green-badge[Low] — консультация, запрос информации
"""


def format_time(iso: str) -> str:
    """ISO 8601 → «09.12.2026 12:30:05» в местном времени."""
    return datetime.fromisoformat(iso).astimezone().strftime("%d.%m.%Y %H:%M:%S")


def _escape(text: str) -> str:
    """Экранирует символы, которые ломают markdown-плашки Streamlit."""
    return text.replace("[", "(").replace("]", ")")


# ---------- Шапка и вкладки карточки ----------


def render_header(card: TicketCard) -> None:
    st.markdown(f"### {card.summary}")

    priority = card.priority.value
    badges = [
        f":blue-badge[{_escape(card.category.value)}]",
        f":{PRIORITY_COLORS[priority]}-badge[Приоритет: {priority}]",
    ]
    if card.needs_clarification:
        badges.append(":gray-badge[предварительный]")
    badges += [
        f":violet-badge[{card.type.value}]",
        f":gray-badge[{_escape(card.assignment_group)}]",
    ]
    if card.clarifications:
        badges.append(":green-badge[с учётом уточнений]")
    st.markdown(" ".join(badges))


def render_recommendations(card: TicketCard) -> None:
    st.markdown("#### Рекомендации")
    st.markdown("\n".join(f"{i}. {step}" for i, step in enumerate(card.recommendations, 1)))


def render_card_details(card: TicketCard) -> None:
    st.markdown("#### Почему такой приоритет")
    st.write(card.priority_reason)
    st.markdown("#### Обоснование")
    st.write(card.reasoning)
    with st.expander("Технические детали"):
        details = {
            "Модель": card.model,
            "Режим ответа": MODE_LABELS.get(card.response_mode, card.response_mode),
            "Время ответа модели": f"{card.latency_ms / 1000:.1f} с",
            "Попыток": str(card.attempts),
            "Уверенность": f"{card.confidence:.0%}",
            "Создана": format_time(card.created_at),
            "Статус": card.status,
        }
        st.markdown("\n".join(f"- **{name}:** {value}" for name, value in details.items()))
    with st.expander("Исходный текст обращения"):
        st.text(card.original_text)
        if card.clarifications:
            st.markdown("**Уточнения пользователя:**")
            st.text(card.clarifications)


def render_json_tab(card: TicketCard) -> None:
    card_json = card.model_dump_json(indent=2)
    st.code(card_json, language="json")
    stamp = datetime.fromisoformat(card.created_at).strftime("%Y%m%d_%H%M%S")
    st.download_button(
        "Скачать JSON",
        data=card_json.encode("utf-8"),
        file_name=f"ticket_{stamp}.json",
        mime="application/json",
    )


# ---------- История сессии ----------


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
        st.info("В этой сессии ещё нет заявок.")
        return
    rows = [
        {
            "Время": format_time(entry["card"].created_at),
            "Суть": entry["card"].summary,
            "Категория": entry["card"].category.value,
            "Приоритет": entry["card"].priority.value,
            "Уточнения": "нужны" if entry["card"].needs_clarification else "нет",
        }
        for entry in history
    ]
    st.caption("Выберите строку, чтобы открыть карточку. Хранятся последние 20 заявок этой сессии.")
    st.dataframe(
        rows,
        key="history_table",
        on_select=_open_from_history,
        selection_mode="single-row",
        hide_index=True,
    )
    st.button("Очистить историю", on_click=_clear_history)


# ---------- Прогон тестовых обращений ----------


def render_test_results(results: list[dict]) -> None:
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
    st.dataframe(rows, hide_index=True)
    matched = sum(row["match"] for row in results)
    st.markdown(f"**Совпадение категорий: {matched} из {len(results)}**")
