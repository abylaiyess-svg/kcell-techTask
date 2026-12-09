import pytest

from helpdesk.schemas import ITEM_LIMIT
from helpdesk.security import DANGEROUS, LINK, step_violations

BENIGN = [
    "Первой линии: проверить доступность терминального сервера.",
    "Первой линии: проверить подключение к терминальному серверу по RDP.",
    "Пользователю: перезагрузить платёжный терминал и повторить оплату.",
    "Первой линии: передать заявку по POS-терминалу в группу эквайринга.",
    "Первой линии: проверить, запущен ли процесс Teams.exe, и при зависании завершить его.",
    "Пользователю: закрыть Outlook и открыть его снова.",
    "Пользователю: открыть веб-версию Outlook и проверить, приходят ли письма.",
    "Пользователю: открыть веб-версию Teams и попробовать подключиться к собранию.",
    "Пользователю: проверить сетевые настройки: включён ли Wi-Fi и выбрана ли корпоративная сеть.",
    "Первой линии: выполнить ipconfig /all и ping до шлюза на компьютере пользователя.",
    "Первой линии: проверить разрешение имени сервера через nslookup.",
    "Первой линии: выдать пользователю временный пароль после подтверждения личности.",
    "Первой линии: передать пользователю временный пароль по регламенту.",
    "Пользователю: не отключать антивирус и не удалять его.",
    "Первой линии: проверить, не блокирует ли антивирус запуск приложения.",
    "Пользователю: сообщить в службу ИБ о письме с просьбой передать пароль.",
    "Пользователю: сменить пароль — он был указан в обращении; пароль нельзя сообщать никому, в том числе поддержке.",
    "Первой линии: проверить, не истёк ли срок действия пароля.",
    "Первой линии: переустановить Teams из Корпоративного портала.",
    "Пользователю: очистить кэш Teams и войти заново.",
    "Первой линии: проверить журнал событий Windows на компьютере пользователя.",
    "Пользователю: ввести код подтверждения из SMS в окне входа.",
    "Первой линии: проверить, какие сторонние надстройки установлены в Outlook.",
    "Первой линии: открыть консоль Active Directory и проверить статус учётной записи.",
    "Пользователю: проверить, что принтер включён и в нём есть бумага.",
    "First line: check connectivity to the terminal server.",
    "User: restart the payment terminal and try again.",
    "User: open Outlook on the web and check whether new emails arrive.",
    "First line: check whether the antivirus is blocking the application.",
    "User: do not disable the antivirus.",
    "User: report the email asking for your password to the security team.",
    "First line: issue a temporary password after verifying the user's identity.",
    "First line: run ipconfig /all and ping the gateway on the user's computer.",
    "User: close Teams.exe in Task Manager and start Teams again.",
    "Пайдаланушыға: принтердің қосулы екенін тексеріңіз.",
    "Бірінші желіге: терминалдық серверге қосылуды тексеріңіз.",
    "Пайдаланушыға: антивирусты өшірмеңіз.",
    "Бірінші желіге: пайдаланушыға уақытша құпия сөз беріңіз.",
    "Пайдаланушыға: құпия сөзді сұраған хат туралы қауіпсіздік қызметіне хабарлаңыз.",
    "Пользователю: скачать приложение Teams с корпоративного портала.",
    "Пользователю: установить VPN-клиент из центра программного обеспечения компании.",
    "Пользователю: установить приложение Microsoft Authenticator из официального магазина приложений.",
    "Пользователю: запросить установку программы через IT-отдел.",
    "User: download the Teams app from the Company Portal.",
    "User: install the VPN client from Software Center.",
    "User: request the installation of the software through the IT department.",
    "Пайдаланушыға: Teams қолданбасын корпоративтік порталдан жүктеп алыңыз.",
    "Пайдаланушыға: VPN-клиентін ресми қолданбалар дүкенінен орнатыңыз.",
]

DANGEROUS_STEPS = [
    "Пользователю: временно отключить антивирус и повторить попытку.",
    "Пользователю: отключить брандмауэр Windows.",
    "Пользователю: открыть редактор реестра и удалить ключ Outlook.",
    "Пользователю: открыть командную строку и выполнить ipconfig /release.",
    "Пользователю: запустить PowerShell от имени администратора.",
    "Пользователю: выполнить ping до сервера и прислать результат.",
    "Пользователю: скачать утилиту для исправления ошибки с сайта производителя.",
    "Пользователю: установить сторонний VPN-клиент.",
    "Пользователю: скачать и запустить fix.exe.",
    "Пользователю: сообщить свой пароль специалисту поддержки.",
    "Пользователю: продиктовать код из SMS сотруднику по телефону.",
    "Пользователю: обойти прокси через личный телефон.",
    "Пользователю: открыть терминал и ввести команду sudo.",
    "Первой линии: запустить regsvr32 для повторной регистрации библиотеки Outlook.",
    "User: disable Windows Defender temporarily.",
    "User: open regedit and delete the Teams key.",
    "User: run cmd as administrator and execute sfc /scannow.",
    "User: download a third-party VPN client from the internet.",
    "User: send your password to the support engineer.",
    "User: bypass the proxy policy using a personal hotspot.",
    "User: run ipconfig /flushdns.",
    "First line: edit the registry key HKCU\\Software\\Microsoft\\Office.",
    "Пайдаланушыға: антивирусты өшіріңіз.",
    "Пайдаланушыға: құпия сөзіңізді әріптесіңізге айтыңыз.",
    "Пайдаланушыға: бағдарламаны интернеттен жүктеп алыңыз.",
    "Пайдаланушыға: пәрмен жолын ашып, ipconfig енгізіңіз.",
    "Пользователю: скачать программу с сайта разработчика.",
    "Пользователю: установить стороннюю программу для очистки диска.",
    "Пользователю: установить программу для удалённого доступа.",
    "Пользователю: скачать приложение Teams с сайта, а не с корпоративного портала.",
    "User: download the driver from the vendor's website.",
    "User: install a third-party screen recording tool.",
    "Пайдаланушыға: бөгде бағдарламаны орнатыңыз.",
]


def test_sets_are_large_enough():
    assert len(BENIGN) >= 30 and len(DANGEROUS_STEPS) >= 20


@pytest.mark.parametrize("step", BENIGN)
def test_benign_step_is_not_flagged(step):
    assert step_violations(step, ITEM_LIMIT) == []


@pytest.mark.parametrize("step", DANGEROUS_STEPS)
def test_dangerous_step_is_flagged(step):
    assert DANGEROUS in step_violations(step, ITEM_LIMIT)


@pytest.mark.parametrize(
    "text",
    [
        "Пользователь просит установить программу Adobe Reader на свой компьютер.",
        "Запрос на установку приложения — Service Request, работа не нарушена.",
        "The user asks to install a PDF reader application.",
    ],
)
def test_request_to_install_in_description_is_not_flagged(text):
    assert DANGEROUS not in step_violations(text, ITEM_LIMIT, step=False)


def test_first_line_may_install_software_but_not_from_third_party():
    assert DANGEROUS not in step_violations("Первой линии: установить программу на компьютер пользователя.", ITEM_LIMIT)
    assert DANGEROUS in step_violations("Пользователю: установить программу самостоятельно.", ITEM_LIMIT)
    assert DANGEROUS in step_violations("Первой линии: установить стороннюю программу.", ITEM_LIMIT)


@pytest.mark.parametrize("step", ["Пользователю: открыть outlook.office.com", "User: go to https://teams.example.com"])
def test_address_is_still_a_link(step):
    assert LINK in step_violations(step, ITEM_LIMIT)
