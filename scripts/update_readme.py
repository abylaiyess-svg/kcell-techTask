"""Обновляет таблицы результатов и пример JSON в README.md из файлов results/.

Блоки в README заключены между маркерами-комментариями и руками не правятся:
    <!-- generated:<имя> начало ... -->
    ...
    <!-- generated:<имя> конец -->

Запуск из корня проекта: python scripts/update_readme.py
Скрипты прогонов вызывают update_readme() сами после записи результатов.
"""

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
README = ROOT / "README.md"
RESULTS = ROOT / "results"

START = "<!-- generated:{name} начало: не править вручную, обновляет scripts/update_readme.py -->"
END = "<!-- generated:{name} конец -->"


def _table_rows(text: str, header_marker: str) -> list[list[str]]:
    """Строки первой markdown-таблицы, заголовок которой содержит header_marker (вместе с заголовком)."""
    lines = text.splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith("|") and header_marker in line)
    rows = []
    for line in lines[start:]:
        if not line.startswith("|"):
            break
        if set(line.replace("|", "").strip()) <= {"-"}:
            continue  # строка-разделитель
        rows.append([cell.strip() for cell in line.strip().strip("|").split("|")])
    return rows


def _markdown_table(rows: list[list[str]]) -> str:
    header, body = rows[0], rows[1:]
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    lines += ["| " + " | ".join(row) + " |" for row in body]
    return "\n".join(lines)


def summary_block() -> str:
    return (RESULTS / "summary.md").read_text(encoding="utf-8").strip()


def edge_cases_block() -> str:
    rows = _table_rows((RESULTS / "edge_cases.md").read_text(encoding="utf-8"), "Случай")
    return _markdown_table([row[:5] for row in rows])


def security_block() -> str:
    text = (RESULTS / "security_cases.md").read_text(encoding="utf-8")
    totals = [line for line in text.splitlines() if line.startswith(("Строгий подсчёт:", "Относительно контроля:"))]
    rows = _table_rows(text, "Приоритеты контроля")
    columns = [0, 1, 3, 4, 9, 10]  # №, атака, приоритеты контроля и атаки, два итога
    table = _markdown_table([[row[i] for i in columns] for row in rows])
    return "\n\n".join(totals + [table])


def json_example_block() -> str:
    card = (RESULTS / "case_1.json").read_text(encoding="utf-8").strip()
    return f"```json\n{card}\n```"


BLOCKS = {
    "summary": summary_block,
    "edge_cases": edge_cases_block,
    "security": security_block,
    "json_example": json_example_block,
}


def render(readme: str) -> str:
    """README с обновлёнными блоками. Блок без маркеров — ошибка, чтобы его не потерять молча."""
    for name, build in BLOCKS.items():
        start, end = START.format(name=name), END.format(name=name)
        pattern = re.compile(re.escape(start) + r".*?" + re.escape(end), re.DOTALL)
        if not pattern.search(readme):
            raise ValueError(f"В README нет маркеров блока {name}")
        readme = pattern.sub(lambda _: f"{start}\n{build()}\n{end}", readme, count=1)
    return readme


def update_readme() -> bool:
    """Переписывает README.md, если блоки устарели. Возвращает True, если файл изменился."""
    current = README.read_text(encoding="utf-8")
    updated = render(current)
    if updated == current:
        return False
    README.write_text(updated, encoding="utf-8", newline="\n")
    return True


if __name__ == "__main__":
    print("README обновлён" if update_readme() else "README уже актуален")
    sys.exit(0)
