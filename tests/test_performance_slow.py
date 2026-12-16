import os
import secrets
import subprocess
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api.helpers import hash_password
from app.config import DB_URL
from app.main import app

pytestmark = pytest.mark.slow

ROWS_20K = 20_000
RUN_TIME_LIMIT = 15.0
HEALTH_LATENCY_LIMIT = 0.1

RSS_LIMIT_MB = 300
BIG_FILE_SIZE = 100 * 1024 * 1024


def _admin_headers(client) -> dict:
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
    from sqlalchemy.pool import NullPool

    from app.database.models import Users
    from app.database.models.users import UsersRoles

    login = f"slow-{os.getpid()}-{secrets.token_hex(4)}"
    password = "admin_password_1"

    async def create():
        engine = create_async_engine(DB_URL, poolclass=NullPool)
        maker = async_sessionmaker(engine, expire_on_commit=False)
        try:
            async with maker() as session, session.begin():
                session.add(Users(login=login,
                                  hashed_password=hash_password(password),
                                  role=UsersRoles.ADMIN.value))
        finally:
            await engine.dispose()

    import asyncio
    asyncio.run(create())

    response = client.post("/auth/login",
                           data={"username": login, "password": password})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _make_csv(path: Path, rows: int) -> None:
    with open(path, "w", encoding="utf-8") as f:
        f.write("Наименование;Тип;Инвентарный номер;Статус\n")
        for i in range(rows):
            f.write(f"Сервер {i};Сервер;ИНВ-{i};в эксплуатации\n")


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        yield test_client


def test_reconciliation_20k_under_15s_and_health_fast(client, tmp_path):
    headers = _admin_headers(client)

    response = client.post("/sources/", json={"name": f"slow-{secrets.token_hex(4)}"},
                           headers=headers)
    assert response.status_code == 201, response.text
    source_id = response.json()["id"]

    csv_path = tmp_path / "bulk_20k.csv"
    _make_csv(csv_path, ROWS_20K)

    response = client.post(
        "/imports/",
        files={"file": ("bulk_20k.csv", csv_path.read_bytes(), "text/csv")},
        data={"source_id": str(source_id)},
        headers=headers)
    assert response.status_code == 201, response.text
    batch_id = response.json()["batch_id"]

    started = time.perf_counter()
    response = client.post("/reconciliations/", json={"batch_ids": [batch_id]},
                           headers=headers)
    assert response.status_code == 202, response.text
    run_id = response.json()["run_id"]

    max_health_latency = 0.0
    status_value = "pending"
    while status_value in {"pending", "running"}:
        health_started = time.perf_counter()
        health = client.get("/health")
        max_health_latency = max(max_health_latency,
                                 time.perf_counter() - health_started)
        assert health.status_code == 200

        status_response = client.get(f"/reconciliations/{run_id}/status",
                                     headers=headers)
        assert status_response.status_code == 200, status_response.text
        status_value = status_response.json()["status"]
        if time.perf_counter() - started > RUN_TIME_LIMIT * 4:
            break

    elapsed = time.perf_counter() - started
    assert status_value == "done", f"сверка завершилась со статусом {status_value}"
    assert elapsed < RUN_TIME_LIMIT, f"сверка 20k записей: {elapsed:.1f} с"
    assert max_health_latency < HEALTH_LATENCY_LIMIT, \
        f"/health во время сверки: {max_health_latency * 1000:.0f} мс"

    print(f"\nсверка {ROWS_20K} записей: {elapsed:.1f} с, "
          f"max /health: {max_health_latency * 1000:.0f} мс")


def _make_wide_csv(path: Path, target_size: int) -> int:
    filler = "я" * 2400
    rows = 0
    with open(path, "w", encoding="utf-8") as f:
        f.write("Наименование;Тип;Инвентарный номер;Статус;Комментарий\n")
        while f.tell() < target_size:
            f.write(f"Сервер {rows};Сервер;ИНВ-{rows};в эксплуатации;{filler}\n")
            rows += 1
    return rows


def test_parse_100mb_rss_under_300mb(tmp_path):
    csv_path = tmp_path / "big_100mb.csv"
    rows = _make_wide_csv(csv_path, BIG_FILE_SIZE)
    assert csv_path.stat().st_size >= BIG_FILE_SIZE

    child = Path(__file__).parent / "_rss_parse_child.py"
    result = subprocess.run([sys.executable, str(child), str(csv_path)],
                            capture_output=True, text=True, timeout=600)

    assert result.returncode == 0, result.stderr
    records, peak_rss = (int(line) for line in result.stdout.strip().splitlines())
    assert records == rows

    peak_mb = peak_rss / 1024 / 1024
    print(f"\nфайл 100 МБ, строк: {rows}, пиковый RSS: {peak_mb:.0f} МБ")
    assert peak_mb < RSS_LIMIT_MB, f"RSS {peak_mb:.0f} МБ > {RSS_LIMIT_MB} МБ"
