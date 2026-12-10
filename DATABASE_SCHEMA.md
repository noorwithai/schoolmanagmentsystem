# Database Schema

82 tables, created by `backend/alembic/versions/9828e16ebfdc_initial_schema.py`;
`b41d7c2e9a10_unique_posted_payment_reference.py` adds a partial unique index on payments;
`c7a2f9e41d55_accounts_payroll_refunds_installments.py` adds accounts, payroll, refunds and
installments (15 tables, payroll policy columns on `school_profiles`);
`5812ab5767e2_exams_results_documents.py` adds examinations, results and documents (10 tables);
`004d6b2f7544_staff_timetable_homework_inspection.py` adds staff, leave, timetable, homework and
inspection (18 tables);
`8c3edefe2f3c_library_transport_inventory_messaging.py` adds library, transport and inventory
(13 tables) and `outbox_messages.provider_ref`.
All constraint names follow a fixed convention (see `app/core/database.py`) so migrations are
portable between PostgreSQL and SQLite. Campus-owned tables carry `campus_id` (indexed) for
isolation; most carry `created_at`/`updated_at`; people records use soft deletion (`deleted_at`).

## ER diagram (core relationships)

```mermaid
erDiagram
    campuses ||--|| school_profiles : has
    campuses ||--o{ academic_sessions : has
    campuses ||--o{ classes : has
    classes ||--o{ sections : has
    classes ||--o{ class_subjects : teaches
    subjects ||--o{ class_subjects : in
    employees ||--o{ sections : "class teacher"
    employees ||--o{ teacher_assignments : assigned
    sections ||--o{ teacher_assignments : for
    users ||--o| employees : "login of"
    users ||--o| guardians : "portal login of"
    users }o--o{ roles : user_roles
    roles }o--o{ permissions : role_permissions
    users ||--o{ refresh_tokens : owns
    students ||--o{ enrollments : "placed via"
    sections ||--o{ enrollments : contains
    academic_sessions ||--o{ enrollments : in
    students ||--o{ student_guardians : has
    guardians ||--o{ student_guardians : of
    students ||--o{ student_documents : has
    students ||--o{ student_attendance : marked
    employees ||--o{ employee_attendance : marked
    fee_heads ||--o{ fee_structures : priced
    classes ||--o{ fee_structures : priced
    students ||--o{ student_fee_overrides : has
    students ||--o{ fee_invoices : billed
    fee_invoices ||--o{ fee_invoice_items : lines
    students ||--o{ fee_payments : pays
    fee_payments ||--o{ fee_payment_allocations : "applied by"
    fee_invoices ||--o{ fee_payment_allocations : "paid by"
    students ||--o{ student_ledger : account
    students ||--o{ fee_refunds : refunded
    fee_refunds ||--o{ fee_payment_allocations : "paid from"
    fee_invoices ||--o{ fee_installments : "split into"
    finance_accounts ||--o{ finance_entries : holds
    finance_categories ||--o{ finance_entries : classifies
    finance_bills ||--o{ finance_entries : "paid by"
    employees ||--o{ salary_components : earns
    employees ||--o{ employee_loans : borrows
    payroll_runs ||--o{ payslips : contains
    payslips ||--o{ payslip_lines : lines
    payslips ||--o{ salary_payments : "paid by"
    bonus_schemes ||--o{ bonus_tiers : tiers
    bonus_schemes ||--o{ performance_scores : scores
    exam_types ||--o{ exams : "type of"
    grading_scales ||--o{ grade_bands : bands
    grading_scales ||--o{ exams : grades
    academic_sessions ||--o{ exams : in
    exams ||--o{ exam_papers : papers
    exam_papers ||--o{ exam_marks : marks
    students ||--o{ exam_marks : scored
    exams ||--o{ exam_results : results
    exam_results ||--o{ exam_result_subjects : subjects
    document_templates ||--o{ issued_documents : "wording for"
```

## Tables

### Organisation & security
| Table | Purpose | Key constraints |
|---|---|---|
| `campuses` | campuses / branches | unique `name`, `code` |
| `school_profiles` | branding & policy per campus (name, logo, currency, fee due day, late fee, sibling discount…) | unique `campus_id` |
| `academic_sessions` | e.g. 2026-2027; one `is_current` per campus (enforced in service) | unique `(campus_id, name)` |
| `users` | login accounts; `campus_id NULL` = organisation-level | unique `username`, `email`; `token_version`, lockout fields, 2FA fields |
| `roles`, `permissions`, `user_roles`, `role_permissions` | RBAC | unique codes |
| `refresh_tokens` | hashed refresh tokens with family id | unique `token_hash` |
| `login_activities` | every sign-in attempt | indexed `created_at` |
| `audit_logs` | who changed what (JSON diff) | indexed `entity_type`, `created_at` |
| `counters` | per-campus sequences (admission, GR, receipt, invoice, SLC, employee) | PK `(campus_id, key)` |
| `notifications` | in-app notifications (reserved; live alerts are computed) | |

### Academics
| Table | Purpose | Key constraints |
|---|---|---|
| `classes` | Playgroup … Class 10 (+ custom) | unique `(campus_id, name)` |
| `sections` | sections with capacity, room, class teacher | unique `(class_id, name)`, `capacity > 0` |
| `subjects`, `class_subjects` | subject catalogue & assignment | unique `(campus_id, code)`, `(class_id, subject_id)` |
| `employees` | staff master record | unique `(campus_id, employee_no)`, unique `user_id` |
| `teacher_assignments` | teacher ↔ section (↔ subject) per session — drives data scope | unique `(session, section, subject, employee)` |
| `fee_categories` | Regular / Staff child / Scholarship… with discount % | unique `(campus_id, name)` |
| `guardians` | parents/guardians, consent flags | indexed `cnic`, `phone` |
| `students` | student master record | unique `(campus_id, admission_no)`, `(campus_id, gr_no)`, `0 ≤ discount ≤ 100` |
| `student_guardians` | links (siblings share a guardian) | unique `(student_id, guardian_id)` |
| `enrollments` | placement history (admission, transfer, promotion, withdrawal) | unique `(student, session, section)`; roll uniqueness among active rows enforced in service |
| `student_documents` | uploaded files metadata | |

### Attendance & calendar
| Table | Purpose | Key constraints |
|---|---|---|
| `student_attendance` | one row per student per day | unique `(student_id, date)` |
| `employee_attendance` | one row per employee per day, check-in/out | unique `(employee_id, date)` |
| `attendance_corrections` | requested changes to locked days; pending/approved/rejected | |
| `calendar_events` | holidays, exams, PTMs…; `is_holiday`, `is_tentative` | |

### Fees
| Table | Purpose | Key constraints |
|---|---|---|
| `fee_heads` | Admission, Tuition, Exam, Transport… with frequency | unique `(campus_id, code)` |
| `fee_structures` | class-wise amount per head per session | unique `(session, class, head)`, `amount ≥ 0` |
| `student_fee_overrides` | individual fee structure | unique `(student, session, head)` |
| `fee_invoices` | vouchers; gross, discount, fine, net, paid, status | unique `(campus_id, invoice_no)`, **unique `(student_id, period, kind)`**, `net ≥ 0`, `paid ≥ 0` |
| `fee_invoice_items` | voucher lines | |
| `fee_payments` | receipts; method, reference, posted/reversed | unique `(campus_id, receipt_no)`, **unique `idempotency_key`**, **unique `(campus_id, method, reference)` among posted non-cash payments** (partial index), `amount > 0` |
| `fee_payment_allocations` | how a payment was applied to vouchers or a refund | `amount > 0`, exactly one of `invoice_id` / `refund_id` |
| `fee_refunds` | refunds of advance credit (RFD-year-seq) | unique `(campus_id, refund_no)`, unique `idempotency_key` |
| `fee_installments` | installment plan of a voucher | unique `(invoice_id, seq)` |
| `student_ledger` | append-only debits/credits | FK to invoice/payment |

### Accounts
| Table | Purpose | Key constraints |
|---|---|---|
| `finance_accounts` | cash, petty cash, bank, wallet accounts; opening balance; payment methods received | unique `(campus_id, code)` |
| `finance_categories` | income / expense / balance categories; system ones reserved | unique `(campus_id, code)` |
| `finance_entries` | the cashbook: one row per money movement or adjustment; voucher numbers RV/PV/TV/JV-year-seq (both legs of a transfer share one) | unique `idempotency_key`, **unique `(campus_id, source_type, source_id)` among posted system entries** (partial index), checks: amounts ≥ 0, money in one direction only, rows without an account must be adjustments |
| `finance_bills` | supplier bills payable (BILL-year-seq) | unique `(campus_id, bill_no)`, `amount > 0`, `paid ≥ 0` (overpayment refused under a row lock) |

### Payroll
| Table | Purpose | Key constraints |
|---|---|---|
| `salary_components` | recurring allowances/deductions per employee | `amount ≥ 0` |
| `employee_loans` | advances and loans (ADV-/LN-year-seq), recovered amount, status | unique `(campus_id, loan_no)`, `0 ≤ recovered ≤ amount`, installment > 0 |
| `bonus_schemes`, `bonus_tiers` | configurable bonus rules and thresholds | unique `(campus_id, name)`, unique `(scheme_id, threshold)` |
| `performance_scores` | monthly score per employee per scheme | unique `(scheme_id, employee_id, period)` |
| `payroll_runs` | one payroll per campus per month; draft/approved, preparer and approver | unique `(campus_id, period)` |
| `payslips` | per employee per run: attendance tally, gross, deductions, net, paid | unique `(run_id, employee_id)`, unique `(campus_id, slip_no)`, `net ≥ 0`, **`0 ≤ paid ≤ net`** |
| `payslip_lines` | earnings/deductions (BASIC, ALLOW, OT, BONUS, ABSENT, HALFDAY, LATE, COMP, LOAN, MANUAL) | |
| `salary_payments` | salary paid, posted/reversed | unique `idempotency_key`, `amount > 0` |

### Examinations & results
| Table | Purpose | Key constraints |
|---|---|---|
| `exam_types` | first term, mid term, final, monthly… (EN/UR names), custom types | unique `(campus_id, code)` |
| `grading_scales`, `grade_bands` | grade bands with minimum %, optional GPA and remark | unique `(campus_id, name)`; per scale unique `grade` and unique `min_percent`; `0 ≤ min_percent ≤ 100`, `0 ≤ gpa ≤ 5` |
| `exams` | exam per session: dates, scale, pass %, max grace per paper, `rank_failed`, attendance period, status open/compiled/approved/published with who/when | unique `(campus_id, session_id, name)`, `end_date ≥ start_date`, `0 ≤ pass_percent ≤ 100`, `max_grace_marks ≥ 0` |
| `exam_papers` | one paper per exam, class and subject: theory/practical/oral maximums, pass marks, date and time | unique `(exam_id, class_id, subject_id)`, maximums ≥ 0 with total > 0, `0 ≤ pass_marks ≤ total` |
| `exam_marks` | marks per paper and student: parts, `is_absent`, grace with reason and approver, remarks | unique `(paper_id, student_id)`, marks ≥ 0, `grace ≥ 0` (upper limits enforced under a row lock on the exam) |
| `exam_results` | compiled result per student: totals, %, grade, GPA, pass/fail, failed subjects, section/class positions, attendance, teacher/principal remarks | unique `(exam_id, student_id)`, unique `verification_code` |
| `exam_result_subjects` | per-subject snapshot: marks, %, grade, passed, subject position | unique `(result_id, paper_id)` |

Compiling replaces `exam_result_subjects` and recalculates `exam_results` in place, so remarks and
verification codes survive a reopen/recompile.

### Documents
| Table | Purpose | Key constraints |
|---|---|---|
| `document_templates` | editable wording of SLC, character, bonafide and experience certificates; orientation, margin, QR/stamp/signature switches | unique `(campus_id, doc_type)` |
| `issued_documents` | register of certificates and ID cards: serial, person (`subject_type`, `subject_id`), frozen wording and facts (JSON), verification code, print count, issued/revoked with reason | unique `(campus_id, serial_no)`, unique `verification_code` |

### Staff & leave
| Table | Purpose | Key constraints |
|---|---|---|
| `employee_documents` | employment documents (CNIC, degree, contract…) uploaded per employee | |
| `leave_types` | casual, sick, maternity, leave without pay… (EN/UR names), days per session, paid flag | unique `(campus_id, code)`, `0 ≤ days_per_year ≤ 366` |
| `leave_applications` | LV-year-seq; dates, working days, reason, status pending/approved/rejected/cancelled with who/when/note | unique `(campus_id, leave_no)`, `end_date ≥ start_date`, `days > 0` (overlap and balance checked under a row lock on the employee) |
| `staff_evaluations` | appraisal: period, criteria scores (JSON), strengths, improvements, percentage | `0 ≤ percent ≤ 100` |
| `employee_separations` | resignation / termination / retirement / contract end: notice, last working day, reason, applied/cancelled | `last_working_day ≥ notice_date` |

Approved leave is written to `employee_attendance` (status `leave` or `absent`) so payroll reads it.

### Timetable
| Table | Purpose | Key constraints |
|---|---|---|
| `rooms` | classrooms, labs, library, hall… with capacity | unique `(campus_id, name)`, `capacity ≥ 0` |
| `bell_periods` | the day's slots: assembly / period / break with start and end time | unique `(campus_id, seq)`, `end_time > start_time` |
| `timetable_allocations` | per session, class and subject: teacher, room, periods a week | unique `(session_id, section_id, subject_id)`, `1 ≤ periods_per_week ≤ 48` |
| `timetable_entries` | placed periods: class, weekday, slot, subject, teacher, room, locked | **unique `(session, section, weekday, period)`; unique `(session, teacher, weekday, period)` and `(session, room, weekday, period)` where set (partial indexes)**, `0 ≤ weekday ≤ 6` |
| `timetable_substitutions` | substitute teacher for one entry on one date | unique `(on_date, entry_id)`, unique `(on_date, period_id, substitute_id)` |

### Homework & diary
| Table | Purpose | Key constraints |
|---|---|---|
| `homework` | homework, classwork, holiday homework, weekly/monthly plans per class (and subject), EN/UR, dates, submission flag, when sent to parents | `due_date ≥ assigned_on` |
| `homework_attachments` | up to five files per item (PDF/PNG/JPEG) | |
| `homework_submissions` | per student: status and teacher feedback | unique `(homework_id, student_id)` |

### Inspection & monitoring
| Table | Purpose | Key constraints |
|---|---|---|
| `inspection_templates` | checklists with frequency daily/weekly/monthly | unique `(campus_id, name)` |
| `inspection_items` | checklist items: label, category, scale (rating / yes-no / percent), max score, active | unique `(template_id, seq)`, `max_score > 0` |
| `inspections` | one inspection: date, teacher and/or class, subject, inspector, remarks, percentage | teacher or class required, `0 ≤ percent ≤ 100` |
| `inspection_scores` | score and remark per item | unique `(inspection_id, item_id)`, `score ≥ 0` |
| `student_observations` | student checks: notebook, homework, uniform, discipline, cleanliness, progress → good/fair/poor/absent | unique `(student_id, obs_date, category)` |

Bell schedule and working days live in `bell_periods` and `school_profiles.extra["working_days"]`;
evaluation criteria in `school_profiles.extra["evaluation_criteria"]`.

### Library
| Table | Purpose | Key constraints |
|---|---|---|
| `library_categories` | book categories | unique `(campus_id, name)` |
| `library_books` | titles: ISBN, author, publisher, edition, language, shelf, price | unique `(campus_id, isbn)` when ISBN set, `price ≥ 0` |
| `library_copies` | physical copies: accession number, condition, status (available / issued / lost / withdrawn) | unique `(campus_id, accession_no)` |
| `library_loans` | issue to a student **or** an employee: issued, due, returned dates, renewals, status | exactly one borrower, `due_date ≥ issued_on`, one open loan per copy (partial unique index) |
| `library_fines` | late / lost / damage fines: amount, days, paid or waived, receipt method, finance entry | unique `(loan_id, kind)`, `amount > 0` |

Library rules (loan days, limits, fine per day, cap, grace days, blocking) live in
`school_profiles.extra["library"]`.

### Transport
| Table | Purpose | Key constraints |
|---|---|---|
| `transport_vehicles` | registration, type, seats, owned/hired, driver & conductor, document expiry dates | unique `(campus_id, reg_no)`, `capacity > 0` |
| `transport_routes` | route name, vehicle, morning/afternoon departure, default monthly fee | unique `(campus_id, name)`, `monthly_fee ≥ 0` |
| `transport_stops` | ordered stops with pick-up/drop times and an optional fee | `monthly_fee ≥ 0` |
| `transport_assignments` | student on a route/stop from a start date (to an end date) with monthly fee, pick-up/drop flags | one active assignment per student (partial unique index), `end_date ≥ start_date` |
| `transport_expenses` | fuel, repairs, tyres, token tax…: amount, litres, odometer, money account, finance entry, cancellation | `amount > 0`, `litres > 0` |

### Inventory
| Table | Purpose | Key constraints |
|---|---|---|
| `inventory_categories` | store categories | unique `(campus_id, name)` |
| `inventory_items` | code, name, unit, location, re-order level, quantity on hand, average cost | unique `(campus_id, code)`, `quantity ≥ 0`, `avg_cost ≥ 0` |
| `inventory_movements` | numbered stock ledger: reason, signed quantity, balance after, unit cost, supplier/reference, issued to (employee / section / text), money account and finance entry for paid purchases | unique `(campus_id, movement_no)`, `quantity ≠ 0`, `balance_after ≥ 0` |

### Communication
| Table | Purpose | Key constraints |
|---|---|---|
| `message_templates` | EN/UR templates per campus | unique `(campus_id, code, language)` |
| `outbox_messages` | SMS/WhatsApp/email: status queued → sending → sent / failed / cancelled, attempts, next attempt, last error, provider reference | unique `dedupe_key` |

Provider settings (SMS gateway, WhatsApp Cloud API, SMTP, automatic sending on/off) live in
`school_profiles.extra["messaging"]`; they are never returned to the browser with their secrets.

## Migration policy
- Migrations only add or alter; destructive changes require a written data-migration plan.
- `scripts/start.ps1` runs `alembic upgrade head` on every start, so updates never recreate the database.
