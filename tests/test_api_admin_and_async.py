import asyncio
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
    headers = _admin_headers(client)
    me = client.get("/auth/me", headers=headers).json()

    async def admin_count() -> int:
        engine = create_async_engine(DB_URL, poolclass=NullPool)
        maker = async_sessionmaker(engine, expire_on_commit=False)
        try:
            from sqlalchemy import func, select
            async with maker() as session:
                query = select(func.count()).select_from(Users).where(
                    Users.role == UsersRoles.ADMIN.value,
                    Users.is_active.is_(True),
                )
                return await session.scalar(query) or 0
        finally:
            await engine.dispose()

    if asyncio.run(admin_count()) != 1:
        pytest.skip("в базе больше одного администратора")

    response = client.patch(f"/users/{me['id']}", json={"is_active": False},
                            headers=headers)
    assert response.status_code == 400
    lowered = client.patch(f"/users/{me['id']}", json={"role": "user"},
                           headers=headers)
    assert lowered.status_code == 400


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


def _count_batches() -> int:
    async def count():
        from sqlalchemy import func, select

        from app.database.models import ImportBatch
        engine = create_async_engine(DB_URL, poolclass=NullPool)
        maker = async_sessionmaker(engine, expire_on_commit=False)
        try:
            async with maker() as session:
                return await session.scalar(select(func.count()).select_from(ImportBatch))
        finally:
            await engine.dispose()

    return asyncio.run(count())


def _upload(client, headers, source_id: int, csv_text: str):
    return client.post("/imports/",
                       files={"file": ("long_name.csv", csv_text.encode("utf-8"), "text/csv")},
                       data={"source_id": str(source_id)},
                       headers=headers)


def test_import_rejects_overlong_name_with_422(client):
    headers = _admin_headers(client)
    source_id = _create_source()
    header = "Наименование;Тип;Инвентарный номер;Статус"

    ok_csv = header + "\n" + "П" * 100 + ";Рабочая станция;ИНВ-100;в эксплуатации"
    response = _upload(client, headers, source_id, ok_csv)
    assert response.status_code == 201, response.text

    batches_before = _count_batches()
    bad_csv = header + "\n" + "П" * 101 + ";Рабочая станция;ИНВ-101;в эксплуатации"
    response = _upload(client, headers, source_id, bad_csv)
    assert response.status_code == 422, response.text
    assert "101" in response.json()["detail"]
    assert _count_batches() == batches_before


def test_import_rejects_file_with_unknown_headers(client):
    headers = _admin_headers(client)
    source_id = _create_source()
    batches_before = _count_batches()

    bad_csv = "Колонка1;Колонка2;Колонка3\nзначение1;значение2;значение3"
    response = _upload(client, headers, source_id, bad_csv)
    assert response.status_code == 422, response.text
    assert "заголовок" in response.json()["detail"].lower()
    assert _count_batches() == batches_before


def test_import_rejects_xlsx_with_unknown_headers(client):
    import io

    from openpyxl import Workbook

    headers = _admin_headers(client)
    source_id = _create_source()
    batches_before = _count_batches()

    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["Колонка1", "Колонка2"])
    sheet.append(["значение1", "значение2"])
    buffer = io.BytesIO()
    workbook.save(buffer)
    buffer.seek(0)

    response = client.post("/imports/",
                           files={"file": ("bad.xlsx", buffer.getvalue(),
                                           "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
                           data={"source_id": str(source_id)},
                           headers=headers)
    assert response.status_code == 422, response.text
    assert _count_batches() == batches_before


def test_import_response_contains_created_by(client):
    login = f"adm-{os.getpid()}-{secrets.token_hex(4)}"
    password = "admin_password_1"
    _create_user(login, password, UsersRoles.ADMIN.value)
    headers = _login(client, login, password)
    source_id = _create_source()

    csv_text = ("Наименование;Тип;Инвентарный номер;Статус\n"
                "Сервер;Сервер;ИНВ-200;в эксплуатации")
    response = _upload(client, headers, source_id, csv_text)
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["created_by_login"] == login
    assert body["created_by_id"] is not None

    summary = client.get(f"/imports/{body['batch_id']}", headers=headers)
    assert summary.status_code == 200, summary.text
    assert summary.json()["created_by_login"] == login


def test_reconciliation_response_contains_created_by(client):
    login = f"adm-{os.getpid()}-{secrets.token_hex(4)}"
    password = "admin_password_1"
    _create_user(login, password, UsersRoles.ADMIN.value)
    headers = _login(client, login, password)

    source_id = _create_source()
    csv_text = ("Наименование;Тип;Инвентарный номер;Статус\n"
                "Сервер;Сервер;ИНВ-201;в эксплуатации")
    upload = _upload(client, headers, source_id, csv_text)
    assert upload.status_code == 201, upload.text

    response = client.post("/reconciliations/",
                           json={"batch_ids": [upload.json()["batch_id"]]},
                           headers=headers)
    assert response.status_code == 202, response.text
    body = response.json()
    assert body["created_by_login"] == login

    status_response = client.get(f"/reconciliations/{body['run_id']}/status",
                                 headers=headers)
    assert status_response.status_code == 200, status_response.text
    assert status_response.json()["created_by_login"] == login


def _create_source_api(client, headers, name: str) -> int:
    response = client.post("/sources/", json={"name": name}, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()["id"]


def test_update_source(client):
    headers = _admin_headers(client)
    source_id = _create_source_api(client, headers, f"old-{secrets.token_hex(4)}")

    response = client.put("/sources/999999", json={"name": "new-name"},
                          headers=headers)
    assert response.status_code == 404, response.text

    new_name = f"new-{secrets.token_hex(4)}"
    response = client.put(f"/sources/{source_id}",
                          json={"name": new_name, "description": "обновлено"},
                          headers=headers)
    assert response.status_code == 200, response.text
    assert response.json()["name"] == new_name
    assert response.json()["description"] == "обновлено"

    other_id = _create_source_api(client, headers, f"other-{secrets.token_hex(4)}")
    response = client.put(f"/sources/{source_id}",
                          json={"name": _get_source_name(client, headers, other_id)},
                          headers=headers)
    assert response.status_code == 409, response.text


def _get_source_name(client, headers, source_id: int) -> str:
    response = client.get("/sources/", headers=headers)
    assert response.status_code == 200, response.text
    return next(s["name"] for s in response.json() if s["id"] == source_id)


def test_delete_source(client):
    headers = _admin_headers(client)

    response = client.delete("/sources/999999", headers=headers)
    assert response.status_code == 404, response.text

    source_id = _create_source_api(client, headers, f"del-{secrets.token_hex(4)}")
    response = client.delete(f"/sources/{source_id}", headers=headers)
    assert response.status_code == 204, response.text
    response = client.put(f"/sources/{source_id}", json={"name": "whatever"},
                          headers=headers)
    assert response.status_code == 404, response.text

    source_id = _create_source_api(client, headers, f"busy-{secrets.token_hex(4)}")
    csv_text = ("Наименование;Тип;Инвентарный номер;Статус\n"
                "Сервер;Сервер;ИНВ-300;в эксплуатации")
    upload = _upload(client, headers, source_id, csv_text)
    assert upload.status_code == 201, upload.text
    response = client.delete(f"/sources/{source_id}", headers=headers)
    assert response.status_code == 409, response.text


def test_delete_import_batch(client):
    headers = _admin_headers(client)
    source_id = _create_source()

    response = client.delete("/imports/999999", headers=headers)
    assert response.status_code == 404, response.text

    csv_text = ("Наименование;Тип;Инвентарный номер;Статус\n"
                "Сервер;Сервер;ИНВ-301;в эксплуатации")
    upload = _upload(client, headers, source_id, csv_text)
    assert upload.status_code == 201, upload.text
    batch_id = upload.json()["batch_id"]

    response = client.delete(f"/imports/{batch_id}", headers=headers)
    assert response.status_code == 204, response.text

    response = client.get(f"/imports/{batch_id}", headers=headers)
    assert response.status_code == 404, response.text
