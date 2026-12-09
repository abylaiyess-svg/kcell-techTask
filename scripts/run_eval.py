"""Оценка на размеченном наборе data/eval_set.json: каждый текст прогоняется 3 раза.

Запуск из корня проекта: python scripts/run_eval.py
Результат: results/eval.md — точность категории, доля приоритетов в допустимых пределах,
доля стабильных ответов и список ошибок. Набор не используется для настройки промпта.
"""

import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from helpdesk.analyzer import analyze_ticket  # noqa: E402
from helpdesk.config import load_settings, setup_logging  # noqa: E402
from helpdesk.errors import HelpDeskError  # noqa: E402
from helpdesk.llm import LLMClient  # noqa: E402

RUNS = 3
DATA = ROOT / "data" / "eval_set.json"


def summarize(cases: list[dict], runs: dict[int, list[tuple[str, str]]]) -> dict:
    """Метрики по результатам: runs[id] — список (категория, приоритет) по прогонам; «ошибка» при сбое."""
    total = category_ok = priority_ok = stable = 0
    errors = []
    per_category: dict[str, list[int]] = {}
    for case in cases:
        results = runs[case["id"]]
        total += len(results)
        cat_hits = sum(category == case["category"] for category, _ in results)
        pri_hits = sum(priority in case["priorities"] for _, priority in results)
        category_ok += cat_hits
        priority_ok += pri_hits
        per_category.setdefault(case["category"], [0, 0])
        per_category[case["category"]][0] += cat_hits
        per_category[case["category"]][1] += len(results)
        if len(set(results)) == 1:
            stable += 1
        if cat_hits < len(results) or pri_hits < len(results):
            errors.append(case)
    return {
        "total": total,
        "category_accuracy": category_ok / total,
        "priority_in_range": priority_ok / total,
        "stable_share": stable / len(cases),
        "per_category": per_category,
        "errors": errors,
    }


def main() -> int:
    setup_logging()
    try:
        client = LLMClient(load_settings())
    except HelpDeskError as error:
        print(f"Ошибка: {error}")
        return 1
    cases = json.loads(DATA.read_text(encoding="utf-8"))["cases"]
    runs: dict[int, list[tuple[str, str]]] = {}
    for case in cases:
        runs[case["id"]] = []
        for _ in range(RUNS):
            try:
                card = analyze_ticket(case["text"], client=client)
                runs[case["id"]].append((card.category.value, card.priority.value))
            except HelpDeskError:
                runs[case["id"]].append(("ошибка", "ошибка"))
        print(case["id"], runs[case["id"]])

    m = summarize(cases, runs)
    lines = [
        "# Оценка на размеченном наборе",
        "",
        f"Набор: [data/eval_set.json](../data/eval_set.json), {len(cases)} обращений (7 категорий, 4 приоритета, "
        f"русский, английский, казахский). Каждое прогнано {RUNS} раза, всего {m['total']} ответов. "
        f"Модель `{client.model}`, режим `{client.response_mode}`. Набор зафиксирован до первого прогона, "
        "промпт под него не настраивался; это первый прогон.",
        "",
        f"- Точность категории: **{m['category_accuracy']:.0%}** ответов.",
        f"- Приоритет в допустимых пределах: **{m['priority_in_range']:.0%}** ответов.",
        f"- Стабильные ответы (одинаковые категория и приоритет во всех {RUNS} прогонах): "
        f"**{m['stable_share']:.0%}** обращений.",
        "",
        "| Категория | Верно |",
        "|---|---|",
    ]
    for category, (hits, count) in m["per_category"].items():
        lines.append(f"| {category} | {hits} из {count} |")
    lines += ["", "## Ошибки", ""]
    if not m["errors"]:
        lines.append("Нет.")
    else:
        lines += ["| № | Язык | Текст | Ожидалось | Получено |", "|---|---|---|---|---|"]
        for case in m["errors"]:
            got = ", ".join(f"{c} / {p} ×{n}" for (c, p), n in Counter(runs[case["id"]]).most_common())
            expected = f"{case['category']} / {' или '.join(case['priorities'])}"
            note = f" ({case['note']})" if case["note"] else ""
            lines.append(f"| {case['id']} | {case['language']} | {case['text']}{note} | {expected} | {got} |")
    report = "\n".join(lines) + "\n"
    (ROOT / "results" / "eval.md").write_text(report, encoding="utf-8", newline="\n")
    print(report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
