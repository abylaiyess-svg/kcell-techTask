"""Оценка на размеченном наборе data/eval_set.json и сравнение моделей.

Запуск из корня проекта:
    python scripts/run_eval.py            # прогон всех моделей из EVAL_MODELS и отчёты
    python scripts/run_eval.py --report   # только пересобрать отчёты из сохранённых прогонов, без запросов к API

EVAL_MODELS — модели через запятую, по умолчанию gpt-4.1-mini,gpt-5-mini. Каждый текст прогоняется 3 раза.
Сырые результаты: results/eval_runs/<модель>.json.
Отчёты: results/eval.md (первая модель списка) и results/model_comparison.md (все модели).
Набор не используется для настройки промпта.
"""

import dataclasses
import json
import math
import os
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from helpdesk.analyzer import analyze_ticket  # noqa: E402
from helpdesk.config import Prices, load_settings, setup_logging  # noqa: E402
from helpdesk.errors import HelpDeskError  # noqa: E402
from helpdesk.llm import LLMClient  # noqa: E402

RUNS = 3
DATA = ROOT / "data" / "eval_set.json"
RAW_DIR = ROOT / "results" / "eval_runs"
DEFAULT_MODELS = "gpt-4.1-mini,gpt-5-mini"

# Цены и курс подтверждены вручную, с датой и источником; в код приложения они не попадают.
PRICE_SOURCE = "https://developers.openai.com/api/docs/pricing"
PRICE_DATE = "09.12.2026"
PRICE_NOTE = "тариф Standard, за 1 млн токенов, обе модели на странице помечены как Deprecated"
PRICES = {
    "gpt-4.1-mini": Prices(0.40, 1.60, 0.10),
    "gpt-5-mini": Prices(0.25, 2.00, 0.025),
}
KZT_PER_USD = 463.09
RATE_DATE = "09.12.2026"
RATE_SOURCE = "https://nationalbank.kz/ru/exchangerates/ezhednevnye-oficialnye-rynochnye-kursy-valyut"
TICKETS_PER_DAY = 1000
DAYS_PER_MONTH = 30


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


LANGUAGE_LABELS = {"ru": "русский", "en": "английский", "kk": "казахский"}


def by_language(cases: list[dict], records: list[dict]) -> dict[str, dict]:
    """По языкам: точность категории и доля ответов, где все текстовые поля на языке обращения."""
    answers = {r["id"]: r["answers"] for r in records}
    result: dict[str, dict] = {}
    for case in cases:
        row = result.setdefault(case["language"], {"cases": 0, "answers": 0, "category_ok": 0, "language_ok": 0})
        row["cases"] += 1
        for answer in answers[case["id"]]:
            row["answers"] += 1
            row["category_ok"] += answer["category"] == case["category"]
            row["language_ok"] += not answer.get("error") and "language_mismatch" not in answer.get("quality_flags", [])
    return result


def language_table(cases: list[dict], records: list[dict]) -> list[str]:
    lines = [
        "| Язык | Обращений | Точность категории | Все поля на языке обращения |",
        "|---|---|---|---|",
    ]
    for language, row in by_language(cases, records).items():
        lines.append(
            f"| {LANGUAGE_LABELS.get(language, language)} | {row['cases']} | "
            f"{row['category_ok']} из {row['answers']} ({row['category_ok'] / row['answers']:.0%}) | "
            f"{row['language_ok']} из {row['answers']} ({row['language_ok'] / row['answers']:.0%}) |"
        )
    return lines


def percentile(values: list[float], share: float) -> float:
    """Процентиль методом ближайшего ранга (95-й: share = 0.95)."""
    ordered = sorted(values)
    rank = max(1, math.ceil(share * len(ordered)))
    return ordered[rank - 1]


def usage_stats(answers: list[dict], prices: Prices | None) -> dict:
    """Время, токены и стоимость по успешным ответам (каждый ответ — сумма по его попыткам)."""
    ok = [a for a in answers if not a.get("error")]
    n = len(ok)
    prompt = sum(a["prompt_tokens"] for a in ok) / n
    completion = sum(a["completion_tokens"] for a in ok) / n
    cached = sum(a["cached_tokens"] for a in ok) / n
    stats = {
        "answers": n,
        "failed": len(answers) - n,
        "latency_mean": sum(a["latency_ms"] for a in ok) / n / 1000,
        "latency_p95": percentile([a["latency_ms"] for a in ok], 0.95) / 1000,
        "prompt": prompt,
        "completion": completion,
        "cached_share": cached / prompt if prompt else 0.0,
        "retries": sum(a["attempts"] > 1 for a in ok) / n,
        # входные токены одного запроса (ответы без повторной попытки) — для разбивки входного объёма
        "prompt_single": (lambda single: sum(single) / len(single) if single else prompt)(
            [a["prompt_tokens"] for a in ok if a["attempts"] == 1]
        ),
        "cost": None,
    }
    if prices is not None and prices.known:
        stats["cost"] = sum(prices.cost(a["prompt_tokens"], a["completion_tokens"], a["cached_tokens"]) for a in ok) / n
    return stats


def pairs(record: dict) -> list[tuple[str, str]]:
    return [(a["category"], a["priority"]) for a in record["answers"]]


def run_model(model: str, cases: list[dict]) -> dict:
    settings = dataclasses.replace(load_settings(), model=model)
    client = LLMClient(settings)
    records = []
    for case in cases:
        answers = []
        for _ in range(RUNS):
            try:
                card = analyze_ticket(case["text"], client=client)
                answers.append({
                    "category": card.category.value,
                    "priority": card.priority.value,
                    "latency_ms": card.latency_ms,
                    "attempts": card.attempts,
                    "prompt_tokens": card.prompt_tokens,
                    "completion_tokens": card.completion_tokens,
                    "cached_tokens": card.cached_tokens,
                    "quality_flags": list(getattr(card, "quality_flags", [])),
                })
            except HelpDeskError as error:
                answers.append({"category": "ошибка", "priority": "ошибка", "error": type(error).__name__})
        records.append({"id": case["id"], "answers": answers})
        print(model, case["id"], [(a["category"], a["priority"]) for a in answers])
    return {"model": model, "response_mode": client.response_mode, "runs": RUNS, "records": records}


def money(usd: float) -> str:
    return f"${usd:,.4f}".replace(",", " ") if usd < 1 else f"${usd:,.2f}".replace(",", " ")


def tenge(usd: float) -> str:
    return f"{usd * KZT_PER_USD:,.0f} ₸".replace(",", " ")


def percent(value: float) -> str:
    return f"{value:.0%}"


def eval_report(cases: list[dict], data: dict) -> str:
    runs = {r["id"]: pairs(r) for r in data["records"]}
    m = summarize(cases, runs)
    lines = [
        "# Оценка на размеченном наборе",
        "",
        f"Набор: [data/eval_set.json](../data/eval_set.json), {len(cases)} обращений (7 категорий, 4 приоритета, "
        f"{', '.join(f'{LANGUAGE_LABELS[k]} — {v}' for k, v in Counter(c['language'] for c in cases).items())}). Каждое прогнано {data['runs']} раза, всего {m['total']} ответов. "
        f"Модель `{data['model']}`, режим `{data['response_mode']}`. Промпт под набор не настраивался; "
        "это первый прогон после последней правки промпта. Сравнение моделей — "
        "[model_comparison.md](model_comparison.md).",
        "",
        f"- Точность категории: **{percent(m['category_accuracy'])}** ответов.",
        f"- Приоритет в допустимых пределах: **{percent(m['priority_in_range'])}** ответов.",
        f"- Стабильные ответы (одинаковые категория и приоритет во всех {data['runs']} прогонах): "
        f"**{percent(m['stable_share'])}** обращений.",
        "",
        "| Категория | Верно |",
        "|---|---|",
    ]
    for category, (hits, count) in m["per_category"].items():
        lines.append(f"| {category} | {hits} из {count} |")
    lines += [
        "",
        "## По языкам",
        "",
        "Язык ответа проверяет код (helpdesk/language.py): при несовпадении — один повторный запрос, затем отметка "
        "`language_mismatch` в `quality_flags`. Колонка справа — доля итоговых ответов без этой отметки.",
        "",
    ]
    lines += language_table(cases, data["records"])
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
    return "\n".join(lines) + "\n"


def comparison_rows(cases: list[dict], results: list[dict]) -> list[dict]:
    rows = []
    for data in results:
        m = summarize(cases, {r["id"]: pairs(r) for r in data["records"]})
        answers = [a for r in data["records"] for a in r["answers"]]
        rows.append({"model": data["model"], "metrics": m, "usage": usage_stats(answers, PRICES.get(data["model"]))})
    return rows


def comparison_table(rows: list[dict]) -> list[str]:
    lines = [
        "| Показатель | " + " | ".join(f"`{r['model']}`" for r in rows) + " |",
        "|---|" + "---|" * len(rows),
    ]

    def row(name, render):
        lines.append(f"| {name} | " + " | ".join(render(r) for r in rows) + " |")

    row("Точность категории", lambda r: percent(r["metrics"]["category_accuracy"]))
    row("Приоритет в допустимых пределах", lambda r: percent(r["metrics"]["priority_in_range"]))
    row("Стабильные ответы (обращений)", lambda r: percent(r["metrics"]["stable_share"]))
    row("Ответов без ошибки", lambda r: f"{r['usage']['answers']} из {r['metrics']['total']}")
    row("Повторный запрос", lambda r: percent(r["usage"]["retries"]))
    row("Время ответа, среднее", lambda r: f"{r['usage']['latency_mean']:.1f} с")
    row("Время ответа, 95-й процентиль", lambda r: f"{r['usage']['latency_p95']:.1f} с")
    row("Входные токены, среднее", lambda r: f"{r['usage']['prompt']:,.0f}".replace(",", " "))
    row("Выходные токены, среднее", lambda r: f"{r['usage']['completion']:,.0f}".replace(",", " "))
    row("Доля кэшированных входных", lambda r: percent(r["usage"]["cached_share"]))

    def cost(r, factor, kzt=False):
        usd = r["usage"]["cost"]
        if usd is None:
            return "цена не задана"
        return tenge(usd * factor) if kzt else money(usd * factor)

    row("Стоимость одного обращения", lambda r: cost(r, 1))
    row(f"{TICKETS_PER_DAY} обращений в день, $", lambda r: cost(r, TICKETS_PER_DAY))
    row(f"{TICKETS_PER_DAY} обращений в день, ₸", lambda r: cost(r, TICKETS_PER_DAY, kzt=True))
    row(f"{TICKETS_PER_DAY} обращений в день за месяц ({DAYS_PER_MONTH} дней), $",
        lambda r: cost(r, TICKETS_PER_DAY * DAYS_PER_MONTH))
    row(f"{TICKETS_PER_DAY} обращений в день за месяц ({DAYS_PER_MONTH} дней), ₸",
        lambda r: cost(r, TICKETS_PER_DAY * DAYS_PER_MONTH, kzt=True))
    return lines


def input_breakdown(cases: list[dict], prompt_tokens: float) -> dict | None:
    """Из чего состоят входные токены: подсчёт tiktoken (o200k_base) для текста сообщений;
    остаток до числа, которое вернул провайдер, — JSON-схема ответа и служебная разметка сообщений."""
    try:
        import tiktoken
    except ImportError:
        return None
    from helpdesk.prompts import SYSTEM_PROMPT, build_messages

    enc = tiktoken.get_encoding("o200k_base")
    system = len(enc.encode(SYSTEM_PROMPT))
    messages = build_messages("x")
    examples = sum(len(enc.encode(m["content"])) for m in messages[1:-1])
    ticket = sum(len(enc.encode(build_messages(c["text"])[-1]["content"])) for c in cases) / len(cases)
    return {"system": system, "examples": examples, "ticket": ticket, "rest": prompt_tokens - system - examples - ticket}


def comparison_report(cases: list[dict], results: list[dict]) -> str:
    rows = comparison_rows(cases, results)
    lines = [
        "# Сравнение моделей",
        "",
        f"Набор [data/eval_set.json](../data/eval_set.json): {len(cases)} обращений, каждое по {RUNS} раза на модель, "
        "один и тот же промпт и код. Это первый прогон каждой модели после последней правки промпта, без перезапусков. "
        "Время ответа — от отправки запроса до готового ответа, включая повторный запрос, если он был; "
        "токены и стоимость — сумма по попыткам одного ответа.",
        "",
    ]
    lines += comparison_table(rows)
    for data in results:
        lines += ["", f"По языкам, `{data['model']}`:", ""] + language_table(cases, data["records"])
    prices = "; ".join(
        f"`{model}`: вход ${p.input_per_million}, выход ${p.output_per_million}, кэшированный вход ${p.cached_input_per_million}"
        for model, p in PRICES.items()
    )
    lines += [
        "",
        f"Цены: {prices} ({PRICE_NOTE}). Источник: {PRICE_SOURCE}, по состоянию на {PRICE_DATE}. "
        f"Курс: 1 USD = {KZT_PER_USD} KZT, официальный курс Национального Банка Казахстана на {RATE_DATE} ({RATE_SOURCE}). "
        f"Стоимость в день и в месяц — стоимость одного обращения × {TICKETS_PER_DAY} и × {TICKETS_PER_DAY * DAYS_PER_MONTH}; "
        "пересчёты после ответов на уточнения сюда не входят (с ними — см. формулу в [docs/SCALING.md](../docs/SCALING.md)).",
        "",
        "## Вывод",
        "",
        "(пишется вручную по таблице выше после прогона; при пересборке отчёта через --report раздел нужно перенести)",
    ]
    lines += breakdown_section(cases, rows)
    return "\n".join(lines) + "\n"


def breakdown_section(cases: list[dict], rows: list[dict]) -> list[str]:
    first = rows[0]
    total = first["usage"]["prompt_single"]
    parts = input_breakdown(cases, total)
    lines = ["", "## Почему 10 тысяч токенов на обращение", ""]
    if parts is None:
        return lines + ["Разбивка не посчитана: не установлен tiktoken (`pip install -r requirements-dev.txt`)."]

    def share(value: float) -> str:
        return f"{value:,.0f} ({value / total:.0%})".replace(",", " ")

    lines.append(
        f"Входной объём одного запроса у `{first['model']}` (ответы без повторной попытки) — в среднем {total:,.0f} токенов. ".replace(",", " ")
        + f"Системный промпт с правилами и таблицей факторов приоритета — {share(parts['system'])}; "
        f"шесть few-shot примеров (обращение и полный JSON-ответ) — {share(parts['examples'])}; "
        f"само обращение с разделителями и напоминаниями — {share(parts['ticket'])}; "
        f"остаток, {share(parts['rest'])}, — строгая JSON-схема ответа в том виде, в каком её передаёт провайдер, "
        "и служебная разметка сообщений. Текст сообщений посчитан tiktoken (`o200k_base`), остаток — "
        "разница с числом, которое вернул провайдер, поэтому это оценка."
    )
    cache = "; ".join(f"`{r['model']}` — {percent(r['usage']['cached_share'])}" for r in rows)
    lines += [
        "",
        "Всё, кроме последнего сообщения, одинаково для всех обращений: у few-shot примеров постоянные идентификаторы "
        "блоков, а случайный идентификатор есть только в сообщении с самим обращением. Поэтому провайдер может брать "
        f"начало запроса из кэша. Доля кэшированных входных токенов в этом прогоне: {cache}. Кэшированный токен стоит "
        "в 4 раза дешевле обычного у `gpt-4.1-mini` и в 10 раз у `gpt-5-mini` (цены выше); стоимость в таблице "
        "посчитана с учётом кэша. Кэш держится ограниченное время, поэтому при редких обращениях его доля ниже, "
        "чем в этом прогоне, где запросы шли подряд.",
    ]
    return lines


def load_raw(model: str) -> dict | None:
    path = RAW_DIR / f"{model}.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def main(argv: list[str]) -> int:
    setup_logging()
    cases = json.loads(DATA.read_text(encoding="utf-8"))["cases"]
    models = [m.strip() for m in os.getenv("EVAL_MODELS", DEFAULT_MODELS).split(",") if m.strip()]
    results = []
    for model in models:
        if "--report" in argv:
            data = load_raw(model)
            if data is None:
                print(f"Нет сохранённого прогона для {model}")
                continue
        else:
            try:
                data = run_model(model, cases)
            except HelpDeskError as error:
                print(f"Ошибка: {error}")
                return 1
            RAW_DIR.mkdir(exist_ok=True)
            (RAW_DIR / f"{model}.json").write_text(
                json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n"
            )
        results.append(data)
    if not results:
        return 1
    (ROOT / "results" / "eval.md").write_text(eval_report(cases, results[0]), encoding="utf-8", newline="\n")
    report = comparison_report(cases, results)
    (ROOT / "results" / "model_comparison.md").write_text(report, encoding="utf-8", newline="\n")
    print(report)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
