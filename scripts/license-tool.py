"""Issue license keys for the schools you sell to.  (Vendor tool: never give this folder to a school.)

    python scripts/license-tool.py issue --school "Al-Noor Grammar School" --expires 2027-12-31
    python scripts/license-tool.py issue --school "City School" --years 1 --campuses 2
    python scripts/license-tool.py check SMS1.xxxx.yyyy
    python scripts/license-tool.py list

To give a school an installer with its key already inside, use scripts/build-school-installer.ps1.

The private key in license-vendor/private.key is what makes keys genuine. Keep it secret and keep a
backup somewhere safe (a USB stick in a drawer, a password manager): anyone who has it can make
keys, and if it is lost you cannot issue new keys for copies already installed. Every key issued is
logged in license-vendor/issued.csv.

`init` creates the key pair once and writes the matching public key into the program
(backend/app/core/license_public_key.py); rebuild the installer after running it.
"""
from __future__ import annotations

import argparse
import csv
import os
import sys
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.core import ed25519  # noqa: E402
from app.core import license as lic  # noqa: E402

VENDOR = Path(os.environ.get("SMS_LICENSE_VENDOR_DIR", ROOT / "license-vendor"))
PRIVATE = VENDOR / "private.key"
LOG = VENDOR / "issued.csv"
PUBLIC_PY = ROOT / "backend" / "app" / "core" / "license_public_key.py"


def load_secret() -> bytes:
    if not PRIVATE.exists():
        sys.exit(f"No private key at {PRIVATE}. Run `init` first (once), or restore your backup there.")
    return bytes.fromhex(PRIVATE.read_text(encoding="utf-8").strip())


def cmd_init(_a) -> None:
    if PRIVATE.exists():
        sys.exit(f"A private key already exists at {PRIVATE}; refusing to replace it "
                 "(keys already sold would stop matching new builds).")
    VENDOR.mkdir(parents=True, exist_ok=True)
    secret = os.urandom(32)
    PRIVATE.write_text(secret.hex() + "\n", encoding="utf-8")
    pub = ed25519.public_key(secret).hex()
    PUBLIC_PY.write_text(
        '"""Public half of the vendor\'s license signing key (scripts/license-tool.py init).\n\n'
        "Installed copies use it to check license keys. It cannot be used to make keys.\n"
        '"""\n\n'
        f'PUBLIC_KEY_HEX = "{pub}"\n',
        encoding="utf-8",
    )
    print(f"Private key written to {PRIVATE}  -- BACK IT UP and keep it secret.")
    print(f"Public key written to {PUBLIC_PY.relative_to(ROOT)}  -- rebuild the installer.")


def next_id() -> str:
    year = date.today().year
    n = 0
    if LOG.exists():
        with LOG.open(encoding="utf-8") as f:
            n = sum(1 for r in csv.DictReader(f) if r["id"].startswith(f"L{year}-"))
    return f"L{year}-{n + 1:04d}"


def cmd_issue(a) -> None:
    secret = load_secret()
    if a.lifetime:
        expires = None
    elif a.expires:
        expires = date.fromisoformat(a.expires)
    else:
        t = date.today()
        try:
            expires = t.replace(year=t.year + a.years)
        except ValueError:  # 29 February
            expires = t.replace(year=t.year + a.years, day=28)
    payload = {
        "id": a.id or next_id(),
        "school": a.school.strip(),
        "issued": date.today().isoformat(),
        "expires": expires.isoformat() if expires else None,
        "campuses": a.campuses or None,
    }
    key = lic.encode({k: v for k, v in payload.items() if v is not None}, secret)
    lic.decode(key, ed25519.public_key(secret))  # sanity: the key reads back
    new = not LOG.exists()
    VENDOR.mkdir(parents=True, exist_ok=True)
    with LOG.open("a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["id", "school", "issued", "expires", "campuses", "note", "created_at", "key"])
        w.writerow([payload["id"], payload["school"], payload["issued"], payload["expires"] or "lifetime",
                    payload["campuses"] or "any", a.note or "", datetime.now().isoformat(timespec="seconds"), key])
    print(f"License {payload['id']} for {payload['school']}, "
          f"{'lifetime' if not expires else 'valid until ' + expires.isoformat()}"
          f"{'' if not a.campuses else f', {a.campuses} campus(es)'}\n")
    print(key)
    if a.key_file:
        Path(a.key_file).parent.mkdir(parents=True, exist_ok=True)
        Path(a.key_file).write_text(key + "\n", encoding="utf-8")


def cmd_check(a) -> None:
    secret = load_secret()
    try:
        info = lic.decode(a.key, ed25519.public_key(secret))
    except lic.LicenseError as e:
        sys.exit(f"INVALID: {e}")
    state, days = lic.state_of(info)
    print(f"{info.id}  {info.school}  ends {info.expires or 'never'}  campuses {info.campuses or 'any'}  "
          f"-> {state}{'' if days is None else f' ({days} days)'}")


def cmd_list(_a) -> None:
    if not LOG.exists():
        print("No keys issued yet.")
        return
    with LOG.open(encoding="utf-8") as f:
        for r in csv.DictReader(f):
            print(f"{r['id']:<12} {r['school'][:40]:<40} ends {r['expires']:<10} campuses {r['campuses']:<4} {r['note']}")


def main() -> None:
    p = argparse.ArgumentParser(description="Issue and check school license keys.")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init", help="create the signing key pair (once)").set_defaults(fn=cmd_init)
    i = sub.add_parser("issue", help="make a key for a school")
    i.add_argument("--school", required=True, help="school name as it should appear")
    g = i.add_mutually_exclusive_group()
    g.add_argument("--expires", help="end date, YYYY-MM-DD")
    g.add_argument("--years", type=int, default=1, help="valid for N years from today (default 1)")
    g.add_argument("--lifetime", action="store_true", help="never expires")
    i.add_argument("--campuses", type=int, default=0, help="max campuses (default: any)")
    i.add_argument("--id", help="license number (default: next L<year>-NNNN)")
    i.add_argument("--note", help="private note for your records, e.g. invoice number")
    i.add_argument("--key-file", help="also save the key to this file (used by build-school-installer.ps1)")
    i.set_defaults(fn=cmd_issue)
    c = sub.add_parser("check", help="read and verify a key")
    c.add_argument("key")
    c.set_defaults(fn=cmd_check)
    sub.add_parser("list", help="keys issued so far").set_defaults(fn=cmd_list)
    a = p.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
