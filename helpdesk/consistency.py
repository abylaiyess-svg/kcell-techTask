import re

_SENTENCE = re.compile(r"[^.;!?,]+")
_WORKAROUND = re.compile(r"обходн\w*\s+(?:пут\w*|вариант\w*|способ\w*)|workaround\w*|балама\s+жол\w*|айналып\s+өт\w*", re.IGNORECASE)
_NOT_STATED = re.compile(
    r"не\s+(?:указан\w*|упомянут\w*|назван\w*|сказано|сообщ\w*)|неизвестн\w*|"
    r"not\s+(?:stated|mentioned|specified|indicated|given)|unknown|"
    r"көрсетілмеген|айтылмаған|белгісіз",
    re.IGNORECASE,
)
_NO_WORKAROUND_STATED = re.compile(
    r"\bno\s+workaround\w*\s+(?:is\s+|was\s+)?(?:mentioned|stated|specified|given|indicated)", re.IGNORECASE
)


def factor_text_conflicts(analysis) -> list[str]:
    if analysis.workaround.value == "unknown":
        return []
    for sentence in _SENTENCE.findall(analysis.priority_reason):
        if (_WORKAROUND.search(sentence) and _NOT_STATED.search(sentence)) or _NO_WORKAROUND_STATED.search(sentence):
            return ["workaround"]
    return []


def factor_feedback(conflicts: list[str], analysis) -> str:
    values = ", ".join(f'{name} = "{getattr(analysis, name).value}"' for name in conflicts)
    return (
        f"Факторы {values} противоречат priority_reason: там сказано, что это в обращении не указано. "
        'Значение, отличное от "unknown", ставь только если оно прямо следует из текста обращения или уточнений; '
        'если не следует — поставь "unknown". Остальные поля не меняй. Верни исправленный JSON строго по схеме.'
    )
