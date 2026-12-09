"""Streamlit-интерфейс AI HelpDesk Assistant. Запуск: streamlit run app.py"""

import streamlit as st

from helpdesk.analyzer import analyze_ticket, prepare_text
from helpdesk.errors import HelpDeskError
from helpdesk.test_cases import TEST_CASES

PRIORITY_COLORS = {
    "Critical": "red",
    "High": "orange",
    "Medium": "yellow",
    "Low": "green",
}

st.set_page_config(page_title="AI HelpDesk Assistant", page_icon="🛠️")
st.title("🛠️ AI HelpDesk Assistant")
st.write(
    "Опишите проблему, и языковая модель подготовит карточку заявки: "
    "категорию, приоритет, группу назначения и первичные рекомендации."
)

if "ticket_text" not in st.session_state:
    st.session_state.ticket_text = ""

st.caption("Тестовые обращения:")
columns = st.columns(len(TEST_CASES))
for column, case in zip(columns, TEST_CASES):
    if column.button(f"Пример {case['id']}", help=case["text"]):
        st.session_state.ticket_text = case["text"]

text = st.text_area("Текст обращения", key="ticket_text", height=150)

if st.button("Проанализировать", type="primary"):
    try:
        _, warning = prepare_text(text)
        if warning:
            st.warning(warning)
        with st.spinner("Модель анализирует обращение..."):
            st.session_state.card = analyze_ticket(text)
    except HelpDeskError as error:
        st.session_state.pop("card", None)
        st.error(str(error))
    except Exception:
        st.session_state.pop("card", None)
        st.error("Непредвиденная ошибка при обращении к LLM. Попробуйте ещё раз.")

card = st.session_state.get("card")
if card:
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
