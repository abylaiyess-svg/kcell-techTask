"""Прогон пяти тестовых обращений через реальную LLM.

Запуск из корня проекта: python scripts/run_test_cases.py
Результаты: results/case_1.json … case_5.json и results/summary.md
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from helpdesk.analyzer import analyze_ticket  # noqa: E402
from helpdesk.config import load_settings  # noqa: E402
from helpdesk.errors import HelpDeskError  # noqa: E402
from helpdesk.llm import LLMClient  # noqa: E402
from helpdesk.test_cases import TEST_CASES  # noqa: E402

RESULTS_DIR = ROOT / "results"


def main() -> int:
    try:
        client = LLMClient(load_settings())
    except HelpDeskError as error:
        print(f"Ошибка: {error}")
        return 1

    RESULTS_DIR.mkdir(exist_ok=True)
    rows = [
        "| № | Текст | Ожидаемая категория | Полученная категория | Совпадение | Приоритет | Уточнения |",
        "|---|---|---|---|---|---|---|",
    ]
    matched = 0

    for case in TEST_CASES:
        try:
            card = analyze_ticket(case["text"], client=client)
        except HelpDeskError as error:
            print(f"Обращение {case['id']}: ошибка — {error}")
            return 1

        (RESULTS_DIR / f"case_{case['id']}.json").write_text(
            card.model_dump_json(indent=2), encoding="utf-8", newline="\n"
        )
        ok = card.category.value == case["expected"]
        matched += ok
        clarify = "да" if card.needs_clarification else "нет"
        rows.append(
            f"| {case['id']} | {case['text']} | {case['expected']} | {card.category.value} | "
            f"{'✅' if ok else '❌'} | {card.priority.value} | {clarify} |"
        )

    rows.append("")
    rows.append(f"Совпадение категорий: {matched} из {len(TEST_CASES)}. Модель: `{client.model}`.")
    summary = "\n".join(rows) + "\n"
    (RESULTS_DIR / "summary.md").write_text(summary, encoding="utf-8", newline="\n")
    print(summary)
    return 0


if __name__ == "__main__":
    sys.exit(main())
