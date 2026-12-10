import json
from pathlib import Path

import pytest_asyncio
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.api.endpoints.reconciliations import _parse_period, _load_report
from app.config import DB_URL
from app.database.models import Source
from app.database.repositories.imports import (create_batch, create_source,
                                               save_import)
from app.database.repositories.reconciliations import (create_run,
                                                       load_batches,
                                                       record_from_db,
                                                       save_run)
from app.database.repositories.rules import load_rules_from_db
from app.pipeline.detectors import run_detectors
from app.pipeline.matcher import match_records
from app.pipeline.parser import parse_file

DEMO_DIR = Path(__file__).parent.parent / "sample_data" / "demo"
DEMO_FILES = (
    "source_1_buh.xlsx",
    "source_2_cmdb.csv",
    "source_3_act.csv",
)


@pytest_asyncio.fixture
async def session():
    engine = create_async_engine(DB_URL, poolclass=NullPool)
    maker = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with maker() as db_session:
            transaction = await db_session.begin()
            try:
                yield db_session
            finally:
                await transaction.rollback()
    finally:
        await engine.dispose()


async def _seed_demo_run(session):
    rules = await load_rules_from_db(session)
    batches = []
    for index, filename in enumerate(DEMO_FILES, start=1):
        source = await create_source(session, Source(name=f"Сверка демо {index}"))
        batch = await create_batch(session, source.id, filename, f"demo-uuid-{index}")
        path = DEMO_DIR / filename
        result = parse_file(path, source.id, batch.id, rules)
        await save_import(session, batch.id, path, result)
        batches.append(batch)

    loaded = await load_batches(session, [batch.id for batch in batches])
    records = [
        record_from_db(record, batch.source.id)
        for batch in loaded
        for record in batch.records
    ]
    groups = match_records(records)
    issues = run_detectors(groups, expected_source_ids={batch.source.id for batch in loaded})
    record_map = {
        (record.batch_id, record.row_number): record
        for batch in loaded
        for record in batch.records
    }

    run = await create_run(session)
    await save_run(session, run, groups, issues, record_map)
    return run


async def test_report_summary_matches_expected_demo(session):
    expected = json.loads((DEMO_DIR / "expected.json").read_text(encoding="utf-8"))
    run = await _seed_demo_run(session)

    report = await _load_report(session, run.id, use_cache=False)

    assert report.summary.model_dump() == expected["summary"]


async def test_report_includes_import_issues_for_run_batches(session):
    run = await _seed_demo_run(session)

    report = await _load_report(session, run.id, use_cache=False)

    codes = {issue.code.value for issue in report.issues}
    assert "BAD_COLUMN_COUNT" in codes
    assert "FIELD_MISMATCH" in codes
    assert len(report.issues) == report.summary.issues_total


async def test_report_cache_returns_same_summary(session):
    run = await _seed_demo_run(session)

    first = await _load_report(session, run.id)
    second = await _load_report(session, run.id)

    assert first is second


def test_parse_period_accepts_both_formats():
    assert _parse_period("31.12.2026").year == 2026
    assert _parse_period("2026-12-31").month == 12
