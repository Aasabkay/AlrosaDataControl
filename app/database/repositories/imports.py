
from pathlib import Path

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.database.models import (ImportBatch, Issue, IssueRef, RawRow, Source,
                                 SourceRecord)
from app.domain.schemas import IssueCode, ParseResult
from app.pipeline.readers import read_rows

EXCLUDED_CODES = {
    IssueCode.BAD_COLUMN_COUNT, IssueCode.PARENT_REJECTED,
    IssueCode.NAME_CONFLICT, IssueCode.INVENTORY_CONFLICT,
    IssueCode.NO_PARENT, IssueCode.DUP_IN_SOURCE,
}

FIELD_LIMITS = {
    "inventory_number": 50,
    "serial_number": 100,
    "name": 100,
    "asset_type": 100,
    "category": 20,
    "manufacturer": 200,
    "model": 200,
    "status": 50,
    "status_raw": 100,
    "responsible_person": 200,
    "location": 500,
}


def _clip(value, limit: int):
    if isinstance(value, str) and len(value) > limit:
        return value[:limit]
    return value


def find_overlong_fields(result: ParseResult) -> list[tuple[int, str, int, int]]:
    problems = []
    for record in result.records:
        for field, limit in FIELD_LIMITS.items():
            value = getattr(record, field, None)
            if isinstance(value, str) and len(value) > limit:
                problems.append((record.ref.row_number, field, len(value), limit))
    return problems


async def create_source(session: AsyncSession, source: Source) -> Source:
    session.add(source)
    await session.flush()
    return source


async def create_batch(session: AsyncSession, source_id: int,
                       filename: str, file_uuid: str,
                       created_by_id: int | None = None) -> ImportBatch:
    batch = ImportBatch(source_id=source_id, filename=filename, file_uuid=file_uuid,
                        created_by_id=created_by_id)
    session.add(batch)
    await session.flush()
    return batch


async def save_import(session: AsyncSession, batch_id: int, path: Path,
                      result: ParseResult) -> dict:

    accepted_rows = {r.ref.row_number for r in result.records}
    rows_total = 0

    reason_by_row: dict[int, IssueCode] = {}
    for issue in result.issues:
        if issue.code not in EXCLUDED_CODES:
            continue
        for ref in issue.refs:
            reason_by_row.setdefault(ref.row_number, issue.code)

    rows = read_rows(path)
    try:
        next(rows, None)  # первая непустая строка - шапка, независимо от её номера
        for row_number, cells in rows:
            rows_total += 1
            status = "accepted" if row_number in accepted_rows else "rejected"
            reason = reason_by_row.get(row_number)
            session.add(RawRow(batch_id=batch_id, row_number=row_number,
                               cells=cells, status=status,
                               reject_reason=str(reason) if reason else None))
    finally:
        rows.close()

    for record in result.records:
        session.add(SourceRecord(
            batch_id=batch_id, row_number=record.ref.row_number,
            inventory_number=_clip(record.inventory_number, FIELD_LIMITS["inventory_number"]),
            serial_number=_clip(record.serial_number, FIELD_LIMITS["serial_number"]),
            name=_clip(record.name, FIELD_LIMITS["name"]),
            asset_type=_clip(record.asset_type, FIELD_LIMITS["asset_type"]),
            category=_clip(str(record.category) if record.category else None,
                             FIELD_LIMITS["category"]),
            manufacturer=_clip(record.manufacturer, FIELD_LIMITS["manufacturer"]),
            model=_clip(record.model, FIELD_LIMITS["model"]),
            specs=record.specs,
            status=_clip(record.status, FIELD_LIMITS["status"]),
            status_raw=_clip(record.status_raw, FIELD_LIMITS["status_raw"]),
            responsible_person=_clip(record.responsible_person,
                                    FIELD_LIMITS["responsible_person"]),
            location=_clip(record.location, FIELD_LIMITS["location"]),
            commissioning_date=record.commissioning_date,
            raw=record.raw,
        ))

    for issue in result.issues:
        db_issue = Issue(
            batch_id=batch_id,
            code=str(issue.code), severity=str(issue.severity),
            message=issue.message, field=issue.field,
            suggestion=issue.suggestion,
            values=[v.model_dump(mode="json") for v in issue.values] or None,
        )
        db_issue.refs = [IssueRef(batch_id=ref.batch_id, row_number=ref.row_number)
                         for ref in issue.refs]
        session.add(db_issue)

    return {"rows_total": rows_total,
            "records_accepted": len(result.records),
            "issues_count": len(result.issues)}

async def get_source(session: AsyncSession, source_id: int) -> Source | None:
    return await session.get(Source, source_id)


async def is_source_name_taken(session: AsyncSession, name: str,
                               exclude_id: int | None = None) -> bool:
    query = select(func.count()).select_from(Source).where(Source.name == name)
    if exclude_id is not None:
        query = query.where(Source.id != exclude_id)
    return await session.scalar(query) > 0


async def count_source_batches(session: AsyncSession, source_id: int) -> int:
    query = (select(func.count()).select_from(ImportBatch)
             .where(ImportBatch.source_id == source_id))
    return await session.scalar(query)


async def delete_batch(session: AsyncSession, batch_id: int) -> ImportBatch | None:
    batch = await session.get(ImportBatch, batch_id)
    if batch is None:
        return None

    await session.execute(delete(IssueRef).where(IssueRef.batch_id == batch_id))
    await session.execute(delete(Issue).where(Issue.batch_id == batch_id))
    await session.execute(delete(RawRow).where(RawRow.batch_id == batch_id))
    await session.execute(delete(SourceRecord).where(SourceRecord.batch_id == batch_id))
    await session.delete(batch)
    await session.flush()
    return batch


async def list_sources(session: AsyncSession) -> list[Source]:
    query = select(Source).order_by(Source.id)
    sources = await session.execute(query)

    return sources.scalars().all()

async def list_batches(session: AsyncSession) -> list[ImportBatch]:
    query = (select(ImportBatch).options(selectinload(ImportBatch.raw_rows),
                                         selectinload(ImportBatch.created_by))
             .order_by(ImportBatch.id.desc()))

    result = await session.execute(query)

    return result.scalars().all()


async def get_batch(session: AsyncSession, batch_id: int) -> ImportBatch | None:
    query = (select(ImportBatch).where(ImportBatch.id == batch_id)
             .options(selectinload(ImportBatch.raw_rows),
                      selectinload(ImportBatch.created_by)))

    batch = await session.execute(query)

    return batch.scalar_one_or_none()

async def get_import_log(session: AsyncSession, batch_id: int) -> list[RawRow]:
    query = select(RawRow).where(RawRow.batch_id == batch_id).order_by(RawRow.row_number)

    result = await session.execute(query)

    return result.scalars().all()

async def get_batch_issues(session: AsyncSession, batch_id: int) -> list[Issue]:
    query = (select(Issue).where(Issue.batch_id == batch_id)
             .options(selectinload(Issue.refs)).order_by(Issue.id))

    result = await session.execute(query)

    return result.scalars().all()
