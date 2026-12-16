from enum import StrEnum
from pathlib import Path

from app.domain.schemas import RowRef, Issue, IssueCode, Severity, NormalizedRecord, ParseResult
from app.pipeline.normalizer import normalize_row
from app.pipeline.readers import read_rows
from app.pipeline.validators import find_duplicates, find_conflicts, resolve_parents
from app.rules.loader import Rules, normalize_key


class RowStatus(StrEnum):
    ACCEPTED = "accepted"
    REJECTED = "rejected"

CHUNK_SIZE = 5000


def _chunked(rows, size: int):
    chunk = []
    for row in rows:
        chunk.append(row)
        if len(chunk) >= size:
            yield chunk
            chunk = []
    if chunk:
        yield chunk


def parse_file(path: Path, source_id: int, batch_id: int, rules: Rules):
    issues: list[Issue] = []
    records: list[NormalizedRecord] = []
    row_status: dict[int, RowStatus] = {}
    rejected_cells: set[str] = set()

    rows_iter = iter(read_rows(path))
    first = next(rows_iter, None)
    if first is None:
        rows_iter.close()
        raise ValueError("Файл пуст")

    _, header = first

    header_len = len(header)
    while header_len and not header[header_len - 1]:
        header_len -= 1

    field_map: dict[int, str] = {}
    for index, column in enumerate(header[:header_len]):
        field = rules.column_field(column)
        if field:
            if field in field_map.values():
                rows_iter.close()
                raise ValueError(
                    f"Колонка «{column}» распознана в шапке несколько раз")
            field_map[index] = field

    if not field_map:
        # закрываем генератор явно: он держит файл открытым,
        # а эндпоинт после этой ошибки удаляет файл с диска
        rows_iter.close()
        raise ValueError(
            "Ни один из заголовков не распознан: проверьте названия колонок "
            "(ожидаются, например: Наименование, Тип, Инвентарный номер)")

    for chunk in _chunked(rows_iter, CHUNK_SIZE):
        for row_number, cells in chunk:
            if len(cells) > header_len and not any(cells[header_len:]):
                cells = cells[:header_len]

            row_ref = RowRef(source_id=source_id,
                             batch_id=batch_id,
                             row_number=row_number)

            if len(cells) != header_len:
                issues.append(Issue(code=IssueCode.BAD_COLUMN_COUNT,
                             severity=Severity.HIGH,
                             message=f"Строка {row_number}: {len(cells)} значений, в шапке {header_len}",
                             refs=[row_ref]))
                row_status[row_number] = RowStatus.REJECTED
                rejected_cells.update(normalize_key(c) for c in cells if c)
                continue

            row_status[row_number] = RowStatus.ACCEPTED
            data = {}
            for index, value in enumerate(cells):
                field = field_map.get(index)
                if field:
                    data[field] = value

            raw = dict(zip(header[:header_len], cells, strict=False))

            record, row_issues = normalize_row(data, row_ref, rules, raw)
            records.append(record)
            issues.extend(row_issues)

    dup_excluded, dup_issues = find_duplicates(records)
    remaining = [r for r in records if r.ref.row_number not in dup_excluded]
    conflict_excluded, conflict_issues = find_conflicts(remaining)

    excluded = dup_excluded | conflict_excluded
    for row in excluded:
        row_status[row] = RowStatus.REJECTED
    issues.extend(conflict_issues)
    issues.extend(dup_issues)

    _parent_excluded, parent_issues = resolve_parents(records, excluded, rejected_cells, row_status, RowStatus)
    issues.extend(parent_issues)


    accepted = [r for r in records if row_status[r.ref.row_number] == RowStatus.ACCEPTED]
    return ParseResult(records=accepted, issues=issues)


