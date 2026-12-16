from pathlib import Path

import pytest

from app.database.repositories.imports import find_overlong_fields
from app.pipeline.parser import parse_file
from app.rules.loader import load_rules


@pytest.fixture(scope="module")
def rules():
    return load_rules()

current_dir = Path(__file__).parent
test_full_path = current_dir.parent / "sample_data" / "test_full.xlsx"
test_full_cp1251_path = current_dir.parent / "sample_data" / "test_full_cp1251.csv"
case_sample_csv_path = current_dir.parent / "sample_data" / "case_sample.csv"
test_full_utf8_path = current_dir.parent / "sample_data" / "test_full_utf8.csv"
test_empty_values_path = current_dir.parent / "sample_data" / "test_empty_values.xlsx"

@pytest.mark.parametrize("path, source_id, batch_id, records, issues", [
    (test_full_utf8_path,   1, 1, 14, 16),
    (test_full_path,        2, 1, 14, 16),
    (test_full_cp1251_path, 3, 1, 14, 16),
    (case_sample_csv_path,  4, 1,  1,  4),
    (test_empty_values_path, 5, 1, 13, 21)
])
def test_parser_result(rules, path, source_id, batch_id, records, issues):
    result = parse_file(path, source_id, batch_id, rules)
    assert len(result.records) == records
    assert len(result.issues) == issues


def codes_by_row(result) -> dict[int, list]:
    by_row = {}
    for issue in result.issues:
        for ref in issue.refs:
            by_row.setdefault(ref.row_number, []).append(issue.code)
    return by_row

def test_case_sample_codes(rules):
    from app.domain.schemas import IssueCode

    result = parse_file(case_sample_csv_path, 1, 1, rules)
    by_row = codes_by_row(result)

    assert by_row[2] == [IssueCode.BAD_COLUMN_COUNT]
    assert by_row[4] == [IssueCode.BAD_COLUMN_COUNT]
    assert by_row[5] == [IssueCode.BAD_COLUMN_COUNT]

    assert by_row[3] == [IssueCode.INVALID_STATUS]

    assert len(result.records) == 1
    assert result.records[0].name == "ПК-05"


HEADER_LINE = (
    "Наименование;Тип;Производитель;Модель;Инвентарный номер;Серийный номер;"
    "Технические характеристики;Статус;Ответственный;Место установки;"
    "Дата ввода в эксплуатацию"
)


def _write_csv(path: Path, name: str) -> Path:
    row = (
        f"{name};Рабочая станция;HP;ProDesk 400;ИНВ-001;SN-12345;Intel Core i5;"
        "В эксплуатации;Иванов И.И.;Офис 101;15.03.2024"
    )
    path.write_text(HEADER_LINE + "\n" + row + "\n", encoding="utf-8")
    return path


def test_parser_rejects_file_without_recognized_headers(rules, tmp_path):
    path = tmp_path / "unknown.csv"
    path.write_text("колонка1;колонка2\n1;2\n", encoding="utf-8")

    with pytest.raises(ValueError, match="заголовк"):
        parse_file(path, 1, 1, rules)


def test_parser_accepts_name_of_100_chars(rules, tmp_path):
    result = parse_file(_write_csv(tmp_path / "ok.csv", "И" * 100), 1, 1, rules)
    assert len(result.records) == 1
    assert len(result.records[0].name) == 100


def test_parser_flags_name_of_101_chars_as_overlong(rules, tmp_path):
    result = parse_file(_write_csv(tmp_path / "long.csv", "И" * 101), 1, 1, rules)
    overlong = find_overlong_fields(result)
    assert overlong and overlong[0][1] == "name"
    assert overlong[0][2:] == (101, 100)


def test_parser_flags_name_of_170_chars_as_overlong(rules, tmp_path):
    result = parse_file(_write_csv(tmp_path / "long170.csv", "И" * 170), 1, 1, rules)
    overlong = find_overlong_fields(result)
    assert overlong and overlong[0][1] == "name"
    assert overlong[0][2:] == (170, 100)
