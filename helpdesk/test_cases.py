"""Пять тестовых обращений из кейса (используются в интерфейсе и в скрипте прогона)."""

TEST_CASES: list[dict] = [
    {
        "id": 1,
        "label": "Outlook",
        "text": "Не могу войти в корпоративную почту Outlook.",
        "expected": "Email / Outlook",
    },
    {
        "id": 2,
        "label": "VPN",
        "text": "Не работает подключение к VPN.",
        "expected": "Network / VPN",
    },
    {
        "id": 3,
        "label": "Блокировка учётки",
        "text": "Не могу войти в Windows: система сообщает, что учётная запись заблокирована.",
        "expected": "Active Directory / учётные записи",
    },
    {
        "id": 4,
        "label": "Teams",
        "text": "Не открывается Microsoft Teams, невозможно подключиться к собранию.",
        "expected": "Microsoft 365 / Teams",
    },
    {
        "id": 5,
        "label": "Отдел без доступа",
        "text": "У всего отдела отсутствует доступ к корпоративной системе.",
        "expected": "IT Services / корпоративные системы",
    },
]
