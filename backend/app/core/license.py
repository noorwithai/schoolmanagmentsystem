"""School licenses.

A license key is a small signed record: which school it is for, when it ends, and optionally how
many campuses it covers. The vendor signs keys with a private key that never leaves the vendor's PC
(scripts/license-tool.py); installed copies check the signature with the public key in
license_public_key.py, so a key cannot be edited (say, to move its end date) or made up.

Life of a license, by days past its end date:
  more than 30 days before the end  -> active
  30 days or fewer before the end   -> expiring  (works; a reminder is shown)
  up to GRACE_DAYS after the end    -> grace     (works; a red warning is shown; a key may carry its own
                                                 number of grace days, "grace": 0 for none)
  later                             -> expired   (read-only: people can sign in, look and print, but
                                                 nothing can be added, changed or deleted; the data is kept)
Trial keys carry a number of days instead of an end date ("trial_days"): each PC gets that many days
from the day the program first saw the key there, with no grace period, and then turn read-only too. That first day (and the latest
day seen, so turning the clock back gains nothing) is kept in <data dir>/trial.json and, on installed
copies, in the Windows registry, so deleting the data folder and reinstalling does not restart a trial.
The key lives in <data dir>/license.key. A per-school installer drops its key in as
<data dir>/license-bundled.key, which the program takes in when it starts (adopt_bundled). Checking only happens where settings.license_required is on,
which the installed (packaged) program always turns on; development and tests run without a key.
"""
from __future__ import annotations

import base64
import json
import logging
import sys
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

from app.core import ed25519
from app.core.config import get_settings

PREFIX = "SMS1"
WARN_DAYS = 30
GRACE_DAYS = 7
USABLE = {"active", "expiring", "grace"}
READ_ONLY = {"expired"}  # a genuine key that has ended: the data can still be seen, not changed
TRIAL_WARN_DAYS = 7
REGISTRY_KEY = r"SOFTWARE\SunlightSMS\Trials"

log = logging.getLogger("sms.license")


class LicenseError(ValueError):
    pass


@dataclass(frozen=True)
class LicenseInfo:
    id: str
    school: str
    expires: date | None  # None = lifetime
    campuses: int | None  # None = any number
    issued: date
    trial_days: int | None = None  # a trial: this many days from the first start on each PC
    grace: int | None = None  # days of grace after the end; None = the standard GRACE_DAYS

    @property
    def grace_days(self) -> int:
        if self.trial_days:
            return 0
        return GRACE_DAYS if self.grace is None else self.grace


def _b64e(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _b64d(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _payload_bytes(payload: dict) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def encode(payload: dict, secret: bytes) -> str:
    """Vendor side: sign a payload into a key string."""
    body = _payload_bytes(payload)
    return f"{PREFIX}.{_b64e(body)}.{_b64e(ed25519.sign(secret, body))}"


def _public_key() -> bytes:
    from app.core.license_public_key import PUBLIC_KEY_HEX

    return bytes.fromhex(PUBLIC_KEY_HEX)


def decode(key: str, public_key: bytes | None = None) -> LicenseInfo:
    """Check a key's signature and read it. Raises LicenseError with a message fit to show."""
    key = "".join(key.split())  # keys pasted from e-mail or WhatsApp often pick up line breaks
    parts = key.split(".")
    if len(parts) != 3 or parts[0] != PREFIX:
        raise LicenseError("This is not a license key for this program. Copy the whole key you received.")
    try:
        body, sig = _b64d(parts[1]), _b64d(parts[2])
    except Exception:
        raise LicenseError("The license key is damaged. Copy it again, without changes.") from None
    if not ed25519.verify(public_key or _public_key(), body, sig):
        raise LicenseError("The license key is not valid. It may have been changed or typed wrongly.")
    try:
        p = json.loads(body)
        return LicenseInfo(
            id=str(p["id"]),
            school=str(p["school"]),
            expires=date.fromisoformat(p["expires"]) if p.get("expires") else None,
            campuses=int(p["campuses"]) if p.get("campuses") else None,
            issued=date.fromisoformat(p["issued"]),
            trial_days=int(p["trial_days"]) if p.get("trial_days") else None,
            grace=int(p["grace"]) if p.get("grace") is not None else None,
        )
    except Exception:
        raise LicenseError("The license key could not be read.") from None


def state_of(info: LicenseInfo, today: date | None = None, trial_start: date | None = None) -> tuple[str, int | None]:
    """(state, days until the end date; negative once past it).

    A trial counts from `trial_start` (default: today, i.e. a trial not started yet) and has no grace.
    """
    today = today or date.today()
    if info.trial_days:
        days = ((trial_start or today) + timedelta(days=info.trial_days) - today).days
        if days <= 0:
            return "expired", days
        return ("expiring" if days <= TRIAL_WARN_DAYS else "active"), days
    if info.expires is None:
        return "active", None
    days = (info.expires - today).days
    if days < -info.grace_days:
        return "expired", days
    if days < 0:
        return "grace", days
    if days <= WARN_DAYS:
        return "expiring", days
    return "active", days


def key_path() -> Path:
    return get_settings().data_dir / "license.key"


_cache: dict = {"stamp": None, "value": None}


# ---------------------------------------------------------------- trial start records
def _trial_file() -> Path:
    return key_path().parent / "trial.json"


def _use_registry() -> bool:
    # only the installed program (runs as SYSTEM, may write HKLM); never development or tests
    return sys.platform == "win32" and get_settings().environment == "production"


def _read_marks(license_id: str) -> list[dict]:
    marks = []
    try:
        mark = json.loads(_trial_file().read_text(encoding="utf-8")).get(license_id)
        if mark:
            marks.append(mark)
    except (OSError, ValueError):
        pass
    if _use_registry():
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, REGISTRY_KEY) as k:
                marks.append(json.loads(winreg.QueryValueEx(k, license_id)[0]))
        except (OSError, ValueError):
            pass
    return marks


def _write_marks(license_id: str, mark: dict) -> None:
    f = _trial_file()
    try:
        data = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    except (OSError, ValueError):
        data = {}
    data[license_id] = mark
    try:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(data, indent=2), encoding="utf-8")
    except OSError:
        log.warning("Could not record the trial start in %s", f)
    if _use_registry():
        try:
            import winreg

            with winreg.CreateKeyEx(winreg.HKEY_LOCAL_MACHINE, REGISTRY_KEY, 0, winreg.KEY_SET_VALUE) as k:
                winreg.SetValueEx(k, license_id, 0, winreg.REG_SZ, json.dumps(mark))
        except OSError:
            log.warning("Could not record the trial start in the registry")


def trial_dates(license_id: str, today: date | None = None, record: bool = True) -> tuple[date, date]:
    """(first day, effective today) of a trial on this PC; records them unless record=False.

    The earliest start and the latest day seen win across the file and the registry, so neither
    deleting one of them nor turning the clock back extends a trial.
    """
    today = today or date.today()
    marks = _read_marks(license_id)
    starts, seen = [], [today]
    for m in marks:
        try:
            starts.append(date.fromisoformat(m["start"]))
            seen.append(date.fromisoformat(m["seen"]))
        except (KeyError, TypeError, ValueError):
            continue
    start, latest = min(starts) if starts else today, max(seen)
    if record and (len(marks) == 0 or any(m.get("start") != start.isoformat() or m.get("seen") != latest.isoformat()
                                         for m in marks) or (_use_registry() and len(marks) < 2)):
        _write_marks(license_id, {"start": start.isoformat(), "seen": latest.isoformat()})
    return start, latest


def _state(info: LicenseInfo, today: date | None, record: bool = True) -> tuple[str, int | None, date | None]:
    """state_of for a key installed here: trials count from their recorded start. Also returns the end."""
    if info.trial_days:
        start, eff = trial_dates(info.id, today, record=record)
        state, days = state_of(info, eff, start)
        return state, days, start + timedelta(days=info.trial_days)
    state, days = state_of(info, today)
    return state, days, info.expires


def current(today: date | None = None) -> dict:
    """Status of the installed key, for the API and the request check. Cached per file version and day."""
    path = key_path()
    try:
        mtime = path.stat().st_mtime_ns
    except FileNotFoundError:
        mtime = None
    stamp = (str(path), mtime, today or date.today())
    if _cache["stamp"] == stamp:
        return _cache["value"]
    if mtime is None:
        value = {"state": "missing"}
    else:
        try:
            info = decode(path.read_text(encoding="utf-8"))
        except LicenseError as e:
            value = {"state": "invalid", "message": str(e)}
        else:
            state, days, end = _state(info, today)
            value = {
                "state": state,
                "license_id": info.id,
                "school": info.school,
                "expires": end.isoformat() if end else None,
                "days_left": days,
                "campuses": info.campuses,
                "grace_days": info.grace_days,
                "trial": bool(info.trial_days),
                "trial_days": info.trial_days,
            }
    _cache.update(stamp=stamp, value=value)
    return value


def usable(today: date | None = None) -> bool:
    """Work can be saved."""
    return not get_settings().license_required or current(today)["state"] in USABLE


def readable(today: date | None = None) -> bool:
    """The data can at least be looked at (an ended license is read-only, a missing one shows nothing)."""
    return not get_settings().license_required or current(today)["state"] in USABLE | READ_ONLY


def install(key: str) -> LicenseInfo:
    info = decode(key)
    state, _, end = _state(info, None, record=False)
    if state == "expired":
        if info.trial_days:
            raise LicenseError(f"The trial on this computer ended on {end:%d %b %Y}. "
                               "Ask your supplier for a license key.")
        raise LicenseError(f"This license ended on {info.expires:%d %b %Y}. Ask your supplier for a renewal key.")
    if info.trial_days:
        trial_dates(info.id)  # the trial starts now on this PC (or keeps its earlier start)
    path = key_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(key.split()) + "\n", encoding="utf-8")
    _cache.update(stamp=None, value=None)
    return info


def bundled_path() -> Path:
    return get_settings().data_dir / "license-bundled.key"


def adopt_bundled() -> str | None:
    """Take in a key that a per-school installer placed next to the data (license-bundled.key).

    It replaces the installed key only when that one is missing or not usable, or when the new key runs
    longer, so re-running an old installer never shortens a license that was renewed since. The file
    is removed either way. Returns what happened, for the log, or None when there was nothing to do.
    """
    path = bundled_path()
    if not path.exists():
        return None
    try:
        key = path.read_text(encoding="utf-8")
        path.unlink()
        new = decode(key)
    except (OSError, LicenseError) as e:
        path.unlink(missing_ok=True)
        return f"Bundled license key ignored: {e}"
    cur = current()
    if cur["state"] in USABLE:
        old_end = date.max if cur.get("expires") is None else date.fromisoformat(cur["expires"])
        _, _, end = _state(new, None, record=False)
        new_end = date.max if end is None else end
        if new_end <= old_end:
            return f"Bundled license {new.id} not used: the installed license {cur.get('license_id')} runs as long or longer"
    try:
        install(key)
    except LicenseError as e:
        return f"Bundled license key ignored: {e}"
    return f"Installed bundled license {new.id} for {new.school}"


def campus_limit() -> int | None:
    if not get_settings().license_required:
        return None
    return current().get("campuses")
