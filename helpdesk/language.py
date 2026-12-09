import re

RU, EN, KK = "ru", "en", "kk"
LANGUAGE_NAMES = {RU: "русском", EN: "английском", KK: "казахском"}

KAZAKH_LETTERS = set("әғқңөұүһіӘҒҚҢӨҰҮҺІ")
MIN_KAZAKH_FIELD = 20

ENGLISH_MAX_CYRILLIC_SHARE = 0.15
FOREIGN_MIN_WORDS = 4

_LATIN = re.compile(r"[A-Za-z]")
_CYRILLIC = re.compile(r"[А-Яа-яЁёӘәҒғҚқҢңӨөҰұҮүҺһІі]")
_PLACEHOLDER = re.compile(r"\[[А-ЯЁ ]+ СКРЫТ\]")
_ENUMS = re.compile(
    r"Active Directory / учётные записи|Email / Outlook|Network / VPN|Microsoft 365 / Teams|"
    r"IT Services / корпоративные системы|Workstation / рабочее место|Other / другое|"
    r"Service Request|Incident|Critical|High|Medium|Low"
)
_LATIN_WORD = re.compile(r"[A-Za-z0-9][A-Za-z0-9.+#_-]*")
_NOISE = re.compile(
    r"https?://\S+|www\.\S+|\S+@\S+"
    r"|(?:[A-Za-z]:)?[\\/]{1,2}[^\s«»\"'“”]*[\\/][^\s«»\"'“”]*"
    r"|[^\s«»\"'“”(),;:!?]*\d[^\s«»\"'“”(),;:!?]*"
)
_QUOTED = re.compile(r"«[^»]*»|“[^”]*”|\"[^\"]*\"|`[^`]*`")
_WORD = re.compile(r"[A-Za-zА-Яа-яЁёӘәҒғҚқҢңӨөҰұҮүҺһІі]+(?:[-'][A-Za-zА-Яа-яЁёӘәҒғҚқҢңӨөҰұҮүҺһІі]+)*")


def _words(text: str) -> tuple[int, int]:
    words = _WORD.findall(_NOISE.sub(" ", _PLACEHOLDER.sub(" ", text)))
    cyrillic = sum(1 for word in words if _CYRILLIC.search(word))
    return cyrillic, len(words)


def _mostly_latin(cyrillic: int, total: int) -> bool:
    return total > 0 and cyrillic < ENGLISH_MAX_CYRILLIC_SHARE * total


PREFIXES = {
    RU: ("Пользователю:", "Первой линии:"),
    EN: ("User:", "First line:"),
    KK: ("Пайдаланушыға:", "Бірінші желіге:"),
}
ALL_PREFIXES = tuple(prefix for pair in PREFIXES.values() for prefix in pair)

TEXT_FIELDS = ("summary", "priority_reason", "reasoning")
LIST_FIELDS = ("recommendations", "clarifying_questions")


def detect_language(text: str) -> str:
    text = text or ""
    if any(char in KAZAKH_LETTERS for char in _PLACEHOLDER.sub(" ", text)):
        return KK
    cyrillic, total = _words(text)
    return EN if _mostly_latin(cyrillic, total) else RU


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
    if language == EN:
        latin = len(_LATIN.findall(text))
        cyrillic = len(_CYRILLIC.findall(text))
        return latin == cyrillic == 0 or latin > cyrillic
    text = _QUOTED.sub(" ", text)
    cyrillic, total = _words(text)
    if total - cyrillic >= FOREIGN_MIN_WORDS and _mostly_latin(cyrillic, total):
        return False
    letters_only = _LATIN_WORD.sub(" ", _NOISE.sub(" ", text))
    if language == KK:
        meaningful = re.sub(r"\s+", " ", letters_only).strip()
        if len(meaningful) <= MIN_KAZAKH_FIELD:
            return True
        return any(char in KAZAKH_LETTERS for char in meaningful)
    return not any(char in KAZAKH_LETTERS for char in letters_only)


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
