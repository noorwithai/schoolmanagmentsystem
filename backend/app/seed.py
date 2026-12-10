"""Create a fully fictional demonstration school.

Usage:  python -m app.seed            (refuses if the database already has users)
All names, numbers and contacts below are invented. Demo passwords are random and
written to <data_dir>/demo_credentials.txt (never committed).
"""
from __future__ import annotations

import random
import secrets
import sys
import uuid
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import select

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.core.security import hash_password
from app.models import (
    AcademicSession,
    CalendarEvent,
    Campus,
    ClassSubject,
    Employee,
    FeeCategory,
    FeeHead,
    FeeStructure,
    Role,
    SchoolClass,
    SchoolProfile,
    Section,
    Student,
    StudentAttendance,
    Subject,
    TeacherAssignment,
    User,
)
from app.models.inventory import InventoryCategory, InventoryItem
from app.models.library import Book, BookCategory, BookCopy
from app.models.transport import RouteStop, TransportRoute, Vehicle
from app.services import exams as exam_svc
from app.services import inventory as inv_svc
from app.services import library as lib_svc
from app.services import transport as tr_svc
from app.services import fees as fee_svc
from app.services import students as st_svc
from app.services.bootstrap import initialize_school, is_initialized

BOYS = ["Ahmed", "Ali", "Hamza", "Usman", "Bilal", "Hassan", "Zain", "Saad", "Abdullah", "Ibrahim",
        "Talha", "Rayyan", "Arham", "Daniyal", "Shayan", "Haris", "Muneeb", "Fahad", "Omer", "Waleed"]
GIRLS = ["Ayesha", "Fatima", "Zainab", "Maryam", "Hira", "Iqra", "Aiza", "Hania", "Anaya", "Mahnoor",
         "Eman", "Khadija", "Laiba", "Areeba", "Noor", "Sana", "Alishba", "Javeria", "Rida", "Minahil"]
SURNAMES = ["Khan", "Ahmed", "Malik", "Butt", "Qureshi", "Sheikh", "Chaudhry", "Raza", "Siddiqui",
            "Abbasi", "Hashmi", "Mirza", "Awan", "Javed", "Iqbal", "Farooq", "Rana", "Bhatti"]
FATHERS = ["Muhammad", "Tariq", "Imran", "Kashif", "Naveed", "Asif", "Shahid", "Khalid", "Waqar",
           "Sajid", "Zubair", "Adnan", "Faisal", "Rizwan", "Nadeem", "Arshad"]
MOTHERS = ["Saima", "Nadia", "Rubina", "Shazia", "Asma", "Farah", "Uzma", "Sadia", "Amna", "Samina"]
AREAS = ["Model Town", "Johar Town", "Gulberg", "Township", "Faisal Town", "Iqbal Town", "Samanabad"]
SUBJECTS = [("English", "انگریزی", "ENG"), ("Urdu", "اردو", "URD"), ("Mathematics", "ریاضی", "MATH"),
            ("Science", "سائنس", "SCI"), ("Islamiat", "اسلامیات", "ISL"),
            ("Social Studies", "معاشرتی علوم", "SST"), ("Computer", "کمپیوٹر", "COMP"),
            ("General Knowledge", "معلومات عامہ", "GK")]
TEACHERS = [("Sana Farooq", "female", "Senior Teacher", "M.A. English"),
            ("Kamran Ali", "male", "Teacher", "M.Sc. Mathematics"),
            ("Rabia Noor", "female", "Teacher", "B.Ed., M.A. Urdu"),
            ("Faisal Mehmood", "male", "Teacher", "M.Sc. Physics"),
            ("Amina Tariq", "female", "Montessori Directress", "Montessori Diploma"),
            ("Usman Ghani", "male", "Computer Instructor", "BS Computer Science"),
            ("Nida Javed", "female", "Teacher", "M.A. Islamic Studies"),
            ("Bushra Saleem", "female", "Vice Principal", "M.Phil Education")]
STAFF = [("Ghulam Rasool", "male", "Peon"), ("Shabana Bibi", "female", "Aaya"),
         ("Akram Masih", "male", "Security Guard"), ("Zahid Hussain", "male", "Accounts Clerk")]
FEE_BY_CLASS = {"Playgroup": 3500, "Nursery": 3500, "Prep": 4000, "Class 1": 4500, "Class 2": 4500,
                "Class 3": 5000, "Class 4": 5000, "Class 5": 5500, "Class 6": 6000, "Class 7": 6000,
                "Class 8": 6500, "Class 9": 7500, "Class 10": 7500}


def phone(rng: random.Random) -> str:
    return f"03{rng.randint(0, 4)}{rng.randint(0, 9)}-{rng.randint(1000000, 9999999)}"


def cnic(rng: random.Random) -> str:
    return f"35202-{rng.randint(1000000, 9999999)}-{rng.randint(1, 9)}"


def _demo_exam(db, rng: random.Random, cid: int, session: AcademicSession, classes: list, user_id: int,
               today: date) -> None:
    """A first-term exam for every class, marks entered and compiled, waiting for the
    principal's approval, so the result workflow can be tried straight away."""
    end = max(today - timedelta(days=7), session.start_date)
    start = max(end - timedelta(days=6), session.start_date)
    exam_svc.ensure_defaults(db, cid)
    from app.models import Exam, ExamMark, ExamPaper, ExamType
    et = db.scalar(select(ExamType).where(ExamType.campus_id == cid, ExamType.code == "FIRST_TERM"))
    exam = Exam(campus_id=cid, session_id=session.id, exam_type_id=et.id,
                grading_scale_id=exam_svc.default_scale(db, cid).id, name="First Term Examination",
                start_date=start, end_date=end, created_by_id=user_id, status="open")
    db.add(exam)
    for c in classes:
        for i, sid in enumerate(db.scalars(select(ClassSubject.subject_id).where(ClassSubject.class_id == c.id)
                                           .order_by(ClassSubject.id))):
            code = db.get(Subject, sid).code
            theory, practical = (Decimal(50), Decimal(25)) if code == "COMP" else (Decimal(75 if c.display_order < 3 else 100), Decimal(0))
            exam.papers.append(ExamPaper(class_id=c.id, subject_id=sid, theory_max=theory, practical_max=practical,
                                         pass_marks=((theory + practical) * Decimal("0.33")).quantize(Decimal("1")),
                                         paper_date=min(start + timedelta(days=i), end), start_time="08:30",
                                         end_time="11:00"))
    db.flush()
    for sec in exam_svc.exam_sections(db, exam):
        papers = [p for p in exam.papers if p.class_id == sec.class_id]
        for _, st in exam_svc.roster(db, sec.id, session.id):
            ability = rng.uniform(0.35, 0.95)
            for p in papers:
                if rng.random() < 0.02:
                    db.add(ExamMark(paper_id=p.id, student_id=st.id, is_absent=True, entered_by_id=user_id))
                    continue
                def score(mx: Decimal) -> Decimal | None:
                    if not mx:
                        return None
                    return Decimal(max(0, min(int(mx), round(float(mx) * rng.gauss(ability, 0.12)))))
                db.add(ExamMark(paper_id=p.id, student_id=st.id, theory=score(p.theory_max),
                                practical=score(p.practical_max), entered_by_id=user_id))
    db.flush()
    exam_svc.compile_exam(db, exam, user_id)


def _demo_phase6(db, rng: random.Random, cid: int, session: AcademicSession, sections: list, employees: list,
                 teacher_emp: Employee, my_section: Section, user_ids: dict, today: date) -> None:
    """Rooms, subject teachers for Classes 8-10, a generated timetable, leave, evaluations,
    homework, inspections and notebook checks - all fictional."""
    from app.models import EmployeeAttendance
    from app.models.homework import Homework, HomeworkSubmission
    from app.models.inspection import Inspection, InspectionTemplate, StudentObservation
    from app.models.staff import LeaveApplication, LeaveType, StaffEvaluation
    from app.models.timetable import Room, TimetableAllocation
    from app.services import inspection as insp_svc
    from app.services import staff as staff_svc
    from app.services import timetable as tt_svc

    for sec in sections:
        db.add(Room(campus_id=cid, name=sec.room, kind="classroom", capacity=sec.capacity))
    lab = Room(campus_id=cid, name="Computer Lab", kind="lab", capacity=30)
    db.add_all([lab, Room(campus_id=cid, name="Science Lab", kind="lab", capacity=30),
                Room(campus_id=cid, name="Library", kind="library", capacity=40)])
    db.flush()
    by_name = {e.full_name: e for e in employees}
    teacher_for = {"ENG": "Bushra Saleem", "URD": "Rabia Noor", "MATH": "Kamran Ali", "SCI": "Faisal Mehmood",
                   "ISL": "Nida Javed", "SST": "Nida Javed", "COMP": "Usman Ghani"}
    senior = [sec for sec in sections if sec.school_class.name in ("Class 8", "Class 9", "Class 10")]
    for sec in senior:
        for sid in db.scalars(select(ClassSubject.subject_id).where(ClassSubject.class_id == sec.class_id)):
            db.add(TeacherAssignment(session_id=session.id, section_id=sec.id, subject_id=sid,
                                     employee_id=by_name[teacher_for[db.get(Subject, sid).code]].id))
    db.flush()
    ordered = tt_svc.section_order(db, cid)
    tt_svc.suggest_allocations(db, cid, session.id, [sec.id for sec in ordered])
    comp = db.scalar(select(Subject).where(Subject.campus_id == cid, Subject.code == "COMP"))
    for al in db.scalars(select(TimetableAllocation).where(TimetableAllocation.subject_id == comp.id)):
        al.room_id = lab.id
    db.flush()
    tt_svc.generate(db, cid, session.id, [sec.id for sec in ordered])

    # leave: approved (with attendance), pending and rejected
    types = {t.code: t for t in db.scalars(select(LeaveType).where(LeaveType.campus_id == cid))}
    admin_user = db.get(User, user_ids["principal"])
    nxt = today + timedelta(days=1)
    while nxt.weekday() > 5:
        nxt += timedelta(days=1)
    plan = [(by_name["Kamran Ali"], "SL", nxt, nxt, "Fever and flu", "approve"),
            (by_name["Rabia Noor"], "CL", nxt + timedelta(days=7), nxt + timedelta(days=8),
             "Sister's wedding in Multan", None),
            (by_name["Faisal Mehmood"], "CL", today - timedelta(days=20), today - timedelta(days=20),
             "Personal work", "reject")]
    for emp, code, a, b, why, action in plan:
        if not (session.start_date <= a and b <= session.end_date):
            continue
        app = staff_svc.apply_leave(db, cid, emp, types[code], a, b, why, user_ids["principal"])
        if action == "approve":
            staff_svc.approve_leave(db, cid, app.id, admin_user, "Get well soon")
        elif action == "reject":
            staff_svc.reject_leave(db, cid, app.id, admin_user, "Exam week; please choose another day")
    # staff attendance for the last 10 school days (absences and leave days stay as they are)
    d, n = today - timedelta(days=1), 0
    while n < 10 and d >= session.start_date:
        if d.weekday() < 6 and not staff_svc.holidays(db, cid, d, d):
            for e in employees:
                if db.scalar(select(EmployeeAttendance.id).where(EmployeeAttendance.employee_id == e.id,
                                                                 EmployeeAttendance.date == d)):
                    continue
                r = rng.random()
                db.add(EmployeeAttendance(campus_id=cid, employee_id=e.id, date=d,
                                          status="present" if r < 0.88 else "late" if r < 0.96 else "absent",
                                          check_in="07:50" if r < 0.88 else "08:20" if r < 0.96 else None))
            n += 1
        d -= timedelta(days=1)

    crit = staff_svc.evaluation_criteria(db, cid)
    for e in employees[:4]:
        scores = {c["key"]: rng.randint(3, 5) for c in crit}
        rows, pct = staff_svc.score_evaluation(crit, scores)
        db.add(StaffEvaluation(campus_id=cid, employee_id=e.id, eval_date=today - timedelta(days=12),
                               period_label="First Term", scores=rows, percent=pct,
                               strengths="Well-prepared lessons and good classroom control",
                               improvements="Use more activity-based learning", evaluator_id=user_ids["principal"]))

    # homework and diary for the class teacher's section
    subj = {s.code: s for s in db.scalars(select(Subject).where(Subject.campus_id == cid))}
    prev = today - timedelta(days=1)
    while prev.weekday() > 5:
        prev -= timedelta(days=1)
    items = [
        (prev, "ENG", "homework", "en", "Learn the poem", "Learn the first two stanzas of 'Twinkle Twinkle' by heart.", True),
        (today, "ENG", "homework", "en", "Alphabet practice", "Write capital letters A to J, two lines each.", True),
        (today, "URD", "homework", "ur", "حروف تہجی", "ا سے ے تک حروف کاپی میں ایک ایک سطر لکھیں۔", True),
        (today, "MATH", "classwork", "en", "Counting 1 to 20", "Counted objects and wrote numbers 1 to 20.", False),
        (today, None, "weekly_plan", "en", "This week", "Mon: colours; Tue: shapes; Wed: numbers; Thu: story time; Fri: art.", False),
    ]
    students = [st for _, st in exam_svc.roster(db, my_section.id, session.id)]
    for day, code, kind, lang, title, details, sub in items:
        if day < session.start_date:
            continue
        hw = Homework(campus_id=cid, session_id=session.id, section_id=my_section.id,
                      subject_id=subj[code].id if code else None, kind=kind, title=title, details=details,
                      language=lang, assigned_on=day,
                      due_date=day + timedelta(days=6 if kind == "weekly_plan" else 1),
                      requires_submission=sub, employee_id=teacher_emp.id, created_by_id=user_ids["teacher"])
        db.add(hw)
        db.flush()
        if day == prev and sub:
            for st in students:
                r = rng.random()
                db.add(HomeworkSubmission(homework_id=hw.id, student_id=st.id, checked_on=today,
                                          status="submitted" if r < 0.8 else "incomplete" if r < 0.92 else "not_submitted",
                                          feedback="Well done" if r < 0.3 else None, marked_by_id=user_ids["teacher"]))

    # inspections and notebook checks
    insp_svc.ensure_defaults(db, cid)
    tpls = {t.frequency: t for t in db.scalars(select(InspectionTemplate).where(InspectionTemplate.campus_id == cid))}
    for k, e in enumerate(employees[:5]):
        sec = next((s for s in sections if s.class_teacher_id == e.id), None)
        day = today - timedelta(days=k + 1)
        if day < session.start_date or day.weekday() == 6:
            continue
        values = {it.id: {"score": (1 if rng.random() < 0.85 else 0) if it.kind == "yes_no"
                          else rng.randint(3, it.max_score)} for it in tpls["daily"].items}
        i = Inspection(campus_id=cid, template_id=tpls["daily"].id, inspection_date=day, employee_id=e.id,
                       section_id=sec.id if sec else None, inspector_id=user_ids["principal"],
                       remarks="Class was attentive; board work neat.")
        db.add(i)
        db.flush()
        insp_svc.save_inspection(db, i, tpls["daily"], values)
    for e in (by_name["Kamran Ali"], by_name["Bushra Saleem"]):
        values = {it.id: {"score": rng.randint(55, 85) if it.kind == "percent" else
                          (1 if it.kind == "yes_no" else rng.randint(3, it.max_score))} for it in tpls["monthly"].items}
        i = Inspection(campus_id=cid, template_id=tpls["monthly"].id, inspection_date=today - timedelta(days=8),
                       employee_id=e.id, inspector_id=user_ids["principal"], remarks="Syllabus slightly behind plan.")
        db.add(i)
        db.flush()
        insp_svc.save_inspection(db, i, tpls["monthly"], values)
    for back in range(1, 4):
        day = today - timedelta(days=back)
        if day < session.start_date or day.weekday() == 6:
            continue
        for st in students:
            r = rng.random()
            db.add(StudentObservation(campus_id=cid, session_id=session.id, section_id=my_section.id,
                                      student_id=st.id, obs_date=day, category="notebook",
                                      rating="good" if r < 0.7 else "fair" if r < 0.9 else "poor",
                                      recorded_by_id=user_ids["teacher"]))
    db.flush()


def _demo_phase7(db, rng: random.Random, cid: int, students: list, employees: list, user_id: int,
                 today: date) -> None:
    """Library, transport and inventory demo records (all fictional)."""
    # transport: two vans on two routes, about twenty riders; their fee lands on the vouchers
    vans = [Vehicle(campus_id=cid, reg_no="LEB 4512", vehicle_type="coaster", make_model="Toyota Coaster",
                    capacity=22, driver_name="Muhammad Aslam", driver_phone="0301-4455667",
                    driver_cnic="35202-4455667-3", driver_license_no="LHR-889911",
                    driver_license_expiry=today + timedelta(days=200), conductor_name="Nasir Ali",
                    fitness_expiry=today + timedelta(days=21), insurance_expiry=today + timedelta(days=160),
                    route_permit_expiry=today + timedelta(days=300)),
            Vehicle(campus_id=cid, reg_no="LEC 7788", vehicle_type="van", make_model="Suzuki Bolan", capacity=10,
                    ownership="contract", driver_name="Shaukat Mehmood", driver_phone="0322-6677889",
                    fitness_expiry=today - timedelta(days=3), insurance_expiry=today + timedelta(days=90))]
    db.add_all(vans)
    db.flush()
    plan = [("Route 1 – Model Town / Faisal Town", vans[0], 3000, "06:50", "13:45",
             [("Model Town Link Road", "07:00", "13:55", None), ("Faisal Town Chowk", "07:10", "14:05", None),
              ("Akbar Chowk", "07:20", "14:15", 3500)]),
            ("Route 2 – Johar Town", vans[1], 2500, "07:00", "13:45",
             [("Shaukat Khanum Chowk", "07:10", "13:55", None), ("Emporium Mall", "07:20", "14:05", None)])]
    routes = []
    for name, v, fee, am, pm, stops in plan:
        r = TransportRoute(campus_id=cid, name=name, vehicle_id=v.id, monthly_fee=Decimal(fee),
                           morning_departure=am, afternoon_departure=pm)
        for i, (sn, pu, dr, sf) in enumerate(stops, start=1):
            r.stops.append(RouteStop(seq=i, name=sn, pickup_time=pu, drop_time=dr,
                                     monthly_fee=Decimal(sf) if sf else None))
        db.add(r)
        routes.append(r)
    db.flush()
    start = max(today.replace(day=1) - timedelta(days=62), min(st.admission_date for st in students)).replace(day=1)
    for st in rng.sample(students, min(24, len(students))):
        r = routes[0] if rng.random() < 0.65 else routes[1]
        if tr_svc.riders(db, r.id) >= db.get(Vehicle, r.vehicle_id).capacity:
            continue
        tr_svc.assign(db, campus_id=cid, student=st, route=r, stop=rng.choice(r.stops), start_date=start,
                      monthly_fee=None, pickup=True, drop=rng.random() < 0.9, user_id=user_id)

    # library: a small catalogue, a few loans (two overdue)
    lib_svc.ensure_defaults(db, cid)
    cats = {c.name: c for c in db.scalars(select(BookCategory).where(BookCategory.campus_id == cid))}
    books = [("Oxford Junior English Dictionary", "Oxford", "Reference", 1800, 2),
             ("Tales from the Arabian Nights", "Retold by A. Rahman", "Children's books", 650, 3),
             ("Bang-e-Dra", "Allama Muhammad Iqbal", "Urdu literature", 900, 2),
             ("Seerat-un-Nabi for Children", "M. Saleem", "Islamic studies", 750, 3),
             ("Our Solar System", "N. Hussain", "Science", 1200, 2),
             ("History of Pakistan", "K. Aziz", "History & geography", 1100, 2),
             ("Mathematics Puzzles", "T. Farooq", "Science", 500, 2),
             ("Treasure Island", "R. L. Stevenson", "Fiction", 700, 2),
             ("Naunehal Magazine (bound volume)", "Hamdard", "Magazines", 400, 1),
             ("Punjab Textbook – Science 5", "PCTB", "Textbooks", 350, 4)]
    copies = []
    for title, author, cat, price, n in books:
        b = Book(campus_id=cid, title=title, author=author, category_id=cats[cat].id, price=Decimal(price),
                 shelf=cat[:3].upper() + "-1", language="Urdu" if cat == "Urdu literature" else "English")
        db.add(b)
        db.flush()
        for _ in range(n):
            c = BookCopy(campus_id=cid, book_id=b.id, accession_no=lib_svc.next_accession(db, cid), status="available",
                         condition="good", acquired_on=today - timedelta(days=rng.randint(60, 900)))
            db.add(c)
            copies.append(c)
    db.flush()
    borrowers = rng.sample([st for st in students if st.status == "active"], 8)
    for i, st in enumerate(borrowers):
        lib_svc.issue(db, campus_id=cid, copy=copies[i * 2], student_id=st.id, employee_id=None,
                      issued_on=today - timedelta(days=18 if i < 2 else rng.randint(1, 10)), due_date=None,
                      user_id=user_id, override=True)
    lib_svc.issue(db, campus_id=cid, copy=copies[1], student_id=None, employee_id=employees[0].id,
                  issued_on=today - timedelta(days=5), due_date=None, user_id=user_id)

    # inventory: common school stock with opening balances and a few issues
    inv_svc.ensure_defaults(db, cid)
    icats = {c.name: c for c in db.scalars(select(InventoryCategory).where(InventoryCategory.campus_id == cid))}
    stock = [("A4 paper (80 g) ream", "Stationery", "ream", 40, 1150, 15), ("Whiteboard marker", "Stationery", "box", 12, 900, 5),
             ("Chalk box (white)", "Stationery", "box", 30, 120, 10), ("Register (200 pages)", "Stationery", "pcs", 25, 220, 10),
             ("Floor cleaner", "Cleaning supplies", "litre", 20, 260, 8), ("Hand wash", "Cleaning supplies", "bottle", 6, 350, 8),
             ("Football", "Sports equipment", "pcs", 6, 2200, 2), ("Student chair", "Furniture", "pcs", 15, 4800, 0),
             ("Toner cartridge", "Computer & IT", "pcs", 3, 6500, 2)]
    for name, cat, unit, qty, cost, reorder in stock:
        it = InventoryItem(campus_id=cid, code=inv_svc.next_code(db, cid), name=name, category_id=icats[cat].id,
                           unit=unit, reorder_level=Decimal(reorder), quantity=Decimal(0), avg_cost=Decimal(0),
                           location="Store room")
        db.add(it)
        db.flush()
        inv_svc.move(db, it, reason="opening", quantity=Decimal(qty), unit_cost=Decimal(cost),
                     on_date=today - timedelta(days=30), user_id=user_id, notes="Opening stock")
        if unit in ("ream", "box", "litre") and qty > 10:
            for _ in range(2):
                inv_svc.move(db, it, reason="issue", quantity=Decimal(rng.randint(2, 5)), issued_to_type="employee",
                             employee_id=rng.choice(employees).id, on_date=today - timedelta(days=rng.randint(1, 25)),
                             user_id=user_id)
    db.flush()


def main() -> None:
    rng = random.Random(2026)
    today = date.today()
    s = get_settings()
    creds: list[tuple[str, str, str]] = []

    def pw() -> str:
        return secrets.token_urlsafe(8) + "Aa1"

    with SessionLocal() as db:
        if is_initialized(db):
            print("Database already has users; demo seed skipped (nothing was changed).")
            sys.exit(1)
        start_year = today.year if today.month >= 4 else today.year - 1
        admin_pw = pw()
        initialize_school(
            db, school_name="Sunlight Model School", campus_name="Main Campus", campus_code="MAIN",
            admin_username="admin", admin_password=admin_pw, admin_full_name="System Administrator",
            session_name=f"{start_year}-{start_year + 1}", session_start=date(start_year, 4, 1),
            session_end=date(start_year + 1, 3, 31), address="12-B Canal Road, Lahore",
            phone="042-35000000")
        creds.append(("admin", admin_pw, "Super Administrator"))
        campus = db.scalar(select(Campus))
        cid = campus.id
        profile = db.scalar(select(SchoolProfile).where(SchoolProfile.campus_id == cid))
        profile.tagline = "Knowledge · Character · Service"
        profile.principal_name = "Dr. Shahnaz Akhtar"
        profile.email = "info@sunlight-school.example"
        profile.school_name_ur = "سن لائٹ ماڈل اسکول"
        profile.late_fee_per_day = 20
        profile.sibling_discount_percent = 10
        session = db.scalar(select(AcademicSession).where(AcademicSession.campus_id == cid))
        roles = {r.code: r for r in db.scalars(select(Role))}

        subjects = []
        for name, ur, code in SUBJECTS:
            sub = Subject(campus_id=cid, name=name, name_ur=ur, code=code)
            db.add(sub)
            subjects.append(sub)
        db.add_all([FeeCategory(campus_id=cid, name="Regular", discount_percent=Decimal("0")),
                    FeeCategory(campus_id=cid, name="Staff Child", discount_percent=Decimal("50")),
                    FeeCategory(campus_id=cid, name="Merit Scholarship", discount_percent=Decimal("25"))])
        db.flush()

        employees = []
        for i, (name, g, desig, qual) in enumerate(TEACHERS):
            e = Employee(campus_id=cid, employee_no=f"EMP-{i + 1:04d}", full_name=name, gender=g,
                         designation=desig, employee_type="teaching", qualification=qual,
                         experience_years=rng.randint(2, 15), phone=phone(rng), cnic=cnic(rng),
                         joining_date=date(start_year - rng.randint(0, 6), rng.randint(1, 12), 1),
                         date_of_birth=date(rng.randint(1975, 1998), rng.randint(1, 12), rng.randint(1, 28)),
                         basic_salary=Decimal(rng.choice([35000, 40000, 45000, 55000, 60000])))
            db.add(e)
            employees.append(e)
        for j, (name, g, desig) in enumerate(STAFF):
            db.add(Employee(campus_id=cid, employee_no=f"EMP-{len(TEACHERS) + j + 1:04d}",
                            full_name=name, gender=g, designation=desig, employee_type="non_teaching",
                            joining_date=date(start_year - 2, 6, 1), phone=phone(rng),
                            basic_salary=Decimal(rng.choice([25000, 28000, 32000]))))
        db.flush()
        from app.models import Counter
        db.add(Counter(campus_id=cid, key="employee", value=len(TEACHERS) + len(STAFF)))

        # Users for key roles (linked to employees where relevant)
        def make_user(username: str, full: str, role: str, emp: Employee | None = None) -> User:
            p = pw()
            u = User(username=username, full_name=full, password_hash=hash_password(p), campus_id=cid,
                     roles=[roles[role]])
            db.add(u)
            db.flush()
            if emp:
                emp.user_id = u.id
            creds.append((username, p, roles[role].name))
            return u

        principal_user = make_user("principal", "Dr. Shahnaz Akhtar", "principal")
        make_user("accountant", "Zahid Hussain", "accountant")
        make_user("reception", "Mehwish Anwar", "receptionist")
        make_user("library", "Farzana Kausar", "librarian")
        teacher_user_emp = employees[0]
        teacher_user = make_user("teacher", teacher_user_emp.full_name, "class_teacher", teacher_user_emp)
        exams_user = make_user("exams", employees[-1].full_name, "exam_controller")

        classes = list(db.scalars(select(SchoolClass).where(SchoolClass.campus_id == cid)
                                  .order_by(SchoolClass.display_order)))
        heads = {h.code: h for h in db.scalars(select(FeeHead).where(FeeHead.campus_id == cid))}
        for c in classes:
            db.add(FeeStructure(campus_id=cid, session_id=session.id, class_id=c.id,
                                fee_head_id=heads["TUITION"].id, amount=Decimal(FEE_BY_CLASS[c.name])))
            if c.display_order >= 6:
                db.add(FeeStructure(campus_id=cid, session_id=session.id, class_id=c.id,
                                    fee_head_id=heads["COMPUTER"].id, amount=Decimal(500)))
            db.add(FeeStructure(campus_id=cid, session_id=session.id, class_id=c.id,
                                fee_head_id=heads["ADM"].id, amount=Decimal(5000)))
        # Second section for the busier classes
        for c in classes[3:7]:
            db.add(Section(campus_id=cid, class_id=c.id, name="B", capacity=35))
        db.flush()
        sections = list(db.scalars(select(Section).where(Section.campus_id == cid)))
        for i, sec in enumerate(sorted(sections, key=lambda x: (x.school_class.display_order, x.name))):
            sec.class_teacher_id = employees[i % len(employees)].id
            sec.room = f"R-{101 + i}"
        my_section = next(sec for sec in sections if sec.class_teacher_id == teacher_user_emp.id)
        by_code = {sub.code: sub for sub in subjects}
        for c in classes:
            codes = (["ENG", "URD", "MATH", "GK"] if c.display_order < 3 else
                     ["ENG", "URD", "MATH", "SCI", "ISL", "SST"] if c.display_order < 8 else
                     ["ENG", "URD", "MATH", "SCI", "ISL", "SST", "COMP"])
            for code in codes:
                db.add(ClassSubject(class_id=c.id, subject_id=by_code[code].id))
        for sub in subjects[:3]:
            db.add(TeacherAssignment(session_id=session.id, employee_id=teacher_user_emp.id,
                                     section_id=my_section.id, subject_id=sub.id))
        db.flush()

        # Students: families with 1-3 children so siblings exist
        families = []
        for _ in range(55):
            surname = rng.choice(SURNAMES)
            father = f"{rng.choice(FATHERS)} {surname}"
            g = st_svc.find_or_create_guardian(db, cid, {
                "full_name": father, "cnic": cnic(rng), "phone": phone(rng), "whatsapp": phone(rng),
                "occupation": rng.choice(["Businessman", "Engineer", "Teacher", "Doctor", "Banker",
                                          "Shopkeeper", "Government Employee"]),
                "address": f"House {rng.randint(1, 300)}, {rng.choice(AREAS)}, Lahore",
                "whatsapp_consent": rng.random() < 0.7})
            families.append((g, surname, f"{rng.choice(MOTHERS)} {surname}"))
        admitted = 0
        for g, surname, mother in families:
            kids = rng.choices([1, 2, 3], weights=[60, 30, 10])[0]
            for _ in range(kids):
                gender = rng.choice(["male", "female"])
                sec = rng.choice(sections)
                if st_svc.section_strength(db, sec.id, session.id) >= sec.capacity:
                    continue
                age = 3 + sec.school_class.display_order + rng.randint(0, 1)
                adm_date = date(start_year - rng.randint(0, 3), rng.choice([4, 8]), rng.randint(1, 20))
                if adm_date > today:
                    adm_date = date(start_year, 4, 2)
                stu = Student(
                    campus_id=cid, gr_no=st_svc.generate_gr_no(db, cid),
                    admission_no=st_svc.generate_admission_no(db, cid, adm_date),
                    first_name=rng.choice(BOYS if gender == "male" else GIRLS), last_name=surname,
                    father_name=g.full_name, mother_name=mother, gender=gender,
                    date_of_birth=date(today.year - age, rng.randint(1, 12), rng.randint(1, 28)),
                    blood_group=rng.choice(["A+", "B+", "O+", "AB+", "A-", "O-", None]),
                    religion="Islam", address=g.address, city="Lahore", parent_phone=g.phone,
                    parent_whatsapp=g.whatsapp, admission_date=adm_date,
                    emergency_contact_name=g.full_name, emergency_contact_phone=g.phone)
                db.add(stu)
                db.flush()
                st_svc.place_student(db, stu, sec, session, max(adm_date, session.start_date))
                st_svc.link_guardian(db, stu, g, "Father", True)
                admitted += 1
        # A parent portal account for the first family with 2+ children
        for g, _, _ in families:
            from app.models import StudentGuardian
            from sqlalchemy import func
            n = db.scalar(select(func.count()).select_from(StudentGuardian)
                          .where(StudentGuardian.guardian_id == g.id))
            if n and n >= 2:
                u = make_user("parent", g.full_name, "parent")
                g.user_id = u.id
                break
        db.flush()

        # Calendar: Pakistani national holidays + tentative Islamic dates + school events
        y = today.year
        events = [
            ("Kashmir Solidarity Day", "national_holiday", date(y, 2, 5), date(y, 2, 5), True, False),
            ("Pakistan Day", "national_holiday", date(y, 3, 23), date(y, 3, 23), True, False),
            ("Labour Day", "national_holiday", date(y, 5, 1), date(y, 5, 1), True, False),
            ("Independence Day", "national_holiday", date(y, 8, 14), date(y, 8, 14), True, False),
            ("Iqbal Day", "national_holiday", date(y, 11, 9), date(y, 11, 9), True, False),
            ("Quaid-e-Azam Day / Christmas", "national_holiday", date(y, 12, 25), date(y, 12, 25), True, False),
            ("Winter Vacations", "holiday", date(y, 12, 22), date(y, 12, 31), True, False),
            ("Eid-ul-Fitr (subject to moon sighting)", "islamic", date(y + 1, 3, 20), date(y + 1, 3, 22), True, True),
            ("Parent-Teacher Meeting", "ptm", today + timedelta(days=4), today + timedelta(days=4), False, False),
            ("Annual Sports Day", "sports", today + timedelta(days=11), today + timedelta(days=11), False, False),
            ("Mid-Term Examinations", "exam", today + timedelta(days=18), today + timedelta(days=26), False, False),
            ("Staff Meeting", "meeting", today + timedelta(days=2), today + timedelta(days=2), False, False),
        ]
        for title, et, sd, ed, hol, tent in events:
            db.add(CalendarEvent(campus_id=cid, title=title, event_type=et, start_date=sd, end_date=ed,
                                 is_holiday=hol, is_tentative=tent))
        db.flush()

        # Attendance for the last 15 school days
        all_students = list(db.scalars(select(Student).where(Student.campus_id == cid)))
        d = today
        marked_days = 0
        while marked_days < 15 and d >= session.start_date:
            if d.weekday() < 5 and not any(e[4] and e[2] <= d <= e[3] for e in events):
                for stu in all_students:
                    enr = st_svc.active_enrollment(stu, session.id)
                    if not enr or enr.start_date > d:
                        continue
                    r = rng.random()
                    status = ("present" if r < 0.86 else "absent" if r < 0.93 else
                              "late" if r < 0.97 else "leave")
                    db.add(StudentAttendance(campus_id=cid, student_id=stu.id, section_id=enr.section_id,
                                             session_id=session.id, date=d, status=status))
                marked_days += 1
            d -= timedelta(days=1)
        db.flush()

        _demo_exam(db, rng, cid, session, classes, exams_user.id, today)
        _demo_phase6(db, rng, cid, session, sections, employees, teacher_user_emp, my_section,
                     {"principal": principal_user.id, "teacher": teacher_user.id}, today)
        _demo_phase7(db, rng, cid, [st for st in all_students if st.status == "active"], employees,
                     principal_user.id, today)

        # Fees: vouchers for the last 3 months; most families have paid
        periods = []
        m_date = today.replace(day=1)
        for _ in range(3):
            periods.insert(0, m_date)
            m_date = (m_date - timedelta(days=1)).replace(day=1)
        for p in periods:
            if p < session.start_date.replace(day=1):
                continue
            fee_svc.generate_invoices(db, campus_id=cid, session=session, period=p.strftime("%Y-%m"),
                                      issue_date=p, due_date=p.replace(day=10))
            for stu in all_students:
                for inv in fee_svc.open_invoices(db, stu.id):
                    if inv.period != p.strftime("%Y-%m"):
                        continue
                    chance = rng.random()
                    is_current = p == periods[-1]
                    if chance < (0.55 if is_current else 0.85):
                        amt = inv.balance if chance < 0.8 else (inv.balance / 2).quantize(Decimal("1"))
                        pay_day = min(p + timedelta(days=rng.randint(1, 14)), today)
                        method = rng.choice(["cash", "cash", "cash", "bank", "easypaisa", "jazzcash"])
                        fee_svc.record_payment(
                            db, campus_id=cid, student=stu, amount=amt, method=method, paid_on=pay_day,
                            idempotency_key=uuid.uuid4().hex,
                            reference=None if method == "cash" else f"TX{rng.randint(10**9, 10**10)}")
        db.commit()

    out = s.data_dir / "demo_credentials.txt"
    out.write_text("DEMO ONLY - fictional school. Change or delete these accounts before real use.\n\n" +
                   "\n".join(f"{u:<12} {p:<20} {r}" for u, p, r in creds) + "\n", encoding="utf-8")
    print(f"Demo school created: {admitted} fictional students.")
    print(f"Demo logins written to {out}")


if __name__ == "__main__":
    main()
