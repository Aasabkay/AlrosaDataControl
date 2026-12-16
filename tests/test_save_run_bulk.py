import secrets
import time

import pytest_asyncio
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.config import DB_URL
from app.database.models import (Asset, ImportBatch, Issue, Source,
                                 SourceRecord)
from app.database.repositories.reconciliations import create_run, save_run
from app.domain.schemas import (AssetGroup, Issue as DomainIssue, IssueCode,
                                MatchStatus, NormalizedRecord, RowRef,
                                Severity)

RECORDS_TOTAL = 2000


@pytest_asyncio.fixture
async def session():
    engine = create_async_engine(DB_URL, poolclass=NullPool)
    maker = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with maker() as session:
            transaction = await session.begin()
            try:
                yield session
            finally:
                await transaction.rollback()
    finally:
        await engine.dispose()


def _normalized_record(source_id: int, batch_id: int, row_number: int) -> NormalizedRecord:
    return NormalizedRecord(
        ref=RowRef(source_id=source_id, batch_id=batch_id, row_number=row_number),
        name=f"Сервер {row_number}",
        inventory_number=f"ИНВ-{row_number}",
    )


async def test_save_run_bulk_2000_records(session):
    source = Source(name=f"bulk-{secrets.token_hex(4)}")
    session.add(source)
    await session.flush()

    batch = ImportBatch(source_id=source.id, filename="bulk.csv",
                        file_uuid=f"bulk-{secrets.token_hex(4)}")
    session.add(batch)
    await session.flush()

    db_records = [
        SourceRecord(batch_id=batch.id, row_number=i + 2,
                     name=f"Сервер {i}", inventory_number=f"ИНВ-{i}", raw={})
        for i in range(RECORDS_TOTAL)
    ]
    session.add_all(db_records)
    await session.flush()

    groups = [
        AssetGroup(asset_key=f"asset-{i}",
                   records=[_normalized_record(source.id, batch.id, i + 2)],
                   match_status=MatchStatus.ONLY_IN_SOURCE)
        for i in range(RECORDS_TOTAL)
    ]
    issues = [
        DomainIssue(code=IssueCode.MISSING_FIELD, severity=Severity.LOW,
                    message=f"Строка {i + 2}: нет серийного номера",
                    refs=[RowRef(source_id=source.id, batch_id=batch.id,
                                 row_number=i + 2)])
        for i in range(RECORDS_TOTAL)
    ]
    record_map = {(batch.id, record.row_number): record for record in db_records}

    run = await create_run(session)
    started = time.perf_counter()
    counts = await save_run(session, run, groups, issues, record_map)
    elapsed = time.perf_counter() - started

    assert counts == {"assets_total": RECORDS_TOTAL, "issues_total": RECORDS_TOTAL}
    assert elapsed < 15, f"save_run на {RECORDS_TOTAL} записей: {elapsed:.1f} с"

    assets_count = await session.scalar(
        select(func.count()).select_from(Asset)
        .where(Asset.reconciliation_run_id == run.id))
    assert assets_count == RECORDS_TOTAL

    issues_count = await session.scalar(
        select(func.count()).select_from(Issue)
        .where(Issue.reconciliation_run_id == run.id))
    assert issues_count == RECORDS_TOTAL

    assert all(record.asset_id is not None for record in db_records)
