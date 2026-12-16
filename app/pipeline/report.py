from collections import Counter
from datetime import date
from pathlib import Path
from typing import BinaryIO

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.properties import PageSetupProperties
from pydantic import BaseModel, Field

from app.domain.schemas import (
    AssetGroup,
    Issue,
    IssueCategory,
    IssueCode,
    MatchStatus,
    NormalizedRecord,
)
from app.pipeline.matcher import UNKNOWN_ASSET_PREFIX
from app.pipeline.runner import PipelineResult


class ReportMeta(BaseModel):
    organization: str = ""
    responsible: str = ""
    generated_at: date = Field(default_factory=date.today)
    period_start: date | None = None
    period_end: date | None = None
    commission: list[str] = Field(default_factory=list)


class ReportSummary(BaseModel):
    assets_total: int
    assets_with_issues: int
    ambiguous_assets: int
    issues_total: int
    excluded_rows: int
    duplicates: int
    missing_or_status: int
    mismatches: int
    by_code: dict[str, int]


class AssetRow(BaseModel):
    asset_key: str
    name: str | None = None
    manufacturer: str | None = None
    model: str | None = None
    inventory_number: str | None = None
    serial_number: str | None = None
    asset_type: str | None = None
    location: str | None = None
    status: str | None = None
    responsible_person: str | None = None
    sources: list[int] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class Report(BaseModel):
    meta: ReportMeta
    summary: ReportSummary
    assets: list[AssetRow]
    issues: list[Issue]
    recommendations: list[str] = Field(default_factory=list)


def _first_value(records: list[NormalizedRecord], field_name: str):
    for record in records:
        value = getattr(record, field_name)
        if value:
            return value
    return None


def _issue_note(issue: Issue) -> str:
    if issue.code == IssueCode.FIELD_MISMATCH:
        return f"расхождение: {issue.field}" if issue.field else "расхождение"
    if issue.code == IssueCode.MISSING_FIELD:
        return f"не заполнено: {issue.field}"
    if issue.code == IssueCode.BAD_FORMAT:
        return f"неверный формат: {issue.field}"
    if issue.code == IssueCode.INVALID_ASSET_TYPE:
        return "тип не найден в справочнике"
    return issue.message


def _ref_key(ref) -> tuple[int, int, int]:
    return ref.source_id, ref.batch_id, ref.row_number


def _unique_refs(issues: list[Issue]) -> set[tuple[int, int, int]]:
    return {_ref_key(ref) for issue in issues for ref in issue.refs}


def _build_assets(groups: list[AssetGroup]) -> tuple[list[AssetRow], dict]:
    assets: list[AssetRow] = []
    ref_to_asset: dict[tuple[int, int, int], int] = {}
    key_to_asset: dict[str, int] = {}

    for index, group in enumerate(groups):
        key_to_asset.setdefault(group.asset_key, index)
        for record in group.records:
            ref_to_asset[_ref_key(record.ref)] = index

        assets.append(
            AssetRow(
                asset_key=group.asset_key,
                name=_first_value(group.records, "name"),
                manufacturer=_first_value(group.records, "manufacturer"),
                model=_first_value(group.records, "model"),
                inventory_number=_first_value(group.records, "inventory_number"),
                serial_number=_first_value(group.records, "serial_number"),
                asset_type=_first_value(group.records, "asset_type"),
                location=_first_value(group.records, "location"),
                status=_first_value(group.records, "status"),
                responsible_person=_first_value(group.records, "responsible_person"),
                sources=sorted({r.ref.source_id for r in group.records}),
            )
        )

    return assets, (ref_to_asset, key_to_asset)


def _fill_notes(
    assets: list[AssetRow],
    issues: list[Issue],
    ref_to_asset: dict[tuple[int, int, int], int],
    key_to_asset: dict[str, int],
) -> None:
    for issue in issues:
        note = _issue_note(issue)
        target_indexes: set[int] = set()

        if issue.asset_key is not None and issue.asset_key in key_to_asset:
            target_indexes.add(key_to_asset[issue.asset_key])

        for ref in issue.refs:
            index = ref_to_asset.get(_ref_key(ref))
            if index is not None:
                target_indexes.add(index)

        for index in target_indexes:
            if note not in assets[index].notes:
                assets[index].notes.append(note)


def _add_match_notes(assets: list[AssetRow], groups: list[AssetGroup]) -> None:
    for asset, group in zip(assets, groups, strict=False):
        if group.match_status == MatchStatus.AMBIGUOUS:
            note = "неоднозначное сопоставление"
        elif group.match_status == MatchStatus.ONLY_IN_SOURCE:
            note = "есть только в одном источнике"
        else:
            continue

        if note not in asset.notes:
            asset.notes.append(note)


def _build_summary(result: PipelineResult, assets: list[AssetRow]) -> ReportSummary:
    by_category = Counter(issue.category for issue in result.issues)
    by_code = Counter(issue.code.value for issue in result.issues)

    excluded = [
        issue for issue in result.issues
        if issue.category == IssueCategory.EXCLUDED
    ]
    duplicates = [
        issue for issue in result.issues
        if issue.category == IssueCategory.DUPLICATE
    ]

    return ReportSummary(
        assets_total=len(assets),
        assets_with_issues=sum(1 for asset in assets if asset.notes),
        ambiguous_assets=sum(
            1 for group in result.groups
            if group.match_status == MatchStatus.AMBIGUOUS
        ),
        issues_total=len(result.issues),
        excluded_rows=len(_unique_refs(excluded)),
        duplicates=len(duplicates),
        missing_or_status=by_category[IssueCategory.MISSING_OR_STATUS],
        mismatches=by_category[IssueCategory.MISMATCH],
        by_code=dict(sorted(by_code.items())),
    )


def _build_recommendations(summary: ReportSummary, assets: list[AssetRow]) -> list[str]:
    items: list[str] = []

    missing_ids = sum(
        1 for asset in assets if asset.asset_key.startswith(UNKNOWN_ASSET_PREFIX)
    )
    if missing_ids:
        items.append(
            f"Активы без идентификатора: {missing_ids} — идентификатор не найден "
            "(нет инвентарного номера и серийного номера), требуется уточнить вручную."
        )
    if summary.mismatches:
        items.append(
            f"Расхождения между источниками: {summary.mismatches} — проверить вручную."
        )
    if summary.excluded_rows:
        items.append(
            f"Исключённые строки: {summary.excluded_rows} — разобрать причины."
        )
    if summary.duplicates:
        items.append(f"Дубли: {summary.duplicates} — устранить.")
    if summary.missing_or_status:
        items.append(
            f"Пропуски и некорректные статусы: {summary.missing_or_status} — заполнить или исправить."
        )
    if summary.ambiguous_assets:
        items.append(
            f"Неоднозначное сопоставление: {summary.ambiguous_assets} — подтвердить вручную."
        )

    if not items:
        items.append("Существенных проблем не найдено.")

    return items


def build_report(result: PipelineResult, meta: ReportMeta) -> Report:
    assets, maps = _build_assets(result.groups)
    _fill_notes(assets, result.issues, *maps)
    _add_match_notes(assets, result.groups)

    summary = _build_summary(result, assets)

    return Report(
        meta=meta,
        summary=summary,
        assets=assets,
        issues=list(result.issues),
        recommendations=_build_recommendations(summary, assets),
    )


def report_to_json(report: Report) -> str:
    return report.model_dump_json(indent=2)


def write_report_json(path: Path, report: Report) -> None:
    path.write_text(report_to_json(report), encoding="utf-8")


def _format_date(value: date | None) -> str:
    return value.strftime("%d.%m.%Y") if value else "—"


MAX_CELL_LENGTH = 32767
FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r", "\n", "\x00")


def sanitize_cell(value):
    if value is None:
        return ""
    if not isinstance(value, str):
        return value
    cleaned = "".join(
        char for char in value
        if char in "\t\n\r" or ord(char) >= 32
    )
    return cleaned[:MAX_CELL_LENGTH]


def _append(sheet, row) -> None:
    row_number = sheet._current_row + 1
    for column, value in enumerate(row, start=1):
        cell = sheet.cell(row=row_number, column=column,
                          value=sanitize_cell(value))
        if cell.data_type == "f" or (
            isinstance(cell.value, str) and cell.value.startswith(FORMULA_PREFIXES)
        ):
            cell.data_type = "s"
            cell.quotePrefix = True


def _append_section(sheet, title: str, rows: list[tuple]) -> None:
    _append(sheet, (title, ""))
    sheet.cell(row=sheet.max_row, column=1).font = Font(bold=True)
    for row in rows:
        _append(sheet, row)


def _write_summary_sheet(sheet, report: Report) -> None:
    meta = report.meta
    summary = report.summary

    _append_section(sheet, "Шапка", [
        ("Организация", meta.organization),
        ("Ответственный", meta.responsible),
        ("Дата составления", _format_date(meta.generated_at)),
        (
            "Период инвентаризации",
            f"{_format_date(meta.period_start)} — {_format_date(meta.period_end)}",
        ),
        ("Комиссия", ", ".join(meta.commission) or "—"),
    ])
    _append(sheet, ("", ""))

    _append_section(sheet, "Классификация ошибок", [
        ("Всего активов", summary.assets_total),
        ("Активов с замечаниями", summary.assets_with_issues),
        ("Неоднозначное сопоставление", summary.ambiguous_assets),
        ("Всего ошибок", summary.issues_total),
        ("Исключено строк", summary.excluded_rows),
        ("Дублей", summary.duplicates),
        ("Пропуски и статусы", summary.missing_or_status),
        ("Расхождения", summary.mismatches),
    ])
    _append(sheet, ("", ""))

    _append_section(sheet, "По кодам ошибок", list(summary.by_code.items()))
    _append(sheet, ("", ""))

    _append_section(
        sheet,
        "Выводы",
        [(text, "") for text in report.recommendations],
    )
    first_recommendation = sheet.max_row - len(report.recommendations) + 1
    for row in range(first_recommendation, sheet.max_row + 1):
        sheet.merge_cells(start_row=row, start_column=1, end_row=row, end_column=2)
        sheet.cell(row=row, column=1).alignment = Alignment(wrap_text=True, vertical="top")

    sheet.column_dimensions["A"].width = 32
    sheet.column_dimensions["B"].width = 60


def _write_assets_sheet(sheet, report: Report) -> None:
    headers = [
        "Наименование", "Производитель", "Модель", "Инв. номер",
        "Серийный номер", "Тип", "Местоположение", "Состояние",
        "Ответственный", "Источники", "Примечания",
    ]
    _append(sheet, headers)

    for asset in report.assets:
        _append(sheet, [
            asset.name,
            asset.manufacturer,
            asset.model,
            asset.inventory_number,
            asset.serial_number,
            asset.asset_type,
            asset.location,
            asset.status,
            asset.responsible_person,
            ", ".join(str(source) for source in asset.sources),
            "; ".join(asset.notes),
        ])

    for cell in sheet[1]:
        cell.font = Font(bold=True)
    sheet.freeze_panes = "A2"
    _set_widths(sheet, [30, 18, 22, 16, 18, 20, 30, 18, 24, 12, 45])


def _format_values(issue: Issue) -> str:
    return "; ".join(
        f"источник {value.ref.source_id}, строка {value.ref.row_number}: {value.value}"
        for value in issue.values
    )


def _write_issues_sheet(sheet, report: Report) -> None:
    headers = [
        "Категория", "Код", "Критичность", "Поле", "Сообщение",
        "Значения по источникам", "Подсказка", "Строки", "Актив",
    ]
    _append(sheet, headers)

    for issue in report.issues:
        refs = "; ".join(
            f"источник {ref.source_id}, строка {ref.row_number}"
            for ref in issue.refs
        )
        _append(sheet, [
            issue.category.value,
            issue.code.value,
            issue.severity.value,
            issue.field,
            issue.message,
            _format_values(issue),
            issue.suggestion,
            refs,
            issue.asset_key,
        ])

    for cell in sheet[1]:
        cell.font = Font(bold=True)
    sheet.freeze_panes = "A2"
    _set_widths(sheet, [18, 22, 12, 18, 55, 45, 30, 35, 20])


ACT_SIGNATURE_LINE = "_" * 25


def _act_mismatches(report: Report) -> list[Issue]:
    return [
        issue for issue in report.issues
        if issue.category == IssueCategory.MISMATCH
    ]


def _signature(name: str = "") -> str:
    return f"{ACT_SIGNATURE_LINE} / {name or ACT_SIGNATURE_LINE} /"


def _merged_row(sheet, row: int, last_column: int, text, bold: bool = False) -> None:
    _append(sheet, (text,))
    for column in range(2, last_column + 1):
        sheet.cell(row=row, column=column, value="")
    sheet.merge_cells(start_row=row, start_column=1, end_row=row, end_column=last_column)
    cell = sheet.cell(row=row, column=1)
    cell.font = Font(bold=bold)
    cell.alignment = Alignment(wrap_text=True, vertical="top")


def _write_act_sheet(sheet, report: Report) -> None:
    meta = report.meta
    mismatches = _act_mismatches(report)
    last_column = 7
    assets_by_key = {asset.asset_key: asset for asset in report.assets}

    _merged_row(sheet, 1, last_column, "АКТ инвентаризации ИТ-активов")
    sheet.cell(row=1, column=1).font = Font(bold=True, size=14)
    sheet.cell(row=1, column=1).alignment = Alignment(horizontal="center", vertical="center")
    sheet.row_dimensions[1].height = 24
    _merged_row(
        sheet, 2, last_column,
        "по результатам сверки данных об информационно-технических активах",
    )
    sheet.cell(row=2, column=1).alignment = Alignment(horizontal="center")

    _append(sheet, ("",))
    requisites = [
        ("Организация", meta.organization or "не указана"),
        ("Ответственный", meta.responsible or "не указан"),
        ("Дата составления", _format_date(meta.generated_at)),
        (
            "Период инвентаризации",
            f"{_format_date(meta.period_start)} - {_format_date(meta.period_end)}",
        ),
        ("Комиссия", ", ".join(meta.commission) or "не указана"),
    ]
    for label, value in requisites:
        _append(sheet, (label, value))
        row = sheet.max_row
        sheet.cell(row=row, column=1).font = Font(bold=True)
        for column in range(3, last_column + 1):
            sheet.cell(row=row, column=column, value="")
        sheet.merge_cells(start_row=row, start_column=2, end_row=row, end_column=last_column)
        sheet.cell(row=row, column=2).alignment = Alignment(wrap_text=True, vertical="top")

    _append(sheet, ("",))
    _merged_row(
        sheet, sheet.max_row + 1, last_column,
        f"В результате сверки выявлено расхождений: {len(mismatches)}. "
        f"Всего замечаний: {report.summary.issues_total} (подробно - лист «Ошибки»).",
    )

    _append(sheet, ("",))
    headers = [
        "№", "Актив", "Инв. номер", "Серийный номер", "Поле",
        "Описание расхождения", "Значения по источникам",
    ]
    _append(sheet, headers)
    table_header_row = sheet.max_row
    for cell in sheet[table_header_row]:
        cell.font = Font(bold=True)
        cell.alignment = Alignment(wrap_text=True, horizontal="center", vertical="center")

    if mismatches:
        for number, issue in enumerate(mismatches, start=1):
            asset = assets_by_key.get(issue.asset_key) if issue.asset_key else None
            if asset is None and issue.refs:
                asset = next(
                    (row for row in report.assets if row.asset_key == issue.asset_key),
                    None,
                )
            _append(sheet, [
                number,
                (asset.name or asset.asset_key) if asset else (issue.asset_key or ""),
                asset.inventory_number if asset else "",
                asset.serial_number if asset else "",
                issue.field,
                issue.message,
                _format_values(issue),
            ])
    else:
        _merged_row(sheet, sheet.max_row + 1, last_column, "Расхождений не выявлено.")

    _append(sheet, ("",))
    _merged_row(sheet, sheet.max_row + 1, last_column, "Выводы", bold=True)
    for text in report.recommendations:
        _merged_row(sheet, sheet.max_row + 1, last_column, text)

    _append(sheet, ("",))
    _merged_row(sheet, sheet.max_row + 1, last_column, "Председатель комиссии:", bold=True)
    chairman = meta.commission[0] if meta.commission else ""
    _merged_row(sheet, sheet.max_row + 1, last_column, _signature(chairman))

    _merged_row(sheet, sheet.max_row + 1, last_column, "Члены комиссии:", bold=True)
    members = meta.commission[1:] or ["", ""]
    for member in members:
        _merged_row(sheet, sheet.max_row + 1, last_column, _signature(member))

    _append(sheet, ("",))
    _merged_row(
        sheet, sheet.max_row + 1, last_column,
        f"Дата составления: {_format_date(meta.generated_at)}",
    )
    _merged_row(sheet, sheet.max_row + 1, last_column, "М.П.", bold=True)

    _set_widths(sheet, [6, 32, 16, 18, 18, 40, 45])
    sheet.page_setup.paperSize = sheet.PAPERSIZE_A4
    sheet.page_setup.orientation = "portrait"
    sheet.sheet_properties.pageSetUpPr = PageSetupProperties(fitToPage=True)
    sheet.page_setup.fitToWidth = 1
    sheet.page_setup.fitToHeight = 0
    sheet.print_options.horizontalCentered = True
    sheet.page_margins.left = 0.5
    sheet.page_margins.right = 0.5
    sheet.page_margins.top = 0.6
    sheet.page_margins.bottom = 0.6
    sheet.print_title_rows = f"{table_header_row}:{table_header_row}"
    sheet.print_area = f"A1:{get_column_letter(last_column)}{sheet.max_row}"
    sheet.oddFooter.center.text = "Страница &P из &N"


def _set_widths(sheet, widths: list[int]) -> None:
    for index, width in enumerate(widths, start=1):
        sheet.column_dimensions[get_column_letter(index)].width = width


def write_report_xlsx(path: Path | BinaryIO, report: Report) -> None:
    workbook = Workbook()

    summary_sheet = workbook.active
    summary_sheet.title = "Сводка"
    _write_summary_sheet(summary_sheet, report)

    _write_assets_sheet(workbook.create_sheet("Активы"), report)
    _write_issues_sheet(workbook.create_sheet("Ошибки"), report)
    _write_act_sheet(workbook.create_sheet("Акт"), report)

    workbook.save(path)
