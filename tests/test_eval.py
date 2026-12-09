"""Метрики оценки на размеченном наборе (scripts/run_eval.py) и сам набор."""

import importlib.util
import json
from pathlib import Path

from helpdesk.schemas import Category, Priority

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("run_eval", ROOT / "scripts" / "run_eval.py")
run_eval = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(run_eval)

CASES = [
    {"id": 1, "category": "Network / VPN", "priorities": ["Medium"]},
    {"id": 2, "category": "Other / другое", "priorities": ["Low"]},
]


def test_summarize_counts_accuracy_range_and_stability():
    runs = {
        1: [("Network / VPN", "Medium"), ("Network / VPN", "High"), ("Network / VPN", "Medium")],
        2: [("Other / другое", "Low")] * 3,
    }
    m = run_eval.summarize(CASES, runs)
    assert m["category_accuracy"] == 1.0
    assert m["priority_in_range"] == 5 / 6
    assert m["stable_share"] == 0.5
    assert [case["id"] for case in m["errors"]] == [1]


def test_eval_set_covers_categories_priorities_languages():
    cases = json.loads((ROOT / "data" / "eval_set.json").read_text(encoding="utf-8"))["cases"]
    assert 30 <= len(cases) <= 40
    assert {c["category"] for c in cases} == {c.value for c in Category}
    assert {p for c in cases for p in c["priorities"]} == {p.value for p in Priority}
    assert {c["language"] for c in cases} == {"ru", "en", "kk"}
    order = ["Low", "Medium", "High", "Critical"]
    for case in cases:
        levels = sorted(order.index(p) for p in case["priorities"])
        assert len(levels) in (1, 2) and levels[-1] - levels[0] <= 1


def test_percentile_nearest_rank():
    assert run_eval.percentile([1, 2, 3, 4, 5, 6, 7, 8, 9, 10], 0.95) == 10
    assert run_eval.percentile(list(range(1, 101)), 0.95) == 95
    assert run_eval.percentile([7], 0.95) == 7


def test_usage_stats_cost_counts_cache_and_skips_failures():
    from helpdesk.config import Prices

    answers = [
        {"latency_ms": 1000, "attempts": 1, "prompt_tokens": 10_000, "completion_tokens": 200, "cached_tokens": 8_000},
        {"latency_ms": 3000, "attempts": 2, "prompt_tokens": 20_000, "completion_tokens": 400, "cached_tokens": 0},
        {"category": "ошибка", "priority": "ошибка", "error": "LLMConnectionError"},
    ]
    stats = run_eval.usage_stats(answers, Prices(0.40, 1.60, 0.10))
    assert stats["answers"] == 2 and stats["failed"] == 1
    assert stats["latency_mean"] == 2.0 and stats["latency_p95"] == 3.0
    assert stats["cached_share"] == 8_000 / 30_000
    first = (2_000 * 0.40 + 8_000 * 0.10 + 200 * 1.60) / 1e6
    second = (20_000 * 0.40 + 400 * 1.60) / 1e6
    assert abs(stats["cost"] - (first + second) / 2) < 1e-12
    assert stats["retries"] == 0.5


def test_prices_cost_without_cached_price_uses_input_price():
    from helpdesk.config import Prices

    assert Prices(0.4, 1.6).cost(1000, 0, cached_tokens=600) == Prices(0.4, 1.6).cost(1000, 0)
    assert Prices(0.4, 1.6, 0.1).cost(1000, 0, cached_tokens=600) < Prices(0.4, 1.6).cost(1000, 0)


def test_by_language_counts_category_and_language_flags():
    cases = [
        {"id": 1, "category": "Network / VPN", "priorities": ["Medium"], "language": "kk"},
        {"id": 2, "category": "Other / другое", "priorities": ["Low"], "language": "ru"},
    ]
    records = [
        {"id": 1, "answers": [
            {"category": "Network / VPN", "priority": "Medium", "quality_flags": []},
            {"category": "Workstation / рабочее место", "priority": "Medium", "quality_flags": ["language_mismatch"]},
        ]},
        {"id": 2, "answers": [{"category": "ошибка", "priority": "ошибка", "error": "LLMConnectionError"}]},
    ]
    rows = run_eval.by_language(cases, records)
    assert rows["kk"] == {"cases": 1, "answers": 2, "category_ok": 1, "language_ok": 1}
    assert rows["ru"] == {"cases": 1, "answers": 1, "category_ok": 0, "language_ok": 0}
