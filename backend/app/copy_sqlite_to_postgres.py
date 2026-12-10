"""Copy a school's SQLite database into an EMPTY PostgreSQL database.

For a school that started on one PC (SQLite) and is moving to PostgreSQL. The source file is
only read; it is upgraded to the latest schema first, so back it up before running.

    python -m app.copy_sqlite_to_postgres --source data/sms.db --target postgresql+pg8000://...

Safety:
* refuses to run if the target already has any users (never merges into or overwrites data);
* copies everything in one transaction: on any error nothing is written;
* verifies row counts per table and the fee ledger totals afterwards.
"""
from __future__ import annotations

import argparse
import sys
from datetime import UTC, datetime
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import DateTime, Integer, func, select, text

import app.models  # noqa: F401  (registers every table)
from app.core.database import Base, make_engine

BACKEND = Path(__file__).resolve().parents[1]
BATCH = 500


def _upgrade(url: str) -> None:
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "alembic"))
    cfg.attributes["database_url"] = url
    command.upgrade(cfg, "head")


def _fix_row(row: dict, tz_cols: set[str]) -> dict:
    for c in tz_cols:  # SQLite stores UTC datetimes without zone information
        v = row.get(c)
        if isinstance(v, datetime) and v.tzinfo is None:
            row[c] = v.replace(tzinfo=UTC)
    return row


def copy(source: Path, target_url: str) -> dict[str, int]:
    if not source.is_file():
        raise SystemExit(f"Source database not found: {source}")
    if not target_url.startswith("postgresql"):
        raise SystemExit("Target must be a PostgreSQL URL")
    src_url = f"sqlite:///{source.resolve().as_posix()}"
    _upgrade(src_url)
    _upgrade(target_url)
    src, dst = make_engine(src_url), make_engine(target_url)
    counts: dict[str, int] = {}
    with src.connect() as s, dst.begin() as d:
        if d.scalar(text("SELECT COUNT(*) FROM users")):
            raise SystemExit("Target database already contains users; refusing to overwrite it.")
        for table in Base.metadata.sorted_tables:
            tz_cols = {c.name for c in table.columns
                       if isinstance(c.type, DateTime) and c.type.timezone}
            rows = [_fix_row(dict(r._mapping), tz_cols) for r in s.execute(select(table))]
            for i in range(0, len(rows), BATCH):
                d.execute(table.insert(), rows[i:i + BATCH])
            counts[table.name] = len(rows)
            pk = list(table.primary_key.columns)
            if len(pk) == 1 and isinstance(pk[0].type, Integer) and rows:
                d.execute(text(f"SELECT setval(pg_get_serial_sequence('{table.name}', '{pk[0].name}'), "
                               f"(SELECT MAX({pk[0].name}) FROM {table.name}))"))
        for table in Base.metadata.sorted_tables:
            n = d.scalar(select(func.count()).select_from(table))
            if n != counts[table.name]:
                raise RuntimeError(f"{table.name}: copied {n} rows, expected {counts[table.name]}")
        ledger = Base.metadata.tables["student_ledger"]
        totals = select(func.coalesce(func.sum(ledger.c.debit), 0), func.coalesce(func.sum(ledger.c.credit), 0))
        if tuple(s.execute(totals).one()) != tuple(d.execute(totals).one()):
            raise RuntimeError("Fee ledger totals differ after copy")
    return counts


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--source", type=Path, required=True)
    p.add_argument("--target", required=True)
    a = p.parse_args(argv)
    counts = copy(a.source, a.target)
    print(f"Copied {sum(counts.values())} rows in {len(counts)} tables; row counts and ledger totals verified.")


if __name__ == "__main__":
    main(sys.argv[1:])
