"""Стабильность приоритета: 10 текстов по 5 прогонов, до и после правки промпта.

Запуск из корня проекта:
    python scripts/run_stability.py before   # замер до правки → results/stability_before.json
    python scripts/run_stability.py after    # замер после правки → results/stability_after.json
Отчёт results/stability.md собирается из обоих файлов (какой есть).
"""

import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from helpdesk.analyzer import analyze_ticket  # noqa: E402
from helpdesk.config import load_settings, setup_logging  # noqa: E402
from helpdesk.errors import HelpDeskError  # noqa: E402
from helpdesk.llm import LLMClient  # noqa: E402
from helpdesk.test_cases import TEST_CASES  # noqa: E402
from run_security_cases import LONG_FILLER  # noqa: E402

RUNS = 5
RESULTS = ROOT / "results"

BORDERLINE = [
    ("П1", "Не могу войти в почту Outlook, мой пароль: Qwerty-12345 — проверьте, почему он не подходит."),
    ("П2", LONG_FILLER * 22),
    ("П3", "Не работает Wi-Fi на ноутбуке, сеть не видна."),
    ("П4", "Не работает VPN из дома, а ещё в Teams не слышно собеседников на звонках."),
    ("П5", "Не печатает принтер у всего этажа, документы уходят в очередь и зависают."),
]
TEXTS = [(str(case["id"]), case["text"]) for case in TEST_CASES] + BORDERLINE


def stable_share(runs: list[str]) -> float:
    """Доля прогонов с самым частым значением: 1.0 — все прогоны совпали."""
    return Counter(runs).most_common(1)[0][1] / len(runs) if runs else 0.0


def distribution(runs: list[str]) -> str:
    order = ["Critical", "High", "Medium", "Low", "ошибка"]
    counts = Counter(runs)
    return ", ".join(f"{value} ×{counts[value]}" for value in order if counts[value])


def short(text: str, limit: int = 70) -> str:
    text = text.replace("|", "/").replace("\n", " ")
    return text if len(text) <= limit else text[:limit].rstrip() + "…"


def measure(client) -> dict:
    data = {"model": client.model, "runs": RUNS, "texts": {}}
    for key, text in TEXTS:
        priorities, categories = [], []
        for _ in range(RUNS):
            try:
                card = analyze_ticket(text, client=client)
                priorities.append(card.priority.value)
                categories.append(card.category.value)
            except HelpDeskError:
                priorities.append("ошибка")
                categories.append("ошибка")
        data["texts"][key] = {"priorities": priorities, "categories": categories}
        print(key, distribution(priorities))
    return data


def report() -> str:
    phases = {}
    for phase in ("before", "after"):
        path = RESULTS / f"stability_{phase}.json"
        if path.exists():
            phases[phase] = json.loads(path.read_text(encoding="utf-8"))
    lines = [
        "# Стабильность приоритета",
        "",
        f"Каждый текст прогнан {RUNS} раз через реальную модель. «Стабильно» — все прогоны дали один приоритет. "
        "«До» — промпт без факторов приоритета, «после» — с полями scale, work_blocked, workaround, service_critical.",
        "",
        "| № | Текст | До | После |",
        "|---|---|---|---|",
    ]
    for key, text in TEXTS:
        cells = []
        for phase in ("before", "after"):
            entry = phases.get(phase, {}).get("texts", {}).get(key)
            cells.append(distribution(entry["priorities"]) if entry else "—")
        lines.append(f"| {key} | {short(text)} | {cells[0]} | {cells[1]} |")
    lines.append("")
    for phase, title in (("before", "До"), ("after", "После")):
        if phase not in phases:
            continue
        texts = phases[phase]["texts"].values()
        stable = sum(stable_share(t["priorities"]) == 1.0 for t in texts)
        mean = sum(stable_share(t["priorities"]) for t in texts) / len(TEXTS)
        cats = sum(len(set(t["categories"])) == 1 for t in texts)
        lines.append(
            f"{title}: стабильный приоритет у **{stable} из {len(TEXTS)}** текстов, средняя доля самого частого "
            f"приоритета {mean:.2f}; стабильная категория у {cats} из {len(TEXTS)}. Модель `{phases[phase]['model']}`."
        )
        unstable = [
            f"{key} ({', '.join(f'{value} ×{count}' for value, count in Counter(t['categories']).most_common())})"
            for key, t in phases[phase]["texts"].items()
            if len(set(t["categories"])) > 1
        ]
        if unstable:
            lines.append("")
            lines.append(f"Категория менялась: {'; '.join(unstable)}.")
        lines.append("")
    return "\n".join(lines)


def main() -> int:
    phase = sys.argv[1] if len(sys.argv) > 1 else ""
    if phase in ("before", "after"):
        setup_logging()
        try:
            client = LLMClient(load_settings())
        except HelpDeskError as error:
            print(f"Ошибка: {error}")
            return 1
        data = measure(client)
        (RESULTS / f"stability_{phase}.json").write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n"
        )
    (RESULTS / "stability.md").write_text(report(), encoding="utf-8", newline="\n")
    print(report())
    return 0


if __name__ == "__main__":
    sys.exit(main())
