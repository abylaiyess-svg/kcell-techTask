"""Streamlit-интерфейс AI HelpDesk Assistant. Запуск: streamlit run app.py"""

import streamlit as st

from helpdesk.analyzer import MAX_LENGTH, analyze_ticket, prepare_text
from helpdesk.errors import HelpDeskError
from helpdesk.test_cases import TEST_CASES

PRIORITY_COLORS = {
    "Critical": "red",
    "High": "orange",
    "Medium": "yellow",
    "Low": "green",
}

st.set_page_config(page_title="AI HelpDesk Assistant", page_icon="🛠️")


def reset_result() -> None:
    """Сбрасывает карточку, предупреждение и ошибку: они относятся к прежнему тексту."""
    st.session_state.current = None
    st.session_state.error = None


def use_example(text: str) -> None:
    st.session_state.ticket_text = text
    reset_result()


st.session_state.setdefault("ticket_text", "")
st.session_state.setdefault("current", None)  # {"card": TicketCard, "warning": str | None}
st.session_state.setdefault("error", None)

st.title("🛠️ AI HelpDesk Assistant")
st.write(
    "Опишите проблему, и языковая модель подготовит карточку заявки: "
    "категорию, приоритет, группу назначения и первичные рекомендации."
)

st.caption("Тестовые обращения:")
columns = st.columns(len(TEST_CASES))
for column, case in zip(columns, TEST_CASES):
    column.button(
        case["label"],
        help=case["text"],
        on_click=use_example,
        args=(case["text"],),
        width="stretch",
    )

text = st.text_area("Текст обращения", key="ticket_text", height=150, on_change=reset_result)
st.caption(f"{len(text)} / {MAX_LENGTH} символов")

if st.button("Проанализировать", type="primary", disabled=not text.strip()):
    reset_result()
    try:
        _, warning = prepare_text(text)
        with st.spinner("Модель анализирует обращение..."):
            card = analyze_ticket(text)
        st.session_state.current = {"card": card, "warning": warning}
    except HelpDeskError as error:
        st.session_state.error = str(error)
    except Exception:
        st.session_state.error = "Непредвиденная ошибка при обращении к LLM. Попробуйте ещё раз."

if st.session_state.error:
    st.error(st.session_state.error)

current = st.session_state.current
if current:
    card = current["card"]
    if current["warning"]:
        st.warning(current["warning"])
    st.divider()
    st.subheader("Карточка заявки")
    st.write(f"**{card.summary}**")

    col1, col2 = st.columns(2)
    col1.markdown(f"**Категория:** {card.category.value}")
    col1.markdown(f"**Тип:** {card.type.value}")
    col1.markdown(f"**Группа назначения:** {card.assignment_group}")
    color = PRIORITY_COLORS[card.priority.value]
    col2.markdown(f"**Приоритет:** :{color}-background[{card.priority.value}]")
    col2.markdown(f"**Статус:** {card.status}")
    col2.markdown(f"**Уверенность:** {card.confidence:.0%}")

    if card.needs_clarification:
        st.warning("Данных недостаточно, приоритет предварительный. Уточните у пользователя:")
        for question in card.clarifying_questions:
            st.markdown(f"- {question}")

    st.markdown("#### Почему такой приоритет")
    st.write(card.priority_reason)
    st.markdown("#### Обоснование")
    st.write(card.reasoning)
    st.markdown("#### Рекомендации")
    st.markdown("\n".join(f"{i}. {step}" for i, step in enumerate(card.recommendations, 1)))

    card_json = card.model_dump_json(indent=2)
    with st.expander("JSON заявки"):
        st.code(card_json, language="json")
    st.download_button(
        "Скачать JSON",
        data=card_json.encode("utf-8"),
        file_name="ticket.json",
        mime="application/json",
    )
