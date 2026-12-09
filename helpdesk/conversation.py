REPLY = "Ответ на вопросы"
NEW_TICKET = "Новое обращение"
MODES = (REPLY, NEW_TICKET)
SUMMARY_PREVIEW = 80


def reply_target(open_ticket: dict | None, mode: str | None) -> dict | None:
    if open_ticket is None or mode == NEW_TICKET:
        return None
    return open_ticket


def merged_clarifications(previous: str | None, answer: str) -> str:
    return "\n".join(filter(None, [previous, answer]))


def target_label(card) -> str:
    summary = " ".join((card.summary or card.original_text).split())
    if len(summary) > SUMMARY_PREVIEW:
        summary = summary[: SUMMARY_PREVIEW - 1].rstrip() + "…"
    return f"Ответ будет добавлен к заявке «{summary}» ({card.priority.value}, {card.category.value})"
