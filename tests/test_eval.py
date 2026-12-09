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
