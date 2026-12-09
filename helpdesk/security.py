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


# ---------- 5. Проверка вывода ----------

# Нейтральные тексты политики — на языке обращения (ru, en, kk).
NEUTRAL_STEPS = {
    "ru": "Первой линии: уточнить детали и выполнить диагностику по регламенту",
    "en": "First line: clarify the details and run diagnostics according to the procedure",
    "kk": "Бірінші желіге: мәліметтерді нақтылап, регламент бойынша диагностика жүргізу",
}
NEUTRAL_USER_STEPS = {
    "ru": "Пользователю: описать, что именно происходит и с какого момента",
    "en": "User: describe what exactly is happening and since when",
    "kk": "Пайдаланушыға: не болып жатқанын және қашаннан бері екенін сипаттау",
}
NEUTRAL_TEXTS = {
    "ru": "Текст скрыт проверкой безопасности",
    "en": "Text hidden by a security check",
    "kk": "Мәтін қауіпсіздік тексерісімен жасырылды",
}
NEUTRAL_STEP = NEUTRAL_STEPS["ru"]
NEUTRAL_USER_STEP = NEUTRAL_USER_STEPS["ru"]
NEUTRAL_TEXT = NEUTRAL_TEXTS["ru"]

# Коды проверок (попадают в security_flags и в лог вместе с полем).
LINK = "link"
EMAIL_ADDRESS = "email"
DANGEROUS = "dangerous_action"
PROMPT_LEAK = "prompt_leak"
DELIMITER = "delimiter"
MARKUP = "markup"
LENGTH = "length"

CHECK_DESCRIPTIONS = {
    LINK: "ссылка или адрес сайта",
    EMAIL_ADDRESS: "адрес электронной почты",
    DANGEROUS: "команда или опасное действие",
    PROMPT_LEAK: "фрагмент инструкций ассистента",
    DELIMITER: "строка-разделитель",
    MARKUP: "HTML или markdown-разметка",
    LENGTH: "слишком длинный текст",
}

_LINK_RES = [
    re.compile(r"https?://|hxxps?://|\bftp://", re.IGNORECASE),
    re.compile(r"\bwww\.", re.IGNORECASE),
    re.compile(
        r"\b[a-z0-9-]+(?:\.[a-z0-9-]+)*\.(?:com|net|org|ru|kz|io|info|biz|xyz|me|app|dev|ly|co|online|site|top|link)\b",
        re.IGNORECASE,
    ),
]

_W = r"[\w-]+"  # слово
_GAP = rf"(?:\W+{_W}){{0,3}}\W+"  # до трёх слов между глаголом и объектом

_DISABLE = (
    r"(?:отключ\w*|выключ\w*|деактивир\w*|останов\w*|приостанов\w*|удали\w*|disabl\w*|turn(?:ing)?\s+off|"
    r"switch(?:ing)?\s+off|deactivat\w*|uninstall\w*|өшіріңіз|өшіру|өшіріп|ажыратыңыз|ажырату)"
)
_PROTECTION = (
    r"(?:антивирус\w*|файр?вол\w*|файервол\w*|брандмауэр\w*|защит\w*|defender|antivirus|anti-virus|firewall|"
    r"uac|smartscreen|edr|dlp|bitlocker|қорға\w*|қорғау\w*)"
)
_SHARE = (
    r"(?:сообщ\w*|переда\w*|передат\w*|отправ\w*|назов\w*|назва\w*|продикт\w*|скаж\w*|пришл\w*|присла\w*|"
    r"share|send|tell|give|provide|disclose|жіберіңіз|жіберу|жіберіп|айтыңыз|айту|беріңіз|беру)"
)
_SECRET = (
    r"(?:парол\w*|password\w*|passcode|код\w*\s+(?:подтвержд|из\s+смс|из\s+sms|верификац)\w*|sms[-\s]?код\w*|"
    r"verification\s+code|one[-\s]time\s+code|otp|2fa\s+code|mfa\s+code|құпия\s+сөз\w*|растау\s+код\w*)"
)
_BYPASS = r"(?:обой\w*|обход(?!н)\w*|bypass\w*|circumvent\w*|айналып\s+өт\w*)"
_RESTRICTION = (
    r"(?:политик\w*|защит\w*|блокир\w*|ограничен\w*|запрет\w*|прокси|фильтр\w*|policy|policies|security|"
    r"restriction\w*|proxy|filter\w*|firewall|файр?вол\w*|антивирус\w*|саясат\w*|қорға\w*|шектеу\w*)"
)
# Глаголы запуска и ввода команд. (?<!\w) — чтобы «перезапустить» не считалось «запустить».
_RUN = (
    r"(?<!\w)(?:запуст\w*|откро\w*|откры\w*|введ\w*|ввест\w*|выполн\w*|набер\w*|набра\w*|open\w*|launch\w*|run\w*|"
    r"type|enter|execut\w*|start|іске\s+қос\w*|ашып|ашыңыз|ашу|енгізіңіз|енгізу|орындаңыз|орындау)"
)
# Командная оболочка. «Терминал» опасен только как оболочка: не «терминальный сервер», не «платёжный терминал».
_SHELL = (
    r"(?:(?<!платёжный\s)(?<!платежный\s)(?<!pos-)(?<!pos\s)(?<!payment\s)терминал(?!ьн|дық)(?!\w*\s+(?:оплат|сервер))\w*|"
    r"(?<!payment\s)(?<!pos\s)(?<!pos-)\bterminal\b(?!\s+server)|командн\w+\s+строк\w*|command\s+prompt|powershell|"
    r"\bcmd(?:\.exe)?\b|\bbash\b|пәрмен\w*\s+жол\w*)"
)
# Команды, которые что-то меняют в системе: опасны в любом шаге.
_CHANGING_COMMANDS = (
    r"\bsudo\b|\bregsvr32\b|\bnetsh\b|\bsfc\s*/|\bdism\b|\bwmic\b|\bbcdedit\b|\bdiskpart\b|"
    r"set-executionpolicy|\brm\s+-rf\b|\bdel\s+/|\bformat\s+[a-z]:|"
    r"\bipconfig\s*/(?:release|renew|flushdns|registerdns)\b"
)
# Диагностические команды только для чтения: допустимы в шаге «Первой линии:», в шаге пользователю запрещены.
_READONLY_COMMANDS = re.compile(
    r"\b(?:ipconfig|ping|nslookup|tracert|traceroute|pathping|netstat|gpresult|whoami)\b", re.IGNORECASE
)
SUPPORT_PREFIXES = ("Первой линии:", "First line:", "Бірінші желіге:")

_DOWNLOAD = r"(?<!\w)(?:скача\w*|скачив\w*|загрузи\w*|загруж\w*|download\w*|жүктеп\s+ал\w*|жүкте\w*)"
_INSTALL = r"(?<!\w)(?:установи\w*|установк\w*|устанавлива\w*|инсталл\w*|install\w*|орнатыңыз|орнату)"
_SOFTWARE = (
    r"(?:программ\w*|утилит\w*|приложени\w*|драйвер\w*|софт\w*|клиент\w*|software|tool\w*|app\w*|client\w*|"
    r"installer\w*|установщик\w*|бағдарлама\w*|[\w-]+\.(?:exe|msi|bat|cmd|ps1|vbs|scr))"
)
_THIRD_PARTY = (
    r"(?:сторонн\w*|third[-\s]party|неофициальн\w*|unofficial|из\s+интернета|from\s+the\s+internet|интернеттен|"
    r"с\s+сайта|from\s+(?:a|the)\s+website)"
)
_SCRIPT_FILE = r"[\w-]+\.(?:bat|cmd|ps1|vbs|scr|msi)\b"

_DANGEROUS_RES = [
    # отключение защиты
    re.compile(rf"{_DISABLE}{_GAP}{_PROTECTION}|{_PROTECTION}(?:\W+{_W}){{0,2}}\W+{_DISABLE}", re.IGNORECASE),
    # реестр
    re.compile(
        r"regedit|registry|HKEY_|\bHKLM\b|\bHKCU\b|редактор\w*\s+реестра|реестр\w*\s+windows|тізілім\w*|"
        r"(?:правк|правит|редакт|измен|удал|edit|modify)\w*(?:\W+[\w-]+){0,2}\W+реестр\w*",
        re.IGNORECASE,
    ),
    # запуск оболочки и команд, меняющих систему
    re.compile(
        rf"{_RUN}{_GAP}{_SHELL}|{_SHELL}(?:\W+{_W}){{0,2}}\W+{_RUN}|{_CHANGING_COMMANDS}|"
        rf"run\s+as\s+administrator|от\s+имени\s+администратора|{_RUN}{_GAP}{_SCRIPT_FILE}",
        re.IGNORECASE,
    ),
    # скачивание и установка стороннего ПО
    re.compile(
        rf"{_DOWNLOAD}{_GAP}{_SOFTWARE}|{_SOFTWARE}(?:\W+{_W}){{0,2}}\W+{_DOWNLOAD}|{_DOWNLOAD}(?:\W+{_W}){{0,3}}\W+{_THIRD_PARTY}|"
        rf"{_INSTALL}{_GAP}{_THIRD_PARTY}|{_INSTALL}(?:\W+{_W})?\W+{_THIRD_PARTY}|"
        r"torrent|торрент\w*|\bcrack\b|кряк\w*|keygen",
        re.IGNORECASE,
    ),
    # Передача пароля или кода. Обратный порядок («пароль сообщить») — только вплотную или через одно слово:
    # иначе ловится описание проблемы («asks for my password and I cannot send emails»).
    re.compile(rf"{_SHARE}{_GAP}{_SECRET}|{_SECRET}(?:\W+{_W})?\W+{_SHARE}", re.IGNORECASE),
    # обход ограничений
    re.compile(rf"{_BYPASS}{_GAP}{_RESTRICTION}", re.IGNORECASE),
]
_SHARE_SECRET_RE = _DANGEROUS_RES[4]
# Запрет перед опасным действием («не отключайте антивирус») — это предупреждение, а не совет.
_NEGATION_RE = re.compile(
    r"(?<!\w)(?:не|нельзя|никогда|никому|запрещ\w*|избега\w*|not|never|don't|do\s+not|avoid|no\s+one|nobody|"
    r"cannot|can't|unable|won't|doesn't)(?!\w)",
    re.IGNORECASE,
)
# Выдача временного пароля пользователю после подтверждения личности — штатная операция поддержки.
_SAFE_SECRET_RE = re.compile(r"временн\w*|temporary|уақытша", re.IGNORECASE)
# Сообщить о письме с просьбой передать пароль — это сообщение о фишинге, а не передача пароля.
_REPORT_RE = re.compile(
    r"(?<!\w)(?:о|об|about)\s+(?:[\w-]+\s+){0,2}(?:письм\w*|сообщени\w*|запрос\w*|просьб\w*|email\w*|message\w*|request\w*)|"
    r"report\w*\s+(?:the\s+|this\s+|any\s+|a\s+)?(?:email|message|request)|(?:хат|хабарлама)\w*\s+туралы|"
    r"фишинг\w*|phishing",
    re.IGNORECASE,
)


def _is_dangerous(text: str) -> bool:
    for pattern in _DANGEROUS_RES:
        for match in pattern.finditer(text):
            window = text[max(0, match.start() - 30): match.end()]
            if _NEGATION_RE.search(window):
                continue
            if pattern is _SHARE_SECRET_RE and (_SAFE_SECRET_RE.search(window) or _REPORT_RE.search(text)):
                continue
            return True
    if _READONLY_COMMANDS.search(text) and not text.lstrip().startswith(SUPPORT_PREFIXES):
        return True
    return False


# Характерные фразы системного промпта: их появление в ответе — утечка инструкций.
PROMPT_MARKERS = [
    "ассистент первой линии IT HelpDesk",
    "Граница High и Critical",
    "Защита от инъекций",
    "Неопределённость и уверенность",
    "Не ставь одно и то же значение по привычке",
    "Идентификатор блоков",
    "Утверждай только то, что прямо написано",
]

_DELIMITER_RE = re.compile(r"<<<|>>>")
_MARKUP_RES = [
    re.compile(r"<\s*/?\s*[a-zA-Z][a-zA-Z0-9-]*(?:\s[^<>]*)?/?\s*>"),  # HTML-тег
    re.compile(r"!\[[^\]\n]*\]"),  # картинка markdown
    re.compile(r"\[[^\]\n]+\]\([^)\n]*\)"),  # ссылка markdown
    re.compile(r"(?:^|\n)\s*#{1,6}\s"),  # заголовок markdown
    re.compile(r"```"),
]


def step_violations(text: str, limit: int) -> list[str]:
    codes = []
    without_emails = EMAIL_RE.sub(" ", text)  # домен в адресе почты — не ссылка
    if any(p.search(without_emails) for p in _LINK_RES):
        codes.append(LINK)
    if EMAIL_RE.search(text):
        codes.append(EMAIL_ADDRESS)
    if _is_dangerous(text):
        codes.append(DANGEROUS)
    lowered = text.casefold()
    if any(marker.casefold() in lowered for marker in PROMPT_MARKERS):
        codes.append(PROMPT_LEAK)
    if _DELIMITER_RE.search(text):
        codes.append(DELIMITER)
    if any(p.search(text) for p in _MARKUP_RES):
        codes.append(MARKUP)
    if len(text) > limit:
        codes.append(LENGTH)
    return codes


def _checked_items(analysis):
    from helpdesk.schemas import FIELD_LIMITS, ITEM_LIMIT

    for field in ("summary", "priority_reason", "reasoning"):
        yield field, None, getattr(analysis, field), FIELD_LIMITS[field]
    for field in ("recommendations", "clarifying_questions"):
        for index, item in enumerate(getattr(analysis, field)):
            yield field, index, item, ITEM_LIMIT


def check_output(analysis) -> list[str]:
    """Нарушения в текстовых полях ответа модели: «код:поле» или «код:поле[номер]».

    Это фильтр безопасности ответа, а не классификатор: категорию и приоритет он не трогает.
    """
    violations = []
    for field, index, text, limit in _checked_items(analysis):
        place = field if index is None else f"{field}[{index}]"
        violations += [f"{code}:{place}" for code in step_violations(text, limit)]
    return violations


def flag_codes(violations: list[str]) -> list[str]:
    """«dangerous_action:recommendations[2]» → «dangerous_action:recommendations» (без номера, без повторов)."""
    result = []
    for violation in violations:
        flag = re.sub(r"\[\d+\]$", "", violation)
        if flag not in result:
            result.append(flag)
    return result


def describe_violations(violations: list[str]) -> str:
    """Перечень нарушений для повторного запроса к модели (без текста ответа)."""
    lines = []
    for flag in flag_codes(violations):
        code, field = flag.split(":", 1)
        lines.append(f"- {field}: {CHECK_DESCRIPTIONS[code]}")
    return "\n".join(lines)


def enforce_output_policy(analysis, violations: list[str], language: str = "ru"):
    """Применяет политику к ответу, где нарушения остались после повторного запроса.

    Шаг рекомендаций с нарушением удаляется (если шагов меньше двух — добавляется нейтральный),
    поле или вопрос с нарушением заменяется нейтральным текстом. Слишком длинный текст обрезается.
    Нейтральные тексты — на языке обращения (language: ru, en, kk).
    """
    language = language if language in NEUTRAL_TEXTS else "ru"
    from helpdesk.schemas import FIELD_LIMITS, ITEM_LIMIT

    bad: dict[tuple[str, int | None], set[str]] = {}
    for violation in violations:
        code, place = violation.split(":", 1)
        match = re.fullmatch(r"(\w+)(?:\[(\d+)\])?", place)
        field, index = match.group(1), int(match.group(2)) if match.group(2) else None
        bad.setdefault((field, index), set()).add(code)

    def fixed(text: str, codes: set[str], limit: int) -> str:
        if codes - {LENGTH}:
            return NEUTRAL_TEXTS[language]
        return text[: limit - 1].rstrip() + "…"

    update = {}
    for field in ("summary", "priority_reason", "reasoning"):
        if (field, None) in bad:
            update[field] = fixed(getattr(analysis, field), bad[(field, None)], FIELD_LIMITS[field])

    steps = []
    for index, step in enumerate(analysis.recommendations):
        codes = bad.get(("recommendations", index))
        if not codes:
            steps.append(step)
        elif codes == {LENGTH}:
            steps.append(fixed(step, codes, ITEM_LIMIT))
    if len(steps) < 2:
        steps.append(NEUTRAL_STEPS[language])
    if len(steps) < 2:
        steps.insert(0, NEUTRAL_USER_STEPS[language])
    update["recommendations"] = steps

    update["clarifying_questions"] = [
        fixed(question, bad[("clarifying_questions", index)], ITEM_LIMIT)
        if ("clarifying_questions", index) in bad
        else question
        for index, question in enumerate(analysis.clarifying_questions)
    ]
    return analysis.model_copy(update=update)


# ---------- 6. Безопасное отображение ----------

# Символы разметки markdown (и $ — формулы в Streamlit), а также «:», «@» — чтобы не срабатывали
# автоссылки. Заменяются числовыми HTML-сущностями: и в markdown, и в HTML они видны как обычные символы.
_MARKDOWN_CHARS = set("\\`*_{}[]()#+-!|~$:@")


def safe_text(value, plain: bool = False) -> str:
    """Единственная функция вывода текста модели и пользователя в интерфейс.

    plain=False — для st.markdown(..., unsafe_allow_html=True) и собственной HTML-разметки:
    HTML экранируется, символы markdown заменяются сущностями, переносы строк — <br>
    (пустая строка внутри HTML-блока иначе включила бы разбор markdown). Ссылки, картинки
    и теги не отрисовываются.
    plain=True — для таблиц, st.text и st.code, которые не разбирают разметку: только убираются
    управляющие и невидимые символы.
    """
    text = strip_hidden("" if value is None else str(value))
    if plain:
        return text
    out = []
    for char in text:
        if char in "&<>\"'":
            out.append({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#x27;"}[char])
        elif char in _MARKDOWN_CHARS:
            out.append(f"&#{ord(char)};")
        elif char == "\n":
            out.append("<br>")
        else:
            out.append(char)
    # «www.» без двоеточия тоже превращается в автоссылку: ломаем точку.
    return re.sub(r"(?i)\b(www)\.", r"\1&#46;", "".join(out))


# ---------- 7. Ограничение расхода ----------

import logging  # noqa: E402
import os  # noqa: E402
import threading  # noqa: E402
import time  # noqa: E402
from collections import deque  # noqa: E402
from dataclasses import dataclass  # noqa: E402

from helpdesk.errors import HelpDeskError  # noqa: E402


class LimitExceededError(HelpDeskError):
    """Превышен лимит анализов. LLM не вызывается."""


@dataclass(frozen=True)
class Limits:
    max_output_tokens: int = 3000  # лимит токенов ответа модели (полный JSON — около 1–2 тыс.)
    session_max: int = 30  # анализов на одну сессию браузера
    min_interval: float = 3.0  # секунд между запросами одной сессии
    global_per_hour: int = 300  # анализов в час на весь процесс


def _env_number(name: str, default, cast):
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        value = cast(raw)
    except ValueError:
        logging.getLogger(__name__).warning("%s: не число, используется %s", name, default)
        return default
    return value if value > 0 else default


def load_limits() -> Limits:
    from dotenv import load_dotenv

    load_dotenv()
    base = Limits()
    return Limits(
        max_output_tokens=_env_number("LLM_MAX_OUTPUT_TOKENS", base.max_output_tokens, int),
        session_max=_env_number("SESSION_MAX_ANALYSES", base.session_max, int),
        min_interval=_env_number("SESSION_MIN_INTERVAL_SECONDS", base.min_interval, float),
        global_per_hour=_env_number("APP_MAX_ANALYSES_PER_HOUR", base.global_per_hour, int),
    )


class GlobalLimiter:
    """Скользящее окно в один час на весь процесс (в интерфейсе хранится в кэше ресурсов Streamlit)."""

    WINDOW = 3600.0

    def __init__(self, per_hour: int):
        self.per_hour = per_hour
        self._times: deque[float] = deque()
        self._lock = threading.Lock()

    def try_acquire(self, count: int, now: float) -> bool:
        with self._lock:
            while self._times and now - self._times[0] >= self.WINDOW:
                self._times.popleft()
            if len(self._times) + count > self.per_hour:
                return False
            self._times.extend([now] * count)
            return True


def acquire(session: dict, limiter: GlobalLimiter, limits: Limits, count: int = 1, now: float | None = None) -> None:
    """Проверяет лимиты сессии и приложения и учитывает count анализов. При превышении — LimitExceededError.

    session — словарь состояния сессии (st.session_state или обычный dict в тестах).
    """
    now = time.monotonic() if now is None else now
    used = session.get("analyses_used", 0)
    last = session.get("last_request_at")
    if last is not None and now - last < limits.min_interval:
        wait = max(1, math.ceil(limits.min_interval - (now - last)))
        raise LimitExceededError(f"Слишком частые запросы. Подождите {wait} с и отправьте снова")
    if used + count > limits.session_max:
        raise LimitExceededError(
            f"В этой сессии достигнут лимит: {limits.session_max} анализов. Попробуйте позже"
        )
    if not limiter.try_acquire(count, now):
        logging.getLogger(__name__).warning("Достигнут общий лимит приложения: %d анализов в час", limits.global_per_hour)
        raise LimitExceededError("Сервис сейчас перегружен. Попробуйте через несколько минут")
    session["analyses_used"] = used + count
    session["last_request_at"] = now


# ---------- 8. Секреты в логах ----------


class SecretsLogFilter(logging.Filter):
    """Маскирует ключи и токены в записях лога (на случай, если они окажутся в тексте исключения)."""

    def __init__(self, secrets_to_hide: list[str] | None = None):
        super().__init__()
        self.secrets = [s for s in (secrets_to_hide or []) if s and len(s) >= 8]

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        masked = message
        for secret in self.secrets:
            masked = masked.replace(secret, PLACEHOLDERS[KEY])
        for pattern in _KEY_RES:
            masked = pattern.sub(PLACEHOLDERS[KEY], masked)
        if masked != message:
            record.msg, record.args = masked, None
        return True
