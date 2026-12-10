# Sunlight School Management System

A school ERP for Pakistani schools: admissions, classes, attendance, fees, staff, leave,
timetables, homework, inspection, examinations, certificates, library, transport, inventory,
messaging and administration, with English/Urdu (RTL) interface. Runs fully offline on a school PC or
local network; the school's data never leaves the premises unless you choose cloud backup.

> **Status (0.7.2):** Phases 1–7 and 10 complete (admissions, attendance, fees, accounts, payroll & bonus,
> exams & results, report cards, certificates, ID cards with QR verification, staff profiles and
> leave, timetables with substitutions, homework & diary, inspection and monitoring sheets,
> library, transport, inventory, and SMS / WhatsApp / email messaging), plus the Windows installer,
> per-school and trial license keys, and daily automatic backups. Parent and student portals
> (Phase 8) are not built yet; the installers are not code-signed until a certificate is bought.
> See [DEVELOPMENT_PROGRESS.md](DEVELOPMENT_PROGRESS.md) for exactly what works.

## Stack
| Layer | Technology |
|---|---|
| Backend | Python 3.12+ (tested on 3.14), FastAPI, SQLAlchemy 2, Alembic, Pydantic 2 |
| Database | PostgreSQL 17 (recommended, `pg8000` driver) · SQLite (single-PC fallback) |
| Auth | Argon2id passwords, 15-min JWT access tokens, rotating httpOnly refresh cookies |
| Documents | ReportLab (PDF), OpenPyXL (Excel) |
| Frontend | React 19, TypeScript, Tailwind CSS 4, Radix/shadcn-style components, TanStack Query, Recharts, Lucide |
| Tests | Pytest (API + financial invariants), Vitest |

## Quick start (Windows)

```powershell
powershell -ExecutionPolicy Bypass -File scripts\setup-dev.ps1 -Demo
```

```powershell
powershell -ExecutionPolicy Bypass -File scripts\start.ps1
```

Open http://localhost:8000. With `-Demo`, a fictional school is created and the demo logins
are written to `backend/data/demo_credentials.txt` (random passwords, git-ignored).
Without `-Demo`, the first visit opens the **setup wizard** (school, session, admin account).

Use `start.ps1 -Lan` to let other PCs on the school network connect (allow port 8000 in
Windows Firewall).

### Frontend development with hot reload
```powershell
cd frontend; npm run dev
```
Vite serves on http://localhost:5173 and proxies `/api` to the backend on port 8000.

### Tests
```powershell
cd backend; .venv\Scripts\python.exe -m pytest -q
```
Uses PostgreSQL when `SMS_TEST_DATABASE_URL` is set (in `backend/.env` or the environment), which
also enables the concurrent-payment test; otherwise a temporary SQLite file. Force SQLite with
`$env:SMS_TEST_DB="sqlite"`.
```powershell
cd frontend; npm test
```

## Using PostgreSQL
1. Install PostgreSQL 16+ and create a login role and database, e.g. role `sms_app`,
   database `sms` owned by it.
2. Copy `backend/.env.example` to `backend/.env` and set
   `SMS_DATABASE_URL=postgresql+pg8000://sms_app:<password>@localhost:5432/sms`.
3. Run `scripts\start.ps1` — migrations are applied automatically.

**Moving an existing single-PC (SQLite) school to PostgreSQL** — back up `backend/data/sms.db`,
stop the server, then copy into an *empty* PostgreSQL database (the tool refuses a database that
already has users, copies in one transaction and verifies row counts and fee-ledger totals):
```powershell
cd backend; .venv\Scripts\python.exe -m app.copy_sqlite_to_postgres --source data\sms.db --target "postgresql+pg8000://sms_app:<password>@localhost:5432/sms"
```

**This development PC:** PostgreSQL 17 runs as the Windows service `postgresql-x64-17`
(port 5432). Logins are accepted only from this PC (`pg_hba.conf`), and `listen_addresses` is set
to `localhost` from the next service restart. Other PCs on the network connect to the app on
port 8000, never to the database. The app uses database `sms`; tests use `sms_test`.
Connection strings are in `backend/.env`; the `postgres` superuser password is in
`backend/data/postgres_superuser.txt`. Both are git-ignored, so keep them private.

## Windows notes
This PC has **Smart App Control** enabled, which blocks unsigned native modules in
user folders. The project therefore uses pure-Python SQLAlchemy, the pure-Python
`pg8000` PostgreSQL driver, and Rollup's WebAssembly build (`@rollup/wasm-node`,
configured via `overrides` in `frontend/package.json`). Functionality is identical.

## Selling to schools

Build a Windows installer and issue per-school license keys: see [SELLING.md](SELLING.md).

| Task | Command |
|---|---|
| Installer for one school (key built in) | `scripts\build-school-installer.ps1 -School "Name" -Years 1` |
| 30-day trial installer for anyone | `scripts\build-school-installer.ps1 -TrialDays 30` |
| Plain installer (updates) | `scripts\build-installer.ps1` |
| Install on this PC without Setup.exe (admin) | `scripts\install-here.ps1` |

## Documentation
- [PROJECT_REQUIREMENTS.md](PROJECT_REQUIREMENTS.md) — requirements and phase mapping
- [ARCHITECTURE.md](ARCHITECTURE.md) — system design, security model, decisions
- [DATABASE_SCHEMA.md](DATABASE_SCHEMA.md) — tables, constraints, ER diagram
- [DEVELOPMENT_PROGRESS.md](DEVELOPMENT_PROGRESS.md) — what is done / pending
- [TESTING_REPORT.md](TESTING_REPORT.md) — test coverage and latest results
- API reference: run the server and open http://localhost:8000/api/docs
- Certificate / result verification: QR codes open `/verify/<code>`, which needs no sign-in. Set the
  school's public address in *Documents → Certificate templates* if parents should scan from outside
  the school network.
