from pathlib import Path

import pytest

from app.pipeline import parser
from app.pipeline.parser import parse_file
from app.domain.schemas import IssueCode
from app.rules.loader import load_rules


@pytest.fixture(scope="module")
def rules():
    return load_rules()


HEADER = "Наименование;Тип;Инвентарный номер;Статус"


def _write_csv(tmp_path: Path, rows: list[str]) -> Path:
    path = tmp_path / "chunked.csv"
    path.write_text(HEADER + "\n" + "\n".join(rows), encoding="utf-8")
    return path


def test_parse_file_processes_rows_in_chunks(rules, tmp_path, monkeypatch):
    monkeypatch.setattr(parser, "CHUNK_SIZE", 3)

    rows = [f"Сервер {i};Сервер;ИНВ-{i};в эксплуатации" for i in range(7)]
    result = parse_file(_write_csv(tmp_path, rows), 1, 1, rules)

    assert len(result.records) == 7
    assert [r.ref.row_number for r in result.records] == list(range(2, 9))
    assert IssueCode.BAD_COLUMN_COUNT not in {i.code for i in result.issues}


def test_parse_file_bad_row_in_middle(rules, tmp_path, monkeypatch):
    monkeypatch.setattr(parser, "CHUNK_SIZE", 2)

    rows = [
        "Сервер 1;Сервер;ИНВ-1;в эксплуатации",
        "Сервер 2;Сервер;ИНВ-2",
        "Сервер 3;Сервер;ИНВ-3;в эксплуатации",
        "Сервер 4;Сервер;ИНВ-4;в эксплуатации",
    ]
    result = parse_file(_write_csv(tmp_path, rows), 1, 1, rules)

    bad = [i for i in result.issues if i.code == IssueCode.BAD_COLUMN_COUNT]
    assert len(bad) == 1
    assert bad[0].refs[0].row_number == 3

    assert [r.ref.row_number for r in result.records] == [2, 4, 5]
