# Architecture

## Overview

```
 Browser / (future) Electron shell
        │  same origin: /            → built React app (frontend/dist)
        │               /api/v1/*    → FastAPI
        ▼
 ┌──────────────── FastAPI (uvicorn) ────────────────┐
 │ middleware: rate limit · security headers · CORS   │
 │ routers  : system auth setup students attendance  │
 │            fees accounts payroll exams documents   │
 │            staff timetable homework inspection     │
 │            dashboard admin                         │
 │ deps     : get_ctx → user, campus, permissions,    │
 │            teacher section scope, portal scope     │
 │ services : students · fees · messaging · pdf ·     │
 │            staff · timetable · homework ·          │
 │            inspection · urdu · academic_pdf ·      │
 │            files · bootstrap · common(audit, seq)  │
 └───────────────┬───────────────────────────────────┘
                 │ SQLAlchemy 2 (sync) + Alembic
        PostgreSQL (prod)  /  SQLite (single PC, tests)
                 │
        data dir: uploads/  logs/  .secret_key
```

One process serves both API and UI, so a school installs a single service and every PC on the
LAN uses a browser. Nothing calls the internet; outbound SMS/WhatsApp/email go to an
**outbox table** and are dispatched later by a worker (Phase 7), so the system works offline.

## Code layout
```
backend/
  app/core/        config, database (naming conventions), security, permissions catalogue, rate limit
  app/models/      core (campus, users, RBAC, audit, counters), academic, attendance, fees, accounts,
                   payroll, exams, documents, communication, staff, timetable, homework, inspection
  app/services/pdf.py, document_pdf.py, academic_pdf.py   ReportLab letterhead, signatures, QR, every
                   printable document (academic_pdf: timetables, substitutions, diary, inspection sheets)
  app/services/urdu.py   Urdu shaping + right-to-left line layout for ReportLab
  app/services/    business rules; routers stay thin
  app/api/v1/      HTTP routers
  alembic/         migrations (URL always taken from app settings)
  tests/           pytest; every run builds a fresh DB through the real migrations
frontend/
  src/lib/         api client (token refresh), auth context, i18n (EN/UR, RTL), hooks, utils
  src/components/  ui primitives (button, dialog, data-table …) and the app shell
  src/pages/       one file per screen, lazy-loaded
```

## Security model
| Concern | Implementation |
|---|---|
| Passwords | Argon2id (`argon2-cffi`), strength policy, transparent rehash on login |
| Sessions | 15-min JWT access token held in memory only; refresh token is random, stored as SHA-256 hash, sent as `httpOnly; SameSite=Strict` cookie scoped to `/api/v1/auth` |
| Rotation & theft detection | Each refresh revokes the old token; replaying a revoked token revokes its whole family |
| Revocation | `users.token_version` bumps on password change, role change or deactivation; all access tokens die immediately |
| Brute force | per-IP+username login rate limit, lockout after 5 failures for 15 min, global API rate limit |
| CSRF | API uses bearer tokens (not cookies); the only cookie endpoint is refresh, protected by SameSite=Strict + path scope |
| XSS | React escaping, strict CSP (`default-src 'self'`), no inline scripts |
| Authorization | `require("module.action")` dependency on every route; never relies on hidden buttons |
| Data scope | Campus resolved per request (`X-Campus-Id` only for organisation-level users); teacher-only users restricted to sections they teach or class-teach; portal users to linked children |
| Privilege escalation | Users cannot grant roles/permissions they do not hold; super-admin role immutable |
| Uploads | size limit, MIME allow-list verified by magic bytes, random file names, path traversal stripped, served only through authorised endpoints |
| Public verification | `GET /api/v1/verify/{code}` is the only unauthenticated data route: 12-character random codes (no 0/O/1/I), minimal facts only (name, father's name, class, date, status), never marks of unpublished results or contact details |
| Audit | `audit_logs` row for every create/update/delete/approve/print/export with field-level diffs (salary values redacted) |
| Secrets | none in code; `.env` or auto-generated `data/.secret_key` |

## Financial integrity (fees)
- **No duplicate billing:** unique `(student_id, period, kind)` on invoices; generation skips existing.
- **No double posting:** every payment carries a client-generated idempotency key (unique);
  replays return the original receipt. Wallet/bank references are unique among posted payments.
- **Immutable history:** payments are reversed, invoices cancelled — never edited/deleted.
- **Append-only ledger:** `student_ledger` records every debit/credit. Tested invariant for
  every student: `ledger balance = Σ open invoice balances − unallocated advance credit`.
- **Atomicity:** each request is one transaction; numbers (receipts, invoices, admissions)
  come from a `counters` table locked `FOR UPDATE` on PostgreSQL.
- **Concurrency:** every change to a student's fee account first locks that student's row
  (`lock_student_account`), then re-reads invoices, so simultaneous cashiers cannot double-allocate.
  Multi-student operations lock in ascending id order (deadlock-free). Wallet/bank references
  are unique among posted payments by a partial unique index, not only by an application check.
  Verified by a PostgreSQL-only concurrency test.
- **Accounts integration:** fee receipts, refunds, salary payments and staff advances post one
  cashbook entry each, linked by `(source_type, source_id)` with a partial unique index on posted
  rows, inside the same transaction as the fee/payroll change. Reversals add mirror entries.

## Accounts & payroll
- `finance_entries` is the single cashbook: `amount_in`/`amount_out` per money account, a category
  (income / expense / balance), a voucher number (RV/PV/TV/JV-year-sequence) and an optional system
  source. Non-cash adjustments (advance recovered from salary) have no account.
- Reports are computed from entries (no stored totals): balances, cashbook running balance,
  income & expenditure, annual by month/category, receivables/payables.
- Payroll: `payroll_runs` (draft → approved) → `payslips` with `payslip_lines` (earnings and
  deductions, manual lines kept on recalculation) → `salary_payments`. Each payslip and loan is
  locked `FOR UPDATE` before payment or recovery, so concurrent payments cannot overpay.
- Bonus schemes and tiers are data, not code; `PerformanceScore` stores the monthly manual score.

## Examinations & documents
- Exam workflow is a small state machine on `exams.status`: **open** (marks editable) → **compiled**
  (results calculated, marks locked) → **approved** (by a different person than the compiler) →
  **published** (visible on QR verification, parents notified through the outbox). *Reopen* goes
  back to open with a recorded reason. Marks saving, grace and compilation lock the exam row
  `FOR UPDATE`, so two people cannot compile and edit at the same time.
- Compilation is a pure recalculation from `exam_marks` → `exam_results` / `exam_result_subjects`;
  nothing is incremented, so recompiling is always safe.
- Report-card layout options live in `school_profiles.extra["report_card"]`, the QR address in
  `extra["verification_base_url"]`; certificate wording in `document_templates`.
- Issued certificates freeze their wording and facts in `issued_documents.data`, so later edits of a
  student record or template never change a certificate already handed out. Templates accept only
  plain `{placeholder}` names from a fixed list (no attribute/index access), checked on save.
- Permissions: `exams.*` (create, compile, approve/publish), `marks.*` (enter, edit saved marks,
  approve grace), `documents.view|print|approve` (approve = revoke). Read endpoints shared with
  teachers use `require_any(...)`.

## Staff, timetable, homework & inspection (Phase 6)
- **Leave** writes into the existing `staff_attendance` table (status *leave* or *absent*, remark
  naming the leave number) instead of keeping a separate calendar, so payroll needs no change.
  Approval locks the employee row `FOR UPDATE`; cancellation only restores rows whose remark still
  names that leave (a later manual correction is respected).
- **Separation** is applied lazily: `finalize_separations` runs at start-up and when separations
  are listed, so a future last working day takes effect without a scheduler.
- **Timetable:** `bell_periods` (per campus) × weekday give the slots; `timetable_allocations` say
  what each class needs; `timetable_entries` hold placed periods with unique constraints on
  (session, section, weekday, period), (session, teacher, weekday, period) and (session, room,
  weekday, period), so a clash is impossible even if two people edit at once. The generator works
  in memory (greedy, most-constrained first, seeded restarts) and writes the best attempt in one
  transaction. Substitutions are per date and refuse a teacher who is busy in that period.
- **Homework** permissions: class teachers may post for any subject of their class, subject
  teachers only for their assigned subjects; checks run on every write, not just in the UI.
- **Inspection:** checklists are data (`inspection_templates` / `inspection_items`); scores are
  stored per item and the percentage is recalculated on save (N/A excluded). Items with scores are
  retired, never deleted, so old reports stay readable. Student checks (`student_observations`)
  are one row per student, date and category.
- **Sheets** are generated on request (nothing stored): date columns come from working days and
  the school calendar; column widths are computed to always fit A4 landscape.

## Key decisions
| Decision | Why |
|---|---|
| Sync SQLAlchemy | simpler transactions, fine for a single-school load; FastAPI runs sync endpoints in a thread pool |
| SQLite fallback | lets a one-PC school run with zero setup and makes tests hermetic; models avoid PG-only types |
| pg8000 driver | pure Python — not blocked by Windows Smart App Control, no libpq install needed |
| Serve SPA from FastAPI | one port, one service, same-origin cookies, easy LAN access and Electron wrapping |
| Outbox pattern for messaging | offline-first; retries; consent checked at queue time; de-duplication key |
| Dates as `DATE`, money as `NUMERIC(14,2)` + Python `Decimal` | no float rounding in fees |
| Marks and percentages as `NUMERIC` + `Decimal`, rounded half-up to 2 places | positions and grades match a hand calculation |
| QR built with ReportLab's own widget | no extra dependency; works offline |
| In-house Urdu shaper instead of a shaping library | no internet install needed; covers the Urdu alphabet and lam-alef; uses a system font |
| Clash prevention by unique constraints, not only code | the database itself refuses a double-booked teacher, class or room |
