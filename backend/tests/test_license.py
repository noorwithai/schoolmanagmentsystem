"""License keys: signing, reading, life cycle, and the server refusing work without a usable key."""
from __future__ import annotations

import os
from datetime import date, timedelta

import pytest

from app.core import ed25519
from app.core import license as lic
from app.core.config import get_settings

SECRET = bytes(range(32))  # a test-only signing key; the real one lives with the vendor
PUBLIC = ed25519.public_key(SECRET)


def make_key(expires: date | None = None, school: str = "Test School", campuses: int | None = None) -> str:
    p = {"id": "T-0001", "school": school, "issued": date.today().isoformat()}
    if expires:
        p["expires"] = expires.isoformat()
    if campuses:
        p["campuses"] = campuses
    return lic.encode(p, SECRET)


@pytest.fixture()
def licensing(monkeypatch, tmp_path):
    """Turn checking on, trust the test signing key, and keep the key file in a temp folder."""
    monkeypatch.setattr(lic, "_public_key", lambda: PUBLIC)
    monkeypatch.setattr(lic, "key_path", lambda: tmp_path / "license.key")
    monkeypatch.setattr(get_settings(), "license_required", True)
    lic._cache.update(stamp=None, value=None)
    yield tmp_path
    lic._cache.update(stamp=None, value=None)


def test_round_trip_and_whitespace_tolerance():
    key = make_key(date(2030, 1, 31), campuses=2)
    pasted = key[:40] + "\n  " + key[40:90] + "\r\n" + key[90:]  # as it arrives from e-mail
    info = lic.decode(pasted, PUBLIC)
    assert (info.school, info.expires, info.campuses) == ("Test School", date(2030, 1, 31), 2)


def test_edited_or_foreign_keys_are_rejected():
    key = make_key(date(2030, 1, 31))
    prefix, body, sig = key.split(".")
    forged_body = lic._b64e(lic._b64d(body).replace(b"2030", b"2099"))
    with pytest.raises(lic.LicenseError, match="not valid"):
        lic.decode(f"{prefix}.{forged_body}.{sig}", PUBLIC)
    other = lic.encode({"id": "X", "school": "X", "issued": "2026-01-01"}, os.urandom(32))
    with pytest.raises(lic.LicenseError, match="not valid"):
        lic.decode(other, PUBLIC)
    with pytest.raises(lic.LicenseError, match="not a license key"):
        lic.decode("hello there, this is not a key", PUBLIC)


def test_life_cycle():
    info = lic.decode(make_key(date(2027, 6, 30)), PUBLIC)
    assert lic.state_of(info, date(2027, 1, 1))[0] == "active"
    assert lic.state_of(info, date(2027, 6, 1)) == ("expiring", 29)
    assert lic.state_of(info, date(2027, 7, 3)) == ("grace", -3)
    assert lic.state_of(info, date(2027, 7, 30))[0] == "expired"
    assert lic.state_of(lic.decode(make_key(None), PUBLIC), date(2090, 1, 1)) == ("active", None)


def test_server_requires_a_license(client, admin, licensing):
    # nothing installed: data is refused, the license routes and health check still answer
    r = client.get("/api/v1/students", headers=admin)
    assert r.status_code == 402 and r.json()["code"] == "license_required"
    assert client.get("/api/v1/system/health").status_code == 200
    assert client.get("/api/v1/license").json()["state"] == "missing"

    assert client.post("/api/v1/license", json={"key": "SMS1.garbage.garbage-garbage"}).status_code == 400
    old = make_key(date.today() - timedelta(days=lic.GRACE_DAYS + 5))
    r = client.post("/api/v1/license", json={"key": old})
    assert r.status_code == 400 and "ended" in r.json()["detail"]

    r = client.post("/api/v1/license", json={"key": make_key(date.today() + timedelta(days=400))})
    assert r.status_code == 200 and r.json()["state"] == "active" and r.json()["school"] == "Test School"
    assert client.get("/api/v1/students", headers=admin).status_code == 200


def test_replacing_a_working_license_needs_an_administrator(client, admin, licensing):
    lic.install(make_key(date.today() + timedelta(days=10)))
    assert client.get("/api/v1/license").json()["state"] == "expiring"
    renewal = make_key(date.today() + timedelta(days=375))
    assert client.post("/api/v1/license", json={"key": renewal}).status_code == 401
    r = client.post("/api/v1/license", json={"key": renewal}, headers=admin)
    assert r.status_code == 200 and r.json()["state"] == "active"


def test_grace_then_lockout(client, admin, licensing):
    lic.install(make_key(date.today() - timedelta(days=2)))
    assert client.get("/api/v1/license").json()["state"] == "grace"
    assert client.get("/api/v1/students", headers=admin).status_code == 200
    # the period runs out while installed: work stops, but the data is untouched
    (licensing / "license.key").write_text(make_key(date.today() - timedelta(days=30)), encoding="utf-8")
    assert client.get("/api/v1/students", headers=admin).status_code == 402
    assert client.get("/api/v1/license").json()["state"] == "expired"


def test_campus_limit(client, admin, licensing):
    lic.install(make_key(date.today() + timedelta(days=400), campuses=1))
    r = client.post("/api/v1/campuses", json={"name": "Second Campus", "code": "SEC"}, headers=admin)
    assert r.status_code == 403 and "covers 1 campus" in r.json()["detail"]


def test_built_in_public_key_is_the_vendors():
    from app.core.license_public_key import PUBLIC_KEY_HEX

    assert len(bytes.fromhex(PUBLIC_KEY_HEX)) == 32
