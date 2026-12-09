"""README совпадает с results/: таблицы и пример JSON генерируются scripts/update_readme.py."""

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("update_readme", ROOT / "scripts" / "update_readme.py")
update_readme = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(update_readme)


def _block(readme: str, name: str) -> str:
    start = readme.index(update_readme.START.format(name=name)) + len(update_readme.START.format(name=name))
    return readme[start: readme.index(update_readme.END.format(name=name))].strip()


def test_summary_table_matches_results():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert _block(readme, "summary") == (ROOT / "results" / "summary.md").read_text(encoding="utf-8").strip()


def test_all_generated_blocks_are_up_to_date():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert update_readme.render(readme) == readme, "запустите python scripts/update_readme.py"


def test_json_example_is_a_real_result():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    card = (ROOT / "results" / "case_1.json").read_text(encoding="utf-8").strip()
    assert card in _block(readme, "json_example")
