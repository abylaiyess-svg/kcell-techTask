"""Прогон пяти тестовых обращений через реальную LLM.

Запуск из корня проекта: python scripts/run_test_cases.py
Результаты: results/case_1.json … case_5.json и results/summary.md
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from helpdesk.analyzer import run_test_cases  # noqa: E402
from helpdesk.config import load_prices, load_settings, setup_logging  # noqa: E402
from helpdesk.errors import HelpDeskError  # noqa: E402
from helpdesk.llm import LLMClient  # noqa: E402
from update_readme import update_readme  # noqa: E402
from helpdesk.test_cases import TEST_CASES  # noqa: E402

RESULTS_DIR = ROOT / "results"


def main() -> int:
    setup_logging()
    try:
        client = LLMClient(load_settings())
    except HelpDeskError as error:
        print(f"Ошибка: {error}")
        return 1

    RESULTS_DIR.mkdir(exist_ok=True)
    results = run_test_cases(TEST_CASES, client)

    lines = [
        "| № | Текст | Ожидаемая категория | Полученная категория | Совпадение | Приоритет | Уверенность | Уточнения | Время, с |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for row in results:
        case, card = row["case"], row["card"]
        if card is None:
            lines.append(f"| {case['id']} | {case['text']} | {case['expected']} | ошибка: {row['error']} | ❌ | — | — | — | — |")
            continue
        (RESULTS_DIR / f"case_{case['id']}.json").write_text(
            card.model_dump_json(indent=2), encoding="utf-8", newline="\n"
        )
        lines.append(
            f"| {case['id']} | {case['text']} | {case['expected']} | {card.category.value} | "
            f"{'✅' if row['match'] else '❌'} | {card.priority.value} | {card.confidence:.2f} | "
            f"{'да' if card.needs_clarification else 'нет'} | {card.latency_ms / 1000:.1f} |"
        )

    matched = sum(row["match"] for row in results)
    cards = [row["card"] for row in results if row["card"]]
    lines.append("")
    lines.append(
        f"Совпадение категорий: {matched} из {len(results)}. "
        f"Модель: `{client.model}`, режим ответа: `{client.response_mode}`."
    )
    if cards:
        prompt = sum(card.prompt_tokens for card in cards) / len(cards)
        completion = sum(card.completion_tokens for card in cards) / len(cards)
        tokens_line = (
            f"Токенов на обращение в среднем: {prompt + completion:.0f} "
            f"(входные {prompt:.0f}, выходные {completion:.0f})."
        )
        prices = load_prices()
        if prices.known:
            cost = sum(prices.cost(card.prompt_tokens, card.completion_tokens, card.cached_tokens) for card in cards) / len(cards)
            tokens_line += f" Стоимость обращения в среднем: ${cost:.5f}."
        lines.append("")
        lines.append(tokens_line)
    summary = "\n".join(lines) + "\n"
    (RESULTS_DIR / "summary.md").write_text(summary, encoding="utf-8", newline="\n")
    print(summary)
    update_readme()  # таблицы результатов в README берутся из results/
    return 0 if all(row["card"] for row in results) else 1


if __name__ == "__main__":
    sys.exit(main())
