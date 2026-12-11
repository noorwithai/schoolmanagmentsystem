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


def make_key(expires: date | None = None, school: str = "Test School", campuses: int | None = None,
             grace: int | None = None) -> str:
    p = {"id": "T-0001", "school": school, "issued": date.today().isoformat()}
    if grace is not None:
        p["grace"] = grace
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


def test_grace_then_read_only(client, admin, licensing):
    lic.install(make_key(date.today() + timedelta(days=200)))
    pw = "Ro" + os.urandom(5).hex() + "9"
    r = client.post("/api/v1/users", headers=admin, json={
        "username": "readonly_check", "full_name": "Read Only", "role_codes": ["principal"], "password": pw})
    assert r.status_code == 201, r.text

    (licensing / "license.key").write_text(make_key(date.today() - timedelta(days=2)), encoding="utf-8")
    assert client.get("/api/v1/license").json()["state"] == "grace"
    assert client.get("/api/v1/students", headers=admin).status_code == 200
    # the period runs out while installed: the system turns read-only and the data is untouched
    (licensing / "license.key").write_text(make_key(date.today() - timedelta(days=30)), encoding="utf-8")
    assert client.get("/api/v1/license").json()["state"] == "expired"
    assert client.get("/api/v1/students", headers=admin).status_code == 200  # looking still works
    r = client.post("/api/v1/classes", headers=admin, json={})
    assert r.status_code == 402 and r.json()["code"] == "license_read_only"  # saving does not
    assert client.delete("/api/v1/users/1", headers=admin).status_code == 402
    # people can still sign in to look, and a renewal key can still be entered
    client.post("/api/v1/auth/login", json={"username": "readonly_check", "password": pw}).raise_for_status()
    r = client.post("/api/v1/license", json={"key": make_key(date.today() + timedelta(days=365))}, headers=admin)
    assert r.status_code == 200 and r.json()["state"] == "active"
    assert client.post("/api/v1/classes", headers=admin, json={}).status_code == 422  # saving is checked again


def test_key_without_grace_turns_read_only_the_day_after_it_ends():
    end = date(2027, 1, 11)
    info = lic.decode(make_key(end, grace=0), PUBLIC)
    assert info.grace_days == 0
    assert lic.state_of(info, end)[0] == "expiring"  # still works on its last day
    assert lic.state_of(info, end + timedelta(days=1))[0] == "expired"  # read-only the next day
    standard = lic.decode(make_key(end), PUBLIC)
    assert standard.grace_days == lic.GRACE_DAYS
    assert lic.state_of(standard, end + timedelta(days=1))[0] == "grace"


def test_unlicensed_copy_shows_nothing(client, admin, licensing):
    (licensing / "license.key").write_text("SMS1.garbage.garbage-garbage", encoding="utf-8")
    r = client.get("/api/v1/students", headers=admin)
    assert r.status_code == 402 and r.json()["code"] == "license_required"


def test_campus_limit(client, admin, licensing):
    lic.install(make_key(date.today() + timedelta(days=400), campuses=1))
    r = client.post("/api/v1/campuses", json={"name": "Second Campus", "code": "SEC"}, headers=admin)
    assert r.status_code == 403 and "covers 1 campus" in r.json()["detail"]


def test_built_in_public_key_is_the_vendors():
    from app.core.license_public_key import PUBLIC_KEY_HEX

    assert len(bytes.fromhex(PUBLIC_KEY_HEX)) == 32


@pytest.fixture()
def bundled(licensing, monkeypatch):
    """The file a per-school installer drops beside the data."""
    f = licensing / "license-bundled.key"
    monkeypatch.setattr(lic, "bundled_path", lambda: f)
    return f


def _installed() -> str | None:
    lic._cache.update(stamp=None, value=None)
    return lic.current().get("license_id")


def _key(id_: str, expires: date | None) -> str:
    p = {"id": id_, "school": "Bundled School", "issued": date.today().isoformat()}
    if expires:
        p["expires"] = expires.isoformat()
    return lic.encode(p, SECRET)


def test_installer_key_is_taken_in_on_first_start(bundled):
    assert lic.adopt_bundled() is None  # nothing bundled: nothing to do
    bundled.write_text(_key("B-1", date.today() + timedelta(days=365)), encoding="utf-8")
    assert "Installed bundled license B-1" in lic.adopt_bundled()
    assert _installed() == "B-1" and not bundled.exists()


def test_older_installer_never_shortens_a_renewed_license(bundled):
    lic.install(_key("RENEWED", date.today() + timedelta(days=700)))
    bundled.write_text(_key("OLD", date.today() + timedelta(days=200)), encoding="utf-8")
    assert "not used" in lic.adopt_bundled()
    assert _installed() == "RENEWED" and not bundled.exists()
    # a longer one (a renewal sent as a new installer) does replace it
    bundled.write_text(_key("LONGER", None), encoding="utf-8")
    lic.adopt_bundled()
    assert _installed() == "LONGER"


def test_bad_or_expired_bundled_keys_are_ignored(bundled):
    lic.install(_key("GOOD", date.today() + timedelta(days=100)))
    bundled.write_text("SMS1.garbage.key", encoding="utf-8")
    assert "ignored" in lic.adopt_bundled()
    bundled.write_text(_key("ENDED", date.today() - timedelta(days=60)), encoding="utf-8")
    lic._cache.update(stamp=None, value=None)
    (licensing_dir := bundled.parent / "license.key").unlink()  # no usable key installed either
    assert "ignored" in lic.adopt_bundled()
    assert _installed() is None and not bundled.exists() and not licensing_dir.exists()


def _trial_key(days: int = 30, id_: str = "T-1") -> str:
    return lic.encode({"id": id_, "school": "Trial version", "issued": date.today().isoformat(),
                       "trial_days": days}, SECRET)


def _status(today: date) -> dict:
    lic._cache.update(stamp=None, value=None)
    return lic.current(today)


def test_trial_counts_from_first_start_and_has_no_grace(licensing):
    start = date.today()
    lic.install(_trial_key(30))
    s = _status(start)
    assert (s["state"], s["days_left"], s["trial"], s["grace_days"]) == ("active", 30, True, 0)
    assert s["expires"] == (start + timedelta(days=30)).isoformat()
    assert _status(start + timedelta(days=25))["state"] == "expiring"
    last = _status(start + timedelta(days=29))
    assert (last["state"], last["days_left"]) == ("expiring", 1)  # the 30th day still works
    assert _status(start + timedelta(days=30))["state"] == "expired"  # then it stops: no grace
    assert not lic.usable(start + timedelta(days=30))


def test_trial_cannot_be_restarted_by_reinstalling_or_clock(licensing):
    start = date.today()
    lic.install(_trial_key(30))
    _status(start + timedelta(days=31))  # seen on day 31: the trial is over
    # turning the clock back to the first day does not bring it back
    assert _status(start)["state"] == "expired"
    # the license file deleted and the same trial key entered again: still over
    lic.key_path().unlink()
    with pytest.raises(lic.LicenseError, match="trial on this computer ended"):
        lic.install(_trial_key(30))
    # a real license key works at any time
    lic.install(make_key(date.today() + timedelta(days=365), school="Bought School"))
    s = _status(date.today())
    assert s["state"] == "active" and not s["trial"] and s["school"] == "Bought School"


def test_trial_installer_does_not_override_a_bought_license(bundled):
    lic.install(make_key(date.today() + timedelta(days=365)))
    bundled.write_text(_trial_key(30), encoding="utf-8")
    assert "not used" in lic.adopt_bundled()
    assert not _status(date.today())["trial"]


def test_trial_from_installer_starts_on_first_start(bundled):
    bundled.write_text(_trial_key(14, "T-9"), encoding="utf-8")
    assert "Installed bundled license T-9" in lic.adopt_bundled()
    s = _status(date.today())
    assert s["trial"] and s["days_left"] == 14
    # the same trial installer run again later keeps the original start
    bundled.write_text(_trial_key(14, "T-9"), encoding="utf-8")
    lic.adopt_bundled()
    assert _status(date.today() + timedelta(days=10))["days_left"] == 4
