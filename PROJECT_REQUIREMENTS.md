# Project Requirements

Condensed from the master specification. Each requirement is mapped to a delivery phase.
Status legend: ✅ done · 🟡 partial · ⏳ not started.

## Non-functional
| Requirement | Phase | Status |
|---|---|---|
| Real database behind every screen, no mock data | all | ✅ (for built modules) |
| PostgreSQL + SQLAlchemy + Alembic migrations | 1–2 | ✅ PostgreSQL 17, full test suite passing incl. concurrency |
| JWT auth with refresh-token rotation, Argon2id | 2 | ✅ |
| Granular RBAC enforced on the backend (view/create/edit/delete/approve/print/export) | 2 | ✅ |
| Teachers limited to assigned sections; parents to own children | 2 | ✅ teachers · 🟡 parent scoping helper exists, portal not built |
| Multi-campus with strict data isolation | 2 | ✅ |
| Audit log, login activity | 2 | ✅ |
| Rate limiting, account lockout, security headers, secure uploads | 2/9 | ✅ |
| Optional 2FA | 9 | ⏳ (fields exist on `users`) |
| English + Urdu with RTL | 1 | 🟡 shell, navigation, key labels; page bodies mostly English |
| Light/dark mode, accent themes, keyboard shortcuts, global search | 1 | ✅ |
| Offline operation on LAN | 1 | ✅ (no external calls unless a message provider is set up and sending is turned on) |
| Backups (scheduled, manual, encrypted, verified), restore | 10 | ⏳ |
| Windows installer (.exe), auto-start at boot, per-school license keys (see SELLING.md) | 10 | ✅ installer, license keys, auto-start, firewall, pre-upgrade backups · ⏳ code signing, Electron shell |
| Docker / Docker Compose | 10 | ⏳ |

## Functional modules
| # | Module | Phase | Status |
|---|---|---|---|
| 4 | Dashboard (live statistics, charts, events, birthdays, activity) | 3 | ✅ income/expenses from Accounts |
| 5 | Student admission & management | 3 | ✅ admission, auto numbers, guardians/siblings, documents, photo, search, Excel import/export, transfer, promotion, withdrawal + SLC number, soft delete, history, printable admission form, ID card, certificates (Phase 5) |
| 6 | Classes, sections, subjects, class teachers, capacity, roll numbers, sessions | 3 | ✅ · rooms and labs managed with the timetable (Phase 6) |
| 7 | Attendance (students & staff), corrections with approval, registers | 3 | ✅ daily/bulk, monthly, weekly API, class summary, individual history, %, parent alerts (queued), A4-landscape register PDF (day range, blank) · ⏳ QR/biometric |
| 8 | Fee management | 4 | ✅ heads, class & individual structures, monthly generation (no duplicates), discounts/scholarships/sibling discount, partial & advance payments, arrears, late fines & waivers, cash/bank/Easypaisa/JazzCash, idempotent payments, reversals, cancellations, append-only ledger, vouchers & receipts PDF, daily/period collection, defaulters, reminders (queued), refunds of advance credit, installment plans, Excel export of collection & defaulters |
| 9 | Examinations & results | 5 | ✅ exam types (default + custom), scheduling & date sheets, theory/practical/oral marks, pass marks, grace marks with authorisation, absent, automatic %, configurable grading & GPA, class/section/subject positions, compile → approve → publish, reopen with reason, report cards (A4 portrait/landscape, configurable), roll-number slips, performance history, subject analysis, class comparison, weighted annual result & combined report card, Excel export · ⏳ board (BISE) formats |
| 10 | Teacher & staff management | 6 | ✅ registration, photo, personal info, qualification, experience, designation, assigned classes and subjects, employment documents, salary (permission-guarded), attendance, leave (types, balances, apply/approve/reject/cancel, payroll-aware), performance evaluation, ID card, experience certificate, resignation/termination/retirement records, login link |
| 11 | Payroll & bonus system | 4 | ✅ salary structure, allowances, deductions, overtime, attendance & late deductions, advances, loans, monthly generation, adjustments, maker-checker approval, reopen, partial/bulk payment, reversals, payslip PDF, Excel sheet, history, outstanding salary, configurable bonus schemes (default 60/80/100 %) · ⏳ automatic income-tax slabs |
| 12 | Timetable | 6 | ✅ class, teacher and room timetables, subject allocation, period length, breaks, assembly, opening/closing times, working days, rooms, automatic clash-free generation (locked periods kept), manual editing with conflict detection, conflict check, substitutes for absent teachers, printable weekly timetables and arrangement sheets · ⏳ per-day bell schedules |
| 13 | Homework & diary | 6 | ✅ daily homework, subject-wise work, classwork, weekly and monthly plans, holiday homework, submission tracking, teacher feedback, attachments, printable diary, English and Urdu (incl. Urdu in the PDF), diary sent to parents (queued, consent-aware) · ⏳ parent portal view (Phase 8) |
| 14 | Inspection & monitoring | 6 | ✅ daily, weekly and monthly checklists (editable), teacher performance report, notebook and homework checking, cleanliness, discipline, punctuality, lesson planning, syllabus completion, uniform, individual student progress, printable weekly/monthly monitoring sheets (≥ 20 student rows, configurable date columns, remarks, signatures) and checklist sheets |
| 15 | Accounts & finance | 4 | ✅ income & expense records and categories, RV/PV/TV vouchers, cashbook/ledger, bank, wallet & petty cash accounts, transfers, bills payable, receivables (fee aging, advances), monthly statement, income & expenditure (P&L), annual report, audit log, PDF/Excel · ⏳ bank reconciliation |
| 16 | Library | 7 | ✅ catalogue & copies (accession numbers, ISBN check), issue/return/renew for students and staff, limits, due dates, late and lost-book fines posted to Accounts, waivers, overdue reminders, Excel |
| 17 | Transport | 7 | ✅ vehicles & document expiry alerts, routes & stops, capacity, student assignment & route change, transport fee on monthly vouchers, rider lists (PDF/Excel), vehicle expenses posted to Accounts |
| 18 | Inventory | 7 | ✅ categories, items, purchases/donations/returns, issue to staff/class/office, write-offs, stock counts, no negative stock, weighted-average cost, low-stock alerts, paid purchases posted to Accounts, count sheet PDF, Excel |
| 19 | Parent & student portals | 8 | ⏳ |
| 20 | Communication center | 7 | ✅ outbox with retry/cancel/mark sent and Excel export, broadcast to sections/classes/routes/students/staff/numbers with placeholders and preview, consent-aware routing, EN/UR template editor, HTTP SMS gateway, WhatsApp Business Cloud API, SMTP email, background dispatcher with retries · ⏳ WhatsApp approved templates, delivery reports |
| 21 | Calendar & events | 3 | ✅ incl. tentative Islamic dates |
| 22 | Document & certificate generator | 5 | ✅ admission form, student & employee ID cards, result cards, date sheets, roll-number slips, SLC, character, bonafide and experience certificates (editable templates), PTM notices, letterheads/letters, logo, signature & stamp images, QR verification, serial numbers, margins & orientation, PDF/print, duplicate & revoked marking; fee voucher, receipt, salary slip, attendance register from earlier phases; timetables, diary, monitoring and inspection sheets (Phase 6) · ⏳ Urdu in PDFs other than the diary |
| 23 | Roles & permissions UI | 2 | ✅ |
| 24 | Reports center | 9 | 🟡 fee collection, defaulters, attendance · ⏳ central report hub with PDF/Excel/CSV |
| 25 | Settings | 2 | ✅ profile, branding uploads, theme, sessions, fee heads, campuses, fee policy , grading scales, exam types, report-card layout, certificate templates, QR verification address · ⏳ notification and backup preferences |

## Assumptions recorded
- Academic session defaults to April–March (common in Pakistan); configurable.
- Late fine = configured PKR/day after the due date, capped at 30 days; waivers need approval permission.
- Sibling discount applies to every sibling except the earliest-admitted one.
- Attendance %: present & late = 1, half day = 0.5, leave/absent = 0, holidays excluded.
- Attendance for past dates is locked; changes go through a correction request approved by
  someone other than the requester.
- Financial records are never edited or deleted — they are reversed or cancelled with a reason.
- Accounts use cash basis; financial year starts in July (configurable in the school profile).
- Per-day salary = basic ÷ 30 by default (configurable; 0 = days in the month); every 3 late
  arrivals = 1 day's deduction (configurable); approved leave is paid.
- Payroll needs two people: one prepares, a different one with approval rights approves.
- Advances are recovered in full from the next approved payroll; loans in fixed installments.
- Default grading (editable): A1 ≥ 80 %, A ≥ 70, B ≥ 60, C ≥ 50, D ≥ 40, E ≥ 33, F below 33; pass
  mark 33 % per subject and overall.
- A student passes an exam only if every subject is passed and the overall % reaches the exam's pass %.
- Positions: competition ranking on percentage; only passed students are ranked unless the exam
  is set to rank everyone. Grace marks need approval permission and a reason.
- Results are approved by someone other than the person who compiled them, then published.
- Leave balances run per academic session; pending requests count against the balance; nobody
  approves their own leave; leave cannot change a month whose payroll is approved.
- Leave days = working days (weekly offs and calendar holidays excluded); default week Mon–Sat.
- A timetable never double-books a teacher, class or room (enforced by the database as well).
- Monitoring sheets have at least 20 student rows; "month" means that month's school days.
- An SLC is issued only to a withdrawn student, once (reissues get a new serial and the old one is
  revoked first); outstanding dues block it unless overridden by someone with fee-approval rights.
- Library fines are charged on return (default PKR 5/day, cap PKR 200); a lost book is charged at
  its recorded price; a borrower with an overdue book or unpaid fine cannot borrow (librarian override).
- The transport fee is charged for a whole month if the student rode on any day of it; the fee is
  fixed per assignment (suggested from the stop or route).
- Inventory is valued at weighted-average cost; stock can never go negative.
- Messages leave the PC only after a provider is configured and sending is turned on.
