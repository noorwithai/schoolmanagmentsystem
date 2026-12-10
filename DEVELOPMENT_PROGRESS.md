# Development Progress

_Last updated: 2026-12-10 · version 0.7.2_

## Phase status
| Phase | Scope | Status |
|---|---|---|
| 1 | Architecture & project initialization | ✅ Done |
| 2 | Database, authentication, permissions | ✅ Done (2FA pending) |
| 3 | Admissions, classes, attendance | ✅ Done (admission form and ID cards delivered in Phase 5) |
| 4 | Fees, finance, payroll | ✅ Done (fees, refunds, installments, accounts, payroll, bonus) |
| 5 | Exams, results, document generation | ✅ Done (exams, results, report cards, certificates, ID cards, QR verification) |
| 6 | Staff management, timetables, homework, inspection | ✅ Done (staff profiles, leave, appraisal, separation, timetables, substitutions, homework & diary, inspection and monitoring sheets) |
| 7 | Library, transport, inventory, communication | ✅ Done (library circulation & fines, transport with fees on vouchers, store inventory, message dispatcher for SMS / WhatsApp / email with outbox, broadcast and templates) |
| 8 | Parent & student portals | ⏳ |
| 9 | Security hardening, testing, performance | 🟡 core security in place |
| 10 | Windows packaging, deployment, documentation | ✅ Done (installer, license and trial keys, backups; code-signing certificate still to buy) |

## Working now (verified by automated tests and in the browser)
- First-run setup wizard; sign-in with lockout/rate limiting; silent token refresh; change password.
- Dashboard from live data: counts, today's attendance, fee collection & pending, 12-month
  collection chart, class distribution, upcoming events, birthdays, recent admissions, activity.
- Students: admission with auto admission/GR/roll numbers, guardian matching & siblings,
  validation (B-Form/CNIC/phone formats), capacity checks, profile with tabs, photo & document
  upload, edit, transfer, promotion (bulk, idempotent), withdrawal with SLC number, soft delete,
  change history, Excel import (validate-all-then-save) and export.
- Classes/sections/subjects management, class teachers, teacher assignments.
- Attendance: daily/bulk marking, past-date lock, correction workflow with approval,
  monthly register grid, A4-landscape register PDF (day range, blank register), class summary,
  staff attendance with check-in/out, absence alerts queued to parents (consent-aware).
- Fees: fee heads, class structure editor, individual overrides, monthly voucher generation,
  discounts (personal, category, sibling), collection screen with voucher selection, partial
  and advance payments, idempotent posting, Easypaisa/JazzCash/bank references, reversals,
  cancellations, late fines & waivers, student ledger, voucher (3-copy) / bulk / receipt PDFs,
  collection report, defaulters, queued reminders, **refunds of advance credit, installment
  plans (defaulters count only past-due installments), Excel export of collection and defaulters**.
- **Accounts (Phase 4):** money accounts (cash, petty cash, bank, wallet) with opening balances and
  payment-method mapping; income/expense categories (EN/UR names); one cashbook with receipt (RV),
  payment (PV) and transfer (TV) vouchers; fee receipts, refunds, salaries and staff advances
  **post automatically, exactly once**; manual income/expense; transfers; corrections by reversing
  entry (approval permission); supplier bills (payable) with partial payment; reports: summary,
  cashbook with running balance, income & expenditure (screen/PDF/Excel), monthly statement,
  annual report by month and category (chart + Excel), receivables (fee aging, staff advances)
  and payables (bills, unpaid salaries); voucher PDF. Dashboard income/expenses now come from here.
- **Payroll (Phase 4):** payroll policy (per-day basis, lates per deduction, overtime rate), salary
  structure per employee (basic + recurring allowances/deductions), monthly generation from staff
  attendance (absent, half day, late-arrival deductions; paid leave; mid-month joining/leaving
  prorated), overtime and one-off adjustments, deduction cap, salary advances and installment
  loans recovered on approval, maker-checker approval (preparer cannot approve), reopen (only
  with no payments), full/partial/bulk salary payment with idempotency, payment reversal,
  payslip PDF, payroll Excel sheet, per-employee salary history, outstanding salaries.
- **Performance bonus:** configurable schemes (name, category, staff type, metric = monthly score
  or staff attendance, step or linear formula, fixed or % of basic, minimum service and
  attendance) with any number of tiers; default scheme 60 % / 80 % / 100 % → 5 % / 10 % / 20 % of
  basic; monthly score entry with bonus preview; bonuses land on payslips automatically.
- **Examinations (Phase 5):** exam types (six defaults with Urdu names, plus custom), exams per
  session with papers per class and subject (theory / practical / oral maximums, pass marks, date
  and time) and a date-sheet editor; marks entry per section and subject with keyboard flow,
  range checks, absent, remarks and live progress; class teachers enter every subject, subject
  teachers only their own; editing a saved mark needs *marks.edit*; **grace marks** need
  *marks.approve*, a reason, the exam's per-paper limit and can never lift a paper above full
  marks; compilation is refused while any mark is missing.
- **Results:** totals, percentage, configurable grading scales (default A1 ≥ 80 … F), GPA (only when
  every band has one), pass rule (every subject passed and overall % ≥ the exam's pass %),
  section, class and subject positions with competition ranking ("1, 2, 2, 4"); failed students
  are unranked unless the exam says otherwise; attendance for the exam period; teacher and
  principal remarks. Workflow **open → compiled → approved → published**: the person who compiled
  cannot approve; publishing queues a consent-aware message to parents; reopening needs a reason
  and keeps remarks and verification codes. Analysis (grade distribution, averages and pass rate
  by class and section, subject statistics), Excel export, student exam history on the profile,
  and a weighted **annual result** across exams of one session.
- **Report cards:** A4 portrait or landscape, school letterhead, photo, subject table (components,
  optional subject position), summary (%, grade, GPA, positions, result, attendance), remarks,
  grade key, class-teacher / principal / parent signatures, principal's signature image and school
  stamp, QR verification; "PROVISIONAL" watermark until published; layout options in
  *Grading & report cards*. Also date sheets, roll-number slips (two per A4) and the combined
  annual report card.
- **Documents (Phase 5):** school leaving, character, bonafide and experience certificates from
  editable templates (placeholders are checked; wording is frozen at issue), serial numbers
  (SLC uses the student's SLC number), QR code + public `/verify/<code>` page (shows only minimal
  facts; revoked and unpublished documents are reported as such), reprints marked *DUPLICATE*,
  revocation with reason, issued register with search; SLC only for withdrawn students, one valid
  SLC at a time, blocked by outstanding dues unless someone with *fees.approve* allows it. Student
  and employee ID cards (CR-80, ten per A4, card number kept for the session), admission form
  (filled or blank), PTM notices per section, and letters on the letterhead.
- **Staff (Phase 6):** staff profile page (photo, personal and employment details, qualification,
  experience, salary, attendance summary, classes and subjects taught, link to the timetable),
  employment documents (PDF/image, type-checked), linking a staff record to a login, staff ID card
  and experience certificate from the profile.
- **Leave:** leave types (casual 10, sick 8, maternity 90, leave without pay; editable, Urdu names)
  with yearly balances per academic session; apply (own leave) or record on behalf of someone;
  working days counted without weekly offs and calendar holidays; overlap and balance checks
  (pending requests count against the balance); approve / reject (with note) / cancel; nobody
  approves their own leave; approval writes staff attendance (paid → *leave*, unpaid → *absent*),
  so payroll picks it up; refused if payroll for those months is already approved or the person
  already worked one of the days; cancelling restores the attendance it wrote.
- **Performance evaluation:** criteria (seven defaults, editable) scored 1–5 with strengths, areas to
  improve and a percentage; history on the profile.
- **Resignation, termination, retirement, contract end:** notice date, last working day, reason;
  after the last day the status changes, pending leave is cancelled, the login is closed and the
  person's class-teacher roles, teaching assignments and timetable periods are freed (future
  separations are finalised automatically when the day passes); the latest one can be cancelled.
- **Timetable:** bell schedule (assembly, periods, breaks; opening and closing times) with a
  "work it out" builder; working days; rooms and labs; per-class subject allocation (teacher, room,
  periods a week) with suggestions from class subjects and teacher assignments; **automatic
  generation** that never double-books a teacher, a class or a room (seeded restarts, spreads a
  subject across the week, avoids heavy teacher days) and keeps hand-placed (locked) periods and
  other classes; lists anything it could not place; manual editing per period with plain-language
  clash messages; conflict check; class, teacher and room views; "My timetable" for teachers;
  printable weekly timetables (one class / teacher / room or all, A4 landscape).
- **Substitutions:** for any date, the lessons of teachers who are absent or on approved leave, with
  only free teachers offered (least busy first); printable arrangement sheet with signatures.
- **Homework & diary:** homework, classwork, holiday homework, weekly and monthly plans, per class
  and subject, English or Urdu (right-to-left); class teachers post for any subject, subject
  teachers only their own; up to five attachments; submission tracking (submitted, late,
  incomplete, not submitted, excused) with feedback per student; printable school diary (one day
  or a range, Urdu shaped correctly) with teacher/parent note boxes and signatures; "send to
  parents" queues one consent-aware message per family per day.
- **Inspection & monitoring:** checklists (daily classroom, weekly, monthly; items scored on a
  scale, yes/no or percent; editable, used items are retired not deleted); inspections of a
  teacher and/or class with a live score and printable report; student checks per class and day
  (notebook, homework, uniform, discipline, cleanliness, individual progress: good/fair/poor/
  absent) with the past week alongside; teacher performance report (inspection average, syllabus
  completion, punctuality, late/absent/leave days, latest evaluation, homework given; PDF);
  **printable monitoring sheets**: student sheets with at least 20 rows (configurable), a column
  per school day for a week, a month or a chosen number of days (up to 31; holidays skipped),
  remarks and class teacher / inspector / principal signatures, blank or filled with recorded
  checks; checklist sheets with a column per day, week or month.
- **Library (Phase 7):** catalogue of titles (ISBN checked, category, author, publisher, shelf, price)
  and individual copies with accession numbers; borrowers are students or staff; issue desk with
  borrower search, limits per borrower type (default 2 books / 14 days for students, 5 / 30 days for
  staff), renewals (default 1), blocked while the borrower has an overdue book or unpaid fine
  (override needs *library.approve*); return with condition, late fine (default PKR 5/day after
  any grace days, capped at PKR 200), lost books charged at the book's price; fines collected by
  method and **posted to Accounts** under *Library fines*, or waived with a reason; overdue
  reminders to parents (consent-aware, at most once a day per loan); catalogue and loans in Excel.
- **Transport (Phase 7):** vehicles (registration, type, seats, owned/hired, driver and conductor,
  fitness / route permit / insurance / token-tax expiry dates with alerts 30 days ahead), routes
  with ordered stops, pick-up/drop times and a fee per route or per stop; students assigned to a
  route and stop with a monthly fee; seat capacity is enforced; one active assignment per student;
  route changes end the old assignment the day before; **the transport fee is added to the
  student's monthly fee voucher** (TRANSPORT head; an individual fee override still wins); rider
  lists per route (A4 landscape PDF, Excel); vehicle expenses (fuel, repairs, tyres, token tax…)
  posted to Accounts from a chosen money account, cancellable by reversal.
- **Inventory (Phase 7):** store categories (eight defaults) and items with unit, location and
  re-order level; every change is a numbered stock movement (opening, purchase, donation, return,
  issue to a staff member / class / office, damaged, lost, disposed, stock count adjustment);
  stock can never go below zero (rows are locked); weighted-average cost; low-stock and
  out-of-stock alerts; a paid purchase can be **posted to Accounts** as an expense; printable stock
  count sheet; stock and movement register in Excel.
- **Messages (Phase 7):** outbox of every SMS, WhatsApp and email the system queues (absence alerts,
  fee reminders, results, diary, library reminders, notices) with filters, retry, cancel and
  "mark as sent" (for messages sent from another program after downloading them as Excel);
  **compose** to parents of selected sections, whole classes, a transport route, chosen students
  or all students, to staff, or to typed numbers, with placeholders (`{student_name}`,
  `{class_name}` …), a preview of who receives what, and SMS length; the guardian's preferred
  channel and messaging consent are respected; a general notice reaches a parent of several
  children once; editable English/Urdu templates with reset to standard wording; **provider
  settings**: any HTTP SMS gateway (GET/POST, JSON or form, `{to}` / `{message}` placeholders,
  optional auth header and success text), WhatsApp Business Cloud API (Meta), SMTP email; secrets
  are never sent back to the browser; test send; a background **dispatcher** sends queued messages
  every 30 seconds when turned on, retries failures after 1, 5, 15 and 60 minutes and marks them
  failed after five attempts; "Send queued now" button.
- Users, roles & permission matrix, audit log, sign-in activity, settings (profile, branding,
  theme colour, sessions, fee heads, campuses), calendar with tentative Islamic dates.
- Global search (Ctrl+K), notification center (live alerts), keyboard shortcuts (`g d`, `g s`,
  `g a`, `g f`, `g n`, `g e` exams, `g o` documents, `g t` timetable, `g h` homework, `g i` inspection,
  `g l` leave, `g b` library, `g r` transport, `g k` inventory, `g m` messages, `/`), dark mode, collapsible sidebar, English/Urdu with RTL.

## PostgreSQL (2026-12-09)
- PostgreSQL 17.12 installed on this PC; the app now runs on database `sms`, tests on `sms_test`.
- Demo school copied from SQLite with the new `app.copy_sqlite_to_postgres` tool; SQLite backup
  kept at `backend/data/backups/sms-before-postgres-*.db`, and the original `data/sms.db` is untouched apart from
  the additive index migration.
- Full suite passes on both databases; a concurrency defect (duplicate wallet reference under
  simultaneous submission) was found and fixed. See TESTING_REPORT.md.

## Phase 4 decisions and assumptions
- **Cash basis.** Income is counted when money is received and expenses when paid. Salary expense
  = salary paid + advances recovered from salary; other payroll deductions (absence, EOBI…) simply
  reduce the cost. Unpaid salaries and bills appear as payables, unpaid fees as receivables.
- **No double counting.** Each fee receipt, refund, salary payment and advance has at most one
  posted cashbook entry (partial unique index on `source_type, source_id`). The categories
  *Fee income*, *Salaries & wages* and *Staff advances* are reserved for these automatic postings
  and cannot be used by hand. A test module checks, over the whole database, that fee income =
  receipts − refunds, salary expense = payments + recoveries, staff-advance balance = loans
  outstanding, and account balances add up.
- **Corrections** never edit or delete: a reversing entry is added. Fee and payroll postings are
  corrected only from their own screens so both sides stay in step.
- **Bonus metric:** the result-based default scheme uses a score the principal enters each month
  (e.g. class pass %), because exam results arrive in Phase 5; once exams exist the score can be
  filled from results. An attendance-based metric is computed automatically.
- **Refunds** are paid only from a student's advance credit (never from paid vouchers).
- Financial year start month comes from the school profile (default July, Pakistan's fiscal year).
- Receipts recorded before the accounts module existed are posted on start-up (once).

## Phase 5 decisions and assumptions
- **Grace marks** are a separate, audited figure per paper (never typed into the marks), capped by
  the exam's maximum and by the paper's full marks; absent students cannot receive grace.
- **Positions** use competition ranking on percentage. By default only passed students are ranked
  (common practice in Pakistani schools); an exam can rank failed students too.
- **Attendance on report cards** = present + late + half-days ÷ 2, over working days in the exam's
  attendance period (defaults to the session start up to the exam's end).
- **Annual result** weights must add up to 100 and all exams must belong to one session; when a
  student missed an exam the weights of the remaining exams are rescaled.
- **Verification address:** QR codes point to the address set in *Documents → Certificate
  templates* (e.g. the school's public URL); until it is set, the address the app is opened on is
  used, which only works inside the school network.
- The live database was backed up to `backend/data/backups/sms-before-phase5-20261209-125045.dump`
  before the additive Phase 5 migration (`5812ab5767e2`, 10 new tables, nothing dropped).
- The demo seed now maps subjects to classes and creates a compiled "First Term Examination"
  awaiting approval, compiled by the fictional *exams* user, so the approval step can be shown.
  The live database (seeded earlier) has no class-subject mappings: assign subjects on the
  Classes page before creating an exam there.

## Phase 6 decisions and assumptions
- **Leave year** = the academic session. Balances count approved and pending requests, so two
  requests cannot overspend a balance. Leave without pay has no limit and is marked *absent* in
  staff attendance, so payroll deducts it; paid leave is marked *leave* (paid).
- **Payroll lock:** leave cannot be approved or cancelled for a month whose payroll is approved;
  reopen the payroll first. Days already worked (present / late / half day) are never overwritten.
- **Approval** needs the new *employees.approve* permission (principal and administrator), also
  used for leave types, evaluation criteria, evaluations and separations.
- **Separation effects** apply only once the last working day has passed; nothing is deleted
  (records, attendance and payroll history stay).
- **Timetable generation** is a greedy search with seeded random restarts (repeatable results).
  It never places a clash; whatever it cannot fit is listed for manual placement. A class's room
  is used when a room with the same name as the class's room field exists.
- **Teachers and inspection:** teachers have no *inspection.* permissions; they can still record
  and view student checks and print student sheets through their homework permissions, limited to
  their own classes. Inspections and teacher performance stay with management.
- **Monitoring sheets:** "month" means the school days of that calendar month (weekly offs and
  calendar holidays skipped); weekly checklists get one column per week, monthly ones one per
  month.
- **Urdu in PDFs:** an in-house shaper joins letters and lays lines out right to left using a
  system font (Arial/Tahoma on Windows), used for the diary. It is not Nastaliq; other PDFs are
  still English-only.
- The live database was backed up to `backend/data/backups/sms-before-phase6-20261209-171752.dump`
  before the additive Phase 6 migration (`004d6b2f7544`, 18 new tables, nothing dropped). Default
  leave types, bell schedule and checklists were created; rooms, allocations and timetables are
  for the school to enter. Existing roles were not changed: grant *inspection.* permissions to any
  custom role that should inspect.
- The demo seed builds a full timetable for every class, but with only eight fictional teachers
  the primary classes have no teacher on most periods.

## Phase 7 decisions and assumptions
- **Library fines** are charged when a book is returned or reported lost, never accrued daily, so
  a book still out shows a "fine so far". Fines count as income only when collected (cash basis)
  and post exactly once (`source_type = library_fine`). Reporting a book lost also ends its late
  fine at the reporting date.
- **Transport fee** = one full month for any month in which the student used school transport for
  at least one day; when the route changed in a month, the later route's fee applies. The fee is
  fixed on the assignment (suggested from the stop, else the route), so changing a route's fee does
  not change existing riders. Vouchers already generated are not altered; regenerate them if a
  student joins transport after generation.
- **Capacity** comes from the vehicle's seats; a route without a vehicle has no limit. A vehicle's
  seats cannot be cut below its current riders, and a vehicle used by an active route cannot be
  deactivated.
- **Inventory** cost uses the weighted average of receipts with a cost; issues and write-offs are
  valued at the average cost at that moment. Purchases reach Accounts only when "paid now" is
  ticked (otherwise enter a supplier bill in Accounts). Write-offs and stock counts need a reason.
- **Messaging** stays offline-first: nothing leaves the PC until a provider is configured *and*
  automatic sending is turned on (or someone presses "Send queued now"). Provider settings are per
  campus and stored in the school profile. Messages to the whole school or to all staff need
  *communication.approve*; one broadcast is limited to 3,000 messages. WhatsApp free-form text only
  reaches parents who messaged the school number in the last 24 hours (a WhatsApp rule); approved
  template messages are not built yet.
- **Roles:** new *store keeper* role (inventory); the librarian uses *library.approve* for waivers,
  overrides and library rules; the transport manager can now view classes.
- The live database was backed up to `backend/data/backups/sms-before-phase7-20261209-213110.dump`
  before the additive Phase 7 migration (`8c3edefe2f3c`, 13 new tables and one new outbox column,
  nothing dropped). Default library and inventory categories and the *Library fines* income
  category are created when the server starts. The demo seed adds vehicles, routes and riders,
  books and loans (two overdue), store items, and a *library* demo user.
- Unknown `/api/...` addresses now return 404 instead of the app's HTML page. Found while testing
  the SMS gateway: a wrong gateway address on this server looked like a successful send.

## Release 0.7.2 (2026-12-10)
- **Fix:** installed copies of 0.7.1 stopped at start-up ("The school server is not running"): the
  packaged program left out reportlab's barcode modules. All reportlab modules are now bundled, and the
  packaged `sms-server.exe` itself was tested (starts, activates, completes setup, renders a PDF).
  Replace every 0.7.1 installer you handed out with its 0.7.2 build.
- Trial licenses (N days from first start on each PC, no grace), `-Months` keys.
- Clearly visible hover/entrance animations: sidebar, cards, fields, badges, menus, tabs, checkboxes,
  avatar and header icons, links, empty states, toasts (all off under reduced motion).
- Tests: 114 passed on SQLite, 108 on PostgreSQL; frontend type check and tests pass.

## Pending tasks (next, in order)
1. Phase 8: parent & student portals (children's attendance, fees, results, homework, diary,
   library loans and transport on one screen; fee voucher download).
2. Buy a code-signing certificate (Certum Standard Code Signing in the cloud is the cheapest fit for
   Pakistan) and rebuild the installers signed, so Smart App Control lets them run. Signing is already
   wired into the build (`installer/signing.json`).
3. Phase 10 (done): ✅ Windows installer (Inno Setup + PyInstaller, SQLite), license keys (Ed25519, per school, expiry + grace, campus limit), auto-start task, firewall rule, pre-upgrade backup, daily automatic backups with rotation + copy to USB/second disk, Backups page (back up now, download, upload, restore with automatic undo copy), restore-on-new-PC from the setup screen, per-school installers with the key built in, 30-day trial
   installer counting from installation (`-TrialDays`), `-Months` keys, `scripts/install-here.ps1` to install
   from source on a PC where the unsigned installer is blocked — see SELLING.md. ⏳ Electron shell,
   Docker Compose, online (hosted) deployment.
4. WhatsApp approved-template messages; delivery reports from providers.
5. Bank statement import/reconciliation; fill bonus scores from exam results.
6. Complete Urdu translation of page bodies; Playwright end-to-end tests.
7. Timetable: per-day bell schedules (short Friday) and room capacity checks.
8. Show a student's transport route and library loans on the student profile.

## Known limitations
- PDFs other than the school diary are English-only; Urdu in the diary uses a naskh-style system
  font, not Nastaliq. Exam types already carry Urdu names for the screens.
- Messages are sent only once a provider is set up on *Messages → Settings*; until then they wait in
  the outbox (they can be exported to Excel and marked as sent). Delivery reports are not read back.
- Board (BISE) result formats and roll-number import are not covered; results are school-internal.
- Rate limiter is in-process; use a shared store if ever running multiple server processes.
- Payroll statutory items (income tax slabs, EOBI/PESSI rates) are entered as fixed salary-structure
  deductions; there is no automatic tax calculator yet.
- Parent/student accounts can sign in but see a "portal coming in Phase 8" page, so parent access to
  homework and the diary is through the queued diary messages until then.
- Timetables are per session and weekly; there is no rotating (A/B week) timetable or per-day bell
  schedule (e.g. a shorter Friday).
