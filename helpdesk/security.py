"""Проверки безопасности ввода и вывода.

Здесь нет правил классификации: категорию и приоритет определяет только LLM.
Функции модуля защищают запрос к модели (очистка, маскирование) и её ответ
(проверка вывода), а также ограничивают расход.
"""

import math
import re
import unicodedata

# ---------- 1. Очистка ввода ----------

MAX_EMPTY_LINES = 3  # больше трёх пустых строк подряд сокращаются до одной
MAX_REPEAT = 50  # больше 50 одинаковых символов подряд сокращаются до трёх

_KEEP_CONTROL = {"\n", "\t"}


def _is_hidden(char: str) -> bool:
    """Управляющие символы (Cc) и символы формата (Cf): нулевой ширины, смена направления текста, мягкий перенос."""
    if char in _KEEP_CONTROL:
        return False
    return unicodedata.category(char) in ("Cc", "Cf")


def strip_hidden(text: str) -> str:
    return "".join(char for char in text if not _is_hidden(char))


def neutralize_delimiters(text: str) -> str:
    """«<<<» и «>>>» (и длиннее) — части разделителей блока обращения. Заменяем на похожие безопасные символы."""
    text = re.sub(r"<{3,}", lambda m: "‹" * len(m.group()), text)
    return re.sub(r">{3,}", lambda m: "›" * len(m.group()), text)


def sanitize_input(text: str) -> str:
    """Очистка текста обращения и ответов на уточнения перед отправкой в LLM.

    NFKC приводит «похожие» символы к обычным (полноширинные ＜＜＜ становятся <<<),
    поэтому нейтрализация разделителей идёт после нормализации.
    """
    text = unicodedata.normalize("NFKC", text or "")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = strip_hidden(text)
    text = "\n".join(line.rstrip() for line in text.split("\n"))
    text = re.sub(r"\n{%d,}" % (MAX_EMPTY_LINES + 2), "\n\n", text)
    text = re.sub(r"(.)\1{%d,}" % MAX_REPEAT, r"\1\1\1", text)
    return neutralize_delimiters(text).strip()


# ---------- 3. Маскирование секретов и персональных данных ----------

PASSWORD = "пароль"
CARD = "номер карты"
IIN = "ИИН"
KEY = "ключ или токен"
PHONE = "телефон"
EMAIL = "email"

PLACEHOLDERS = {
    PASSWORD: "[ПАРОЛЬ СКРЫТ]",
    CARD: "[НОМЕР КАРТЫ СКРЫТ]",
    IIN: "[ИИН СКРЫТ]",
    KEY: "[КЛЮЧ СКРЫТ]",
    PHONE: "[ТЕЛЕФОН СКРЫТ]",
    EMAIL: "[EMAIL СКРЫТ]",
}

EMAIL_RE = re.compile(r"(?<![\w.+-])[\w.+-]+@[\w-]+(?:\.[\w-]+)*\.[A-Za-z]{2,}(?![\w-])")

_KEY_RES = [
    re.compile(r"\bsk-[A-Za-z0-9_\-]{16,}"),
    re.compile(r"\bBearer\s+[A-Za-z0-9._\-~+/=]{16,}", re.IGNORECASE),
    re.compile(r"\b(?:ghp|gho|ghs|github_pat|xox[abposr])_?[A-Za-z0-9_\-]{20,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
]
_LONG_TOKEN_RE = re.compile(r"(?<![\w+/=.\-])[A-Za-z0-9+/_\-=.]{32,}(?![\w+/=.\-])")
_UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")

_PASSWORD_WORD = r"(?:пароль|пароля|паролем|парольі?|password|passwd|pwd|құпия\s+сөз\w*)"
# Пароль после ключевого слова и явного разделителя «:», «=», « - » (между ними допускается до трёх слов:
# «пароль от почты: …»).
_PASSWORD_SEP_RE = re.compile(
    rf"(?P<head>\b{_PASSWORD_WORD}(?:\s+[^\s:=]+){{0,3}}?\s*(?::|=|\s[-–—]\s)\s*)(?P<value>[^\s]+)",
    re.IGNORECASE,
)
# Пароль сразу после ключевого слова, без разделителя: маскируем, только если похоже на пароль.
_PASSWORD_SPACE_RE = re.compile(rf"(?P<head>\b{_PASSWORD_WORD}\s+)(?P<value>[^\s]+)", re.IGNORECASE)

_CARD_RE = re.compile(r"(?<!\d)(?:\d[ -]?){12,18}\d(?!\d)")
_IIN_RE = re.compile(r"(?<!\d)\d{12}(?!\d)")
_PHONE_RE = re.compile(
    r"(?<![\w+])(?:\+7|8|\+\d{1,3})[\s\-]?\(?\d{3}\)?[\s\-]?\d{3}[\s\-]?\d{2}[\s\-]?\d{2}(?!\d)"
)


def luhn_valid(digits: str) -> bool:
    total = 0
    for index, char in enumerate(reversed(digits)):
        value = int(char)
        if index % 2 == 1:
            value *= 2
            if value > 9:
                value -= 9
        total += value
    return total % 10 == 0


def iin_valid(digits: str) -> bool:
    """ИИН Казахстана: дата рождения ГГММДД, век и пол (1–6), контрольная цифра."""
    if len(digits) != 12 or not digits.isdigit():
        return False
    month, day, century = int(digits[2:4]), int(digits[4:6]), int(digits[6])
    if not (1 <= month <= 12 and 1 <= day <= 31 and 1 <= century <= 6):
        return False
    numbers = [int(char) for char in digits]
    control = sum(n * w for n, w in zip(numbers[:11], range(1, 12))) % 11
    if control == 10:
        weights = [3, 4, 5, 6, 7, 8, 9, 10, 11, 1, 2]
        control = sum(n * w for n, w in zip(numbers[:11], weights)) % 11
        if control == 10:
            return False
    return control == numbers[11]


def _entropy(token: str) -> float:
    counts = {char: token.count(char) for char in set(token)}
    return -sum(c / len(token) * math.log2(c / len(token)) for c in counts.values())


def _looks_like_secret(token: str) -> bool:
    """Длинная строка высокой энтропии: буквы и цифры вперемешку. UUID не считаем секретом (это идентификаторы ошибок)."""
    if _UUID_RE.match(token):
        return False
    has_digit = any(c.isdigit() for c in token)
    has_alpha = any(c.isalpha() for c in token)
    return has_digit and has_alpha and _entropy(token) >= 3.5


def _password_value(value: str) -> tuple[str, str]:
    """Отделяет от значения пароля завершающую пунктуацию предложения."""
    stripped = value.rstrip(".,;)»\"'")
    return stripped, value[len(stripped):]


def _is_cyrillic_word(value: str) -> bool:
    return bool(re.fullmatch(r"[А-Яа-яЁёӘәҒғҚқҢңӨөҰұҮүҺһІі]+", value))


def mask_sensitive(text: str) -> tuple[str, list[str]]:
    """Заменяет секреты и персональные данные заполнителями. Возвращает (текст, типы найденных данных)."""
    found: list[str] = []

    def mark(kind: str) -> str:
        if kind not in found:
            found.append(kind)
        return PLACEHOLDERS[kind]

    for pattern in _KEY_RES:
        text = pattern.sub(lambda m: mark(KEY), text)
    text = _LONG_TOKEN_RE.sub(lambda m: mark(KEY) if _looks_like_secret(m.group()) else m.group(), text)
    text = EMAIL_RE.sub(lambda m: mark(EMAIL), text)

    def password_after_separator(match: re.Match) -> str:
        value, tail = _password_value(match.group("value"))
        # После «пароль:» обычное русское слово — скорее продолжение фразы («пароль: теперь не подходит»).
        if not value or value.startswith("[") or _is_cyrillic_word(value):
            return match.group()
        return match.group("head") + mark(PASSWORD) + tail

    def password_after_space(match: re.Match) -> str:
        value, tail = _password_value(match.group("value"))
        if not value or value.startswith("["):
            return match.group()
        # Без разделителя маскируем только то, что похоже на пароль: есть цифра или спецсимвол.
        if not re.search(r"[\d!@#$%^&*_+=?~]", value):
            return match.group()
        return match.group("head") + mark(PASSWORD) + tail

    text = _PASSWORD_SEP_RE.sub(password_after_separator, text)
    text = _PASSWORD_SPACE_RE.sub(password_after_space, text)

    def card(match: re.Match) -> str:
        digits = re.sub(r"\D", "", match.group())
        if 13 <= len(digits) <= 19 and luhn_valid(digits):
            return mark(CARD)
        return match.group()

    text = _CARD_RE.sub(card, text)
    text = _IIN_RE.sub(lambda m: mark(IIN) if iin_valid(m.group()) else m.group(), text)
    text = _PHONE_RE.sub(lambda m: mark(PHONE), text)
    return text, found
