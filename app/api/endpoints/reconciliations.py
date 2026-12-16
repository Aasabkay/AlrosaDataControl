import asyncio
import io
import logging
from collections import OrderedDict
from datetime import date

from fastapi import APIRouter, HTTPException, Query, Response
from sqlalchemy import select
from starlette import status
from starlette.concurrency import run_in_threadpool

from app.api.dependencies import sessionDepends, roleDepends
from app.api.schemas import (ReconciliationAcceptedSchema,
                             ReconciliationInputSchema,
                             ReconciliationStatusSchema)
from app.config import (REPORT_COMMISSION, REPORT_ORGANIZATION,
                        REPORT_PERIOD_END, REPORT_PERIOD_START,
                        REPORT_RESPONSIBLE)
from app.database.models import ReconciliationRun
from app.database.session import SessionLocal
from app.database.repositories.reconciliations import (create_run, get_run,
                                                       group_from_db,
                                                       issue_from_db,
                                                       load_batches,
                                                       load_run_assets,
                                                       load_run_issues,
                                                       record_from_db,
                                                       save_run)
from app.pipeline.classifier import classify_issues
from app.pipeline.detectors import run_detectors
from app.pipeline.matcher import match_records
from app.pipeline.report import Report, ReportMeta, build_report, write_report_xlsx
from app.pipeline.runner import PipelineResult

reconciliations_router = APIRouter(prefix="/reconciliations", tags=["Сверка активов"],
                                   dependencies=[roleDepends])

REPORT_CACHE_SIZE = 4
_report_cache: OrderedDict[int, Report] = OrderedDict()
_background_tasks: set[asyncio.Task] = set()
logger = logging.getLogger(__name__)


def _parse_period(value: str | None) -> date | None:
    if not value:
        return None
    try:
        day, month, year = value.split(".")
        if len(year) == 4:
            return date(int(year), int(month), int(day))
    except (ValueError, AttributeError):
        pass
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                            detail=f"Дата {value!r} должна быть в формате ДД.ММ.ГГГГ") from None


def _build_meta(run, organization: str | None = None,
                responsible: str | None = None,
                period_start: str | None = None,
                period_end: str | None = None,
                commission: list[str] | None = None) -> ReportMeta:
    return ReportMeta(
        organization=organization or REPORT_ORGANIZATION,
        responsible=responsible or REPORT_RESPONSIBLE,
        generated_at=run.started_at.date(),
        period_start=_parse_period(period_start or REPORT_PERIOD_START),
        period_end=_parse_period(period_end or REPORT_PERIOD_END),
        commission=commission if commission is not None else REPORT_COMMISSION,
    )


def _cache_put(run_id: int, report: Report) -> None:
    _report_cache[run_id] = report
    _report_cache.move_to_end(run_id)
    while len(_report_cache) > REPORT_CACHE_SIZE:
        _report_cache.popitem(last=False)


def _ref_to_asset(assets) -> dict[tuple[int, int], str]:
    return {
        (record.batch_id, record.row_number): asset.asset_key
        for asset in assets
        for record in asset.records
    }


def _issue_matches(issue, ref_to_asset: dict, category: str | None,
                   severity: str | None, code: str | None,
                   field: str | None, asset_key: str | None) -> bool:
    if category and issue.category.value != category:
        return False
    if severity and issue.severity.value != severity:
        return False
    if code and issue.code.value != code:
        return False
    if field and issue.field != field:
        return False
    if asset_key:
        issue_assets = {
            ref_to_asset.get((ref.batch_id, ref.row_number))
            for ref in issue.refs
        }
        if asset_key not in issue_assets:
            return False
    return True


async def _execute_run(run_id: int, batch_ids: list[int],
                        source_ids: set[int]) -> None:
    try:
        async with SessionLocal() as session:
            run = await get_run(session, run_id)
            if run is None:
                return
            run.status = "running"
            await session.commit()

            batches = await load_batches(session, batch_ids)
            records = [
                record_from_db(record, batch.source.id)
                for batch in batches
                for record in batch.records
            ]
            groups = await asyncio.to_thread(match_records, records)
            issues = await asyncio.to_thread(
                run_detectors, groups, expected_source_ids=source_ids
            )
            record_map = {
                (record.batch_id, record.row_number): record
                for batch in batches
                for record in batch.records
            }

            await save_run(session, run, groups, issues, record_map)
            run.status = "done"
            await session.commit()
        _report_cache.pop(run_id, None)
    except Exception:
        logger.exception("Reconciliation run %s failed", run_id)
        try:
            async with SessionLocal() as session:
                run = await get_run(session, run_id)
                if run is not None:
                    run.status = "failed"
                    await session.commit()
        except Exception:
            logger.exception("Cannot mark run %s failed", run_id)


@reconciliations_router.post("/", status_code=status.HTTP_202_ACCEPTED,
                             response_model=ReconciliationAcceptedSchema,
                             summary="Запустить сверку по загрузкам (фоновая)")
async def run_reconciliation(session: sessionDepends,
                             payload: ReconciliationInputSchema):
    batch_ids = list(dict.fromkeys(payload.batch_ids))
    batches = await load_batches(session, batch_ids)

    found_ids = {batch.id for batch in batches}
    missing = [batch_id for batch_id in batch_ids if batch_id not in found_ids]
    if missing:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                            detail=f"Загрузки не найдены: {missing}")

    source_ids = {batch.source.id for batch in batches}
    run = await create_run(session, status="pending")
    await session.commit()
    await session.refresh(run)

    task = asyncio.create_task(_execute_run(run.id, batch_ids, source_ids))
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)

    return ReconciliationAcceptedSchema(run_id=run.id, status=run.status)


@reconciliations_router.get("/{run_id}/status", status_code=status.HTTP_200_OK,
                            response_model=ReconciliationStatusSchema,
                            summary="Статус фоновой сверки")
async def get_reconciliation_status(session: sessionDepends, run_id: int):
    run = await get_run(session, run_id)
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                            detail=f"Сверка с run_id {run_id} не найдена")
    if run.status == "done":
        report = await _load_report(session, run.id)
        return ReconciliationStatusSchema(
            run_id=run.id,
            status=run.status,
            assets_total=report.summary.assets_total,
            issues_total=report.summary.issues_total,
        )
    return ReconciliationStatusSchema(run_id=run.id, status=run.status)


async def _load_report(session, run_id: int, use_cache: bool = True,
                       meta: ReportMeta | None = None) -> Report:
    run = await get_run(session, run_id)
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                            detail=f"Сверка с run_id {run_id} не найдена")
    if run.status in {"pending", "running"}:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail=f"Сверка {run_id} ещё не завершена (статус: {run.status})")
    if run.status != "done":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail=f"Сверка {run_id} завершилась с ошибкой")

    if use_cache and meta is None and run_id in _report_cache:
        _report_cache.move_to_end(run_id)
        return _report_cache[run_id]

    assets = await load_run_assets(session, run_id)
    issues_rows = await load_run_issues(session, run_id)

    source_by_batch = {
        record.batch_id: record.batch.source_id
        for asset in assets
        for record in asset.records
    }
    missing_batches = {
        ref.batch_id
        for row in issues_rows
        for ref in row.refs
    } - set(source_by_batch)
    if missing_batches:
        for batch in await load_batches(session, list(missing_batches)):
            source_by_batch[batch.id] = batch.source.id

    groups = [group_from_db(asset) for asset in assets]
    records = [record for group in groups for record in group.records]
    issues = [issue_from_db(row, source_by_batch) for row in issues_rows]

    result = PipelineResult(
        records=records,
        groups=groups,
        issues=classify_issues(issues),
    )
    report = build_report(result, meta or _build_meta(run))
    if meta is None:
        _cache_put(run_id, report)
    return report


@reconciliations_router.get("/", status_code=status.HTTP_200_OK,
                            summary="Список прогонов сверки (свежие первыми)")
async def list_reconciliations(session: sessionDepends):
    query = select(ReconciliationRun).order_by(ReconciliationRun.id.desc())
    result = await session.execute(query)
    runs = result.scalars().all()
    return [
        {"run_id": run.id, "status": run.status, "started_at": run.started_at}
        for run in runs
    ]


@reconciliations_router.get("/{run_id}/summary", status_code=status.HTTP_200_OK,
                            summary="Сводка по сверке без списков активов и ошибок")
async def get_reconciliation_summary(session: sessionDepends, run_id: int):
    report = await _load_report(session, run_id)
    return {
        "run_id": run_id,
        "meta": report.meta,
        "summary": report.summary,
        "recommendations": report.recommendations,
    }


@reconciliations_router.get("/{run_id}/assets/{asset_key}",
                            status_code=status.HTTP_200_OK,
                            summary="Карточка актива: значения по источникам и diff")
async def get_reconciliation_asset(session: sessionDepends,
                                   run_id: int, asset_key: str):
    report = await _load_report(session, run_id)
    asset = next(
        (row for row in report.assets if row.asset_key == asset_key),
        None,
    )
    if asset is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                            detail=f"Актив {asset_key!r} в прогоне {run_id} не найден")

    ref_to_asset = _ref_to_asset(await load_run_assets(session, run_id))
    issues = [
        issue for issue in report.issues
        if issue.asset_key == asset_key
        or asset_key in {
            ref_to_asset.get((ref.batch_id, ref.row_number))
            for ref in issue.refs
        }
    ]
    return {"asset": asset, "issues": issues}


@reconciliations_router.get("/{run_id}", status_code=status.HTTP_200_OK,
                            response_model=Report,
                            summary="Отчёт по сверке (JSON, как в tools/openapi.json)")
async def get_reconciliation_report(session: sessionDepends, run_id: int):
    return await _load_report(session, run_id)


@reconciliations_router.get("/{run_id}/report", status_code=status.HTTP_200_OK,
                            summary="Отчёт в выбранном формате: json или xlsx")
async def download_reconciliation_report(session: sessionDepends, run_id: int,
                                         format: str = "json",
                                         organization: str | None = None,
                                         responsible: str | None = None,
                                         period_start: str | None = None,
                                         period_end: str | None = None,
                                         commission: list[str] | None = Query(default=None)):
    if format not in {"json", "xlsx"}:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                            detail="Формат должен быть json или xlsx")

    run = await get_run(session, run_id)
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                            detail=f"Сверка с run_id {run_id} не найдена")

    has_overrides = any([organization, responsible, period_start, period_end, commission])
    meta = _build_meta(run, organization, responsible, period_start, period_end, commission)
    report = await _load_report(session, run_id, use_cache=not has_overrides,
                                meta=meta if has_overrides else None)

    if format != "xlsx":
        return report

    buffer = io.BytesIO()
    await run_in_threadpool(write_report_xlsx, buffer, report)
    return Response(
        content=buffer.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="reconciliation_{run_id}.xlsx"'},
    )


@reconciliations_router.get("/{run_id}/assets", status_code=status.HTTP_200_OK,
                            summary="Таблица активов сверки")
async def list_reconciliation_assets(session: sessionDepends, run_id: int,
                                     limit: int | None = Query(default=None, ge=1, le=1000),
                                     offset: int = Query(default=0, ge=0)):
    report = await _load_report(session, run_id)
    if limit is None and offset == 0:
        return report.assets
    return {
        "total": len(report.assets),
        "limit": limit,
        "offset": offset,
        "items": report.assets[offset:offset + limit if limit else None],
    }


@reconciliations_router.get("/{run_id}/issues", status_code=status.HTTP_200_OK,
                            summary="Ошибки сверки с фильтрами")
async def list_reconciliation_issues(session: sessionDepends, run_id: int,
                                     category: str | None = None,
                                     severity: str | None = None,
                                     code: str | None = None,
                                     field: str | None = None,
                                     asset_key: str | None = None,
                                     limit: int | None = Query(default=None, ge=1, le=1000),
                                     offset: int = Query(default=0, ge=0)):
    report = await _load_report(session, run_id)
    ref_to_asset = _ref_to_asset(await load_run_assets(session, run_id))

    filtered = [
        issue for issue in report.issues
        if _issue_matches(issue, ref_to_asset, category, severity, code, field, asset_key)
    ]
    if limit is None and offset == 0:
        return filtered
    return {
        "total": len(filtered),
        "limit": limit,
        "offset": offset,
        "items": filtered[offset:offset + limit if limit else None],
    }


@reconciliations_router.get("/{run_id}/issues/page", status_code=status.HTTP_200_OK,
                            summary="Ошибки сверки с фильтрами и постраничной выдачей")
async def page_reconciliation_issues(session: sessionDepends, run_id: int,
                                     category: str | None = None,
                                     severity: str | None = None,
                                     code: str | None = None,
                                     field: str | None = None,
                                     asset_key: str | None = None,
                                     limit: int = Query(default=100, ge=1, le=1000),
                                     offset: int = Query(default=0, ge=0)):
    report = await _load_report(session, run_id)
    ref_to_asset = _ref_to_asset(await load_run_assets(session, run_id))

    filtered = [
        issue for issue in report.issues
        if _issue_matches(issue, ref_to_asset, category, severity, code, field, asset_key)
    ]
    return {
        "total": len(filtered),
        "limit": limit,
        "offset": offset,
        "items": filtered[offset:offset + limit],
    }
