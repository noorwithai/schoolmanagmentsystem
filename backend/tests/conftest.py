"""Test harness: every test session runs against a brand-new database built by the
real Alembic migrations, in a temporary data directory. No real data is used.

Database selection:
- SMS_TEST_DATABASE_URL (environment or backend/.env) -> that PostgreSQL database is wiped
  and rebuilt. Its name must end in "_test" so a real school database is never touched.
- otherwise, or with SMS_TEST_DB=sqlite -> a throwaway SQLite file in the temp directory.
"""
from __future__ import annotations

import os
import shutil
import tempfile
import uuid
from datetime import date
from pathlib import Path

from dotenv import dotenv_values
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

BACKEND = Path(__file__).resolve().parents[1]
_TMP = Path(tempfile.mkdtemp(prefix="sms_test_"))
os.environ["SMS_DATA_DIR"] = str(_TMP)
os.environ["SMS_ENVIRONMENT"] = "test"
os.environ["SMS_SECRET_KEY"] = uuid.uuid4().hex * 2

_pg_url = os.environ.get("SMS_TEST_DATABASE_URL") or dotenv_values(BACKEND / ".env").get("SMS_TEST_DATABASE_URL")
if _pg_url and os.environ.get("SMS_TEST_DB", "").lower() != "sqlite":
    _db_name = make_url(_pg_url).database or ""
    if not _db_name.endswith("_test"):
        raise RuntimeError(f"Refusing to run tests against '{_db_name}': test database name must end in _test")
    _eng = create_engine(_pg_url)
    with _eng.begin() as conn:  # fresh, empty schema owned by the app role
        conn.execute(text("DROP SCHEMA IF EXISTS public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
    _eng.dispose()
    os.environ["SMS_DATABASE_URL"] = _pg_url
    TEST_BACKEND = "postgresql"
else:
    # explicit URL so a PostgreSQL SMS_DATABASE_URL in backend/.env is never used by tests
    os.environ["SMS_DATABASE_URL"] = f"sqlite:///{(_TMP / 'sms.db').as_posix()}"
    TEST_BACKEND = "sqlite"

import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

cfg = Config(str(BACKEND / "alembic.ini"))
cfg.set_main_option("script_location", str(BACKEND / "alembic"))
command.upgrade(cfg, "head")

from app.core.database import SessionLocal  # noqa: E402
from app.core.rate_limit import api_limiter, login_limiter  # noqa: E402
from app.main import app  # noqa: E402

ADMIN_PW = "Admin" + uuid.uuid4().hex[:8] + "9"
TODAY = date.today()
SESSION_START = date(TODAY.year if TODAY.month >= 4 else TODAY.year - 1, 4, 1)


def pytest_report_header(config):
    return f"database backend: {TEST_BACKEND}"


def pytest_sessionfinish(session, exitstatus):
    shutil.rmtree(_TMP, ignore_errors=True)


@pytest.fixture(autouse=True)
def _reset_limits():
    login_limiter.reset()
    api_limiter.reset()
    yield


@pytest.fixture(scope="session")
def client() -> TestClient:
    with TestClient(app) as c:
        r = c.post("/api/v1/system/setup", json={
            "school_name": "Test Valley School", "campus_name": "Main Campus", "campus_code": "MAIN",
            "admin_full_name": "Test Admin", "admin_username": "admin", "admin_password": ADMIN_PW,
            "session_name": f"{SESSION_START.year}-{SESSION_START.year + 1}",
            "session_start": SESSION_START.isoformat(),
            "session_end": date(SESSION_START.year + 1, 3, 31).isoformat()})
        assert r.status_code == 201, r.text
        yield c


def login(client: TestClient, username: str, password: str) -> dict:
    r = client.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture(scope="session")
def admin(client) -> dict:
    return login(client, "admin", ADMIN_PW)


@pytest.fixture()
def db():
    with SessionLocal() as s:
        yield s


class Factory:
    """Helpers that create fictional records through the public API."""

    def __init__(self, client: TestClient, headers: dict):
        self.c = client
        self.h = headers
        self.n = 0

    def classes(self) -> list[dict]:
        return self.c.get("/api/v1/classes", headers=self.h).json()

    def section(self, class_name: str = "Class 3", section: str = "A") -> dict:
        for c in self.classes():
            if c["name"] == class_name:
                for s in c["sections"]:
                    if s["name"] == section:
                        return s
        raise AssertionError(f"{class_name} {section} not found")

    def student(self, section_id: int, **kw) -> dict:
        self.n += 1
        body = {"first_name": f"Test{self.n}", "last_name": "Pupil", "father_name": f"Father {self.n}",
                "date_of_birth": "2016-05-10", "gender": "male", "section_id": section_id,
                "admission_date": SESSION_START.isoformat(), **kw}
        r = self.c.post("/api/v1/students", json=body, headers=self.h)
        assert r.status_code == 201, r.text
        return r.json()

    def user(self, role: str, username: str | None = None) -> tuple[dict, dict]:
        username = username or f"{role}_{uuid.uuid4().hex[:6]}"
        pw = "Pw" + uuid.uuid4().hex[:10] + "1"
        r = self.c.post("/api/v1/users", headers=self.h, json={
            "username": username, "full_name": username.title(), "role_codes": [role], "password": pw})
        assert r.status_code == 201, r.text
        return r.json(), login(self.c, username, pw)


@pytest.fixture()
def make(client, admin) -> Factory:
    return Factory(client, admin)
