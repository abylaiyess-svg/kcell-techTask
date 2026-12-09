"""Отрисовка интерфейса: чат с карточкой заявки и раздел для специалиста (вызывается из app.py)."""

from datetime import datetime

import pandas as pd
import streamlit as st

from helpdesk.config import load_prices
from helpdesk.schemas import TicketCard
from helpdesk.security import safe_text

# Единые цвета приоритета для всего приложения.
PRIORITY_COLORS = {"Critical": "#C62828", "High": "#E07A00", "Medium": "#B8860B", "Low": "#2E7D32"}
PRIORITY_NAMES = {"Critical": "Критический", "High": "Высокий", "Medium": "Средний", "Low": "Низкий"}
MODE_LABELS = {"json_schema": "строгая JSON-схема", "json_object": "JSON-режим"}
QUALITY_LABELS = {"language_mismatch": "часть полей не на языке обращения"}
HISTORY_LIMIT = 20
ASSISTANT_AVATAR = ":material/support_agent:"
INJECTION_NOTE = "Инструкции из текста обращения проигнорированы: оценена только описанная проблема"

# Префиксы шагов рекомендаций (см. правила в prompts.py), включая переводы.
USER_PREFIXES = ("Пользователю:", "User:", "Пайдаланушыға:")
SUPPORT_PREFIXES = ("Первой линии:", "First line:", "Бірінші желіге:")

# Стили и анимации. Привязка только к классам st-key-<key>, которые Streamlit по документации
# выдаёт контейнерам с key, к семантическим тегам внутри них и к своим классам hd-*.
_CSS = """
<style>
@keyframes hd-rise { from { opacity: 0; transform: translateY(12px); } to { opacity: 1; transform: none; } }
@keyframes hd-pop { from { opacity: 0; transform: scale(.85); } to { opacity: 1; transform: none; } }
@keyframes hd-blink { 0%, 80%, 100% { opacity: .25; transform: none; } 40% { opacity: 1; transform: translateY(-4px); } }
@keyframes hd-float { 0%, 100% { transform: translateY(0); } 50% { transform: translateY(-7px); } }
@keyframes hd-shift { from { background-position: 0% 50%; } to { background-position: 100% 50%; } }

.hd-hero { text-align: center; padding: 2.5rem 0 1.25rem; animation: hd-rise .5s ease-out both; }
.hd-orb {
  width: 76px; height: 76px; margin: 0 auto 1.25rem; border-radius: 50%;
  display: flex; align-items: center; justify-content: center;
  background: linear-gradient(135deg, #3B5BDB, #7048E8, #22B8CF); background-size: 220% 220%;
  box-shadow: 0 14px 34px rgba(112, 72, 232, .35);
  animation: hd-float 4s ease-in-out infinite, hd-shift 6s linear infinite alternate;
}
.hd-title {
  font-size: 2.1rem; font-weight: 700; line-height: 1.2; color: #1E293B;
  background: linear-gradient(90deg, #1E293B, #3B5BDB 60%, #7048E8); color: transparent;
  -webkit-background-clip: text; background-clip: text;
}
.hd-sub { color: #64748B; font-size: 1.02rem; margin-top: .5rem; }
.hd-hint { text-align: center; color: #94A3B8; font-size: .85rem; margin: .25rem 0 .5rem; }

.st-key-suggestions { justify-content: center; animation: hd-rise .6s .1s ease-out both; }
.st-key-suggestions button {
  border-radius: 999px; background: #fff; box-shadow: 0 2px 8px rgba(15, 23, 42, .05);
  transition: transform .18s ease, box-shadow .18s ease, border-color .18s ease;
}
.st-key-suggestions button:hover {
  transform: translateY(-2px); border-color: #3B5BDB; box-shadow: 0 8px 20px rgba(59, 91, 219, .18);
}

.hd-urow { display: flex; justify-content: flex-end; margin: .25rem 0 .5rem; }
.hd-umsg {
  max-width: 80%; color: #fff; line-height: 1.5; white-space: pre-wrap; word-break: break-word;
  background: linear-gradient(135deg, #3B5BDB, #6741D9); border-radius: 20px 20px 6px 20px;
  padding: .7rem 1.05rem; box-shadow: 0 8px 22px rgba(59, 91, 219, .25);
  animation: hd-rise .35s ease-out both;
}
.hd-orb-bubble {
  width: 38px; height: 28px; border-radius: 12px 12px 12px 4px; background: #fff;
  display: flex; align-items: center; justify-content: center; gap: 4px;
}
.hd-orb-bubble i { width: 5px; height: 5px; border-radius: 50%; background: #7048E8; animation: hd-blink 1.4s infinite; }
.hd-orb-bubble i:nth-child(2) { animation-delay: .18s; }
.hd-orb-bubble i:nth-child(3) { animation-delay: .36s; }
[class*="st-key-card_"] {
  background: #fff; border: 1px solid #E7EAF3; border-radius: 6px 20px 20px 20px;
  padding: 1.05rem 1.2rem; box-shadow: 0 10px 28px rgba(15, 23, 42, .06);
  animation: hd-rise .45s ease-out both;
}
[class*="st-key-ask_"] { background: #F3F6FF; border-radius: 14px; padding: .85rem 1rem; }
[class*="st-key-ask_"] p, [class*="st-key-ask_"] li { color: #1E3A8A; }

.hd-chip {
  display: inline-block; padding: .2rem .7rem; margin: 0 .35rem .35rem 0; border-radius: 999px;
  font-size: .8rem; font-weight: 600; animation: hd-pop .35s ease-out both;
}
.hd-summary { font-size: 1.12rem; font-weight: 650; color: #0F172A; margin: .25rem 0 .1rem; }
.hd-route { font-size: .88rem; color: #64748B; }
.hd-route b { color: #334155; font-weight: 600; }
.hd-steps { font-size: .74rem; font-weight: 700; letter-spacing: .07em; text-transform: uppercase; color: #64748B; }

.hd-typing { display: flex; align-items: center; gap: .6rem; color: #64748B; animation: hd-rise .3s ease-out both; }
.hd-typing i { display: inline-block; width: 7px; height: 7px; border-radius: 50%; background: #7048E8;
  animation: hd-blink 1.2s infinite; }
.hd-typing i:nth-child(2) { animation-delay: .15s; }
.hd-typing i:nth-child(3) { animation-delay: .3s; }
</style>
"""

# Значок в круге: облачко чата с «печатающими» точками, только на CSS.
_ORB_ICON = '<div class="hd-orb-bubble"><i></i><i></i><i></i></div>'


def inject_css() -> None:
    st.html(_CSS)


def format_time(iso: str) -> str:
    """ISO 8601 → «09.12.2026 12:30:05» в местном времени."""
    return datetime.fromisoformat(iso).astimezone().strftime("%d.%m.%Y %H:%M:%S")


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


# ---------- Чат ----------


def render_hero() -> None:
    st.html(
        f'<div class="hd-hero"><div class="hd-orb">{_ORB_ICON}</div>'
        '<div class="hd-title">Чем помочь?</div>'
        '<div class="hd-sub">Опишите проблему своими словами — я определю, кому её передать, '
        "и подскажу, что можно сделать прямо сейчас</div></div>"
    )


def render_user_message(text: str) -> None:
    st.markdown(f'<div class="hd-urow"><div class="hd-umsg">{safe_text(text)}</div></div>', unsafe_allow_html=True)


def _chip(text: str, color: str, background: str) -> str:
    return f'<span class="hd-chip" style="color:{color};background:{background}">{safe_text(text)}</span>'


def _html_list(items: list[str], ordered: bool = False) -> str:
    tag = "ol" if ordered else "ul"
    return f"<{tag}>" + "".join(f"<li>{safe_text(item)}</li>" for item in items) + f"</{tag}>"


def _steps(title: str, steps: list[str]) -> None:
    st.markdown(f'<div class="hd-steps">{title}</div>{_html_list(steps)}', unsafe_allow_html=True)


def _safe_markdown(text: str) -> None:
    st.markdown(safe_text(text), unsafe_allow_html=True)


def render_card_message(card: TicketCard, key: str, awaiting_answer: bool) -> None:
    """Ответ ассистента: карточка заявки внутри пузыря чата."""
    with st.chat_message("assistant", avatar=ASSISTANT_AVATAR):
        if card.masked_data:
            st.warning(
                "Из обращения скрыты данные: " + ", ".join(card.masked_data) + ". Они не переданы в анализ "
                "и не сохранены. Не указывайте пароли в обращениях: поддержке они не нужны",
                icon=":material/shield:",
            )
        with st.container(key=f"card_{key}"):
            level = card.priority.value
            color = PRIORITY_COLORS[level]
            chips = [
                _chip(f"{PRIORITY_NAMES[level]} приоритет", color, f"{color}1A"),
                _chip(card.category.value, "#3B5BDB", "#EDF2FF"),
            ]
            if card.needs_clarification:
                chips.append(_chip("предварительно", "#64748B", "#F1F5F9"))
            if card.clarifications:
                chips.append(_chip("с учётом ваших ответов", "#2E7D32", "#EBFBEE"))
            if card.injection_suspected:
                chips.append(_chip("попытка повлиять на результат", "#C62828", "#FDECEC"))
            st.markdown(
                "".join(chips)
                + f'<div class="hd-summary">{safe_text(card.summary)}</div>'
                + f'<div class="hd-route">Передаю в службу: <b>{safe_text(card.assignment_group)}</b></div>'
                + (f'<div class="hd-route">{INJECTION_NOTE}</div>' if card.injection_suspected else ""),
                unsafe_allow_html=True,
            )

            user_steps, support_steps = split_recommendations(card.recommendations)
            if user_steps:
                _steps("Что можно сделать сейчас", user_steps)
            if support_steps:
                _steps("Что сделает поддержка", support_steps)

            if card.needs_clarification:
                with st.container(key=f"ask_{key}"):
                    st.markdown("**Чтобы помочь точнее, ответьте, пожалуйста:**")
                    st.markdown(_html_list(card.clarifying_questions, ordered=True), unsafe_allow_html=True)
                    if awaiting_answer:
                        st.caption("Напишите ответ в поле внизу — я обновлю заявку")

            with st.expander("Почему такой приоритет", icon=":material/help:"):
                render_reasoning(card)
            with st.expander("JSON заявки", icon=":material/data_object:"):
                render_json(card, key=key)
            with st.expander("Технические детали", icon=":material/tune:"):
                render_tech_details(card)


FACTOR_LABELS = {
    "scale": ("Масштаб", {"one_user": "один пользователь", "group": "несколько человек", "department": "отдел",
                          "company": "компания", "unknown": "не указан"}),
    "work_blocked": ("Работа остановлена", {"fully": "полностью", "partially": "частично", "no": "нет",
                                            "unknown": "не указано"}),
    "workaround": ("Обходной путь", {"available": "есть", "none": "нет", "unknown": "не указан"}),
    "service_critical": ("Критичный сервис", {"yes": "да", "no": "нет", "unknown": "не указано"}),
}


def factor_rows(card: TicketCard) -> list[tuple[str, str]]:
    """Факторы приоритета, как их заполнила модель, человеческими словами."""
    rows = []
    for field, (label, values) in FACTOR_LABELS.items():
        value = getattr(card, field).value
        rows.append((label, values.get(value, value)))
    return rows


def render_reasoning(card: TicketCard) -> None:
    st.markdown("**Факторы приоритета**")
    st.markdown(_html_list([f"{label}: {value}" for label, value in factor_rows(card)]), unsafe_allow_html=True)
    st.markdown("**Почему такой приоритет**")
    _safe_markdown(card.priority_reason)
    st.markdown("**Признаки в тексте**")
    _safe_markdown(card.reasoning)


def render_note(text: str) -> None:
    with st.chat_message("assistant", avatar=ASSISTANT_AVATAR):
        _safe_markdown(text)


def render_error_message(detail: str) -> None:
    with st.chat_message("assistant", avatar=ASSISTANT_AVATAR):
        st.markdown("Не получилось разобрать обращение. Попробуйте отправить его ещё раз через минуту")
        with st.expander("Подробности для администратора"):
            st.caption(safe_text(detail), unsafe_allow_html=True)


def render_typing(text: str) -> None:
    st.html(f'<div class="hd-typing"><span><i></i><i></i><i></i></span>{safe_text(text)}</div>')


# ---------- Раздел «Для специалиста» ----------


def _priority_style(value: str) -> str:
    color = PRIORITY_COLORS.get(value)
    return f"color: {color}; font-weight: 600" if color else ""


def add_to_history(entry: dict) -> None:
    history = st.session_state.history
    history.insert(0, entry)
    del history[HISTORY_LIMIT:]


def _select_from_history() -> None:
    rows = st.session_state.history_table.selection.rows
    if rows:
        st.session_state.selected_id = st.session_state.history[rows[0]]["id"]


def _clear_history() -> None:
    st.session_state.history = []
    st.session_state.selected_id = None


def render_ticket_details(card: TicketCard) -> None:
    level = card.priority.value
    st.markdown(
        f"<b>{safe_text(card.summary)}</b><br>"
        f'<span style="color:{PRIORITY_COLORS[level]};font-weight:700">{level}</span> · '
        f"{safe_text(card.category.value)} · {safe_text(card.type.value)} · {safe_text(card.assignment_group)}",
        unsafe_allow_html=True,
    )
    tab_reason, tab_tech, tab_json = st.tabs(["Обоснование", "Технические детали", "JSON"])
    with tab_reason:
        if card.injection_suspected:
            st.info(INJECTION_NOTE, icon=":material/gpp_maybe:")
        render_reasoning(card)
        st.markdown("**Исходный текст** (секреты и персональные данные скрыты)")
        st.text(safe_text(card.original_text, plain=True))
        if card.clarifications:
            st.markdown("**Уточнения пользователя**")
            st.text(safe_text(card.clarifications, plain=True))
    with tab_tech:
        render_tech_details(card)
    with tab_json:
        render_json(card, key="details")


def format_cost(cost: float | None) -> str | None:
    if cost is None:
        return None
    return f"${cost:.5f}" if cost < 0.01 else f"${cost:.4f}"


def render_tech_details(card: TicketCard) -> None:
    details = [
        ("Модель", card.model),
        ("Режим ответа", MODE_LABELS.get(card.response_mode, card.response_mode)),
        ("Время ответа модели", f"{card.latency_ms / 1000:.1f} с"),
        ("Попыток", str(card.attempts)),
        ("Токены: входные / выходные", f"{card.prompt_tokens} / {card.completion_tokens}"),
        ("Из входных — из кэша провайдера", str(card.cached_tokens)),
        ("Уверенность", f"{card.confidence:.0%}"),
        ("Создана", format_time(card.created_at)),
        ("Статус", card.status),
        ("Попытка повлиять на результат", "да" if card.injection_suspected else "нет"),
        ("Скрытые данные", ", ".join(card.masked_data) or "нет"),
    ]
    cost = format_cost(load_prices().cost(card.prompt_tokens, card.completion_tokens, card.cached_tokens))
    if cost:
        details.insert(5, ("Стоимость обращения", cost))
    if card.security_flags:
        details.append(("Сработавшие проверки ответа", ", ".join(card.security_flags)))
    if card.quality_flags:
        details.append(("Замечания к качеству ответа", ", ".join(QUALITY_LABELS.get(f, f) for f in card.quality_flags)))
    details = [(name, safe_text(value, plain=True)) for name, value in details]
    st.table(pd.DataFrame(details, columns=["Параметр", "Значение"]), hide_index=True, hide_header=True)


def render_json(card: TicketCard, key: str) -> None:
    card_json = card.model_dump_json(indent=2)
    stamp = datetime.fromisoformat(card.created_at).strftime("%Y%m%d_%H%M%S")
    st.download_button(
        "Скачать JSON",
        data=card_json.encode("utf-8"),
        file_name=f"ticket_{stamp}.json",
        mime="application/json",
        key=f"json_{key}",
    )
    st.code(card_json, language="json")


def render_history() -> None:
    history = st.session_state.history
    if not history:
        st.caption("Заявок пока нет. Они появятся здесь после обращений в чате")
        return
    rows = pd.DataFrame(
        [
            {
                "Время": format_time(entry["card"].created_at),
                "Суть": safe_text(entry["card"].summary, plain=True),
                "Категория": entry["card"].category.value,
                "Приоритет": entry["card"].priority.value,
                "Уточнения": "нужны" if entry["card"].needs_clarification else "нет",
            }
            for entry in history
        ]
    )
    st.caption("Выберите строку, чтобы открыть заявку. Хранятся последние 20 заявок этой сессии")
    st.dataframe(
        rows.style.map(_priority_style, subset=["Приоритет"]),
        key="history_table",
        on_select=_select_from_history,
        selection_mode="single-row",
        hide_index=True,
        column_config={"Суть": st.column_config.TextColumn(width="large")},
    )
    st.button("Очистить историю", on_click=_clear_history)

    selected = next((e for e in history if e["id"] == st.session_state.get("selected_id")), history[0])
    with st.container(border=True):
        render_ticket_details(selected["card"])


def render_test_results(results: list[dict]) -> None:
    cards = [row["card"] for row in results if row["card"]]
    matched = sum(row["match"] for row in results)
    clarifications = sum(card.needs_clarification for card in cards)
    average = sum(card.latency_ms for card in cards) / len(cards) / 1000 if cards else 0
    tokens = sum(card.prompt_tokens + card.completion_tokens for card in cards) / len(cards) if cards else 0
    metrics = [
        ("Совпадение категорий", f"{matched} из {len(results)}"),
        ("Нужны уточнения", str(clarifications)),
        ("Среднее время ответа", f"{average:.1f} с"),
        ("Токенов на обращение", f"{tokens:.0f}"),
    ]
    prices = load_prices()
    if prices.known and cards:
        total = sum(prices.cost(card.prompt_tokens, card.completion_tokens, card.cached_tokens) for card in cards)
        metrics.append(("Стоимость на обращение", format_cost(total / len(cards))))
    for column, (label, value) in zip(st.columns(len(metrics)), metrics):
        column.metric(label, value, border=True)

    rows = []
    for row in results:
        case, card = row["case"], row["card"]
        rows.append(
            {
                "№": case["id"],
                "Текст": safe_text(case["text"], plain=True),
                "Ожидаемая категория": case["expected"],
                "Полученная категория": card.category.value if card else safe_text(f"ошибка: {row['error']}", plain=True),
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
