"""School licenses.

A license key is a small signed record: which school it is for, when it ends, and optionally how
many campuses it covers. The vendor signs keys with a private key that never leaves the vendor's PC
(scripts/license-tool.py); installed copies check the signature with the public key in
license_public_key.py, so a key cannot be edited (say, to move its end date) or made up.

Life of a license, by days past its end date:
  more than 30 days before the end  -> active
  30 days or fewer before the end   -> expiring  (works; a reminder is shown)
  up to GRACE_DAYS after the end    -> grace     (works; a red warning is shown)
  later                             -> expired   (sign-in and all data screens stop; the data is kept)
The key lives in <data dir>/license.key. A per-school installer drops its key in as
<data dir>/license-bundled.key, which the program takes in when it starts (adopt_bundled). Checking only happens where settings.license_required is on,
which the installed (packaged) program always turns on; development and tests run without a key.
"""
from __future__ import annotations

import base64
import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from app.core import ed25519
from app.core.config import get_settings

PREFIX = "SMS1"
WARN_DAYS = 30
GRACE_DAYS = 7
USABLE = {"active", "expiring", "grace"}


class LicenseError(ValueError):
    pass


@dataclass(frozen=True)
class LicenseInfo:
    id: str
    school: str
    expires: date | None  # None = lifetime
    campuses: int | None  # None = any number
    issued: date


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
        )
    except Exception:
        raise LicenseError("The license key could not be read.") from None


def state_of(info: LicenseInfo, today: date | None = None) -> tuple[str, int | None]:
    """(state, days until the end date; negative once past it)."""
    if info.expires is None:
        return "active", None
    days = (info.expires - (today or date.today())).days
    if days < -GRACE_DAYS:
        return "expired", days
    if days < 0:
        return "grace", days
    if days <= WARN_DAYS:
        return "expiring", days
    return "active", days


def key_path() -> Path:
    return get_settings().data_dir / "license.key"


_cache: dict = {"stamp": None, "value": None}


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
            state, days = state_of(info, today)
            value = {
                "state": state,
                "license_id": info.id,
                "school": info.school,
                "expires": info.expires.isoformat() if info.expires else None,
                "days_left": days,
                "campuses": info.campuses,
                "grace_days": GRACE_DAYS,
            }
    _cache.update(stamp=stamp, value=value)
    return value


def usable(today: date | None = None) -> bool:
    return not get_settings().license_required or current(today)["state"] in USABLE


def install(key: str) -> LicenseInfo:
    info = decode(key)
    state, _ = state_of(info)
    if state == "expired":
        raise LicenseError(f"This license ended on {info.expires:%d %b %Y}. Ask your supplier for a renewal key.")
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
        new_end = date.max if new.expires is None else new.expires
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
