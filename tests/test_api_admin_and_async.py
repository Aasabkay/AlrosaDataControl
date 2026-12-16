import asyncio
import io
import os
import secrets
import time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.api.helpers import hash_password
from app.config import DB_URL
from app.database.models import Source, Users
from app.database.models.users import UsersRoles
from app.main import app


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        yield test_client


def _create_user(login: str, password: str, role: str) -> None:
    async def create():
        engine = create_async_engine(DB_URL, poolclass=NullPool)
        maker = async_sessionmaker(engine, expire_on_commit=False)
        try:
            async with maker() as session, session.begin():
                session.add(Users(login=login,
                                  hashed_password=hash_password(password),
                                  role=role))
        finally:
            await engine.dispose()

    asyncio.run(create())


def _login(client, login: str, password: str) -> dict:
    response = client.post("/auth/login",
                           data={"username": login, "password": password})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _admin_headers(client) -> dict:
    login = f"adm-{os.getpid()}-{secrets.token_hex(4)}"
    password = "admin_password_1"
    _create_user(login, password, UsersRoles.ADMIN.value)
    return _login(client, login, password)


def _create_source() -> int:
    async def create():
        engine = create_async_engine(DB_URL, poolclass=NullPool)
        maker = async_sessionmaker(engine, expire_on_commit=False)
        try:
            async with maker() as session, session.begin():
                source = Source(name=f"API-{secrets.token_hex(4)}")
                session.add(source)
                await session.flush()
                return source.id
        finally:
            await engine.dispose()

    return asyncio.run(create())


def test_reconciliation_runs_in_background(client):
    headers = _admin_headers(client)

    response = client.post("/reconciliations/", json={"batch_ids": []},
                           headers=headers)
    assert response.status_code == 422

    batch_create = client.post(
        "/sources/",
        json={"name": f"bg-{secrets.token_hex(4)}"},
        headers=headers,
    )
    assert batch_create.status_code in (200, 201), batch_create.text
    source_id = batch_create.json()["id"]

    async def create_batch():
        engine = create_async_engine(DB_URL, poolclass=NullPool)
        maker = async_sessionmaker(engine, expire_on_commit=False)
        try:
            from app.database.models import ImportBatch
            async with maker() as session, session.begin():
                batch = ImportBatch(source_id=source_id,
                                    filename="bg.csv",
                                    file_uuid=secrets.token_hex(8))
                session.add(batch)
                await session.flush()
                return batch.id
        finally:
            await engine.dispose()

    batch_id = asyncio.run(create_batch())

    accepted = client.post("/reconciliations/", json={"batch_ids": [batch_id]},
                           headers=headers)
    assert accepted.status_code == 202, accepted.text
    payload = accepted.json()
    assert payload["status"] in {"pending", "running", "done"}
    run_id = payload["run_id"]

    deadline = time.time() + 30
    status_value = None
    while time.time() < deadline:
        status_response = client.get(f"/reconciliations/{run_id}/status",
                                     headers=headers)
        assert status_response.status_code == 200, status_response.text
        status_value = status_response.json()["status"]
        if status_value in {"done", "failed"}:
            break
        time.sleep(0.2)
    assert status_value == "done", client.get(
        f"/reconciliations/{run_id}/status", headers=headers).text

    summary = client.get(f"/reconciliations/{run_id}/summary", headers=headers)
    assert summary.status_code == 200, summary.text
    assert "assets_total" in summary.json()["summary"]

    status_payload = client.get(f"/reconciliations/{run_id}/status",
                                headers=headers).json()
    summary_payload = summary.json()["summary"]
    assert status_payload["assets_total"] == summary_payload["assets_total"]
    assert status_payload["issues_total"] == summary_payload["issues_total"]


def test_report_meta_is_overridden_by_query(client):
    headers = _admin_headers(client)

    created = client.post("/sources/", json={"name": f"meta-{secrets.token_hex(4)}"},
                          headers=headers)
    assert created.status_code in (200, 201), created.text
    source_id = created.json()["id"]

    async def create_batch():
        engine = create_async_engine(DB_URL, poolclass=NullPool)
        maker = async_sessionmaker(engine, expire_on_commit=False)
        try:
            from app.database.models import ImportBatch
            async with maker() as session, session.begin():
                batch = ImportBatch(source_id=source_id,
                                    filename="meta.csv",
                                    file_uuid=secrets.token_hex(8))
                session.add(batch)
                await session.flush()
                return batch.id
        finally:
            await engine.dispose()

    batch_id = asyncio.run(create_batch())
    accepted = client.post("/reconciliations/", json={"batch_ids": [batch_id]},
                           headers=headers)
    run_id = accepted.json()["run_id"]
    deadline = time.time() + 30
    while time.time() < deadline:
        state = client.get(f"/reconciliations/{run_id}/status", headers=headers).json()
        if state["status"] == "done":
            break
        time.sleep(0.2)

    params = [
        ("format", "json"),
        ("organization", "ПАО АЛРОСА"),
        ("responsible", "Иванов И.И."),
        ("period_start", "01.01.2026"),
        ("period_end", "31.12.2026"),
        ("commission", "Петров П.П."),
        ("commission", "Сидоров С.С."),
    ]
    response = client.get(f"/reconciliations/{run_id}/report", params=params,
                          headers=headers)
    assert response.status_code == 200, response.text
    meta = response.json()["meta"]
    assert meta["organization"] == "ПАО АЛРОСА"
    assert meta["responsible"] == "Иванов И.И."
    assert meta["period_start"] == "2026-01-01"
    assert meta["period_end"] == "2026-12-31"
    assert meta["commission"] == ["Петров П.П.", "Сидоров С.С."]

    bad = client.get(f"/reconciliations/{run_id}/report",
                     params=[("format", "json"), ("period_start", "31.13.2026")],
                     headers=headers)
    assert bad.status_code == 422


def test_users_crud_block_and_reset_password(client):
    headers = _admin_headers(client)
    login = f"crud-{secrets.token_hex(4)}"

    created = client.post("/users/", json={"login": login, "password": "password_1",
                                           "role": "user"}, headers=headers)
    assert created.status_code == 201, created.text
    user_id = created.json()["id"]
    assert created.json()["is_active"] is True

    duplicate = client.post("/users/", json={"login": login, "password": "password_1"},
                            headers=headers)
    assert duplicate.status_code == 409

    short = client.post("/users/", json={"login": "short-" + login,
                                         "password": "123"}, headers=headers)
    assert short.status_code == 422

    user_headers = _login(client, login, "password_1")

    blocked = client.patch(f"/users/{user_id}", json={"is_active": False},
                           headers=headers)
    assert blocked.status_code == 200, blocked.text
    assert blocked.json()["is_active"] is False

    rejected = client.post("/auth/login", data={"username": login,
                                               "password": "password_1"})
    assert rejected.status_code == 403

    stale_token = client.get("/reconciliations/", headers=user_headers)
    assert stale_token.status_code == 401

    restored = client.patch(f"/users/{user_id}", json={"is_active": True,
                                                      "role": "admin"},
                            headers=headers)
    assert restored.status_code == 200
    assert restored.json()["role"] == "admin"

    reset = client.post(f"/users/{user_id}/password",
                        json={"password": "new_password_1"}, headers=headers)
    assert reset.status_code == 200, reset.text

    old_login = client.post("/auth/login", data={"username": login,
                                                "password": "password_1"})
    assert old_login.status_code == 401
    _login(client, login, "new_password_1")

    missing = client.patch("/users/999999", json={"is_active": False}, headers=headers)
    assert missing.status_code == 404

    bad_role = client.patch(f"/users/{user_id}", json={"role": "superuser"},
                            headers=headers)
    assert bad_role.status_code == 400


def test_last_admin_cannot_be_blocked(client):
    from sqlalchemy import select, update

    headers = _admin_headers(client)
    me = client.get("/auth/me", headers=headers)
    assert me.status_code == 200, me.text
    admin_id = me.json()["id"]

    async def deactivate_other_admins() -> list[int]:
        engine = create_async_engine(DB_URL, poolclass=NullPool)
        maker = async_sessionmaker(engine, expire_on_commit=False)
        try:
            async with maker() as session:
                query = select(Users.id).where(
                    Users.role == UsersRoles.ADMIN.value,
                    Users.is_active.is_(True),
                    Users.id != admin_id,
                )
                other_ids = list((await session.scalars(query)).all())
                if other_ids:
                    await session.execute(
                        update(Users).where(Users.id.in_(other_ids))
                        .values(is_active=False)
                    )
                await session.commit()
                return other_ids
        finally:
            await engine.dispose()

    async def restore_admins(ids: list[int]) -> None:
        engine = create_async_engine(DB_URL, poolclass=NullPool)
        maker = async_sessionmaker(engine, expire_on_commit=False)
        try:
            async with maker() as session:
                await session.execute(
                    update(Users).where(Users.id.in_(ids)).values(is_active=True)
                )
                await session.commit()
        finally:
            await engine.dispose()

    others = asyncio.run(deactivate_other_admins())
    try:
        response = client.patch(f"/users/{admin_id}", json={"is_active": False},
                                headers=headers)
        assert response.status_code == 400
        lowered = client.patch(f"/users/{admin_id}", json={"role": "user"},
                               headers=headers)
        assert lowered.status_code == 400
    finally:
        if others:
            asyncio.run(restore_admins(others))


def test_format_rules_get_and_validate(client):
    headers = _admin_headers(client)

    current = client.get("/rules/formats", headers=headers)
    assert current.status_code == 200, current.text
    formats = current.json()["formats"]
    assert "inventory_number" in formats

    broken = client.put("/rules/formats",
                        json={"formats": {**formats, "inventory_number": "([a-z"}},
                        headers=headers)
    assert broken.status_code == 400

    unknown = client.put("/rules/formats",
                         json={"formats": {**formats, "free_form": ".*"}},
                         headers=headers)
    assert unknown.status_code == 400

    empty_match = client.put("/rules/formats",
                             json={"formats": {**formats, "inventory_number": ".*"}},
                             headers=headers)
    assert empty_match.status_code == 400

    changed = dict(formats)
    changed["inventory_number"] = r"^INV-\d{6}$"
    saved = client.put("/rules/formats", json={"formats": changed}, headers=headers)
    assert saved.status_code == 200, saved.text
    assert saved.json()["formats"]["inventory_number"] == r"^INV-\d{6}$"

    restored = client.put("/rules/formats", json={"formats": formats}, headers=headers)
    assert restored.status_code == 200
    assert client.get("/rules/formats", headers=headers).json()["formats"] == formats


def test_import_rejects_name_longer_than_100_chars(client):
    from sqlalchemy import func, select

    from app.database.models import ImportBatch, SourceRecord

    headers = _admin_headers(client)
    created = client.post("/sources/",
                          json={"name": f"long-{secrets.token_hex(4)}"},
                          headers=headers)
    assert created.status_code in (200, 201), created.text
    source_id = created.json()["id"]

    header = (
        "Наименование;Тип;Производитель;Модель;Инвентарный номер;Серийный номер;"
        "Технические характеристики;Статус;Ответственный;Место установки;"
        "Дата ввода в эксплуатацию"
    )
    row = (
        "И" * 170 + ";Рабочая станция;HP;ProDesk 400;ИНВ-001;SN-12345;"
        "Intel Core i5;В эксплуатации;Иванов И.И.;Офис 101;15.03.2024"
    )
    content = (header + "\n" + row + "\n").encode("utf-8")

    response = client.post(
        "/imports/",
        data={"source_id": str(source_id)},
        files={"file": ("long_name.csv", content, "text/csv")},
        headers=headers,
    )
    assert response.status_code == 422, response.text
    assert "name" in response.json()["detail"]

    async def counts() -> tuple[int, int]:
        engine = create_async_engine(DB_URL, poolclass=NullPool)
        maker = async_sessionmaker(engine, expire_on_commit=False)
        try:
            async with maker() as session:
                batches = await session.scalar(
                    select(func.count()).select_from(ImportBatch)
                    .where(ImportBatch.source_id == source_id)
                )
                records = await session.scalar(
                    select(func.count()).select_from(SourceRecord)
                    .join(ImportBatch, SourceRecord.batch_id == ImportBatch.id)
                    .where(ImportBatch.source_id == source_id)
                )
                return batches or 0, records or 0
        finally:
            await engine.dispose()

    assert asyncio.run(counts()) == (0, 0)


def _create_batch_for(source_id: int, filename: str) -> int:
    async def create_batch():
        from app.database.models import ImportBatch
        engine = create_async_engine(DB_URL, poolclass=NullPool)
        maker = async_sessionmaker(engine, expire_on_commit=False)
        try:
            async with maker() as session, session.begin():
                batch = ImportBatch(source_id=source_id, filename=filename,
                                    file_uuid=secrets.token_hex(8))
                session.add(batch)
                await session.flush()
                return batch.id
        finally:
            await engine.dispose()

    return asyncio.run(create_batch())


def _create_done_run(client, headers) -> int:
    created = client.post("/sources/",
                          json={"name": f"done-{secrets.token_hex(4)}"},
                          headers=headers)
    assert created.status_code in (200, 201), created.text
    batch_id = _create_batch_for(created.json()["id"], "done.csv")
    accepted = client.post("/reconciliations/", json={"batch_ids": [batch_id]},
                           headers=headers)
    assert accepted.status_code == 202, accepted.text
    run_id = accepted.json()["run_id"]
    deadline = time.time() + 30
    state = None
    while time.time() < deadline:
        state = client.get(f"/reconciliations/{run_id}/status",
                           headers=headers).json()
        if state["status"] in {"done", "failed"}:
            break
        time.sleep(0.2)
    assert state and state["status"] == "done", state
    return run_id


def test_report_xlsx_download_requires_token(client):
    from openpyxl import load_workbook

    headers = _admin_headers(client)
    run_id = _create_done_run(client, headers)
    url = f"/reconciliations/{run_id}/report"

    no_token = client.get(url, params={"format": "xlsx"})
    assert no_token.status_code == 401

    response = client.get(url, params={"format": "xlsx"}, headers=headers)
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith(
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    assert response.content[:2] == b"PK"
    workbook = load_workbook(io.BytesIO(response.content))
    assert workbook.sheetnames


def test_report_of_failed_run_returns_conflict(client):
    headers = _admin_headers(client)
    run_id = _create_done_run(client, headers)
    summary = client.get(f"/reconciliations/{run_id}/summary", headers=headers)
    assert summary.status_code == 200, summary.text

    async def mark_failed():
        from app.database.models import ReconciliationRun
        engine = create_async_engine(DB_URL, poolclass=NullPool)
        maker = async_sessionmaker(engine, expire_on_commit=False)
        try:
            async with maker() as session, session.begin():
                run = await session.get(ReconciliationRun, run_id)
                run.status = "failed"
        finally:
            await engine.dispose()

    asyncio.run(mark_failed())

    failed = client.get(f"/reconciliations/{run_id}/summary", headers=headers)
    assert failed.status_code == 409, failed.text
    assert "ошибкой" in failed.json()["detail"]
    status = client.get(f"/reconciliations/{run_id}/status", headers=headers)
    assert status.status_code == 200
    assert status.json()["status"] == "failed"
