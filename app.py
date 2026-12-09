"""Streamlit-интерфейс AI HelpDesk Assistant. Запуск: streamlit run app.py"""

import uuid

import streamlit as st

from helpdesk import ui
from helpdesk.analyzer import MAX_LENGTH, analyze_ticket, prepare_text, run_test_cases
from helpdesk.config import load_settings, setup_logging
from helpdesk.errors import ConfigError, HelpDeskError
from helpdesk.llm import LLMClient
from helpdesk.test_cases import TEST_CASES

setup_logging()
st.set_page_config(
    page_title="AI HelpDesk Assistant",
    page_icon="🛠️",
    layout="wide",
    initial_sidebar_state="collapsed",
)
ui.inject_css()

UNEXPECTED_ERROR = "Непредвиденная ошибка при обращении к LLM. Попробуйте ещё раз"
EXAMPLES = {case["label"]: case["text"] for case in TEST_CASES}


@st.cache_resource(show_spinner=False)
def _cached_client(api_key: str, model: str, base_url: str | None, timeout: float) -> LLMClient:
    """Один клиент LLM на всё приложение, а не на каждый клик."""
    from helpdesk.config import Settings

    return LLMClient(Settings(api_key=api_key, model=model, base_url=base_url, timeout=timeout))


def get_client() -> LLMClient:
    settings = load_settings()  # ConfigError, если .env не заполнен
    return _cached_client(settings.api_key, settings.model, settings.base_url, settings.timeout)


def reset_result() -> None:
    """Сбрасывает карточку, предупреждение и ошибку: они относятся к прежнему тексту."""
    st.session_state.current = None
    st.session_state.error = None


def pick_example() -> None:
    """Выбор примера: подставляет текст и снимает выделение, чтобы пример можно было выбрать снова."""
    label = st.session_state.example_pill
    if label:
        st.session_state.ticket_text = EXAMPLES[label]
        reset_result()
    st.session_state.example_pill = None


def show_new_card(card, warning: str | None = None) -> None:
    entry = {"id": uuid.uuid4().hex, "card": card, "warning": warning}
    st.session_state.current = entry
    ui.add_to_history(entry)


def run_llm(action) -> None:
    """Вызов LLM с переводом ошибок в сообщение для правой колонки."""
    try:
        action()
    except HelpDeskError as error:
        st.session_state.error = str(error)
    except Exception:
        st.session_state.error = UNEXPECTED_ERROR


st.session_state.setdefault("ticket_text", "")
st.session_state.setdefault("current", None)  # {"id", "card", "warning"}
st.session_state.setdefault("error", None)
st.session_state.setdefault("history", [])
st.session_state.setdefault("test_results", None)

try:
    load_settings()
    config_error = None
except ConfigError as error:
    config_error = str(error)

with st.container(key="page"):
    st.header("AI HelpDesk Assistant", anchor=False)
    st.caption("Ассистент первой линии: карточка заявки по тексту обращения")
    if config_error:
        st.warning(config_error)

    tab_analyze, tab_tests = st.tabs(["Анализ обращения", "Тестовые обращения"])

    # ---------- Анализ обращения: ввод слева, результат справа ----------
    with tab_analyze:
        # Две колонки примерно 2 : 3. Обёртка с переносом: на узком окне (меньше ~900 px)
        # колонка результата уходит под колонку ввода.
        workspace = st.container(horizontal=True, wrap=True, gap="large", key="workspace")
        left = workspace.container(key="col_input")
        right = workspace.container(key="col_result")

        with left:
            ui.section_label("Обращение")
            st.pills(
                "Примеры:",
                list(EXAMPLES),
                wrap=True,
                key="example_pill",
                on_change=pick_example,
                help="\n\n".join(f"**{label}:** {text}" for label, text in EXAMPLES.items()),
            )
            text = st.text_area(
                "Текст обращения",
                key="ticket_text",
                height=180,
                on_change=reset_result,
                placeholder="Например: не могу подключиться к VPN, ошибка авторизации с утра",
                label_visibility="collapsed",
            )
            ui.char_counter(len(text), MAX_LENGTH)
            analyze_clicked = st.button(
                "Проанализировать", type="primary", width="stretch", disabled=not text.strip()
            )
            st.caption(
                "Анализ выполняет языковая модель. Проверяйте результат перед передачей заявки в работу"
            )

        with right:
            ui.section_label("Карточка заявки")
            if analyze_clicked:
                reset_result()

                def analyze() -> None:
                    _, warning = prepare_text(text)
                    with st.spinner("Модель анализирует обращение"):
                        card = analyze_ticket(text, client=get_client())
                    show_new_card(card, warning)

                run_llm(analyze)

            current = st.session_state.current
            if st.session_state.error:
                st.error(st.session_state.error)
            elif current:
                if current["warning"]:
                    st.warning(current["warning"])
                ui.render_summary(current["card"])
            else:
                ui.render_empty_state()

            if current or st.session_state.history:
                tab_card, tab_json, tab_history = st.tabs(["Карточка", "JSON", "История"])
                with tab_card:
                    if not current:
                        st.caption("Нет текущей карточки. Проанализируйте обращение или откройте заявку из истории")
                    else:
                        card = current["card"]
                        ui.render_recommendations(card)
                        if card.needs_clarification:
                            answer, clarify_clicked = ui.render_clarification_form(card, current["id"])
                            if clarify_clicked:
                                # Накопленные ответы: прежние уточнения + новые.
                                clarifications = "\n".join(filter(None, [card.clarifications, answer.strip()]))

                                def clarify() -> None:
                                    with st.spinner("Пересчитываю с учётом уточнений"):
                                        new_card = analyze_ticket(
                                            card.original_text,
                                            clarifications=clarifications,
                                            client=get_client(),
                                        )
                                    show_new_card(new_card, current["warning"])

                                run_llm(clarify)
                                st.rerun()
                        ui.render_card_details(card)
                with tab_json:
                    if current:
                        ui.render_json_tab(current["card"])
                    else:
                        st.caption("Нет текущей карточки")
                with tab_history:
                    ui.render_history_tab()

    # ---------- Прогон тестовых обращений ----------
    with tab_tests:
        st.caption("Прогон пяти обращений из кейса через модель с проверкой ожидаемой категории")
        if st.button("Прогнать все 5", type="primary", disabled=bool(config_error)):
            progress = st.progress(0.0, text="Запуск")

            def on_progress(done: int, total: int, case: dict) -> None:
                progress.progress(done / total, text=f"Обработано {done} из {total}: {case['label']}")

            try:
                st.session_state.test_results = run_test_cases(TEST_CASES, get_client(), on_progress)
            except HelpDeskError as error:
                st.error(str(error))
            progress.empty()
        if st.session_state.test_results:
            ui.render_test_results(st.session_state.test_results)
        else:
            st.caption("Нажмите кнопку, чтобы прогнать пять обращений из кейса")

# ---------- Боковая панель (рисуется последней, чтобы режим ответа был актуальным) ----------
with st.sidebar:
    st.subheader("Настройки", anchor=False)
    if config_error:
        st.warning(config_error)
    else:
        client = get_client()
        st.markdown(f"**Модель:** `{client.model}`")
        st.markdown(f"**Режим ответа:** {ui.MODE_LABELS[client.response_mode]}")
        if client.response_mode != "json_schema":
            st.caption("Провайдер не принял строгую схему, используется JSON-режим с проверкой Pydantic")
    st.subheader("Уровни приоритета", anchor=False)
    st.markdown(ui.priority_help_markdown(), unsafe_allow_html=True)
