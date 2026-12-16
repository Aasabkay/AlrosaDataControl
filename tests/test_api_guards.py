import asyncio
import os
import secrets
from datetime import date, datetime

import pytest
from fastapi.testclient import TestClient

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.api import rate_limit
from app.api.endpoints import auth as auth_endpoints
from app.api.endpoints.reconciliations import _parse_period
from app.api.helpers import hash_password
from app.config import DB_URL, LOGIN_MAX_ATTEMPTS
from app.database.models import Users
from app.database.models.users import UsersRoles
from app.database.repositories.imports import _clip
from app.main import app
from app.pipeline.report import sanitize_cell


@pytest.fixture(autouse=True)
def clean_rate_limit():
    rate_limit._attempts.clear()
    yield
    rate_limit._attempts.clear()


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        yield test_client


def test_rate_limit_blocks_after_max_failures():
    login = "user-1"
    for _ in range(LOGIN_MAX_ATTEMPTS):
        assert not rate_limit.is_blocked(login)
        rate_limit.register_failure(login)

    assert rate_limit.is_blocked(login)
    assert 0 < rate_limit.retry_after(login) <= rate_limit.LOGIN_WINDOW_SECONDS


def test_rate_limit_reset_unblocks():
    rate_limit.register_failure("user-2",)
    rate_limit.register_failure("user-2")
    rate_limit.register_failure("user-2")
    rate_limit.reset("user-2")

    assert not rate_limit.is_blocked("user-2")


def test_login_returns_429_when_blocked(client):
    login = "blocked-user"
    for _ in range(LOGIN_MAX_ATTEMPTS):
        rate_limit.register_failure(login)

    response = client.post("/auth/login", data={"username": login, "password": "secret123"})

    assert response.status_code == 429
    assert "Retry-After" in response.headers


def test_login_rejects_blank_password(client):
    response = client.post("/auth/login", data={"username": "user", "password": "   "})

    assert response.status_code == 422


def test_register_forbidden_when_self_registration_disabled(client, monkeypatch):
    monkeypatch.setattr(auth_endpoints, "ALLOW_SELF_REGISTRATION", False)

    response = client.post("/auth/register", json={"login": "newbie", "password": "secret123"})

    assert response.status_code == 403


def test_register_rejects_short_password(client):
    response = client.post("/auth/register", json={"login": "newbie", "password": "short"})

    assert response.status_code == 422


def test_register_rejects_login_with_spaces(client):
    response = client.post("/auth/register", json={"login": "new bie", "password": "secret123"})

    assert response.status_code == 422


def test_imports_log_returns_404_for_unknown_batch():
    from app.api.helpers import get_current_user
    from app.database.session import get_session

    app.dependency_overrides[get_session] = _fake_session
    app.dependency_overrides[get_current_user] = lambda: None

    try:
        with TestClient(app) as test_client:
            response = test_client.get("/imports/987654321/log")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 404


async def _fake_session():
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from app.config import DB_URL

    engine = create_async_engine(DB_URL)
    maker = async_sessionmaker(engine, expire_on_commit=False)
    async with maker() as session:
        yield session
    await engine.dispose()


@pytest.mark.parametrize(
    "value,expected",
    [
        ("01.02.2024", date(2024, 2, 1)),
        ("2024-02-01", date(2024, 2, 1)),
        (None, None),
        ("", None),
    ],
)
def test_parse_period(value, expected):
    assert _parse_period(value) == expected


def test_parse_period_rejects_garbage():
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as error:
        _parse_period("не дата")

    assert error.value.status_code == 422

    for bad in ("1.1.26", "31.02.2026"):
        with pytest.raises(HTTPException) as short_year:
            _parse_period(bad)
        assert short_year.value.status_code == 422


def test_sanitize_cell_keeps_formula_text():
    assert sanitize_cell("=SUM(A1)") == "=SUM(A1)"
    assert sanitize_cell("+7") == "+7"
    assert sanitize_cell("-5") == "-5"
    assert sanitize_cell("@cmd") == "@cmd"


def test_xlsx_stores_formula_like_text_as_string(tmp_path):
    import zipfile

    from openpyxl import Workbook, load_workbook

    from app.pipeline.report import _append

    workbook = Workbook()
    sheet = workbook.active
    _append(sheet, ["=SUM(A1)", "+7", "-5", "@cmd"])
    path = tmp_path / "formula.xlsx"
    workbook.save(path)

    with zipfile.ZipFile(path) as archive:
        xml = archive.read("xl/worksheets/sheet1.xml").decode("utf-8")
    assert "<f>" not in xml

    loaded = load_workbook(path).active
    assert loaded["A1"].value == "=SUM(A1)"
    assert loaded["A1"].data_type == "s"


def test_sanitize_cell_strips_control_chars():
    assert sanitize_cell("ПК\x00\x08-01") == "ПК-01"
    assert sanitize_cell("строка\nвторая") == "строка\nвторая"


def test_sanitize_cell_passes_other_types():
    assert sanitize_cell(None) == ""
    assert sanitize_cell(12) == 12
    assert sanitize_cell(1.5) == 1.5


def test_sanitize_cell_truncates_long_values():
    assert len(sanitize_cell("x" * 40000)) == 32767


def test_clip_truncates_to_column_limit():
    assert _clip("x" * 400, 50) == "x" * 50
    assert _clip(None, 50) is None
    assert _clip("ok", 50) == "ok"


def test_datetime_helpers_are_available():
    assert isinstance(datetime.now(), datetime)


def test_login_rejects_too_long_credentials(client):
    response = client.post(
        "/auth/login",
        data={"username": "u" * 201, "password": "p" * 101},
    )

    assert response.status_code == 422

    boundary = client.post(
        "/auth/login",
        data={"username": "z" * 200, "password": "q" * 100},
    )
    assert boundary.status_code == 401


def test_register_rejects_too_long_login(client, monkeypatch):
    monkeypatch.setattr(auth_endpoints, "ALLOW_SELF_REGISTRATION", True)

    response = client.post(
        "/auth/register",
        json={"login": "u" * 201, "password": "secret123"},
    )

    assert response.status_code == 422


def test_register_rejects_too_long_password(client, monkeypatch):
    monkeypatch.setattr(auth_endpoints, "ALLOW_SELF_REGISTRATION", True)

    response = client.post(
        "/auth/register",
        json={"login": "long-pass-user", "password": "p" * 101},
    )

    assert response.status_code == 422


def test_register_accepts_boundary_lengths(client, monkeypatch):
    monkeypatch.setattr(auth_endpoints, "ALLOW_SELF_REGISTRATION", True)

    response = client.post(
        "/auth/register",
        json={"login": "r" * 200, "password": "s" * 100},
    )

    assert response.status_code in (201, 409), response.text


def test_rate_limit_sweeps_expired_keys(monkeypatch):
    rate_limit._attempts.clear()
    moment = {"value": 1000.0}
    monkeypatch.setattr(rate_limit, "_now", lambda: moment["value"])

    for index in range(50):
        rate_limit.register_failure(f"stale-{index}")

    moment["value"] += rate_limit.LOGIN_WINDOW_SECONDS + 1
    for index in range(rate_limit._SWEEP_EVERY):
        rate_limit.register_failure(f"fresh-{index}")

    assert all(not key.startswith("stale-") for key in rate_limit._attempts)
    assert len(rate_limit._attempts) == rate_limit._SWEEP_EVERY


def _headers_for_role(client, role):
    login_name = f"guard-{role}-{os.getpid()}-{secrets.token_hex(4)}"
    password = "guard_password_1"

    async def create_user():
        engine = create_async_engine(DB_URL, poolclass=NullPool)
        maker = async_sessionmaker(engine, expire_on_commit=False)
        try:
            async with maker() as session, session.begin():
                session.add(Users(login=login_name,
                                  hashed_password=hash_password(password),
                                  role=role))
        finally:
            await engine.dispose()

    asyncio.run(create_user())
    token = client.post("/auth/login",
                        data={"username": login_name, "password": password}).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def _auth_headers(client):
    return _headers_for_role(client, UsersRoles.ADMIN.value)


def test_plain_user_can_read_data_but_not_write(client):
    headers = _headers_for_role(client, UsersRoles.USER.value)

    for path in ("/sources/", "/imports/", "/reconciliations/"):
        response = client.get(path, headers=headers)
        assert response.status_code == 200, path

    response = client.get("/reconciliations/1/issues/page", headers=headers)
    assert response.status_code in {200, 404, 409}

    for path in ("/users/", "/rules/formats"):
        response = client.get(path, headers=headers)
        assert response.status_code == 403, path

    writes = [
        ("post", "/sources/", {"json": {"name": f"user-src-{secrets.token_hex(4)}"}}),
        ("put", "/sources/1", {"json": {"name": "user-rename"}}),
        ("delete", "/sources/1", {}),
        ("post", "/reconciliations/", {"json": {"batch_ids": [1]}}),
        ("put", "/rules/formats", {"json": {"formats": {"inventory": "x"}}}),
    ]
    for method, path, kwargs in writes:
        response = getattr(client, method)(path, headers=headers, **kwargs)
        assert response.status_code == 403, path


def test_page_limit_out_of_bounds(client):
    headers = _auth_headers(client)

    response = client.get("/reconciliations/1/issues/page",
                          params={"limit": 5000}, headers=headers)

    assert response.status_code == 422


def test_report_rejects_unknown_format(client):
    headers = _auth_headers(client)

    response = client.get("/reconciliations/1/report",
                          params={"format": "pdf"}, headers=headers)

    assert response.status_code == 422


def test_missing_run_returns_404(client):
    headers = _auth_headers(client)

    response = client.get("/reconciliations/999999/summary", headers=headers)

    assert response.status_code == 404


def test_validate_config_rejects_short_and_placeholder_secrets(monkeypatch):
    import app.config as config

    for bad in ("x" * 31, "change_me_local_secret_0123456789",
                "change_me_generate_a_random_64_hex_string"):
        monkeypatch.setattr(config, "JWT_SECRET", bad)
        with pytest.raises(RuntimeError):
            config.validate_config()

    monkeypatch.setattr(config, "JWT_SECRET", "x" * 32)
    config.validate_config()
