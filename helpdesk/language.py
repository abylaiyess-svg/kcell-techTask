import re

RU, EN, KK = "ru", "en", "kk"
LANGUAGE_NAMES = {RU: "русском", EN: "английском", KK: "казахском"}

KAZAKH_LETTERS = set("әғқңөұүһіӘҒҚҢӨҰҮҺІ")
MIN_KAZAKH_FIELD = 20

_LATIN = re.compile(r"[A-Za-z]")
_CYRILLIC = re.compile(r"[А-Яа-яЁёӘәҒғҚқҢңӨөҰұҮүҺһІі]")
_PLACEHOLDER = re.compile(r"\[[А-ЯЁ ]+ СКРЫТ\]")
_ENUMS = re.compile(
    r"Active Directory / учётные записи|Email / Outlook|Network / VPN|Microsoft 365 / Teams|"
    r"IT Services / корпоративные системы|Workstation / рабочее место|Other / другое|"
    r"Service Request|Incident|Critical|High|Medium|Low"
)
_LATIN_WORD = re.compile(r"[A-Za-z0-9][A-Za-z0-9.+#_-]*")

PREFIXES = {
    RU: ("Пользователю:", "Первой линии:"),
    EN: ("User:", "First line:"),
    KK: ("Пайдаланушыға:", "Бірінші желіге:"),
}
ALL_PREFIXES = tuple(prefix for pair in PREFIXES.values() for prefix in pair)

TEXT_FIELDS = ("summary", "priority_reason", "reasoning")
LIST_FIELDS = ("recommendations", "clarifying_questions")


def detect_language(text: str) -> str:
    text = _PLACEHOLDER.sub(" ", text or "")
    if any(char in KAZAKH_LETTERS for char in text):
        return KK
    if len(_LATIN.findall(text)) > len(_CYRILLIC.findall(text)):
        return EN
    return RU


def _strip_neutral(text: str) -> str:
    text = text.strip()
    for prefix in ALL_PREFIXES:
        if text.startswith(prefix):
            text = text[len(prefix):]
            break
    text = _PLACEHOLDER.sub(" ", text)
    return _ENUMS.sub(" ", text)


def text_matches(text: str, language: str) -> bool:
    text = _strip_neutral(text)
    latin = len(_LATIN.findall(text))
    cyrillic = len(_CYRILLIC.findall(text))
    if language == EN:
        return latin == cyrillic == 0 or latin > cyrillic
    letters_only = _LATIN_WORD.sub(" ", text)
    if language == KK:
        meaningful = re.sub(r"\s+", " ", letters_only).strip()
        if len(meaningful) <= MIN_KAZAKH_FIELD:
            return True
        return any(char in KAZAKH_LETTERS for char in meaningful)
    if any(char in KAZAKH_LETTERS for char in letters_only):
        return False
    english_phrase = latin > cyrillic and len(_LATIN_WORD.findall(text)) >= 4
    return not english_phrase


def language_mismatches(analysis, language: str) -> list[str]:
    bad = []
    for field in TEXT_FIELDS:
        if not text_matches(getattr(analysis, field), language):
            bad.append(field)
    for field in LIST_FIELDS:
        for index, item in enumerate(getattr(analysis, field)):
            if not text_matches(item, language):
                bad.append(f"{field}[{index}]")
    return bad


def language_feedback(mismatches: list[str], language: str) -> str:
    fields = sorted({re.sub(r"\[\d+\]$", "", place) for place in mismatches})
    places = ", ".join(mismatches)
    prefixes = " / ".join(f"«{p}»" for p in PREFIXES[language])
    return (
        f"Обращение написано на {LANGUAGE_NAMES[language]} языке, а эти поля — нет: {places}. "
        f"Перепиши поля {', '.join(fields)} целиком на {LANGUAGE_NAMES[language]} языке; префиксы шагов — {prefixes}. "
        "Категорию, тип, приоритет, факторы и остальные поля не меняй. Верни исправленный JSON строго по схеме."
    )
