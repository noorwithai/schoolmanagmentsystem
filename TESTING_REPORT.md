# Testing Report

_Latest run 2026-12-10 (release 0.7.2), Windows 11, Python 3.14.7, Node 24.19, PostgreSQL 17.12 and SQLite._

## Results
| Suite | Command | Result |
|---|---|---|
| Backend on PostgreSQL 17 | `cd backend; .venv\Scripts\python.exe -m pytest -q` | **108 passed, 8 skipped** (backup tests need SQLite) |
| Backend on SQLite | `$env:SMS_TEST_DB="sqlite"; …pytest -q` | **114 passed, 2 skipped** (the two concurrency tests need PostgreSQL row locks) |
| Packaged program (0.7.2) | run `build\pyinstaller\dist\sms-server\sms-server.exe` on an empty data folder | **pass**: starts, activates a key, completes setup, renders a PDF admission form |
| Models vs migrations | `alembic check` on PostgreSQL | no differences |
| SQLite → PostgreSQL copy | `python -m app.copy_sqlite_to_postgres` on the demo school | 4,149 rows / 39 tables, counts + ledger totals verified; ledger invariant holds for all 85 students; id sequences correct |
| Frontend unit | `cd frontend; npm test` | **3 passed** |
| Frontend type-check + production build | `npm run build` | **pass** |
| Manual browser check | login, dashboard, students, attendance, fee collection, Urdu/RTL | **pass** |
| Phase 4 upgrade of the live demo database | `pg_dump` backup, then `alembic upgrade head` | **pass**: existing receipts posted once (month income = month fee collection), all 15 new screens' APIs return 200 |
| Phase 4 browser check | accounts balances, cashbook, annual chart, bills, payroll, salary structure, loans, bonus | **pass** (no console errors) |
| Phase 5 migration round trip | `alembic upgrade head` → `downgrade -1` → `upgrade head` (SQLite) | **pass** |
| Phase 5 upgrade of the live demo database | `pg_dump` backup, then `alembic upgrade head` to `5812ab5767e2` | **pass** (additive only) |
| Phase 5 demo seed | fresh database, 85 fictional students | 77 papers, 85 results, 61 passed; grades A1 15 · A 14 · B 22 · C 11 · D 18 · E 3 · F 2 |
| Phase 5 PDF check | every printable rendered to an image and inspected | **pass** after fixes (see below) |
| Phase 6 migration round trip | upgrade → downgrade to `5812ab5767e2` → upgrade, on SQLite and on `sms_test` (PostgreSQL); `alembic check` | **pass**, no drift |
| Phase 6 upgrade of the live demo database | `pg_dump` backup (archive lists all 65 tables), then `alembic upgrade head` to `004d6b2f7544` | **pass** (additive, 83 tables); defaults created at start-up; `/system/health` reports 0.6.0 |
| Phase 6 demo seed | fresh database, fictional school | 20 rooms, 101 allocations, 687 periods placed with no clash and nothing left unplaced; 3 leave requests, 4 evaluations, 5 homework items (one Urdu), 6 inspections, 14 student checks |
| Phase 6 PDF check | class timetable, substitution sheet, diary (with Urdu), inspection report, performance report, weekly / monthly / 31-day student sheets, daily / weekly / monthly checklist sheets — rendered to images and inspected | **pass** after fixes (see below) |
| Phase 6 browser check (principal) | class timetable grid, allocation editor, generate one class (45 placed, no clashes), substitution board for a day with approved leave and assigning a free teacher, bell schedule & rooms, homework list (Urdu right-to-left), add homework, submission checking, inspection scoring (live %) and save, student checks ("mark the rest good", 7 saved), teacher performance, leave approval, staff profile tabs | **pass** |
| Phase 6 browser check (teacher) | "My timetable" (21 periods), only own classes offered, inspection limited to student checks and sheets, own leave balances and apply dialog with live working-day count | **pass** |
| Phase 7 migration round trip | upgrade → downgrade to `004d6b2f7544` → upgrade; `alembic check` | **pass**, no drift |
| Phase 7 upgrade of the live demo database | `pg_dump` backup (archive lists all 83 tables), then `alembic upgrade head` to `8c3edefe2f3c` | **pass** (additive, 96 tables) |
| Phase 7 demo seed | fresh database, fictional school | 2 vehicles, 2 routes, 24 riders (transport fee on 72 voucher lines), 10 titles / 23 copies, 9 loans (2 overdue), 9 store items with 17 movements |
| Phase 7 PDF check | rider list (A4 landscape), stock count sheet — rendered to images and inspected | **pass** after fixes (see below) |
| Phase 7 browser check | library: loans, return of an overdue book (fine PKR 20), fine collected; transport: routes, riders, document-expiry banner, vehicle expense posted; inventory: over-issue blocked, issue to staff (balance 36 → 34); messages: compose to a section with `{student_name}`, preview (3 SMS · 4 WhatsApp, "WhatsApp not set up" warning), queue 7, select all → mark as sent, provider settings saved (secret returned only as "set"), test send to a wrong gateway reported as failed | **pass** after fixes (see below) |
| Phase 5 browser check | exam list, date sheet, marks entry (range check, absent, keyboard), results, analysis charts, approve → publish (85 messages queued), public verify page (valid and unknown code), issue certificate with live preview, register and print count, grading settings, student exam history | **pass** |

Each backend run creates a brand-new database **through the real Alembic migration**, so
migrations are tested too. No real student data is used; all fixtures are fictional.


## Phase 7 defects found and fixed
- **Unknown API addresses answered 200 with the app's page.** While testing the SMS gateway, a
  wrong gateway address on this server was reported as a successful send because the frontend
  catch-all served `index.html` for `/api/...` too. Unknown API paths now return a JSON 404
  (regression test added).
- **Rider list:** admission numbers overflowed into the Class column; **stock count sheet:** the
  "Book balance" header overlapped "Counted". Column widths and the header were adjusted and the
  PDFs re-checked.
- Vehicle-expense and purchase dialogs listed the default expense category twice.
- Messages compose screen was cramped beside the preview below 1280 px; the preview now moves
  below the form on narrower screens. Secret fields on the settings screen had no accessible label.
- Money values in the new APIs were returned as floats (e.g. `30.0`); they are now strings with two
  decimals like the rest of the API.
## Coverage by area
- **Auth & security (11):** setup runs once, unauthenticated/invalid tokens rejected, security
  headers, wrong password + lockout, login rate limit, refresh rotation and reuse detection
  (whole family revoked), password-change flags, privilege-escalation blocked, receptionist and
  parent permission boundaries, upload content sniffing & path traversal.
- **Students (11):** auto numbering & roll sequence, sibling linking, duplicate GR / B-Form,
  validation errors, capacity, search & soft delete, transfer → promote (idempotent) → withdraw
  with SLC, Excel import all-or-nothing, export, teacher section scoping, campus isolation and
  campus-hopping prevention.
- **Attendance (6):** percentage formula, bulk marking with alert de-duplication, future date &
  foreign student rejection, past-date lock + correction request + self-approval blocked +
  approval applied, monthly register & register PDF (range and blank), staff attendance.
- **Fees (8):** idempotent voucher generation, monthly-only heads, personal + sibling discount
  maths, partial / full / advance payments, idempotency-key replay & conflict, duplicate wallet
  reference, reference required, advance auto-applied to the next voucher, reversal and
  cancellation rules incl. permission check, late fines (no double-apply) & waiver,
  collection/defaulter reports, voucher/receipt/bulk PDFs, reminder queueing,
  **ledger invariant checked for every student in the database**, dashboard consistency.
- **Concurrency (PostgreSQL, 1):** 8 cashiers paying for one student at the same instant (exact
  allocation, unique receipts, correct advance credit); the same idempotency key sent 8× at once
  (one payment); one Easypaisa transaction ID submitted for 6 students at once (one accepted).

- **Accounts (10):** default accounts/categories per campus; fee receipt posts exactly once to the
  account mapped to its method, replay does not post again, fee reversal nets income to zero and
  the posting cannot be reversed from accounts; manual entries (idempotent, voucher numbers,
  reserved categories refused, wrong category type and future dates refused, accountant may record
  but not reverse); reversal mirror entry and double-reversal refused; transfers (both legs, no
  effect on income or total cash, same-account refused, one reversal undoes both legs); bills
  (partial pay, overpay refused, cancel refused after payment, payment reversal re-opens the bill);
  cashbook opening + in − out = closing = live balance; Excel/PDF exports; permissions; refunds
  (limited to advance credit, approval permission, idempotent, ledger and cashbook entries, blocks
  reversal of the refunded payment); installment plans (validation, due date follows the plan,
  defaulters count only the overdue installment, plan removal); start-up backfill posts once.
- **Payroll (5):** bonus tier maths (step, linear, % of basic, service rule); full payslip maths
  for a fictional teacher (allowance, bonus 85 % → 80 % tier, 2 absences, half day, 3 lates =
  1 day, EOBI, advance + loan installment) and mid-month joiner proration; adjustments survive
  recalculation; pay before approval refused; preparer cannot approve; partial, idempotent and
  over-payment rules; reopen blocked by payments, allowed after reversals and undoes loan recovery
  and its accounting; loan rules and cancellation; **6 simultaneous full payments of one payslip
  → exactly one succeeds** (PostgreSQL).
- **Whole-database invariants (6, run last):** fee income = receipts − refunds; salary expense =
  salary payments + recoveries; staff-advance balance = loans outstanding; account balances add
  up; every payslip's paid amount equals its posted payments; every student ledger still balances.

- **Exams (6):** rounding/grade/position helpers; full workflow on fictional data — papers with
  practical parts, marks validation (over maximum, unknown student, wrong section), absent,
  grace (permission, reason, per-paper cap, never above full marks, refused for absent),
  compile refused while marks are missing, totals/percentages/grades/GPA, competition ranking
  with failed students unranked, subject positions excluding absentees, attendance, compiler
  cannot approve, publish queues consent-aware messages once, reopen keeps remarks and
  verification codes, report cards / date sheet / roll slips / Excel; teacher scope (own
  subjects only, edit of saved marks needs *marks.edit*, no school-wide analysis); grading
  scale validation and report-card settings; weighted annual result with a missed exam;
  delete/compile guards.
- **Documents (6):** date-in-words and pronoun wording, template injection blocked, missing
  father's name drops the relation clause; template validation and reset; bonafide issue →
  reprint (DUPLICATE) → public verify → revoke → verify shows revoked; SLC rules (withdrawn only,
  one valid at a time, outstanding dues need *fees.approve*, reissue serial); ID cards reuse the
  serial within a session, experience certificate; admission form (filled and blank), PTM
  notice, letter.

- **Staff & leave (8):** apply → overlap refused → over-balance refused (pending counted) →
  self-approval refused → approval writes paid leave to attendance → cancel restores it; unpaid
  leave marked absent and refused over a day already worked; approval refused for a month with
  approved payroll; working days skip weekly offs and calendar holidays; profile, documents (type
  sniffing) and photo; evaluations (criteria validation, percentage); separation releases duties,
  closes the login and can be cancelled; a future separation is finalised once the day passes.
- **Timetable (4):** bell schedule builder and validation; generation over several classes with
  shared teachers and a shared lab is clash-free for teachers, classes and rooms, keeps locked
  periods and reports what it could not place; manual edit refused on a clash; suggested
  allocations; teachers see only their own timetable and cannot edit; substitutions offer only
  free teachers and refuse a busy one.
- **Homework & inspection (6):** Urdu shaping (joining forms, lam-alef, non-joining letters);
  homework scope (class teacher any subject, subject teacher own subject only, general notes for
  the class teacher), attachments, submissions limited to the class roll, diary PDF, diary
  messages queued once per family per day; plans shown on every day of their period; inspection
  scoring (N/A excluded, yes/no, percent), edit and PDF, teacher performance figures; student
  checks and monitoring sheets (≥ 20 rows, filled and blank, teacher limited to own classes);
  sheet dates for week, month, custom and weekly/monthly checklists, including a month starting
  on a weekly off day.
- **Library, transport, inventory & messages (5):** borrowing limits, blocking and override,
  renewals, late fine with cap, lost-book charge, fine payment posted once to Accounts, waiver;
  overdue reminders deduplicated per day; vehicle capacity, one active assignment, route change,
  transport fee on the right months' vouchers (individual override wins), document-expiry list,
  vehicle expense posted and reversed; stock never negative, weighted-average cost, paid purchase
  posted, stock count adjustment; broadcast audiences, placeholders, per-family deduplication,
  approval for whole-school messages, template edit/reset, secrets never returned, dispatcher
  claim → send → retry back-off → failed after five attempts; unknown API path returns 404.

## Defects found while checking Phase 6 (fixed)
- Weekly checklist sheets for a month that starts on a weekly off day (e.g. Sunday 1 November)
  printed an extra column for that single day; weeks now start on their first working day
  (regression test added).
- A full month of daily columns ran off the A4 page (27 columns × 7 mm minimum); sheet columns are
  now computed to fit (remarks shrink first, then the name column), with narrow headings
  ("Mo 02") when there are many dates; tested with 31 columns.
- Monthly sheet headings and the timetable's assembly/break headings broke mid-word ("We / d",
  "Assembl / y"); monthly checklist columns now read "Dec 2026" and weekly ones "Week of 07/12".
- Form labels throughout the app were not tied to their inputs, so screen readers announced
  unnamed fields; the shared `Field` component now links label, hint and error to the control.
- In dark mode, primary-coloured text (selected chips, soft buttons, badges) had poor contrast on
  the dark tint; it is now lifted toward white.
- The substitution list said "periods today" when another date was chosen.
- While writing the backend: hamza and other non-joining letters were joined in Urdu text; a
  placeholder in the generator's adjacency penalty was replaced by a real check.

## Defects found while checking Phase 5 (fixed)
- PostgreSQL refused the exam row lock (`FOR UPDATE cannot be applied to the nullable side of an
  outer join`) because the exam type was eager-joined; it now loads separately.
- Landscape report cards ran onto a second page and roll-number slips printed one per page;
  both layouts were tightened (landscape: info in two columns, remarks side by side, QR beside
  the signatures; slips: two per A4 as intended).
- Signature lines ran together into one continuous rule; each signature now has its own line.
- Experience certificate printed "daughter of —" for staff without a father's name on record.
- Class analysis listed classes alphabetically ("Class 10" before "Class 2", Nursery after
  Class 9); it now follows the school's class order.
- Attendance showed "9.0/10"; the issued-certificate print count showed 0 right after
  "Issue & print"; the final workflow step showed "4" instead of a tick after publishing; the
  marks sheet gave no reason when Save was disabled by an out-of-range mark.

## Defect found by the PostgreSQL run (fixed)
The duplicate wallet/bank reference check ran before any lock, so the same Easypaisa transaction ID
submitted for 6 students simultaneously was accepted 6 times. Balances were not corrupted, but
only because the receipt-number counter lock happened to serialise payments.
Fix: partial unique index `uq_fee_payments_posted_reference` (migration `b41d7c2e9a10`, which
refuses to run if existing data already contains duplicates), an explicit per-student account
lock on every fee mutation (payments, reversals, cancellations, waivers, voucher generation,
late fines) with ascending lock order, and conflict handling that returns 409, not 500.

## Defects found while building Phase 4 (fixed)
- The receipts list (`GET /fees/payments`) built a dict from a raw query result and failed with a
  500 error once receipts existed; now covered by a regression assertion.
- Removing an installment plan left the voucher due on the next installment date; it now returns
  to the earliest installment date.

## Not yet covered
- Report-card and certificate PDFs are checked by rendering and eye, not by automated
  layout assertions (tests check that every PDF is produced).
- Copy tool has no automated test yet (verified manually on the demo school, see above).
- Playwright end-to-end tests (manual browser verification only so far).
- Load/performance testing.
