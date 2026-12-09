import logging
import uuid

import streamlit as st

from helpdesk import ui
from helpdesk.analyzer import analyze_ticket, prepare_text, run_test_cases
from helpdesk.config import Settings, load_settings, setup_logging
from helpdesk.conversation import MODES, REPLY, merged_clarifications, reply_target, target_label
from helpdesk.errors import ConfigError, HelpDeskError
from helpdesk.llm import LLMClient
from helpdesk.security import GlobalLimiter, LimitExceededError, acquire, load_limits, mask_sensitive, sanitize_input
from helpdesk.test_cases import TEST_CASES

setup_logging()
st.set_page_config(page_title="IT-поддержка", page_icon="🛠️", layout="centered")
ui.inject_css()

SUGGESTIONS = [
    "Не могу войти в корпоративную почту Outlook.",
    "Не работает подключение к VPN.",
    "Не могу войти в Windows: система сообщает, что учётная запись заблокирована.",
    "Не открывается Microsoft Teams, невозможно подключиться к собранию.",
    "У всего отдела отсутствует доступ к корпоративной системе.",
]


logger = logging.getLogger("app")
LIMITS = load_limits()


@st.cache_resource(show_spinner=False)
def _cached_client(settings: Settings) -> LLMClient:
    return LLMClient(settings)


@st.cache_resource(show_spinner=False)
def global_limiter() -> GlobalLimiter:
    return GlobalLimiter(LIMITS.global_per_hour)


def get_client() -> LLMClient:
    return _cached_client(load_settings())


def use_quota(count: int = 1) -> None:
    acquire(st.session_state.quota, global_limiter(), LIMITS, count)


def config_problem() -> str | None:
    try:
        load_settings()
        return None
    except ConfigError as error:
        return str(error)


st.session_state.setdefault("messages", [])
st.session_state.setdefault("open_ticket", None)
st.session_state.setdefault("pending", None)
st.session_state.setdefault("history", [])
st.session_state.setdefault("selected_id", None)
st.session_state.setdefault("test_results", None)
st.session_state.setdefault("quota", {})
st.session_state.setdefault("reply_mode", REPLY)


def send(text: str) -> None:
    text, _ = mask_sensitive(sanitize_input(text))
    if not text or st.session_state.pending:
        return
    mode = st.session_state.get("reply_mode") or REPLY
    st.session_state.messages.append({"role": "user", "text": text, "id": uuid.uuid4().hex})
    st.session_state.pending = {"text": text, "target": reply_target(st.session_state.open_ticket, mode)}


def new_conversation() -> None:
    st.session_state.messages = []
    st.session_state.open_ticket = None
    st.session_state.pending = None
    st.session_state.reply_mode = REPLY


def process(text: str, target: dict | None) -> None:
    messages = st.session_state.messages
    st.session_state.open_ticket = None
    try:
        use_quota()
        if target:
            previous = target["card"]
            clarifications = merged_clarifications(previous.clarifications, text)
            card = analyze_ticket(previous.original_text, clarifications=clarifications, client=get_client())
        else:
            _, warning = prepare_text(sanitize_input(text))
            if warning:
                messages.append({"role": "assistant", "kind": "note", "text": warning, "id": uuid.uuid4().hex})
            card = analyze_ticket(text, client=get_client())
    except LimitExceededError as error:
        messages.append({"role": "assistant", "kind": "note", "text": str(error), "id": uuid.uuid4().hex})
        st.session_state.open_ticket = target
        return
    except HelpDeskError as error:
        messages.append({"role": "assistant", "kind": "error", "text": str(error), "id": uuid.uuid4().hex})
        st.session_state.open_ticket = target
        return
    except Exception as error:
        logger.error("Непредвиденная ошибка при анализе: %s", type(error).__name__)
        messages.append(
            {"role": "assistant", "kind": "error", "text": "Непредвиденная ошибка", "id": uuid.uuid4().hex}
        )
        st.session_state.open_ticket = target
        return

    entry = {"id": uuid.uuid4().hex, "card": card}
    ui.add_to_history(entry)
    messages.append({"role": "assistant", "kind": "card", "entry": entry, "id": entry["id"]})
    st.session_state.open_ticket = entry if card.needs_clarification else None


def chat_page() -> None:
    messages = st.session_state.messages
    if not messages:
        ui.render_hero()
        with st.container(key="suggestions", horizontal=True, wrap=True, horizontal_alignment="center"):
            for i, text in enumerate(SUGGESTIONS):
                st.button(text, key=f"suggest_{i}", on_click=send, args=(text,))
        st.markdown('<div class="hd-hint">или напишите своё обращение внизу</div>', unsafe_allow_html=True)
    else:
        with st.container(horizontal=True, horizontal_alignment="right"):
            st.button("Новое обращение", icon=":material/add:", type="tertiary", on_click=new_conversation)

    open_id = st.session_state.open_ticket["id"] if st.session_state.open_ticket else None
    for message in messages:
        if message["role"] == "user":
            ui.render_user_message(message["text"])
        elif message["kind"] == "card":
            ui.render_card_message(message["entry"]["card"], message["id"], message["id"] == open_id)
        elif message["kind"] == "note":
            ui.render_note(message["text"])
        else:
            ui.render_error_message(message["text"])

    if st.session_state.pending:
        pending = st.session_state.pending
        status = "Обновляю заявку с учётом ответа" if pending["target"] else "Разбираюсь с обращением"
        with st.chat_message("assistant", avatar=ui.ASSISTANT_AVATAR):
            ui.render_typing(status)
        process(pending["text"], pending["target"])
        st.session_state.pending = None
        st.session_state.reply_mode = REPLY
        st.rerun()

    problem = config_problem()
    if problem:
        st.info("Сервис ещё не настроен. Подробности — в разделе «Для специалиста»")
    open_ticket = st.session_state.open_ticket
    if open_ticket and not problem:
        with st.container(key="reply_choice"):
            st.segmented_control(
                "Куда отправить сообщение", MODES, key="reply_mode", required=True, label_visibility="collapsed"
            )
            if reply_target(open_ticket, st.session_state.get("reply_mode") or REPLY):
                st.caption(target_label(open_ticket["card"]))
            else:
                st.caption("Сообщение станет новым обращением, заявка с вопросами останется в истории")
    replying = reply_target(open_ticket, st.session_state.get("reply_mode") or REPLY)
    placeholder = "Ответьте на вопросы выше" if replying else "Опишите проблему, например: не могу подключиться к VPN"
    st.chat_input(placeholder, key="chat_text", on_submit=lambda: send(st.session_state.chat_text or ""),
                  disabled=bool(problem) or bool(st.session_state.pending), max_chars=4000)


def specialist_page() -> None:
    st.title("Для специалиста", anchor=False)
    problem = config_problem()
    if problem:
        st.warning(problem)
    else:
        client = get_client()
        st.caption(f"Модель: {client.model} · режим ответа: {ui.MODE_LABELS[client.response_mode]}")

    tab_history, tab_tests = st.tabs(["Заявки", "Тестовые обращения"])
    with tab_history:
        ui.render_history()
    with tab_tests:
        st.caption("Прогон пяти обращений из кейса через модель с проверкой ожидаемой категории")
        if st.button("Прогнать все 5", type="primary", disabled=bool(problem)):
            progress = st.progress(0.0, text="Запуск")

            def on_progress(done: int, total: int, case: dict) -> None:
                progress.progress(done / total, text=f"Обработано {done} из {total}: {case['label']}")

            try:
                use_quota(len(TEST_CASES))
                st.session_state.test_results = run_test_cases(TEST_CASES, get_client(), on_progress)
            except HelpDeskError as error:
                st.error(str(error))
            progress.empty()
        if st.session_state.test_results:
            ui.render_test_results(st.session_state.test_results)
        else:
            st.caption("Нажмите кнопку, чтобы прогнать пять обращений из кейса")


page = st.navigation(
    [
        st.Page(chat_page, title="Помощь", icon=":material/forum:", url_path="help", default=True),
        st.Page(specialist_page, title="Для специалиста", icon=":material/admin_panel_settings:",
                url_path="specialist"),
    ],
    position="top",
)
if page.url_path == "specialist":
    st.set_page_config(layout="wide")
page.run()
